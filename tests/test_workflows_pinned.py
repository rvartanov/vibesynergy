"""Every third-party GitHub Action is pinned to a full commit SHA."""

import re
from pathlib import Path

GITHUB = Path(__file__).resolve().parent.parent / ".github"
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)", re.MULTILINE)
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def _files() -> list[Path]:
    return sorted([*GITHUB.rglob("*.yml"), *GITHUB.rglob("*.yaml")])


def test_third_party_actions_use_full_commit_sha():
    unpinned = []
    for path in _files():
        for ref in USES.findall(path.read_text(encoding="utf-8")):
            ref = ref.strip("\"'")
            if ref.startswith("./"):
                continue
            if not PINNED.match(ref):
                unpinned.append(f"{path.relative_to(GITHUB.parent)}: {ref}")
    assert not unpinned, "pin these to a 40-character commit SHA:\n" + "\n".join(unpinned)
