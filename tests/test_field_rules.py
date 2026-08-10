from __future__ import annotations

import pytest

from jobpilot.browser import field_rules
from jobpilot.browser.form_scan import Control
from jobpilot.models import CandidateProfile


def control(**kwargs: object) -> Control:
    defaults: dict[str, object] = {"tag": "input", "type": "text"}
    defaults.update(kwargs)
    return Control(**defaults)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"name": "first_name", "label": "First name *"}, field_rules.FIRST_NAME),
        ({"name": "lname", "label": "Last name"}, field_rules.LAST_NAME),
        ({"type": "email", "label": "Email address"}, field_rules.EMAIL),
        ({"type": "tel", "label": "Mobile number"}, field_rules.PHONE),
        ({"label": "LinkedIn profile URL"}, field_rules.LINKEDIN),
        ({"label": "Notice period"}, field_rules.NOTICE_PERIOD),
        ({"label": "Expected CTC"}, field_rules.EXPECTED_SALARY),
        ({"label": "Current CTC"}, field_rules.CURRENT_SALARY),
        ({"label": "Total experience (years)"}, field_rules.TOTAL_EXPERIENCE),
        ({"label": "Current location"}, field_rules.LOCATION),
        ({"type": "file", "label": "Upload resume"}, field_rules.RESUME),
        ({"type": "file", "label": ""}, field_rules.RESUME),
        ({"type": "file", "label": "Cover letter (optional)"}, field_rules.COVER_LETTER_FILE),
        ({"label": "Gender"}, field_rules.DEMOGRAPHIC),
        ({"label": "Date of birth"}, field_rules.DEMOGRAPHIC),
    ],
)
def test_controls_map_to_canonical_fields(kwargs: dict, expected: str) -> None:
    assert field_rules.classify(control(**kwargs)) == expected


def test_first_name_wins_over_the_generic_name_rule() -> None:
    assert field_rules.classify(control(label="First name")) == field_rules.FIRST_NAME
    assert field_rules.classify(control(label="Full name")) == field_rules.FULL_NAME


def test_consent_and_marketing_checkboxes_are_separated() -> None:
    consent = control(type="checkbox", label="I agree to the privacy policy")
    marketing = control(type="checkbox", label="Send me marketing updates about future roles")
    assert field_rules.classify(consent) == field_rules.CONSENT
    assert field_rules.classify(marketing) == field_rules.MARKETING


def test_demographics_are_never_filled(profile: CandidateProfile) -> None:
    gender = control(label="Gender", type="select")
    assert field_rules.resolve_value(gender, field_rules.classify(gender), profile) is None


def test_number_inputs_get_digits_only(profile: CandidateProfile) -> None:
    field = control(type="number", label="Expected CTC")
    value = field_rules.resolve_value(field, field_rules.EXPECTED_SALARY, profile)
    assert value == "8"


def test_unknown_field_falls_back_to_screening_answers(profile: CandidateProfile) -> None:
    field = control(label="Are you willing to relocate?", name="q_1")
    assert field_rules.classify(field) == field_rules.UNKNOWN
    assert field_rules.resolve_value(field, field_rules.UNKNOWN, profile) == "Yes"


def test_country_and_state_come_from_the_location(profile: CandidateProfile) -> None:
    assert field_rules.value_for(field_rules.COUNTRY, profile) == "India"
    assert field_rules.value_for(field_rules.STATE, profile) == "Gujarat"


class TestTheFieldsThatCameBackUnanswered:
    """The five SentinelOne-style fields that landed a filled form in Needs manual."""

    @pytest.fixture
    def jay(self, profile: CandidateProfile) -> CandidateProfile:
        return profile.model_copy(
            update={
                "current_company": "Rankbit Tech",
                "current_title": "Security Analyst",
                "screening_answers": {
                    **profile.screening_answers,
                    "why {company}": "{company} does the detection work I want to grow in.",
                    "what specifically about this role": "The {role} work is where my experience sits.",
                },
            }
        )

    def test_current_company(self, jay: CandidateProfile) -> None:
        field = control(label="Current Company* | Current Company", name="current_company")
        assert field_rules.classify(field) == field_rules.CURRENT_COMPANY
        assert field_rules.resolve_value(field, field_rules.CURRENT_COMPANY, jay) == "Rankbit Tech"

    def test_gdpr_consent_dropdown(self, jay: CandidateProfile) -> None:
        field = control(
            type="select",
            label="GDPR* | GDPR*",
            options=[
                {"value": "", "text": "Select..."},
                {"value": "y", "text": "I agree to the processing of my data"},
                {"value": "n", "text": "I do not agree"},
            ],
        )
        assert field_rules.classify(field) == field_rules.CONSENT
        agree = field_rules.affirmative_option(field.options)
        assert agree is not None and agree["value"] == "y"

    def test_an_unlabelled_yes_no_dropdown_is_a_screening_question(self) -> None:
        field = control(
            type="select",
            label="Select...",
            question="Are you legally authorized to work in India?",
            options=[{"value": "", "text": "Select..."}, {"value": "y", "text": "Yes"}, {"value": "n", "text": "No"}],
        )
        assert field_rules.classify(field) == field_rules.SCREENING

    def test_an_unlabelled_country_dropdown_is_inferred(self) -> None:
        field = control(
            type="select",
            label="Select...",
            options=[
                {"value": "", "text": "Select..."},
                {"value": "in", "text": "India"},
                {"value": "us", "text": "United States"},
                {"value": "uk", "text": "United Kingdom"},
            ],
        )
        assert field_rules.classify(field) == field_rules.COUNTRY

    def test_why_this_company_uses_your_words_with_the_employer_filled_in(
        self, jay: CandidateProfile
    ) -> None:
        field = control(
            tag="textarea",
            type="textarea",
            label="Why SentinelOne specifically?* | Why SentinelOne specifically?",
        )
        answer = field_rules.resolve_value(
            field, field_rules.classify(field), jay, {"company": "SentinelOne"}
        )
        assert answer == "SentinelOne does the detection work I want to grow in."

    def test_what_interests_you_gets_the_role_name(self, jay: CandidateProfile) -> None:
        field = control(
            tag="textarea",
            type="textarea",
            label="What specifically about this role interests you?*",
        )
        answer = field_rules.resolve_value(
            field, field_rules.classify(field), jay, {"role": "SOC Analyst L1"}
        )
        assert answer == "The SOC Analyst L1 work is where my experience sits."

    def test_an_unwritten_essay_question_is_left_for_a_human(
        self, profile: CandidateProfile
    ) -> None:
        """No template written for it means no answer — never invented boilerplate."""
        field = control(tag="textarea", type="textarea", label="Why SentinelOne specifically?*")
        assert (
            field_rules.resolve_value(
                field, field_rules.classify(field), profile, {"company": "SentinelOne"}
            )
            is None
        )


class TestOptionMatching:
    NOTICE = [
        {"value": "", "text": "-- Select --"},
        {"value": "imm", "text": "Immediate joiner"},
        {"value": "1m", "text": "1 month"},
        {"value": "3m", "text": "3 months or more"},
    ]

    def test_thirty_days_matches_one_month(self) -> None:
        option = field_rules.choose_option(self.NOTICE, "30 days", field_rules.NOTICE_PERIOD)
        assert option is not None and option["value"] == "1m"

    def test_immediate_matches_immediate_joiner(self) -> None:
        option = field_rules.choose_option(self.NOTICE, "Immediate", field_rules.NOTICE_PERIOD)
        assert option is not None and option["value"] == "imm"

    def test_placeholder_is_never_chosen(self) -> None:
        assert field_rules.choose_option(self.NOTICE, "definitely not present") is None

    def test_experience_falls_into_the_right_bucket(self) -> None:
        options = [
            {"value": "a", "text": "0-1 years"},
            {"value": "b", "text": "2-4 years"},
            {"value": "c", "text": "5-8 years"},
        ]
        option = field_rules.choose_option(options, "2", field_rules.TOTAL_EXPERIENCE)
        assert option is not None and option["value"] == "b"

    def test_yes_no_matching(self) -> None:
        options = [{"value": "y", "text": "Yes"}, {"value": "n", "text": "No"}]
        assert field_rules.choose_option(options, "Yes")["value"] == "y"  # type: ignore[index]
        assert field_rules.choose_option(options, "No")["value"] == "n"  # type: ignore[index]

    def test_selection_target_prefers_value(self) -> None:
        assert field_rules.selection_target({"value": "1m", "text": "1 month"}) == {"value": "1m"}
        assert field_rules.selection_target({"value": "", "text": "1 month"}) == {"label": "1 month"}
