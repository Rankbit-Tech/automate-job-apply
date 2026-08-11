"""Dashboard API tests, focused on the confirm gate and on not trusting paths."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from jobpilot.api.app import create_app
from jobpilot.config import Settings
from jobpilot.io_.excel import create_template
from jobpilot.models import CompanyInput, FillPlan, LocatorSpec, Status
from jobpilot.store.repository import ApplicationRepository

CANDIDATE_YAML = """
first_name: Jay
last_name: Rathod
email: jay@example.com
phone: "+919000000000"
current_location: "Ahmedabad, Gujarat, India"
experience_years: 2
experience_months: 4
notice_period: "30 days"
expected_salary: "8 LPA"
"""


def seed_workbook(path: Path) -> Path:
    """The shipped template is headers-only; tests need rows to import."""
    create_template(path)
    workbook = load_workbook(path)
    workbook.active.append(["Acme Security", "Pune", "https://acme.example/careers", ""])
    workbook.active.append(["Globex Cyber", "Remote", "https://globex.example/jobs", ""])
    workbook.save(path)
    return path


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    settings.candidate_path.parent.mkdir(parents=True, exist_ok=True)
    settings.candidate_path.write_text(CANDIDATE_YAML, encoding="utf-8")
    seed_workbook(settings.excel_path)
    with TestClient(create_app(settings)) as test_client:
        test_client.settings = settings  # type: ignore[attr-defined]
        yield test_client


def _ready_row(settings: Settings) -> int:
    repo = ApplicationRepository(settings.db_path)
    app = repo.upsert_from_input(
        CompanyInput(row_index=2, company="Acme", careers_url="https://acme.example/careers")
    )
    assert app.id is not None
    app.status = Status.READY_TO_SUBMIT
    app.role_title = "SOC Analyst"
    app.fill_plan = FillPlan(
        form_url="https://acme.example/apply",
        submit=LocatorSpec(strategy="css", value="#submit_app"),
    )
    repo.save(app)
    return app.id


def test_summary_reports_the_candidate_and_config(client: TestClient) -> None:
    body = client.get("/api/summary").json()
    assert body["candidate"]["name"] == "Jay Rathod"
    assert body["excel_exists"] is True
    assert body["resume_exists"] is False
    assert body["running"] is False


def test_index_page_renders(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Confirm All Ready" in response.text


def test_import_then_list(client: TestClient) -> None:
    imported = client.post("/api/import").json()
    assert imported["imported"] == 2

    rows = client.get("/api/applications").json()
    assert {r["company"] for r in rows} == {"Acme Security", "Globex Cyber"}
    assert all(r["status"] == "pending" for r in rows)


def test_import_reports_a_missing_workbook(client: TestClient) -> None:
    """In the browser the fix is an upload, not a shell command — see
    test_api_import_guidance.py for the wording this endpoint owes a dashboard user."""
    client.settings.excel_path.unlink()  # type: ignore[attr-defined]
    response = client.post("/api/import")
    assert response.status_code == 400
    assert "Profile & files" in response.json()["detail"]


class TestConfirmGate:
    def test_submit_without_confirmation_is_rejected(self, client: TestClient) -> None:
        app_id = _ready_row(client.settings)  # type: ignore[attr-defined]
        response = client.post(f"/api/applications/{app_id}/submit", json={"confirm": False})
        assert response.status_code == 400
        assert "explicit human confirmation" in response.json()["detail"]

    def test_empty_body_is_rejected(self, client: TestClient) -> None:
        app_id = _ready_row(client.settings)  # type: ignore[attr-defined]
        assert client.post(f"/api/applications/{app_id}/submit").status_code == 400

    def test_batch_without_confirmation_is_rejected(self, client: TestClient) -> None:
        app_id = _ready_row(client.settings)  # type: ignore[attr-defined]
        response = client.post(
            "/api/applications/submit-batch", json={"confirm": False, "ids": [app_id]}
        )
        assert response.status_code == 400

    def test_batch_needs_explicit_ids(self, client: TestClient) -> None:
        response = client.post("/api/applications/submit-batch", json={"confirm": True, "ids": []})
        assert response.status_code == 400

    def test_a_row_that_is_not_ready_is_never_submitted(self, client: TestClient) -> None:
        client.post("/api/import")
        pending_id = client.get("/api/applications").json()[0]["id"]

        body = client.post(
            f"/api/applications/{pending_id}/submit", json={"confirm": True}
        ).json()
        assert body["ok"] is False
        assert "not ready to submit" in body["message"]
        assert body["status"] == "pending"

    def test_unknown_row_is_a_404(self, client: TestClient) -> None:
        assert client.post("/api/applications/9999/submit", json={"confirm": True}).status_code == 404


def test_artifact_route_refuses_path_traversal(client: TestClient) -> None:
    assert client.get("/api/artifacts/../../config/candidate.yaml").status_code == 404
    assert client.get("/api/artifacts/nothing-here.png").status_code == 404


def test_artifact_route_serves_files_inside_the_artifacts_dir(client: TestClient) -> None:
    settings: Settings = client.settings  # type: ignore[attr-defined]
    target = settings.artifacts_dir / "acme" / "shot.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"\x89PNG\r\n\x1a\n")
    assert client.get("/api/artifacts/acme/shot.png").status_code == 200


class TestRetryScope:
    """After a run every row has a verdict, so plain `start` has nothing pending and
    looks broken — and improvements to matching never reach the decided rows."""

    def _seed(self, client: TestClient) -> dict[str, int]:
        client.post("/api/import")
        repo = ApplicationRepository(client.settings.db_path)  # type: ignore[attr-defined]
        rows = repo.list_all()
        assert len(rows) == 2
        ids = {}
        for row, status in zip(rows, [Status.NO_MATCH, Status.SUBMITTED], strict=True):
            assert row.id is not None
            repo.set_status(row.id, status)
            ids[status.value] = row.id
        return ids

    def test_pending_scope_ignores_decided_rows(self, client: TestClient) -> None:
        self._seed(client)
        body = client.post("/api/run", json={"scope": "pending"}).json()
        assert body["started"] is False  # nothing pending — this is the "looks broken" case

    def test_retry_scope_picks_up_rows_that_produced_nothing(self, client: TestClient) -> None:
        self._seed(client)
        body = client.post("/api/run", json={"scope": "retry"}).json()
        assert body["started"] is True
        assert body["queued"] == 1  # the no_match row, not the submitted one

    def test_retry_never_touches_a_submitted_row(self, client: TestClient) -> None:
        ids = self._seed(client)
        client.post("/api/run", json={"scope": "retry"})
        repo = ApplicationRepository(client.settings.db_path)  # type: ignore[attr-defined]
        assert repo.get(ids["submitted"]).status is Status.SUBMITTED  # type: ignore[union-attr]

    def test_retry_leaves_a_good_fill_alone(self, client: TestClient) -> None:
        """A ready-to-submit row is valuable output; re-running could only lose it."""
        app_id = _ready_row(client.settings)  # type: ignore[attr-defined]
        body = client.post("/api/run", json={"scope": "retry"}).json()
        queued_ids = {a.id for a in ApplicationRepository(
            client.settings.db_path  # type: ignore[attr-defined]
        ).list_all() if a.status is Status.READY_TO_SUBMIT}
        assert app_id in queued_ids
        assert body["started"] is False


def test_run_with_nothing_to_do(client: TestClient) -> None:
    body = client.post("/api/run", json={"scope": "pending"}).json()
    assert body["started"] is False


class TestAutorun:
    """`jobpilot start` serves the page first and fills in the background."""

    def test_no_pending_rows_means_no_background_run(self, tmp_path: Path) -> None:
        settings = Settings(root=tmp_path)
        settings.ensure_dirs()
        settings.candidate_path.parent.mkdir(parents=True, exist_ok=True)
        settings.candidate_path.write_text(CANDIDATE_YAML, encoding="utf-8")

        with TestClient(create_app(settings, autorun=True)) as fresh:
            assert fresh.get("/api/summary").json()["running"] is False

    def test_pending_rows_without_a_profile_do_not_start_a_run(self, tmp_path: Path) -> None:
        settings = Settings(root=tmp_path)
        settings.ensure_dirs()
        ApplicationRepository(settings.db_path).upsert_from_input(
            CompanyInput(row_index=2, company="Acme", careers_url="https://acme.example/careers")
        )

        with TestClient(create_app(settings, autorun=True)) as fresh:
            summary = fresh.get("/api/summary").json()
            assert summary["running"] is False
            assert summary["profile_configured"] is False


def test_export_returns_a_workbook(client: TestClient) -> None:
    client.post("/api/import")
    response = client.get("/api/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxml")


def test_skip_and_reset(client: TestClient) -> None:
    client.post("/api/import")
    row_id = client.get("/api/applications").json()[0]["id"]

    client.post(f"/api/applications/{row_id}/skip")
    assert _status_of(client, row_id) == "skipped"

    client.post(f"/api/applications/{row_id}/reset")
    assert _status_of(client, row_id) == "pending"


def test_submitted_rows_cannot_be_reset(client: TestClient) -> None:
    app_id = _ready_row(client.settings)  # type: ignore[attr-defined]
    repo = ApplicationRepository(client.settings.db_path)  # type: ignore[attr-defined]
    repo.set_status(app_id, Status.SUBMITTED)
    assert client.post(f"/api/applications/{app_id}/reset").status_code == 400


def _status_of(client: TestClient, row_id: int) -> str:
    rows = client.get("/api/applications").json()
    return next(r["status"] for r in rows if r["id"] == row_id)


def test_static_assets_are_served(client: TestClient) -> None:
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/profile.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


class TestProfileFromTheUI:
    VALID = {
        "first_name": "Jay",
        "last_name": "Rathod",
        "email": "jay.rathod@gmail.com",
        "phone": "+91 90000 00000",
        "current_location": "Ahmedabad, Gujarat, India",
        "experience_years": 2,
        "experience_months": 4,
        "current_salary": "4.8 LPA",
        "expected_salary": "8 LPA",
        "notice_period": "30 days",
        "linkedin_url": "linkedin.com/in/jay",
        "github_url": None,
        "portfolio_url": None,
        "cover_letter": "SOC analyst\nwith DFIR experience.",
        "screening_answers": {"willing to relocate": "Yes"},
    }

    def test_the_example_email_is_flagged_as_a_placeholder(self, client: TestClient) -> None:
        assert client.get("/api/summary").json()["profile_placeholder"] is True

        client.put("/api/profile", json=self.VALID)
        assert client.get("/api/summary").json()["profile_placeholder"] is False

    def test_get_returns_the_current_profile(self, client: TestClient) -> None:
        body = client.get("/api/profile").json()
        assert body["configured"] is True
        assert body["profile"]["first_name"] == "Jay"
        assert body["resume"]["exists"] is False

    def test_put_saves_to_yaml_and_takes_effect_immediately(self, client: TestClient) -> None:
        response = client.put("/api/profile", json=self.VALID)
        assert response.status_code == 200

        settings: Settings = client.settings  # type: ignore[attr-defined]
        saved = yaml.safe_load(settings.candidate_path.read_text(encoding="utf-8"))
        assert saved["email"] == "jay.rathod@gmail.com"
        assert saved["screening_answers"] == {"willing to relocate": "Yes"}
        # Multi-line text stays readable in the file people may still hand-edit.
        assert "|" in settings.candidate_path.read_text(encoding="utf-8")

        assert client.get("/api/summary").json()["candidate"]["email"] == "jay.rathod@gmail.com"

    def test_bare_linkedin_host_gets_a_scheme(self, client: TestClient) -> None:
        client.put("/api/profile", json=self.VALID)
        stored = client.get("/api/profile").json()["profile"]
        assert stored["linkedin_url"] == "https://linkedin.com/in/jay"

    @pytest.mark.parametrize(
        "field,value",
        [("email", "not-an-email"), ("first_name", "   "), ("experience_months", 13)],
    )
    def test_bad_input_is_rejected(self, client: TestClient, field: str, value: object) -> None:
        response = client.put("/api/profile", json={**self.VALID, field: value})
        assert response.status_code == 422

    def test_a_missing_profile_still_serves_the_dashboard(self, tmp_path: Path) -> None:
        settings = Settings(root=tmp_path)
        settings.ensure_dirs()
        with TestClient(create_app(settings)) as fresh:
            summary = fresh.get("/api/summary").json()
            assert summary["profile_configured"] is False
            assert fresh.get("/").status_code == 200
            # …and refuses to run until the details exist.
            assert fresh.post("/api/run", json={"scope": "all"}).status_code == 400


class TestFileUploads:
    def test_resume_upload(self, client: TestClient) -> None:
        response = client.post(
            "/api/resume", files={"file": ("cv.pdf", b"%PDF-1.7\nhello", "application/pdf")}
        )
        assert response.status_code == 200

        settings: Settings = client.settings  # type: ignore[attr-defined]
        assert settings.resume_path.read_bytes().startswith(b"%PDF")
        assert client.get("/api/summary").json()["resume_exists"] is True

    def test_a_renamed_non_pdf_is_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/api/resume", files={"file": ("cv.pdf", b"PK\x03\x04 not a pdf", "application/pdf")}
        )
        assert response.status_code == 400
        assert "not a real PDF" in response.json()["detail"]

    def test_wrong_extension_is_rejected(self, client: TestClient) -> None:
        response = client.post("/api/resume", files={"file": ("cv.docx", b"%PDF-1.7")})
        assert response.status_code == 400

    def test_empty_file_is_rejected(self, client: TestClient) -> None:
        assert client.post("/api/resume", files={"file": ("cv.pdf", b"")}).status_code == 400

    def test_a_multi_sheet_workbook_picks_the_careers_tab(
        self, client: TestClient, tmp_path: Path
    ) -> None:
        """The 500 that started this: sheet 0 was a README and the import blew up."""
        source = tmp_path / "real.xlsx"
        workbook = Workbook()
        readme = workbook.active
        readme.title = "READ ME"
        readme.append(["Job search workbook"])
        openings = workbook.create_sheet("Board Searches")
        openings.append(["#", "Role", "Search Link"])
        for i in range(5):
            openings.append([i, "SOC", f"https://in.indeed.com/jobs?q=soc{i}"])
        targets = workbook.create_sheet("Target Companies")
        targets.append(["#", "Company", "Careers Link"])
        for i in range(3):
            targets.append([i, f"Real Co {i}", f"https://real{i}.example/careers"])
        workbook.save(source)

        result = client.post(
            "/api/workbook", files={"file": ("real.xlsx", source.read_bytes())}
        ).json()
        assert result["sheet"] == "Target Companies"
        assert result["imported"] == 3
        assert {s["name"] for s in result["sheets"]} == {
            "READ ME",
            "Board Searches",
            "Target Companies",
        }

    def test_switching_sheets_replaces_the_list(self, client: TestClient) -> None:
        client.post("/api/import")
        first = client.get("/api/applications").json()
        assert len(first) == 2

        # Mark one submitted; it must survive the switch.
        repo = ApplicationRepository(client.settings.db_path)  # type: ignore[attr-defined]
        repo.set_status(first[0]["id"], Status.SUBMITTED)

        settings: Settings = client.settings  # type: ignore[attr-defined]
        workbook = load_workbook(settings.excel_path)
        other = workbook.create_sheet("Other List")
        other.append(["Company", "Careers Page URL"])
        other.append(["Third Co", "https://third.example/careers"])
        workbook.save(settings.excel_path)

        result = client.post("/api/import", json={"sheet": "Other List"}).json()
        assert result["sheet"] == "Other List"

        companies = {r["company"] for r in client.get("/api/applications").json()}
        assert "Third Co" in companies
        assert first[0]["company"] in companies  # submitted row kept
        assert first[1]["company"] not in companies  # unsubmitted row from the old tab gone

    def test_workbook_upload_imports_immediately(self, client: TestClient, tmp_path: Path) -> None:
        source = seed_workbook(tmp_path / "mine.xlsx")
        response = client.post(
            "/api/workbook", files={"file": ("mine.xlsx", source.read_bytes())}
        )
        assert response.status_code == 200
        assert response.json()["imported"] == 2
        assert len(client.get("/api/applications").json()) == 2
