# JobPilot — Feature Roadmap to a Top-Level Project

**Goal:** resume / portfolio showpiece.
**Constraint:** zero recurring cost — Gemini free tier for reasoning, the Playwright browser
you already drive for retrieval.
**Headline capability:** a deep-research agent that produces an *evidence-cited fit verdict*
per opening, instead of a keyword score.

---

## Build status

**Phases 1-4 and the sourcing layer are built, tested and live** (2026-08-10).
`ruff` 0 · `mypy` 0 · `pytest` **356 passed**.

| Item | State | Where |
|---|---|---|
| A1 LLM port + drivers | done | `research/ports.py`, `research/fake.py`, `research/gemini.py` |
| A2 Evidence harvester | done | `research/harvester.py`, `research/fetcher.py` |
| A3 Question planner | done | `research/planner.py`, `research/prompts.py` |
| A4 Cited verdict + validator | done | `research/citations.py`, `research/verdict.py` |
| A7 Reconciliation | done | `pipeline/reconcile.py` |
| A8 Graceful degradation | done | `research/agent.py` |
| **C1 Evaluation harness** | done | `eval/`, `jobpilot eval` |
| Config + factory | done | `config.ResearchConfig`, `research/factory.py` |
| Dossier persistence | done | schema v2, `applications.research` |
| Runner integration | done | `pipeline/runner.py` |
| **D1 Dossier panel** | done | `api/schemas.py`, `api/app.py`, `static/app.js`, `static/styles.css` |

### The rule the integration is built on

**The research agent advises. It does not decide.** `reconcile()` never returns a fit the
keyword classifier did not produce. When the two disagree the pipeline proceeds exactly as
before and adds a note for the human; nothing is suppressed.

That is not timidity — it is that an LLM which has not been measured against a labelled
set has not earned a veto, and a downgrade you never see is indistinguishable from a bug.
Give it a veto by editing `pipeline/reconcile.py` *after* `jobpilot eval` says it deserves
one, with the numbers in the commit message.

### Still open

* **A5 reflection loop** — the agent does one plan/harvest/assess pass, no replanning.
* **A6 research cache** — every run re-researches; a TTL cache would make demos instant.
* **A9 budget guard** — no per-run cap on calls yet.
* **`Status.NEEDS_REVIEW`** — deliberately not added. The grid now shows the disagreement
  inline (`⚠ research says none · 88%`), which is what the status was going to buy, without
  repository queries, API counts and a new filter chip.
### Everything on this roadmap is now built

`ruff` 0 · `mypy` 0 · **620 tests**. What shipped after the sourcing layer:

| Group | Built |
|---|---|
| A | A5 reflection loop · A6 research cache · A9 per-run call budget |
| B | B1 fill-coverage harness · B2 already-applied dedupe · B3 tracker + follow-ups · B4 resume↔JD gap report · B5 multi-resume |
| C | C2 real careers-board fixtures · C3 run trace · C4 prompt snapshot tests |
| D | D1 dossier panel · D2 fill diff · D4 trace viewer · D5 keyboard review queue |

Two things are built but deliberately unmeasured, because only real runs can fill them in:

* **`jobpilot eval`** needs 30–50 postings you have labelled yourself. Until then there is
  no accuracy number, and the harness says so rather than inventing one.
* **`jobpilot coverage`** needs real fills. It reports "no filled forms yet" instead of
  zeros, and flags any ATS with fewer than ten forms as an anecdote.

Not built, each for a checked reason rather than an oversight:

* **Recruitee and Workable sources** — every endpoint pattern tried returned 404, and the
  company slugs were guesses, so a wrong pattern and a wrong slug are indistinguishable.
* **Naukri** — Akamai 403 before any page renders, and no public API; the only working
  third-party approach posts your password to a reverse-engineered mobile endpoint.
* **LinkedIn / Indeed Apply automation** — no sanctioned route exists for a job seeker on
  any of the three platforms, and Indeed's terms name the prohibition explicitly.

### Sourcing layer — built (2026-08-10)

`jobpilot discover` reads public, unauthenticated Greenhouse, Lever and Ashby APIs. They
return the **full job description inline**, so a posting is classified and researched with
no browser at all — the browser is now needed only for the fill step.

Verified live: **2,465 postings from 7 boards → 165 relevant.** With `--location India`,
2,353 dropped on location and 8 remained, all `stretch`. The coverage line reports that
rather than silently returning 8 rows, because a thin result and a broken filter look
identical otherwise.

`jobpilot add <url>` and the dashboard paste box are the answer to LinkedIn/Indeed/Naukri.
**JobPilot never signs in to a job board and never scrapes one** — their user agreements
name headless browsers, and the account at risk is the user's own. Most board Apply buttons
redirect to the employer's Greenhouse or Lever anyway, so a pasted link usually reaches the
full pipeline legitimately.

Not built, for a checked reason: **Zoho Recruit has no public cross-tenant job API** — its
endpoints are OAuth-scoped to your own org. That is why the Indian-ATS discovery path does
not exist, and why the source pool skews to US/EU employers.

### What D1 shipped

Each row's Fit cell now carries a second opinion: green `✓ research agrees · 82%`, amber
`⚠ research says none · 88%`, or a muted `researched — no verdict`. Details opens the
dossier: the verdict, the questions it asked, and every finding with a clickable `e1` chip
that expands to **the exact sentence from the posting**, plus a link to the source.

Below that, deliberately, sits **Discarded** — the claims the citation check deleted, with
the reason (`not supported by cited text`, `cites unknown evidence: e9`). Showing what the
agent got wrong is what makes the rest worth trusting; an assistant that only shows its
wins gives you no way to calibrate.

### Three things worth knowing

* A real bug surfaced during A2 and is fixed: a failed navigation leaves Chromium parked on
  `chrome-error://chromewebdata/`, which then interrupts the *next* `goto` on the same page.
  Un-fixed, one dead careers link would have silently emptied the rest of the dossier.
  See the reset-and-retry in `research/fetcher.py`.
* `_optional()` in `store/repository.py` carries a `# noqa: SIM118`. It is load-bearing:
  `sqlite3.Row` is a sequence, so `column in row` tests values, not keys. Taking ruff's
  suggestion there would read every dossier back as None.
* `research.model` defaults to `gemini-2.5-flash`. Confirm the current free-tier model name
  against Google's docs before your first live run.

### Numbers

`jobpilot eval` on the shipped `data/eval/example-samples.yaml` gives the keyword baseline
accuracy 0.786 / macro F1 0.746 — **on synthetic postings, so the number means nothing
except that the harness works.** Label 30-50 real postings before quoting anything.

---

## 0. Where you stand today

| Layer | Today | Gap |
|---|---|---|
| Ingestion | Excel workbook (`io_/excel.py`) | single source, manual |
| Role discovery | `browser/careers.py` | no JD deep-read |
| Fit decision | `matching/classifier.py` — regex keywords | no reasoning, no evidence, no confidence |
| Form fill | `browser/filler.py`, `field_rules.py`, `adapters.py` | ATS coverage unknown/unmeasured |
| Safety | never submits without confirm | invariant not property-tested |
| Review | dashboard (`api/app.py` + static) | shows *what*, not *why* |
| Evidence | none | **this is the whole opportunity** |

Your `classify()` is genuinely good: pure, cached, tested, no network. **Do not delete it.**
Everything below treats it as the deterministic baseline that the AI must beat — and that
comparison is itself the most resume-worthy artifact in this project.

---

## Group A — The Deep Research Agent (the headline feature)

New package: `src/jobpilot/research/`. Pipeline shape borrowed from GPT Researcher /
LangChain Open Deep Research: **plan → harvest → assess → reflect → verdict**.

### A1. LLM port + drivers `S`
`research/ports.py` defines a `LLMPort` protocol (`structured(prompt, schema) -> dict`).
Drivers: `gemini.py` (free tier), `fake.py` (deterministic, used by every test).
**Why it matters:** ports-and-adapters means your entire test suite runs offline with zero
API calls — the same property that makes `classifier.py` cheap to test.

### A2. Evidence harvester `M`
`research/harvester.py`. Reuses the existing Playwright session (`browser/session.py`) to
pull: the JD page, the careers index, the company About page, and 2–3 search-result pages.
Extracts readable text, chunks it, and emits `Evidence(id, url, snippet, retrieved_at)`.
**No new dependency, no search API bill.**

### A3. Question planner `S`
`research/planner.py`. Turns `(company, role title, your profile)` into 4–6 sub-questions:
"what seniority is actually required", "is this SOC/appsec/GRC", "does it need a clearance
or relocation", "what security stack do they run". Sub-questions drive A2's fetch list.

### A4. Cited fit verdict `M`
`research/verdict.py`. The LLM returns a structured `FitVerdict`:
`fit`, `confidence`, `claims[]` where every claim carries `evidence_ids`.
Then a **pure, testable citation validator** drops any claim whose evidence id doesn't
exist or whose snippet doesn't support it. Hallucinated claims never reach the dashboard.
**This is the single most interview-defensible piece of the project.**

### A5. Reflection loop `M`
`research/agent.py`. If confidence is below threshold *and* budget remains, replan around
the unresolved sub-question and harvest once more. Hard cap: 2 rounds. Dynamic replanning
is exactly what the Plan-and-Act literature says separates a research agent from a
one-shot prompt.

### A6. Research cache `S`
New SQLite table keyed by `(company, role_url)` with a TTL. Re-running the pipeline costs
nothing and makes the demo instant. Fits `store/repository.py` as it stands.

### A7. Reconciliation + `Needs review` state `S`
Final decision = keyword `Classification` ⊕ LLM `FitVerdict`.
Agree → proceed. **Disagree → new status `NEEDS_REVIEW`**, surfaced in the dashboard with
both rationales side by side. Most projects hide model disagreement; showing it is a
seniority signal.

### A8. Graceful degradation `S`
No API key, rate-limited, or offline → log it, fall back to the keyword classifier, keep
running. The pipeline must never fail because the AI is unavailable.

### A9. Free-tier budget guard `S`
Token/RPM/RPD counter with backoff, and a per-run cap in `config/settings.yaml`. Print
"researched 12 companies, 41k tokens, 0 rupees" at the end of a run.

---

## Group B — Features the commercial tools have and you don't

### B1. Measured ATS adapter coverage `M`
Published benchmarks put Simplify at roughly 90% on Greenhouse/Lever, ~80% Ashby, ~70%
Workday. Extend `browser/adapters.py` to cover those four explicitly and **publish your own
measured number per ATS in the README.** A number beats a claim.

### B2. Duplicate / already-applied detection `S`
Fingerprint `(company, normalised role title)`; never fill the same role twice across runs.

### B3. Application tracker + follow-up nudges `S`
You already persist `Application`. Add states (applied → no response → follow-up due) and a
dashboard "follow up today" list. Turns a filler into a job-hunt system.

### B4. Resume ↔ JD keyword gap report `S`
Pure function, no LLM: which JD terms are missing from your resume. Cheap, testable, and
genuinely useful — it tells you what to fix, not just what to apply to.

### B5. Multi-resume support `M`
Store N resumes, let the research verdict pick the best-matched one per role.

### B6. Job-board ingestion `M`
Import from a pasted LinkedIn/Indeed/board URL in addition to the Excel workbook. Respect
robots.txt and each site's terms — keep this opt-in and document the limits.

---

## Group C — What actually makes it "top level" engineering

> If you only build three things from this document, build **C1**, **A4**, and **C5**.

### C1. Evaluation harness `M` ← the highest-value item in this file
`tests/eval/` with a golden set of 30–50 real JDs you label by hand
(High / Stretch / None). Then measure **precision, recall and F1 for the keyword
classifier vs the research agent**, printed as a table in the README.

Nearly no portfolio project has an eval harness. Having one lets you say, in an interview:
*"the LLM lifted recall from 0.62 to 0.89 on my labelled set, at the cost of 3 false
positives — here's the confusion matrix."* That sentence is worth more than every other
feature here combined.

### C2. Recorded fixtures `M`
Snapshot real careers pages and JD HTML into `tests/fixtures/`. The suite then runs
offline, fast, and deterministically against pages that once broke you.

### C3. Observability `S`
Structured JSON logs (extend `logging_setup.py`) plus a per-run trace of the research loop:
each sub-question, each URL fetched, each claim, each token. Render it in the dashboard.

### C4. Prompt versioning + snapshot tests `S`
Prompts live in `research/prompts/` as versioned files, with snapshot tests so a prompt
edit that changes behaviour fails CI loudly.

### C5. CI pipeline `S`
GitHub Actions: `ruff` + `mypy --strict` + `pytest` with coverage, on 3.11/3.12. You already
have all three configured locally — the caches are in the repo. A green badge in the README
is the cheapest credibility you will ever buy.

### C6. One-command demo `S`
`docker compose up` or a `--demo` flag that runs the whole pipeline against bundled fixture
pages with the fake LLM. A recruiter must see it work in under 60 seconds without an API key.

### C7. Architecture doc `S`
`docs/ARCHITECTURE.md` with the ports-and-adapters diagram and an ADR log — why keyword +
LLM instead of LLM-only, why never-auto-submit, why Gemini free tier.

### C8. Safety invariants as tests `S`
Property test: **no code path submits without an explicit confirm token.** Plus PII
redaction in logs. Your README already leads with this promise — prove it in CI.

---

## Group D — Dashboard, where the research becomes visible

- **D1. Dossier panel** `M` — verdict, confidence, claims, each claim's citation as a
  clickable link to the source snippet.
- **D2. Fill diff view** `S` — what the agent typed vs what your profile says, field by field.
- **D3. Confidence badge + reason chips** `S` — on every row in the queue.
- **D4. Run trace viewer** `M` — replay the plan → harvest → reflect loop for any application.
- **D5. Keyboard review queue** `S` — `j/k/a/r` to move and approve. Makes the demo feel fast.

---

## Recommended build order

| Phase | Ship | Outcome |
|---|---|---|
| 1 | A1, A2, A3, A4, A8 | Agent produces cited verdicts; nothing breaks without a key |
| 2 | C1, C2 | You can now *prove* the agent is better than regex |
| 3 | A5, A6, A7, A9 | Real research loop, cached, budget-safe, disagreement surfaced |
| 4 | D1, D3, D2 | The work becomes visible |
| 5 | C5, C6, C7, C8 | Repo reads as professional |
| 6 | B1, B4, B2, B3 | Breadth vs the commercial tools |

Phases 1–2 alone already make this a stronger project than most. Phase 5 is what makes a
reviewer who spends 90 seconds on your GitHub believe it.

---

## The two lines this earns on your resume

> Built an evidence-grounded research agent (plan → retrieve → reflect → cite) that
> classifies job fit from live careers pages; every claim is validated against retrieved
> source text, so unsupported model output is discarded before it reaches the user.

> Benchmarked the agent against a deterministic keyword baseline on a hand-labelled set of
> 40 job descriptions: recall 0.62 → 0.89, F1 0.71 → 0.88, at zero API cost on Gemini's
> free tier.

*(Second line is a placeholder until C1 gives you the real numbers. Never ship invented
metrics — measure them.)*

---

## Background: the tools you're competing with

- **Simplify** — autofill, not auto-apply; strongest ATS coverage; free. Closest to your
  fill layer. Beat it on *why*, not on volume.
- **JobCopilot** — true auto-apply with a review-before-submit mode. Same safety stance as
  yours; paid.
- **LazyApply / Sonara / Massive** — high volume, no tailoring, poor Trustpilot ratings.
  The spray-and-pray end of the market.
- **AIHawk (Jobs_Applier_AI_Agent)** — the leading free/open-source Python equivalent, and
  your true reference point. Your differentiators: cited evidence, an eval harness, and a
  hard never-auto-submit guarantee.
- **GPT Researcher / Stanford STORM / LangChain Open Deep Research** — not job tools, but
  the architectures to copy for Group A: planner explodes the question, concurrent
  executors retrieve and summarise, publisher synthesises with citations.
