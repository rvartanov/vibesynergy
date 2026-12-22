"""A method key is either read by the code or named as not acted on (#386).

The training methods in ``docs/plan-methods`` may carry keys nothing reads yet. Its README
says which; this test keeps that list complete, so a new key cannot be silently ignored.

A key counts as read when the code holds it as a string literal. That is a tripwire, not
proof that the value changes a plan.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "plan-methods"
SRC = ROOT / "src" / "vibesynergy"
NOTES = ("**Optional extra keys** used by some methods", "Read but not acted on by the builder")


def _keys(method: dict[str, Any]) -> set[str]:
    """The keys of the season, its phases, the tests per sport and the add-ons."""
    season = method.get("season", {})
    found = {f"season.{key}" for key in season}
    found |= {f"season.phases.{key}" for phase in season.get("phases", []) for key in phase}
    for table in ("tests", "addons"):
        for entry in method.get(table, {}).values():
            if isinstance(entry, dict):
                found |= {f"{table}.*.{key}" for key in entry}
    return found


def _method_keys() -> set[str]:
    found: set[str] = set()
    for path in sorted(DOCS.glob("method-*.md")):
        for block in re.findall(r"^```toml\n(.*?)^```", path.read_text("utf-8"), re.M | re.S):
            found |= _keys(tomllib.loads(block))
    return found


def _noted() -> str:
    """The README list items that name keys nothing acts on."""
    readme = (DOCS / "README.md").read_text("utf-8")
    items = re.split(r"\n(?=- |\n|#)", readme)
    notes = [item for item in items if item.lstrip("- ").startswith(NOTES)]
    assert len(notes) == len(NOTES), "a note on unread keys is gone from the README"
    return "\n".join(notes)


def test_every_unread_method_key_is_named_in_the_readme() -> None:
    code = "\n".join(path.read_text("utf-8") for path in sorted(SRC.rglob("*.py")))
    keys = _method_keys()
    assert keys, "no method keys found"
    noted = _noted()
    missing = []
    for key in sorted(keys):
        name = key.rsplit(".", 1)[1]
        if re.search(rf"""["']{re.escape(name)}["']""", code):
            continue
        # The README writes season.extend, tests.*.needs, or `a`/`b` after one prefix.
        if not re.search(rf"[.`/]{re.escape(name)}[`/]", noted):
            missing.append(key)
    assert not missing, f"nothing reads these method keys and the README omits them: {missing}"
