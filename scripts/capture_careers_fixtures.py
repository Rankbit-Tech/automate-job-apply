"""Record real careers-page markup so the browser tests run offline.

`tests/fixtures/careers.html` is hand-written and always will be — it is the control case
where we know exactly what a correct answer looks like. These captures are the opposite:
pages nobody designed for us, with the lazy loading, the nested frames and the marketing
links that break selectors in practice.

Run this when a real site starts failing and you want that failure pinned in a test.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "tests" / "fixtures" / "careers"


from jobpilot.browser.session import BrowserSession  # noqa: E402
from jobpilot.config import BrowserConfig  # noqa: E402

#: Public ATS boards. Chosen because they are stable, permitted to read, and between them
#: cover the shapes the explorer has to survive: a plain list, a client-rendered list, and
#: a board that paginates.
TARGETS = [
    ("greenhouse_board.html", "https://job-boards.greenhouse.io/cloudflare"),
    ("lever_board.html", "https://jobs.lever.co/leverdemo"),
    ("ashby_board.html", "https://jobs.ashbyhq.com/ashby"),
]

#: Strip what makes a capture huge and unreadable without changing what selectors see.
_STRIP = re.compile(
    r"<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>|<svg\b[^>]*>.*?</svg>",
    re.DOTALL | re.IGNORECASE,
)


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    config = BrowserConfig(headless=True, nav_timeout_ms=45_000)

    async with BrowserSession(config) as session, session.page() as page:
        for name, url in TARGETS:
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                await page.wait_for_timeout(4000)
                html = _STRIP.sub("", await page.content())
            except Exception as exc:
                print(f"  SKIP {name}: {type(exc).__name__}: {str(exc)[:90]}")
                continue

            path = OUT / name
            path.write_text(html, encoding="utf-8")
            print(f"  wrote {name} ({path.stat().st_size // 1024} KB) from {url}")


if __name__ == "__main__":
    asyncio.run(main())
