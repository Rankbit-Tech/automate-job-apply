"""Turning a Greenhouse JD into text the classifier and the research agent can read."""

from __future__ import annotations

from jobpilot.sourcing.text import html_to_text


def test_entity_encoded_html_is_decoded_then_stripped() -> None:
    raw = "&lt;p&gt;Monitor the SIEM&lt;/p&gt;"

    assert html_to_text(raw) == "Monitor the SIEM"


def test_block_elements_become_line_breaks() -> None:
    """The research harvester splits evidence on newlines — without these it sees one blob."""
    raw = "<p>Monitor the SIEM.</p><p>Triage alerts.</p>"

    assert html_to_text(raw) == "Monitor the SIEM.\nTriage alerts."


def test_list_items_each_get_their_own_line() -> None:
    raw = "<ul><li>Two years of SOC experience</li><li>Incident response tooling</li></ul>"

    assert html_to_text(raw).splitlines() == [
        "Two years of SOC experience",
        "Incident response tooling",
    ]


def test_line_breaks_are_honoured() -> None:
    assert html_to_text("First<br/>Second") == "First\nSecond"


def test_inline_entities_survive_into_the_text() -> None:
    assert html_to_text("<p>Research &amp;amp; development</p>") == "Research & development"


def test_runs_of_whitespace_collapse_but_lines_are_kept() -> None:
    raw = "<p>Monitor     the      SIEM</p>\n\n<p>Triage</p>"

    assert html_to_text(raw) == "Monitor the SIEM\nTriage"


def test_empty_input_is_empty_output() -> None:
    assert html_to_text("") == ""
    assert html_to_text(None) == ""
