"""A training plan for a visitor: answers in, a whole plan or a plain "no" out.

The public plan builder (#1190) has no account, no archive and no AI. ``answers`` checks what a
visitor filled in, ``make`` has the season builder of the app make the plan on a copy of the
knowledge base in memory, and ``view`` turns it into the one model that a page or a file draws
from. Nothing of a visitor is written to disk or logged.
"""
