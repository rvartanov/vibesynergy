"""Making a release: the maintainer's ``vibesynergy release`` (#140), never part of a server update.

In a fresh shallow clone of ``main``:

1. ``main`` already carries a tag ``v<version>`` (an earlier release run failed after
   pushing, say): no new number.
2. Otherwise the next number (``releases.next_version``) with today's date and every item no
   release has yet goes on top of ``RELEASES`` in ``releases.py``, ``## Unreleased`` in
   CHANGELOG.md gets the version and date as its heading, the lines of the files in
   ``changelog.d/`` go under it and those files go, and that is one commit on ``main``
   with the tag ``v<version>``, pushed together.

At most one release a day (#205): when the newest release already has today's date, nothing
is made and what is merged waits for the next day's release (``urgent`` makes one anyway, for
an urgent fix). Several pull requests merged since the last release therefore make one
release. It needs the right to push to the repository.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

RELEASES_PY = "src/vibesynergy/releases.py"
CHANGELOG = "CHANGELOG.md"
WAITING = "changelog.d"  # one file per pull request, so they do not conflict in CHANGELOG.md
AUTHOR = ("-c", "user.name=VibeSynergy", "-c", "user.email=info@vibesynergy.nl")

Git = Callable[[list[str], Path | None], subprocess.CompletedProcess[str]]


def _git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=120, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(["git", *args], 1, "", str(exc))


def _failure(operation: str, stderr: str) -> str:
    """Keep git's URLs, credentials and temporary paths out of public logs."""
    detail = stderr.lower()
    if any(word in detail for word in ("protected branch", "gh006", "gh013", "repository rule")):
        reason = "branch protection rejected the push; a pull request is required"
    elif "permission denied" in detail or "403" in detail or "authentication failed" in detail:
        reason = "Permission denied; check repository push rights and credentials"
    elif "rejected" in detail or "fetch first" in detail:
        reason = "push rejected; main may have moved or branch protection requires a pull request"
    else:
        reason = "check repository access and git configuration"
    return f"git {operation} failed: {reason}"


def load(path: Path) -> ModuleType:
    """The releases module of a checkout, without importing the rest of VibeSynergy."""
    spec = importlib.util.spec_from_file_location("_vibesynergy_releases_main", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load the repository releases module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while it loads
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def _tag_at(url: str, head: str, git: Git) -> str | None:
    """The version tagged on ``head``, if any."""
    out = git(["ls-remote", "--tags", url, "v*"], None)
    if out.returncode != 0:
        raise RuntimeError(_failure("ls-remote --tags", out.stderr))
    for line in out.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if sha == head and ref.startswith("refs/tags/v"):
            return ref.removeprefix("refs/tags/v").removesuffix("^{}")
    return None


def waiting_files(repo: Path) -> list[Path]:
    """The files in ``changelog.d/`` with lines for the next release, by their number."""

    def order(path: Path) -> tuple[int, str]:
        number = path.name.partition("-")[0]
        return (int(number) if number.isdecimal() else sys.maxsize, path.name)

    files = (p for p in (repo / WAITING).glob("*.md") if p.name != "README.md")
    return sorted(files, key=order)


def _attempt(url: str, today: date, git: Git, work: Path, urgent: bool) -> dict[str, Any]:
    repo = work / "main"
    out = git(["clone", "--quiet", "--depth", "1", "--branch", "main", url, str(repo)], None)
    if out.returncode != 0:
        raise RuntimeError(_failure("clone", out.stderr))
    head = git(["rev-parse", "HEAD"], repo).stdout.strip()
    module = load(repo / RELEASES_PY)
    tagged = _tag_at(url, head, git)
    if tagged:
        release = module.RELEASES[0]
        return {
            "from": module.VERSION,
            "version": tagged,
            "new": False,
            "items": _texts(module, release),
        }
    if module.RELEASES and module.RELEASES[0].day == today and not urgent:
        raise _AlreadyToday(module.RELEASES[0].version)
    version = module.next_version(module.VERSION)
    ids = [item.id for item in module.unreleased()]
    source = repo / RELEASES_PY
    source.write_text(module.stamp_source(source.read_text(), version, today, ids))
    changelog = repo / CHANGELOG
    waiting = waiting_files(repo)
    texts = [path.read_text() for path in waiting]
    changelog.write_text(module.stamp_changelog(changelog.read_text(), version, today, texts))
    for path in waiting:
        path.unlink()
    gone = [str(path.relative_to(repo)) for path in waiting]
    for name, args in (
        ("add", ["add", RELEASES_PY, CHANGELOG, *gone]),
        ("commit", [*AUTHOR, "commit", "--quiet", "-m", f"Release {version}"]),
        ("tag", [*AUTHOR, "tag", "-a", f"v{version}", "-m", f"VibeSynergy {version}"]),
    ):
        out = git(args, repo)
        if out.returncode != 0:
            raise RuntimeError(_failure(name, out.stderr))
    out = git(["push", "--atomic", "origin", "HEAD:refs/heads/main", f"refs/tags/v{version}"], repo)
    if out.returncode != 0:
        detail = _failure("push", out.stderr)
        if "rejected" in out.stderr or "fetch first" in out.stderr:
            raise _Rejected(detail)
        raise RuntimeError(detail)
    by_id = {item.id: item for item in module.ITEMS}
    return {
        "from": module.VERSION,
        "version": version,
        "new": True,
        "items": [by_id[i].text for i in ids],
    }


class _AlreadyToday(RuntimeError):
    """Today has its release already: this update waits for the next one."""


class _Rejected(RuntimeError):
    """``main`` moved while the release was made: try once more on the new ``main``."""


def _texts(module: ModuleType, release: Any) -> list[str]:
    by_id = {item.id: item for item in module.ITEMS}
    return [by_id[i].text for i in release.items if i in by_id]


def cut(
    url: str,
    *,
    today: date,
    say: Callable[[str], None] = print,
    git: Git = _git,
    urgent: bool = False,
) -> dict[str, Any] | None:
    """Make the release for what ``main`` has now. Returns ``{"from", "to", "new", "items"}``,
    or None on failure. An existing release (including today's) is a successful no-op."""
    for attempt in (1, 2):
        work = Path(tempfile.mkdtemp(prefix="vibesynergy-release-"))
        try:
            made = _attempt(url, today, git, work, urgent)
        except _AlreadyToday as exc:
            say(
                f"No new version number: {exc} is today's release. These changes go into the "
                "next one (vibesynergy release --urgent makes one now, for an urgent fix)."
            )
            return {"from": str(exc), "to": str(exc), "new": False, "items": []}
        except _Rejected as exc:
            if attempt == 2:
                say(f"No new version number: {exc}")
                return None
            continue
        except (OSError, ValueError):
            say("No new version number: could not read or stamp the release files.")
            return None
        except RuntimeError as exc:
            say(f"No new version number: {exc}")
            return None
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return {"to": made["version"], **made}
    return None
