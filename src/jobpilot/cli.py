"""Command line entry points.

Deliberately absent: any command that submits an application. Submission exists only
behind the dashboard's confirm dialog.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import threading
import webbrowser
from datetime import timedelta
from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.table import Table

from jobpilot.browsing.profile import signed_in_browser
from jobpilot.browsing.registry import BOARD_NAMES, build_board
from jobpilot.browsing.session import BrowseResult
from jobpilot.browsing.session import collect as collect_from_board
from jobpilot.config import Settings, load_candidate, load_candidate_if_present, load_settings
from jobpilot.eval.coverage import MIN_SAMPLE, coverage_by_ats, records_from
from jobpilot.eval.dataset import DatasetError, load_dataset
from jobpilot.eval.harness import (
    KeywordStrategy,
    ResearchStrategy,
    StrategyResult,
    run_strategy,
)
from jobpilot.eval.report import render_markdown
from jobpilot.io_.excel import (
    ExcelFormatError,
    create_template,
    export_status,
    list_sheets,
    pick_sheet,
    read_companies,
)
from jobpilot.logging_setup import setup_logging
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import Application, Status, utcnow
from jobpilot.pipeline.followup import follow_ups_due
from jobpilot.pipeline.runner import PipelineRunner
from jobpilot.research.factory import build_llm
from jobpilot.sourcing.boards import BoardsError, load_boards
from jobpilot.sourcing.discover import DiscoveryReport
from jobpilot.sourcing.discover import discover as run_discovery
from jobpilot.sourcing.export import to_company_inputs, write_workbook
from jobpilot.sourcing.intake import IntakeError, row_from_url
from jobpilot.sourcing.registry import SOURCE_NAMES, build_sources
from jobpilot.store.repository import META_EXCEL_SHEET, ApplicationRepository

app = typer.Typer(
    name="jobpilot",
    help="Research and fill job applications. Submitting is always a human click.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()


def _bootstrap(headed: bool = False) -> tuple[Settings, ApplicationRepository]:
    settings = load_settings()
    if headed:
        settings.browser.headless = False
    settings.ensure_dirs()
    setup_logging(settings.artifacts_dir.parent / "logs")
    repo = ApplicationRepository(settings.db_path)
    repo.recover_interrupted()
    return settings, repo


@app.command()
def init() -> None:
    """Create config files, folders and a starter workbook."""
    settings = load_settings()
    settings.ensure_dirs()

    for example, target in (
        ("config/candidate.example.yaml", settings.candidate_path),
        ("config/settings.example.yaml", settings.root / "config" / "settings.yaml"),
    ):
        source = settings.root / example
        if target.exists():
            console.print(f"[dim]exists[/dim]  {target}")
        elif source.exists():
            shutil.copyfile(source, target)
            console.print(f"[green]created[/green] {target}")
        else:
            console.print(
                f"[yellow]missing[/yellow] {source} — copy it from the repository "
                f"to {target} before running."
            )

    if settings.excel_path.exists():
        console.print(f"[dim]exists[/dim]  {settings.excel_path}")
    else:
        create_template(settings.excel_path)
        console.print(f"[green]created[/green] {settings.excel_path}")

    console.print(
        "\nNext:\n"
        f"  1. Fill in [bold]{settings.candidate_path}[/bold]\n"
        f"  2. Put your resume at [bold]{settings.resume_path}[/bold]\n"
        f"  3. List companies in [bold]{settings.excel_path}[/bold]\n"
        "  4. [bold]jobpilot serve[/bold] and work from the dashboard"
    )


@app.command("import")
def import_companies(
    excel: Path = typer.Option(None, "--excel", "-e", help="Override the workbook path"),
    sheet: str = typer.Option(None, "--sheet", "-s", help="Which sheet to read"),
) -> None:
    """Load companies from the Excel workbook into the local database."""
    settings, repo = _bootstrap()
    path = excel or settings.excel_path
    try:
        summaries = list_sheets(path)
        companies = read_companies(path, sheet)
    except (FileNotFoundError, ExcelFormatError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    for item in companies:
        repo.upsert_from_input(item)

    best = pick_sheet(summaries)
    used = sheet or (best.name if best else "")
    if used:
        repo.set_meta(META_EXCEL_SHEET, used)
    console.print(f"[green]Imported {len(companies)} companies[/green] from {path} [{used}]")
    others = [s for s in summaries if s.name != used and s.usable]
    if others:
        console.print(
            "Other sheets: "
            + ", ".join(s.describe() for s in others)
            + '\nUse [bold]--sheet "<name>"[/bold] to import a different one.'
        )


@app.command()
def run(
    scope: str = typer.Option("pending", "--scope", help="pending | all"),
    headed: bool = typer.Option(False, "--headed", help="Watch the browser work"),
    limit: int = typer.Option(0, "--limit", help="Process at most N companies"),
) -> None:
    """Research and fill applications. Stops before every Submit button."""
    settings, repo = _bootstrap(headed)
    try:
        profile = load_candidate(settings)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    targets = _select(repo, scope)
    if limit > 0:
        targets = targets[:limit]
    if not targets:
        console.print("[yellow]Nothing to process.[/yellow]")
        return

    console.print(f"Processing [bold]{len(targets)}[/bold] companies…")
    runner = PipelineRunner(settings, profile, repo, llm=build_llm(settings.research))
    summary = asyncio.run(runner.run(targets))

    console.print(
        f"\n[green]{summary.ready}[/green] ready to submit · "
        f"[magenta]{summary.email}[/magenta] email · "
        f"[yellow]{summary.manual}[/yellow] manual · "
        f"[dim]{summary.no_match}[/dim] no match · "
        f"[red]{summary.errors}[/red] errors"
    )
    console.print("Open the dashboard to review and confirm: [bold]jobpilot serve[/bold]")


@app.command()
def status() -> None:
    """Print the current status table."""
    _, repo = _bootstrap()
    rows = repo.list_all()
    if not rows:
        console.print("[yellow]No rows yet — run `jobpilot import` first.[/yellow]")
        return

    table = Table(show_lines=False, header_style="bold")
    for column in ("Company", "Role", "Fit", "Status", "Note"):
        table.add_column(column, overflow="fold")
    for row in rows:
        table.add_row(
            row.company,
            row.role_title or "—",
            row.fit.value,
            row.status_label(),
            (row.error_message or "")[:60],
        )
    console.print(table)


@app.command()
def coverage(
    out: Path = typer.Option(None, "--out", "-o", help="Write the markdown to a file"),
) -> None:
    """How much of each form JobPilot actually filled, per ATS.

    Measured from your own runs. Published comparisons quote other tools' numbers; this is
    the one you can put in a README and defend, because it came from forms you filled.
    """
    _, repo = _bootstrap()
    records = records_from(repo.list_all())

    if not records:
        console.print(
            "[yellow]No filled forms yet.[/yellow] Run [bold]jobpilot run[/bold] first — "
            "coverage is measured from real fills, not estimated."
        )
        return

    report = coverage_by_ats(records)
    markdown = report.as_markdown()
    typer.echo(markdown)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        console.print(f"[green]Wrote[/green] {out}")

    thin = [name for name, row in report.by_ats.items() if row.forms < MIN_SAMPLE]
    if thin:
        console.print(
            f"[yellow]{', '.join(sorted(thin))} have fewer than {MIN_SAMPLE} forms each — "
            f"those percentages are anecdotes, not measurements.[/yellow]"
        )


@app.command()
def followups(
    days: int = typer.Option(7, "--days", "-d", help="Silence to wait before chasing"),
    done: int = typer.Option(0, "--done", help="Mark this row id as followed up today"),
) -> None:
    """Applications worth chasing, longest wait first.

    The pipeline's job ends when an application is sent; a job hunt is mostly what happens
    afterwards. This is the part that still matters weeks later.
    """
    _, repo = _bootstrap()

    if done:
        application = repo.get(done)
        if application is None:
            console.print(f"[red]No row with id {done}.[/red]")
            raise typer.Exit(code=1)
        application.followed_up_at = utcnow()
        repo.save(application)
        console.print(f"[green]Marked[/green] {application.company} as followed up today.")
        return

    due = follow_ups_due(repo.list_all(), wait=timedelta(days=days))
    if not due:
        console.print(f"[green]Nothing to chase[/green] — no application has waited {days} days.")
        return

    table = Table(title=f"{len(due)} to follow up")
    table.add_column("id", justify="right")
    table.add_column("Company")
    table.add_column("Role", overflow="fold")
    table.add_column("Waiting", justify="right")
    table.add_column("Nudges", justify="right")
    for item in due:
        table.add_row(
            str(item.application.id or ""),
            item.application.company,
            item.application.role_title or "—",
            f"{item.days_waiting}d",
            str(item.nudges_sent),
        )
    console.print(table)
    console.print("Chased one? [bold]jobpilot followups --done <id>[/bold]")


@app.command()
def export(
    out: Path = typer.Option(Path("data/artifacts/applications-status.xlsx"), "--out", "-o"),
) -> None:
    """Write the status table to .xlsx or .csv."""
    settings, repo = _bootstrap()
    target = settings.resolve(out)
    export_status(repo.list_all(), target)
    console.print(f"[green]Wrote[/green] {target}")


@app.command()
def serve(
    host: str = typer.Option(None, "--host"),
    port: int = typer.Option(None, "--port"),
    headed: bool = typer.Option(False, "--headed", help="Show the browser during runs"),
    reload: bool = typer.Option(
        False, "--reload", help="Restart automatically when the source changes"
    ),
) -> None:
    """Start the dashboard — the only place applications can be submitted."""
    settings, _ = _bootstrap(headed)
    _serve(settings, host, port, open_browser=False, reload=reload)


@app.command()
def start(
    host: str = typer.Option(None, "--host"),
    port: int = typer.Option(None, "--port"),
    headed: bool = typer.Option(False, "--headed", help="Watch the browser work"),
    no_run: bool = typer.Option(False, "--no-run", help="Skip research/fill, just open the UI"),
    rescan: bool = typer.Option(
        False,
        "--rescan",
        help="Also revisit rows that found no role or needed manual work",
    ),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="Open the dashboard"),
    reload: bool = typer.Option(
        False,
        "--reload",
        help="Restart automatically when the source changes (skips the fill pass)",
    ),
) -> None:
    """Import, fill every pending application, then open the dashboard. One command."""
    _use_subprocess_capable_loop()
    settings, repo = _bootstrap(headed)

    profile = load_candidate_if_present(settings)
    if profile is None:
        console.print(
            "[yellow]No profile yet.[/yellow] Opening the dashboard — add your details "
            "under [bold]Profile & files[/bold], then press Run pipeline."
        )
        _serve(settings, host, port, open_browser, autorun=False)
        return

    if not settings.resume_path.exists():
        console.print(
            f"[yellow]No resume at {settings.resume_path}[/yellow] — upload one under "
            "Profile & files, or forms go out without a CV."
        )
    if profile.email.endswith("example.com"):
        console.print(
            "[yellow]Your profile still holds the example email — fix it under "
            "Profile & files before confirming anything.[/yellow]"
        )

    if settings.excel_path.exists():
        try:
            remembered = repo.get_meta(META_EXCEL_SHEET) or None
            companies = read_companies(settings.excel_path, remembered)
            for item in companies:
                repo.upsert_from_input(item)
            console.print(f"Imported [bold]{len(companies)}[/bold] companies")
        except (FileNotFoundError, ExcelFormatError) as exc:
            console.print(f"[yellow]Could not read the workbook:[/yellow] {exc}")
    else:
        console.print(
            f"[yellow]No workbook at {settings.excel_path}[/yellow] — "
            "run `jobpilot init` for a template."
        )

    scope = "retry" if rescan else "pending"
    targets = _select(repo, scope)

    # A crawl that restarts on every file save would fight whoever is editing.
    if reload:
        no_run = True

    if no_run:
        console.print("[dim]Skipping the research/fill pass (--no-run).[/dim]")
    elif targets:
        console.print(
            f"Filling [bold]{len(targets)}[/bold] applications in the background "
            "(nothing is submitted) — the dashboard updates as they finish."
        )
    else:
        _explain_nothing_to_do(repo)

    # Serve first, fill second: crawling 90 careers pages takes minutes, and watching a
    # console while the browser stays shut is the wrong way round.
    _serve(settings, host, port, open_browser, autorun=not no_run, scope=scope, reload=reload)


def _serve(
    settings: Settings,
    host: str | None,
    port: int | None,
    open_browser: bool,
    autorun: bool = False,
    scope: str = "pending",
    reload: bool = False,
) -> None:
    import uvicorn

    from jobpilot.api.app import create_app

    _use_subprocess_capable_loop()
    # Keep settings in step with the overrides so the app logs the address it is on.
    settings.server.host = host or settings.server.host
    settings.server.port = port or settings.server.port
    url = f"http://{settings.server.host}:{settings.server.port}"

    if open_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()

    console.print(f"\nReview and confirm at [bold]{url}[/bold]  (Ctrl+C to stop)")

    if reload:
        # The reloader re-imports in a subprocess, so it needs an import string rather
        # than a built instance. Watching only src/ keeps a screenshot or a database
        # write from triggering a restart mid-review.
        console.print(
            "[dim]Watching src/ — the server restarts when you save. "
            "HTML, CSS and JS are read per request, so those need only a browser refresh."
            "[/dim]"
        )
        uvicorn.run(
            "jobpilot.api.dev:app",
            host=settings.server.host,
            port=settings.server.port,
            log_level="warning",
            reload=True,
            reload_dirs=[str(settings.root / "src")],
        )
        return

    uvicorn.run(
        create_app(settings, autorun=autorun, autorun_scope=scope),
        host=settings.server.host,
        port=settings.server.port,
        log_level="warning",
    )


def _use_subprocess_capable_loop() -> None:
    """Playwright drives browsers through subprocesses, which Windows' selector event
    loop cannot spawn."""
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())


@app.command()
def reset(
    yes: bool = typer.Option(False, "--yes", help="Skip the confirmation prompt"),
) -> None:
    """Clear the local database. Applications already sent to employers are unaffected."""
    _, repo = _bootstrap()
    if not yes and not typer.confirm("Delete all local rows and history?"):
        raise typer.Abort
    repo.delete_all()
    console.print("[green]Local database cleared.[/green]")


@app.command("eval")
def evaluate(
    dataset: Path = typer.Option(None, "--dataset", "-d", help="Labelled postings YAML"),
    research: bool = typer.Option(True, "--research/--no-research", help="Also score the agent"),
    out: Path = typer.Option(None, "--out", "-o", help="Write the markdown report to a file"),
) -> None:
    """Score the keyword classifier — and the research agent — on a labelled set.

    Nothing here touches the pipeline or the database. It exists so any claim about how
    well JobPilot classifies roles can be checked instead of believed.
    """
    settings = load_settings()
    path = dataset or settings.root / "data" / "eval" / "samples.yaml"

    try:
        samples = load_dataset(path)
    except (FileNotFoundError, DatasetError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    async def _score_all() -> list[StrategyResult]:
        results = [
            await run_strategy(KeywordStrategy(RoleClassifier(settings.matching)), samples),
        ]
        if not research:
            return results

        profile = load_candidate_if_present(settings)
        llm = build_llm(settings.research)
        if profile is None:
            console.print("[yellow]Research strategy skipped: no candidate profile.[/yellow]")
        elif llm is None:
            console.print(
                f"[yellow]Research strategy skipped: no model available "
                f"(set {settings.research.api_key_env}).[/yellow]"
            )
        else:
            results.append(
                await run_strategy(
                    ResearchStrategy(
                        llm,
                        profile,
                        max_questions=settings.research.max_questions,
                        min_support=settings.research.min_support,
                    ),
                    samples,
                )
            )
        return results

    results = asyncio.run(_score_all())
    markdown = render_markdown(results, dataset=str(path))
    typer.echo(markdown)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        console.print(f"[green]Wrote[/green] {out}")

    if any("SYNTHETIC" in (s.note or "") for s in samples):
        console.print(
            "[yellow]This dataset contains synthetic samples. "
            "Do not quote these numbers — label real postings first.[/yellow]"
        )


@app.command()
def discover(
    boards: Path = typer.Option(None, "--boards", "-b", help="Board list YAML"),
    role: str = typer.Option("", "--role", "-r", help="e.g. 'SOC Analyst' — filters titles"),
    location: str = typer.Option("", "--location", "-l", help="e.g. India, Bengaluru"),
    sources: str = typer.Option("", "--sources", help="Comma-separated; default all"),
    out: Path = typer.Option(None, "--out", "-o", help="Workbook to write"),
    import_rows: bool = typer.Option(False, "--import", help="Load straight into the database"),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output"),
) -> None:
    """Find live openings for your role across public ATS job boards.

    Reads only public, unauthenticated endpoints. It never signs in to a job board and never
    scrapes one — paste those links with `jobpilot add` instead.
    """
    settings = load_settings()
    board_path = boards or settings.root / "config" / "boards.yaml"

    try:
        board_map = load_boards(board_path)
    except (FileNotFoundError, BoardsError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    names = [n.strip() for n in sources.split(",") if n.strip()] or list(SOURCE_NAMES)

    async def _go() -> DiscoveryReport:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            built = build_sources(names, client)
            return await run_discovery(
                built,
                board_map,
                classifier=RoleClassifier(settings.matching),
                location=location,
                role=role,
            )

    try:
        report = asyncio.run(_go())
    except ValueError as exc:  # an unknown source name
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(
            json.dumps(
                {
                    "fetched": report.fetched,
                    "boards_ok": report.boards_ok,
                    "boards_failed": report.boards_failed,
                    "postings": [
                        {
                            "company": s.posting.company,
                            "title": s.posting.title,
                            "url": s.posting.url,
                            "location": s.posting.location,
                            "fit": str(s.fit),
                            "score": s.score,
                        }
                        for s in report.scored
                    ],
                },
                indent=2,
            )
        )
        return

    console.print(report.summary())
    for label, reason in report.boards_failed.items():
        console.print(f"[yellow]  {label}: {reason}[/yellow]")

    table = Table(title=f"{len(report.scored)} openings")
    table.add_column("Company")
    table.add_column("Role")
    table.add_column("Location")
    table.add_column("Fit")
    for item in report.scored[:50]:
        table.add_row(
            item.posting.company, item.posting.title, item.posting.location, str(item.fit)
        )
    console.print(table)

    target = out or settings.excel_path
    write_workbook(report.scored, target)
    console.print(f"[green]Wrote[/green] {target}")

    if import_rows:
        _, repo = _bootstrap()
        for row in to_company_inputs(report.scored):
            repo.upsert_from_input(row)
        console.print(f"[green]Imported {len(report.scored)} rows[/green]")

    if not report.scored and location:
        console.print(
            f"[yellow]Nothing matched {location!r}. These boards skew to US/EU companies — "
            f"only 4 of Stripe's 553 live postings are in India. Add more board tokens to "
            f"{board_path}, or drop --location to see what is there.[/yellow]"
        )


@app.command()
def browse(
    role: str = typer.Option(..., "--role", "-r", help="e.g. 'SOC Analyst'"),
    location: str = typer.Option("", "--location", "-l", help="e.g. Bengaluru, Karnataka"),
    board: str = typer.Option("indeed", "--board", "-b", help=f"one of: {', '.join(BOARD_NAMES)}"),
    pages: int = typer.Option(3, "--pages", help="How many result pages to read"),
    import_rows: bool = typer.Option(False, "--import", help="Add what it finds to the worklist"),
    yes: bool = typer.Option(False, "--yes", help="Skip the confirmation prompt"),
) -> None:
    """Read a job board in a browser you are signed into.

    For employers who post only on Indeed, where there is no public API to ask. A visible
    browser opens on a saved profile — sign in yourself the first time. It reads the results
    you asked for and submits nothing; found jobs become ordinary rows that still stop at
    Confirm & Submit.
    """
    settings, repo = _bootstrap()

    try:
        target = build_board(board)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    console.print(f"[yellow]{target.terms_note}[/yellow]")
    console.print(
        "[yellow]Automating a signed-in session is against these sites' terms of use, and "
        "the account at risk is yours.[/yellow]"
    )
    if not yes and not typer.confirm(f"Open {board} and search for {role!r}?"):
        raise typer.Abort

    async def _go() -> BrowseResult:
        async with signed_in_browser(settings) as context:
            page = context.pages[0] if context.pages else await context.new_page()
            return await collect_from_board(
                target,
                page,
                role=role,
                location=location,
                classifier=RoleClassifier(settings.matching),
                max_pages=pages,
            )

    result = asyncio.run(_go())

    console.print(result.summary())
    table = Table(title=f"{len(result.scored)} openings on {board}")
    for column in ("Company", "Role", "Location", "Fit"):
        table.add_column(column, overflow="fold")
    for item in result.scored[:50]:
        table.add_row(
            item.posting.company, item.posting.title, item.posting.location, str(item.fit)
        )
    console.print(table)

    if not result.scored:
        console.print(
            "[yellow]Nothing matched. If the window showed a sign-in page or a CAPTCHA, "
            "solve it in that window and run this again — the profile remembers it.[/yellow]"
        )
        return

    if import_rows:
        for row in to_company_inputs(result.scored):
            repo.upsert_from_input(row)
        console.print(
            f"[green]Added {len(result.scored)} rows[/green] — `jobpilot run` fills them."
        )
    else:
        console.print("Nothing saved. Re-run with [bold]--import[/bold] to add these.")


@app.command()
def add(
    url: str = typer.Argument(..., help="A job posting URL you found yourself"),
    company: str = typer.Option("", "--company", "-c", help="Override the employer name"),
) -> None:
    """Add one job you found on LinkedIn, Naukri, Indeed or anywhere else.

    You browse the board; JobPilot only takes the link. It never signs in to a job board,
    which is what keeps your account out of their automation-detection systems.
    """
    _, repo = _bootstrap()
    try:
        row = row_from_url(url, company=company or None)
    except IntakeError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    application = repo.upsert_from_input(row)
    console.print(f"[green]Added[/green] {application.company} — {application.careers_url}")
    console.print("Run [bold]jobpilot run[/bold] to research and fill it.")


#: Rows a re-run should revisit: they were processed but never produced an application.
#: Excludes SUBMITTED (sent), READY_TO_SUBMIT (a good fill worth keeping) and SKIPPED
#: (you said no).
RETRYABLE = frozenset(
    {
        Status.PENDING,
        Status.ERROR,
        Status.NO_MATCH,
        Status.NEEDS_MANUAL,
        Status.EMAIL_MANUAL,
    }
)


def _explain_nothing_to_do(repo: ApplicationRepository) -> None:
    """Say why there is nothing to fill, rather than starting up and looking broken.

    After a run every row has a verdict, so a plain re-run has no pending work — which
    reads as "start did nothing" unless we spell out what is actually sitting there.
    """
    counts = repo.status_counts()
    retryable = sum(counts.get(s.value, 0) for s in RETRYABLE)
    if not counts:
        console.print("[dim]No companies imported yet — upload your list in the dashboard.[/dim]")
        return

    console.print(
        "[dim]Nothing pending.[/dim] Current rows: "
        + ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in sorted(counts.items()))
    )
    if retryable:
        console.print(
            f"[yellow]{retryable}[/yellow] of them found no role or needed manual work. "
            "Re-run those with [bold].\\start.ps1 -Rescan[/bold] "
            "(or pick 'Rows that produced nothing' in the dashboard)."
        )


def _select(repo: ApplicationRepository, scope: str) -> list[Application]:
    rows = repo.list_all()
    if scope == "all":
        return [r for r in rows if r.status is not Status.SUBMITTED]
    if scope == "retry":
        return [r for r in rows if r.status in RETRYABLE]
    return [r for r in rows if r.status in {Status.PENDING, Status.ERROR}]


def main() -> None:
    app()


if __name__ == "__main__":
    main()
