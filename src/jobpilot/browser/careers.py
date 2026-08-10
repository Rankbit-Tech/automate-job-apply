"""Find the relevant open role on a company's careers page.

Careers sites are inconsistent enough that a single strategy never works, so this walks
down: scan the landing page for job links, expand lazy lists, follow one 'Careers'/
'Open positions' hop if the landing page was a marketing page, and collect any
careers@ mailbox as a fallback channel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from playwright.async_api import Page

from jobpilot.browser.blockers import detect_block
from jobpilot.browser.session import autoscroll, click_load_more, goto
from jobpilot.logging_setup import get_logger
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import BlockReason, FitLevel, JobMatch

log = get_logger(__name__)

_ANCHORS_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  // Job lists routinely link with an image, an empty <a>, or "See details". The role
  // name lives in the surrounding card, so fall back to it before giving up.
  const GENERIC = /^(see|view|read|learn)?\s*(details|more|more info|job|jobs|apply( now)?|explore|open)?\s*$/i;

  function titleFor(a) {
    const own = clean(a.innerText || a.textContent);
    if (own && !GENERIC.test(own)) return own;

    const labelled = clean(a.getAttribute('aria-label') || a.getAttribute('title') || '');
    if (labelled && !GENERIC.test(labelled)) return labelled;

    const card = a.closest('li, tr, article, [class*="job" i], [class*="opening" i], [class*="card" i]');
    if (card) {
      const heading = card.querySelector('h1, h2, h3, h4, h5, [class*="title" i], [class*="heading" i]');
      const headingText = clean(heading ? heading.innerText : '');
      if (headingText) return headingText;
      const firstLine = ((card.innerText || '').split('\n').map(s => s.trim()).filter(Boolean))[0];
      if (firstLine) return clean(firstLine);
    }
    return own;
  }

  return Array.from(document.querySelectorAll('a[href]')).slice(0, 1200).map(a => ({
    text: titleFor(a),
    href: a.href,
    context: clean((a.closest('li, tr, article, .job, .opening, div') || a).innerText || '').slice(0, 400)
  }));
}
"""

_EMAILS_JS = r"""
() => {
  const out = new Set();
  for (const a of document.querySelectorAll('a[href^="mailto:"]')) {
    out.add(a.getAttribute('href').slice(7).split('?')[0]);
  }
  const text = (document.body ? document.body.innerText : '') || '';
  const re = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
  let m;
  while ((m = re.exec(text)) !== null) out.add(m[0]);
  return Array.from(out).slice(0, 40);
}
"""

_JOB_HREF_RE = re.compile(
    r"/job|/career|/position|/opening|/vacanc|/requisition|/opportunit|gh_jid|"
    r"lever\.co|greenhouse\.io|workable\.com|smartrecruiters|recruitee|ashbyhq|"
    r"teamtailor|zohorecruit|\.keka\.com|darwinbox|freshteam|applytojob|breezy\.hr",
    re.IGNORECASE,
)

_CAREERS_HOP_RE = re.compile(
    r"^(careers?|jobs?|open (roles|positions|openings)|openings|vacancies|"
    r"work (with|for) us|join (us|our team)|current openings|we'?re hiring|life at|"
    r"explore (opportunities|roles|jobs)|search jobs|view (all )?(jobs|openings|roles)|"
    r"browse (jobs|openings)|find (a )?job|all (jobs|openings))\b",
    re.IGNORECASE,
)

#: A URL that is a job *list*, whatever its link text says. Zscaler's list hides behind
#: "Explore opportunities" and IBM's behind "Search Jobs" — the href is the honest signal.
_JOB_LIST_HREF_RE = re.compile(
    r"/(search|jobs|openings|positions|vacancies|opportunities|job-search|careers/search)"
    r"(/|\?|$)",
    re.IGNORECASE,
)

#: Anchor text that is never a job posting, however many security words it contains.
#: A blog headline reading "the latest cybersecurity news" scored as a High-fit role and
#: got a newsletter box filled in and submitted — this is the guard against that.
_NON_JOB_TEXT_RE = re.compile(
    r"\b(blog|news|newsletter|insights?|webinar|whitepaper|white paper|e-?book|"
    r"case stud(y|ies)|resources?|events?|podcast|press|report|guide|datasheet|"
    r"pricing|contact us|about us|our (services|solutions|platform|products)|"
    r"subscribe|demo|partners?|customers?|testimonial|glossary|faq)\b",
    re.IGNORECASE,
)

#: A real posting names a role. Requiring one of these keeps marketing headlines out.
_ROLE_NOUN_RE = re.compile(
    r"\b(analyst|engineer|specialist|consultant|manager|administrator|architect|"
    r"developer|officer|lead|associate|executive|technician|researcher|intern|"
    r"trainee|coordinator|hunter|responder|tester|auditor|advisor|expert|"
    r"professional|practitioner|operator|programmer|scientist)s?\b",
    re.IGNORECASE,
)

_SKIP_HREF_RE = re.compile(r"^(mailto:|tel:|javascript:|#)", re.IGNORECASE)
_SOCIAL_RE = re.compile(
    r"(facebook|twitter|x\.com|instagram|youtube|linkedin\.com/company|medium\.com|"
    r"privacy|terms|cookie|login|signin|sign-in)",
    re.IGNORECASE,
)

#: Careers mailboxes worth drafting to, most specific first.
_HR_MAILBOX_RE = re.compile(
    r"^(careers?|jobs?|hr|recruit\w*|hiring|talent|apply|resume|cv|people)@", re.IGNORECASE
)


@dataclass(slots=True)
class DiscoveryResult:
    matches: list[JobMatch] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    block: BlockReason | None = None
    final_url: str = ""
    pages_visited: list[str] = field(default_factory=list)

    @property
    def best(self) -> JobMatch | None:
        return self.matches[0] if self.matches else None

    @property
    def hr_email(self) -> str | None:
        for email in self.emails:
            if _HR_MAILBOX_RE.match(email):
                return email
        return self.emails[0] if self.emails else None


class CareersExplorer:
    def __init__(self, classifier: RoleClassifier, max_pages: int = 4) -> None:
        self.classifier = classifier
        #: A budget of pages, not levels: "careers -> search -> listing" is common, and
        #: the useful link is often the third one we look at.
        self.max_pages = max_pages

    async def discover(self, page: Page, careers_url: str) -> DiscoveryResult:
        result = DiscoveryResult()
        queue: list[str] = [careers_url]
        seen: set[str] = set()

        while queue and len(result.pages_visited) < self.max_pages:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)

            try:
                response = await goto(page, url)
            except Exception as exc:
                log.info("Navigation failed for %s: %s", url, exc)
                if not result.pages_visited:
                    result.block = BlockReason.NAVIGATION_FAILED
                    result.final_url = url
                    return result
                continue

            result.pages_visited.append(page.url)
            result.final_url = page.url

            block = await detect_block(page, response.status if response else None)
            if block is not None:
                result.block = block
                return result

            await autoscroll(page)
            await click_load_more(page)

            result.emails = _merge_emails(result.emails, await _extract_emails(page))
            anchors = await _extract_anchors(page)
            matches = self._matches_from(anchors, page.url)
            if matches:
                result.matches = _dedupe(result.matches + matches)
                result.block = None
                result.final_url = page.url
                return result

            queue.extend(
                hop for hop in _careers_hops(anchors, page.url, seen) if hop not in queue
            )

        if not result.matches:
            log.info("No relevant openings found at %s", careers_url)
        return result

    def _matches_from(self, anchors: list[dict[str, str]], base_url: str) -> list[JobMatch]:
        out: list[JobMatch] = []
        for anchor in anchors:
            href = anchor.get("href") or ""
            text = (anchor.get("text") or "").strip()
            if not href or _SKIP_HREF_RE.match(href) or _SOCIAL_RE.search(href):
                continue
            if not text or len(text) > 140:
                continue

            absolute = urljoin(base_url, href)
            if absolute.rstrip("/") == base_url.rstrip("/"):
                continue
            if _NON_JOB_TEXT_RE.search(text):
                continue

            looks_like_job = bool(_JOB_HREF_RE.search(absolute))
            names_a_role = bool(_ROLE_NOUN_RE.search(text))
            # Security keywords alone are not enough — a posting either lives at a
            # job-shaped URL or names an actual role in its link text.
            if not looks_like_job and not names_a_role:
                continue

            classification = self.classifier.classify(text, anchor.get("context", ""))
            if classification.fit is FitLevel.NONE:
                continue
            if not looks_like_job and classification.fit is not FitLevel.HIGH:
                continue

            out.append(
                JobMatch(
                    title=text,
                    url=absolute,
                    fit=classification.fit,
                    score=classification.score + (2.0 if looks_like_job else 0.0),
                    matched_keywords=classification.matched_keywords,
                    reason=classification.reason,
                )
            )

        out.sort(key=lambda m: (m.fit is not FitLevel.HIGH, -m.score))
        return _dedupe(out)

    async def describe(self, page: Page, job_url: str) -> str:
        """Full text of a job posting, used to re-score fit before applying."""
        try:
            await goto(page, job_url)
            return (await page.inner_text("body"))[:12_000]
        except Exception as exc:
            log.debug("Could not read job description at %s: %s", job_url, exc)
            return ""


async def _extract_anchors(page: Page) -> list[dict[str, str]]:
    try:
        anchors: list[dict[str, str]] = await page.evaluate(_ANCHORS_JS)
        return anchors
    except Exception as exc:
        log.debug("Anchor extraction failed: %s", exc)
        return []


async def _extract_emails(page: Page) -> list[str]:
    try:
        emails: list[str] = await page.evaluate(_EMAILS_JS)
    except Exception:
        return []
    return [e for e in emails if "@" in e and not e.endswith((".png", ".jpg", ".svg"))]


def _merge_emails(existing: list[str], found: list[str]) -> list[str]:
    merged = list(dict.fromkeys([*existing, *found]))
    merged.sort(key=lambda e: (not bool(_HR_MAILBOX_RE.match(e)), len(e)))
    return merged[:10]


def _careers_hops(anchors: list[dict[str, str]], base_url: str, seen: set[str]) -> list[str]:
    """Links worth following when the landing page had no openings, best first."""
    host = urlparse(base_url).netloc
    by_href: list[str] = []
    by_text: list[str] = []
    external_boards: list[str] = []

    for anchor in anchors:
        text = (anchor.get("text") or "").strip()
        href = anchor.get("href") or ""
        if not href or _SKIP_HREF_RE.match(href) or _SOCIAL_RE.search(href):
            continue
        absolute = urljoin(base_url, href).split("#")[0]
        if absolute in seen or absolute.rstrip("/") == base_url.rstrip("/"):
            continue

        same_site = urlparse(absolute).netloc in {host, ""}
        if not same_site:
            if _JOB_HREF_RE.search(absolute):
                external_boards.append(absolute)  # hosted ATS board off the marketing site
            continue
        if _JOB_LIST_HREF_RE.search(absolute):
            by_href.append(absolute)
        elif _CAREERS_HOP_RE.match(text):
            by_text.append(absolute)

    ordered = list(dict.fromkeys([*external_boards, *by_href, *by_text]))
    return ordered[:4]


def _dedupe(matches: list[JobMatch]) -> list[JobMatch]:
    seen: set[str] = set()
    out: list[JobMatch] = []
    for match in matches:
        key = match.url.split("#")[0].rstrip("/").casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(match)
    return out
