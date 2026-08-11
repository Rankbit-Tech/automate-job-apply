"""Reading job boards in a browser **you** are signed into.

The sourcing package talks to public ATS APIs. This one exists for the rest of the market:
employers who post only on Indeed or Naukri, where there is no public API to ask.

Three rules make that defensible, and they are enforced by the code, not by intent:

1. **JobPilot never handles your credentials.** The browser opens visible, on a persistent
   profile, and you sign in yourself. There is no password field anywhere in this project.
2. **It runs at human pace, with a hard cap on pages.** Volume is what automation-detection
   systems look for, and volume is what produces bad applications anyway.
3. **Nothing is submitted.** Captured jobs become ordinary rows; the pipeline fills them and
   stops at the same Confirm & Submit gate as everything else.

Even so: automating a signed-in session is against these sites' terms of use, and the
account at risk is yours. That trade-off is the user's to make, and `jobpilot browse` makes
it explicitly rather than by default.
"""
