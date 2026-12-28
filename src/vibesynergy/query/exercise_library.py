"""The exercise library (#300): every strength, core, mobility and activation exercise a
workout can name, explained once, in Dutch and English.

The library is coaching content, so it lives in the knowledge base, not in code. Four
product articles hold it (``exercises-strength``, ``exercises-core``,
``exercises-mobility``, ``exercises-activation``), each with one fenced ``toml`` block of
one table per exercise (the form is in ``docs/kb/exercises-strength.md``). Their seeds are
in ``docs/kb`` and reach an install with ``vibesynergy kb sync``; an install's own edit of an
article applies at once. An article the install lacks, or one whose block does not read,
comes from its seed, and ``problems`` says so.

This module only reads: it parses the entries, finds one by id, name, other name or Garmin
code, and resolves a workout's exercise line (Garmin code plus label) to its entry. The
portal shows the entry under the exercise in a workout's step list; the AI coach reads it
with ``vibesynergy_exercises``. Pictures are not in the articles: they come from the active
picture set (``exercise_pictures``, #300 part 2).
"""

from __future__ import annotations

import copy
import functools
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import exercise_pictures

SLUGS = ("exercises-strength", "exercises-core", "exercises-mobility", "exercises-activation")
CATEGORIES = ("strength", "core", "mobility", "activation")
LANGS = ("nl", "en")
# One line of text per language.
TEXT_FIELDS = ("name", "area", "equipment", "summary", "cue", "lighter", "harder", "careful")
# A list of lines per language, with how many it may hold.
LIST_FIELDS = {"steps": (3, 5), "mistakes": (1, 3)}
REQUIRED = ("category", *TEXT_FIELDS, *LIST_FIELDS)
# Optional: other names (either language), Garmin exercise codes (``CATEGORY/NAME``), the
# closest Garmin exercise for one Garmin does not have (``garmin_near``, the name the watch
# shows, #1066) and the knowledge-base articles or rules behind a claim.
# For strength loads (#448): ``loaded``
# (the exercise takes an external weight, so a workout line needs ``weight=`` and ``src=``),
# and ``reference`` with ``factor``: a related exercise whose load, times the factor, is an
# estimate for this one (``strength-load-method`` step 3).
OPTIONAL = (
    "aliases",
    "garmin",
    "garmin_near",
    "kb",
    "loaded",
    "reference",
    "factor",
)
# Lines Garmin has no exercise for: matched by their label only.
NO_CODE = frozenset({"timed", "warmup", "cooldown", "rest"})

_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_CODE = re.compile(r"^[A-Z0-9_]+/[A-Z0-9_]+$")


@dataclass
class Library:
    """The entries in use, by id, with where each article came from."""

    entries: dict[str, dict[str, Any]] = field(default_factory=dict)
    # slug -> {"source": "knowledge_base" | "seed" | "missing", "version": int | None}
    articles: dict[str, dict[str, Any]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    codes: dict[str, str] = field(default_factory=dict)  # Garmin code -> id
    names: dict[str, str] = field(default_factory=dict)  # normalised name -> id

    def get(self, entry_id: str) -> dict[str, Any] | None:
        return self.entries.get(entry_id)


# --- reading ------------------------------------------------------------------------------


def normalize(text: Any) -> str:
    """Lower case, without accents, single spaces: how names are compared (``één`` is
    ``een``, ``90/90-heup`` stays itself)."""
    plain = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", plain).strip().lower()


def _text(value: Any) -> bool:
    return isinstance(value, dict) and all(
        isinstance(value.get(lang), str) and value[lang].strip() for lang in LANGS
    )


def _lines(value: Any, low: int, high: int) -> bool:
    return isinstance(value, dict) and all(
        isinstance(value.get(lang), list)
        and low <= len(value[lang]) <= high
        and all(isinstance(line, str) and line.strip() for line in value[lang])
        for lang in LANGS
    )


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)


def check_entry(entry_id: str, entry: Any) -> list[str]:
    """What is wrong with one entry, as ``<id>.<field> ...`` lines; empty when it is fine."""
    if not _ID.match(entry_id):
        return [f"{entry_id} is not an id (lower case, digits and _)"]
    if not isinstance(entry, dict):
        return [f"{entry_id} is not a table"]
    out: list[str] = []
    for key in entry:
        if key not in REQUIRED and key not in OPTIONAL:
            out.append(f"{entry_id}.{key} is not an exercise field")
    for key in REQUIRED:
        if key not in entry:
            out.append(f"{entry_id}.{key} is missing")
    if "category" in entry and entry["category"] not in CATEGORIES:
        out.append(f"{entry_id}.category must be one of {', '.join(CATEGORIES)}")
    for key in TEXT_FIELDS:
        if key in entry and not _text(entry[key]):
            out.append(f"{entry_id}.{key} needs a line in nl and en")
    for key, (low, high) in LIST_FIELDS.items():
        if key in entry and not _lines(entry[key], low, high):
            out.append(f"{entry_id}.{key} needs {low} to {high} lines in nl and en")
    for key in ("aliases", "kb"):
        if key in entry and not _strings(entry[key]):
            out.append(f"{entry_id}.{key} must be a list of names")
    if "garmin" in entry and not (
        _strings(entry["garmin"]) and all(_CODE.match(c) for c in entry["garmin"])
    ):
        out.append(f"{entry_id}.garmin must be a list of CATEGORY/NAME codes")
    near = entry.get("garmin_near")
    if "garmin_near" in entry and not (isinstance(near, str) and _CODE.match(near)):
        out.append(f"{entry_id}.garmin_near must be one CATEGORY/NAME code")
    if "loaded" in entry and not isinstance(entry["loaded"], bool):
        out.append(f"{entry_id}.loaded must be true or false")
    if ("reference" in entry) != ("factor" in entry):
        out.append(f"{entry_id}.reference and factor go together")
    if "reference" in entry and not (
        isinstance(entry["reference"], str) and _ID.match(entry["reference"])
    ):
        out.append(f"{entry_id}.reference must be an exercise id")
    factor = entry.get("factor")
    if "factor" in entry and not (
        isinstance(factor, (int, float)) and not isinstance(factor, bool) and 0 < factor <= 3
    ):
        out.append(f"{entry_id}.factor must be a number above 0 and at most 3")
    return out


def parse(body_md: str | None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """The entries of one article's ``toml`` block and what is wrong with it. An entry with
    a problem is left out; the others stay. Reading a text is kept; each call gets its own
    copy."""
    return copy.deepcopy(_parsed(body_md or ""))


@functools.lru_cache(maxsize=16)
def _parsed(body_md: str) -> tuple[dict[str, dict[str, Any]], list[str]]:
    found = _BLOCK.search(body_md)
    if found is None:
        return {}, ["the article has no ```toml block"]
    try:
        data = tomllib.loads(found.group(1))
    except tomllib.TOMLDecodeError as exc:
        return {}, [f"the toml block does not read: {exc}"]
    entries: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for entry_id, entry in data.items():
        wrong = check_entry(entry_id, entry)
        if wrong:
            problems += wrong
        else:
            entries[entry_id] = entry
    return entries, problems


def _seed_bodies() -> dict[str, str]:
    from vibesynergy.query import kb_seeds

    try:
        return {s.slug: s.body_md for s in kb_seeds.load() if s.slug in SLUGS}
    except kb_seeds.SeedError:
        return {}


def _articles(engine: Engine | None) -> dict[str, dict[str, Any]]:
    if engine is None:
        return {}
    from vibesynergy.store.schema import kb_article

    with engine.connect() as conn:
        rows = conn.execute(
            select(kb_article.c.slug, kb_article.c.body_md, kb_article.c.version).where(
                kb_article.c.slug.in_(SLUGS), kb_article.c.status == "active"
            )
        ).mappings()
        return {r["slug"]: dict(r) for r in rows}


def load(engine: Engine | None) -> Library:
    """The library in use: each article from the knowledge base when it is there and reads,
    else from its seed. One portal request reads it once, however many workouts ask."""
    from vibesynergy.query import request_memo

    return request_memo.once(("exercise_library", engine), lambda: _load(engine))


def _load(engine: Engine | None) -> Library:
    seeds = _seed_bodies()
    stored = _articles(engine)
    library = Library()
    for slug in SLUGS:
        article = stored.get(slug)
        entries: dict[str, dict[str, Any]] = {}
        if article is not None:
            entries, problems = parse(article["body_md"])
            library.problems += [f"{slug}: {p}" for p in problems]
            if entries:
                library.articles[slug] = {"source": "knowledge_base", "version": article["version"]}
        if not entries and slug in seeds:
            entries, _problems = parse(seeds[slug])
            library.articles[slug] = {"source": "seed", "version": None}
        if not entries:
            library.articles[slug] = {"source": "missing", "version": None}
            continue
        for entry_id, entry in entries.items():
            if entry_id in library.entries:
                library.problems.append(f"{slug}: {entry_id} is also in another article")
                continue
            library.entries[entry_id] = {**entry, "id": entry_id, "article": slug}
    _index(library)
    return library


def _index(library: Library) -> None:
    for entry_id, entry in library.entries.items():
        reference = entry.get("reference")
        if reference and (reference == entry_id or reference not in library.entries):
            library.problems.append(f"{entry_id}.reference names no other exercise")
        for code in entry.get("garmin") or []:
            if library.codes.setdefault(code, entry_id) != entry_id:
                library.problems.append(f"{code} names two exercises")
        names = [entry_id.replace("_", " "), *entry["name"].values(), *(entry.get("aliases") or [])]
        for name in names:
            key = normalize(name)
            if key and library.names.setdefault(key, entry_id) != entry_id:
                library.problems.append(f"the name {name!r} names two exercises")


# --- finding an entry ---------------------------------------------------------------------


def _by_label(library: Library, label: str) -> str | None:
    """The entry whose name or other name the label starts with, the longest first: the
    label ``Kuit tegen de muur: hiel neer`` is the entry named ``kuit tegen de muur``."""
    text = normalize(label)
    for name in sorted(library.names, key=len, reverse=True):
        if text.startswith(name) and (len(text) == len(name) or not text[len(name)].isalnum()):
            return library.names[name]
    return None


def resolve(library: Library, code: str | None = None, label: str | None = None) -> str | None:
    """The entry id of a workout's exercise line: its Garmin code first, else its label."""
    if code and code not in NO_CODE and code in library.codes:
        return library.codes[code]
    return _by_label(library, label) if label else None


def watch_code(library: Library, label: str | None) -> str | None:
    """The Garmin exercise whose name the watch shows for a line without a code (#1066): the
    entry's own code, else the closest one it names; None when the library has neither."""
    entry = library.entries.get(resolve(library, label=label) or "")
    if entry is None:
        return None
    return next(iter(entry.get("garmin") or []), None) or entry.get("garmin_near")


def find(library: Library, query: str) -> str | None:
    """An entry by id, Garmin code, or a name or other name in either language."""
    text = (query or "").strip()
    if not text:
        return None
    if text in library.entries:
        return text
    if text.upper() in library.codes:
        return library.codes[text.upper()]
    return library.names.get(normalize(text)) or _by_label(library, text)


# --- views ---------------------------------------------------------------------------------


def view(
    entry: dict[str, Any],
    lang: str | None = None,
    picture_sets: list[exercise_pictures.PictureSet] | None = None,
) -> dict[str, Any]:
    """One entry for a reader: both languages, or one when ``lang`` is given, with its
    pictures from the first of ``picture_sets`` that has it (an empty list without one)."""
    out: dict[str, Any] = {
        "id": entry["id"],
        "category": entry["category"],
        "article": entry["article"],
        "aliases": list(entry.get("aliases") or []),
        "garmin": list(entry.get("garmin") or []),
        "kb": list(entry.get("kb") or []),
        "loaded": bool(entry.get("loaded")),
        "reference": entry.get("reference"),
        "factor": entry.get("factor"),
        "pictures": exercise_pictures.pictures(picture_sets or [], entry["id"], lang),
    }
    for key in (*TEXT_FIELDS, *LIST_FIELDS):
        out[key] = entry[key][lang] if lang in LANGS else dict(entry[key])
    return out


def index(library: Library) -> list[dict[str, Any]]:
    """The library in short: id, category and name per entry, in the articles' order."""
    return [
        {"id": e["id"], "category": e["category"], "name": dict(e["name"])}
        for e in library.entries.values()
    ]


def portal(engine: Engine | None, lang: str, data_dir: Path | None = None) -> dict[str, Any]:
    """What the portal needs to explain a workout's exercises in the athlete's language:
    the entries with their pictures, the picture set's credit, the Garmin codes and the
    names (longest first, as ``_by_label`` reads them)."""
    library = load(engine)
    lang = lang if lang in LANGS else "en"
    sets = exercise_pictures.shown(data_dir)
    return {
        "entries": {k: view(e, lang, sets) for k, e in library.entries.items()},
        "picture_set": sets[0].public() if sets else None,
        "codes": dict(library.codes),
        "names": sorted(library.names.items(), key=lambda kv: len(kv[0]), reverse=True),
        "no_code": sorted(NO_CODE),
    }


def lookup(engine: Engine | None, query: str, data_dir: Path | None = None) -> dict[str, Any]:
    """One entry for the AI coach (``vibesynergy_exercises``), both languages, with its
    pictures in the active set. Raises ``LookupError`` with the closest names when nothing
    matches."""
    library = load(engine)
    found = find(library, query)
    if found is None:
        text = normalize(query)
        near = sorted({v for k, v in library.names.items() if text and (text in k or k in text)})
        raise LookupError(
            f"no exercise {query!r} in the library"
            + (f"; did you mean {', '.join(near[:5])}?" if near else "")
        )
    entry = library.entries[found]
    sets = exercise_pictures.shown(data_dir)
    return {
        "entry": view(entry, picture_sets=sets),
        "picture_set": sets[0].public() if sets else None,
        "article": {"slug": entry["article"], **library.articles[entry["article"]]},
    }
