"""Privacy tests for log lines and recovery files (#677 S04).

Synthetic marker values (a key-like token, an e-mail address, a URL with credentials, a home
folder, an address) are pushed through the places that write logs and files: the access log,
the update report and ``deploy.json``, the backup files. Only the safe summary may remain.
All data is synthetic."""

from __future__ import annotations

import io
import json
import logging
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

from vibesynergy import updater
from vibesynergy.api.access_log import log_config

OLD, NEW = "a" * 40, "b" * 40
TOKEN = "k3yMarkerValue0123456789abcdefXYZ"
EMAIL = "marker.person@example.test"
CREDENTIAL_URL = "https://marker-user:marker-pass@git.example.test/o/r"
HOME_DIR = "/home/markeruser/.local/share"
ADDRESS = "192.0.2.77"
MARKERS = [TOKEN, EMAIL, "marker-user", "marker-pass", "markeruser", ADDRESS]


def _noisy(extra: str = "") -> str:
    return (
        f"error: failed to fetch {CREDENTIAL_URL}.git for {EMAIL} at {ADDRESS}\n"
        f"cache {HOME_DIR}/uv token={TOKEN}\n{extra}"
    )


# --- log lines ---------------------------------------------------------------------------


def test_access_log_lines_hold_no_key_or_query_value() -> None:
    config = log_config()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    for name in config["handlers"]["access"]["filters"]:
        handler.addFilter(
            config["filters"][name]["()"]()  # the filter class, as uvicorn builds it
        )
    logger = logging.getLogger("privacy-test.access")
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    for path in (
        f"/vibesynergy/mcp/{TOKEN}/sse",
        f"/strava/webhook?hub.verify_token={TOKEN}&owner={EMAIL}",
        f"/calendar/{TOKEN}.ics",
        f"/vibesynergy/media/dl/{TOKEN}.{TOKEN}",
    ):
        logger.info('%s - "%s %s HTTP/%s" %d', "client", "GET", path, "1.1", 200)
    text = stream.getvalue()
    assert text.count("\n") == 4
    for marker in (TOKEN, EMAIL):
        assert marker not in text


# --- the update report and deploy.json -------------------------------------------------------


@pytest.mark.parametrize("failing", ["install", "migrate", "reinstall"])
def test_the_update_report_keeps_only_a_safe_summary(runtime, monkeypatch, tmp_path, failing):
    monkeypatch.delenv("VIBESYNERGY_CONTAINER", raising=False)
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "uv-receipt.toml").write_text("")
    monkeypatch.setattr(updater.sys, "prefix", str(venv))
    direct = {"url": "https://github.com/o/r", "vcs_info": {"vcs": "git", "commit_id": OLD}}
    monkeypatch.setattr(updater, "_direct_url", lambda: direct)
    real = updater.installed
    monkeypatch.setattr(updater, "installed", lambda root=None: real(root or tmp_path / "pkg"))
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")
    monkeypatch.setattr(updater, "_new_commit", lambda: NEW)
    with sqlite3.connect(runtime.settings.db_path) as conn:
        conn.execute("create table if not exists t (x)")

    def run(args, timeout=30):
        bad = args[1:3] == ["tool", "install"] and (failing == "install" or OLD in args[-1])
        if args[1:3] == ["db", "upgrade"] and failing != "install":
            return subprocess.CompletedProcess(args, 1, _noisy(), _noisy())
        if bad and (failing == "install" or failing == "reinstall"):
            return subprocess.CompletedProcess(args, 1, _noisy(), _noisy())
        return subprocess.CompletedProcess(args, 0, f"ok {EMAIL}\n", f"installed {TOKEN}\n")

    monkeypatch.setattr(updater, "_run", run)
    said: list[str] = []
    record = updater.run(runtime.settings, restart=False, say=said.append, rev=NEW)
    assert record["result"] == "failed"
    data = runtime.settings.data_dir
    written = [(data / "deploy.json").read_text()]
    written += [p.read_text() for p in (data / "reports").glob("update-*.log")]
    assert len(written) == 2
    for text in written:
        for marker in MARKERS:
            assert marker not in text, f"{marker!r} reached a report"
    assert json.loads(written[0])["result"] == "failed"
    assert "failed" in written[1]  # the category stays: what happened, not what it touched


def test_safe_tail_turns_values_into_kinds_and_keeps_the_error() -> None:
    out = updater.safe_tail(_noisy("fatal: no such revision " + NEW))
    for marker in MARKERS:
        assert marker not in out
    assert "failed to fetch" in out and NEW in out  # the error and a public commit id stay
    assert len(updater.safe_tail("x " * 5000, 300)) <= 300
    assert updater.safe_tail(None) == ""


@pytest.mark.parametrize(
    "line",
    [
        f"error: https://example.test/{TOKEN}",
        f"error: https://example.test/hook/{TOKEN}/events",
        f"error: token={TOKEN}.",
        f"error: key:{TOKEN}, retrying",
    ],
)
def test_safe_tail_removes_a_token_in_a_url_path_or_before_punctuation(line) -> None:
    out = updater.safe_tail(line)
    assert TOKEN not in out and out.startswith("error:")
    assert NEW in updater.safe_tail(f"error: no such revision git+https://example.test/o/r@{NEW}.")


# --- recovery files --------------------------------------------------------------------------


def _db(path: Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute("create table t (x)")
        conn.execute("insert into t values ('synthetic')")


def test_backups_and_reports_are_private_to_the_owner(runtime, tmp_path) -> None:
    live = tmp_path / "live.sqlite"
    _db(live)
    saved = updater.backup_database(live, tmp_path / "backups")
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert [path.name for path in saved.parent.iterdir()] == [saved.name]  # no temporary copy
    assert stat.S_IMODE(saved.parent.stat().st_mode) == 0o700
    updater._write(runtime.settings, {"result": "ok"}, ["a line"])
    data = runtime.settings.data_dir
    assert stat.S_IMODE((data / "deploy.json").stat().st_mode) == 0o600
    assert stat.S_IMODE((data / "reports").stat().st_mode) == 0o700
    (log,) = (data / "reports").glob("update-*.log")
    assert stat.S_IMODE(log.stat().st_mode) == 0o600


def test_an_aborted_backup_leaves_no_file_behind(tmp_path, monkeypatch) -> None:
    live = tmp_path / "live.sqlite"
    _db(live)
    folder = tmp_path / "backups"
    real = sqlite3.connect

    class Failing:
        """The source database, whose copy breaks halfway."""

        def __init__(self, inner):
            self.inner = inner

        def backup(self, dest, **kwargs):
            raise sqlite3.OperationalError("disk full")

        def close(self):
            self.inner.close()

    def connect(target, *args, **kwargs):
        conn = real(target, *args, **kwargs)
        return Failing(conn) if str(target).startswith("file:") else conn

    monkeypatch.setattr(updater.sqlite3, "connect", connect)
    with pytest.raises(sqlite3.OperationalError):
        updater.backup_database(live, folder)
    assert list(folder.iterdir()) == []
    # a missing source database creates nothing either
    monkeypatch.undo()
    with pytest.raises(sqlite3.OperationalError):
        updater.backup_database(tmp_path / "missing.sqlite", folder)
    assert list(folder.iterdir()) == []


def test_safe_tail_keeps_a_commit_id_only_where_the_text_names_one() -> None:
    value = "0123456789abcdef" * 2 + "01234567"
    for text in (
        f"error: token={value}",
        f"https://example.test/{value}/x",
        f"key {value}.",
        f"secret ref={value}",
        f"API token rev: {value}",
        f"https://example.test/app.git?token=x@{value}",
    ):
        assert value not in updater.safe_tail(text)
    for text in (
        f"unknown revision {value}",
        f"git+https://example.test/app.git@{value}",
    ):
        assert value in updater.safe_tail(text)
