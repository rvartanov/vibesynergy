"""Pictures for the exercise library (#300 part 2), from picture sets shipped with the app.

A picture set is a module: one directory under ``ROOT`` (``src/vibesynergy/exercise_sets``)
named after the set's id, with a manifest ``set.toml`` and the image files next to it.
Adding a set is adding a directory; nothing here names a set. The manifest:

.. code-block:: toml

    id = "example-line"            # the directory's name
    name = "Example line drawings"
    licence = "CC BY-SA 4.0"
    licence_url = "https://creativecommons.org/licenses/by-sa/4.0/"
    credit = "Drawings: Example Author"
    source_url = "https://example.test/sets/line"
    version = "1.0.0"
    style = "Line drawings on a transparent background, start and end position"

    [[exercises.goblet_squat]]      # an exercise id of the library; one or two pictures
    file = "goblet_squat-1.svg"
    alt.nl = "Rechtop staan met het gewicht voor de borst"
    alt.en = "Standing tall with the weight at the chest"
    credit = "Drawing: Another Author"   # optional: this picture's own credit

One setting chooses the set the portal and the AI coach show (portal preference
``exercise_pictures``): a set id, or ``none``; without it, or with a set that is not
installed, the first installed set by id. An exercise the active set has no picture for
takes its pictures from the next installed set that has it, unless
``exercise_pictures_fill`` is switched off; each picture names its own set, credit and
licence. An exercise no set has, or no set at all, simply shows no picture. The portal
serves a file only when an installed set's manifest lists it (``file_path``), from the
app's own origin.

``check_set`` is what a test and ``tools/import_exercise_pictures.py`` hold every set to: the
manifest complete, every id a library exercise, every file listed present, inside the set's
directory, an allowed format within the size limit, and an SVG without script or outside
references.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent / "exercise_sets"
MANIFEST = "set.toml"
PREF = "exercise_pictures"
FILL_PREF = "exercise_pictures_fill"
NONE = "none"
LANGS = ("nl", "en")
FIELDS = ("id", "name", "licence", "licence_url", "credit", "source_url", "version", "style")
FORMATS = {
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
MAX_BYTES = 300_000  # per picture
MAX_PICTURES = 2  # per exercise: one, or a start and an end position
SET_ID = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
FILE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,99}$")
URL = re.compile(r"^https://[^\s\"'<>]+$")
# What an SVG shown as a picture may not hold: script, embedded HTML, event handlers, or a
# reference that leaves the file.
_SVG_UNSAFE = re.compile(
    r"<\s*(script|foreignobject|iframe|object|embed)\b|\son[a-z]+\s*=|(?:xlink:)?href\s*=\s*[\"']\s*(?!#)"
    r"|url\(\s*[\"']?\s*(?!#)|<!entity|@import",
    re.IGNORECASE,
)


@dataclass
class PictureSet:
    """One installed set: its manifest fields and, per exercise id, its pictures."""

    id: str
    info: dict[str, str]
    exercises: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def public(self) -> dict[str, str]:
        """What a reader is told about the set: name, licence, credit and source."""
        return {k: self.info[k] for k in FIELDS}


# --- reading and checking ------------------------------------------------------------------


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_picture(directory: Path, where: str, picture: Any) -> list[str]:
    if not isinstance(picture, dict) or set(picture) - {"file", "alt", "credit"}:
        return [f"{where}: a picture is a table with file, alt and an optional credit"]
    out: list[str] = []
    alt = picture.get("alt")
    if not (isinstance(alt, dict) and all(_text(alt.get(lang)) for lang in LANGS)):
        out.append(f"{where}: alt text needs nl and en")
    if "credit" in picture and not _text(picture["credit"]):
        out.append(f"{where}: credit is empty")
    name = picture.get("file")
    if not isinstance(name, str) or not FILE.match(name) or ".." in name:
        return [*out, f"{where}: file {name!r} is not a plain file name in the set's directory"]
    suffix = Path(name).suffix.lower()
    if suffix not in FORMATS:
        return [*out, f"{where}: {name} is not one of {', '.join(sorted(FORMATS))}"]
    path = directory / name
    if path.is_symlink() or not path.is_file():
        return [*out, f"{where}: {name} is missing"]
    if path.resolve().parent != directory.resolve():
        return [*out, f"{where}: {name} is outside the set's directory"]
    size = path.stat().st_size
    if size > MAX_BYTES:
        out.append(f"{where}: {name} is {size} bytes, more than {MAX_BYTES}")
    if suffix == ".svg":
        text = path.read_text(encoding="utf-8", errors="replace")
        if "<svg" not in text:
            out.append(f"{where}: {name} is not an SVG")
        elif _SVG_UNSAFE.search(text):
            out.append(f"{where}: {name} holds script or an outside reference")
    return out


def read_set(directory: Path, known: set[str] | None = None) -> tuple[PictureSet | None, list[str]]:
    """The set in ``directory`` and what is wrong with it. A set with a problem in its
    manifest fields is not used; a picture with a problem is left out, the others stay.
    ``known`` (the library's exercise ids), when given, also flags an unknown id."""
    label = directory.name
    try:
        data = tomllib.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, [f"{label}: {MANIFEST} does not read: {exc}"]
    problems = [f"{label}: {key} is missing" for key in FIELDS if not _text(data.get(key))]
    problems += [
        f"{label}: {key} is not an exercise-set field"
        for key in data
        if key not in (*FIELDS, "exercises")
    ]
    if _text(data.get("id")) and data["id"] != label:
        problems.append(f"{label}: id {data['id']!r} is not the directory's name")
    if not SET_ID.match(label) or label == NONE:
        problems.append(f"{label}: a set id is lower case letters, digits and -")
    for key in ("licence_url", "source_url"):
        if _text(data.get(key)) and not URL.match(data[key]):
            problems.append(f"{label}: {key} is not an https address")
    exercises = data.get("exercises", {})
    if not isinstance(exercises, dict):
        problems.append(f"{label}: exercises is not a table of exercise ids")
        exercises = {}
    if problems:
        return None, problems
    found: dict[str, list[dict[str, Any]]] = {}
    for entry_id, pictures in exercises.items():
        where = f"{label}: {entry_id}"
        if known is not None and entry_id not in known:
            problems.append(f"{where} is not an exercise in the library")
            continue
        if not isinstance(pictures, list) or not 1 <= len(pictures) <= MAX_PICTURES:
            problems.append(f"{where}: one or {MAX_PICTURES} pictures")
            continue
        wrong = [p for pic in pictures for p in _check_picture(directory, where, pic)]
        if wrong:
            problems += wrong
            continue
        found[entry_id] = [dict(p) for p in pictures]
    info = {k: str(data[k]).strip() for k in FIELDS}
    return PictureSet(id=label, info=info, exercises=found), problems


def check_set(directory: Path, known: set[str]) -> list[str]:
    """Everything wrong with one set: what a test and the importer hold a set to."""
    return read_set(directory, known)[1]


_checked_sets: dict[Path, tuple[tuple, PictureSet | None]] = {}


def _checked(directory: Path) -> PictureSet | None:
    """``read_set``, done again only when a file of the set was added, removed or changed:
    the pages ask for the sets on every request."""
    with os.scandir(directory) as entries:
        files = [(e.name, e.is_symlink(), e.stat(follow_symlinks=False)) for e in entries]
    if any(link for _name, link, _info in files):  # what a link points at can change unseen
        return read_set(directory)[0]
    stamp = tuple(sorted((n, i.st_mtime_ns, i.st_ctime_ns, i.st_size) for n, _link, i in files))
    known = _checked_sets.get(directory)
    if known is None or known[0] != stamp:
        known = (stamp, read_set(directory)[0])
        _checked_sets[directory] = known
    return known[1]


def installed(root: Path | None = None) -> list[PictureSet]:
    """The sets installed under ``root`` (default ``ROOT``), by id; a set whose manifest does
    not hold is left out (``check_set`` says why)."""
    base = ROOT if root is None else root
    if not base.is_dir():
        return []
    sets = []
    for directory in sorted(base.iterdir()):
        if directory.is_dir() and (directory / MANIFEST).is_file():
            found = _checked(directory)
            if found is not None:
                sets.append(found)
    return sets


# --- the active set --------------------------------------------------------------------------


def choice(data_dir: Path | None) -> str | None:
    """The stored choice: a set id, ``none``, or None (no choice: the default)."""
    if data_dir is None:
        return None
    from vibesynergy.portal import prefs

    value = prefs.load(data_dir).get(PREF)
    return value if isinstance(value, str) else None


def active(data_dir: Path | None, sets: list[PictureSet] | None = None) -> PictureSet | None:
    """The set shown: the chosen one when installed, none when ``none`` was chosen, else the
    first installed set."""
    sets = installed() if sets is None else sets
    chosen = choice(data_dir)
    if chosen == NONE:
        return None
    return next((s for s in sets if s.id == chosen), sets[0] if sets else None)


def fills_gaps(data_dir: Path | None) -> bool:
    """Whether an exercise the active set lacks takes its pictures from another installed
    set (portal preference ``exercise_pictures_fill``, on unless switched off)."""
    if data_dir is None:
        return True
    from vibesynergy.portal import prefs

    return prefs.load(data_dir).get(FILL_PREF) is not False


def shown(data_dir: Path | None, sets: list[PictureSet] | None = None) -> list[PictureSet]:
    """The sets pictures come from, in order: the active set, then (when gaps are filled)
    the other installed sets by id. Empty when ``none`` was chosen or nothing is installed."""
    sets = installed() if sets is None else sets
    first = active(data_dir, sets)
    if first is None:
        return []
    rest = [s for s in sets if s.id != first.id] if fills_gaps(data_dir) else []
    return [first, *rest]


def pictures(sets: list[PictureSet], entry_id: str, lang: str | None = None) -> list[dict]:
    """An exercise's pictures from the first of ``sets`` that has it (never a mix within one
    exercise): a portal path (below ``api/``), the alt text (one language, or both), the
    credit and the set with its licence; empty without a picture."""
    chosen = next((s for s in sets if entry_id in s.exercises), None)
    if chosen is None:
        return []
    return [
        {
            "src": f"exercises/pictures/{chosen.id}/{p['file']}",
            "alt": p["alt"][lang] if lang in LANGS else {k: p["alt"][k] for k in LANGS},
            "credit": p.get("credit") or chosen.info["credit"],
            "set": chosen.id,
            "licence": chosen.info["licence"],
            "licence_url": chosen.info["licence_url"],
        }
        for p in chosen.exercises[entry_id]
    ]


def state(data_dir: Path | None) -> dict[str, Any]:
    """The installed sets, the active one and whether gaps are filled, for Settings and the
    AI coach."""
    sets = installed()
    current = active(data_dir, sets)
    return {
        "sets": [s.public() for s in sets],
        "active": current.id if current else None,
        "choice": choice(data_dir),
        "fill": fills_gaps(data_dir),
    }


def file_path(set_id: str, name: str) -> tuple[Path, str] | None:
    """The file and its media type when an installed set's manifest lists it, else None:
    the portal serves nothing else."""
    for found in installed():
        if found.id == set_id and any(
            p["file"] == name for pics in found.exercises.values() for p in pics
        ):
            return ROOT / set_id / name, FORMATS[Path(name).suffix.lower()]
    return None
