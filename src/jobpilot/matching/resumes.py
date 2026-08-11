"""Several resumes, and choosing the one that fits a posting.

A SOC CV and a GRC CV are different documents. Sending the wrong one is worse than not
applying — the employer reads it and concludes you did not read the posting.

Selection reuses the gap report's arithmetic: the resume whose vocabulary overlaps the
posting most wins. No model, no key, and the scores are available so the choice can be shown
rather than asserted.

**Why a sidecar .txt.** A PDF's bytes are not readable text, and adding a PDF parser for
this alone would be a dependency and a class of failure for a feature that works fine
without it. Put `soc.txt` beside `soc.pdf` — plain text, copy-pasted out of your own CV.
A resume with no sidecar still loads and can still be sent; it simply never wins on score.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from jobpilot.matching.gap import keyword_gap


@dataclass(frozen=True, slots=True)
class ResumeSet:
    """One candidate document: the file that gets uploaded, and the text that gets matched."""

    name: str
    path: Path
    text: str = ""


@dataclass(frozen=True, slots=True)
class ResumeLibrary:
    resumes: list[ResumeSet]

    @classmethod
    def from_directory(cls, directory: Path) -> ResumeLibrary:
        """Every readable PDF in `directory`, with its sidecar text where one exists."""
        if not directory.is_dir():
            return cls([])

        found: list[ResumeSet] = []
        for pdf in sorted(directory.glob("*.pdf")):
            try:
                header = pdf.open("rb").read(5)
            except OSError:
                continue
            if not header.startswith(b"%PDF"):
                # The same check the single-resume upload applies. A file that is not a
                # PDF would be uploaded to an employer as one.
                continue

            sidecar = pdf.with_suffix(".txt")
            text = sidecar.read_text(encoding="utf-8") if sidecar.exists() else ""
            found.append(ResumeSet(name=pdf.stem, path=pdf, text=text))

        return cls(found)

    def ranked(self, job_description: str) -> list[tuple[ResumeSet, float]]:
        """Every resume with its coverage of the posting, best first."""
        scored = [
            (resume, keyword_gap(job_description, resume.text).coverage) for resume in self.resumes
        ]
        # Name breaks ties so two equally-matching resumes pick the same one every run.
        scored.sort(key=lambda pair: (-pair[1], pair[0].name))
        return scored


def best_resume(library: ResumeLibrary, job_description: str) -> ResumeSet | None:
    """The resume that best matches this posting, or None when there are none at all.

    A posting that matches nothing still gets a resume — sending the first one beats
    sending none.
    """
    ranked = library.ranked(job_description)
    return ranked[0][0] if ranked else None
