"""Compose the email for employers that only accept applications by mail.

Drafted and stored, never sent — the dashboard shows it with a copy button and a
mailto link, and a human presses send.
"""

from __future__ import annotations

from jobpilot.models import CandidateProfile, EmailDraft

_DEFAULT_ROLE = "Security Analyst / SOC roles"


def build_email_draft(
    *,
    company: str,
    to_email: str,
    profile: CandidateProfile,
    role_title: str | None = None,
    source_url: str = "",
) -> EmailDraft:
    role = role_title or _DEFAULT_ROLE
    experience = _experience_phrase(profile)

    subject = f"Application for {role} — {profile.full_name}"

    lines = [
        f"Dear {company} Hiring Team,",
        "",
        f"I would like to apply for the {role} position at {company}. "
        f"I am a security professional with {experience} of hands-on experience across "
        "SOC operations, incident response, DFIR and vulnerability assessment (VAPT), "
        "working with SIEM and SOAR tooling day to day.",
        "",
        "A few details for your records:",
        f"  • Current location : {profile.current_location}",
        f"  • Experience       : {experience}",
    ]
    if profile.notice_period:
        lines.append(f"  • Notice period    : {profile.notice_period}")
    if profile.expected_salary:
        lines.append(f"  • Expected CTC     : {profile.expected_salary}")
    if profile.linkedin_url:
        lines.append(f"  • LinkedIn         : {profile.linkedin_url}")
    lines += [
        f"  • Phone            : {profile.phone}",
        f"  • Email            : {profile.email}",
        "",
        "My resume is attached. I would welcome the chance to discuss how I can "
        "contribute to your security team.",
        "",
        "Thank you for your time.",
        "",
        "Best regards,",
        profile.full_name,
        profile.phone,
    ]

    return EmailDraft(
        to=to_email,
        subject=subject,
        body="\n".join(lines),
        source_url=source_url,
    )


def _experience_phrase(profile: CandidateProfile) -> str:
    years, months = profile.experience_years, profile.experience_months
    if years and months:
        return f"{years} year{'s' if years != 1 else ''} {months} months"
    if years:
        return f"{years} year{'s' if years != 1 else ''}"
    if months:
        return f"{months} months"
    return "entry-level"
