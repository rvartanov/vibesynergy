"""The vendored front-end bundles match the hashes recorded in vendor/SHA256SUMS.

A bundle that changes without its sum being updated (and the change recorded in
THIRD_PARTY.md) fails here, as does a vendored file with no sum or a sum without a file.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

VENDOR = Path(__file__).resolve().parents[1] / "src/vibesynergy/portal/static/vendor"
UNHASHED = {"SHA256SUMS", "VERSIONS"}


def _recorded() -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in (VENDOR / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            sums[name.strip().removeprefix("*")] = digest
    return sums


def _actual() -> dict[str, str]:
    return {
        p.relative_to(VENDOR).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(VENDOR.rglob("*"))
        if p.is_file() and p.name not in UNHASHED
    }


def test_vendored_bundles_match_recorded_sums() -> None:
    recorded, actual = _recorded(), _actual()
    assert set(recorded) == set(actual), "vendor/SHA256SUMS lists other files than vendor/ holds"
    changed = sorted(n for n in actual if actual[n] != recorded[n])
    assert not changed, f"vendored files changed without updating SHA256SUMS: {changed}"
