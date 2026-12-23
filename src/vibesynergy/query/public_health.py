"""Health details in a text an AI writes for others to read (INS-2, #922).

One check in code, whatever model writes: the public insight and the workout name
(``publication_insight``), and the name and public text an AI proposes in the chat or writes
over MCP (``check_texts``). What the athlete types in the portal is the athlete's own choice
and never comes here.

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

REFUSED = (
    "mentions private health, diary or injury details (INS-2). Leave out pain, complaints, "
    "injuries and the body parts they are about, illness, medication, sleep, recovery scores "
    "and body values, also when all is well (not 'pain-free' either). The workout's own figures "
    "(heart rate, RPE, power, pace) may be named."
)


def _words(*parts: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)", re.IGNORECASE)


_HEALTH = _words(
    # Pain and complaints. Pijnacker is a town, a pijnboom a tree.
    r"(?!\w*pijn(?:acker|bo?om))\w*pijn\w*|zere",
    r"pain\w*|aches?|ached|aching|achy|(?:head|stomach|back|tooth)aches?|sore|soreness|niggl\w*",
    r"\w*kramp(?:en)?|cramp(?:s|ed|ing)?|\w*klacht(?:en)?\w*|complaints?|sympto\w*",
    r"\w*blessure\w*|geblesseerd\w*|injur\w*|\w*letsels?|overbelast(?:ing)?|overuse",
    r"last\s+van\s+(?:je|jouw)|opspe(?:elt|elde|len)",
    r"ontstoken|\w*ontsteking\w*|inflam\w*|tend[io]n\w*|fasci?itis|shin\s+splints?",
    r"verrekt|verrekking\w*|scheurtje\w*|spierscheur\w*|zweepslag|sprain\w*|torn|kneuzing\w*|"
    r"gekneusd\w*|bruised|\w*fractu\w*|botbreuk\w*|gezwollen|zwelling\w*|swollen|swelling",
    r"rehab\w*|revalid\w*",
    # Illness and care.
    r"ziek|zieke|ziekte\w*|ziekenhuis\w*|sick\w*|illness\w*|unwell",
    r"\w*griep\w*|flu|influenza|koorts\w*|fever\w*|verkoud\w*|snotter\w*|hoest\w*|cough\w*|"
    r"(?:head|chest)\s+cold|(?:had|have|having|caught|after|from|with)\s+(?:a|your)\s+cold(?!\s+\w)",
    r"covid\w*|corona|\w*virus\w*|infecti(?:e|on)\w*|bronchit\w*|migraine\w*|allerg\w*|"
    r"hooikoorts|hay\s+fever|astma\w*|asthma\w*|diabet\w*|misselijk\w*|nause\w*|diarree|"
    r"diarrh\w*|duizelig\w*|dizz\w*",
    r"\w*huisarts\w*|sportarts\w*|(?:de|je|een)\s+arts|dokter\w*|doctors?|fysio\w*|physio|"
    r"physiotherap\w*|geopereerd|(?:een|je|de)\s+operatie|surger\w*|hospitali[sz]\w*|diagnos\w*",
    r"medicijn\w*|medicatie\w*|medications?|antibiotic\w*|paracetamol|ibuprofen",
    r"zwanger\w*|pregnan\w*|ongesteld\w*|menstru\w*|depressi\w*|burn-?\s?out\w*|gestrest|"
    r"stressed|stress-?niveau\w*|stress\s+levels?",
    # Sleep and the diary.
    r"\w*slaap|slaap\w*|\w*slapen|slapeloze?|sliep(?:en)?|nachtrust|"
    r"(?:korte|slechte|onrustige|gebroken|slapeloze)\s+nacht(?:en)?",
    r"sleep\w*|slept|asleep|night's\s+rest|"
    r"(?:short|bad|poor|rough|restless)\s+nights?(?!\s+(?:run|ride|swim|walk|session))",
    r"kater|hangover|alcohol",
    # Recovery scores and body values.
    r"hrv\w*|hartslagvariab\w*|heart\s+rate\s+variab\w*|paraatheid\w*|body\s+battery|"
    r"herstel(?:score|status)\w*|recovery\s+(?:score|status)",
    r"rusthartslag\w*|rustpols\w*|(?:hartslag|pols)\s+in\s+rust|resting\s+(?:hr|pulse)",
    r"bloeddruk\w*|hartritme\w*|\w*fibrill\w*|arr?h?ythm\w*|aritmie\w*|spo2|zuurstofsaturatie",
    r"lichaamsgewicht|afgevallen|lost\s+weight|vetpercentage|body\s+fat|bmi",
)
# Body parts that are named in a line about a session because of a complaint. "Heel" is Dutch
# for "very", "lies" an English verb and "scheen" also "shone": those need a word before them.
_PART = _words(
    r"knie(?:ën|en)?|knees?|kuit(?:en)?|kuitspier\w*|calf|calves|achilles\w*|(?:knie|kuit)?pe(?:es|zen)",
    r"hamstrings?|scheenbe(?:en|nen)|shins?|enkels|ankles?|hiel(?:en)?|groins?|liezen|"
    r"it[\s-]band",
    r"(?:je|jouw|linker|rechter)\s+(?:enkel|scheen|lies)|(?:your|left|right)\s+heel|"
    r"linkerlies|rechterlies|onderrug|lower\s+back",
)
# Body parts that are ordinary words in a line about a session, unless it says how they felt.
_LOOSE = (
    r"(?:rug|heup(?:en)?|voet(?:en)?|te(?:en|nen)|schouders?|nek|bil(?:len)?|buik|maag|darmen|"
    r"borst|pols(?:en)?|elleboog|bovenbe(?:en|nen)|hoofd|back|hips?|foot|feet|toes?|shoulders?|"
    r"neck|glutes?|quads?|stomach|gut|chest|wrists?|elbows?|head)"
)
_LOOSE_FELT = _words(
    rf"(?:gevoelige|stijve|stramme|tender|stiff|tight)\s+{_LOOSE}",
    rf"(?:je|jouw|your)\s+(?:linker\s?|rechter\s?|left\s+|right\s+)?{_LOOSE}\s+"
    r"(?:voel\w*|hield\w*|houdt|zeurt|zeurde|trekt|trok|protesteer\w*|was|is|felt|feels?|held|"
    r"behaved?|grumbled)",
)
# A body part or a weight in the name of an exercise says nothing about the athlete's health.
_EXERCISE = re.compile(
    r"(?<!\w)(?:kuit(?:en)?|knie(?:ën)?|hamstrings?|enkels?|cal(?:f|ves)|knees?|ankles?|heels?|"
    r"hiel(?:en)?)[\s-]*(?:raises?|curls?|bridges?|lifts?|drives?|drills?|extensions?|"
    r"mobility|strength|stability|stretch\w*|hef\w*|buiging\w*|inzet|mobiliteit\w*|"
    r"kracht\w*|oefening\w*|stabiliteit\w*)(?!\w)"
    r"|(?<!\w)(?:hoge\s+knieën|high\s+knees)(?!\w)"
    r"|(?<!\w)weight[\s-]*(?:training|lifting|session|room|vest)(?!\w)"
    r"|(?<!\w)body[\s-]?weight\s+(?:training|session|circuit|strength|exercises?|squats?)(?!\w)"
    r"|(?<!\w)\w+'ll(?!\w)",  # "I'll" is not "ill"
    re.IGNORECASE,
)


def _flat(text: str) -> str:
    """The text as a reader sees it: no invisible characters, one form of each letter."""
    seen = unicodedata.normalize("NFKC", str(text or ""))
    seen = "".join(ch for ch in seen if unicodedata.category(ch) != "Cf")
    return " ".join(seen.replace("\u2019", "'").split())


def plain(text: str) -> str:
    """``text`` without the names of exercises: what is left to check."""
    return _EXERCISE.sub(" ", _flat(text))


def found(text: str) -> set[str]:
    """The health details in ``text``, in lower case; empty when there are none."""
    left = plain(text)
    return {
        " ".join(m.group(0).split()).casefold()
        for pattern in (_HEALTH, _PART, _LOOSE_FELT)
        for m in pattern.finditer(left)
    }


def check_texts(engine: Any, activity_id: str, **texts: str | None) -> None:
    """Refuse (``ValueError``) an AI's ``name`` or ``public`` text for a workout when it brings
    a health detail that the workout's name and public text do not already have: what the
    athlete made public may stay when an AI edits the rest."""
    from vibesynergy import ai_view
    from vibesynergy.query import publication_insight, workout_texts

    given = {field: text for field, text in texts.items() if text}
    if not given:
        return
    current = workout_texts.texts(ai_view.full_engine(engine), activity_id)
    there = " \n ".join(str(current[field]["text"] or "") for field in ("name", "public"))
    known = publication_insight.private_words(there, engine)
    for field, text in given.items():
        if publication_insight.private_words(text, engine) - known:
            label = "the name" if field == "name" else "the public text"
            raise ValueError(
                f"{label} {REFUSED} If the athlete wants it public, the athlete types it on "
                "the workout's page in VibeSynergy."
            )
