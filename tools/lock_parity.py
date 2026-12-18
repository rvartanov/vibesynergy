"""Do the installed dependencies equal the tested set? (#677 S01)

``docs/constraints.txt`` is the export of ``uv.lock`` (runtime dependencies, pinned) that the
wheel carries. Run with the Python of an install (the container image, a ``uv tool`` install)::

    python lock_parity.py docs/constraints.txt

Prints every difference (a version that differs, a pinned package that is missing, a package
that is not in the set) and exits 1 when there is one. Standard library only.
"""

from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path

# Not part of the tested set: the project itself and the tools of the environment.
IGNORED = {"vibesynergy", "pip", "setuptools", "wheel", "uv", "distribute"}


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(text: str) -> dict[str, tuple[str, bool]]:
    """name -> (version, has_marker) for each ``name==version[; marker]`` line."""
    out: dict[str, tuple[str, bool]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        spec, _, marker = line.partition(";")
        name, sep, version = spec.partition("==")
        if not sep:
            raise ValueError(f"not a pinned line: {raw!r}")
        out[norm(name.split("[")[0].strip())] = (version.strip(), bool(marker.strip()))
    return out


def installed() -> dict[str, str]:
    return {norm(d.metadata["Name"]): d.version for d in metadata.distributions()}


def differences(tested: dict[str, tuple[str, bool]], have: dict[str, str]) -> list[str]:
    found = []
    for name, (version, marker) in sorted(tested.items()):
        if name not in have:
            if not marker:  # a marked line (platform, Python version) may not apply here
                found.append(f"missing: {name}=={version}")
        elif have[name] != version:
            found.append(f"differs: {name} tested {version}, installed {have[name]}")
    for name in sorted(set(have) - set(tested) - IGNORED):
        found.append(f"not in the tested set: {name}=={have[name]}")
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    found = differences(pins(Path(argv[0]).read_text(encoding="utf-8")), installed())
    for line in found:
        print(line)
    print(f"{len(found)} difference(s) from the tested dependency set")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
