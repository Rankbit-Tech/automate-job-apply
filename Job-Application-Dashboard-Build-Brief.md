# Project Build Brief: Job Application Pipeline with Confirm-to-Submit Dashboard

**For:** Jay Rathod's job search (Propleadz / Rankbit Tech)
**Give this file to:** Claude Code (or Claude in a new project)
**Goal:** Automatically research + fill job applications across a list of companies, then let a human confirm each one (or a batch) before it's actually submitted.

---

## 1. What to build

A script + minimal local dashboard that:

1. Reads a list of companies/job links from an Excel file.
2. Visits each company's career page, finds a live, relevant open role, and fills out the application form (including resume upload).
3. Stops right before clicking Submit.
4. Shows the result in a simple dashboard — one row per company.
5. Lets a human click **Confirm & Submit** (per row, or a "Confirm All Ready" button) to actually submit that specific application.
6. Updates the row status once submitted.

**The core rule: nothing gets submitted without an explicit click from a human.** This is not negotiable in the build — do not add an auto-submit mode, a "submit everything automatically" flag, or anything that removes the per-row/batch confirm step. That confirm step is the entire point of this tool.

---

## 2. Inputs

- **Excel file**: company name, location, careers page URL (existing columns are fine — see attached workbook format).
- **Resume file**: a PDF to attach to each application.
- **Candidate profile** (small config file or form at the top of the dashboard): first name, last name, email, phone, current location, years/months of experience, current salary, expected salary, notice period, LinkedIn URL (optional).

## 3. Tech stack (suggested, adjust as needed)

- **Automation**: Python + Playwright (handles file uploads and JS-heavy sites reliably — this is important, a prior browser-extension-based approach failed specifically at file upload and JS-rendered "Apply" buttons).
- **Dashboard**: a simple local web UI — Flask/FastAPI backend serving a single-page frontend, or even a lightweight Streamlit app if that's faster to build. Doesn't need to be fancy. A plain HTML table with buttons is enough.
- **Storage**: a local SQLite DB or just a JSON/CSV file tracking each company's status is fine — no need for anything heavier.

## 4. Per-company pipeline logic

For each row in the input Excel:

1. Open the careers page URL.
2. Search for openings matching keywords: SOC, DFIR, VAPT, SIEM, SOAR, security analyst, incident response, threat hunting, cyber security, information security.
3. Classify:
   - **High fit** — matches Jay's level/role type
   - **Stretch** — related but over/under-qualified
   - **No match** — nothing relevant found
4. Determine how applications are accepted:
   - **Direct form** → fill it out completely, attach resume via Playwright's file input handling, stop before Submit.
   - **Email-only** (e.g. "send resume to careers@x.com") → draft the email text, do NOT send it, mark as "Email — needs manual send."
   - **Blocked** (CAPTCHA, login walls, broken links, JS click-throughs that can't be resolved) → mark as "Needs manual application," store the direct link.
5. Save a screenshot of the completed (unsubmitted) form for review.
6. Write the result to the dashboard/status store.

## 5. Dashboard UI (minimal)

One row per company:

| Company | Role Found | Fit | Status | Screenshot | Action |
|---|---|---|---|---|---|
| Example Co | SOC Analyst L1 | High | Ready to submit | [view] | **[Confirm & Submit]** |
| Example Co 2 | — | — | No matching role | — | — |
| Example Co 3 | Security Analyst | High | Needs manual application (link) | — | [open link] |
| Example Co 4 | Cloud Security Eng | High | Email — needs manual send | [view draft] | [copy email] |

Controls needed:
- A **"Confirm & Submit"** button per row where status = "Ready to submit." Clicking it triggers the actual Submit click on that saved, filled form, then updates status to "✅ Submitted [timestamp]."
- Optional: a **"Confirm All Ready"** button at the top, for batch approval instead of clicking one at a time.
- A simple filter/sort by status so the "Ready to submit" rows are easy to find.

No login system, no multi-user support, no styling requirements beyond readable — this is a personal tool for one person.

## 6. Non-goals (explicitly out of scope)

- No fully autonomous submission mode of any kind.
- No solving CAPTCHAs or handling SMS/OTP verification — flag and skip.
- No sending emails automatically — draft only, human sends.
- No account creation on third-party sites.

## 7. Deliverables

- The Python automation script(s).
- The dashboard app (whatever's simplest — Flask, FastAPI, or Streamlit).
- A short `README.md` explaining how to run it locally: install steps, how to point it at the Excel file and resume, how to start the dashboard.

## 8. Nice-to-haves (only if time allows, not required for v1)

- Re-run capability: skip companies already marked "Submitted" on subsequent runs.
- Export the final status table back to Excel/CSV.
- Basic retry/error logging per company so one bad site doesn't crash the whole batch.
