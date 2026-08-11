/* The setup panel: your details, your resume, your company list — all from the UI.
 *
 * Saving writes config/candidate.yaml, so the file stays hand-editable; this is just a
 * nicer way to get it right. Everything here is typed into real application forms, which
 * is why the required fields are validated server-side by the same model the pipeline uses.
 *
 * Wrapped in an IIFE: this is a classic script sharing the global scope with app.js.
 */
(() => {
  "use strict";

  const { api, toast, openModal, closeModal, escapeHtml, refresh } = window.JP;

  const FIELDS = [
    { key: "first_name", label: "First name", required: true },
    { key: "last_name", label: "Last name", required: true },
    { key: "email", label: "Email", type: "email", required: true },
    { key: "phone", label: "Phone", required: true, hint: "Include the country code" },
    {
      key: "current_location",
      label: "Current location",
      required: true,
      hint: "City, State, Country",
    },
    { key: "experience_years", label: "Experience — years", type: "number", min: 0, max: 50 },
    { key: "experience_months", label: "…and months", type: "number", min: 0, max: 11 },
    { key: "current_company", label: "Current company", hint: "Asked by most forms" },
    { key: "current_title", label: "Current job title" },
    { key: "current_salary", label: "Current CTC", hint: "Free text, e.g. 4.8 LPA" },
    { key: "expected_salary", label: "Expected CTC" },
    { key: "notice_period", label: "Notice period", hint: "e.g. 30 days, Immediate" },
    { key: "linkedin_url", label: "LinkedIn" },
    { key: "github_url", label: "GitHub" },
    { key: "portfolio_url", label: "Portfolio" },
  ];

  const SUGGESTED_QUESTIONS = [
    "willing to relocate",
    "notice period",
    "authorized to work",
    "require sponsorship",
    "how did you hear",
    "what specifically about this role",
    "why {company}",
  ];

  function fieldRow(field, value) {
    const attrs = [
      `id="pf-${field.key}"`,
      `type="${field.type || "text"}"`,
      field.min !== undefined ? `min="${field.min}"` : "",
      field.max !== undefined ? `max="${field.max}"` : "",
    ]
      .filter(Boolean)
      .join(" ");

    return `
      <label class="form-field">
        <span>${escapeHtml(field.label)}${field.required ? ' <em class="req">*</em>' : ""}</span>
        <input class="input" ${attrs} value="${escapeHtml(value ?? "")}" />
        ${field.hint ? `<small>${escapeHtml(field.hint)}</small>` : ""}
      </label>`;
  }

  function answerRow(question = "", answer = "") {
    return `
      <div class="answer-row">
        <input class="input q" placeholder="question contains…" value="${escapeHtml(question)}" />
        <input class="input a" placeholder="your answer" value="${escapeHtml(answer)}" />
        <button class="icon-btn" data-role="drop-answer" title="Remove">✕</button>
      </div>`;
  }

  /** Multi-tab workbooks are the norm; only you know which tab is the company list. */
  function sheetPicker(workbook) {
    const sheets = (workbook.sheets || []).filter((s) => s.usable);
    if (sheets.length < 2) return "";
    return `
      <label class="form-field">
        <span>Which sheet holds your companies?</span>
        <select class="select" id="pf-sheet">
          ${sheets
            .map(
              (s) =>
                `<option value="${escapeHtml(s.name)}" ${
                  s.name === workbook.sheet ? "selected" : ""
                }>${escapeHtml(s.label)}</option>`
            )
            .join("")}
        </select>
        <small>Changing this replaces the imported list with that tab's (already-submitted
          rows are kept). Tabs full of job-board searches (Indeed, Naukri) mostly end up as
          “needs manual” — prefer the one with company careers pages.</small>
      </label>`;
  }

  function fileStatus(info, label) {
    if (!info.exists) return `<span class="muted">No ${label} yet</span>`;
    const size = info.size ? ` · ${Math.round(info.size / 1024)} KB` : "";
    return `<span class="ok-text">✓ ${escapeHtml(info.path)}${size}</span>
      <button class="icon-btn" data-drop-file="${label}" title="Remove this ${label}">🗑</button>`;
  }

  /** Delete an uploaded file after asking. Re-renders the row from the server's answer. */
  async function dropFile(kind) {
    const endpoint = kind === "resume" ? "/api/resume" : "/api/workbook";
    const extra =
      kind === "workbook"
        ? "\n\nThe companies already imported from it stay in your list."
        : "";
    if (!confirm(`Remove the ${kind} file?${extra}`)) return;

    await api(endpoint, { method: "DELETE", body: JSON.stringify({ confirm: true }) });
    const fresh = await api("/api/profile");
    document.getElementById(`pf-${kind}-status`).innerHTML = fileStatus(
      kind === "resume" ? fresh.resume : fresh.workbook,
      kind
    );
    toast(`${kind[0].toUpperCase()}${kind.slice(1)} removed.`, "ok");
    await refresh();
  }

  /**
   * Start a fresh search.
   *
   * Submitted rows are kept unless the user insists otherwise: they are the record of
   * where they have already applied, and losing it means applying twice.
   */
  async function clearCompanies() {
    if (!confirm("Clear the company list and start a fresh search?")) return;

    const keepSubmitted = confirm(
      "Keep the applications you have already submitted?\n\n" +
        "OK  — keep them, so you do not apply to the same employer twice.\n" +
        "Cancel — delete everything, including your submitted history."
    );

    const result = await api("/api/applications", {
      method: "DELETE",
      body: JSON.stringify({ confirm: true, keep_submitted: keepSubmitted }),
    });
    toast(
      `Cleared ${result.deleted} row(s)` + (keepSubmitted ? ", submitted kept." : "."),
      "ok"
    );
    closeModal();
    await refresh();
  }

  async function openSetup() {
    const data = await api("/api/profile");
    const profile = data.profile;
    const answers = Object.entries(profile.screening_answers || {});
    const rows = answers.length ? answers : SUGGESTED_QUESTIONS.map((q) => [q, ""]);

    openModal(
      "Profile & files",
      `<p class="muted">Saved to <code>${escapeHtml(data.path)}</code>. These values are typed
        into every application form, so check them once before your first run.</p>

       <div class="form-grid">${FIELDS.map((f) => fieldRow(f, profile[f.key])).join("")}</div>

       <label class="form-field">
         <span>Cover letter / “why this role” blurb</span>
         <textarea class="input" id="pf-cover_letter" rows="5"
           placeholder="Used when a form asks for a cover letter or a free-text answer.">${escapeHtml(
             profile.cover_letter ?? ""
           )}</textarea>
       </label>

       <h3 class="form-heading">Screening answers</h3>
       <p class="muted">Answers to the one-off questions forms ask. The question text is matched
         as a substring, so “notice period” answers “What is your notice period (in days)?”.
         Use <code>{company}</code> and <code>{role}</code> in an answer and they are replaced
         with the employer and posting — that is how a “Why us?” box gets your words instead of
         boilerplate. Anything left unanswered makes that row <em>Needs manual application</em>
         instead of being guessed at.</p>
       <div id="pf-answers">${rows.map(([q, a]) => answerRow(q, a)).join("")}</div>
       <button class="btn btn-small" id="pf-add-answer">+ Add question</button>

       <h3 class="form-heading">Files</h3>
       <div class="form-field">
         <span>Resume (PDF)</span>
         <div class="file-row">
           <input class="input" type="file" id="pf-resume" accept="application/pdf,.pdf" />
           <span id="pf-resume-status">${fileStatus(data.resume, "resume")}</span>
         </div>
       </div>
       <div class="form-field">
         <span>Company list (.xlsx)</span>
         <div class="file-row">
           <input class="input" type="file" id="pf-workbook" accept=".xlsx,.xlsm" />
           <span id="pf-workbook-status">${fileStatus(data.workbook, "workbook")}</span>
         </div>
         <small>Uploading imports it straight away. Company and careers-URL columns are
           detected by name.</small>
       </div>
       <div id="pf-sheet-wrap">${sheetPicker(data.workbook)}</div>

       <h3 class="form-heading">Start over</h3>
       <p class="muted">Clears the company list so you can search again from scratch.
          You will be asked whether to keep applications you have already submitted —
          keeping them is what stops you applying to the same employer twice.</p>
       <button class="btn btn-danger btn-small" id="pf-clear">Clear company data</button>`,
      `<button class="btn" data-act="close">Cancel</button>
       <button class="btn btn-primary" id="pf-save">Save profile</button>`
    );

    wire();
  }

  function wire() {
    const answers = document.getElementById("pf-answers");

    document.getElementById("pf-add-answer").addEventListener("click", () => {
      answers.insertAdjacentHTML("beforeend", answerRow());
    });

    answers.addEventListener("click", (event) => {
      const button = event.target.closest('[data-role="drop-answer"]');
      if (button) button.closest(".answer-row").remove();
    });

    document
      .getElementById("pf-resume")
      .addEventListener("change", (event) =>
        upload(event.target, "/api/resume", "pf-resume-status", "resume")
      );
    document
      .getElementById("pf-workbook")
      .addEventListener("change", (event) =>
        upload(event.target, "/api/workbook", "pf-workbook-status", "workbook")
      );

    // Delegated: the trash icons are re-rendered whenever a file row changes.
    document.getElementById("modal-body").addEventListener("click", (event) => {
      const button = event.target.closest("[data-drop-file]");
      if (!button) return;
      dropFile(button.dataset.dropFile).catch((error) => toast(error.message, "err"));
    });

    document
      .getElementById("pf-clear")
      .addEventListener("click", () =>
        clearCompanies().catch((error) => toast(error.message, "err"))
      );

    document.getElementById("pf-save").addEventListener("click", save);

    const sheet = document.getElementById("pf-sheet");
    if (sheet) sheet.addEventListener("change", () => reimport(sheet.value));
  }

  async function reimport(sheet) {
    const status = document.getElementById("pf-workbook-status");
    status.innerHTML = '<span class="spinner"></span>Importing…';
    try {
      const result = await api("/api/import", {
        method: "POST",
        body: JSON.stringify({ sheet }),
      });
      status.innerHTML = `<span class="ok-text">✓ ${result.imported} companies from “${escapeHtml(
        result.sheet
      )}”</span>`;
      toast(`Imported ${result.imported} companies from “${result.sheet}”.`, "ok");
      await refresh();
    } catch (error) {
      status.innerHTML = `<span class="err-text">${escapeHtml(error.message)}</span>`;
      toast(error.message, "err");
    }
  }

  async function upload(input, url, statusId, label) {
    const file = input.files[0];
    if (!file) return;

    const status = document.getElementById(statusId);
    status.innerHTML = '<span class="spinner"></span>Uploading…';
    const body = new FormData();
    body.append("file", file);

    try {
      const result = await api(url, { method: "POST", body });
      status.innerHTML = fileStatus({ exists: true, path: result.path, size: result.size }, label);
      if (result.imported === undefined) {
        toast(`Resume saved (${Math.round(result.size / 1024)} KB).`, "ok");
      } else {
        toast(
          `Workbook saved — imported ${result.imported} companies from “${result.sheet}”.`,
          "ok"
        );
        document.getElementById("pf-sheet-wrap").innerHTML = sheetPicker({
          sheet: result.sheet,
          sheets: result.sheets,
        });
        const sheet = document.getElementById("pf-sheet");
        if (sheet) sheet.addEventListener("change", () => reimport(sheet.value));
      }
      await refresh();
    } catch (error) {
      status.innerHTML = `<span class="err-text">${escapeHtml(error.message)}</span>`;
      toast(error.message, "err");
      input.value = "";
    }
  }

  async function save() {
    const payload = { screening_answers: {} };

    for (const field of FIELDS) {
      const raw = document.getElementById(`pf-${field.key}`).value.trim();
      payload[field.key] =
        field.type === "number" ? Number(raw || 0) : raw || (field.required ? "" : null);
    }

    const cover = document.getElementById("pf-cover_letter").value.trim();
    payload.cover_letter = cover || null;

    for (const row of document.querySelectorAll("#pf-answers .answer-row")) {
      const question = row.querySelector(".q").value.trim();
      const answer = row.querySelector(".a").value.trim();
      if (question && answer) payload.screening_answers[question] = answer;
    }

    const button = document.getElementById("pf-save");
    button.disabled = true;
    button.textContent = "Saving…";
    try {
      await api("/api/profile", { method: "PUT", body: JSON.stringify(payload) });
      toast("Profile saved.", "ok");
      closeModal();
      await refresh();
    } catch (error) {
      toast(error.message, "err");
      button.disabled = false;
      button.textContent = "Save profile";
    }
  }

  window.JP.openSetup = openSetup;
})();
