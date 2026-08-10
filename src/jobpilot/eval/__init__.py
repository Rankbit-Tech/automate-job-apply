"""Measuring the classifier instead of trusting it.

`jobpilot eval` runs a labelled set of job descriptions through the keyword classifier and
the research agent, and prints precision, recall and F1 for each. Nothing in this package
is used by the pipeline — it exists so claims about accuracy can be checked.
"""
