"""The runtime content inventory (#687 O05): every file the product reads at run time that is
not Python code (the coach protocol, the workout method, the KB seeds, the coach prompts and
the plan methods).

The inventory is read from ``[tool.hatch.build.targets.wheel.force-include]`` in
``pyproject.toml``, the one list the wheel and the image are built from. Used by
``tests/test_runtime_content.py`` (CI path filters, Dockerfile) and by CI to compare the built
wheel and the image with the repository::

    python tools/runtime_content.py repo            # "<sha256>  <path inside _docs>" lines
    python tools/runtime_content.py wheel FILE.whl  # the same, as the wheel carries them
    python tools/runtime_content.py installed       # the same, from the installed package

The three outputs are equal when nothing is missing, extra or different.
"""

from __future__ import annotations

import hashlib
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "vibesynergy/_docs/"


def force_include(root: Path = ROOT) -> dict[str, str]:
    """Source (repo path) -> destination (inside the wheel), as pyproject.toml lists them."""
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(data["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"])


def inventory(root: Path = ROOT) -> dict[str, str]:
    """Every runtime file: repo path -> path inside the wheel."""
    files: dict[str, str] = {}
    for source, dest in force_include(root).items():
        path = root / source
        if path.is_dir():
            for item in sorted(p for p in path.rglob("*") if p.is_file()):
                files[item.relative_to(root).as_posix()] = (
                    f"{dest}/{item.relative_to(path).as_posix()}"
                )
        elif path.is_file():
            files[source] = dest
        else:
            raise SystemExit(f"force-include source is missing: {source}")
    return files


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def repo_hashes(root: Path = ROOT) -> dict[str, str]:
    return {dest: _digest((root / src).read_bytes()) for src, dest in inventory(root).items()}


def wheel_hashes(wheel: Path) -> dict[str, str]:
    with zipfile.ZipFile(wheel) as z:
        return {n: _digest(z.read(n)) for n in z.namelist() if n.startswith(PREFIX)}


def installed_hashes() -> dict[str, str]:
    import vibesynergy

    base = Path(vibesynergy.__file__).resolve().parent
    return {
        f"vibesynergy/{p.relative_to(base).as_posix()}": _digest(p.read_bytes())
        for p in sorted((base / "_docs").rglob("*"))
        if p.is_file()
    }


def render(hashes: dict[str, str]) -> str:
    return "".join(f"{h}  {n}\n" for n, h in sorted(hashes.items()))


def main(argv: list[str]) -> int:
    if argv[:1] == ["repo"]:
        out = repo_hashes()
    elif argv[:1] == ["wheel"] and len(argv) == 2:
        out = wheel_hashes(Path(argv[1]))
    elif argv[:1] == ["installed"]:
        out = installed_hashes()
    else:
        print(__doc__)
        return 2
    sys.stdout.write(render(out))
    return 0 if out else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
