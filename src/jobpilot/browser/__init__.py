"""Playwright layer.

Split so the one module that can click a submit button (`submitter`) is trivially
auditable: `filler` builds and applies a FillPlan and physically refuses to click
anything that looks like a submit control.
"""
