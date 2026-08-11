"""Which applications are worth chasing, and when.

The pipeline's job ends when an application is sent. A job hunt does not — most of it is
the weeks afterwards, and applications are lost in the gap between sending one and
forgetting it existed.

Two decisions worth stating. A follow-up becomes due again only after another full wait,
so this produces one polite nudge and then another a fortnight later, rather than the same
row shouting at you every morning. And an emailed application counts: the draft was sent by
hand, but from the employer's side it arrived.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from jobpilot.models import Application, Status, utcnow

#: Long enough not to look impatient, short enough to still be in their memory.
DEFAULT_WAIT = timedelta(days=7)

#: Statuses where the employer has actually heard from you.
_SENT = frozenset({Status.SUBMITTED, Status.EMAIL_MANUAL})


@dataclass(frozen=True, slots=True)
class FollowUp:
    application: Application
    days_waiting: int
    nudges_sent: int

    def describe(self) -> str:
        role = self.application.role_title or "your application"
        text = f"{self.application.company} — {role}: {self.days_waiting} days since you applied"
        if self.nudges_sent:
            text += ", already followed up once"
        return text


def _last_contact(application: Application) -> datetime | None:
    """When the employer last heard from you at all."""
    return application.followed_up_at or application.submitted_at


def is_due(
    application: Application,
    *,
    now: datetime | None = None,
    wait: timedelta = DEFAULT_WAIT,
) -> bool:
    """True when enough silence has passed since you last made contact."""
    if application.status not in _SENT:
        return False

    since = _last_contact(application)
    if since is None:
        return False

    return (now or utcnow()) - since >= wait


def follow_ups_due(
    applications: Iterable[Application],
    *,
    now: datetime | None = None,
    wait: timedelta = DEFAULT_WAIT,
) -> list[FollowUp]:
    """Everything worth chasing, the longest wait first."""
    at = now or utcnow()

    due: list[FollowUp] = []
    for application in applications:
        if not is_due(application, now=at, wait=wait):
            continue
        sent = application.submitted_at
        due.append(
            FollowUp(
                application=application,
                days_waiting=(at - sent).days if sent else 0,
                nudges_sent=1 if application.followed_up_at else 0,
            )
        )

    due.sort(key=lambda f: -f.days_waiting)
    return due
