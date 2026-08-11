"""Import target for uvicorn's auto-reloader.

The reloader re-imports the app in a fresh subprocess on every code change, so it needs
a module-level object rather than the configured instance `cli._serve` builds. Settings
still come from the usual places (config/settings.yaml, JOBPILOT_* env vars), so this is
the same app — just reachable by import string.

Autorun is deliberately off here: a background crawl that restarts every time you save a
file would fight you, and half-processed rows would pile up.
"""

from __future__ import annotations

import asyncio
import sys

from fastapi import FastAPI

from jobpilot.api.app import create_app

if sys.platform == "win32":
    # Each reload spawns a new process; Playwright needs a loop that can spawn
    # subprocesses, and the child never runs the CLI's setup.
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

app: FastAPI = create_app(autorun=False)
