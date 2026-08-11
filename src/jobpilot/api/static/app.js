/* JobPilot dashboard.
 *
 * The submit buttons here are the only way an application ever gets sent, and each one
 * goes through a confirmation dialog that shows what is about to happen.
 */

const state = {
  rows: [],
  summary: null,
  filter: "all",
  search: "",
  busy: new Set(),
  polling: null,
};

const STATUS_ORDER = [
  ["ready_to_submit", "Ready to submit"],
  ["email_manual", "Email — manual send"],
  ["needs_manual", "Needs manual"],
  ["submitted", "Submitted"],
  ["no_match", "No match"],
  ["pending", "Pending"],
  ["error", "Error"],
  ["skipped", "Skipped"],
];

const $ = (id) => document.getElementById(id);

/* ---------------------------------------------------------------- api */

async function api(path, options = {}) {
  const isForm = options.body instanceof FormData;
  const response = await fetch(path, {
    headers: isForm ? undefined : { "Content-Type": "application/json" },
    ...options,
  });
  const text = await response.text();

  // A 500 returns plain "Internal Server Error", not JSON. Parsing blindly turned every
  // server fault into "Unexpected token 'I'", which told the user nothing.
  let payload = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    if (response.ok) throw new Error("The server sent a response we could not read.");
  }

  if (!response.ok) {
    const reason = describeError(payload) || text.trim().slice(0, 200);
    throw new Error(`${response.status} ${response.statusText}${reason ? ` — ${reason}` : ""}`);
  }
  return payload;
}

/** FastAPI returns a list of field errors for 422s; flatten it into one sentence. */
function describeError(payload) {
  const detail = payload?.detail;
  if (!detail) return null;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => `${(item.loc || []).slice(-1)[0] ?? "field"}: ${item.msg}`)
      .join(" · ");
  }
  return JSON.stringify(detail);
}

/* ------------------------------------------------------------- freshness */

/**
 * Routes this page needs from the server.
 *
 * Static files are read from disk on every request, but FastAPI's routes are fixed when
 * the process starts. Edit the code while `jobpilot serve` is running and you get new
 * buttons talking to an old API — which surfaces as a bare "404 Not Found" that explains
 * nothing. Asking the server's own OpenAPI spec what it has needs no version numbers to
 * keep in sync and cannot drift.
 */
const REQUIRED_ROUTES = ["/api/discover", "/api/applications/bulk-urls"];

let staleServer = false;

async function checkServerFreshness() {
  try {
    const spec = await api("/openapi.json");
    const have = new Set(Object.keys(spec?.paths || {}));
    staleServer = REQUIRED_ROUTES.some((route) => !have.has(route));
  } catch {
    staleServer = false; // could not tell — better silent than crying wolf
  }
}

/* ---------------------------------------------------------------- render */

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );
}

function fitBadge(fit) {
  const label = { high: "High", stretch: "Stretch", none: "—" }[fit] || "—";
  return `<span class="badge fit-${fit}">${label}</span>`;
}

/**
 * A second opinion, shown next to the keyword fit.
 *
 * The keyword classifier decides what the pipeline does; research only ever advises. So
 * this marks agreement, disagreement, or "asked but could not answer" — and disagreement
 * is the one worth your eye before you confirm.
 */
function researchMark(row) {
  if (!row.has_research) return "";

  if (row.research_degraded || row.research_fit === null) {
    return '<div class="sub research-quiet" title="Research ran but could not reach a grounded verdict">researched — no verdict</div>';
  }

  const confidence = Math.round((row.research_confidence ?? 0) * 100);
  if (row.research_fit === row.fit) {
    return `<div class="sub research-agree" title="The research agent agrees">✓ research agrees · ${confidence}%</div>`;
  }
  return `<div class="sub research-disagree" title="Keywords and research disagree — open Details">⚠ research says ${escapeHtml(row.research_fit)} · ${confidence}%</div>`;
}

function statusBadge(row) {
  const spinner = ["running", "submitting"].includes(row.status) ? '<span class="spinner"></span>' : "";
  const cls = row.status === "ready_to_submit" ? "status-ready" : `status-${row.status}`;
  // Timestamps are stored in UTC; show them in the reader's own timezone.
  const label = row.submitted_at
    ? `Submitted ${new Date(row.submitted_at).toLocaleString()}`
    : row.status_label;
  let extra = "";
  if (row.status === "ready_to_submit" && row.fields_total) {
    extra = `<div class="sub">${row.fields_filled}/${row.fields_total} fields filled</div>`;
  } else if (row.error_message) {
    extra = `<div class="sub">${escapeHtml(row.error_message)}</div>`;
  }
  return `<span class="badge ${cls}">${spinner}${escapeHtml(label)}</span>${extra}`;
}

function actionsFor(row) {
  const busy = state.busy.has(row.id);
  const buttons = [];

  if (row.can_submit) {
    buttons.push(
      `<button class="btn btn-primary btn-small" data-act="confirm" data-id="${row.id}" ${
        busy ? "disabled" : ""
      }>${busy ? "Submitting…" : "Confirm &amp; Submit"}</button>`
    );
  }
  if (row.status === "email_manual") {
    buttons.push(`<button class="btn btn-small" data-act="email" data-id="${row.id}">View draft</button>`);
  }
  if (row.status === "needs_manual" || row.status === "error") {
    const link = row.role_url || row.careers_url;
    buttons.push(`<a class="btn btn-small" href="${escapeHtml(link)}" target="_blank" rel="noopener">Open link</a>`);
  }
  if (row.status === "submitted") {
    buttons.push(`<button class="btn btn-small" data-act="detail" data-id="${row.id}">Receipt</button>`);
  }
  if (!buttons.length) {
    buttons.push(`<button class="btn btn-small btn-quiet" data-act="detail" data-id="${row.id}">Details</button>`);
  }
  return `<div class="actions">${buttons.join("")}</div>`;
}

function visibleRows() {
  const needle = state.search.trim().toLowerCase();
  return state.rows.filter((row) => {
    if (state.filter !== "all" && row.status !== state.filter) return false;
    if (!needle) return true;
    return `${row.company} ${row.role_title || ""} ${row.location || ""}`.toLowerCase().includes(needle);
  });
}

function renderRows() {
  const rows = visibleRows();
  $("empty").hidden = rows.length > 0;
  $("rows").innerHTML = rows
    .map(
      (row) => `
      <tr>
        <td>
          <div class="company">${escapeHtml(row.company)}</div>
          <div class="sub">${escapeHtml(row.location || "")}
            <a href="${escapeHtml(row.careers_url)}" target="_blank" rel="noopener">careers ↗</a>
          </div>
        </td>
        <td>
          ${
            row.role_url
              ? `<a href="${escapeHtml(row.role_url)}" target="_blank" rel="noopener">${escapeHtml(row.role_title || "View posting")}</a>`
              : `<span class="muted">${escapeHtml(row.role_title || "—")}</span>`
          }
          ${row.matched_keywords.length ? `<div class="sub">${escapeHtml(row.matched_keywords.slice(0, 4).join(", "))}</div>` : ""}
        </td>
        <td>${fitBadge(row.fit)}${researchMark(row)}</td>
        <td>${statusBadge(row)}</td>
        <td>${
          row.has_screenshot
            ? `<button class="btn btn-small btn-quiet" data-act="shot" data-id="${row.id}">view</button>`
            : '<span class="muted">—</span>'
        }</td>
        <td>${actionsFor(row)}</td>
      </tr>`
    )
    .join("");
}

function renderChips() {
  const counts = state.summary?.counts || {};
  const total = state.summary?.total || 0;
  const chips = [`<button class="chip ${state.filter === "all" ? "active" : ""}" data-filter="all">All <b>${total}</b></button>`];
  for (const [key, label] of STATUS_ORDER) {
    if (!counts[key]) continue;
    chips.push(
      `<button class="chip ${state.filter === key ? "active" : ""}" data-filter="${key}">${label} <b>${counts[key]}</b></button>`
    );
  }
  $("chips").innerHTML = chips.join("");
}

function renderHeader() {
  const summary = state.summary;
  if (!summary) return;
  const c = summary.candidate;
  $("candidate").innerHTML = summary.profile_configured
    ? `<strong>${escapeHtml(c.name)}</strong>${escapeHtml(c.email)} · ${escapeHtml(
        c.phone
      )} · ${escapeHtml(c.experience)} experience`
    : '<strong>No profile yet</strong>Open “Profile & files” to add your details';

  const warnings = [];
  if (staleServer) {
    warnings.push(
      "This page is newer than the server running it, so <strong>Find jobs</strong> and " +
        "<strong>+ Add links</strong> will fail with <code>404 Not Found</code>. " +
        "Stop <code>jobpilot serve</code> and start it again."
    );
  }
  if (!summary.profile_configured) {
    warnings.push(
      'Your details are not set up yet — open <strong>Profile &amp; files</strong> to add them. ' +
        'The pipeline needs them before it can fill anything.'
    );
  }
  if (summary.profile_placeholder) {
    warnings.push(
      `Your profile still uses the example email <code>${escapeHtml(c.email)}</code> — ` +
        "fix it in <strong>Profile &amp; files</strong> before you confirm anything."
    );
  }
  if (!summary.resume_exists) {
    warnings.push(
      `No resume at <code>${escapeHtml(summary.resume)}</code> — upload one in ` +
        "<strong>Profile &amp; files</strong>, otherwise applications go out without a CV."
    );
  }
  if (!summary.excel_exists) {
    warnings.push(
      `No workbook at <code>${escapeHtml(summary.excel)}</code> — upload your company list in ` +
        "<strong>Profile &amp; files</strong>."
    );
  }
  $("warnings").hidden = warnings.length === 0;
  $("warnings").innerHTML =
    warnings.map((w) => `<p>${w}</p>`).join("") +
    (warnings.length ? '<p><button class="btn btn-small" data-act="setup">Open setup</button></p>' : "");

  // With no workbook there is nothing to import, so the button stops promising one and
  // offers the upload instead — a button whose only outcome is a red toast is a trap.
  $("btn-import").textContent = summary.excel_exists ? "Import Excel" : "Upload Excel";
  $("btn-import").title = summary.excel_exists
    ? `Re-read ${summary.excel}`
    : "No company list yet — opens Profile & files so you can upload one";

  const running = summary.running;
  $("btn-run").disabled = running || !summary.profile_configured;
  $("btn-run").title = summary.profile_configured ? "" : "Add your profile details first";
  $("btn-run").textContent = running ? "Running…" : "Run pipeline";
  $("btn-stop").hidden = !running;

  const ready = state.rows.filter((r) => r.can_submit);
  $("batch-bar").hidden = ready.length === 0;
  $("batch-label").textContent = `${ready.length} application${ready.length === 1 ? "" : "s"} filled and waiting for your confirmation.`;
}

function render() {
  renderHeader();
  renderChips();
  renderRows();
}

/* ---------------------------------------------------------------- data */

async function refresh() {
  const [summary, rows] = await Promise.all([api("/api/summary"), api("/api/applications")]);
  state.summary = summary;
  state.rows = rows;
  render();
  syncPolling(summary.running);
}

function syncPolling(running) {
  const shouldPoll = running || state.busy.size > 0;
  if (shouldPoll && !state.polling) {
    state.polling = setInterval(() => refresh().catch(() => {}), 3500);
  } else if (!shouldPoll && state.polling) {
    clearInterval(state.polling);
    state.polling = null;
  }
}

/* ---------------------------------------------------------------- modal */

function openModal(title, bodyHtml, footHtml = "") {
  $("modal-title").textContent = title;
  $("modal-body").innerHTML = bodyHtml;
  $("modal-foot").innerHTML = footHtml || '<button class="btn" data-act="close">Close</button>';
  $("modal").hidden = false;
}

function closeModal() {
  $("modal").hidden = true;
  $("modal-body").innerHTML = "";
}

function toast(message, kind = "") {
  const node = document.createElement("div");
  node.className = `toast ${kind}`;
  node.textContent = message;
  $("toasts").append(node);
  setTimeout(() => node.remove(), 6000);
}

/* ---------------------------------------------------------------- actions */

async function showConfirmDialog(id) {
  const detail = await api(`/api/applications/${id}`);
  const row = detail.row;
  const warning = row.unfilled_required.length
    ? `<div class="callout">Unanswered required fields: ${escapeHtml(row.unfilled_required.join(", "))}</div>`
    : "";

  openModal(
    `Submit application to ${row.company}?`,
    `${warning}
     <dl>
       <dt>Role</dt><dd>${escapeHtml(row.role_title || "—")}</dd>
       <dt>Posting</dt><dd><a href="${escapeHtml(row.role_url || row.careers_url)}" target="_blank" rel="noopener">${escapeHtml(row.role_url || row.careers_url)}</a></dd>
       <dt>Fields filled</dt><dd>${row.fields_filled} of ${row.fields_total}</dd>
     </dl>
     <p class="muted">On confirm, JobPilot reopens the form, re-enters these values, takes a fresh screenshot, and clicks Submit once.</p>
     ${detail.screenshot ? `<img src="${detail.screenshot}" alt="Filled form for ${escapeHtml(row.company)}" />` : ""}`,
    `<button class="btn" data-act="close">Cancel</button>
     <button class="btn btn-danger" data-act="do-submit" data-id="${id}">Yes, submit now</button>`
  );
}

async function submitOne(id) {
  closeModal();
  state.busy.add(id);
  render();
  syncPolling(true);
  try {
    const result = await api(`/api/applications/${id}/submit`, {
      method: "POST",
      body: JSON.stringify({ confirm: true }),
    });
    toast(result.message, result.ok ? "ok" : "err");
  } catch (error) {
    toast(error.message, "err");
  } finally {
    state.busy.delete(id);
    await refresh();
  }
}

async function showBatchDialog() {
  const ready = state.rows.filter((r) => r.can_submit);
  if (!ready.length) return;
  openModal(
    `Submit ${ready.length} application${ready.length === 1 ? "" : "s"}?`,
    `<p>These applications will be submitted one after another:</p>
     <ul>${ready.map((r) => `<li>${escapeHtml(r.company)} — ${escapeHtml(r.role_title || "role")}</li>`).join("")}</ul>
     <p class="muted">Each form is reopened, refilled and screenshotted before its Submit is clicked.</p>`,
    `<button class="btn" data-act="close">Cancel</button>
     <button class="btn btn-danger" data-act="do-batch">Yes, submit all ${ready.length}</button>`
  );
}

async function submitBatch() {
  const ids = state.rows.filter((r) => r.can_submit).map((r) => r.id);
  closeModal();
  ids.forEach((id) => state.busy.add(id));
  render();
  syncPolling(true);
  try {
    const result = await api("/api/applications/submit-batch", {
      method: "POST",
      body: JSON.stringify({ confirm: true, ids }),
    });
    toast(`${result.submitted} submitted, ${result.failed} failed.`, result.failed ? "err" : "ok");
    result.results.filter((r) => !r.ok).forEach((r) => toast(r.message, "err"));
  } catch (error) {
    toast(error.message, "err");
  } finally {
    state.busy.clear();
    await refresh();
  }
}

async function showScreenshot(id) {
  const detail = await api(`/api/applications/${id}`);
  const shots = [
    detail.submitted_screenshot ? ["After submit", detail.submitted_screenshot] : null,
    detail.screenshot ? ["Filled form (not submitted)", detail.screenshot] : null,
  ].filter(Boolean);
  openModal(
    `${detail.row.company} — screenshots`,
    shots.map(([label, url]) => `<p class="muted">${label}</p><img src="${url}" alt="${label}" />`).join("") ||
      '<p class="muted">No screenshot saved for this row.</p>'
  );
}

async function showEmailDraft(id) {
  const detail = await api(`/api/applications/${id}`);
  const draft = detail.email_draft;
  if (!draft) {
    toast("No email draft for this row.", "err");
    return;
  }
  openModal(
    `Email draft — ${detail.row.company}`,
    `<dl><dt>To</dt><dd>${escapeHtml(draft.to)}</dd><dt>Subject</dt><dd>${escapeHtml(draft.subject)}</dd></dl>
     <pre id="draft-body">${escapeHtml(draft.body)}</pre>
     <p class="muted">${escapeHtml(draft.attachment_hint)} JobPilot never sends email.</p>`,
    `<button class="btn" data-act="copy-draft">Copy text</button>
     <a class="btn btn-primary" href="${escapeHtml(draft.mailto)}">Open in mail client</a>`
  );
}

/**
 * The research dossier: what the agent concluded, the exact sentence behind every claim,
 * and — deliberately — the claims that were deleted for not having one.
 *
 * Showing the discarded claims is the point. An assistant that only shows you what it got
 * right gives you no way to calibrate how much to trust the rest.
 */
function researchPanel(research) {
  if (!research) return "";

  const verdict = research.verdict;
  const byId = Object.fromEntries((research.evidence || []).map((e) => [e.id, e]));

  const cite = (evidenceId) => {
    const source = byId[evidenceId];
    if (!source) return "";
    return `<details class="cite">
        <summary>${escapeHtml(evidenceId)}</summary>
        <blockquote>${escapeHtml(source.snippet)}</blockquote>
        <a href="${escapeHtml(source.url)}" target="_blank" rel="noopener">source ↗</a>
      </details>`;
  };

  const claims = (verdict?.claims || [])
    .map(
      (claim) => `<li>
         <div>${escapeHtml(claim.text)}</div>
         <div class="cites">${(claim.evidence_ids || []).map(cite).join("")}</div>
       </li>`
    )
    .join("");

  const rejected = (research.rejected_claims || [])
    .map(
      (claim) =>
        `<li><s>${escapeHtml(claim.text)}</s> <span class="muted">— ${escapeHtml(claim.reason)}</span></li>`
    )
    .join("");

  const questions = (research.questions || [])
    .map((question) => `<li>${escapeHtml(question)}</li>`)
    .join("");

  // The grid's fitBadge renders "none" as an em dash, which reads as "no data" here rather
  // than "the agent decided against it". A verdict deserves a word.
  const label = { high: "High fit", stretch: "Stretch", none: "Not a fit" }[verdict?.fit];
  const header = verdict
    ? `<span class="badge fit-${escapeHtml(verdict.fit)}">${escapeHtml(label || verdict.fit)}</span>
       <span class="muted">confidence ${Math.round((verdict.confidence ?? 0) * 100)}%</span>`
    : '<span class="muted">no verdict</span>';

  return `
    <hr />
    <p class="muted">Research</p>
    <p>${header}</p>
    ${verdict?.summary ? `<p>${escapeHtml(verdict.summary)}</p>` : ""}
    ${
      research.degraded
        ? `<p class="research-quiet">Incomplete: ${escapeHtml(research.degraded_reason || "")}</p>`
        : ""
    }
    ${questions ? `<p class="muted">Questions asked</p><ul>${questions}</ul>` : ""}
    ${
      claims
        ? `<p class="muted">Findings — every one cites the sentence it came from</p><ul class="claims">${claims}</ul>`
        : '<p class="muted">No claim survived the citation check.</p>'
    }
    ${
      rejected
        ? `<p class="muted">Discarded — the evidence did not support these</p><ul class="rejected">${rejected}</ul>`
        : ""
    }
    <p class="sub">${escapeHtml(research.model || "?")} · prompt ${escapeHtml(research.prompt_version || "?")} · ${research.llm_calls ?? 0} call(s)</p>`;
}

/**
 * D4 — what the pipeline did to this row, step by step.
 *
 * The bar widths are relative to the slowest step, so the one that ate the run is obvious
 * without reading any numbers.
 */
function tracePanel(steps) {
  if (!steps || !steps.length) return "";

  const slowest = Math.max(...steps.map((s) => s.duration_ms || 0), 1);
  const total = steps.reduce((sum, s) => sum + (s.duration_ms || 0), 0);

  const rows = steps
    .map((step) => {
      const ms = step.duration_ms || 0;
      const width = Math.max(2, Math.round((ms / slowest) * 100));
      return `<tr class="${step.failed ? "step-failed" : ""}">
          <td>${escapeHtml(step.name)}</td>
          <td class="step-bar"><span style="width:${width}%"></span></td>
          <td class="step-ms">${(ms / 1000).toFixed(1)}s</td>
          <td class="sub">${escapeHtml(step.detail || "")}</td>
        </tr>`;
    })
    .join("");

  return `<hr />
    <p class="muted">What happened — ${(total / 1000).toFixed(1)}s total</p>
    <table class="grid trace-grid"><tbody>${rows}</tbody></table>`;
}

/**
 * D2 — every field, what went in, and why a blank one is blank.
 *
 * The unanswered fields are the actionable half: each one is a screening answer you could
 * add to your profile so the next form fills itself.
 */
function fillDiffPanel(plan) {
  if (!plan || !plan.actions || !plan.actions.length) return "";

  const rows = plan.actions
    .map((action) => {
      const value = action.value ? escapeHtml(action.value) : "";
      const status = action.applied
        ? '<span class="field-ok">filled</span>'
        : `<span class="field-gap">${escapeHtml(action.error || "not answered")}</span>`;
      return `<tr>
          <td>${escapeHtml(action.label_text || action.field_key)}${
            action.required ? ' <span class="field-req">*</span>' : ""
          }</td>
          <td class="field-value">${value || "<span class='muted'>—</span>"}</td>
          <td>${status}</td>
        </tr>`;
    })
    .join("");

  const filled = plan.actions.filter((a) => a.applied).length;
  return `<hr />
    <p class="muted">What was typed into the form — ${filled}/${plan.actions.length} fields</p>
    <table class="grid fill-grid">
      <thead><tr><th>Field</th><th>Value</th><th>Status</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

async function showDetail(id) {
  const detail = await api(`/api/applications/${id}`);
  const row = detail.row;
  const events = detail.events
    .map((e) => `<li>${escapeHtml(e.at.slice(0, 19).replace("T", " "))} — ${escapeHtml(e.kind)}: ${escapeHtml(e.message)}</li>`)
    .join("");
  openModal(
    `${row.company} — details`,
    `<dl>
       <dt>Status</dt><dd>${escapeHtml(row.status_label)}</dd>
       <dt>Role</dt><dd>${escapeHtml(row.role_title || "—")}</dd>
       <dt>Channel</dt><dd>${escapeHtml(row.channel)}</dd>
       <dt>Attempts</dt><dd>${row.attempts}</dd>
       ${row.error_message ? `<dt>Note</dt><dd>${escapeHtml(row.error_message)}</dd>` : ""}
     </dl>
     ${row.notes.length ? `<ul>${row.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul>` : ""}
     ${researchPanel(detail.research)}
     ${fillDiffPanel(detail.fill_plan)}
     ${tracePanel(detail.trace)}
     <hr />
     <p class="muted">History</p>
     <ul>${events || "<li>No events</li>"}</ul>
     ${detail.submitted_screenshot ? `<img src="${detail.submitted_screenshot}" alt="Submitted form" />` : ""}`
  );
}

/* ---------------------------------------------------------------- sourcing */

/**
 * Search live job boards by role and location.
 *
 * Nothing is saved until you tick rows and press Add. Searching is a look, not a
 * commitment, so a bad search costs nothing but the wait.
 */
function showFindDialog() {
  openModal(
    "Find jobs",
    `<div class="find-form">
       <label>Role <input id="find-role" class="input" placeholder="SOC Analyst" /></label>
       <label>Location <input id="find-location" class="input" placeholder="India" /></label>
     </div>
     <p class="sub">Searches public Greenhouse, Lever and Ashby boards listed in
        <code>config/boards.yaml</code>. Leave a field blank to not filter on it.</p>
     <div id="find-results"></div>`,
    `<button class="btn" data-act="close">Close</button>
     <button class="btn btn-primary" id="btn-run-find">Search</button>`
  );

  $("btn-run-find").addEventListener("click", () => {
    runFind().catch((error) => toast(error.message, "err"));
  });
  $("find-role").focus();
}

async function runFind() {
  const role = $("find-role").value.trim();
  const location = $("find-location").value.trim();
  const results = $("find-results");
  results.innerHTML = '<p class="muted">Searching…</p>';

  const found = await api("/api/discover", {
    method: "POST",
    body: JSON.stringify({ role, location }),
  });

  if (!found.postings.length) {
    results.innerHTML = `<p class="muted">${escapeHtml(found.summary)}</p>
      <p>Nothing matched. Coverage is exactly the companies listed in
         <code>config/boards.yaml</code> — add more board slugs, or widen the filters.</p>`;
    return;
  }

  const rows = found.postings
    .map(
      (posting, index) => `<tr>
         <td><input type="checkbox" class="find-pick" id="pick-${index}" checked
                    data-url="${escapeHtml(posting.url)}"
                    data-company="${escapeHtml(posting.company)}"
                    data-location="${escapeHtml(posting.location || "")}" /></td>
         <td><label for="pick-${index}">${escapeHtml(posting.company)}</label></td>
         <td><a href="${escapeHtml(posting.url)}" target="_blank" rel="noopener">${escapeHtml(posting.title)}</a></td>
         <td>${escapeHtml(posting.location || "—")}</td>
         <td>${fitBadge(posting.fit)}</td>
       </tr>`
    )
    .join("");

  results.innerHTML = `<p class="sub">${escapeHtml(found.summary)}</p>
    <table class="grid find-grid">
      <thead><tr><th></th><th>Company</th><th>Role</th><th>Location</th><th>Fit</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;

  $("modal-foot").innerHTML = `<button class="btn" data-act="close">Close</button>
    <button class="btn btn-primary" id="btn-add-found">Add selected</button>`;
  $("btn-add-found").addEventListener("click", () => {
    addSelected().catch((error) => toast(error.message, "err"));
  });
}

async function addSelected() {
  // Send company and location too. The board already told us both; re-deriving them from
  // the URL downstream would turn "Acme Security" into "Acme".
  const items = [...document.querySelectorAll(".find-pick:checked")].map((box) => ({
    url: box.dataset.url,
    company: box.dataset.company,
    location: box.dataset.location,
  }));
  if (!items.length) {
    toast("Nothing selected.", "err");
    return;
  }

  const result = await api("/api/applications/bulk-urls", {
    method: "POST",
    body: JSON.stringify({ items }),
  });
  closeModal();
  toast(`Added ${result.added} job(s)`, "ok");
  await refresh();
}

/**
 * Paste a block of links.
 *
 * This is the whole of JobPilot's LinkedIn/Naukri/Indeed story: you search there yourself,
 * copy the links, paste them here. Nothing signs in to a job board on your behalf, which is
 * what keeps your account out of their automation detection.
 */
function showAddLinksDialog() {
  openModal(
    "Add links",
    `<p class="sub">One URL per line. Paste as many as you like — LinkedIn, Naukri,
        Indeed, or a company careers page.</p>
     <textarea id="bulk-urls" class="input bulk-urls" rows="10"
               placeholder="https://www.linkedin.com/jobs/view/123456&#10;https://boards.greenhouse.io/stripe/jobs/456"></textarea>`,
    `<button class="btn" data-act="close">Close</button>
     <button class="btn btn-primary" id="btn-add-bulk">Add</button>`
  );

  $("btn-add-bulk").addEventListener("click", () => {
    addPastedLinks().catch((error) => toast(error.message, "err"));
  });
  $("bulk-urls").focus();
}

async function addPastedLinks() {
  const urls = $("bulk-urls").value.split(/[\r\n,]+/);
  const result = await api("/api/applications/bulk-urls", {
    method: "POST",
    body: JSON.stringify({ urls }),
  });

  if (result.failed.length) {
    const reasons = result.failed
      .map((f) => `<li>${escapeHtml(f.url || "(blank)")} — ${escapeHtml(f.reason)}</li>`)
      .join("");
    $("modal-body").innerHTML =
      `<p>Added ${result.added}. These lines were not URLs:</p><ul>${reasons}</ul>`;
  } else {
    closeModal();
  }

  toast(`Added ${result.added} job(s)`, "ok");
  await refresh();
}

/* ---------------------------------------------------------------- events */

document.addEventListener("click", async (event) => {
  const target = event.target.closest("[data-act], [data-filter]");
  if (!target) return;

  if (target.dataset.filter) {
    state.filter = target.dataset.filter;
    render();
    return;
  }

  const id = Number(target.dataset.id);
  try {
    switch (target.dataset.act) {
      case "close": closeModal(); break;
      case "setup": await window.JP.openSetup(); break;
      case "confirm": await showConfirmDialog(id); break;
      case "do-submit": await submitOne(id); break;
      case "do-batch": await submitBatch(); break;
      case "shot": await showScreenshot(id); break;
      case "email": await showEmailDraft(id); break;
      case "detail": await showDetail(id); break;
      case "copy-draft":
        await navigator.clipboard.writeText($("draft-body").textContent);
        toast("Draft copied to clipboard.", "ok");
        break;
    }
  } catch (error) {
    toast(error.message, "err");
  }
});

$("btn-find").addEventListener("click", showFindDialog);
$("btn-add-url").addEventListener("click", showAddLinksDialog);

/**
 * Start a fresh search.
 *
 * In the toolbar rather than buried in the profile panel, because "start over" is a thing
 * you go looking for and a scrolling modal is not where you find it.
 *
 * Submitted rows are kept unless you insist otherwise: they are the record of where you
 * have already applied, and losing it means applying to the same employer twice.
 */
async function clearCompanyData() {
  if (!confirm("Clear the company list and start a fresh search?")) return;

  const keepSubmitted = confirm(
    "Keep the applications you have already submitted?\n\n" +
      "OK — keep them, so you do not apply to the same employer twice.\n" +
      "Cancel — delete everything, including your submitted history."
  );

  const result = await api("/api/applications", {
    method: "DELETE",
    body: JSON.stringify({ confirm: true, keep_submitted: keepSubmitted }),
  });
  toast(`Cleared ${result.deleted} row(s)${keepSubmitted ? ", submitted kept" : ""}.`, "ok");
  await refresh();
}

$("btn-clear").addEventListener("click", () => {
  clearCompanyData().catch((error) => toast(error.message, "err"));
});

/* ------------------------------------------------------------ review queue */

/**
 * D5 — move through the queue without reaching for the mouse.
 *
 *   j / k   next / previous row
 *   d       details for the selected row
 *   s       its screenshot
 *   Enter   confirm and submit it (only ever opens the dialog — the click is still yours)
 *   ?       what the keys do
 *
 * Deliberately no key that submits directly. The gate is the point of this project, and a
 * keystroke away from sending an application is not a gate.
 */
const KEYS = { selected: 0 };

function selectableRows() {
  return [...document.querySelectorAll("#rows tr")];
}

function paintSelection() {
  const rows = selectableRows();
  rows.forEach((row, index) => row.classList.toggle("row-selected", index === KEYS.selected));
  rows[KEYS.selected]?.scrollIntoView({ block: "nearest" });
}

function moveSelection(delta) {
  const rows = selectableRows();
  if (!rows.length) return;
  KEYS.selected = Math.min(Math.max(KEYS.selected + delta, 0), rows.length - 1);
  paintSelection();
}

function selectedId() {
  const row = selectableRows()[KEYS.selected];
  return Number(row?.querySelector("[data-id]")?.dataset.id || 0);
}

function showShortcuts() {
  openModal(
    "Keyboard",
    `<table class="grid">
       <tbody>
         <tr><td><kbd>j</kbd> / <kbd>k</kbd></td><td>next / previous row</td></tr>
         <tr><td><kbd>d</kbd></td><td>details</td></tr>
         <tr><td><kbd>s</kbd></td><td>screenshot</td></tr>
         <tr><td><kbd>Enter</kbd></td><td>open the confirm dialog</td></tr>
         <tr><td><kbd>?</kbd></td><td>this list</td></tr>
       </tbody>
     </table>
     <p class="sub">No key submits an application. Enter only opens the dialog —
        the confirming click stays yours.</p>`
  );
}

document.addEventListener("keydown", (event) => {
  // Never steal a keystroke someone is typing into a field.
  const tag = (event.target.tagName || "").toLowerCase();
  if (["input", "textarea", "select"].includes(tag) || event.metaKey || event.ctrlKey) return;
  if (!$("modal").hidden && event.key !== "Escape") return;

  const id = () => selectedId();
  switch (event.key) {
    case "j": moveSelection(1); break;
    case "k": moveSelection(-1); break;
    case "d": if (id()) showDetail(id()).catch((e) => toast(e.message, "err")); break;
    case "s": if (id()) showScreenshot(id()).catch((e) => toast(e.message, "err")); break;
    case "Enter": if (id()) showConfirmDialog(id()).catch((e) => toast(e.message, "err")); break;
    case "?": showShortcuts(); break;
    default: return;
  }
  event.preventDefault();
});

$("modal").addEventListener("click", (event) => {
  if (event.target === $("modal")) closeModal();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeModal();
});

$("btn-import").addEventListener("click", async (event) => {
  // Nothing on disk to re-read: send them where a workbook comes from rather than firing a
  // request that can only 400. Deleting the workbook is what usually lands you here.
  if (state.summary && !state.summary.excel_exists) {
    toast("No company list yet — upload an .xlsx here, or use “Find jobs” instead.", "warn");
    await window.JP.openSetup();
    return;
  }

  const button = event.currentTarget;
  button.disabled = true; // a second click while the first is in flight double-toasts
  try {
    const result = await api("/api/import", { method: "POST", body: JSON.stringify({}) });
    toast(
      `Imported ${result.imported} companies${result.sheet ? ` from “${result.sheet}”` : ""}.`,
      "ok"
    );
    await refresh();
  } catch (error) {
    toast(error.message, "err");
  } finally {
    button.disabled = false;
  }
});

$("btn-run").addEventListener("click", async () => {
  try {
    const result = await api("/api/run", {
      method: "POST",
      body: JSON.stringify({ scope: $("run-scope").value }),
    });
    toast(result.started ? `Processing ${result.queued} companies…` : result.message, result.started ? "ok" : "");
    await refresh();
  } catch (error) {
    toast(error.message, "err");
  }
});

$("btn-stop").addEventListener("click", async () => {
  // Reporting "Run cancelled." after a failed request tells the user the opposite of
  // what happened, which matters when the thing still running fills forms.
  try {
    await api("/api/run/stop", { method: "POST" });
    toast("Run cancelled.", "ok");
  } catch (error) {
    toast(error.message, "err");
  }
  await refresh();
});

$("btn-setup").addEventListener("click", () => window.JP.openSetup());
$("btn-confirm-all").addEventListener("click", showBatchDialog);
$("btn-export").addEventListener("click", () => window.open("/api/export", "_blank"));
$("btn-refresh").addEventListener("click", () => refresh().catch((e) => toast(e.message, "err")));
$("search").addEventListener("input", (event) => {
  state.search = event.target.value;
  renderRows();
});

/* Shared with profile.js, which owns the setup panel. */
window.JP = { api, toast, openModal, closeModal, escapeHtml, refresh, openSetup: () => {} };

checkServerFreshness()
  .then(() => refresh())
  .catch((error) => toast(error.message, "err"));
