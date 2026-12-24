"""``vibesynergy support bundle``: one zip for a bug report (#677 S04).

No free text from the config, the database or a log goes in. A redaction pattern cannot
recognise a name or a health value, so each value here is either made by this code or copied
because it has a known safe shape; the rest is left out. Only reads: nothing is created or
migrated, so it works on a half-broken install.
"""

from __future__ import annotations

import io
import json
import os
import platform
import re
import sqlite3
import subprocess
import tomllib
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from vibesynergy import updater
from vibesynergy.core.config import (
    PUBLICATION_TARGETS,
    ConfigError,
    Settings,
    load_settings,
)
from vibesynergy.core.timeutil import utc_now

UNREADABLE = "unreadable"
SET = "set"  # a configured value that is not shown
MAX_LOG_LINES = 5000
UPDATE_LOGS = 3

_NAME = re.compile(r"[a-z][a-z0-9_.]{0,39}")  # a source, dataset or job name from the database
_VERSION = re.compile(r"\d+(?:\.\d+)*(?:-[a-z]+(?:\.\d+)*)?")
_HEX = re.compile(r"[0-9a-f]{7,64}")
_STAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:\+00:00|Z)?")
_ERROR_CLASS = re.compile(r"\b[A-Z][A-Za-z]{0,60}(?:Error|Exception)\b")
# Settings whose value says how the install behaves and nothing about who uses it.
_SHOWN_CHOICES = {
    "user.units": ("metric", "imperial"),
    "user.temperature": ("c", "f"),
    "user.wind": ("kmh", "ms", "kn", "bft"),
}
# The setting names this code knows, per section and at any depth in it. A name outside the
# list is counted and not shown, however it is spelled: a key someone made up can be a
# person or a host. A name missing here only makes the bundle say less.
_KNOWN_KEYS: dict[str, frozenset[str]] = {
    "user": frozenset(
        {"timezone", "units", "temperature", "wind", "sex", "max_hr", "resting_hr", "birth_date"}
    ),
    "paths": frozenset({"data_dir"}),
    "sources": frozenset(
        {
            "enabled",
            "client_id",
            "client_secret",
            "username",
            "calendars",
            "garmin_target_calendar",
            "mirror_enabled",
            "copying",
            "extra_datasets",
        }
    ),
    "server": frozenset(
        {
            "public_url",
            "canonical_url",
            "aliases",
            "redirect_aliases",
            "share_links",
            "media_upload_quota_mb",
            "port",
            "trusted_proxies",
            "mcp_secret_url",
        }
    ),
    "schedule": frozenset(
        {"morning", "evening", "http_timeout_seconds", "sync_job_timeout_minutes"}
    ),
    "portal": frozenset(
        {
            "enabled",
            "hosts",
            "port",
            "auth",
            "passkey_rp_id",
            "tiles",
            "tile_cache",
            "tile_max_age_days",
            "legacy_ai",
        }
    ),
    "best_source": frozenset(),
    "mail": frozenset(
        {"enabled", "from", "username", "smtp_host", "smtp_port", "smtp_security", "smtp_password"}
    ),
    "alerts": frozenset({"enabled", "email_to", "advice", "plan_conflict_repeats"}),
    "dropfolder": frozenset({"enabled", "dir"}),
    "publication": frozenset(
        {
            "targets",
            "language",
            "auto_publish",
            "auto_publish_since",
            "auto_name_since",
            "quote_providers",
            "quote_sources",
            "quote_themes",
            "garmin_mirror_enabled",
            "icu_description_enabled",
        }
    ),
    "calendar": frozenset({"lookahead_months"}),
    "bugs": frozenset({"repo"}),
    "coach_runner": frozenset(
        {
            "enabled",
            "effort",
            "prompts_dir",
            "recent_words_days",
            "replan",
            "replan_batch",
            "replans_per_day",
            "insight_batch",
            "insight_rewrites_per_day",
            "monthly_cap_usd",
            "chat_max_rounds",
            "chat_tool_result_chars",
            "signin",
        }
    ),
    "knowledge": frozenset({"private_markers"}),
}
_SOURCE_IDS = frozenset(
    {
        "caldav",
        "demo",
        "files",
        "garmin",
        "garmin_export",
        "garmin_personal",
        "intervals_icu",
        "runsynergy",
        "strava",
        "strava_export",
        "withings",
    }
)
# The fixed start of every note ``updater.run`` writes; what follows it can quote command
# output, paths or database values, so only the phrase and exception class names are kept.
UPDATE_PHRASES = (
    "Installing the tested dependency versions",
    "Installing",
    "Database backed up to",
    "Database up to date",
    "The database is back as it was before the update",
    "This version carries no tested dependency set",
    "The kept dependency set did not install",
    "The kept dependency versions are used",
    "The previous version could not be put back by itself",
    "Putting the previous version back failed",
    "The previous version",
    "Update incomplete",
    "Update failed",
    "Rolled back to",
    "Not rolled back",
)


def _shaped(value: Any, pattern: re.Pattern[str]) -> str | None:
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _error_classes(text: Any) -> list[str]:
    return sorted(set(_ERROR_CLASS.findall(str(text or ""))))


# --- version ---------------------------------------------------------------------------------


def version_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
    }
    try:
        evidence = updater.release_evidence()
        info.update(evidence)
        info["install"] = updater.installed()["kind"]
        info["package_list"] = list(updater.package_set())
    except Exception as exc:  # the bundle is for broken installs: say what failed, go on
        info["error"] = type(exc).__name__
    return info


# --- configuration ---------------------------------------------------------------------------


def _config_value(path: str, value: Any, known: frozenset[str]) -> Any:
    if isinstance(value, dict):
        return _config_table(path, value, known, known)
    if isinstance(value, bool):
        return value
    if path in _SHOWN_CHOICES and value in _SHOWN_CHOICES[path]:
        return value
    if path == "publication.targets" and isinstance(value, list):
        return [v for v in value if isinstance(v, str) and v in PUBLICATION_TARGETS]
    return SET


def _config_table(
    path: str, table: dict[str, Any], shown: frozenset[str], known: frozenset[str]
) -> dict[str, Any]:
    """``shown`` are the names this table may show, ``known`` those of the tables inside it."""
    out: dict[str, Any] = {}
    other = 0
    for key, value in table.items():
        if key in shown:
            out[key] = _config_value(f"{path}.{key}", value, known)
        else:
            other += 1  # a name someone made up can say who they are
    if other:
        out["(other keys)"] = other
    return out


def config_info(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"file": "missing"}
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, ValueError) as exc:  # the message would quote the file
        return {"file": UNREADABLE, "error": type(exc).__name__}
    return {
        name: _config_table(name, raw[name], _SOURCE_IDS if name == "sources" else known, known)
        for name, known in _KNOWN_KEYS.items()
        if isinstance(raw.get(name), dict)
    }


# --- health ----------------------------------------------------------------------------------


def _database(settings: Settings) -> dict[str, Any]:
    if not settings.db_path.is_file():
        return {"present": False}
    out: dict[str, Any] = {"present": True}
    try:
        from vibesynergy.store import db

        out["expected_revision"] = db.head_revision()
    except Exception as exc:
        out["expected_revision"] = type(exc).__name__
    try:
        conn = sqlite3.connect(f"{settings.db_path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return {**out, "error": type(exc).__name__}
    # Each question on its own: an old or damaged schema answers some and not others.
    try:
        for key, ask in (
            ("revision", _revision),
            ("quick_check", _quick_check),
            ("datasets", _datasets),
            ("jobs", _jobs),
        ):
            try:
                out[key] = ask(conn)
            except sqlite3.Error as exc:
                out[key] = type(exc).__name__
    finally:
        conn.close()
    return out


def _revision(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    return [r[0] for r in rows if _shaped(r[0], re.compile(r"[A-Za-z0-9_]{1,40}"))]


def _quick_check(conn: sqlite3.Connection) -> str:
    return "ok" if conn.execute("PRAGMA quick_check").fetchone()[0] == "ok" else "failed"


def _datasets(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT source, dataset, last_success_at, last_error FROM dataset_state "
        "ORDER BY source, dataset"
    ).fetchall()
    return [
        {
            "source": _shaped(source, _NAME),
            "dataset": _shaped(dataset, _NAME),
            "last_success_at": _shaped(success, _STAMP),
            "failing": bool(error),
            "error_class": _error_classes(error),
        }
        for source, dataset, success, error in rows
    ]


def _jobs(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT kind, status, COUNT(*) FROM job GROUP BY kind, status ORDER BY kind, status"
    ).fetchall()
    return [
        {"kind": _shaped(kind, _NAME), "status": _shaped(status, _NAME), "count": count}
        for kind, status, count in rows
    ]


def _secrets_key(settings: Settings) -> str:
    """Whether the key opens a stored credential. Never the key, its place or a document."""
    from vibesynergy.core.secrets import key_source

    if not any(settings.secrets_dir.glob("*/*.enc")):
        return "nothing stored"
    try:
        key_source(settings.secrets_dir, verify=True)
    except Exception as exc:
        return type(exc).__name__  # the message names paths
    return "ok"


def health_info(config_path: Path) -> dict[str, Any]:
    try:
        settings = load_settings(config_path)
    except (ConfigError, OSError, ValueError, TypeError, AttributeError) as exc:
        return {"config": type(exc).__name__}
    out: dict[str, Any] = {
        "config": "ok",
        "database": _database(settings),
        "secrets_key": _secrets_key(settings),
        "public_url_set": bool(settings.public_url),
    }
    try:
        from vibesynergy.core import public_address

        out["public_address_warnings"] = len(public_address.problems(settings))
    except Exception as exc:
        out["public_address_warnings"] = type(exc).__name__
    return out


# --- updates ---------------------------------------------------------------------------------


def _release(value: Any) -> dict[str, Any]:
    value = value if isinstance(value, dict) else {}
    return {
        "version": _shaped(value.get("version"), _VERSION),
        "commit": _shaped(value.get("commit"), _HEX),
        "packages_digest": _shaped(value.get("packages_digest"), _HEX),
    }


def _history_line(line: str) -> dict[str, Any] | None:
    try:
        row = json.loads(line)
    except ValueError:
        return None
    if not isinstance(row, dict):
        return None
    previous = {k.removeprefix("previous_"): v for k, v in row.items() if k.startswith("previous_")}
    return {
        "at": _shaped(row.get("at"), _STAMP),
        "result": row.get("result") if row.get("result") in ("ok", "partial", "failed") else None,
        "rolled_back": row.get("rolled_back") if isinstance(row.get("rolled_back"), bool) else None,
        "release": _release(row),
        "previous": _release(previous),
    }


def _update_log_line(line: str) -> str | None:
    at, _, text = line.partition(" ")
    if not _STAMP.fullmatch(at):
        return None  # the rest of a multi-line note
    phrase = next((p for p in UPDATE_PHRASES if text.startswith(p)), None)
    if phrase is None:
        return None
    return " ".join([at, phrase, *_error_classes(text)])


def _lines(path: Path, limit: int = MAX_LOG_LINES) -> list[str]:
    try:
        with path.open(errors="replace") as handle:
            return [line.rstrip("\n") for line in deque(handle, maxlen=limit)]
    except OSError:
        return []


def update_info(config_path: Path) -> dict[str, Any]:
    try:
        reports = load_settings(config_path).data_dir / "reports"
    except (ConfigError, OSError, ValueError, TypeError, AttributeError) as exc:
        return {"config": type(exc).__name__}
    history = [_history_line(line) for line in _lines(reports / "releases.jsonl", 50)]
    logs = sorted(reports.glob("update-*.log"))[-UPDATE_LOGS:]
    return {
        "history": [row for row in history if row],
        "logs": [
            [kept for line in _lines(log) if (kept := _update_log_line(line))] for log in logs
        ],
    }


# --- service log -----------------------------------------------------------------------------

_LOG_HEAD = re.compile(
    r"(?P<at>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+) (?P<level>WARNING|ERROR|CRITICAL) "
    r"(?P<logger>[A-Za-z_][A-Za-z0-9_.]*):"
)
_UVICORN = re.compile(r"(WARNING|ERROR|CRITICAL):\s")
_FRAME = re.compile(
    r'\s*File "[^"]*(?:site-packages/|src/(?=vibesynergy/))(?P<file>[A-Za-z0-9_./-]+\.py)", '
    r"line (?P<line>\d+), in (?P<func>[A-Za-z_<>][A-Za-z0-9_<>]*)"
)
_RAISED = re.compile(r"(?:[a-z_][a-z0-9_]*\.)*[A-Z][A-Za-z]{0,60}(?:Error|Exception)(?=:|$)")
_REQUEST = re.compile(r'"(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS) [^"]*" (5\d\d)\b')


def safe_log(lines: list[str]) -> list[str]:
    """What a log says without its words: when and where a warning or error came from, the
    frames of a traceback, the exception class and failed requests."""
    out = []
    for line in lines:
        if head := _LOG_HEAD.match(line):
            out.append(f"{head['at']} {head['level']} {head['logger']}")
        elif level := _UVICORN.match(line):
            out.append(f"{level[1]} uvicorn")
        elif line.startswith("Traceback (most recent call last)"):
            out.append("Traceback")
        elif frame := _FRAME.match(line):
            out.append(f"  {frame['file']}:{frame['line']} in {frame['func']}")
        elif raised := _RAISED.match(line):
            out.append(raised[0])
        elif request := _REQUEST.search(line):
            out.append(f"HTTP {request[1]} {request[2]}")
    return out


def _journal() -> list[str] | None:
    command = ["journalctl", "--user", "-u", updater.SERVICE, "-n", str(MAX_LOG_LINES)]
    try:
        out = subprocess.run(
            [*command, "-o", "cat", "--no-pager"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.splitlines() if out.returncode == 0 else None


# --- the zip ---------------------------------------------------------------------------------

README = """VibeSynergy support bundle

version.json  version, commit, Python and installed packages
config.json   known setting names; on/off and unit choices; other values only as "set"
health.json   database, secrets key, sync and job state
updates.json  earlier updates and their steps
log.txt       warnings and errors: time, place and exception class, without the message

No free text from your settings, database or logs is included. Nothing is sent anywhere;
look through the files before you share them.
"""


def build(config_path: Path, log_file: Path | None = None) -> bytes:
    """The zip. ``log_file`` replaces the service journal (a container, another service
    manager)."""
    lines = _lines(log_file) if log_file else _journal()
    log = ["no service log found"] if lines is None else safe_log(lines)
    files = {
        "README.txt": README,
        "version.json": version_info(),
        "config.json": config_info(config_path),
        "health.json": health_info(config_path),
        "updates.json": update_info(config_path),
        "log.txt": "".join(f"{line}\n" for line in log),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, content in files.items():
            text = content if isinstance(content, str) else json.dumps(content, indent=2) + "\n"
            bundle.writestr(name, text)
    return buffer.getvalue()


def default_name(now: datetime | None = None) -> str:
    return f"vibesynergy-support-{(now or utc_now()):%Y%m%d-%H%M%S}.zip"


def write(path: Path, content: bytes) -> None:
    """Private to its owner; an existing file is never replaced."""
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(content)
