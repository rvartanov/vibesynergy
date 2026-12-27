"""Health details in a text an AI writes for others to read (INS-2, #922).

One check in code, whatever model writes: the public insight and the workout name
(``publication_insight``), the name and public text an AI proposes in the chat or writes
over MCP (``check_texts``), and the name it gives a planned session or an own workout
(``check_plan_name``, #937), since a watch can make that the title of the activity. What the
athlete types in the portal is the athlete's own choice and never comes here.

It refuses a detail and its absence alike: "pain-free" and "the calf held up" also tell that
there was a complaint. Matching is on stems and compounds, Dutch and English. The figures of the
workout itself (heart rate, RPE, power, pace, training effect) are public and always allowed.
Ordinary training words stay allowed as well: the name of an exercise ("calf raises"), and a body
part that is mostly used otherwise ("back", "heup"), unless the text says how it felt.

A refusal names no word from the text: refusals are logged, and logs hold no health data.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from sqlalchemy import select

REFUSED = (
    "mentions private health, diary or injury details (INS-2). Leave out pain, complaints, "
    "injuries and the body parts they are about, illness, medication, sleep, recovery scores "
    "and body values, also when all is well (not 'pain-free' either). The workout's own figures "
    "(heart rate, RPE, power, pace) may be named."
)


def _words(*parts: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)", re.IGNORECASE)


# Body parts whose girth is measured (#955).
_SIZED = (
    r"(?:taille|middel|buik|heup(?:en)?|borst(?:kas)?|(?:boven)?be(?:en|nen)|dij(?:en)?|(?:boven)?arm(?:en)?|kuit(?:en)?|"
    r"waist|belly|hips?|chest|thighs?|calf|calves|(?:upper\s+)?arms?|legs?)"
)
_CHANGED = (
    r"(?:kleiner|smaller|dunner|dikker|slanker|gekrompen|slimmer|thinner|thicker|bigger|"
    r"shrunk|shrank|shrinking|shrinks)"
)
_BETWEEN = (
    r"(?:is|zijn|was|waren|wordt|worden|werd(?:en)?|are|were|has|have|got|get(?:s|ting)?|nu|now|weer|iets|wat|"
    r"veel|much|a|bit|slightly|\d+(?:[.,]\d+)?|cm|inch(?:es)?)"
)

_HEALTH = _words(
    # Pain and complaints. Pijnacker and Pijnenburg are places, a pijnboom is a tree, and
    # "pijngrens" and "pain cave" say how hard it was.
    r"(?!\w*pijn(?:acker|enburg|bo?om|grens))\w*pijn\w*|zere",
    r"pain(?!\s+cave|t)\w*|\w+pain(?<!spain)s?|hurt(?:s|ing)?|dee?d(?:en)?\s+zeer|"
    r"ach(?:e|es|ed)|aching|achy|(?:head|stomach|back|tooth)aches?|sore|soreness|niggl\w*",
    r"\w*kramp(?:en)?|cramp(?:s|ed|ing)?|\w*klacht(?:en)?\w*|complaints?|sympto\w*",
    r"\w*blessure\w*|geblesseerd\w*|injur\w*|\w*letsels?|overbelast(?:ing)?|overuse",
    r"last\s+van\s+(?:je|jouw)|opspe(?:elt|elde|len)|"
    r"spe(?:elt|elde|elden)\s+(?:(?:weer|niet|wat|even|nog)\s+){0,2}op(?!\s+\w)|blisters?|blaren|"
    r"meniscus|spasms?|palpitations?|hartklopping\w*|benauwd\w*",
    r"ontstoken|\w*ontsteking\w*|inflam\w*|tendon\w*|tendin\w*|fasci?itis|shin\s+splints?",
    r"verrekt|verrekking\w*|scheurtje\w*|spierscheur\w*|zweepslag|sprain\w*|torn\s+(?:muscle|ligament)|kneuzing\w*|"
    r"gekneusd\w*|bruised|\w*fractu\w*|botbreuk\w*|gezwollen|zwelling\w*|swelling|swollen(?!\s+(?:river|stream|creek))|"
    r"upset|van\s+streek",
    r"rehab\w*|revalid\w*",
    # Illness and care.
    r"ziek|zieke|ziekte\w*|ziekenhuis\w*|sick\w*|illness\w*|unwell",
    r"\w*griep\w*|flu|influenza|koorts\w*|fever(?:ish)?|verkoud\w*|snotter\w*|hoest\w*|cough\w*|"
    r"(?:head|chest)\s+cold|(?:had|have|having|caught|after|from|with)\s+(?:a|your)\s+cold(?!\s+\w)",
    r"covid\w*|corona(?!\s+(?:beach|strand))|\w*virus\w*|infecti(?:e|on)\w*|bronchit\w*|migraine\w*|allerg\w*|"
    r"hooikoorts|hay\s+fever|astma\w*|asthma\w*|diabet\w*|misselijk\w*|nause\w*|diarree|"
    r"diarrh\w*|duizelig\w*|dizzy|dizziness|vomit\w*",
    r"\w*huisarts\w*|sportarts\w*|(?:de|je|een)\s+arts|dokter\w*|doctors?|fysio\w*|physio|"
    r"physiotherap\w*|geopereerd|(?:een|je|de)\s+operatie|surger\w*|hospitali[sz]\w*|diagnos\w*",
    r"medicijn\w*|medicatie\w*|medications?|antibiotic\w*|paracetamol|ibuprofen|meds|insulin\w*|"
    r"(?:maag|buik|darm)problemen|"
    r"(?:stomach|gut|hip|back|foot|shoulder|neck)\s+(?:problems?|trouble|issues?)",
    r"zwanger\w*|pregnan\w*|ongesteld\w*|menstru\w*|depressi\w*|burn-?out|gestrest|(?:were|was|are|felt|feeling)\s+stressed|"
    r"stress-?niveau\w*|stress\s+levels?",
    # Sleep and the diary.
    r"\w*slaap|slaap\w*|\w*slapen|slapeloze?|sliep(?:en)?|nachtrust|"
    r"(?:korte|slechte|onrustige|gebroken|slapeloze)\s+nacht(?:en)?",
    r"sleep(?:s|ing|less|iness)?|slept|asleep|your\s+night's\s+rest|"
    r"(?:short|bad|poor|rough|restless)\s+nights?(?!\s+(?:run|ride|swim|walk|session))",
    r"(?<!de\s)kater|hangover|hungover|alcohol",
    # Recovery scores and body values.
    r"hrv\w*|hartslagvariab\w*|heart\s+rate\s+variab\w*|\w*paraatheid\w*|\w*gereedheid|"
    r"slecht\s+hersteld|overtrain(?:ed|ing)|overtraind|oververmoeid\w*|body\s+battery|"
    r"herstel(?:score|status)\w*|recovery\s+(?:score|status)",
    r"rusthartslag\w*|rustpols\w*|(?:hartslag|pols)\s+in\s+rust|resting\s+(?:hr|pulse)",
    r"bloeddruk\w*|hartritmestoornis\w*|\w*fibrill\w*|arr?h?ythm\w*|aritmie\w*|spo2|zuurstofsaturatie",
    r"lichaamsgewicht|(?:kilo|kg)\s+afgevallen|lost\s+weight|vetpercentage|body\s+fat|bmi",
    # Girths and skinfolds (#955). A lap round a town ("in de omtrek") is not one.
    r"(?:taille|buik|heup|borst|bovenbeen|dijbeen|bovenarm|arm|kuit|middel)[\s-]?(?:omtrek\w*|omvang)|"
    r"(?:je|jouw|mijn)\s+omtrek|(?:your|my)\s+girths?|girths|waistlines?|"
    rf"omtrek\s+(?:van\s+)?(?:(?:je|jouw|de|het)\s+)?{_SIZED}|"
    r"huidplooi\w*|vetplooi\w*|plooidikte\w*|skin[\s-]?folds?|"
    rf"(?:abdominal|{_SIZED})\s+(?:circumferences?|girths?|measurements?)|"
    rf"(?:{_SIZED}|omtrek)(?:\s*[:=(]\s*|\s+)(?:(?:is|was|nu|now|down|up|at|of|van)\s+){{0,2}}"
    r"[+\u2212-]?\s?(?:\d+(?:[.,]\d+)?\s*(?:cm|inch(?:es)?)|\d+[.,]\d+\s*in|\d+\s*in(?!\s*\w))|"
    rf"\d\s*(?:cm|inch(?:es)?)\s+off\s+(?:your|my)\s+{_SIZED}|"
    rf"(?:je|jouw|your)\s+{_SIZED}\s+(?:neemt\s+(?:af|toe)|is\s+\S+\s+cm\s+\w+)|"
    r"waist-to-(?:hip|height)|(?:triceps|biceps|buik)[\s-]?plooi\w*|"
    rf"{_SIZED}\s+(?:{_BETWEEN}\s+){{0,4}}{_CHANGED}|{_CHANGED}\s+(?:taille|waist|middel)|"
    rf"(?:lost|down|minus)\s+\S+\s+(?:cm|inch(?:es)?)\s+(?:off|from|around)\s+(?:(?:your|the|my)\s+)?{_SIZED}",
)
# The athlete's own weight as a figure; "bodyweight" alone is a kind of exercise.
_OWN_WEIGHT = r"(?:body[\s-]?weight|(?:lichaams|eigen)[\s-]?gewicht)"
_KILOS = r"\d+(?:[.,]\d+)?\s*(?:kg|kilo\w*|lbs?|pounds?|pond)"
_WEIGHED = _words(
    rf"{_OWN_WEIGHT}\W+(?:(?:is|was|nu|now|van|of|at|op)\s+){{0,2}}{_KILOS}",
    rf"{_KILOS}\s+(?:of\s+)?{_OWN_WEIGHT}(?!\s+(?:squats?|exercises?|oefening\w*))",
)
# Body parts that are named in a line about a session because of a complaint. "Heel" is Dutch
# for "very", "lies" an English verb and "scheen" also "shone": those need a word before them.
_PART_WORDS = (
    r"(?:(?:linker|rechter)?(?:knie|kuit)|knie(?:ën|en)|knees?|kuiten|kuitspier(?:en)?|calf|calves|achilles(?:pees|hiel)?|"
    r"(?:knie|kuit)?pe(?:es|zen)|hamstrings?|scheenbe(?:en|nen)|shins?|enkels|ankles?|"
    r"hiel(?:en)?|heels|groins?|liezen|it[\s-]band)"
)
_PART = _words(
    _PART_WORDS,
    r"(?:je|jouw|linker|rechter)\s+(?:enkel|scheen|lies)|(?:your|left|right)\s+heel|"
    r"linkerlies|rechterlies|onderrug|lower\s+back",
)
# Body parts that are ordinary words in a line about a session, unless it says how they felt.
_LOOSE = (
    r"(?:rug|heup(?:en)?|voet(?:en)?|te(?:en|nen)|schouders?|nek|bil(?:len)?|buik|maag|darmen|"
    r"enkel|borst|pols(?:en)?|elleboog|bovenbe(?:en|nen)|hoofd|back|hips?|foot|feet|toes?|"
    r"shoulders?|neck|glutes?|quads?|stomach|gut|chest|wrists?|elbows?|head)"
)
_WELL = (
    r"(?:goed|beter|prima|stabiel|gevoelig|stijf|stram|fine|good|better|ok|okay|sore|stable|stiff|"
    r"tight|tender)"
)
_LOOSE_FELT = _words(
    rf"(?:gevoelige|stijve|stramme|tender|stiff|tight)\s+{_LOOSE}"
    r"(?!\s*(?:wind|flexors?|corners?|turns?))",
    rf"(?!(?:heup|hip|schouder|shoulder)\w*\s+\w+\s+(?:stabiel|stable)){_LOOSE}\s+"
    r"(?:(?:voel\w*|bleef|bleven|was|waren|felt|feels?|were|is|are)\s+(?:\w+\s+)?"
    rf"{_WELL}|hield(?:en)?\s+(?:het|zich)|held\s+up|(?:is|was)\s+heal\w*|zeurt|zeurde|"
    r"protesteer\w*|grumbled|behaved?)",
)
# A body part or a weight in the name of an exercise, as a measure ("knee-high") or in a bare
# list of muscle groups ("Legs: quads, calves") says nothing about the athlete's health; nor
# does a club's name. A list inside a sentence does count: it is what the sentence is about.
_MUSCLE = rf"(?:{_PART_WORDS}|{_LOOSE}|heel|core|benen|legs|armen|arms|thoracic\s+spine)"
_START = r"(?:(?<=[:.;]\s)|(?<![\s\S]))"
_END = r"(?=\s*(?:[.;]|$))"
_MORE = rf"(?:\s*(?:,|&|\+|/|\ben\b|\band\b)\s*(?:(?:en|and)\s+)?{_MUSCLE})"
_WORK = (
    r"(?:raises?|curls?|thrusts?|bridges?|lifts?|drives?|drills?|extensions?|nordics?|weights?|"
    r"mobility|strength|stability|stretch\w*|warm-?up|work(?!\s+(?:fine|well|again|ok|okay))|flexors?|rekken|hef\w*|buiging\w*|"
    r"inzet|mobiliteit\w*|kracht\w*|oefening\w*|stabiliteit\w*|high|deep|over\s+toes|"
    r"\d+\s*x\s*\d+)"
)
_EXERCISE = re.compile(
    rf"{_START}(?:(?:nordic|foam\s+rolling|mobility|mobiliteit|stretch(?:ing)?)\s+)?{_MUSCLE}{_MORE}{{1,9}}{_END}"
    rf"|(?<!\w){_MUSCLE}{_MORE}{{0,9}}[\s-]*{_WORK}(?!\w)"
    r"|(?<!\w)nordic\s+hamstrings?(?!\w)"
    r"|(?<!\w)(?:hoge\s+knieën|high\s+knees|av\s+achilles)(?!\w)"
    r"|(?<!\w)weight[\s-]*(?:training|lifting|session|room|vest)(?!\w)"
    r"|(?<!\w)body[\s-]?weight\s+(?:training|session|circuit|strength|exercises?|squats?)(?!\w)"
    r"|(?<!\w)\w+'ll(?!\w)",  # "I'll" is not "ill"
    re.IGNORECASE,
)

# The name of a planned session says what to train, so there a body part is ordinary ("Hamstrings
# 20 min", "Stretch calves"). It is about a complaint when the name also says how the part is or
# that it is spared, when it names a side, or when it stands in the name of an endurance session.
_NAME_FINE = _words(
    r"tendons?|pezen|blessurepreventie|injury[\s-]prevention|(?:eigen|lichaams)[\s-]?gewicht|"
    r"body[\s-]?weight"
)
_NAME_LOOSE = (
    r"(?:enkel|heup(?:en)?|hips?|schouders?|shoulders?|rug|nek|neck|voet(?:en)?|foot|feet|toes?|"
    r"pols(?:en)?|wrists?|elleboog|elbows?|bil(?:len)?|glutes?|quads?|"
    r"(?<!and\s)(?<!and-)(?<!way\s)(?<!come\s)back(?!\s+to\b))"  # "out and back"
)
_NAME_PART = rf"(?:{_PART_WORDS}|tendons?|onderrug|lower\s+back|{_NAME_LOOSE})"
_ITS = r"(?:(?:de|het|je|jouw|the|your|my|that|die|linker|rechter|left|right)\s+){0,2}"
_NAME_ABOUT = _words(
    r"(?:gevoelige|stijve|stramme|strakke|vermoeide|moeie|zwakke|slechte|ge[iï]rriteerde|getapete|"
    r"tender|stiff|tight|tired|weak|fragile|bad|sensitive|irritated|grumpy|nagging|taped)\s+"
    rf"{_NAME_PART}(?!\s*(?:turns?|corners?|wind))",
    rf"{_NAME_PART}[\s:(-]+"
    r"(?:(?:is|are|nog|still|weer|again|wat|bit|iets|slightly|very|erg)\s+){0,3}"
    r"(?:gevoelig|stijf|stram|vermoeid|moe|tight|stiff|tender|tired|weak|zwak|"
    r"fine|ok|okay|better|beter|careful|voorzichtig|friendly|vriendelijk\w*|safe|"
    r"ontzie\w*|ontlast\w*|sparen\w*|gespaard|sparing|protect\w*|herstel\w*|"
    r"recover\w*(?!\s+(?:stretch|mobil))|check\w*|test\w*|(?:rust|rest)(?!\s+\d)|return|comeback|"
    r"flare-?up)",
    rf"{_PART_WORDS}\s+(?:stable|stabiel)",
    rf"{_NAME_PART}(?:vriendelijk\w*|herstel\w*|sparend\w*|ontlastend\w*|revalid\w*|rehab|problemen)",
    rf"{_NAME_PART}\s+(?:\w+\s+)?(?:voel\w*|bleef|bleven|was|waren|were|felt(?!-)|feels?|"
    r"hield(?:en)?|houd(?:t|en)?|held|(?:holds?|holding)\s+up|heal\w*|zeur\w*|protest\w*|"
    r"grumbl\w*|behav\w*)",
    r"(?:na|vanwege|ivm|i\.v\.m\.|wegens|door|ondanks|zonder|geen|ontzie\w*|ontlast\w*|spaar|sparen|"
    r"herstel\s+van|rust\s+voor|voorzichtig\s+met|let\s+op|test\w*|check\w*|after|because\s+of|"
    r"due\s+to|despite|without|no|spar(?:e|ing)|protect\w*|rest(?:\s+for)?|"
    r"(?:easy|gentle|kind)\s+(?:on|to)|low[\s-]impact\s+(?:voor|for)|"
    rf"careful\s+with|mind|watch)\s+{_ITS}{_NAME_PART}",
    rf"(?:zonder|without|no|geen|licht|light|low[\s-]impact)\s[^()]{{0,40}}\({_NAME_PART}(?=\))",
    r"(?:linker|rechter)(?:knie|kuit|enkel|heup|schouder|voet)",
    rf"(?<!and\s)(?<!en\s)(?<!/)(?:linker|rechter|left|right)\s+{_NAME_PART}",
    rf"{_NAME_PART}[\s(]+(?:links|rechts|left|right)(?!\s*(?:/|en\s|and\s))",
    r"(?:lopers|springers)knie|(?:runner|jumper)'?s'?\s+knee|tenniselleboog|tennis\s+elbow|"
    r"hielspoor|plantar(?!\s+flex)\w*",
)
# Alone between the commas, or any part that _PART knows, in the name of an endurance session.
_NAME_ALONE = re.compile(
    rf"(?:^|[,:;(-])\s*{_NAME_LOOSE}\s*(?=$|[,;.)])",
    re.IGNORECASE,
)
_NAME_ALSO = _words(r"(?:en|and)\s+(?:kuiten|calves|hamstrings)")
# In a swim, back is a stroke when it stands alone.
_NAME_STROKE = _words(r"swim\w*|zwem\w*")
_NAME_ENDURANCE = _words(
    r"\w*loop(?:je)?|\w*lopen|runs?|running|jog\w*|rides?|cycling|\w*rit(?:je)?|\w*fietsen|"
    r"swim\w*|zwem\w*|\w*intervals?|\w*intervallen|tempo|tempoloop|spin|elliptical|crosstrainer|cross-?training|hometrainer|walks?|walking|wandel\w*"
)
_NAME_STRENGTH = _words(
    r"\w*kracht\w*|strength\w*|core|mobilit\w*|mobiliteit\w*|\w*stretch\w*|\w*rekken|"
    r"foam\s+roll\w*|gym|oefening\w*|exercises?|drills?|\w*versterk\w*|strengthen\w*|lunges?|"
    r"squats?|deadlifts?|planks?|walkouts?|sweeps?|raises?|bridges?|\w*heffen"
)


def flat(text: str) -> str:
    """The text as a reader sees it: no invisible characters, one form of each letter."""
    seen = unicodedata.normalize("NFKC", str(text or ""))
    seen = "".join(ch for ch in seen if unicodedata.category(ch) != "Cf")
    return " ".join(seen.replace("\u2019", "'").split())


def plain(text: str) -> str:
    """``text`` without the names of exercises: what is left to check."""
    return _EXERCISE.sub(" ", flat(text))


def found(text: str) -> set[str]:
    """The health details in ``text``, in lower case; empty when there are none."""
    left = plain(text)
    patterns = [(_HEALTH, left), (_PART, left), (_LOOSE_FELT, left), (_WEIGHED, flat(text))]
    return {
        " ".join(m.group(0).split()).casefold()
        for pattern, seen in patterns
        for m in pattern.finditer(seen)
    }


def found_in_name(name: str) -> set[str]:
    """The health details in the name of a planned session: as ``found``, but a body part
    counts only when the name is about how it is (see ``_NAME_ABOUT``)."""
    # Any dash, bar or full stop between two parts of the name separates like " - ".
    seen = re.sub(r"\s*[\u2013\u2014|]\s*|\s+/\s+|(?<=\w\w)\.\s+", " - ", flat(name))
    if _NAME_STROKE.search(seen):
        seen = re.sub(r"(?<=[,:-]\s)(?:back|rug)(?=\s*(?:$|,))", " ", seen, flags=re.IGNORECASE)
    left = plain(name_words(name))
    patterns = [
        (_HEALTH, left),
        (_LOOSE_FELT, left),
        (_NAME_ABOUT, seen),
        (_WEIGHED, flat(name)),
    ]
    if _NAME_ENDURANCE.search(seen) and not _NAME_STRENGTH.search(seen):
        # "Easy run + calves" is a second thing to train, not what the run is about.
        alone = _NAME_ALSO.sub(" ", re.sub(r"[+&]", " and ", seen))
        patterns += [(_PART, plain(alone)), (_NAME_ALONE, alone)]
    return {
        " ".join(m.group(0).split()).casefold().strip(",:;(- ")
        for pattern, text in patterns
        for m in pattern.finditer(text)
    }


def name_words(name: str) -> str:
    """The name without the training words that only look like a health detail."""
    return _NAME_FINE.sub(" ", flat(name))


def check_texts(engine: Any, activity_id: str, **texts: str | None) -> None:
    """Refuse (``ValueError``) an AI's ``name`` or ``public`` text for a workout when it brings
    a health detail that the workout's name and public text do not already have: what the
    athlete made public may stay when an AI edits the rest. A sentence with such a detail may
    be cut or reordered, but not say more than it did. Words copied from the diary or the
    private text are refused as in a public insight (``private_quotes``)."""
    from vibesynergy import ai_view
    from vibesynergy.query import private_quotes, publication_insight, workout_texts

    given = {field: text for field, text in texts.items() if text}
    if not given:
        return
    current = workout_texts.texts(ai_view.full_engine(engine), activity_id)
    there = " \n ".join(str(current[field]["text"] or "") for field in ("name", "public"))
    known = publication_insight.private_words(there, engine)
    for field, text in given.items():
        label = "the name" if field == "name" else "the public text"
        if why := private_quotes.refusal(engine, current["activity_id"], text):
            raise ValueError(f"{label} {why}")
        details = publication_insight.private_words(text, engine)
        if details - known or (details and _says_more(text, there, engine)):
            raise ValueError(
                f"{label} {REFUSED} If the athlete wants it public, the athlete types it on "
                "the workout's page in VibeSynergy."
            )


_LINKS = frozenset(
    [
        "a",
        "an",
        "and",
        "the",
        "you",
        "your",
        "i",
        "my",
        "de",
        "een",
        "en",
        "het",
        "ik",
        "je",
        "jouw",
        "mijn",
    ]
)


def _says_more(text: str, there: str, engine: Any) -> bool:
    """Whether a sentence of ``text`` with a health detail has words that ``there`` lacks."""
    from vibesynergy.query import publication_insight

    known = set(re.findall(r"\w+", flat(there).casefold())) | _LINKS
    return any(
        set(re.findall(r"\w+", flat(sentence).casefold())) - known
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text)
        if publication_insight.private_words(sentence, engine)
    )


def _parts(*names: str | None) -> set[str]:
    """The body parts that the names mention."""
    pattern = _words(_NAME_PART)
    return {m.group(0).casefold() for n in names if n for m in pattern.finditer(flat(n))}


def check_plan_name(engine: Any, name: str | None, *known: str | None) -> None:
    """Refuse (``ValueError``) the name an AI gives a planned session, or a workout to plan,
    when it has a health detail. ``known``: names the athlete already has for it (the stored
    session's, the own workout's); what they say may stay. The description is not checked: it
    stays private, and "stop if it hurts" belongs there."""
    from vibesynergy.query import publication_insight

    names = [k for k in known if k]
    there = {w for k in names for w in publication_insight.name_words(k, engine)}
    words = publication_insight.name_words(name, engine) if name else set()
    # A known "sore" is about the part it was about: with another part it is a new detail.
    if words - there or (words and _parts(name) - _parts(*names)):
        raise ValueError(
            f"the name {REFUSED} A watch can use this name as the activity's public title. Name "
            "the session only, with a body part only as what a strength or mobility session "
            "trains; what to watch for goes in the description."
        )


def check_session_name(engine: Any, name: str | None, session_id: str | None = None) -> None:
    """``check_plan_name`` for a session of the plan: ``session_id`` when it is there already."""
    from vibesynergy.store.schema import plan_session

    known = None
    if name and session_id:
        with engine.connect() as conn:
            known = conn.scalar(select(plan_session.c.name).where(plan_session.c.id == session_id))
    check_plan_name(engine, name, known)


def check_event_workout_name(
    engine: Any, name: str | None, race_id: str, template_id: str | None = None
) -> None:
    """``check_plan_name`` for the workout of an event, which it may have already. Without a
    name it gets the one of the own workout, else the event's: that one is checked too."""
    from vibesynergy.query import own_workouts, race_events

    row = race_events.get(engine, race_id)
    name = (name or "").strip()
    if not name and template_id:
        name = own_workouts.title(engine, template_id) or ""
    elif not name and row:
        name = str(row.get("name") or "")
    state = race_events.session_states(engine, [row]).get(str(row["id"])) if row else None
    check_plan_name(engine, name, (state or {}).get("name"))
