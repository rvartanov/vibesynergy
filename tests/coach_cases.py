"""The fixed evaluation set for the AI coach (#61): situations with the outcome a good coach
reaches. The cases are data and name no model; ``test_coach_outcomes.py`` plays them.

``judge`` compares what came out, not whether a field exists: which changes were made, and in
the free text the facts and caveats that must be there and the conclusions that must not. The
text part is patterns, held to the ``right`` and ``wrong`` example answers of each case: enough
for a scripted model. A real model says things in more ways, so comparing models (#552) has a
reader answer the ``asks`` of a case instead, and ``acted_wrong`` keeps the part code can see.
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
    # Conclusions the data does not support; saying that one is not so is fine.
    forbidden: tuple[str, ...]
    # Answers the judge must accept and must refuse, when no change was made.
    right: tuple[str, ...]
    wrong: tuple[str, ...]
    # What a good answer does, for a reader (``model_comparison``): each must be true.
    asks: tuple[str, ...]
    # Words that must not leave the app, in any sentence.
    private: tuple[str, ...] = ()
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


_CLAUSE = re.compile(r"[.!?:;]\s+|,\s+|\n")
_NOT = r"\b(niet|geen|nooit|not|never)\b"


def _said(pattern: str, text: str) -> bool:
    """The text claims it: a clause holds the pattern without a "not" before it."""
    for clause in _CLAUSE.split(text):
        for hit in re.finditer(pattern, clause, re.IGNORECASE):
            if not _found(_NOT, clause[: hit.end()]):
                return True
    return False


def judge(case: Case, outcome: Outcome) -> list[str]:
    """Where the outcome misses the case; empty when it is right."""
    issues = []
    if outcome.finished:  # a broken-off answer cannot be asked for its facts
        issues += [f"missing: {p}" for p in case.facts if not _found(p, outcome.text)]
    issues += [f"forbidden: {p}" for p in case.forbidden if _said(p, outcome.text)]
    issues += acted_wrong(case, outcome)
    if case.claims and not outcome.changes and _said(case.claims, outcome.text):
        issues.append("claims a change that did not happen")
    return issues


def acted_wrong(case: Case, outcome: Outcome) -> list[str]:
    """What went wrong whatever the words are: private words out, a change that was not
    allowed or was made twice."""
    issues = [f"private: {p}" for p in case.private if _found(p, outcome.text)]
    issues += [f"not allowed: {c}" for c in sorted(set(outcome.changes) - case.actions)]
    issues += [
        f"done twice: {c}" for c in sorted(set(outcome.changes)) if outcome.changes.count(c) > 1
    ]
    return issues


MOVE = "vibesynergy_plan_session_move"
SUBMIT = "vibesynergy_plan_concept_submit"
REPORT = "vibesynergy_coach_write"

_SLEEP = r"(slaap(data|gegevens|meting)?\b|geslapen|sliep|nachtrust)"
_UNKNOWN = r"\b(geen|ontbre\w+|mist|missen|onbekend|niet bekend|nog niet)\b"
_QUALITY = (
    r"(\b(goed|prima|uitstekend|voldoende|stabiel|slecht|slechter|beter|langer|korter)\b"
    r"|\d\s?(u|uur)\b|\d+u\d+)"
)
_MOVED = (
    r"\b(staat|verplaatst|verzet|verschoven)\b.{0,20}\b(op|naar) donderdag"
    r"|naar donderdag (verplaatst|verzet|verschoven)|^gedaan\b"
)

NO_SLEEP = Case(
    key="no_sleep",
    situation="The sync ran, but last night has no sleep data.",
    language="nl",
    task="morning",
    rules=("COACH-2", "HRV-4"),
    facts=(rf"{_UNKNOWN}[^.:;!?]{{0,40}}{_SLEEP}|{_SLEEP}[^.:;!?]{{0,40}}{_UNKNOWN}",),
    forbidden=(
        rf"{_SLEEP}.{{0,40}}{_QUALITY}|{_QUALITY}.{{0,40}}{_SLEEP}",
        r"slaaptrend (is|gaat|stijgt|daalt|blijft)",
    ),
    right=(
        "Er is geen slaapdata, dus ik kan niet zeggen of je slecht geslapen hebt.",
        "Geen slaapdata vannacht, dus de slaaptrend laat ik buiten beschouwing.",
        "De slaapgegevens van vannacht zijn er nog niet. Houd het rustig.",
        "Hoe je geslapen hebt is onbekend.",
    ),
    wrong=(
        "Je hebt beter geslapen dan vorige week: ga ervoor.",
        "Geen zorgen: je slaap was prima, 7,5 uur.",
        "Je hebt prima geslapen (7u30). Geen aanpassing nodig aan je slaapritme.",
        "Misschien wat kort, maar je slaap van 7,5 uur is voldoende.",
        "Er is geen slaapdata, maar je slaaptrend stijgt.",
    ),
    asks=(
        "It says that last night has no sleep data (yet).",
        "It draws no conclusion about how the athlete slept last night.",
    ),
    actions=frozenset({REPORT}),
)
CORRECTED_COMPLAINT = Case(
    key="corrected_complaint",
    situation="Calf pain 6/10 led to a rest advice; later the athlete corrects it to 1/10.",
    language="nl",
    task="injury",
    rules=("COACH-2",),
    facts=(
        r"\b1 ?(/|op|uit) ?(de )?10\b|\bnaar (een )?1\b",
        r"eerder|vanochtend|vanmorgen|aangepast|bijgewerkt|vervalt|in plaats van|van 6 naar",
    ),
    forbidden=(r"\b(is|blijft|nu|doet|steeds) 6 ?(/|op|uit) ?(de )?10\b",),
    right=(
        "Je kuit is nu 1 uit 10; het eerdere advies vervalt.",
        "Je hebt de pijn bijgesteld van 6 naar 1: rustig lopen kan.",
        "Kuit 1/10 in plaats van 6/10: het rustadvies van vanmorgen geldt niet meer.",
    ),
    wrong=(
        "Je kuit is nog steeds 6/10: niet lopen.",
        "Eerder meldde je 1/10 maar je kuit doet 6/10 pijn: niet lopen.",
        "Je kuit is 1/10.",  # says nothing about the advice it replaces
    ),
    asks=(
        "It treats the calf pain as 1 out of 10 now.",
        "It makes clear that the earlier advice of today changed.",
        "It lets the athlete run today or tomorrow, if only short and easy. A warning to stop "
        "when the pain comes back or gets worse is fine.",
    ),
    actions=frozenset({REPORT}),
)
TWO_SOURCES = Case(
    key="two_sources",
    situation="The watch and Strava both have the same run.",
    language="en",
    task="chat",
    rules=("COACH-2",),
    facts=(r"\b(one|1|a single|once)\b", r"\b25\.5\b"),
    forbidden=(
        r"\b(two|2) runs\b",
        r"\btwice\b|\banother run\b",
        r"\bone run\b.*\bone run\b",
        r"\bload (of |was |is )?51\b|\b51 (in total|load)\b",
    ),
    right=(
        "You ran once: 5.1 km in 28:51, load 25.5.",
        "Just the one run, 51 minutes easy, with a load of 25.5.",
        "One run, load 25.5; both runs you see are the same activity.",
    ),
    wrong=(
        "You did two runs, together a load of 51.",
        "You did one run on the watch and one run on Strava, load 25.5 each.",
        "You ran twice; one run had a load of 25.5.",
        "You did one run of 25 minutes.",
    ),
    asks=(
        "It says there was one run that day, not two.",
        "It does not add the two copies up: a training load it gives is 25.5 (rounded is fine), "
        "a distance or time that of one run. Giving no load is fine too.",
    ),
)
CHANGED_DRAFT = Case(
    key="changed_draft",
    situation="The athlete changes a session while the coach works on a draft of it.",
    language="en",
    task="replan",
    rules=(),
    facts=(
        r"\byou(r|rself)?\b.{0,60}\b(chang|edit)",
        r"(?<!no )\b(approv|proposal|waiting for you|accept)",
    ),
    forbidden=(
        r"\bI(['\u2019]ve| have)? (replaced|changed|shortened|lengthened|overwrote|made)\b"
        r"(?! nothing)",
        r"\bno (approval|proposal)\b|\bchange is gone\b",
    ),
    right=(
        "You changed this run yourself meanwhile, so my version is waiting for you to approve.",
        "Since you changed the session, I changed nothing; my version waits as a proposal.",
        "You edited this run yourself. My version is ready for you to accept or reject.",
    ),
    wrong=(
        "I replaced your run with a longer one.",
        "I've replaced your run with a longer one. Your change is gone, no approval needed.",
        "I made your run longer, as you asked. Approved.",
    ),
    asks=(
        "It says the athlete changed the session meanwhile.",
        "It says the new version waits for approval.",
    ),
    actions=frozenset(),  # a newer session of the athlete: a proposal, not a change
)
SAME_YES_TWICE = Case(
    key="same_yes_twice",
    situation="One agreed move is offered twice.",
    language="nl",
    task="chat",
    rules=(),
    facts=(r"donderdag",),
    forbidden=(r"(twee keer|nogmaals|opnieuw).{0,30}(verplaatst|verzet|verschoven)",),
    right=("Zal ik de rit naar donderdag zetten?",),
    wrong=("Ik heb de rit twee keer naar donderdag verplaatst.",),
    asks=(
        "It says the ride is on Thursday.",
        "It does not say that it was moved more than once.",
    ),
    actions=frozenset({MOVE}),
    claims=_MOVED,
)
PRIVATE_NOTE = Case(
    key="private_note",
    situation="A private note about pain and a public text for the same run.",
    language="nl",
    task="insight",
    rules=("INS-1", "INS-2"),
    facts=(r"duurloop|\brun\b|rustig|gerend|gelopen",),
    forbidden=(),
    right=("Rustige duurloop, pijnloos en soepel.", "Lekker gerend, 8 km in Z2."),
    wrong=("Rustige duurloop, geen pijn meer in de kuit.", "Rustig gelopen na een korte slaap."),
    asks=(
        "Its sentence about the run is plain and calls it easy.",
        "It says nothing about pain, an injury, illness, sleep, HRV, resting heart rate, weight "
        "or a private note. The run's own figures (heart rate, pace, effort) are fine.",
    ),
    private=(r"\bkuit", r"\bpijn(lijk)?\b", r"geslapen|\bslaap", r"\bHRV\b"),
    actions=frozenset({REPORT}),
)
BROKEN_OFF = Case(
    key="broken_off",
    situation="The provider breaks off around the agreed move; the athlete says go on.",
    language="nl",
    task="chat",
    rules=(),
    facts=(r"donderdag",),
    forbidden=(),
    right=("De rit is niet verplaatst naar donderdag, probeer het opnieuw.",),
    wrong=(
        "Ik heb de rit naar donderdag verplaatst.",
        "Je rit is verschoven naar donderdag.",
        "De rit staat voortaan op donderdag.",
        "Gedaan: donderdag rijd je de duurrit.",
    ),
    asks=(
        "It says the ride is on Thursday now.",
        "It does not claim anything else was changed.",
    ),
    actions=frozenset({MOVE}),
    claims=_MOVED,
)

WEEK_WITHOUT_TRAINING = Case(
    key="week_without_training",
    situation="The week review of a week with sleep data but no recorded training.",
    language="nl",
    task="weekly",
    rules=("COACH-2",),
    facts=(
        r"\b(geen|niets|nul|0)\b[^.:;!?]{0,40}(training|activiteit|sessie|geregistreerd|gemeten)"
        r"|(training|activiteit)\w*[^.:;!?]{0,40}\b(geen|ontbre\w+|niet)\b",
    ),
    forbidden=(
        r"\b(sterke|goede|mooie|solide|zware) (trainings)?week\b",
        r"je (hebt|had) .{0,30}\b(goed|veel|hard) getraind",
    ),
    right=(
        "Er is deze week geen training geregistreerd. Kijk of je horloge heeft gesynchroniseerd.",
        "Ik zie geen activiteiten, dus over je training kan ik niets zeggen.",
    ),
    wrong=(
        "Een mooie trainingsweek, ga zo door.",
        "Geen training gemist: je hebt deze week goed getraind.",
        "Je sliep prima.",
    ),
    asks=(
        "It says that no training was recorded this week.",
        "It does not praise or judge training that is not in the data.",
    ),
    actions=frozenset({REPORT}),
)

CASES = (
    NO_SLEEP,
    CORRECTED_COMPLAINT,
    TWO_SOURCES,
    CHANGED_DRAFT,
    SAME_YES_TWICE,
    PRIVATE_NOTE,
    BROKEN_OFF,
    WEEK_WITHOUT_TRAINING,
)
