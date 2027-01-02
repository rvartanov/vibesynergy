"""No text left untranslated in either direction, and the glossary (#273).

``tests/test_i18n.py`` checks that every text has a Dutch entry; this checks what the entries
say: no English left in the Dutch interface, no Dutch in the English one.
"""

from __future__ import annotations

import re
from pathlib import Path

from test_i18n import dutch, english, server_texts, texts

ROOT = Path(__file__).parents[1]

# Words that are the same in Dutch and English (names, units and loanwords): a text made of
# these alone may read the same in both languages. A new one is added here on purpose.
_WORDS = """account adam alcohol api app aquathlon band battery beaufort bft biceps body brick
    bricks c celsius chat check clubs coach coaching code compact connect cross crunches css curls d
    darwin dashboard data database dataset datasets deadlifts details direct doi f
    fahrenheit faraday filter filters fondo franklin ftp full garmin gran gravel half
    hamstring hand hard hartslag hrv icu in ins intervals is issue item items john km l la link
    links m marathon max menu middle min model muir multisport open opinion paddles per
    pilates plan push quotable r rem rm rochefoucauld route routes rpe rpm runs s score second set
    sets shackleton sit smith snorkel sport sprint sql squats start status stop stress stroom
    swimrun sync taper test token trail training trend type ultra updates ups via vibesynergy
    video vo volt volume was water week wetsuit wikiquote wind workouts y yoga z zenquotes
zone
    creatinine crp egfr hba magnesium tsh triceps core"""
SAME_IN_BOTH = set(_WORDS.split())
# Function words that only one of the two languages has.
ENGLISH_WORDS = {"the", "your", "you", "with", "and", "from", "this", "these", "are", "not"}
DUTCH_WORDS = {"het", "een", "niet", "voor", "geen", "naar", "ook", "maar", "jouw", "deze"} | {
    "wordt",
    "worden",
    "zijn",
    "vandaag",
    "gisteren",
    "nog",
}
_PLACEHOLDER = re.compile(r"\{\w+\}")
# Quoted words and code (field and tool names) in a text are not prose.
_CODE = re.compile(r"'[^']*'|\b\w+(?:[_.]\w+)+\b")


def words(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]+", _PLACEHOLDER.sub(" ", text).casefold()))


def test_no_english_left_in_the_dutch_catalogue() -> None:
    same = {key for key, value in dutch().items() if key == value}
    untranslated = sorted(key for key in same if words(key) - SAME_IN_BOTH)
    assert not untranslated, f"translate in static/i18n/nl/, or add to SAME_IN_BOTH: {untranslated}"
    mixed = {
        key: value
        for key, value in dutch().items()
        # A note about the MCP tools names their fields in English.
        if "vibesynergy_" not in value and words(_CODE.sub(" ", value)) & ENGLISH_WORDS
    }
    assert not mixed, f"English left in the Dutch texts: {mixed}"


def test_no_dutch_in_the_english_interface() -> None:
    """The English text is the key (and ``en.json`` holds the design system's labels)."""
    shown = {*texts(), *server_texts(), *dutch(), *english().values()}
    found = sorted(text for text in shown if words(text) & DUTCH_WORDS)
    assert not found, f"write the key in English: {found}"


def test_the_glossary_words_are_the_interface_s_words() -> None:
    page = (ROOT / "docs" / "AI_HARNESS.md").read_text()
    table = page.split("<!-- glossary:app -->")[1].split("<!-- /glossary:app -->")[0]
    rows = [line.split("|") for line in table.splitlines() if line.startswith("|")][2:]
    assert len(rows) >= 8
    nl = dutch()
    for row in rows:
        term, word = row[1].strip(), row[2].strip()
        assert nl.get(term) == word, f"{term}: the interface says {nl.get(term)!r}"
