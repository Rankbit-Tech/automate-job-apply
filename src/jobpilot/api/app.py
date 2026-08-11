"""The dashboard: a local FastAPI app serving one page and a small JSON API.

Two rules shape this file:
  1. `/api/applications/{id}/submit` is the only route that can reach the submitter,
     and it refuses a body without `confirm: true`.
  2. No route ever submits more than the ids a human just clicked.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

import httpx
from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from jobpilot.api.schemas import (
    ApplicationRow,
    BatchSubmitRequest,
    BatchSubmitResponse,
    BulkUrlRequest,
    ClearRequest,
    DiscoverRequest,
    FromUrlRequest,
    ImportRequest,
    RunRequest,
    SubmitRequest,
    SubmitResponse,
)
from jobpilot.config import (
    Settings,
    load_candidate_if_present,
    load_settings,
    save_candidate,
)
from jobpilot.io_.excel import (
    ExcelFormatError,
    export_status,
    list_sheets,
    pick_sheet,
    read_companies,
)
from jobpilot.logging_setup import get_logger, setup_logging
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import Application, CandidateProfile, Status
from jobpilot.pipeline.runner import PipelineRunner
from jobpilot.pipeline.submit_service import SubmissionService
from jobpilot.research.factory import build_llm
from jobpilot.sourcing.boards import BoardsError, load_boards
from jobpilot.sourcing.discover import discover as run_discovery
from jobpilot.sourcing.intake import IntakeError, row_from_url
from jobpilot.sourcing.registry import SOURCE_NAMES, build_sources
from jobpilot.store.repository import META_EXCEL_SHEET, ApplicationRepository, EventKind

log = get_logger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


def _require_confirmation(request: ClearRequest) -> None:
    """Destructive routes act only on an explicit yes."""
    if not request.confirm:
        raise HTTPException(
            status_code=400,
            detail="This deletes data — send confirm: true if you meant it.",
        )


def _remove_file(path: Path) -> bool:
    """Delete `path`, reporting whether it was there. Deleting twice is not an error."""
    if not path.exists():
        return False
    path.unlink()
    log.info("Removed %s", path)
    return True


def _latest_trace(state: DashboardState, application_id: int) -> list[dict[str, Any]]:
    """The most recent step-by-step record for this row, newest run wins.

    A malformed entry returns nothing rather than taking the detail page down with it —
    the trace is a diagnostic, and a diagnostic that breaks the page it explains is worse
    than no diagnostic.
    """
    for event in state.repo.events(application_id, limit=40):
        if event["kind"] != EventKind.TRACE:
            continue
        try:
            steps = json.loads(event["detail"] or "[]")
        except (ValueError, TypeError):
            log.debug("Unreadable trace on application %d", application_id)
            return []
        return steps if isinstance(steps, list) else []
    return []


#: Rows worth revisiting on a re-run: processed, but they never produced an application.
#: SUBMITTED, READY_TO_SUBMIT and SKIPPED are left alone — sent, good, or declined.
RETRYABLE = frozenset(
    {
        Status.PENDING,
        Status.ERROR,
        Status.NO_MATCH,
        Status.NEEDS_MANUAL,
        Status.EMAIL_MANUAL,
    }
)

MAX_RESUME_BYTES = 10 * 1024 * 1024
MAX_WORKBOOK_BYTES = 25 * 1024 * 1024

#: Shape the profile form renders before anything has been saved.
BLANK_PROFILE: dict[str, Any] = {
    "first_name": "",
    "last_name": "",
    "email": "",
    "phone": "",
    "current_location": "",
    "experience_years": 0,
    "experience_months": 0,
    "current_company": None,
    "current_title": None,
    "current_salary": None,
    "expected_salary": None,
    "notice_period": None,
    "linkedin_url": None,
    "github_url": None,
    "portfolio_url": None,
    "cover_letter": None,
    "screening_answers": {},
}


class DashboardState:
    """Process-wide state. One user, one machine, one run at a time."""

    def __init__(self, settings: Settings, profile: CandidateProfile | None) -> None:
        self.settings = settings
        self.profile = profile
        self.repo = ApplicationRepository(settings.db_path)
        self.submissions = SubmissionService(settings, self.repo)
        self.run_task: asyncio.Task[Any] | None = None
        self.last_run: dict[str, Any] | None = None

    @property
    def is_running(self) -> bool:
        return self.run_task is not None and not self.run_task.done()


def create_app(
    settings: Settings | None = None,
    autorun: bool = False,
    autorun_scope: str = "pending",
) -> FastAPI:
    """`autorun` starts the fill pass as a background task once the server is up.

    Crawling 90 careers pages takes minutes. Doing it before serving the page means
    staring at a console with nothing to look at, so the dashboard comes up first and
    the rows fill in underneath you.
    """
    settings = settings or load_settings()
    settings.ensure_dirs()
    setup_logging(settings.artifacts_dir.parent / "logs")
    # The dashboard must come up even with no profile yet — filling one in is the
    # first thing you do here.
    state = DashboardState(settings, load_candidate_if_present(settings))
    recovered = state.repo.recover_interrupted()
    if recovered:
        log.info("Recovered %d rows left mid-flight by a previous run", recovered)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info("Dashboard ready — http://%s:%d", settings.server.host, settings.server.port)
        if autorun:
            _start_background_run(state, autorun_scope)
        yield
        if state.is_running and state.run_task is not None:
            state.run_task.cancel()

    app = FastAPI(title="JobPilot", version="1.0.0", lifespan=lifespan)
    app.state.dashboard = state

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # ---- page ------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))

    # ---- reads -----------------------------------------------------------------------

    @app.get("/api/summary")
    async def summary() -> dict[str, Any]:
        counts = state.repo.status_counts()
        return {
            "counts": counts,
            "total": sum(counts.values()),
            "running": state.is_running,
            "last_run": state.last_run,
            "candidate": _candidate_summary(state.profile),
            "profile_configured": state.profile is not None,
            "profile_placeholder": _is_placeholder(state.profile),
            "resume": str(settings.resume_path),
            "resume_exists": settings.resume_path.exists(),
            "excel": str(settings.excel_path),
            "excel_exists": settings.excel_path.exists(),
        }

    # ---- profile and input files -------------------------------------------------------

    @app.get("/api/profile")
    async def get_profile() -> dict[str, Any]:
        return {
            "profile": state.profile.model_dump() if state.profile else BLANK_PROFILE,
            "configured": state.profile is not None,
            "path": str(settings.candidate_path),
            "resume": {
                "path": str(settings.resume_path),
                "exists": settings.resume_path.exists(),
                "size": settings.resume_path.stat().st_size if settings.resume_path.exists() else 0,
            },
            "workbook": {
                "path": str(settings.excel_path),
                "exists": settings.excel_path.exists(),
                "sheet": state.repo.get_meta(META_EXCEL_SHEET) or "",
                "sheets": _sheet_options(settings.excel_path),
            },
        }

    @app.put("/api/profile")
    async def put_profile(incoming: CandidateProfile) -> dict[str, Any]:
        """Validated by CandidateProfile itself — a 422 here means the form is wrong."""
        path = save_candidate(settings, incoming)
        state.profile = incoming
        log.info("Profile updated from the dashboard -> %s", path)
        return {"ok": True, "path": str(path), "candidate": _candidate_summary(incoming)}

    @app.post("/api/resume")
    async def upload_resume(file: UploadFile = File(...)) -> dict[str, Any]:
        data = await _read_upload(file, ".pdf", MAX_RESUME_BYTES)
        if not data.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="That file is not a real PDF.")
        settings.resume_path.parent.mkdir(parents=True, exist_ok=True)
        settings.resume_path.write_bytes(data)
        log.info("Resume uploaded (%d bytes) -> %s", len(data), settings.resume_path)
        return {"ok": True, "path": str(settings.resume_path), "size": len(data)}

    @app.post("/api/workbook")
    async def upload_workbook(file: UploadFile = File(...)) -> dict[str, Any]:
        data = await _read_upload(file, (".xlsx", ".xlsm"), MAX_WORKBOOK_BYTES)
        settings.excel_path.parent.mkdir(parents=True, exist_ok=True)
        settings.excel_path.write_bytes(data)
        # A new workbook invalidates whichever sheet was chosen for the old one.
        state.repo.set_meta(META_EXCEL_SHEET, "")
        return {"ok": True, "path": str(settings.excel_path), **_import_workbook(state, None)}

    @app.get("/api/applications")
    async def list_applications(status: str | None = Query(default=None)) -> list[ApplicationRow]:
        wanted = Status(status) if status else None
        return [ApplicationRow.from_application(a) for a in state.repo.list_all(wanted)]

    @app.delete("/api/applications")
    async def clear_applications(request: ClearRequest) -> dict[str, Any]:
        """Start a fresh search.

        Submitted rows survive by default: they are the record of where you have already
        applied, and losing that means applying to the same employer twice.
        """
        _require_confirmation(request)

        if request.keep_submitted:
            deleted = state.repo.delete_unsubmitted()
        else:
            deleted = state.repo.delete_all()

        log.info("Cleared %d application row(s) from the dashboard", deleted)
        return {"deleted": deleted, "kept_submitted": request.keep_submitted}

    @app.delete("/api/resume")
    async def delete_resume(request: ClearRequest) -> dict[str, Any]:
        _require_confirmation(request)
        return {"existed": _remove_file(settings.resume_path)}

    @app.delete("/api/workbook")
    async def delete_workbook(request: ClearRequest) -> dict[str, Any]:
        """Remove the spreadsheet. The companies imported from it are left alone —
        deleting the file is not the same as abandoning the rows it produced."""
        _require_confirmation(request)
        return {"existed": _remove_file(settings.excel_path)}

    @app.post("/api/discover")
    async def discover_jobs(request: DiscoverRequest) -> dict[str, Any]:
        """Search public ATS job boards. Saves nothing — the caller picks what to keep."""
        board_path = settings.root / "config" / "boards.yaml"
        try:
            board_map = load_boards(board_path)
        except (FileNotFoundError, BoardsError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        names = [n for n in request.sources if n] or list(SOURCE_NAMES)
        unknown = [n for n in names if n not in SOURCE_NAMES]
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"unknown source(s): {', '.join(unknown)}; valid: {', '.join(SOURCE_NAMES)}",
            )

        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as http:
            report = await run_discovery(
                build_sources(names, http),
                board_map,
                classifier=RoleClassifier(settings.matching),
                location=request.location,
                role=request.role,
            )

        return {
            "summary": report.summary(),
            "fetched": report.fetched,
            "boards_failed": report.boards_failed,
            "postings": [
                {
                    "company": s.posting.company,
                    "title": s.posting.title,
                    "url": s.posting.url,
                    "location": s.posting.location,
                    "source": s.posting.source,
                    "fit": str(s.fit),
                    "score": s.score,
                    "matched_keywords": s.matched_keywords,
                }
                for s in report.scored
            ],
        }

    @app.post("/api/applications/bulk-urls")
    async def add_bulk_urls(request: BulkUrlRequest) -> dict[str, Any]:
        """Add many postings at once — a pasted block of links, or a search result.

        A bad line costs itself and nothing else: the good URLs are still added, and the
        failures come back with the reason so they can be fixed rather than silently lost.
        """
        added = 0
        failed: list[dict[str, str]] = []

        pending: list[tuple[str, str | None, str | None]] = [
            (raw, None, None) for raw in request.urls
        ]
        pending += [(item.url, item.company, item.location) for item in request.items]

        for raw, company, location in pending:
            # A pasted block has blank lines in it. That is not an error worth reporting.
            if not raw.strip():
                continue
            try:
                row = row_from_url(raw, company=company, location=location)
            except IntakeError as exc:
                failed.append({"url": raw, "reason": str(exc)})
                continue
            state.repo.upsert_from_input(row)
            added += 1

        return {"added": added, "failed": failed}

    @app.post("/api/applications/from-url")
    async def add_from_url(request: FromUrlRequest) -> dict[str, Any]:
        """Add one posting by URL.

        This is the supported way to bring a LinkedIn, Indeed or Naukri job into JobPilot:
        you browse the board yourself and paste the link. JobPilot does not sign in to job
        boards, so your account is never the one running an automation.
        """
        try:
            row = row_from_url(request.url, company=request.company, location=request.location)
        except IntakeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        application = state.repo.upsert_from_input(row)
        return {
            "id": application.id,
            "company": application.company,
            "careers_url": application.careers_url,
        }

    @app.get("/api/applications/{application_id}")
    async def get_application(application_id: int) -> dict[str, Any]:
        app_row = _require(state, application_id)
        return {
            "row": ApplicationRow.from_application(app_row).model_dump(),
            "fill_plan": app_row.fill_plan.model_dump() if app_row.fill_plan else None,
            "email_draft": (
                {
                    **app_row.email_draft.model_dump(),
                    "mailto": app_row.email_draft.as_mailto(),
                }
                if app_row.email_draft
                else None
            ),
            "research": app_row.research.model_dump(mode="json") if app_row.research else None,
            "trace": _latest_trace(state, application_id),
            "screenshot": _artifact_url(settings, app_row.screenshot_path),
            "submitted_screenshot": _artifact_url(settings, app_row.submitted_screenshot_path),
            "events": state.repo.events(application_id, limit=40),
        }

    @app.get("/api/artifacts/{name:path}")
    async def artifact(name: str) -> FileResponse:
        target = (settings.artifacts_dir / name).resolve()
        root = settings.artifacts_dir.resolve()
        if not target.is_file() or root not in target.parents:
            raise HTTPException(status_code=404, detail="Artifact not found")
        return FileResponse(target)

    # ---- imports and runs --------------------------------------------------------------

    @app.post("/api/import")
    async def import_excel(
        request: ImportRequest = Body(default=ImportRequest()),
    ) -> dict[str, Any]:
        return _import_workbook(state, request.sheet)

    @app.post("/api/run")
    async def start_run(request: RunRequest = Body(default=RunRequest())) -> dict[str, Any]:
        if state.is_running:
            raise HTTPException(status_code=409, detail="A run is already in progress")
        if state.profile is None:
            raise HTTPException(
                status_code=400,
                detail="Fill in your profile first — open 'Profile & files'.",
            )

        targets = _select_for_run(state, request)
        if not targets:
            return {"started": False, "queued": 0, "message": "Nothing to process."}

        runner = PipelineRunner(
            settings, state.profile, state.repo, llm=build_llm(settings.research)
        )

        async def execute() -> None:
            summary_result = await runner.run(targets)
            state.last_run = summary_result.as_dict()

        state.run_task = asyncio.create_task(execute())
        return {"started": True, "queued": len(targets)}

    @app.post("/api/run/stop")
    async def stop_run() -> dict[str, Any]:
        if not state.is_running or state.run_task is None:
            return {"stopped": False}
        state.run_task.cancel()
        return {"stopped": True}

    @app.get("/api/export")
    async def export() -> FileResponse:
        target = settings.artifacts_dir / "applications-status.xlsx"
        export_status(state.repo.list_all(), target)
        return FileResponse(
            target,
            filename="applications-status.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    # ---- the confirm gate ---------------------------------------------------------------

    @app.post("/api/applications/{application_id}/submit")
    async def submit(
        application_id: int, request: SubmitRequest = Body(default=SubmitRequest())
    ) -> SubmitResponse:
        if not request.confirm:
            raise HTTPException(
                status_code=400,
                detail="Submission requires an explicit human confirmation (confirm: true).",
            )
        _require(state, application_id)
        outcome = await state.submissions.submit_one(application_id, request.note)
        current = state.repo.get(application_id)
        return SubmitResponse(
            id=application_id,
            ok=outcome.ok,
            message=outcome.message,
            status=current.status.value if current else Status.ERROR.value,
        )

    @app.post("/api/applications/submit-batch")
    async def submit_batch(
        request: BatchSubmitRequest = Body(default=BatchSubmitRequest()),
    ) -> BatchSubmitResponse:
        if not request.confirm:
            raise HTTPException(
                status_code=400,
                detail="Batch submission requires an explicit human confirmation.",
            )
        if not request.ids:
            raise HTTPException(status_code=400, detail="No rows were selected.")

        ready = {a.id for a in state.repo.list_all(Status.READY_TO_SUBMIT)}
        targets = [i for i in request.ids if i in ready]
        outcomes = await state.submissions.submit_many(targets, request.note)

        results = []
        for app_id, outcome in outcomes.items():
            current = state.repo.get(app_id)
            results.append(
                SubmitResponse(
                    id=app_id,
                    ok=outcome.ok,
                    message=outcome.message,
                    status=current.status.value if current else Status.ERROR.value,
                )
            )
        return BatchSubmitResponse(
            submitted=sum(1 for r in results if r.ok),
            failed=sum(1 for r in results if not r.ok),
            results=results,
        )

    @app.post("/api/applications/{application_id}/skip")
    async def skip(application_id: int) -> JSONResponse:
        _require(state, application_id)
        state.repo.set_status(application_id, Status.SKIPPED, message="Skipped by user")
        return JSONResponse({"ok": True})

    @app.post("/api/applications/{application_id}/reset")
    async def reset(application_id: int) -> JSONResponse:
        app_row = _require(state, application_id)
        if app_row.status is Status.SUBMITTED:
            raise HTTPException(status_code=400, detail="Submitted rows cannot be reset.")
        state.repo.set_status(application_id, Status.PENDING, message="Reset by user")
        return JSONResponse({"ok": True})

    return app


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------


def _start_background_run(state: DashboardState, scope: str = "pending") -> None:
    """Kick off the pending rows without blocking the page from loading."""
    if state.profile is None:
        log.info("No profile yet — open 'Profile & files' before running.")
        return

    targets = _select_for_run(state, RunRequest(scope=cast(Any, scope)))
    if not targets:
        log.info("Nothing pending to fill.")
        return

    runner = PipelineRunner(
        state.settings, state.profile, state.repo, llm=build_llm(state.settings.research)
    )

    async def execute() -> None:
        state.last_run = (await runner.run(targets)).as_dict()

    state.run_task = asyncio.create_task(execute())
    log.info("Filling %d applications in the background — watch the dashboard.", len(targets))


def _sheet_options(path: Path) -> list[dict[str, Any]]:
    """Sheet list for the picker. Never raises — a broken workbook is a UI message.

    Broadly caught on purpose. A file that is not really a spreadsheet reaches openpyxl and
    comes back as BadZipFile, which is not an OSError, so a narrower catch let it escape and
    500 the whole profile endpoint — leaving the user unable to open the very panel they
    would use to replace the bad file.
    """
    try:
        summaries = list_sheets(path)
    except Exception as exc:
        log.debug("Could not list sheets in %s: %s", path, exc)
        return []
    return [
        {
            "name": s.name,
            "companies": s.companies,
            "direct_links": s.direct_links,
            "usable": s.usable,
            "label": s.describe(),
        }
        for s in summaries
    ]


def _import_workbook(state: DashboardState, sheet: str | None) -> dict[str, Any]:
    """Import one sheet of the workbook, remembering which one was used.

    Every failure here is a bad input file, not a server fault — hence 400s. A real
    workbook has README tabs and job-board tabs, and telling the user which sheet was
    picked (and what the alternatives hold) is most of the value.
    """
    path = state.settings.excel_path
    remembered = state.repo.get_meta(META_EXCEL_SHEET) or None
    wanted = sheet or remembered

    # The reader's own "run `jobpilot init`" advice is right in a terminal and useless in a
    # browser, so the missing-file case is answered here in the dashboard's own words.
    if not path.exists():
        raise HTTPException(
            status_code=400,
            detail=(
                f"No company list to import — nothing at {path.name}. "
                "Open 'Profile & files' and upload an .xlsx, or use 'Find jobs' to build "
                "the list from live job boards instead."
            ),
        )

    try:
        sheets = list_sheets(path)
        if wanted and wanted not in {s.name for s in sheets}:
            wanted = None  # the workbook changed underneath us
        companies = read_companies(path, wanted)
        best = pick_sheet(sheets)
        used = wanted or (best.name if best else "")
    except (FileNotFoundError, ExcelFormatError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Picking a different tab means the previous list was the wrong one. Replace it,
    # but never touch rows that have already been submitted.
    replaced = 0
    if sheet and remembered and sheet != remembered:
        replaced = state.repo.delete_unsubmitted()

    for item in companies:
        state.repo.upsert_from_input(item)
    if used:
        state.repo.set_meta(META_EXCEL_SHEET, used)

    return {
        "imported": len(companies),
        "replaced": replaced,
        "total": sum(state.repo.status_counts().values()),
        "sheet": used,
        "sheets": _sheet_options(path),
    }


def _is_placeholder(profile: CandidateProfile | None) -> bool:
    """The shipped example profile must never quietly become someone's real one."""
    return profile is not None and profile.email.casefold().endswith(
        ("example.com", "example.org", "example.net")
    )


def _candidate_summary(profile: CandidateProfile | None) -> dict[str, str]:
    if profile is None:
        return {"name": "", "email": "", "phone": "", "location": "", "experience": ""}
    return {
        "name": profile.full_name,
        "email": profile.email,
        "phone": profile.phone,
        "location": profile.current_location,
        "experience": f"{profile.experience_years}y {profile.experience_months}m",
    }


async def _read_upload(file: UploadFile, suffixes: str | tuple[str, ...], limit: int) -> bytes:
    """Validate an upload by extension and size before it touches the filesystem."""
    allowed = (suffixes,) if isinstance(suffixes, str) else suffixes
    name = (file.filename or "").casefold()
    if not name.endswith(allowed):
        raise HTTPException(
            status_code=400, detail=f"Expected a {' or '.join(allowed)} file, got {name!r}."
        )
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="That file is empty.")
    if len(data) > limit:
        raise HTTPException(
            status_code=400, detail=f"File is larger than {limit // (1024 * 1024)} MB."
        )
    return data


def _require(state: DashboardState, application_id: int) -> Application:
    app_row = state.repo.get(application_id)
    if app_row is None:
        raise HTTPException(status_code=404, detail=f"No application with id {application_id}")
    return app_row


def _select_for_run(state: DashboardState, request: RunRequest) -> list[Application]:
    all_rows = state.repo.list_all()
    if request.scope == "selected":
        wanted = set(request.ids)
        return [a for a in all_rows if a.id in wanted and a.status is not Status.SUBMITTED]
    if request.scope == "all":
        if state.settings.pipeline.skip_already_submitted:
            return [a for a in all_rows if a.status is not Status.SUBMITTED]
        return all_rows
    if request.scope == "retry":
        return [a for a in all_rows if a.status in RETRYABLE]
    return [a for a in all_rows if a.status in {Status.PENDING, Status.ERROR}]


def _artifact_url(settings: Settings, path: str | None) -> str | None:
    if not path:
        return None
    try:
        relative = Path(path).resolve().relative_to(settings.artifacts_dir.resolve())
    except ValueError:
        return None
    return f"/api/artifacts/{relative.as_posix()}"
