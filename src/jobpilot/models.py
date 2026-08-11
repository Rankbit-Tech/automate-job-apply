"""Domain model for the whole pipeline.

Everything that crosses a boundary (browser -> store -> API -> UI) is one of these
types. They are deliberately serialisable: a run can die halfway and the dashboard
still has enough on disk to replay a form and submit it later.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
_PLACEHOLDER_RE = re.compile(r"\{(company|role|location)\}", re.IGNORECASE)


def _fill_placeholders(text: str, context: dict[str, str]) -> str:
    """Substitute {company} / {role} / {location}, leaving unknown ones untouched."""

    def replace(match: re.Match[str]) -> str:
        value = context.get(match.group(1).casefold())
        return value if value else match.group(0)

    return _PLACEHOLDER_RE.sub(replace, text)


def utcnow() -> datetime:
    """Timezone-aware now(). Used everywhere so timestamps compare correctly."""
    return datetime.now(UTC)


# --------------------------------------------------------------------------------------
# Enums
# --------------------------------------------------------------------------------------


class FitLevel(StrEnum):
    HIGH = "high"
    STRETCH = "stretch"
    NONE = "none"


class Channel(StrEnum):
    """How this employer accepts applications."""

    FORM = "form"
    EMAIL = "email"
    MANUAL = "manual"
    UNKNOWN = "unknown"


class Status(StrEnum):
    """Lifecycle of one company row.

    Only READY_TO_SUBMIT rows expose a Confirm & Submit button, and only a human
    click moves READY_TO_SUBMIT -> SUBMITTED.
    """

    PENDING = "pending"  # not processed yet
    RUNNING = "running"  # pipeline is working on it right now
    READY_TO_SUBMIT = "ready_to_submit"  # form filled, screenshot taken, awaiting human
    SUBMITTING = "submitting"  # human confirmed; replay + submit in flight
    SUBMITTED = "submitted"  # done
    NO_MATCH = "no_match"  # no relevant opening found
    EMAIL_MANUAL = "email_manual"  # draft written, human must send it
    NEEDS_MANUAL = "needs_manual"  # captcha / login / broken — human applies directly
    ERROR = "error"  # unexpected failure, see error_message
    SKIPPED = "skipped"  # deliberately not processed (e.g. already submitted)

    @property
    def is_terminal(self) -> bool:
        return self in {Status.SUBMITTED, Status.NO_MATCH, Status.SKIPPED}

    @property
    def is_actionable_by_human(self) -> bool:
        return self in {Status.READY_TO_SUBMIT, Status.EMAIL_MANUAL, Status.NEEDS_MANUAL}


class ApplyRoute(StrEnum):
    """Where a job board posting actually wants you to apply.

    The distinction decides whether JobPilot can help at all. Measured on 16 live Indeed
    postings for security roles in Bengaluru: 56% company_site, 38% platform.
    """

    #: The board hands you off to the employer's own site or ATS. JobPilot fills these.
    COMPANY_SITE = "company_site"
    #: The board hosts the application itself and wants your account there. You do these.
    PLATFORM = "platform"
    UNKNOWN = "unknown"


class BlockReason(StrEnum):
    CAPTCHA = "captcha"
    LOGIN_REQUIRED = "login_required"
    ACCOUNT_REQUIRED = "account_required"
    OTP_REQUIRED = "otp_required"
    BROKEN_LINK = "broken_link"
    NO_FORM_FOUND = "no_form_found"
    UNSUPPORTED_WIDGET = "unsupported_widget"
    NAVIGATION_FAILED = "navigation_failed"


# --------------------------------------------------------------------------------------
# Candidate + input
# --------------------------------------------------------------------------------------


class CandidateProfile(BaseModel):
    """The human. Values are typed verbatim into forms."""

    model_config = ConfigDict(extra="forbid")

    first_name: str
    last_name: str
    email: str
    phone: str
    current_location: str

    experience_years: int = 0
    experience_months: int = Field(default=0, ge=0, le=11)

    current_company: str | None = None
    current_title: str | None = None

    current_salary: str | None = None
    expected_salary: str | None = None
    notice_period: str | None = None

    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None

    cover_letter: str | None = None
    screening_answers: dict[str, str] = Field(default_factory=dict)

    @field_validator("first_name", "last_name", "phone", "current_location")
    @classmethod
    def _required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("this field is required")
        return value

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        value = value.strip()
        if not _EMAIL_RE.match(value):
            raise ValueError("enter a valid email address")
        return value

    @field_validator("linkedin_url", "github_url", "portfolio_url", mode="before")
    @classmethod
    def _blank_url_is_none(cls, value: str | None) -> str | None:
        """The profile form posts empty strings; treat them as 'not provided'."""
        if value is None:
            return None
        value = str(value).strip()
        if not value:
            return None
        return value if value.startswith(("http://", "https://")) else f"https://{value}"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def total_experience_decimal(self) -> str:
        """'2.4' style, which is what most Indian ATS forms expect."""
        return f"{self.experience_years}.{self.experience_months}"

    def screening_answer_for(
        self, question: str, context: dict[str, str] | None = None
    ) -> str | None:
        """Longest-substring match so 'notice period (days)' hits 'notice period'.

        The answer may contain {company} and {role}; they are filled from the posting
        being applied to, which is what makes a "Why us?" answer usable rather than
        obviously generic.
        """
        q = question.casefold()
        ctx = context or {}
        best: tuple[int, str] | None = None
        for needle, answer in self.screening_answers.items():
            # Placeholders work in the key too, so "why {company}" matches the question
            # "Why SentinelOne specifically?" once the employer is known.
            n = _fill_placeholders(needle, ctx).casefold()
            if n and n in q and (best is None or len(n) > best[0]):
                best = (len(n), answer)
        if best is None:
            return None
        return _fill_placeholders(best[1], ctx)


class CompanyInput(BaseModel):
    """One row of the input workbook."""

    model_config = ConfigDict(extra="ignore")

    row_index: int
    company: str
    location: str | None = None
    careers_url: str
    notes: str | None = None

    @field_validator("careers_url")
    @classmethod
    def _require_scheme(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("careers_url is empty")
        if not v.startswith(("http://", "https://")):
            v = "https://" + v
        return v


# --------------------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------------------


class JobMatch(BaseModel):
    """A specific opening found on a careers site."""

    title: str
    url: str
    fit: FitLevel
    score: float = 0.0
    matched_keywords: list[str] = Field(default_factory=list)
    location: str | None = None
    reason: str = ""


# --------------------------------------------------------------------------------------
# Form filling
# --------------------------------------------------------------------------------------

LocatorStrategy = Literal["css", "label", "placeholder", "role", "text", "test_id"]
ActionKind = Literal["fill", "select", "check", "uncheck", "upload", "radio", "click"]


class LocatorSpec(BaseModel):
    """A durable way to re-find one control on a later page load.

    We prefer attribute-based CSS (`[name="email"]`) over positional paths because the
    Confirm & Submit step re-opens the page from scratch, possibly hours later.
    """

    strategy: LocatorStrategy
    value: str
    role_name: str | None = None  # only for strategy="role"
    frame_selector: str | None = None  # css of the <iframe> the control lives in
    nth: int = 0  # disambiguates when a selector matches several nodes

    def describe(self) -> str:
        base = f"{self.strategy}={self.value!r}"
        if self.role_name:
            base += f" name={self.role_name!r}"
        if self.frame_selector:
            base += f" in frame {self.frame_selector!r}"
        return base


class FieldAction(BaseModel):
    """One thing to do to the form. Never a submit — see FillPlan.submit."""

    field_key: str  # canonical key, e.g. "email"
    kind: ActionKind
    locator: LocatorSpec
    value: str | None = None
    label_text: str | None = None
    required: bool = False
    applied: bool = False
    error: str | None = None


class FillPlan(BaseModel):
    """Everything needed to reconstruct the filled form on a fresh page load.

    This is the artefact the dashboard replays when a human confirms. It contains a
    `submit` locator but nothing in the fill path ever clicks it.
    """

    form_url: str
    actions: list[FieldAction] = Field(default_factory=list)
    submit: LocatorSpec | None = None
    ats: str = "generic"
    frame_selector: str | None = None
    unfilled_required: list[str] = Field(default_factory=list)
    resume_uploaded: bool = False
    notes: list[str] = Field(default_factory=list)

    #: Minimum real fields before a form without a resume upload counts as an application.
    #: A contact-us box has a name, an email and a message — three is not enough.
    MIN_FIELDS_WITHOUT_RESUME: ClassVar[int] = 4

    @property
    def looks_like_an_application(self) -> bool:
        """Whether this form is plausibly a job application rather than a newsletter box.

        Four real rows once reached "Ready to submit" without being applications at all: a
        product page with zero fields, a blog search box, a newsletter form, and a services
        page whose "Enter your mail" input received a person's name. The cost is not a
        wasted run — the human is shown a screenshot, told it is ready, and clicks Confirm
        believing they applied.

        A resume upload is the strongest single signal, because newsletters do not ask for
        a CV. Without one, it takes several genuinely filled fields.
        """
        filled = [a for a in self.actions if a.applied]

        # A label containing braces or a semicolon-separated declaration is scraped CSS,
        # not a caption a human wrote. One of those on a form means the scan is confused.
        if any("{" in (a.label_text or "") or "}" in (a.label_text or "") for a in self.actions):
            return False

        if self.resume_uploaded:
            return len(filled) >= 2
        return len(filled) >= self.MIN_FIELDS_WITHOUT_RESUME

    @property
    def is_submittable(self) -> bool:
        return (
            self.submit is not None
            and not self.unfilled_required
            and self.looks_like_an_application
        )

    def summary(self) -> str:
        filled = sum(1 for a in self.actions if a.applied)
        return f"{filled}/{len(self.actions)} fields filled on {self.ats} form"


class EmailDraft(BaseModel):
    """Drafted, never sent."""

    to: str
    cc: list[str] = Field(default_factory=list)
    subject: str
    body: str
    source_url: str
    attachment_hint: str = "Attach your resume PDF before sending."

    def as_mailto(self) -> str:
        """A mailto: link the dashboard can open in the user's mail client."""
        from urllib.parse import quote

        parts = [f"subject={quote(self.subject)}", f"body={quote(self.body)}"]
        if self.cc:
            parts.append(f"cc={quote(','.join(self.cc))}")
        return f"mailto:{self.to}?" + "&".join(parts)


class SubmitOutcome(BaseModel):
    """Result of the one and only submit path."""

    ok: bool
    message: str
    confirmation_text: str | None = None
    final_url: str | None = None
    screenshot_before: str | None = None
    screenshot_after: str | None = None
    submitted_at: datetime | None = None


# --------------------------------------------------------------------------------------
# Research
# --------------------------------------------------------------------------------------


class Evidence(BaseModel):
    """One retrieved snippet. The agent may reason from these and from nothing else."""

    id: str
    url: str
    snippet: str
    title: str | None = None
    retrieved_at: datetime = Field(default_factory=utcnow)


class Claim(BaseModel):
    """A single assertion the model made, and the evidence it says backs it up."""

    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class FitVerdict(BaseModel):
    """What the research agent concluded, after ungrounded claims were removed.

    `confidence` is capped by the share of the model's own claims that survived the
    citation check, so a verdict built on invented reasoning cannot present as certain.
    """

    fit: FitLevel
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    summary: str = ""
    claims: list[Claim] = Field(default_factory=list)

    @property
    def is_grounded(self) -> bool:
        return bool(self.claims)


class RejectedClaim(BaseModel):
    """Something the model asserted that the evidence did not back up. Kept on purpose:
    the dashboard shows it, because what the agent got wrong is worth seeing."""

    text: str
    reason: str


class ResearchDossier(BaseModel):
    """Everything one research pass produced, including how and why it fell short."""

    model_config = ConfigDict(extra="ignore")

    company: str
    role_title: str
    role_url: str | None = None

    questions: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    verdict: FitVerdict | None = None
    rejected_claims: list[RejectedClaim] = Field(default_factory=list)

    degraded: bool = False
    degraded_reason: str | None = None

    model: str = ""
    prompt_version: str = ""
    llm_calls: int = 0
    #: How many assessment attempts it took. More than one means the first was ungrounded.
    rounds: int = 0
    created_at: datetime = Field(default_factory=utcnow)

    @property
    def is_usable(self) -> bool:
        """True only when a verdict exists and every surviving claim is cited."""
        return self.verdict is not None and self.verdict.is_grounded


# --------------------------------------------------------------------------------------
# The persisted row
# --------------------------------------------------------------------------------------


class Application(BaseModel):
    """One dashboard row. Mirrors the `applications` table."""

    model_config = ConfigDict(extra="ignore")

    id: int | None = None
    company: str
    location: str | None = None
    careers_url: str
    row_index: int = 0

    status: Status = Status.PENDING
    channel: Channel = Channel.UNKNOWN
    fit: FitLevel = FitLevel.NONE

    role_title: str | None = None
    role_url: str | None = None
    matched_keywords: list[str] = Field(default_factory=list)

    fill_plan: FillPlan | None = None
    email_draft: EmailDraft | None = None
    block_reason: BlockReason | None = None
    #: None whenever research was off, unavailable, or never reached this row.
    research: ResearchDossier | None = None

    screenshot_path: str | None = None
    submitted_screenshot_path: str | None = None
    page_html_path: str | None = None

    error_message: str | None = None
    attempts: int = 0
    notes: list[str] = Field(default_factory=list)

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    processed_at: datetime | None = None
    submitted_at: datetime | None = None
    #: When you last chased this one. None means you never have.
    followed_up_at: datetime | None = None

    @property
    def can_submit(self) -> bool:
        """A row is submittable only when a human-confirmable plan exists."""
        return (
            self.status is Status.READY_TO_SUBMIT
            and self.fill_plan is not None
            and self.fill_plan.submit is not None
        )

    def status_label(self) -> str:
        if self.status is Status.SUBMITTED and self.submitted_at:
            return f"Submitted {self.submitted_at:%Y-%m-%d %H:%M}"
        return _STATUS_LABELS[self.status]


_STATUS_LABELS: dict[Status, str] = {
    Status.PENDING: "Pending",
    Status.RUNNING: "Processing…",
    Status.READY_TO_SUBMIT: "Ready to submit",
    Status.SUBMITTING: "Submitting…",
    Status.SUBMITTED: "Submitted",
    Status.NO_MATCH: "No matching role",
    Status.EMAIL_MANUAL: "Email — needs manual send",
    Status.NEEDS_MANUAL: "Needs manual application",
    Status.ERROR: "Error",
    Status.SKIPPED: "Skipped",
}
