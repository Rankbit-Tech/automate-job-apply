"""Request/response shapes for the dashboard API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from jobpilot.models import Application


class SubmitRequest(BaseModel):
    """Body of a Confirm & Submit click.

    `confirm` must be true. It is redundant with the endpoint itself by design: a
    mis-fired request without an explicit human confirmation is rejected rather than
    submitted.
    """

    confirm: bool = False
    note: str = ""


class BatchSubmitRequest(SubmitRequest):
    ids: list[int] = Field(default_factory=list)


class ImportRequest(BaseModel):
    """`sheet` is None on the first import; the dashboard sends it when you pick a tab."""

    sheet: str | None = None


class RunRequest(BaseModel):
    scope: Literal["pending", "retry", "all", "selected"] = "pending"
    ids: list[int] = Field(default_factory=list)


class FromUrlRequest(BaseModel):
    """A job link the user found themselves on a board JobPilot will not automate."""

    url: str
    company: str | None = None
    location: str | None = None


class ClearRequest(BaseModel):
    """Body of a destructive request.

    `confirm` is redundant with the DELETE verb by design, for the same reason submission
    carries one: a request that arrives without a deliberate human behind it is refused
    rather than obeyed.
    """

    confirm: bool = False
    #: Applications already sent are a record. Losing them means applying twice.
    keep_submitted: bool = True


class BulkItem(BaseModel):
    """A posting we already know something about, e.g. one a search returned."""

    url: str
    company: str | None = None
    location: str | None = None


class BulkUrlRequest(BaseModel):
    """Many postings at once.

    `urls` is for a pasted block, where all we have is the link. `items` is for search
    results, where the board already told us the company and location — re-deriving those
    from the URL would be a downgrade.
    """

    urls: list[str] = Field(default_factory=list)
    items: list[BulkItem] = Field(default_factory=list)


class DiscoverRequest(BaseModel):
    """A job search. Both filters are optional; empty means 'do not filter on this'."""

    role: str = ""
    location: str = ""
    sources: list[str] = Field(default_factory=list)


class ApplicationRow(BaseModel):
    """One dashboard row, flattened for the UI."""

    id: int
    company: str
    location: str | None
    careers_url: str
    role_title: str | None
    role_url: str | None
    fit: str
    status: str
    status_label: str
    channel: str
    can_submit: bool
    has_screenshot: bool
    has_email_draft: bool
    fields_filled: int
    fields_total: int
    unfilled_required: list[str]
    matched_keywords: list[str]
    error_message: str | None
    notes: list[str]
    attempts: int
    updated_at: str
    submitted_at: str | None

    #: Enough to render a badge. The dossier itself is only sent on the detail endpoint,
    #: because the grid refreshes on a timer and an evidence list per row is a lot of JSON.
    has_research: bool = False
    research_fit: str | None = None
    research_confidence: float | None = None
    research_degraded: bool = False

    @classmethod
    def from_application(cls, app: Application) -> ApplicationRow:
        plan = app.fill_plan
        research = app.research
        verdict = research.verdict if research else None
        return cls(
            has_research=research is not None,
            research_fit=verdict.fit.value if verdict else None,
            research_confidence=verdict.confidence if verdict else None,
            research_degraded=bool(research and research.degraded),
            id=app.id or 0,
            company=app.company,
            location=app.location,
            careers_url=app.careers_url,
            role_title=app.role_title,
            role_url=app.role_url,
            fit=app.fit.value,
            status=app.status.value,
            status_label=app.status_label(),
            channel=app.channel.value,
            can_submit=app.can_submit,
            has_screenshot=bool(app.screenshot_path or app.submitted_screenshot_path),
            has_email_draft=app.email_draft is not None,
            fields_filled=sum(1 for a in plan.actions if a.applied) if plan else 0,
            fields_total=len(plan.actions) if plan else 0,
            unfilled_required=plan.unfilled_required if plan else [],
            matched_keywords=app.matched_keywords,
            error_message=app.error_message,
            notes=app.notes[-4:],
            attempts=app.attempts,
            updated_at=app.updated_at.isoformat(),
            submitted_at=app.submitted_at.isoformat() if app.submitted_at else None,
        )


class SubmitResponse(BaseModel):
    id: int
    ok: bool
    message: str
    status: str


class BatchSubmitResponse(BaseModel):
    submitted: int
    failed: int
    results: list[SubmitResponse]
