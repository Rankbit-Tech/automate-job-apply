"""Turn a stored LocatorSpec back into a live Playwright locator.

The Confirm & Submit step re-opens the page from scratch, so every spec we persist has
to survive a fresh load. That is why the scanner prefers attribute selectors and why
this module is the single place that knows how to rehydrate one.
"""

from __future__ import annotations

from typing import Any, cast

from playwright.async_api import FrameLocator, Locator, Page

from jobpilot.models import LocatorSpec

FrameRoot = Page | FrameLocator


def frame_root(page: Page, frame_selector: str | None) -> FrameRoot:
    return page.frame_locator(frame_selector) if frame_selector else page


def resolve(page: Page, spec: LocatorSpec) -> Locator:
    root = frame_root(page, spec.frame_selector)

    if spec.strategy == "css":
        locator = root.locator(spec.value)
    elif spec.strategy == "label":
        locator = root.get_by_label(spec.value, exact=False)
    elif spec.strategy == "placeholder":
        locator = root.get_by_placeholder(spec.value, exact=False)
    elif spec.strategy == "role":
        locator = root.get_by_role(cast(Any, spec.value), name=spec.role_name)
    elif spec.strategy == "text":
        locator = root.get_by_text(spec.value, exact=False)
    elif spec.strategy == "test_id":
        locator = root.get_by_test_id(spec.value)
    else:  # pragma: no cover - LocatorStrategy is a closed Literal
        raise ValueError(f"Unknown locator strategy: {spec.strategy}")

    return locator.nth(spec.nth)


async def resolve_visible(page: Page, spec: LocatorSpec) -> Locator:
    """Resolve a spec, preferring a match that is actually on screen.

    Pages routinely ship a hidden duplicate of a form (a mobile variant, a template).
    Typing into — or clicking — the hidden twin silently does nothing.
    """
    locator = resolve(page, spec)
    try:
        if await locator.is_visible(timeout=700):
            return locator
    except Exception:
        pass

    matches = frame_root(page, spec.frame_selector).locator(spec.value)
    try:
        count = min(await matches.count(), 8)
    except Exception:
        return locator
    for index in range(count):
        candidate = matches.nth(index)
        try:
            if await candidate.is_visible(timeout=250):
                return candidate
        except Exception:
            continue
    return locator


async def spec_for_visible(
    page: Page, selectors: tuple[str, ...], frame_selector: str | None = None
) -> LocatorSpec | None:
    """Find the first visible selector and persist it as a spec."""
    root = frame_root(page, frame_selector)
    for selector in selectors:
        candidate = root.locator(selector).first
        try:
            if await candidate.is_visible(timeout=1200):
                return LocatorSpec(strategy="css", value=selector, frame_selector=frame_selector)
        except Exception:
            continue
    return None
