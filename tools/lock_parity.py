"""Do the installed dependencies equal the tested set? (#677 S01)

``docs/constraints.txt`` is the export of ``uv.lock`` (runtime dependencies, pinned) that the
wheel carries. Run with the Python of an install (the container image, a ``uv tool`` install)::

    python lock_parity.py docs/constraints.txt

Prints every difference (a version that differs, a pinned package that is missing, a package
that is not in the set) and exits 1 when there is one. A line with an environment marker
(platform, Python version) counts as missing only where its marker applies. Standard library
only: the install it runs in need not have ``packaging``.
"""

from __future__ import annotations

import os
import platform
import re
import sys
from importlib import metadata
from pathlib import Path

# Not part of the tested set: the project itself and the tools of the environment.
IGNORED = {"vibesynergy", "pip", "setuptools", "wheel", "uv", "distribute"}


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


# The marker variables the export uses, with their value here (PEP 508).
_HERE = {
    "implementation_name": sys.implementation.name,
    "os_name": os.name,
    "platform_machine": platform.machine(),
    "platform_python_implementation": platform.python_implementation(),
    "platform_system": platform.system(),
    "python_full_version": platform.python_version(),
    "python_version": ".".join(platform.python_version_tuple()[:2]),
    "sys_platform": sys.platform,
}
_VERSIONS = {"python_full_version", "python_version"}
_TERM = re.compile(r"""(\w+)\s*(==|!=|<=|>=|<|>)\s*(['"])([^'"]*)\3""")


def _numbers(version: str) -> tuple[int, ...]:
    found = [int(n) for n in re.findall(r"\d+", version)[:3]]
    return tuple(found + [0] * (3 - len(found)))


def _term_applies(term: str) -> bool:
    match = _TERM.fullmatch(term.strip())
    if match is None or match[1] not in _HERE:
        raise ValueError(f"cannot read the marker {term!r}")
    name, op, value = match[1], match[2], match[4]
    if name in _VERSIONS:
        here, there = _numbers(_HERE[name]), _numbers(value)
        return {
            "==": here == there,
            "!=": here != there,
            "<": here < there,
            "<=": here <= there,
            ">": here > there,
            ">=": here >= there,
        }[op]
    if op not in ("==", "!="):
        raise ValueError(f"cannot read the marker {term!r}")
    return (_HERE[name] == value) is (op == "==")


def applies(marker: str) -> bool:
    """Whether a marker holds here ("and" binds before "or"; no marker always holds). One this
    cannot read is an error, so a package is never passed over in silence."""
    if not marker:
        return True
    return any(
        all([_term_applies(term) for term in re.split(r"\s+and\s+", part)])
        for part in re.split(r"\s+or\s+", marker)
    )


def pins(text: str) -> dict[str, tuple[str, str]]:
    """name -> (version, marker) for each ``name==version[; marker]`` line."""
    out: dict[str, tuple[str, str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        spec, _, marker = line.partition(";")
        name, sep, version = spec.partition("==")
        if not sep:
            raise ValueError(f"not a pinned line: {raw!r}")
        out[norm(name.split("[")[0].strip())] = (version.strip(), marker.strip())
    return out


def installed() -> dict[str, str]:
    return {norm(d.metadata["Name"]): d.version for d in metadata.distributions()}


def differences(tested: dict[str, tuple[str, str]], have: dict[str, str]) -> list[str]:
    found = []
    for name, (version, marker) in sorted(tested.items()):
        if name not in have:
            if applies(marker):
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
