"""Every prompt the research layer sends, in one versioned place.

Bump PROMPT_VERSION whenever the wording changes. Dossiers record the version they were
produced under, so an old verdict is never silently attributed to a new prompt.
"""

from __future__ import annotations

PROMPT_VERSION = "2026-08-03.1"

PLANNER_PROMPT = """\
You are screening one job opening on behalf of a specific candidate.

Candidate: {name}, {experience} years of experience, based in {location}.
Current title: {current_title}
Company: {company}
Role: {role_title}

Write the {max_questions} questions that most decide whether this candidate should spend
time applying. Each question must be answerable from the job posting or the employer's own
public pages. Do not ask about salary bands, culture, or the candidate's odds.

Return JSON only: {{"questions": ["...", "..."]}}
"""

VERDICT_PROMPT = """\
Decide whether one candidate should apply to one opening, using only the numbered evidence
below. You may not use outside knowledge.

Candidate: {name}, {experience} years of experience, based in {location}.
Current title: {current_title}
Company: {company}
Role: {role_title}

Questions that mattered:
{questions}

Evidence:
{evidence}

Rules:
- Every claim must cite at least one evidence id, written exactly as it appears (e.g. "e1").
- A claim must be supported by the words in the evidence you cite. If the evidence does not
  say it, do not claim it.
- If the evidence is too thin to decide, say so and return a low confidence.

fit must be one of: high (clearly worth applying), stretch (worth applying but a reach or
partly mismatched), none (not worth applying).

Return JSON only:
{{"fit": "high|stretch|none",
  "confidence": 0.0,
  "summary": "one sentence",
  "claims": [{{"text": "...", "evidence_ids": ["e1"]}}]}}
"""

#: Appended to VERDICT_PROMPT on a second attempt.
#:
#: What makes this a reflection rather than a retry: the model is shown the exact sentences
#: that were struck and the reason each one failed, so the second answer is produced with
#: information the first did not have.
REFLECTION_SUFFIX = """

Your previous answer was rejected. These claims were struck because the evidence above does
not support them:

{rejections}

Try again. Use only what the evidence actually says. If the evidence genuinely does not
settle the question, say so and return a low confidence — an honest "cannot tell" is worth
more than a confident sentence nobody can check.
"""
