"""About this version: what is running, since when, and the last deploy.

Read-only. The commit comes from the git checkout the package runs from (server runs an
editable install of the service checkout). The last deploy comes from ``deploy.json`` in
the data directory when the deploy script writes one; without it that part is empty.
Only ``updates`` reaches the network, at most hourly and read-only: a ``git fetch`` of ``main``
in a checkout, or for an installed copy ``vibesynergy.updater.check`` (``git ls-remote``).
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import Any

from vibesynergy.core.timeutil import utc_now

REPO_URL = "https://github.com/rvartanov/vibesynergy"
STARTED_AT = utc_now()  # the moment this process imported the module, close to service start
_ROOT = Path(__file__).resolve().parents[3]  # src/vibesynergy/query → repository root


def _git(*args: str) -> str | None:
    """What git says; None when it says nothing or the command fails."""
    return _run_git(*args) or None


def _run_git(*args: str) -> str | None:
    """As ``_git``, with "" for a command that succeeds without saying anything."""
    try:
        out = subprocess.run(
            ["git", "-C", str(_ROOT), *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def schema_revision(engine: Any) -> str | None:
    """The migration revision of the database this process reads; None when it cannot be
    read. Only the revision id, never content."""
    from vibesynergy.store import db

    try:
        return db.current_revision(engine)
    except Exception:
        return None


@lru_cache(maxsize=1)
def build() -> dict[str, Any]:
    """The version (``vibesynergy.releases``) and the commit this process runs. Cached: it
    cannot change while the process runs (a deploy restarts the service)."""
    from vibesynergy import releases

    try:
        package = metadata.version("vibesynergy")
    except metadata.PackageNotFoundError:
        package = None
    commit = _git("rev-parse", "HEAD")
    if commit is None:
        from vibesynergy import updater

        commit = updater.installed()["commit"]  # an installed copy: the commit it was built from
    committed = _git("log", "-1", "--format=%cI", "HEAD")
    subject = _git("log", "-1", "--format=%s", "HEAD")
    if subject and subject.startswith("Merge pull request"):
        # GitHub's merge commit: the PR title is the first line of the body.
        body = _git("log", "-1", "--format=%b", "HEAD")
        number = subject.split()[3] if len(subject.split()) > 3 else ""
        if body:
            subject = f"{body.splitlines()[0]} ({number})" if number else body.splitlines()[0]
    dirty = _git("status", "--porcelain", "--untracked-files=no")
    return {
        "version": releases.VERSION,  # the number people see (#140)
        "package": package,  # the PEP 440 version of pyproject.toml
        "commit": commit,
        "commit_short": commit[:7] if commit else None,
        "commit_date": committed,
        "commit_subject": subject,
        "commit_url": f"{REPO_URL}/commit/{commit}" if commit else None,
        "local_changes": bool(dirty),
    }


_UPDATES: dict[str, Any] = {"at": 0.0, "value": None, "failed_at": None, "running": None}
_UPDATES_LOCK = threading.Lock()  # guards _UPDATES only; never held during a check
UPDATES_SECONDS = 3600
NO_ANSWER_SECONDS = 600  # GitHub did not answer: not asked again on its own for this long
FRESH_SECONDS = 20  # "Check for updates" asks GitHub again, but not more often than this
CHECK_WAIT_SECONDS = 60  # the longest a caller waits for a check another one started


def _due(now: float) -> bool:
    """Whether GitHub is to be asked again; call with the lock held."""
    if _UPDATES["value"] is not None and now - _UPDATES["at"] < UPDATES_SECONDS:
        return False
    failed_at = _UPDATES["failed_at"]
    return failed_at is None or now - failed_at >= NO_ANSWER_SECONDS


def _ask() -> dict[str, Any] | None:
    """The check itself, over the network; None when GitHub does not answer."""
    from vibesynergy import updater

    if updater.installed()["kind"] != "checkout":
        return updater.check()
    if _run_git("fetch", "-q", "origin", "main") is None:
        return None  # what origin/main was at the last fetch says nothing about now
    log = _git("log", "--merges", "--format=%b", "HEAD..origin/main") or ""
    titles = [line for line in log.splitlines() if line.strip()]
    commits = _git("rev-list", "--count", "HEAD..origin/main")
    return {
        "behind": int(commits) if commits and commits.isdigit() else 0,
        "titles": titles[:20],
        "checked_at": utc_now().isoformat(),
    }


def updates(now: float | None = None, *, fresh: bool = False) -> dict[str, Any] | None:
    """How far ``main`` on GitHub is ahead of what runs: count and the PR titles. Cached for
    an hour; ``fresh`` (the Check for updates button) asks again. When GitHub can't be
    reached the last known answer stays, and only ``fresh`` asks again within ten minutes.
    Waits for the check; a page uses ``known_updates``."""
    now = time.monotonic() if now is None else now
    done = threading.Event()
    with _UPDATES_LOCK:
        value = _UPDATES["value"]
        if fresh:
            if value is not None and now - _UPDATES["at"] < FRESH_SECONDS:
                return value
        elif not _due(now):
            return value
        running = _UPDATES["running"]
        if running is None:
            _UPDATES["running"] = done
    if running is not None:
        running.wait(CHECK_WAIT_SECONDS)
        return _UPDATES["value"]
    value = None
    try:
        value = _ask()
    finally:
        with _UPDATES_LOCK:
            if value is None:
                _UPDATES.update(failed_at=now, running=None)
            else:
                _UPDATES.update(at=now, value=value, failed_at=None, running=None)
        done.set()
    return _UPDATES["value"]


def _in_background(check: Callable[[], object]) -> None:
    threading.Thread(target=check, name="update-check", daemon=True).start()


def known_updates(now: float | None = None) -> dict[str, Any] | None:
    """The last known answer, at once; when a check is due it runs in the background and the
    next page has its answer."""
    now = time.monotonic() if now is None else now
    with _UPDATES_LOCK:
        value = _UPDATES["value"]
        start = _UPDATES["running"] is None and _due(now)
    if start:
        _in_background(updates)
    return value


def last_deploy(data_dir: Path) -> dict[str, Any] | None:
    """The deploy script's record, if it left one: ``{"at", "commit", "result", ...}``."""
    path = data_dir / "deploy.json"
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    keep = ("at", "commit", "result", "migrated", "backup", "health", "states", "problem")
    return {key: record.get(key) for key in keep if key in record}


# "Update now" on a server run from a git checkout starts this user unit (the one the
# switched-off autodeploy timer starts); it runs vibesynergy-deploy outside this process, so
# it survives the restart. A ``uv tool`` install uses ``updater.UNIT`` instead.
UPDATE_UNIT = "vibesynergy-autodeploy.service"


def _systemctl(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ["systemctl", "--user", *args], capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout


def update_unit(data_dir: Path | None = None) -> dict[str, Any] | None:
    """The update unit's state, or None when this server has none."""
    from vibesynergy import updater

    if updater.installed()["kind"] == "tool":
        state = updater.unit_state()
        if state is None:
            return None
        last = last_deploy(data_dir) if data_dir else None
        result = None if not last else "success" if last.get("result") == "ok" else "failed"
        return {**state, "result": None if state["running"] else result, "finished": None}
    out = _systemctl(
        "show", UPDATE_UNIT, "-p", "LoadState,ActiveState,Result,ExecMainExitTimestamp"
    )
    if not out:
        return None
    props = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    if props.get("LoadState") != "loaded":
        return None
    return {
        "unit": UPDATE_UNIT,
        "running": props.get("ActiveState") in ("activating", "active", "reloading"),
        "result": props.get("Result") or None,
        "finished": props.get("ExecMainExitTimestamp") or None,
    }


def last_update_log(data_dir: Path, lines: int = 12) -> dict[str, Any] | None:
    """The newest autodeploy log: when, and its last lines (the backup and the health)."""
    reports = data_dir / "reports"
    logs = sorted(
        [*reports.glob("autodeploy-*.log"), *reports.glob("update-*.log")],
        key=lambda p: p.stat().st_mtime,
    )
    if not logs:
        return None
    try:
        text = logs[-1].read_text(errors="replace")
    except OSError:
        return None
    return {"file": logs[-1].name, "tail": text.splitlines()[-lines:]}


def start_update(rt) -> dict[str, Any]:
    """Start the update unit. Refused without one, while it runs, while a job or an AI coach
    turn runs, or when there is nothing new."""
    from vibesynergy import updater

    kind = updater.installed()["kind"]
    unit = update_unit(rt.settings.data_dir)
    if unit is None:
        raise ValueError(updater.how(kind) or "This server can't update itself from here.")
    if unit["running"]:
        raise ValueError("An update is already running.")
    from vibesynergy.sync.worker import blocking_job

    if blocking_job(rt.jobs):
        raise ValueError("A job is running; try again when it has finished.")
    from vibesynergy.coach_runner import restart

    if restart.busy(rt.engine):  # a restart would cut its turn off (#422)
        raise ValueError("The AI coach is working on an answer; try again when it has finished.")
    news = updates()
    if news is not None and not news["behind"]:
        raise ValueError("Already up to date.")
    if kind == "tool":
        updater.start()
        return {"started": updater.UNIT, "behind": news["behind"] if news else None}
    if _systemctl("start", "--no-block", UPDATE_UNIT) is None:
        raise ValueError("The update could not be started.")
    return {"started": UPDATE_UNIT, "behind": news["behind"] if news else None}


def about(rt, *, fresh: bool = False) -> dict[str, Any]:
    """Everything the footer and Settings → System → About this version show. ``fresh``
    checks GitHub for updates now and waits for it; without it the answer never waits."""
    from vibesynergy import updater
    from vibesynergy.portal.auth_gate import auth_required
    from vibesynergy.query import auth
    from vibesynergy.store import db

    started = STARTED_AT.astimezone(UTC)
    news = updates(fresh=True) if fresh else known_updates()
    unit = update_unit(rt.settings.data_dir)
    return {
        **build(),
        "started_at": started.isoformat(),
        "uptime_s": int((datetime.now(UTC) - started).total_seconds()),
        "schema": db.current_revision(rt.engine),
        "schema_head": db.head_revision(),
        "deploy": last_deploy(rt.settings.data_dir),
        "repo_url": REPO_URL,
        "updates": news,
        # Asked just now, by the button, and GitHub did not answer: "updates" is what was known.
        "no_answer": fresh and _UPDATES["failed_at"] is not None,
        "update": unit,
        # With the portal login on, the session is the check; without it, the account's
        # password, or the coach passphrase while there is no account (#298).
        "confirm": "none"
        if auth_required(rt.settings)
        else auth.confirm_method(rt.engine, login_on=False),
        "update_hint": updater.how(updater.installed()["kind"])
        if news and news.get("behind") and unit is None
        else None,
        "update_log": last_update_log(rt.settings.data_dir),
    }
