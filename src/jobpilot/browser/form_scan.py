"""Read every fillable control off a page in one round trip.

Doing this in a single `evaluate` rather than dozens of Playwright calls matters: a
Greenhouse form has ~25 controls, and per-control round trips turn a 2-second scan into
a 30-second one. The JS also resolves labels the way a human reads them (<label for>,
aria-labelledby, wrapping label, preceding text), which is what the field rules match on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from playwright.async_api import Frame, Page

from jobpilot.logging_setup import get_logger

log = get_logger(__name__)

_STRONG_SUBMIT_RE = re.compile(
    r"submit application|submit your application|send application|apply now|"
    r"submit my|^submit$|^apply$",
    re.IGNORECASE,
)
_WEAK_SUBMIT_RE = re.compile(
    r"\bsubmit\b|\bapply\b|\bsend\b|\bcontinue\b|\bfinish\b", re.IGNORECASE
)
_NOT_SUBMIT_RE = re.compile(
    r"cancel|close|back|previous|reset|clear|search|filter|sign ?in|log ?in|register|"
    r"save (job|for later)|add to|share|print|download|subscribe|newsletter|"
    r"accept cookies|cookie|manage preferences|skip",
    re.IGNORECASE,
)

#: Forms that exist on careers pages but are not applications. Filling one of these and
#: calling it "ready to submit" would mean a human confirms a newsletter signup.
_NOT_AN_APPLICATION_RE = re.compile(
    r"receive an? (job )?alert|job alert|create (an )?alert|email alert|how often .*alert|"
    r"company size|number of (assets|employees|endpoints|seats|devices)|"
    r"request a (demo|quote|trial|call)|book a demo|contact sales|"
    r"subscribe|newsletter|marketing preferences",
    re.IGNORECASE,
)

_SCAN_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const esc = (s) => String(s).replace(/["\\]/g, '\\$&');
  const cssEscape = (s) => (window.CSS && CSS.escape) ? CSS.escape(s) : esc(s);

  function labelText(el) {
    const bits = [];
    if (el.labels && el.labels.length) {
      for (const l of el.labels) bits.push(clean(l.innerText || l.textContent));
    }
    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy) {
      for (const id of labelledBy.split(/\s+/)) {
        const node = document.getElementById(id);
        if (node) bits.push(clean(node.innerText || node.textContent));
      }
    }
    const aria = el.getAttribute('aria-label');
    if (aria) bits.push(clean(aria));
    if (!bits.length) {
      const wrapper = el.closest('label');
      if (wrapper) bits.push(clean(wrapper.innerText || wrapper.textContent));
    }
    if (!bits.length) {
      let prev = el.previousElementSibling, hops = 0;
      while (prev && hops < 3) {
        const t = clean(prev.innerText || prev.textContent);
        if (t && t.length < 160) { bits.push(t); break; }
        prev = prev.previousElementSibling; hops++;
      }
    }
    return bits.join(' | ').slice(0, 300);
  }

  function questionText(el) {
    let node = el.parentElement, hops = 0;
    while (node && hops < 4) {
      const t = clean(node.innerText || node.textContent);
      if (t.length > 3 && t.length < 400) return t.slice(0, 300);
      node = node.parentElement; hops++;
    }
    return '';
  }

  function selectorFor(el) {
    const tag = el.tagName.toLowerCase();
    const name = el.getAttribute('name');
    if (name) return tag + '[name="' + esc(name) + '"]';
    if (el.id && !/^\d/.test(el.id)) return tag + '#' + cssEscape(el.id);
    if (el.getAttribute('type') === 'submit') return tag + '[type="submit"]';
    for (const attr of ['data-qa', 'data-test', 'data-testid', 'data-automation-id']) {
      const v = el.getAttribute(attr);
      if (v) return tag + '[' + attr + '="' + esc(v) + '"]';
    }
    const aria = el.getAttribute('aria-label');
    if (aria) return tag + '[aria-label="' + esc(aria) + '"]';
    const ph = el.getAttribute('placeholder');
    if (ph) return tag + '[placeholder="' + esc(ph) + '"]';
    const type = el.getAttribute('type');
    return type ? tag + '[type="' + esc(type) + '"]' : tag;
  }

  function formSelector(form, idx) {
    if (form.id && !/^\d/.test(form.id)) return 'form#' + cssEscape(form.id);
    const action = form.getAttribute('action');
    if (action) return 'form[action="' + esc(action) + '"]';
    const name = form.getAttribute('name');
    if (name) return 'form[name="' + esc(name) + '"]';
    return 'form >> nth=' + idx;
  }

  // nth has to index among the elements the generated selector *actually matches*.
  // Counting per selector-string instead meant a bare "button" selector on the third
  // button reported nth=0, which resolves to the page's search button.
  const matchCache = {};
  function nthFor(el, selector) {
    if (!matchCache[selector]) {
      try {
        matchCache[selector] = Array.from(document.querySelectorAll(selector));
      } catch (e) {
        matchCache[selector] = [];
      }
    }
    const index = matchCache[selector].indexOf(el);
    return index < 0 ? 0 : index;
  }

  const forms = Array.from(document.querySelectorAll('form'));
  const formInfo = forms.map((f, i) => ({
    index: i,
    selector: formSelector(f, i),
    signature: clean((f.id || '') + ' ' + (f.className || '') + ' ' + (f.getAttribute('action') || '')),
    controls: 0,
    visibleControls: 0,
    hasFile: false,
    hasEmail: false
  }));

  const skipTypes = new Set(['hidden', 'submit', 'button', 'reset', 'image']);
  const controls = [];
  const counters = {};

  for (const el of Array.from(document.querySelectorAll('input, textarea, select'))) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || (tag === 'select' ? 'select' : tag === 'textarea' ? 'textarea' : 'text')).toLowerCase();
    if (tag === 'input' && skipTypes.has(type)) continue;

    const selector = selectorFor(el);
    const nth = nthFor(el, selector);

    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    const visible = !!(rect.width || rect.height) && style.visibility !== 'hidden' && style.display !== 'none';
    const formIndex = el.form ? forms.indexOf(el.form) : -1;
    if (formIndex >= 0) {
      formInfo[formIndex].controls += 1;
      if (visible) formInfo[formIndex].visibleControls += 1;
      if (type === 'file') formInfo[formIndex].hasFile = true;
      if (type === 'email') formInfo[formIndex].hasEmail = true;
    }

    controls.push({
      tag: tag,
      type: type,
      name: el.getAttribute('name') || '',
      elementId: el.id || '',
      placeholder: el.getAttribute('placeholder') || '',
      ariaLabel: el.getAttribute('aria-label') || '',
      autocomplete: el.getAttribute('autocomplete') || '',
      label: labelText(el),
      question: questionText(el),
      required: !!(el.required || el.getAttribute('aria-required') === 'true'),
      visible: visible,
      disabled: !!el.disabled || el.readOnly === true,
      selector: selector,
      nth: nth,
      formIndex: formIndex,
      options: tag === 'select'
        ? Array.from(el.options).map(o => ({ value: o.value, text: clean(o.textContent) }))
        : []
    });
  }

  // Submit controls, found by what they are and say rather than by a fixed selector
  // list. Plenty of application forms use a plain <button> or a styled <a>.
  const buttons = [];
  const clickable = document.querySelectorAll(
    "button, input[type=submit], input[type=button], [role='button'], a[class*='btn'], a[class*='button']"
  );
  for (const el of Array.from(clickable)) {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    const selector = selectorFor(el);
    const nth = nthFor(el, selector);
    buttons.push({
      text: clean(el.innerText || el.value || el.getAttribute('aria-label') || ''),
      type: (el.getAttribute('type') || '').toLowerCase(),
      formIndex: el.form ? forms.indexOf(el.form) : -1,
      visible: !!(rect.width || rect.height) && style.visibility !== 'hidden' && style.display !== 'none',
      disabled: !!el.disabled,
      selector: selector,
      nth: nth
    });
  }

  return { controls: controls, forms: formInfo, buttons: buttons, url: location.href };
}
"""

_IFRAME_SELECTOR_JS = r"""
(el) => {
  const esc = (s) => String(s).replace(/["\\]/g, '\\$&');
  if (el.id && !/^\d/.test(el.id)) return 'iframe#' + el.id;
  const name = el.getAttribute('name');
  if (name) return 'iframe[name="' + esc(name) + '"]';
  const src = el.getAttribute('src');
  if (src) return 'iframe[src="' + esc(src) + '"]';
  const all = Array.from(document.querySelectorAll('iframe'));
  return 'iframe >> nth=' + all.indexOf(el);
}
"""


@dataclass(slots=True)
class Control:
    """One fillable control, as seen by the page."""

    tag: str
    type: str
    name: str = ""
    element_id: str = ""
    placeholder: str = ""
    aria_label: str = ""
    autocomplete: str = ""
    label: str = ""
    question: str = ""
    required: bool = False
    visible: bool = True
    disabled: bool = False
    selector: str = ""
    nth: int = 0
    form_index: int = -1
    options: list[dict[str, str]] = field(default_factory=list)

    @property
    def haystack(self) -> str:
        """Everything a rule may match against, lowercased."""
        return " ".join(
            (
                self.name,
                self.element_id,
                self.placeholder,
                self.aria_label,
                self.autocomplete,
                self.label,
            )
        ).casefold()

    @property
    def focused_question(self) -> str:
        """Surrounding text, but only when it is plausibly about *this* control.

        `question` walks up the DOM, so on a flat form it can end up holding every label
        on the page. Matching rules against that blob makes one field's "I agree to the
        privacy policy" classify the field next to it as a consent box.
        """
        return self.question if len(self.question) <= 160 else ""

    @property
    def display_name(self) -> str:
        best = self.label or self.placeholder or self.aria_label or self.name or self.selector
        return best[:80]

    @property
    def is_choice(self) -> bool:
        return self.type in {"select", "radio", "checkbox"}


@dataclass(slots=True)
class FormInfo:
    index: int
    selector: str
    signature: str
    controls: int
    has_file: bool
    has_email: bool
    #: Pages ship hidden duplicate forms (mobile variants, templates). Scoring on the
    #: visible count stops one of those from winning and swallowing every value we type.
    visible_controls: int = 0

    @property
    def score(self) -> int:
        signature = self.signature.casefold()
        if self.visible_controls == 0:
            return -50
        score = self.visible_controls
        if self.has_file:
            score += 6
        if self.has_email:
            score += 4
        if any(word in signature for word in ("apply", "application", "candidate")):
            score += 5
        if any(word in signature for word in ("search", "newsletter", "subscribe", "login")):
            score -= 12
        return score


@dataclass(slots=True)
class Button:
    """A clickable that might be the form's submit."""

    text: str
    type: str
    form_index: int
    visible: bool
    disabled: bool
    selector: str
    nth: int

    def submit_score(self, form_index: int) -> int:
        """How much this looks like *the* submit button for the given form."""
        text = self.text.casefold().strip()
        if not self.visible or self.disabled:
            return -100
        if _NOT_SUBMIT_RE.search(text):
            return -100

        score = 0
        if self.type == "submit":
            score += 5
        if _STRONG_SUBMIT_RE.search(text):
            score += 8
        elif _WEAK_SUBMIT_RE.search(text):
            score += 4
        if self.form_index == form_index and form_index >= 0:
            score += 4
        elif self.form_index >= 0 and form_index >= 0:
            score -= 6  # belongs to a different form on the page
        return score


@dataclass(slots=True)
class ScanResult:
    controls: list[Control]
    forms: list[FormInfo]
    url: str
    buttons: list[Button] = field(default_factory=list)
    frame_selector: str | None = None

    @property
    def best_form(self) -> FormInfo | None:
        usable = [f for f in self.forms if f.score > 0]
        return max(usable, key=lambda f: f.score) if usable else None

    def application_controls(self) -> list[Control]:
        """Controls that belong to the application form.

        Falls back to every control when the page renders inputs outside a <form>,
        which is normal for React-built ATS front-ends.
        """
        # A file input is invisible on almost every styled form, so it is always kept.
        usable = [c for c in self.controls if not c.disabled and (c.visible or c.type == "file")]
        best = self.best_form
        if best is None:
            return usable
        owned = [c for c in usable if c.form_index == best.index]
        return owned or usable

    def looks_like_an_application(self) -> tuple[bool, str]:
        """(verdict, reason). Guards against filling the page's newsletter box.

        Careers pages are littered with job-alert signups, demo requests and search
        boxes. Marking one of those "ready to submit" would put a human one click away
        from confirming something that is not an application at all.
        """
        controls = self.application_controls()
        if not controls:
            return False, "no form fields found"

        # A resume upload settles it — nothing but an application asks for your CV.
        if any(c.type == "file" for c in controls):
            return True, "has a resume upload"

        # One marketing opt-in inside a real application is normal. A form that is
        # *mostly* those is a newsletter or a job-alert box.
        marketing = [
            hit.group(0)
            for c in controls
            if (hit := _NOT_AN_APPLICATION_RE.search(f"{c.label} {c.placeholder} {c.name}"))
        ]
        if marketing and len(marketing) * 3 >= len(controls):
            return False, f"looks like a {marketing[0]!r} form, not an application"

        has_email = any(c.type == "email" or "mail" in c.haystack for c in controls)
        if has_email and len(controls) >= 4:
            return True, "has an email field and enough detail fields"
        return False, f"only {len(controls)} fields and no resume upload"

    def best_submit(self) -> Button | None:
        """The most submit-like button, preferring the application form's own."""
        form_index = self.best_form.index if self.best_form else -1
        ranked = [(b.submit_score(form_index), b) for b in self.buttons]
        viable = [(score, b) for score, b in ranked if score > 0]
        if not viable:
            return None
        return max(viable, key=lambda pair: pair[0])[1]

    @property
    def quality(self) -> int:
        """How much this frame looks like a real application form."""
        best = self.best_form
        if best is not None:
            return best.score
        return len([c for c in self.controls if not c.disabled])


async def scan(frame: Frame | Page) -> ScanResult:
    raw: dict[str, Any] = await frame.evaluate(_SCAN_JS)
    controls = [
        Control(
            tag=c["tag"],
            type=c["type"],
            name=c["name"],
            element_id=c["elementId"],
            placeholder=c["placeholder"],
            aria_label=c["ariaLabel"],
            autocomplete=c["autocomplete"],
            label=c["label"],
            question=c["question"],
            required=c["required"],
            visible=c["visible"],
            disabled=c["disabled"],
            selector=c["selector"],
            nth=c["nth"],
            form_index=c["formIndex"],
            options=c["options"],
        )
        for c in raw["controls"]
    ]
    forms = [
        FormInfo(
            index=f["index"],
            selector=f["selector"],
            signature=f["signature"],
            controls=f["controls"],
            has_file=f["hasFile"],
            has_email=f["hasEmail"],
            visible_controls=f["visibleControls"],
        )
        for f in raw["forms"]
    ]
    buttons = [
        Button(
            text=b["text"],
            type=b["type"],
            form_index=b["formIndex"],
            visible=b["visible"],
            disabled=b["disabled"],
            selector=b["selector"],
            nth=b["nth"],
        )
        for b in raw.get("buttons", [])
    ]
    return ScanResult(controls=controls, forms=forms, url=raw["url"], buttons=buttons)


async def scan_best_frame(page: Page) -> ScanResult:
    """Scan the main document and every iframe, and keep the most form-like one.

    Greenhouse and Lever embeds live in an iframe on the company's own careers page, so
    the main document scan comes back almost empty for a page that clearly has a form.
    """
    best = await scan(page)
    best.frame_selector = None

    for frame in page.frames:
        if frame is page.main_frame:
            continue
        try:
            result = await scan(frame)
        except Exception as exc:
            log.debug("Frame scan failed for %s: %s", frame.url, exc)
            continue
        if result.quality <= best.quality:
            continue
        selector = await _iframe_selector(frame)
        if selector is None:
            continue
        result.frame_selector = selector
        best = result

    return best


async def _iframe_selector(frame: Frame) -> str | None:
    try:
        element = await frame.frame_element()
        selector: str = await element.evaluate(_IFRAME_SELECTOR_JS)
        return selector
    except Exception as exc:
        log.debug("Could not derive an iframe selector for %s: %s", frame.url, exc)
        return None
