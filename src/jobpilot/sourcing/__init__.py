"""Finding the openings, instead of being handed a list of them.

Two front doors, both landing in the same worklist:

* `discover()` — ask public, unauthenticated ATS job-board APIs what is live right now.
* `intake.row_from_url()` — you found something on LinkedIn or Naukri yourself, paste it.

JobPilot never signs in to a job board and never scrapes one. See `intake.py`.
"""
