"""Map a scanned control to a canonical field, and a canonical field to a value.

Rule order is load-bearing: "first name" must win before the generic "name" rule, and
"expected ctc" before any bare salary rule. Anything we cannot confidently identify is
left blank on purpose — a wrong value in a real application is worse than a gap the
dashboard tells you about.
"""

from __future__ import annotations

import re

from jobpilot.browser.form_scan import Control
from jobpilot.models import CandidateProfile

# Canonical field keys
RESUME = "resume"
COVER_LETTER_FILE = "cover_letter_file"
FIRST_NAME = "first_name"
LAST_NAME = "last_name"
MIDDLE_NAME = "middle_name"
FULL_NAME = "full_name"
EMAIL = "email"
PHONE = "phone"
LINKEDIN = "linkedin"
GITHUB = "github"
PORTFOLIO = "portfolio"
CURRENT_COMPANY = "current_company"
CURRENT_TITLE = "current_title"
TOTAL_EXPERIENCE = "total_experience"
EXPERIENCE_MONTHS = "experience_months"
NOTICE_PERIOD = "notice_period"
CURRENT_SALARY = "current_salary"
EXPECTED_SALARY = "expected_salary"
LOCATION = "location"
COUNTRY = "country"
STATE = "state"
POSTAL_CODE = "postal_code"
ADDRESS = "address"
COVER_LETTER = "cover_letter"
HEAR_ABOUT = "hear_about"
CONSENT = "consent"
MARKETING = "marketing"
DEMOGRAPHIC = "demographic"
SCREENING = "screening"
UNKNOWN = ""

#: Fields we deliberately never guess at.
NEVER_FILL = {DEMOGRAPHIC, MARKETING, MIDDLE_NAME, COVER_LETTER_FILE}

_RULES: tuple[tuple[str, str], ...] = (
    (EXPERIENCE_MONTHS, r"experience.{0,12}\bmonths?\b|months?\b.{0,12}experience"),
    (FIRST_NAME, r"first[\s_-]*name|given[\s_-]*name|\bfname\b|\bforename\b"),
    (LAST_NAME, r"last[\s_-]*name|family[\s_-]*name|sur[\s_-]*name|\blname\b|\bsurname\b"),
    (MIDDLE_NAME, r"middle[\s_-]*name|\bmname\b"),
    (EMAIL, r"e[\s_-]*mail"),
    (PHONE, r"phone|mobile|contact[\s_-]*(number|no\b)|\btel\b|\bcell\b|whatsapp"),
    (LINKEDIN, r"linked[\s_-]*in"),
    (GITHUB, r"git[\s_-]*hub"),
    (PORTFOLIO, r"portfolio|personal (site|website|url)|behance|dribbble"),
    (
        EXPECTED_SALARY,
        r"expected[\s_-]*(ctc|salary|compensation|package)|salary expectation|desired salary|expected pay",
    ),
    (
        CURRENT_SALARY,
        r"current[\s_-]*(ctc|salary|compensation|package)|present[\s_-]*(ctc|salary)|existing ctc",
    ),
    (
        NOTICE_PERIOD,
        r"notice[\s_-]*period|when can you (start|join)|joining (date|time)|earliest (start|joining)|availability to (start|join)",
    ),
    (
        CURRENT_COMPANY,
        r"current[\s_-]*(employer|company|organi[sz]ation)|present[\s_-]*(employer|company)|employer name",
    ),
    (
        CURRENT_TITLE,
        r"current[\s_-]*(designation|role|title|position)|present designation|job title|your title",
    ),
    (
        TOTAL_EXPERIENCE,
        r"total[\s_-]*experience|years?[\s_-]*of[\s_-]*experience|experience.{0,10}\(?\s*(years?|yrs)|work experience|\bexperience\b",
    ),
    (POSTAL_CODE, r"pin[\s_-]*code|postal[\s_-]*code|\bzip\b"),
    (COUNTRY, r"\bcountry\b"),
    (STATE, r"\bstate\b|\bprovince\b"),
    (
        LOCATION,
        r"current[\s_-]*(location|city)|\blocation\b|\bcity\b|based[\s_-]*in|residing|home town",
    ),
    (ADDRESS, r"\baddress\b|street"),
    (
        HEAR_ABOUT,
        r"how did you (hear|find|learn)|referral source|source of application|where did you (hear|find)",
    ),
    (
        COVER_LETTER,
        r"cover[\s_-]*letter|why (do|are|would) you|tell us about|additional (info|information|comments)|about yourself|brief summary|motivation",
    ),
    (FULL_NAME, r"full[\s_-]*name|your name|candidate name|applicant name|\bname\b"),
    (EXPECTED_SALARY, r"\bctc\b|\bsalary\b|compensation"),
)

_COMPILED: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (key, re.compile(pattern, re.IGNORECASE)) for key, pattern in _RULES
)

_DEMOGRAPHIC_RE = re.compile(
    r"gender|\brace\b|ethnic|veteran|disabilit|pronoun|sexual orientation|"
    r"date of birth|\bdob\b|marital|caste|religion",
    re.IGNORECASE,
)
_RESUME_RE = re.compile(r"resume|\bcv\b|curriculum", re.IGNORECASE)
_COVER_FILE_RE = re.compile(r"cover[\s_-]*letter", re.IGNORECASE)
_CONSENT_RE = re.compile(
    r"\bagree\b|consent|privacy (policy|notice)|terms|gdpr|data (processing|protection)|"
    r"i confirm|i certify|declaration|acknowledge",
    re.IGNORECASE,
)
_MARKETING_RE = re.compile(
    r"newsletter|marketing|promotional|subscribe|updates about|future (roles|opportunities)|"
    r"talent (pool|community)|keep me informed",
    re.IGNORECASE,
)


def classify(control: Control) -> str:
    """Canonical field key for a control, or "" when we do not recognise it."""
    haystack = control.haystack
    # Deliberately the control's own signals plus only tightly-scoped surrounding text.
    context = f"{haystack} {control.focused_question}".casefold()

    if control.type == "file":
        if _COVER_FILE_RE.search(context) and not _RESUME_RE.search(context):
            return COVER_LETTER_FILE
        return RESUME  # an unlabelled file input on an application form is the resume

    if _DEMOGRAPHIC_RE.search(context):
        return DEMOGRAPHIC

    if control.type == "checkbox":
        if _MARKETING_RE.search(context):
            return MARKETING
        if _CONSENT_RE.search(context):
            return CONSENT
        return UNKNOWN

    # A consent dropdown ("I agree" / "I do not agree") is still consent. GDPR fields
    # are usually one of these rather than a checkbox. Match on the control's own
    # labelling only — the surrounding blob belongs to its neighbours.
    if control.type == "select" and _CONSENT_RE.search(haystack):
        return CONSENT

    for key, pattern in _COMPILED:
        if pattern.search(haystack):
            return key

    # Screening questions rarely have machine-friendly names; fall back to the visible
    # question text so `screening_answers` in the profile can still answer them.
    for key, pattern in _COMPILED:
        if pattern.search(control.focused_question):
            return key

    # Last resort for an unlabelled dropdown: the options say what it is asking.
    if control.type == "select":
        return _infer_from_options(control)
    return UNKNOWN


_COUNTRY_HINTS = ("india", "united states", "united kingdom", "germany", "australia", "canada")
_NOTICE_HINTS = ("immediate", "month", "days", "notice", "serving")


def _infer_from_options(control: Control) -> str:
    """Read the dropdown's own options to work out what it is asking for.

    Forms label a select as "Select..." far too often. The choices inside it are
    unambiguous in a way the label is not.
    """
    texts = [(o.get("text") or "").strip().casefold() for o in control.options]
    real = [t for t in texts if t and not _PLACEHOLDER_RE.match(t)]
    if not real:
        return UNKNOWN

    if all(t in {"yes", "no"} for t in real):
        return SCREENING
    if sum(1 for t in real if any(h in t for h in _COUNTRY_HINTS)) >= 2:
        return COUNTRY
    if sum(1 for t in real if any(h in t for h in _NOTICE_HINTS)) >= 2:
        return NOTICE_PERIOD
    if sum(1 for t in real if _RANGE_RE.search(t) and "year" in t) >= 2:
        return TOTAL_EXPERIENCE
    return UNKNOWN


def value_for(key: str, profile: CandidateProfile) -> str | None:
    """The literal string we would type for a canonical field."""
    mapping: dict[str, str | None] = {
        FIRST_NAME: profile.first_name,
        LAST_NAME: profile.last_name,
        FULL_NAME: profile.full_name,
        EMAIL: profile.email,
        PHONE: profile.phone,
        LINKEDIN: profile.linkedin_url,
        GITHUB: profile.github_url,
        PORTFOLIO: profile.portfolio_url,
        LOCATION: profile.current_location,
        ADDRESS: profile.current_location,
        CURRENT_COMPANY: profile.current_company,
        CURRENT_TITLE: profile.current_title,
        TOTAL_EXPERIENCE: str(profile.experience_years),
        EXPERIENCE_MONTHS: str(profile.experience_months),
        NOTICE_PERIOD: profile.notice_period,
        CURRENT_SALARY: profile.current_salary,
        EXPECTED_SALARY: profile.expected_salary,
        COVER_LETTER: profile.cover_letter,
        COUNTRY: _tail(profile.current_location, 1),
        STATE: _tail(profile.current_location, 2),
    }
    return mapping.get(key)


def _tail(location: str, position: int) -> str | None:
    """'Ahmedabad, Gujarat, India' -> position 1 = 'India', 2 = 'Gujarat'."""
    parts = [p.strip() for p in location.split(",") if p.strip()]
    return parts[-position] if len(parts) >= position else None


def resolve_value(
    control: Control,
    key: str,
    profile: CandidateProfile,
    context: dict[str, str] | None = None,
) -> str | None:
    """Value for this specific control, including screening-answer fallback.

    `context` carries the company and role being applied to, so an answer written as
    "I want to work at {company} because…" comes out naming the actual employer.
    """
    asked = f"{control.label} {control.focused_question}"
    if key in NEVER_FILL or key == UNKNOWN:
        answer = profile.screening_answer_for(asked, context)
        return answer if key == UNKNOWN else None

    # A written answer beats a derived one — if you wrote something for this question,
    # that is what goes in the box.
    value = profile.screening_answer_for(asked, context) or value_for(key, profile)
    if value is None:
        return None

    if control.type == "number":
        digits = re.sub(r"[^\d.]", "", value)
        return digits or None
    return value


# --------------------------------------------------------------------------------------
# Choosing among <select> / radio options
# --------------------------------------------------------------------------------------

#: "Select...", "-- Choose one --", "Please select your country" are all prompts, not
#: answers. The trailing ellipsis is why "Select..." used to slip through.
_PLACEHOLDER_RE = re.compile(
    r"^\s*(-+\s*)?((please\s+)?(select|choose|pick)\b.*|none|n/?a|--.*--|\.{2,})\s*$",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(r"(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})")
_NUMBER_RE = re.compile(r"\d{1,3}")


def _days_from(text: str) -> int | None:
    """Normalise notice-period phrasing to days so '1 month' matches '30 days'."""
    lowered = text.casefold()
    if "immediate" in lowered or "asap" in lowered or "serving" in lowered:
        return 0
    match = re.search(r"(\d{1,3})\s*(day|week|month|year)", lowered)
    if not match:
        return None
    amount, unit = int(match.group(1)), match.group(2)
    return amount * {"day": 1, "week": 7, "month": 30, "year": 365}[unit]


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", text.casefold()) if t}


def choose_option(
    options: list[dict[str, str]], desired: str, key: str = ""
) -> dict[str, str] | None:
    """Best matching option, or None when nothing is close enough.

    Returning None is a real answer: the dashboard would rather report an unanswered
    dropdown than pick 'Female' because it was the first non-placeholder option.
    """
    usable = [
        o
        for o in options
        if (o.get("text") or o.get("value"))
        and not _PLACEHOLDER_RE.match(o.get("text", ""))
        and (o.get("value") or o.get("text"))
    ]
    if not usable or not desired:
        return None

    want = desired.strip().casefold()

    for option in usable:
        if option.get("text", "").strip().casefold() == want:
            return option
        if option.get("value", "").strip().casefold() == want:
            return option

    if key == NOTICE_PERIOD:
        want_days = _days_from(desired)
        if want_days is not None:
            scored = [
                (abs(days - want_days), o)
                for o in usable
                if (days := _days_from(o.get("text", ""))) is not None
            ]
            if scored:
                return min(scored, key=lambda pair: pair[0])[1]

    if key in {TOTAL_EXPERIENCE, EXPERIENCE_MONTHS}:
        numeric = _numeric_bucket(usable, desired)
        if numeric:
            return numeric

    if want in {"yes", "no"}:
        for option in usable:
            text = option.get("text", "").strip().casefold()
            if text.startswith(want):
                return option

    for option in usable:
        text = option.get("text", "").casefold()
        if want and (want in text or text in want):
            return option

    want_tokens = _tokens(desired)
    best: tuple[float, dict[str, str]] | None = None
    for option in usable:
        option_tokens = _tokens(option.get("text", ""))
        if not option_tokens:
            continue
        overlap = len(want_tokens & option_tokens) / max(len(want_tokens | option_tokens), 1)
        if overlap > 0.5 and (best is None or overlap > best[0]):
            best = (overlap, option)
    return best[1] if best else None


def _numeric_bucket(options: list[dict[str, str]], desired: str) -> dict[str, str] | None:
    """Pick the '2-4 years' style bucket that contains the candidate's number."""
    number_match = _NUMBER_RE.search(desired)
    if not number_match:
        return None
    value = int(number_match.group(0))

    for option in options:
        text = option.get("text", "")
        span = _RANGE_RE.search(text)
        if span and int(span.group(1)) <= value <= int(span.group(2)):
            return option

    for option in options:
        single = _NUMBER_RE.search(option.get("text", ""))
        if single and int(single.group(0)) == value:
            return option
    return None


_AFFIRMATIVE_RE = re.compile(
    r"^(yes|i agree|i accept|i consent|agree|accept|consent|acknowledged?|"
    r"i confirm|confirmed?|i have read)",
    re.IGNORECASE,
)


def affirmative_option(options: list[dict[str, str]]) -> dict[str, str] | None:
    """The 'I agree' choice in a consent dropdown (GDPR fields are usually one)."""
    for option in options:
        text = (option.get("text") or "").strip()
        if text and not _PLACEHOLDER_RE.match(text) and _AFFIRMATIVE_RE.match(text):
            return option
    return None


def selection_target(option: dict[str, str]) -> dict[str, str]:
    """Playwright kwargs for select_option — prefer value, fall back to visible label."""
    value = option.get("value") or ""
    return {"value": value} if value else {"label": option.get("text", "")}
