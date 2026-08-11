"""Recognising a role you have already applied to.

Sources overlap. The same opening arrives from a Greenhouse board, an Indeed search and a
link you pasted, under three different URLs — so the identity of an application is
(company, role), not its address.

Applying twice is worse than a wasted run. It reaches the employer, and a duplicate in an
inbox is exactly what an automated applicant looks like to the human reading it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from jobpilot.models import Application, Status

#: Statuses that mean the employer has actually heard from you.
#:
#: READY_TO_SUBMIT is deliberately absent: the form is filled but nothing was sent, and
#: treating it as applied would strand the row — it could never be re-filled or confirmed.
APPLIED_STATUSES: frozenset[Status] = frozenset(
    {
        Status.SUBMITTED,
        Status.SUBMITTING,
        # The draft is written and the human sends it; from the employer's side it arrived.
        Status.EMAIL_MANUAL,
    }
)

_WORD = re.compile(r"[a-z0-9]+")


def application_key(company: str, role_title: str) -> tuple[str, str]:
    """Identity of one application, insensitive to case, spacing and punctuation."""
    return (
        " ".join(_WORD.findall((company or "").casefold())),
        " ".join(_WORD.findall((role_title or "").casefold())),
    )


def already_applied(
    company: str,
    role_title: str,
    history: Iterable[Application],
) -> bool:
    """True when this exact role at this exact company has already gone out."""
    company_key, role_key = application_key(company, role_title)
    if not role_key:
        # Without a role there is nothing specific enough to call a duplicate.
        return False

    for previous in history:
        if previous.status not in APPLIED_STATUSES:
            continue
        if application_key(previous.company, previous.role_title or "") == (
            company_key,
            role_key,
        ):
            return True
    return False
