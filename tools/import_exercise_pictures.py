"""Turn an already-downloaded picture set into an exercise picture set module (#300).

    uv run python tools/import_exercise_pictures.py --source ~/Downloads/some-set \\
        --mapping mapping.toml [--root src/vibesynergy/exercise_sets] [--replace] \\
        [--svg-fill "#172b35"]

``--source`` is a local directory holding the downloaded pictures; this script never
downloads anything. ``--mapping`` is a TOML file with the set's manifest fields and, per
library exercise id, one or two pictures by their path inside ``--source``:

.. code-block:: toml

    id = "example-line"
    name = "Example line drawings"
    licence = "CC BY-SA 4.0"
    licence_url = "https://creativecommons.org/licenses/by-sa/4.0/"
    credit = "Drawings: Example Author"
    source_url = "https://example.test/sets/line"
    version = "1.0.0"
    style = "Line drawings, start and end position"

    [[exercises.goblet_squat]]
    source = "goblet-squat/frame-1.svg"
    alt.nl = "Rechtop staan met het gewicht voor de borst"
    alt.en = "Standing tall with the weight at the chest"
    credit = "Drawing: Another Author"   # optional

The pictures are copied as ``<exercise id>-<n>.<ext>`` into ``<root>/<id>/`` with a
``set.toml``, and the result is held to the same check as every installed set
(``exercise_pictures.check_set``). Nothing is written when a check fails. ``--svg-fill``
recolours single-colour SVG drawings (every fill but ``none``), for a set drawn light for a
dark background; say so in the credit, as a licence that asks to note changes requires.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

from vibesynergy.query import exercise_library, exercise_pictures

COLOUR = re.compile(r"^#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?$")
_FILL = re.compile(r"""(\bfill\s*[=:]\s*["']?)(?!none\b)(#[0-9a-fA-F]{3,8}\b|[a-zA-Z]+\b)""")


def recolour(svg: str, colour: str) -> str:
    """Every fill of an SVG in ``colour``, except ``none``."""
    return _FILL.sub(lambda m: m.group(1) + colour, svg)


def _string(value: str) -> str:
    # A JSON string is a valid TOML basic string.
    return json.dumps(value, ensure_ascii=False)


def build(source: Path, mapping: dict, target: Path, svg_fill: str | None = None) -> list[str]:
    """Copy the mapped pictures from ``source`` into ``target`` (an empty directory) and
    write its manifest; what went wrong, if anything."""
    problems = [
        f"mapping: {key} is missing"
        for key in exercise_pictures.FIELDS
        if not isinstance(mapping.get(key), str) or not mapping[key].strip()
    ]
    exercises = mapping.get("exercises")
    if not isinstance(exercises, dict) or not exercises:
        problems.append("mapping: no [[exercises.<id>]] pictures")
    if problems:
        return problems
    assert isinstance(exercises, dict)
    lines = [f"{key} = {_string(mapping[key].strip())}" for key in exercise_pictures.FIELDS]
    base = source.resolve()
    for entry_id, pictures in exercises.items():
        if not isinstance(pictures, list):
            problems.append(f"{entry_id}: a list of pictures ([[exercises.{entry_id}]])")
            continue
        for n, picture in enumerate(pictures, start=1):
            where = f"{entry_id} picture {n}"
            raw = picture.get("source") if isinstance(picture, dict) else None
            if not isinstance(raw, str) or "://" in raw:
                problems.append(f"{where}: source is a path inside --source")
                continue
            path = (base / raw).resolve()
            if not path.is_relative_to(base) or not path.is_file():
                problems.append(f"{where}: {raw} is not a file inside --source")
                continue
            name = f"{entry_id}-{n}{path.suffix.lower()}"
            if svg_fill and path.suffix.lower() == ".svg":
                text = path.read_text(encoding="utf-8", errors="replace")
                (target / name).write_text(recolour(text, svg_fill), encoding="utf-8")
            else:
                shutil.copyfile(path, target / name)
            alt = picture.get("alt") or {}
            lines += ["", f"[[exercises.{entry_id}]]", f"file = {_string(name)}"]
            for lang in exercise_pictures.LANGS:
                lines.append(f"alt.{lang} = {_string(str(alt.get(lang) or ''))}")
            if picture.get("credit"):
                lines.append(f"credit = {_string(str(picture['credit']))}")
    if problems:
        return problems
    (target / exercise_pictures.MANIFEST).write_text("\n".join(lines) + "\n", encoding="utf-8")
    known = set(exercise_library.load(None).entries)
    return exercise_pictures.check_set(target, known)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", type=Path, required=True, help="the downloaded set")
    parser.add_argument("--mapping", type=Path, required=True, help="the mapping TOML file")
    parser.add_argument("--root", type=Path, default=exercise_pictures.ROOT)
    parser.add_argument("--replace", action="store_true", help="replace an installed set")
    parser.add_argument("--svg-fill", help="recolour SVG drawings, e.g. #172b35")
    args = parser.parse_args(argv)
    if args.svg_fill and not COLOUR.match(args.svg_fill):
        print("--svg-fill is a colour such as #172b35", file=sys.stderr)
        return 2
    if not args.source.is_dir():
        print(f"--source {args.source} is not a directory", file=sys.stderr)
        return 2
    try:
        mapping = tomllib.loads(args.mapping.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        print(f"--mapping does not read: {exc}", file=sys.stderr)
        return 2
    set_id = str(mapping.get("id") or "")
    if not exercise_pictures.SET_ID.match(set_id) or set_id == exercise_pictures.NONE:
        print("mapping: id is lower case letters, digits and -", file=sys.stderr)
        return 2
    final = args.root / set_id
    if final.exists() and not args.replace:
        print(f"{final} exists; --replace replaces it", file=sys.stderr)
        return 2
    args.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.root, prefix=".import-") as work:
        target = Path(work) / set_id
        target.mkdir()
        problems = build(args.source, mapping, target, args.svg_fill)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        if final.exists():
            # The set's LICENSE note is written by hand; a replaced set keeps it.
            if (final / "LICENSE").is_file():
                shutil.copyfile(final / "LICENSE", target / "LICENSE")
            shutil.rmtree(final)
        target.rename(final)
    count = len(mapping["exercises"])
    print(f"{set_id}: {count} exercises in {final}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
