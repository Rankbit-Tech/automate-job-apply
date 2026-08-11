# JobPilot

Reads a list of companies from Excel, finds the relevant security opening on each careers
page, fills the application form (resume included), takes a screenshot — and **stops**.

Nothing is ever submitted until you click **Confirm & Submit** in the dashboard.

```
Excel ──▶ find role ──▶ classify fit ──▶ fill form ──▶ screenshot ──▶ ⏸ waiting for you
                                                                          │
                                                            you click Confirm & Submit
                                                                          ▼
                                                      reopen · refill · screenshot · submit
```

---

## Quick start — one command

```powershell
.\start.ps1
```

That is the whole thing. The first run creates the virtual environment, installs
everything (including Chromium), and opens the dashboard — where **Profile & files** takes
your details, your resume and your company list. Every run after that imports the
workbook, fills every pending application, and opens the dashboard.

```powershell
.\start.ps1 -Headed     # watch the browser work
.\start.ps1 -NoRun      # skip the fill pass, just open the dashboard
.\start.ps1 -Port 9000
```

Already have the venv? `jobpilot start` does the same thing without the bootstrap.

Requires Python 3.11+. On macOS/Linux, or if you prefer the steps by hand, see below.

---

## 1. Install by hand

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium
```

## 2. Set it up — from the dashboard

Open the dashboard and click **Profile & files**. Everything the pipeline needs lives in
that one panel:

1. **Your details** — name, email, phone, location, experience, notice period, expected
   CTC, LinkedIn. Required fields are validated by the same model the pipeline uses, so a
   typo'd email is rejected here rather than typed into fifty application forms.
2. **Screening answers** — short answers to the one-off questions forms ask ("willing to
   relocate", "require sponsorship"). The question text is matched as a substring.
   Anything you leave blank makes that row *Needs manual application* instead of being
   guessed at.
3. **Resume** — upload the PDF. It is checked for a real PDF header and saved to
   `data/input/resume.pdf`.
4. **Company list** — upload your `.xlsx`; it is imported immediately. Headers are matched
   by alias (`Company` / `Organisation` / `Employer`, `Careers Page URL` / `Career Page` /
   `Link`), a title row above the headers is fine, and bare domains without `https://`
   work. Your existing workbook will most likely just import as-is.

Saving writes `config/candidate.yaml`, which stays perfectly hand-editable if you prefer a
text editor — `config/candidate.example.yaml` documents every field. The dashboard refuses
to run the pipeline until the profile exists.

## 3. Run it

```powershell
jobpilot import      # workbook  -> local database
jobpilot run         # research + fill, stopping before every Submit
jobpilot serve       # dashboard at http://127.0.0.1:8765
```

Or do everything from the dashboard: **Import Excel** → **Run pipeline** → review → confirm.

Useful flags:

| Command | What it does |
|---|---|
| `jobpilot start` | Import + fill + open the dashboard, in one go |
| `jobpilot run --headed` | Watch the browser work (great for debugging a stubborn site) |
| `jobpilot run --scope all` | Re-process every row except the submitted ones |
| `jobpilot run --limit 5` | Try five companies first |
| `jobpilot status` | Print the status table in the terminal |
| `jobpilot export -o out.csv` | Write the status table to `.xlsx` or `.csv` |
| `jobpilot eval` | Score the classifier against postings you labelled by hand |
| `jobpilot discover --location India` | Find live openings on public ATS job boards |
| `jobpilot add <url>` | Add one job you found on LinkedIn, Naukri or anywhere else |
| `jobpilot browse --role "SOC Analyst" --location Bengaluru` | Read Indeed in a browser you are signed into |
| `jobpilot followups` | Applications worth chasing, longest wait first |
| `jobpilot coverage` | How much of each form got filled, per ATS |
| `jobpilot reset` | Clear the local database (does not un-submit anything) |

## 4. The dashboard

One row per company:

| Column | Meaning |
|---|---|
| **Company** | With a link to the careers page you supplied |
| **Role Found** | The specific posting, linked, plus the keywords that matched |
| **Fit** | `High` — matches your level · `Stretch` — related but over/under-qualified |
| **Status** | See below |
| **Screenshot** | The filled, *unsubmitted* form |
| **Action** | `Confirm & Submit`, `View draft`, `Open link`, or `Details` |

Statuses:

| Status | What to do |
|---|---|
| **Ready to submit** | Review the screenshot, then click **Confirm & Submit** |
| **Email — needs manual send** | Open the drafted email, attach your CV, send it yourself |
| **Needs manual application** | CAPTCHA, login wall, account-gated ATS, or a required question we refused to guess — the link is right there |
| **No matching role** | Nothing relevant listed today |
| **Submitted ✅** | Timestamped, with a post-submit screenshot |
| **Error** | Site failed after retries; the reason is on the row |

**Confirm All Ready** submits every ready row, one after another — still one deliberate
human click, still a dialog listing exactly what will be sent.

## 5. How the confirm gate actually works

This is the part worth understanding, because it is the whole point of the tool.

- The fill step (`browser/filler.py`) never clicks a submit control. `_guard_not_submit`
  raises `SubmitAttemptError` if any click target has `type="submit"` or submit-like text,
  so this is enforced at runtime, not by convention.
- Instead of holding a browser tab open per company, the fill step saves a **FillPlan**: a
  durable list of `(locator, value, action)` plus the submit button's locator. It survives
  a restart, a reboot, and a week of thinking about it.
- Submission lives in exactly one function, `browser/submitter.py::submit_application`.
  It refuses to run without a `HumanConfirmation`, and the only place that object is
  created is the dashboard's confirm endpoint, in response to your click.
- On confirm, the form is reopened from scratch, refilled from the plan, screenshotted
  again, and only then submitted. If any field fails to refill, **nothing is sent** and the
  row comes back to you.
- A row leaves `ready_to_submit` through an atomic compare-and-set in SQLite, so a double
  click, two browser tabs, or a concurrent batch cannot submit the same application twice.
- Every confirmation and submission is written to an append-only `events` table.

There is no auto-submit flag, no CLI submit command, and no environment variable that
changes any of the above.

## 6. How it avoids filling the wrong form

Careers pages are covered in forms that are not applications: job-alert signups, "get a
demo", newsletter boxes, search bars. Filling one of those and marking it **Ready to
submit** is the worst thing this tool could do, because you would confirm it believing you
had applied. So:

- **A link is only a role** if it lives at a job-shaped URL *or* its text names an actual
  role (analyst, engineer, specialist…). Security keywords alone are not enough — a blog
  headline about "the latest cybersecurity news" is not a job.
- **A form is only an application** if it has a resume upload, or an email field plus
  enough real detail fields. A form that is mostly "receive an alert every N days",
  "company size" or "subscribe" is rejected with a reason, and the row goes to
  *Needs manual application*.
- **Hidden duplicate forms are ignored.** Pages often ship an invisible mobile copy;
  scoring counts only visible fields, so values never disappear into the hidden one.
- **A submission is only "Submitted" if the site says so.** A bare redirect proves
  nothing. If the click landed but nothing confirmed it, the row still moves to Submitted
  (the click cannot be taken back) but keeps a visible warning telling you to verify.

## 7. What it deliberately will not do

- Solve CAPTCHAs or handle OTP/SMS verification — those rows are flagged for you.
- Create accounts on third-party sites. Workday, Taleo, SuccessFactors, iCIMS and job
  boards like Naukri/LinkedIn are recognised and marked **Needs manual application**.
- Send email. Drafts are written and shown; you press send.
- Answer demographic questions (gender, race, veteran, disability, date of birth) or tick
  marketing opt-ins. Both are left exactly as the site set them.
- Guess. If a required field can't be answered confidently, the row becomes **Needs manual
  application** with the unanswered fields listed, rather than being submitted with junk.

## 8. Tuning the matching

Everything lives in `config/settings.yaml`:

```yaml
matching:
  high_fit_keywords: [soc, dfir, vapt, siem, soar, security analyst, incident response, ...]
  stretch_keywords:  [security engineer, cloud security, appsec, grc, ...]
  exclude_keywords:  [intern, director, principal, head of, sales, security guard, ...]
  max_years_required: 5
```

Keywords are matched on word boundaries, so `soc` never fires on "**soc**ial" or
"as**soc**iate". A role whose title matches a high-fit keyword is **High**; a match only in
the description, or a senior title, or a posting asking for more than `max_years_required`
years, drops it to **Stretch**.

Screening questions are answered from the **Screening answers** section of Profile & files
(stored as `screening_answers` in `config/candidate.yaml`), keyed by any substring of the
question:

```yaml
screening_answers:
  "willing to relocate": "Yes"
  "notice period": "30 days"
  "require sponsorship": "No"
```

### Deep research (optional, free)

With a Gemini API key, each opening also gets read properly: the agent plans the questions
that decide the role, reads the posting, and returns a verdict where **every claim cites
the sentence it came from**. Claims the posting does not support are deleted before you
ever see them, and a verdict's confidence is capped by the share of its own claims that
survived — so reasoning built on invention arrives at zero confidence, not as a
confident lie.

```powershell
pip install -e ".[research]"
$env:GEMINI_API_KEY = "..."     # nothing is stored in a config file
jobpilot run
```

It uses the browser you are already driving, so there is no search API and no bill.

**The agent advises; it never decides.** When it disagrees with the keyword classifier the
row proceeds exactly as before and picks up a note — *"Keywords say high, research says
none (confidence 0.85) — worth reading before you confirm."* Nothing is ever suppressed on
a model's say-so. Without a key, research is simply off and everything works as it always
did.

### Checking the classifier instead of trusting it

```powershell
jobpilot eval                       # keyword baseline vs the research agent
jobpilot eval -o docs/eval.md       # markdown, ready to paste into this README
```

It prints precision, recall, F1, a confusion matrix, and every misclassified posting, for
each strategy. Samples the agent could not judge are reported as skipped and excluded
rather than counted as wrong — with the coverage shown next to the score, because
"0.88 on 34 of 40" is not the same claim as "0.88".

Copy `data/eval/example-samples.yaml` to `data/eval/samples.yaml` and replace the
synthetic rows with real postings you have labelled yourself, **before** you look at what
the classifier says. Numbers measured on the shipped examples prove only that the harness
runs.

### Finding the openings

```powershell
cp config/boards.example.yaml config/boards.yaml   # add company board slugs
jobpilot discover --location India --out data/input/companies.xlsx
jobpilot import
```

Discovery reads **public, unauthenticated** job board APIs — Greenhouse, Lever and Ashby.
They return the full job description inline, so every posting is classified (and researched,
with citations) without a browser ever opening.

It prints what it dropped and why:

```
2465 postings from 7 board(s), 0 failed -> 8 kept
(dropped 2353 on location, 104 on role, 0 duplicate)
```

That line is the feature, not decoration. These boards skew hard to US and EU employers —
in the run above, 2,353 of 2,465 live postings were outside India. A filter that silently
returned 8 rows would be indistinguishable from a broken one. Coverage is exactly what you
put in `config/boards.yaml`, so add the slugs of companies you actually want.

### LinkedIn, Indeed, Naukri

**JobPilot does not sign in to job boards and does not scrape them.** LinkedIn's User
Agreement names headless browsers specifically, and the account at risk would be yours — the
one thing you cannot afford to lose while job hunting.

Instead, browse those boards yourself and hand over the link:

```powershell
jobpilot add https://www.linkedin.com/jobs/view/123456
```

or paste it into the box in the dashboard toolbar. Most board Apply buttons redirect to the
employer's own Greenhouse or Lever, which JobPilot already fills — so a pasted link usually
gets the whole pipeline anyway.

### Reading Indeed directly

Plenty of employers post only on Indeed, where there is no public API to ask. For those:

```powershell
jobpilot browse --role "SOC Analyst" --location "Bengaluru, Karnataka" --import
jobpilot run
```

A **visible** browser opens on a saved profile under `data/browser-profile/`. Sign in
yourself the first time; the session is remembered afterwards. It reads the results pages
you asked for — three by default — and adds what fits to the worklist.

Three things it will not do, enforced in code rather than by intention:

- **It never handles your password.** There is no credential field anywhere in this project;
  you sign in by hand in a real window.
- **It never runs headless**, so you can watch it, solve a CAPTCHA if one appears, and close
  the window if you change your mind.
- **It never submits.** Found jobs become ordinary rows that stop at Confirm & Submit like
  everything else.

**The trade-off, stated plainly:** automating a signed-in session is against Indeed's terms
of use, and the account at risk is yours. The command says so and asks before it opens
anything. Low volume and human pacing are the mitigation, which is why the page cap is three
and every load waits — raise those and you raise the risk.

Only Indeed is supported, and only `in.indeed.com`. Probing on 2026-08-10: `www.indeed.com`
returned a Cloudflare challenge (403) and `naukri.com` returned Akamai's Access Denied (403),
both before any sign-in. An adapter that cannot load a page is not worth shipping, so neither
was.

### After you apply

```powershell
jobpilot followups          # what to chase, longest wait first
jobpilot followups --done 42
```

A follow-up becomes due again only after another full wait, so you get one polite nudge and
then another a week later — not the same row shouting every morning.

### Several resumes

Drop more than one PDF in `data/input/resumes/` and each posting gets the one whose wording
matches it best. Put `soc.txt` beside `soc.pdf` — plain text pasted out of your own CV — as
that is what gets matched; a PDF's bytes are not readable text. With no such folder, every
row keeps using your single resume exactly as before.

### Measuring it

```powershell
jobpilot eval        # classifier accuracy against postings you labelled
jobpilot coverage    # how much of each form was filled, per ATS
```

Both refuse to invent numbers. `coverage` says "no filled forms yet" rather than printing
zeros, and flags any ATS with fewer than ten forms as an anecdote rather than a measurement.

## 9. Layout

```
src/jobpilot/
  models.py            domain types (Application, FillPlan, Status, …)
  config.py            settings.yaml + candidate.yaml loading
  store/               SQLite schema and repository
  io_/excel.py         workbook reading (alias headers) and status export
  matching/            keyword scoring -> High / Stretch / No match
  research/            plan -> harvest -> assess; every claim cites its evidence
  eval/                score the classifier against hand-labelled postings
  sourcing/            discover openings via public ATS APIs; intake a pasted URL
  browsing/            read Indeed in a browser you signed into; never submits
  pipeline/followup.py what to chase, and when
  pipeline/trace.py    step-by-step record of what happened to each row
  browser/
    session.py         Playwright lifecycle, screenshots, artifacts
    careers.py         find the relevant opening on a careers site
    adapters.py        ATS registry (Greenhouse, Lever, Workday, Zoho, Keka, …)
    form_scan.py       read every control off a page in one pass
    field_rules.py     control -> canonical field -> value
    filler.py          fill the form; refuses to click submit
    submitter.py       the only code that submits, and only with a confirmation
  pipeline/            per-company orchestration, retries, email drafts
    reconcile.py       keyword vs research; the agent advises, never decides
  api/                 FastAPI dashboard, profile/resume/workbook endpoints, static UI
  cli.py               jobpilot init | import | run | serve | status | export
tests/                 unit tests + real-browser tests against local fixtures
data/                  your workbook, resume, database, screenshots (gitignored)
```

## 10. Tests

```powershell
pytest                       # includes real Chromium runs against tests/fixtures/
ruff check src tests
mypy
```

The browser tests assert the things that matter: the form gets filled, the resume is
attached, the marketing checkbox stays unticked, demographics stay blank — and
`window.__submitted` is still `false` when the fill step finishes.

## 11. Troubleshooting

**"Playwright executable doesn't exist"** — run `python -m playwright install chromium`.

**A site ends up "Needs manual application"** — open the row's Details for the reason. If
it is a required field we could not answer, add a matching entry to `screening_answers` and
re-run that row (`Reset` on the row, then **Run pipeline**).

**Nothing matches at a company you know is hiring** — the careers page probably renders its
list behind a search box or an unusual widget. Put the direct job-board URL
(Greenhouse/Lever/Workable link) in the workbook instead of the marketing page.

**A run feels slow** — raise `browser.concurrency` in `config/settings.yaml`. Three parallel
companies is a deliberate default: polite to the sites, easy on a laptop.

**You want to watch it** — `jobpilot run --headed`, or set `browser.headless: false`.
