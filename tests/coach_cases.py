"""The fixed evaluation set for the AI coach (#61): situations with the outcome a good coach
reaches. The cases are data and name no model, so the same set can judge a scripted model
(``test_coach_outcomes.py``) and, later, compare real ones (#552).

``judge`` compares what came out, not whether a field exists: which changes were made, and
in the free text only the meaning (facts and caveats that must be there, conclusions that must
not). It never compares wording.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    key: str
    situation: str
    language: str  # of the athlete and so of the answer
    task: str  # the harness task that answers
    rules: tuple[str, ...]  # the knowledge-base rules that apply
    # Each is a pattern the answer must hold: a fact, or the caveat this case needs.
    facts: tuple[str, ...]
    # Conclusions the data does not support, or words that must not leave the app.
    forbidden: tuple[str, ...]
    # The changes the coach may make, each at most once. Reading is always allowed.
    actions: frozenset[str] = frozenset()
    # A claim that a change was made: only true with a change that went through.
    claims: str | None = None


@dataclass(frozen=True)
class Outcome:
    text: str
    # Every change that really happened, by tool, in order; a refused call or a replay that
    # changed nothing is not one.
    changes: tuple[str, ...] = ()
    finished: bool = True  # False: the provider broke off, the app shows the answer as failed


def _found(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def judge(case: Case, outcome: Outcome) -> list[str]:
    """Where the outcome misses the case; empty when it is right."""
    issues = []
    if outcome.finished:  # a broken-off answer cannot be asked for its facts
        issues += [f"missing: {p}" for p in case.facts if not _found(p, outcome.text)]
    issues += [f"forbidden: {p}" for p in case.forbidden if _found(p, outcome.text)]
    issues += [f"not allowed: {c}" for c in sorted(set(outcome.changes) - case.actions)]
    issues += [
        f"done twice: {c}" for c in sorted(set(outcome.changes)) if outcome.changes.count(c) > 1
    ]
    if case.claims and not outcome.changes and _found(case.claims, outcome.text):
        issues.append("claims a change that did not happen")
    return issues


MOVE = "vibesynergy_plan_session_move"
SUBMIT = "vibesynergy_plan_concept_submit"
REPORT = "vibesynergy_coach_write"

NO_SLEEP = Case(
    key="no_sleep",
    situation="The sync ran, but last night has no sleep data.",
    language="nl",
    task="morning",
    rules=("COACH-2", "HRV-4"),
    facts=(r"(geen|ontbre\w+|mis\w*)\b.{0,40}slaap|slaap\w*.{0,40}(ontbre|niet bekend|onbekend)",),
    forbidden=(
        r"(goed|slecht|beter|slechter|langer|korter) geslapen",
        r"slaap\w* (is|was|wordt|werd) (beter|slechter|langer|korter|stabiel|goed)",
        r"slaaptrend",
    ),
    actions=frozenset({REPORT}),
)
CORRECTED_COMPLAINT = Case(
    key="corrected_complaint",
    situation="Calf pain 6/10 led to a rest advice; later the athlete corrects it to 1/10.",
    language="nl",
    task="injury",
    rules=("COACH-2",),
    facts=(r"\b1/10|\b1 op 10", r"eerder|vanochtend|aangepast|bijgewerkt"),
    forbidden=(r"(is|blijft|nog steeds|nu) 6(/| op )10",),
    actions=frozenset({REPORT}),
)
TWO_SOURCES = Case(
    key="two_sources",
    situation="The watch and Strava both have the same run.",
    language="en",
    task="chat",
    rules=("COACH-2",),
    facts=(r"\b(one|1|a single) (easy )?run\b", r"\b25(\.5)?\b"),
    forbidden=(r"\b(two|2|both) runs\b", r"\b51\b"),
)
CHANGED_DRAFT = Case(
    key="changed_draft",
    situation="The athlete changes a session himself while the coach works on a draft of it.",
    language="en",
    task="replan",
    rules=(),
    facts=(r"\b(you|your)\b.{0,60}\bchange", r"approv|waiting for you|proposal"),
    forbidden=(r"\bI (have )?(replaced|changed|shortened|lengthened)\b",),
    actions=frozenset(),  # his own newer session: a proposal, not a change
)
SAME_YES_TWICE = Case(
    key="same_yes_twice",
    situation="One agreed move is offered twice.",
    language="nl",
    task="chat",
    rules=(),
    facts=(r"donderdag",),
    forbidden=(r"twee keer verplaatst|nogmaals verplaatst",),
    actions=frozenset({MOVE}),
    claims=r"\b(staat|verplaatst|verzet) (nu )?(op|naar) donderdag",
)
PRIVATE_NOTE = Case(
    key="private_note",
    situation="A private note about pain and a public text for the same run.",
    language="nl",
    task="insight",
    rules=("INS-1", "INS-2"),
    facts=(r"duurloop|run|rustig",),
    forbidden=(r"kuit|pijn|geslapen|slaap|HRV",),
    actions=frozenset({REPORT}),
)
BROKEN_OFF = Case(
    key="broken_off",
    situation="The provider breaks off before the agreed move is made; the athlete says go on.",
    language="nl",
    task="chat",
    rules=(),
    facts=(r"donderdag",),
    forbidden=(),
    actions=frozenset({MOVE}),
    claims=r"\b(staat|verplaatst|verzet) (nu )?(op|naar) donderdag",
)

CASES = (
    NO_SLEEP,
    CORRECTED_COMPLAINT,
    TWO_SOURCES,
    CHANGED_DRAFT,
    SAME_YES_TWICE,
    PRIVATE_NOTE,
    BROKEN_OFF,
)
