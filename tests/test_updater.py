"""The updater: what kind of install this is, whether GitHub has newer, and an update run."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from vibesynergy import updater
from vibesynergy.query.kb_seeds import NOT_UPDATED

OLD, NEW = "a" * 40, "b" * 40


REVISION = "0099"


def _instance(**changes) -> dict:
    """What the portal's /version says about a freshly started new instance."""
    seen = {
        "commit": NEW[:7],
        "schema": REVISION,
        "started_at": (updater.utc_now() + timedelta(seconds=30)).isoformat(),
    }
    return {**seen, **changes}


def _tool(monkeypatch, tmp_path: Path, commit: str = OLD) -> None:
    """Pretend to run from a uv tool install of ``commit``."""
    monkeypatch.delenv("VIBESYNERGY_CONTAINER", raising=False)
    monkeypatch.setattr(updater.sys, "prefix", str(tmp_path / "venv"))
    (tmp_path / "venv").mkdir(exist_ok=True)
    (tmp_path / "venv" / "uv-receipt.toml").write_text("")
    direct = {"url": "https://github.com/o/r", "vcs_info": {"vcs": "git", "commit_id": commit}}
    monkeypatch.setattr(updater, "_direct_url", lambda: direct)
    real = updater.installed
    monkeypatch.setattr(updater, "installed", lambda root=None: real(root or tmp_path / "pkg"))


def test_kinds_of_install(monkeypatch, tmp_path) -> None:
    (tmp_path / ".git").mkdir()
    monkeypatch.delenv("VIBESYNERGY_CONTAINER", raising=False)
    assert updater.installed(tmp_path)["kind"] == "checkout"
    _tool(monkeypatch, tmp_path)
    assert updater.installed() == {"kind": "tool", "url": "https://github.com/o/r", "commit": OLD}
    monkeypatch.setenv("VIBESYNERGY_CONTAINER", "1")
    monkeypatch.setenv("VIBESYNERGY_COMMIT", NEW)
    assert updater.installed()["kind"] == "container"
    assert "image" in (updater.how("container") or "")


def test_check_compares_with_main_on_github(monkeypatch, tmp_path) -> None:
    _tool(monkeypatch, tmp_path)
    monkeypatch.setattr(updater, "_titles", lambda url, base, head: ["Plan: faster"])
    news = updater.check(get_latest=lambda url: NEW)
    assert news and news["behind"] == 1 and news["titles"] == ["Plan: faster"]
    assert news["count_known"] and news["latest"] == NEW
    monkeypatch.setattr(updater, "_titles", lambda url, base, head: None)  # private repo
    news = updater.check(get_latest=lambda url: NEW)
    assert news and news["behind"] == 1 and not news["count_known"]
    assert updater.check(get_latest=lambda url: OLD)["behind"] == 0
    assert updater.check(get_latest=lambda url: None) is None  # GitHub unreachable


def test_latest_reads_ls_remote(monkeypatch) -> None:
    out = subprocess.CompletedProcess([], 0, f"{NEW}\trefs/heads/main\n", "")
    monkeypatch.setattr(updater, "_run", lambda args, timeout=30: out)
    assert updater.latest("https://github.com/o/r") == NEW


def _db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("create table t (x)")
        conn.execute("insert into t values (1)")


def test_an_update_run_backs_up_upgrades_migrates_and_restarts(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool(monkeypatch, tmp_path)
    _db(runtime.settings.db_path)
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")
    monkeypatch.setattr(updater, "_new_commit", lambda: NEW)
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    monkeypatch.setattr(updater, "_head_revision", lambda db: REVISION)
    monkeypatch.setattr(updater, "running_instance", lambda settings: _instance())
    calls = []

    def run(args, timeout=30):
        calls.append(args[1:3] if args[0] != "systemctl" else args[2:3])
        if args[:2] == ["systemctl", "--user"] and args[2] == "is-active":
            return subprocess.CompletedProcess(args, 0, "active\n", "")
        return subprocess.CompletedProcess(args, 0, "ok\n", "")

    monkeypatch.setattr(updater, "_run", run)
    for _ in range(4):  # older backups: only the newest three stay
        record = updater.run(runtime.settings, restart=True, say=lambda text: None, rev=NEW)
    assert record["result"] == "ok" and record["migrated"] and record["commit"] == NEW
    assert record["states"] == dict.fromkeys(updater.STATES, True)
    assert (
        ["tool", "install"] in calls
        and ["tool", "upgrade"] not in calls
        and ["db", "upgrade"] in calls
        and ["restart"] in calls
    )
    backups = list((runtime.settings.data_dir / "backups").glob("before-update-*.sqlite"))
    assert 1 <= len(backups) <= updater.KEEP_BACKUPS
    with sqlite3.connect(backups[0]) as conn:
        assert conn.execute("select x from t").fetchone() == (1,)
    deploy = json.loads((runtime.settings.data_dir / "deploy.json").read_text())
    assert deploy["result"] == "ok"
    assert list((runtime.settings.data_dir / "reports").glob("update-*.log"))


def test_a_failed_knowledge_base_is_reported_without_a_rollback(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool(monkeypatch, tmp_path)
    _db(runtime.settings.db_path)
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")
    warning = f"{NOT_UPDATED}. The database itself is upgraded."

    def run(args, timeout=30):
        out = f"schema at 1\nWARNING: {warning}\n" if args[1:3] == ["db", "upgrade"] else "ok\n"
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(updater, "_run", run)
    said: list[str] = []
    record = updater.run(runtime.settings, restart=False, say=said.append, rev=NEW)
    assert record["migrated"] and "rolled_back" not in record
    assert record["knowledge_base"] == "not updated"
    assert warning in said


def test_a_failed_migration_is_reported_and_keeps_the_backup(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool(monkeypatch, tmp_path)
    _db(runtime.settings.db_path)
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")

    def run(args, timeout=30):
        code = 1 if args[1:3] == ["db", "upgrade"] else 0
        return subprocess.CompletedProcess(args, code, "boom\n", "")

    seen = []

    def run_and_note(args, timeout=30):
        seen.append(args)
        return run(args, timeout)

    monkeypatch.setattr(updater, "_run", run_and_note)
    said: list[str] = []
    record = updater.run(runtime.settings, restart=True, say=said.append, rev=NEW)
    assert record["result"] == "failed" and not record["migrated"]
    assert Path(record["backup"]).exists()
    # One fixed line names the commit that runs again (the deploy workflow reports it).
    assert record["rolled_back_to"] == OLD[:7]
    assert f"Rolled back to {OLD[:7]}" in said
    # The version that ran before is installed again, and the service is left alone.
    assert record["rolled_back"] is True
    assert seen[0] == ["/bin/uv", "tool", "install", "--force", f"git+https://github.com/o/r@{NEW}"]
    # with the dependency versions kept from before the update (#677 S01)
    last = seen[-1]
    assert last[:5] == ["/bin/uv", "tool", "install", "--force", "-c"]
    assert last[-1] == f"git+https://github.com/o/r@{OLD}"
    assert not any("restart" in args for args in seen)


def test_a_half_applied_migration_is_undone_from_the_backup(tmp_path) -> None:
    import sqlite3

    live, backups = tmp_path / "live.sqlite", tmp_path / "backups"
    with sqlite3.connect(live) as conn:
        conn.execute("create table alembic_version (version_num text)")
        conn.execute("insert into alembic_version values ('r1')")
        conn.execute("create table note (id integer primary key, text text)")
        conn.execute("insert into note (text) values ('kept')")
    backup = updater.backup_database(live, backups)
    assert not updater.restore_after_failed_migration(backup, live)  # nothing changed
    with sqlite3.connect(live) as conn:  # a migration that stopped after its first step
        conn.execute("alter table note add column half text")
        conn.execute("create table leftover (id integer)")
    assert updater.restore_after_failed_migration(backup, live)
    with sqlite3.connect(live) as conn:
        tables = {row[0] for row in conn.execute("select name from sqlite_master")}
        assert "leftover" not in tables
        assert conn.execute("select text from note").fetchall() == [("kept",)]
        assert [row[1] for row in conn.execute("pragma table_info(note)")] == ["id", "text"]
    assert not updater.restore_after_failed_migration(None, live)


def test_only_a_tool_install_updates_itself(monkeypatch, runtime, tmp_path) -> None:
    (tmp_path / ".git").mkdir()
    monkeypatch.delenv("VIBESYNERGY_CONTAINER", raising=False)
    real = updater.installed
    monkeypatch.setattr(updater, "installed", lambda root=None: real(tmp_path))
    with pytest.raises(ValueError, match="git pull"):
        updater.run(runtime.settings, restart=False)


def test_update_now_runs_in_its_own_unit(monkeypatch) -> None:
    seen = []

    def run(args, timeout=30):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(updater, "_run", run)
    updater.start()
    assert seen[0][:4] == ["systemd-run", "--user", f"--unit={updater.UNIT}", "--collect"]
    assert seen[0][-3:] == ["update", "--yes", "--restart"]


def _half_migrated(live: Path, table: str = "note") -> None:
    """A migration that stopped after its first step."""
    with sqlite3.connect(live) as conn:
        conn.execute(f"alter table {table} add column half text")
        conn.execute("create table leftover (id integer)")


def _live_with_backup(tmp_path: Path, mode: str = "wal") -> tuple[Path, Path]:
    live = tmp_path / "live.sqlite"
    with sqlite3.connect(live) as conn:
        conn.execute(f"pragma journal_mode={mode}")
        conn.execute("create table alembic_version (version_num text)")
        conn.execute("insert into alembic_version values ('r1')")
        conn.execute("create table note (id integer primary key, text text)")
        conn.execute("insert into note (text) values ('kept')")
        conn.execute("create table ledger (key text primary key, value text) without rowid")
        conn.execute("insert into ledger values ('a', 'one')")
    return live, updater.backup_database(live, tmp_path / "backups")


@pytest.mark.parametrize(
    "write",
    [
        "insert into ledger values ('b', 'two')",  # a delivery recorded meanwhile
        "update ledger set value = 'changed' where key = 'a'",
    ],
)
def test_a_restore_that_would_lose_writes_made_during_the_update_is_refused(
    tmp_path, write
) -> None:
    live, backup = _live_with_backup(tmp_path)
    with sqlite3.connect(live) as conn:  # the service writes while the update runs
        conn.execute(write)
    _half_migrated(live)
    before = (tmp_path / "live.sqlite").read_bytes()
    with pytest.raises(updater.RestoreRefused) as refused:
        updater.restore_after_failed_migration(backup, live)
    assert refused.value.tables == ["ledger"]
    assert (tmp_path / "live.sqlite").read_bytes() == before  # nothing was put back
    with sqlite3.connect(live) as conn:
        assert conn.execute("select count(*) from ledger").fetchone()[0] >= 1
        assert "leftover" in {row[0] for row in conn.execute("select name from sqlite_master")}
    assert backup.exists()


def test_a_failed_update_does_not_restore_over_writes_made_meanwhile(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool(monkeypatch, tmp_path)
    live = runtime.settings.db_path
    live.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(live) as conn:  # made-up tables next to the real schema
        conn.execute("create table made_up_note (id integer primary key, text text)")
        conn.execute("create table made_up_ledger (id integer primary key, text text)")
        conn.execute("insert into made_up_ledger (text) values ('kept')")
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")

    def run(args, timeout=30):
        if args[1:3] == ["db", "upgrade"]:
            with sqlite3.connect(live) as conn:  # the service writes meanwhile
                conn.execute("insert into made_up_ledger (text) values ('written meanwhile')")
            _half_migrated(live, "made_up_note")
            return subprocess.CompletedProcess(args, 1, "boom\n", "")
        return subprocess.CompletedProcess(args, 0, "ok\n", "")

    monkeypatch.setattr(updater, "_run", run)
    said: list[str] = []
    record = updater.run(runtime.settings, restart=True, say=said.append, rev=NEW)
    assert record["result"] == "failed" and record["restore_refused"] == ["made_up_ledger"]
    assert record["rolled_back"] is True and Path(record["backup"]).exists()
    assert any("not put back" in text for text in said)
    assert not any("back as it was" in text for text in said)
    with sqlite3.connect(live) as conn:
        texts = [row[0] for row in conn.execute("select text from made_up_ledger")]
    assert texts == ["kept", "written meanwhile"]


def test_the_backup_is_taken_after_the_upgrade_right_before_the_migration(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool(monkeypatch, tmp_path)
    _db(runtime.settings.db_path)
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")
    monkeypatch.setattr(updater, "_new_commit", lambda: NEW)
    order: list[str] = []
    real_backup = updater.backup_database

    def backup(*args, **kwargs):
        order.append("backup")
        return real_backup(*args, **kwargs)

    def run(args, timeout=30):
        order.append(" ".join(args[1:3]))
        return subprocess.CompletedProcess(args, 0, "ok\n", "")

    monkeypatch.setattr(updater, "backup_database", backup)
    monkeypatch.setattr(updater, "_run", run)
    updater.run(runtime.settings, restart=False, say=lambda text: None, rev=NEW)
    assert order.index("tool install") < order.index("backup") < order.index("db upgrade")


def _fake_server(monkeypatch, tmp_path, runtime):
    """A tool install whose every command is recorded and none runs."""
    _tool(monkeypatch, tmp_path)
    _db(runtime.settings.db_path)
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")
    monkeypatch.setattr(updater, "_new_commit", lambda: NEW)
    monkeypatch.setattr(updater, "_service_active", lambda: False)
    seen: list[list[str]] = []

    def run(args, timeout=30):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, "ok\n", "")

    monkeypatch.setattr(updater, "_run", run)
    return seen


def test_update_installs_the_given_revision_and_never_releases(
    runtime, monkeypatch, tmp_path
) -> None:
    seen = _fake_server(monkeypatch, tmp_path, runtime)
    said: list[str] = []
    record = updater.run(runtime.settings, restart=False, say=said.append, rev="v1.2.3")
    # Not restarted by the updater: installed and migrated, but not proven to run.
    assert record["result"] == "partial" and record["rev"] == "v1.2.3"
    assert record["states"] == {
        "installed": True,
        "migrated": True,
        "started": False,
        "verified": False,
    }
    assert ["/bin/uv", "tool", "install", "--force", "git+https://github.com/o/r@v1.2.3"] in seen
    flat = [" ".join(args) for args in seen]
    assert not any("upgrade" in a and "tool" in a for a in flat)
    assert not any(a.startswith("git ") and ("push" in a or "tag" in a) for a in flat)
    assert any("systemctl --user restart" in text for text in said)  # the operator is told


def test_update_without_a_revision_installs_the_newest_main(runtime, monkeypatch, tmp_path) -> None:
    seen = _fake_server(monkeypatch, tmp_path, runtime)
    monkeypatch.setattr(updater, "latest", lambda url: NEW)
    assert updater.run(runtime.settings, restart=False, say=lambda t: None)["migrated"]
    assert ["/bin/uv", "tool", "install", "--force", f"git+https://github.com/o/r@{NEW}"] in seen


def test_update_stops_when_the_newest_version_is_unknown(runtime, monkeypatch, tmp_path) -> None:
    seen = _fake_server(monkeypatch, tmp_path, runtime)
    monkeypatch.setattr(updater, "latest", lambda url: None)
    with pytest.raises(ValueError, match="--rev"):
        updater.run(runtime.settings, restart=False, say=lambda t: None)
    assert not seen


@pytest.mark.parametrize("bad", ["--upgrade", "a b", "x;rm", "a..b", "", "-e", "@evil"])
def test_a_revision_is_a_plain_name(bad) -> None:
    with pytest.raises(ValueError):
        updater.check_rev(bad)


def test_the_update_command_takes_rev_and_the_release_command_is_separate(
    runtime, monkeypatch, tmp_path
) -> None:
    from typer.testing import CliRunner

    from vibesynergy.cli import main

    _tool(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_runtime", lambda _config: runtime)
    got: dict = {}
    monkeypatch.setattr(
        updater, "run", lambda *a, **k: got.update(k) or {"result": "ok", "rev": k["rev"]}
    )
    monkeypatch.setattr(
        "vibesynergy.cut_release.cut", lambda *a, **k: pytest.fail("update must not release")
    )
    result = CliRunner().invoke(main.app, ["update", "--rev", "v1.2.3", "--yes", "--force"])
    assert result.exit_code == 0 and got["rev"] == "v1.2.3"
    bad = CliRunner().invoke(main.app, ["update", "--rev", "--upgrade"])
    assert bad.exit_code != 0
    assert "--release" not in CliRunner().invoke(main.app, ["update", "--help"]).output


def test_the_release_command_is_the_only_one_that_cuts(monkeypatch) -> None:
    from typer.testing import CliRunner

    from vibesynergy.cli import main

    calls: list[dict] = []

    def cut(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return {"from": "1", "to": "2", "new": True, "items": ["An item."]}

    monkeypatch.setattr("vibesynergy.cut_release.cut", cut)
    result = CliRunner().invoke(main.app, ["release", "--urgent"])
    assert result.exit_code == 0 and calls and calls[0]["urgent"] is True
    assert "1 → 2" in result.output and "An item." in result.output


def _rows_after_restart(live: Path) -> list[str]:
    """The rows as a new process sees them, as after a restart of the service."""
    code = (
        "import sqlite3, sys\n"
        "c = sqlite3.connect(sys.argv[1])\n"
        "print('|'.join(r[0] for r in c.execute('select text from note order by id')))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, str(live)], capture_output=True, text=True, timeout=30
    )
    return out.stdout.strip().split("|")


def _rows(live: Path, table: str = "note") -> list[str]:
    conn = sqlite3.connect(live)  # a new connection, as after a restart
    try:
        return [row[0] for row in conn.execute(f"select text from {table} order by id")]
    finally:
        conn.close()


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_a_write_to_a_table_the_migration_altered_blocks_the_restore(tmp_path, mode) -> None:
    live, backup = _live_with_backup(tmp_path, mode)
    _half_migrated(live)  # note gets an extra column: its definition differs from the backup
    with sqlite3.connect(live) as conn:
        conn.execute("insert into note (text) values ('accepted after the backup')")
    with pytest.raises(updater.RestoreRefused) as refused:
        updater.restore_after_failed_migration(backup, live)
    assert refused.value.tables == ["note"]
    assert _rows(live) == ["kept", "accepted after the backup"]


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_a_write_between_the_comparison_and_the_restore_is_not_lost(
    tmp_path, monkeypatch, mode
) -> None:
    live, backup = _live_with_backup(tmp_path, mode)
    _half_migrated(live)
    real = updater.restore_database

    def late_write(backup_path, db_path, guard=None):
        with sqlite3.connect(db_path) as conn:  # accepted right after the early comparison
            conn.execute("insert into note (text) values ('accepted late')")
        real(backup_path, db_path, guard)

    monkeypatch.setattr(updater, "restore_database", late_write)
    with pytest.raises(updater.RestoreRefused):
        updater.restore_after_failed_migration(backup, live)
    assert _rows(live) == ["kept", "accepted late"]


_WRITER = (
    "import sqlite3, sys\n"
    "try:\n"
    "    c = sqlite3.connect(sys.argv[1], timeout=0.2)\n"
    "    c.execute(\"insert into note (text) values ('from another process')\")\n"
    "    c.commit()\n"
    "except sqlite3.OperationalError as exc:\n"
    "    print('blocked:', exc)\n"
)


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_no_other_process_can_write_while_the_restore_checks_and_replaces(
    tmp_path, monkeypatch, mode
) -> None:
    live, backup = _live_with_backup(tmp_path, mode)
    _half_migrated(live)
    real = updater.restore_database
    seen: list[str] = []

    def spying(backup_path, db_path, guard=None):
        def watched() -> None:
            out = subprocess.run(
                [sys.executable, "-c", _WRITER, str(db_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            seen.append(out.stdout.strip())
            assert guard is not None
            guard()

        real(backup_path, db_path, watched)

    monkeypatch.setattr(updater, "restore_database", spying)
    assert updater.restore_after_failed_migration(backup, live)
    assert seen and seen[0].startswith("blocked:")  # the write was kept out, not let in
    assert _rows(live) == ["kept"] and _rows_after_restart(live) == ["kept"]


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_a_restore_that_cannot_get_the_write_lock_is_refused(tmp_path, monkeypatch, mode) -> None:
    live, backup = _live_with_backup(tmp_path, mode)
    _half_migrated(live)
    monkeypatch.setattr(updater, "RESTORE_LOCK_TIMEOUT", 0.2)
    holder = sqlite3.connect(live, isolation_level=None)
    holder.execute("begin immediate")  # a writer that does not let go
    try:
        with pytest.raises(updater.RestoreRefused) as refused:
            updater.restore_after_failed_migration(backup, live)
    finally:
        holder.execute("rollback")
        holder.close()
    assert "busy" in str(refused.value)
    assert "leftover" in {
        r[0] for r in sqlite3.connect(live).execute("select name from sqlite_master")
    }
    assert _rows(live) == ["kept"]


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_a_restore_with_nothing_written_still_works_in_both_journal_modes(tmp_path, mode) -> None:
    live, backup = _live_with_backup(tmp_path, mode)
    _half_migrated(live)
    assert updater.restore_after_failed_migration(backup, live)
    assert _rows(live) == ["kept"]


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_the_restore_keeps_every_file_lock_until_it_is_done(tmp_path, monkeypatch, mode) -> None:
    """The check must not open the database file outside SQLite: closing such a handle drops
    every lock this process holds on the file, the restore's own and those of a connection
    that was already open. Another process could then write, or clear the write-ahead log
    away, in the middle of the restore."""
    live, backup = _live_with_backup(tmp_path, mode)
    _half_migrated(live)
    pooled = sqlite3.connect(live)  # a connection this process already had open
    assert pooled.execute("select count(*) from note").fetchone() == (1,)
    real = updater.restore_database
    seen: list[str] = []

    def spying(backup_path, db_path, guard=None):
        def watched() -> None:
            assert guard is not None
            guard()
            out = subprocess.run(  # after the check, while the content is replaced
                [sys.executable, "-c", _WRITER, str(db_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            seen.append(out.stdout.strip())
            if mode == "wal":  # a process that saw no lock would have removed the log
                assert Path(f"{db_path}-wal").exists()

        real(backup_path, db_path, watched)

    monkeypatch.setattr(updater, "restore_database", spying)
    try:
        assert updater.restore_after_failed_migration(backup, live)
        assert seen and seen[0].startswith("blocked:")
        assert pooled.execute("select text from note").fetchall() == [("kept",)]
    finally:
        pooled.close()
    assert _rows(live) == ["kept"] and _rows_after_restart(live) == ["kept"]
    with sqlite3.connect(live) as conn:
        assert conn.execute("pragma integrity_check").fetchone() == ("ok",)


@pytest.mark.parametrize("mode", ["wal", "delete"])
def test_a_check_that_fails_under_the_lock_refuses_and_changes_nothing(
    tmp_path, monkeypatch, mode
) -> None:
    live, backup = _live_with_backup(tmp_path, mode)
    _half_migrated(live)
    calls: list[int] = []
    if mode == "wal":  # the second comparison is the one made while the lock is held
        real = updater.changed_since_backup

        def failing(backup_path, conn):
            calls.append(1)
            if len(calls) > 1:
                raise sqlite3.OperationalError("database is locked")
            return real(backup_path, conn)

        monkeypatch.setattr(updater, "changed_since_backup", failing)
    else:  # the second look at the change counter is
        real_counter = updater._change_counter

        def unreadable(db_path):
            calls.append(1)
            if len(calls) > 1:
                raise OSError("the database header could not be read")
            return real_counter(db_path)

        monkeypatch.setattr(updater, "_change_counter", unreadable)
    with pytest.raises(updater.RestoreRefused) as refused:
        updater.restore_after_failed_migration(backup, live)
    assert len(calls) == 2 and refused.value.tables == []
    with sqlite3.connect(live) as conn:  # the half-migrated state is still all there
        assert "leftover" in {r[0] for r in conn.execute("select name from sqlite_master")}
        assert conn.execute("pragma integrity_check").fetchone() == ("ok",)
    assert _rows(live) == ["kept"] and backup.exists()


def test_a_database_that_cannot_be_read_is_not_restored_over(tmp_path, monkeypatch) -> None:
    live, backup = _live_with_backup(tmp_path)
    _half_migrated(live)

    def broken(backup_path, conn):
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(updater, "changed_since_backup", broken)
    with pytest.raises(updater.RestoreRefused) as refused:
        updater.restore_after_failed_migration(backup, live)
    assert "could not be checked" in str(refused.value)
    assert _rows(live) == ["kept"]


def test_a_guarded_restore_of_a_backup_without_tables_is_refused(tmp_path) -> None:
    """One page is copied and committed in one step, so a guard could only run afterwards."""
    live, _ = _live_with_backup(tmp_path)
    empty = tmp_path / "empty.sqlite"
    sqlite3.connect(empty).close()
    with sqlite3.connect(empty) as conn:
        conn.execute("pragma user_version = 1")  # a header page, no tables
    ran: list[int] = []
    with pytest.raises(sqlite3.OperationalError):
        updater.restore_database(empty, live, lambda: ran.append(1))
    assert not ran and _rows(live) == ["kept"]


def _restart_fixture(runtime, monkeypatch, tmp_path, *, restart_code=0, active=True):
    _tool(monkeypatch, tmp_path)
    _db(runtime.settings.db_path)
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")
    monkeypatch.setattr(updater, "_new_commit", lambda: NEW)
    monkeypatch.setattr(updater, "_head_revision", lambda db: REVISION)
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    monkeypatch.setattr(updater, "VERIFY_TRIES", 3)

    def run(args, timeout=30):
        if args[:3] == ["systemctl", "--user", "is-active"]:
            return subprocess.CompletedProcess(args, 0, "active\n" if active else "inactive\n", "")
        if args[:3] == ["systemctl", "--user", "restart"]:
            return subprocess.CompletedProcess(args, restart_code, "", "refused")
        return subprocess.CompletedProcess(args, 0, "ok\n", "")

    monkeypatch.setattr(updater, "_run", run)


def _update(runtime) -> dict:
    return updater.run(runtime.settings, restart=True, say=lambda t: None, rev=NEW)


def _never_ok(record: dict, why: str) -> None:
    assert record["result"] == "partial", record
    assert why in record["problem"]
    assert record["states"]["installed"] and record["states"]["migrated"]
    assert not record["states"]["verified"]


def test_a_refused_restart_while_the_old_instance_runs_is_not_success(
    runtime, monkeypatch, tmp_path
) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path, restart_code=1)
    # the old instance still answers, with the old commit and a start before the restart
    monkeypatch.setattr(
        updater,
        "running_instance",
        lambda s: _instance(commit=OLD[:7], started_at="2020-01-01T00:00:00+00:00"),
    )
    record = _update(runtime)
    _never_ok(record, "refused")
    assert not record["states"]["started"]


def test_a_slow_start_gives_up_after_a_bounded_number_of_tries(
    runtime, monkeypatch, tmp_path
) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path)
    asked: list[int] = []
    monkeypatch.setattr(updater, "running_instance", lambda s: asked.append(1))  # no answer
    record = _update(runtime)
    _never_ok(record, "does not answer")
    assert len(asked) == 3 and record["states"]["started"]


def test_a_slow_start_that_answers_in_time_is_verified(runtime, monkeypatch, tmp_path) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path)
    answers = iter([None, None, _instance()])
    monkeypatch.setattr(updater, "running_instance", lambda s: next(answers))
    record = _update(runtime)
    assert record["result"] == "ok" and record["states"]["verified"]


@pytest.mark.parametrize(
    ("seen", "why"),
    [
        ({"commit": OLD[:7]}, "another version"),
        ({"schema": "0098"}, "another database revision"),
        ({"started_at": "2020-01-01T00:00:00+00:00"}, "not restarted"),
    ],
)
def test_the_wrong_commit_revision_or_an_old_start_is_not_success(
    runtime, monkeypatch, tmp_path, seen, why
) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path)
    monkeypatch.setattr(updater, "running_instance", lambda s: _instance(**seen))
    _never_ok(_update(runtime), why)


def test_a_manual_start_is_not_success(runtime, monkeypatch, tmp_path) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path, active=False)
    monkeypatch.setattr(updater, "running_instance", lambda s: _instance())
    _never_ok(_update(runtime), "no running user service")


def test_an_unknown_expected_commit_cannot_be_proven(runtime, monkeypatch, tmp_path) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path)
    monkeypatch.setattr(updater, "_new_commit", lambda: None)
    monkeypatch.setattr(updater, "running_instance", lambda s: _instance())
    _never_ok(_update(runtime), "unknown")


def test_deploy_json_carries_the_states(runtime, monkeypatch, tmp_path) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path, restart_code=1)
    _update(runtime)
    deploy = json.loads((runtime.settings.data_dir / "deploy.json").read_text())
    assert deploy["result"] == "partial" and deploy["states"]["migrated"] is True
    from vibesynergy.query import about

    assert about.last_deploy(runtime.settings.data_dir)["states"] == deploy["states"]


# --- atomic backups (D02) -------------------------------------------------------------------


def _backups(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_a_backup_is_published_atomically_with_nothing_left_behind(tmp_path) -> None:
    live = tmp_path / "live.sqlite"
    _db(live)
    saved = updater.backup_database(live, tmp_path / "b")
    assert _backups(tmp_path / "b") == [saved.name]  # no temporary file
    assert updater.backups(tmp_path / "b") == [saved]


def test_an_aborted_copy_leaves_no_candidate_and_the_last_good_copy_stays(
    tmp_path, monkeypatch
) -> None:
    live = tmp_path / "live.sqlite"
    _db(live)
    folder = tmp_path / "b"
    good = updater.backup_database(live, folder)
    real = sqlite3.Connection

    class Full(sqlite3.OperationalError):
        pass

    def aborted(source, dest, *args, **kwargs):
        raise Full("database or disk is full")

    class Source(real):
        def backup(self, target, *args, **kwargs):
            with target:  # a partial file reaches the disk first
                target.execute("create table half (x)")
            aborted(self, target)

    monkeypatch.setattr(updater.sqlite3, "connect", lambda *a, **k: Source(*a, **k))
    with pytest.raises(sqlite3.OperationalError, match="full"):
        updater.backup_database(live, folder)
    monkeypatch.undo()
    assert _backups(folder) == [good.name]
    assert updater.backups(folder)[0] == good


def test_a_failed_copy_never_rotates_out_a_good_one(tmp_path, monkeypatch) -> None:
    live = tmp_path / "live.sqlite"
    _db(live)
    folder = tmp_path / "b"
    made = [updater.backup_database(live, folder) for _ in range(updater.KEEP_BACKUPS)]
    monkeypatch.setattr(updater, "backup_is_usable", lambda *a, **k: False)  # the copy is bad
    with pytest.raises(sqlite3.DatabaseError):
        updater.backup_database(live, folder)
    monkeypatch.undo()
    assert sorted(p.name for p in made) == _backups(folder)


def test_a_truncated_file_in_the_folder_is_never_selected_or_counted(tmp_path) -> None:
    live = tmp_path / "live.sqlite"
    _db(live)
    folder = tmp_path / "b"
    good = updater.backup_database(live, folder)
    broken = folder / "before-update-99990101-000000-000000.sqlite"  # newest by name
    broken.write_bytes(good.read_bytes()[:100])
    assert updater.backups(folder) == [good]
    for _ in range(updater.KEEP_BACKUPS + 1):
        updater.backup_database(live, folder)
    assert broken.exists()  # not ours to delete; it is only never chosen
    assert len(updater.backups(folder)) == updater.KEEP_BACKUPS


def test_an_empty_file_in_the_folder_is_never_selected_or_counted(tmp_path) -> None:
    # SQLite opens a file of zero bytes as an empty database and its check says "ok".
    live = tmp_path / "live.sqlite"
    _db(live)
    folder = tmp_path / "b"
    good = updater.backup_database(live, folder)
    empty = folder / "before-update-99990101-000000-000000.sqlite"  # newest by name
    empty.write_bytes(b"")
    assert not updater.backup_is_usable(empty)
    assert updater.backups(folder) == [good]
    for _ in range(updater.KEEP_BACKUPS + 1):
        updater.backup_database(live, folder)
    assert len(updater.backups(folder)) == updater.KEEP_BACKUPS
    assert empty not in updater.backups(folder)


def test_checking_copies_of_a_wal_database_leaves_no_files_beside_them(tmp_path) -> None:
    # The live database is in WAL mode, so every copy is too; a plain read-only open of such
    # a copy would leave -wal and -shm files in the backup folder, also after rotation.
    live = tmp_path / "live.sqlite"
    with sqlite3.connect(live) as conn:
        conn.execute("pragma journal_mode=wal")
        conn.execute("create table t (x integer)")
        conn.execute("insert into t values (1)")
    conn.close()
    folder = tmp_path / "b"
    for _ in range(updater.KEEP_BACKUPS + 2):
        newest = updater.backup_database(live, folder)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    assert updater.restore_drill(newest, scratch)["ok"]
    assert sorted(path.name for path in folder.iterdir()) == sorted(
        path.name for path in updater.backups(folder)
    )
    assert len(updater.backups(folder)) == updater.KEEP_BACKUPS


def test_the_revision_of_the_copy_must_match_the_source(tmp_path, monkeypatch) -> None:
    live = tmp_path / "live.sqlite"
    with sqlite3.connect(live) as conn:
        conn.execute("create table alembic_version (version_num text)")
        conn.execute("insert into alembic_version values ('0007')")
    saved = updater.backup_database(live, tmp_path / "b")
    assert updater.backup_is_usable(saved, [("0007",)])
    assert not updater.backup_is_usable(saved, [("0008",)])


def test_stale_temporary_copies_are_cleaned_but_a_fresh_one_is_left(tmp_path) -> None:
    live = tmp_path / "live.sqlite"
    _db(live)
    folder = tmp_path / "b"
    folder.mkdir()
    old, fresh = folder / ".x.1.tmp", folder / ".y.2.tmp"
    old.write_bytes(b"x")
    fresh.write_bytes(b"x")
    long_ago = updater.time.time() - 7200
    os.utime(old, (long_ago, long_ago))
    updater.backup_database(live, folder)
    assert not old.exists() and fresh.exists()


# --- release evidence and the kept previous set (#677 S01) -----------------------------------


def test_the_package_fingerprint_follows_the_set_not_the_order() -> None:
    assert updater.packages_digest(["a==1", "b==2"]) == updater.packages_digest(["b==2", "a==1"])
    assert updater.packages_digest(["a==1"]) != updater.packages_digest(["a==2"])
    assert all("vibesynergy==" not in p for p in updater.package_set())


def test_an_update_records_what_ran_before_and_what_runs_now(
    runtime, monkeypatch, tmp_path
) -> None:
    _restart_fixture(runtime, monkeypatch, tmp_path)
    monkeypatch.setattr(updater, "running_instance", lambda settings: _instance())
    new = {"version": "9.9", "commit": NEW, "packages": 3, "packages_digest": "abc123"}
    monkeypatch.setattr(updater, "_new_release", lambda command: new)
    record = _update(runtime)
    assert record["release"] == new
    assert record["previous"]["kept"] is True and record["previous"]["packages_digest"]
    reports = runtime.settings.data_dir / "reports"
    lines = [json.loads(x) for x in (reports / "releases.jsonl").read_text().splitlines()]
    assert lines[-1]["commit"] == NEW and lines[-1]["packages_digest"] == "abc123"
    assert lines[-1]["previous_commit"] and lines[-1]["result"] == record["result"]
    assert (reports / "releases.jsonl").stat().st_mode & 0o777 == 0o600
    _update(runtime)
    assert len((reports / "releases.jsonl").read_text().splitlines()) == 2  # appended, not replaced


def test_the_kept_set_is_used_to_put_the_previous_version_back(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool(monkeypatch, tmp_path)
    settings = runtime.settings
    info = {"kind": "tool", "url": "https://github.com/o/r", "commit": OLD}
    assert updater.keep_previous(settings, info)
    folder = settings.data_dir / updater.PREVIOUS
    assert (folder / "constraints.txt").stat().st_mode & 0o777 == 0o600
    seen = []

    def run(args, timeout=30):
        if "-c" in args:
            seen.append(Path(args[args.index("-c") + 1]).read_text())
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(updater, "_run", run)
    notes: list[str] = []
    assert updater._reinstall("/bin/uv", info, notes.append, settings)
    assert seen == [(folder / "constraints.txt").read_text()]
    # a set kept for another commit is not applied
    seen.clear()
    other = {**info, "commit": NEW}
    assert updater._reinstall("/bin/uv", other, notes.append, settings)
    assert seen == []


def test_a_failing_kept_set_falls_back_to_the_plain_commit(runtime, monkeypatch, tmp_path) -> None:
    _tool(monkeypatch, tmp_path)
    info = {"kind": "tool", "url": "https://github.com/o/r", "commit": OLD}
    updater.keep_previous(runtime.settings, info)
    calls = []

    def run(args, timeout=30):
        calls.append(args)
        return subprocess.CompletedProcess(args, 1 if "-c" in args else 0, "", "no")

    monkeypatch.setattr(updater, "_run", run)
    assert updater._reinstall("/bin/uv", info, lambda t: None, runtime.settings)
    assert len(calls) == 2 and "-c" not in calls[1]


def test_without_a_known_commit_nothing_is_kept(runtime, monkeypatch, tmp_path) -> None:
    assert not updater.keep_previous(runtime.settings, {"commit": None})
    assert not (runtime.settings.data_dir / updater.PREVIOUS).exists()


def test_an_unreadable_kept_set_does_not_stop_the_rollback(runtime, monkeypatch, tmp_path) -> None:
    _tool(monkeypatch, tmp_path)
    info = {"kind": "tool", "url": "https://github.com/o/r", "commit": OLD}
    assert updater.keep_previous(runtime.settings, info)
    kept = runtime.settings.data_dir / updater.PREVIOUS / "constraints.txt"
    kept.unlink()
    kept.mkdir()  # reading it now fails
    monkeypatch.setattr(updater, "_kept_set", lambda settings, commit: kept)
    calls = []

    def run(args, timeout=30):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(updater, "_run", run)
    assert updater._reinstall("/bin/uv", info, lambda t: None, runtime.settings)
    assert calls == [["/bin/uv", "tool", "install", "--force", f"git+https://github.com/o/r@{OLD}"]]


def test_failing_evidence_never_fails_the_update(runtime, monkeypatch) -> None:
    def broken():
        raise ValueError("no metadata")

    monkeypatch.setattr(updater, "release_evidence", broken)
    assert updater._previous_evidence(runtime.settings, {"commit": OLD}) == {"kept": False}


def test_the_kept_record_holds_no_credentials_from_the_url(runtime, monkeypatch, tmp_path) -> None:
    _tool(monkeypatch, tmp_path)
    info = {"kind": "tool", "url": "https://user:secret@example.test/o/r", "commit": OLD}
    assert updater.keep_previous(runtime.settings, info)
    kept = json.loads((runtime.settings.data_dir / updater.PREVIOUS / "release.json").read_text())
    assert kept["url"] == "https://example.test/o/r"


def test_old_update_logs_are_removed_and_other_records_stay(tmp_path) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    names = [f"update-20260101-0000{n:02d}.log" for n in range(updater.KEEP_UPDATE_LOGS + 5)]
    others = ["autodeploy-20250101.log", "releases.jsonl", "update-notes.log"]
    for name in names + others:
        (reports / name).write_text("x\n")

    updater._write(SimpleNamespace(data_dir=tmp_path), {"result": "ok"}, ["2026 done"])

    logs = sorted(p.name for p in reports.glob("update-2*.log"))
    assert len(logs) == updater.KEEP_UPDATE_LOGS
    assert logs[:-1] == names[-(updater.KEEP_UPDATE_LOGS - 1) :]  # the oldest went
    assert (reports / logs[-1]).read_text() == "2026 done\n"
    assert (reports / logs[-1]).stat().st_mode & 0o777 == 0o600
    assert reports.stat().st_mode & 0o777 == 0o700
    assert all((reports / name).exists() for name in others)
