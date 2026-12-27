"""Plain words for the safety levels and rules, and a check for internal names in text.

The safety floor (``safety_floor``) names its outcome with codes: the levels ``ok``, ``ease``,
``flag`` and ``refuse`` and a rule id per signal (``low_hrv``). They are for code, tests and
stored data. An AI coach that sees only the code may copy it into a sentence for the athlete
("Floor is flag door ..."), which nobody can read. So the coach inputs carry, next to each
code, what it means in the athlete's language (``level_meaning``, ``rule_meanings``), and
``internal_words`` is the deterministic check that finds such names in text the athlete reads
(the contract refuses them on write, the continuity check flags stored ones).
"""

from __future__ import annotations

import re
from typing import Any

LEVEL_MEANING = {
    "en": {
        "ok": "train as planned",
        "ease": "go a bit easier than planned",
        "flag": "take it easy or rest, no hard training",
        "refuse": "rest, or only very gentle movement",
    },
    "nl": {
        "ok": "trainen volgens plan",
        "ease": "iets rustiger dan gepland",
        "flag": "rustig aan of rust nemen, geen zware training",
        "refuse": "rust nemen, of alleen heel rustig bewegen",
    },
}

RULE_MEANING = {
    "en": {
        "sick": "you are ill",
        "red_flag_note": "what you reported needs rest",
        "affects_movement": "an injury changes how you move",
        "pain_worsening": "a complaint is getting worse",
        "pain_7": "the pain is high",
        "pain_scoped": "short, movement-specific pain rests the sports that load that area",
        "deep_fatigue": "deep fatigue with a low heart rate variability",
        "short_sleep": "too little sleep",
        "low_readiness": "recovery is below normal",
        "low_hrv": "heart rate variability is below your usual range",
        "sore": "your legs are very sore",
        "checkin_low": "your check-in points to a poorer day",
        "load_spike": "training load is rising fast",
        "acwr_high": "training load is rising fast",
        "tsb_deep": "fatigue is well above fitness",
    },
    "nl": {
        "sick": "je bent ziek",
        "red_flag_note": "wat je meldde vraagt om rust",
        "affects_movement": "een blessure verandert hoe je beweegt",
        "pain_worsening": "een klacht wordt erger",
        "pain_7": "de pijn is hoog",
        "pain_scoped": "korte, bewegingsgebonden pijn: sporten die dat gebied belasten rusten",
        "deep_fatigue": "diepe vermoeidheid met een lage hartslagvariabiliteit",
        "short_sleep": "te weinig geslapen",
        "low_readiness": "het herstel is lager dan normaal",
        "low_hrv": "de hartslagvariabiliteit is lager dan je gebruikelijke bereik",
        "sore": "je benen zijn erg stijf",
        "checkin_low": "je check-in wijst op een mindere dag",
        "load_spike": "de trainingsbelasting loopt snel op",
        "acwr_high": "de trainingsbelasting loopt snel op",
        "tsb_deep": "de vermoeidheid ligt ver boven je conditie",
    },
}


def _lang(language: str | None) -> str:
    return language if language in LEVEL_MEANING else "en"


def level_meaning(level: Any, language: str | None = None) -> str | None:
    """What a level means for the athlete, in his language; ``None`` for an unknown level."""
    return LEVEL_MEANING[_lang(language)].get(str(level))


def rule_meanings(rules: Any, language: str | None = None) -> dict[str, str]:
    """``{rule id: plain meaning}`` for the rules that have one."""
    table = RULE_MEANING[_lang(language)]
    return {str(r): table[str(r)] for r in rules or [] if str(r) in table}


_LEVELS = r"(?:ok|ease|flag|refuse)"
# Internal names, never plain language: the floor as a thing ("Floor is flag"), a level used
# as a code, a rule id or a setting key (snake_case), a dotted field name. Bare words that
# are also ordinary words (sick, sore, floor, ease) are not matched on their own.
_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"\b(?:safety[ _-]?floor|veiligheidsvloer)\b|"
        rf"\bfloor\s*(?:[:=]|is|was|zegt|says|staat|=)?\s*[\"'`]?{_LEVELS}\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:level|niveau)\s*(?:[:=]|is|was)\s*[\"'`]?{_LEVELS}\b|[\"'`]{_LEVELS}[\"'`]",
        re.IGNORECASE,
    ),
    re.compile(r"\b[a-z]{2,}(?:_[a-z0-9]+)+\b"),
    re.compile(r"\b(?:floor|safety|settings?)\.[a-z_]+\b"),
)


def internal_words(text: Any) -> list[str]:
    """The internal names in ``text``: floor, level codes used as codes, rule ids and
    snake_case setting keys. Empty when the text is plain language. Deterministic."""
    found: list[str] = []
    for pattern in _PATTERNS:
        for match in pattern.finditer(str(text or "")):
            word = " ".join(match.group(0).split())
            if word.casefold() not in {w.casefold() for w in found}:
                found.append(word)
    return found
