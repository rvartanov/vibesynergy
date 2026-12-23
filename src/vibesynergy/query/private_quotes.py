"""Whether a public line quotes what the athlete wrote in private (#937).

An AI app reads the diary and may write the public insight of a workout. ``refusal`` compares the
line with the athlete's private words about that workout and that day. A quote is a run of
``RUN`` words in the same order, or a whole sentence of ``SENTENCE`` characters, with at least
``TELLING`` words that are not ordinary for training ("ran 10 km in zone 2" is nobody's secret).
It is about copied words only: a short remark or a retelling in other words is for the instructions
to the AI, and a health detail for ``public_health``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from sqlalchemy import and_, or_, select

from vibesynergy.store.schema import (
    activity_unified,
    athlete_limit,
    checkin,
    injury,
    injury_log,
    lab_result,
    note,
)

RUN = 4
TELLING = 2
SENTENCE = 24

REFUSED = (
    "from the athlete's private text or correction (also notes, check-in, complaints, limits and "
    "lab notes). Those are context only: say it in your own words, about the session, or leave "
    "it out."
)

# Words that any line about a workout may share with a diary note, Dutch and English: function
# words, time, and training. Stems, matched from the start of the word to its end.
_ORDINARY = re.compile(
    r"(?:\d\w*|.|"
    # Function words.
    r"de|het|een|en|of|maar|dan|dat|dit|die|deze|er|ik|je|jij|jouw|mijn|me|mij|zijn|was|waren|is|"
    r"ben|bent|had|heb|hebt|heeft|hebben|gehad|werd|wordt|worden|geworden|kon|kan|kunnen|wil|wilde|"
    r"moest|moet|ging|gaat|gaan|gegaan|kwam|komt|deed|doen|gedaan|met|zonder|van|voor|na|naar|in|"
    r"op|aan|bij|uit|over|door|om|te|tot|tegen|tussen|onder|af|toe|als|dus|want|omdat|toen|nu|nog|"
    r"al|ook|wel|niet|geen|niks|iets|wat|heel|erg|veel|weinig|meer|minder|zo|zoals|alles|alle|toch|"
    r"weer|even|eerst|daarna|verder|steeds|pas|hoe|waar|the|an|and|or|but|then|than|that|this|"
    r"these|those|there|it|its|i|my|we|you|your|was|were|be|been|am|are|has|have|had|did|do|does|"
    r"done|could|can|would|will|should|went|go|going|gone|got|get|came|come|with|without|of|for|"
    r"after|before|to|from|at|on|by|into|over|under|until|till|as|so|because|when|while|now|still|"
    r"also|not|no|some|very|much|more|less|too|all|just|again|first|both|about|out|off|up|down|"
    # Time and amount.
    r"vandaag|gister(?:en)?|morgen|vanmorgen|vanochtend|vanmiddag|vanavond|ochtend|middag|avond|"
    r"dag(?:en)?|we(?:ek|ken)|maand(?:en)?|uur|uren|minu(?:ut|ten)|min|second(?:e|en|s)?|sec|today|"
    r"yesterday|tomorrow|morning|afternoon|evening|days?|weeks?|months?|hours?|minutes?|mins?|"
    r"keer|times?|laatste?|last|eerste|tweede|derde|second|third|half|halve|helft|hele|whole|"
    r"begin|start(?:te|ed)?|eind(?:e)?|end(?:ed)?|midden|middle|kort(?:e|er)?|lang(?:e|er)?|short(?:er)?|"
    r"long(?:er)?|twee|drie|vier|vijf|zes|acht|tien|one|two|three|four|five|six|eight|ten|per|"
    # The session.
    r"(?:duur|tempo|herstel|heuvel|trail|interval|groeps?|baan|bos|weg|wissel|drempel|kracht|zwem|"
    r"fiets|koppel|marathon|mountainbike|gravel|wandel|start|loop|kern)*"
    r"(?:loop|loopje|lopen|run|runs|rit|ritje|ride|rides|rond(?:e|je|jes)|trainings?|trainingen|"
    r"workouts?|sessies?|sessions?|intervals?|intervallen|blok|blokken|tempo|zone|slag|hartslag|fietsen|"
    r"fietstocht|tocht|zwemmen|groep|pauzes?|sprints?|kilomet(?:er|re)s?|"
    r"herhaling|herhalingen)|"
    r"liep|gelopen|ran|running|rode|riding|fiets(?:te)?|gefietst|bike|cycling|swim|swam|swimming|"
    r"zwom|gezwommen|baantjes|bad|pool|training?s?|trained|getraind|kracht|strength|core|"
    r"warm(?:ing|ed)?|warming-?up|cool(?:ing|ed|down)?|inlopen|uitlopen|km|m|meters?|miles?|zones?|z\d|bpm|hr|heart|rate|rpe|watt|"
    r"power|vermogen|pace|cadans|cadence|speed|snel(?:heid|le|ler)?|fast(?:er)?|slow(?:er|ly)?|"
    r"langzaam|langzamer|rustig(?:e|er)?|rust|easy|easier|zwaar|zware|zwaarder|hard(?:er)?|licht(?:e|er)?|"
    r"light|heavy|steady|constant|gelijkmatig(?:e)?|vlak(?:ke)?|flat|heuvel(?:s|achtig)?|hill(?:s|y)?|klim(?:men)?|"
    r"climb(?:s|ing)?|berg(?:op|af)|uphill|downhill|route|ronde|rondje|laps?|loops?|baan|track|"
    r"sprint(?:s|je|jes)?|strides?|set|sets|rep|reps|repeats?|blocks?|pauzes?|rest|recovery|herstel|"
    r"duur|endurance|aerobic|aeroob|threshold|drempel|plan|schema|volgens|planned|gepland(?:e)?|"
    r"doel|goal|target|race|wedstrijd|marathon|halve|build|opbouw|week(?:end)?|"
    # How it went, and the weather.
    r"goed|goede|good|great|fijn(?:e)?|lekker(?:e)?|nice|mooi(?:e)?|prima|netjes|soepel|smooth(?:ly)?|"
    r"sterk(?:e|er)?|strong(?:er)?|gecontroleerd(?:e)?|controlled|control|controle|comfortabel|"
    r"comfortable|comfortably|relaxed|ontspannen|benen|legs|voel(?:de|den|t)?|gevoel|feel(?:s|ing)?|felt|"
    r"ging|makkelijk(?:er)?|moeilijk(?:er)?|tough|best|beste|beter|better|well|vol|volle|full|"
    r"gehouden|houden|hield|kept|keep|held|hold|bleef|blijven|gebleven|stayed|stay|"
    r"wind(?:je|erig|y)?|tegenwind|meewind|headwind|tailwind|regen(?:achtig)?|rain(?:y)?|zon(?:nig)?|"
    r"hoog|hoge|hoger|laag|lage|lager|high(?:er)?|low(?:er)?|normaal|normale|normal(?:ly)?|usual|gewoon|"
    r"beetje|little|bit|lot|slightly|techniek|technique|vorm|form|squats?|lunges?|planks?|deadlifts?|"
    r"oefening(?:en)?|exercises?|finish(?:ed)?|back|way|terug(?:weg|reis|rit|tocht)?|heen(?:weg|reis)?|return|side|kant|despite|ondanks|"
    r"lovely|heerlijk(?:e)?|leuk(?:e)?|fun|solid|consistent|even|evenly|verdeling|verdeeld|energie|energy|"
    # Where, with what and which kind of session.
    r"bos(?:sen)?|park|strand|beach|duin(?:en)?|dunes?|dijk|kanaal|canal|rivier|river|lake|meer|zee|"
    r"sea|coast|kust|woods?|forest|heide|heath|brug|bridge|pad|paden|path|road|weg|stad|city|local|"
    r"buiten(?:lucht|bad|baan|water)?|binnen|outdoors?|indoors?|outside|inside|open|water|langs|along|around|through|rond|"
    r"donker|dark|mist(?:ig)?|fog(?:gy)?|storm|wood|zand|sand|modder(?:ig)?|mud(?:dy)?|parcours|course|"
    r"club|group|loopgroep|fartlek|jog(?:ging)?|parkrun|estafette|relay|haas|pacing|paced|leg|"
    r"etappe|gravel|racefiets|wetsuit|loopband|treadmill|gym|sportschool|yoga|pull|ups|push|pullbuoy|"
    r"\w*crawl|surges?|versnelling(?:en)?|(?:loop|techniek|kracht|zwem|core)oefeningen|triat(?:h)?lon|\w*pace|\w*tempo|gemiddelde?|average|"
    r"horloge|watch|recording|stopped|stopte|stop|lekke|band|flat|tyre|tire|puncture|afstand|distance|"
    r"under|below|onder|boven|above|finally|eindelijk|record|persoonlijk|personal|pr|pb|halfway|"
    r"halverwege|walk(?:ing|ed)?|wandelend|stroke|strokes|practice|expected|verwacht|than|"
    r"straight|direct|then|early|vroeg(?:e)?|work|werk|"
    r"steil\w*|steep|elk(?:e)?|every|each|paar|few|begonnen|began|overgang|change|transition|brick|"
    r"\w*klimmetjes?|trail|crawl|freestyle|schoen(?:en)?|shoes?|new|nieuw(?:e)?|"
    r"sun(?:ny)?|warm(?:th)?|koud(?:e)?|cold|heat|hot|weer|weather|nat|wet|droog|dry)",
    re.IGNORECASE,
)


def _tokens(text: str) -> list[str]:
    from vibesynergy.query import public_health

    return re.findall(r"\w+", public_health.flat(text).casefold())


def _telling(words: list[str]) -> int:
    return len({w for w in words if not _ORDINARY.fullmatch(w)})


def _contains(words: list[str], part: list[str]) -> bool:
    return f" {' '.join(part)} " in f" {' '.join(words)} "


def copied(
    line: str, private: str, public: str = "", *, runs: bool = True, plain: bool = False
) -> str:
    """The words of ``line`` copied from ``private`` that ``public`` does not have, or "".
    ``runs`` False: only whole sentences count (a correction is about the public text, so its
    facts may come back). ``plain``: a whole sentence counts also when all its words are
    ordinary."""
    said, open_words = _tokens(line), _tokens(public)
    if not said:
        return ""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", private or ""):
        words = _tokens(sentence)
        whole = len(" ".join(words)) >= SENTENCE and _contains(said, words)
        if whole and (plain or _telling(words)) and not _contains(open_words, words):
            return " ".join(words)
        for run in _shared(said, words) if runs else []:
            if _telling(run) >= TELLING and not _contains(open_words, run):
                return " ".join(run)
    return ""


def _shared(said: list[str], words: list[str]) -> Iterator[list[str]]:
    """The longest runs of at least ``RUN`` words that both have in the same order."""
    before = [0] * (len(words) + 1)
    for i, word in enumerate(said):
        now = [0] * (len(words) + 1)
        for j, other in enumerate(words):
            if word == other:
                now[j + 1] = before[j] + 1
                ends = i + 1 == len(said) or j + 1 == len(words) or said[i + 1] != words[j + 1]
                if ends and now[j + 1] >= RUN:
                    yield words[j + 1 - now[j + 1] : j + 1]
        before = now


def _private(engine: Any, group: str) -> tuple[list[str], list[str], list[str], str]:
    """(the diary of the workout and its day, the workout's private text, the corrections of its
    insight, what is public already)."""
    from vibesynergy.query import workout_texts

    private: list[str | None] = []
    diary: list[str | None] = []
    corrections: list[str] = []
    public = ""
    try:
        current = workout_texts.texts(engine, group)
        public = f"{current['name']['text']} \n {current['public']['text']}"
        private.append(current["private"]["text"])
        corrections = [v["text"] for v in workout_texts.corrections(engine, group)]
    except (LookupError, ValueError):
        pass
    with engine.connect() as conn:
        day = conn.scalar(
            select(activity_unified.c.local_date).where(activity_unified.c.group_id == group)
        )
        about = [note.c.activity_id == group]
        if day is not None:
            about.append(and_(note.c.start_date <= day, note.c.end_date >= day))
            diary += conn.scalars(select(checkin.c.note).where(checkin.c.date == day))
            for row in conn.execute(
                select(injury_log.c.note, injury_log.c.source_text).where(injury_log.c.date == day)
            ):
                diary += [row.note, row.source_text]
            diary += conn.scalars(
                select(athlete_limit.c.text).where(
                    athlete_limit.c.started_on <= day,
                    or_(athlete_limit.c.ended_on.is_(None), athlete_limit.c.ended_on >= day),
                )
            )
            diary += conn.scalars(
                select(lab_result.c.note).where(
                    lab_result.c.date == day, lab_result.c.removed_at.is_(None)
                )
            )
            for row in conn.execute(
                select(injury.c.title, injury.c.notes).where(
                    injury.c.onset <= day,
                    or_(injury.c.resolved_on.is_(None), injury.c.resolved_on >= day),
                )
            ):
                diary += [row.title, row.notes]
        diary += conn.scalars(select(note.c.text).where(or_(*about)))
    return [t for t in diary if t], [t for t in private if t], corrections, public


def refusal(engine: Any, group: str, line: str | None) -> str | None:
    """Why ``line`` may not be public: it quotes the athlete's private words about this workout
    or its day. It names the copied words, which the writer of the line has already."""
    from vibesynergy import ai_view

    if not (line or "").strip():
        return None
    diary, private, corrections, public = _private(ai_view.full_engine(engine), group)
    for texts, runs, plain in (
        (diary, True, False),
        (private, True, True),
        (corrections, False, True),
    ):
        for text in texts:
            words = copied(line or "", text, public, runs=runs, plain=plain)
            if words:
                return f'copies "{words}" {REFUSED}'
    return None
