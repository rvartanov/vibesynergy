"""Updates: is a newer VibeSynergy on GitHub, and installing it.

How VibeSynergy was installed decides both:

- ``tool``: ``uv tool install git+https://github.com/…`` (the README's way). The installed
  commit is in the package's ``direct_url.json``; the newest one comes from ``git ls-remote``,
  which uses the same git access as the install (so a private repository works too).
  ``vibesynergy update [--rev <sha|tag>]`` installs that revision (default: the newest commit
  on ``main``) with ``uv tool install --force``, backs up the database, applies the migrations
  with the new code and restarts the user service. It never pushes, tags or releases anything;
  that is ``vibesynergy release``, a maintainer's command (``cut_release``).
- ``checkout``: a git checkout (a developer's, or a server run from one): ``query.about``
  fetches ``main`` there; updating is ``git pull`` plus ``uv sync`` by hand.
- ``container``: the image says which commit it holds (``VIBESYNERGY_COMMIT``); updating is
  pulling the new image.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable, Iterable
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from vibesynergy.core.timeutil import utc_now

# Not inside run(): by then the files on disk are the new version's.
from vibesynergy.query.kb_seeds import NOT_UPDATED

BRANCH = "main"
DEFAULT_URL = "https://github.com/rvartanov/vibesynergy"
SERVICE = "vibesynergy.service"
UNIT = "vibesynergy-update"  # the transient unit "Update now" runs in (survives the restart)
KEEP_BACKUPS = 3
# An update goes through these steps; the record says how far it got. "ok" means all four.
STATES = ("installed", "migrated", "started", "verified")
VERIFY_TRIES = 12  # after a restart: how often the new instance is asked who it is
VERIFY_WAIT = 5  # seconds between those questions


def _run(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None


_URL_USERINFO = re.compile(r"(?<=://)[^/\s@]+@")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Also right after "/", "=" or ":" and before a full stop: a token in a URL path or at the end
# of a sentence is still a token.
_TOKEN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{24,}(?![A-Za-z0-9_-])")
# A full commit id is public and stays, but only where the text says it is one: a credential can
# be 40 hex digits too.
_COMMIT = re.compile(r"[0-9a-f]{40}")
_NAMES_COMMIT = re.compile(
    r"(?:\b(?:no such|unknown) revision[ :'\"`]{1,3}|\bgit\+(?:https?|ssh)://[^\s@?]+@)\Z",
    re.IGNORECASE,
)
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_HOME = re.compile(r"/(?:home|Users)/[^/\s]+")


def _token(found: re.Match[str]) -> str:
    before = found.string[: found.start()]
    commit = _COMMIT.fullmatch(found.group(0)) and _NAMES_COMMIT.search(before)
    return found.group(0) if commit else "[redacted]"


def safe_tail(text: str | None, limit: int = 300) -> str:
    """The end of a command's output as it may go into an update report or ``deploy.json``
    (#677 S04): no credentials in a URL, e-mail address, long key-like value, address or home
    folder name. What is left is the kind of error, not what was being installed or where."""
    value = (text or "").strip()[-limit * 2 :]
    value = _URL_USERINFO.sub("", value)
    value = _EMAIL.sub("[email]", value)
    value = _TOKEN.sub(_token, value)
    value = _IPV4.sub("[address]", value)
    value = _HOME.sub("~", value)
    home = str(Path.home())
    if len(home) > 1:
        value = value.replace(home, "~")
    return value[-limit:]


def _direct_url() -> dict[str, Any]:
    try:
        text = metadata.distribution("vibesynergy").read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return {}
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _uv_tool() -> bool:
    """Running from a ``uv tool`` environment (it leaves a receipt next to the venv)."""
    return (Path(sys.prefix) / "uv-receipt.toml").exists()


def installed(root: Path | None = None) -> dict[str, Any]:
    """How this copy was installed: kind, the git URL it came from, and its commit."""
    if os.environ.get("VIBESYNERGY_CONTAINER") == "1":
        return {
            "kind": "container",
            "url": os.environ.get("VIBESYNERGY_SOURCE") or DEFAULT_URL,
            "commit": os.environ.get("VIBESYNERGY_COMMIT") or None,
        }
    root = root or Path(__file__).resolve().parents[2]
    if (root / ".git").exists():
        return {"kind": "checkout", "url": DEFAULT_URL, "commit": None}
    direct = _direct_url()
    vcs = direct.get("vcs_info") or {}
    if vcs.get("vcs") == "git" and direct.get("url"):
        return {
            "kind": "tool" if _uv_tool() else "other",
            "url": str(direct["url"]),
            "commit": vcs.get("commit_id"),
        }
    return {"kind": "other", "url": DEFAULT_URL, "commit": None}


def latest(url: str) -> str | None:
    """The newest commit on ``main`` of the repository VibeSynergy was installed from."""
    out = _run(["git", "ls-remote", url, f"refs/heads/{BRANCH}"], timeout=20)
    if out is None or out.returncode != 0 or not out.stdout.strip():
        return None
    sha = out.stdout.split()[0]
    return sha if len(sha) == 40 else None


def _titles(url: str, base: str, head: str) -> list[str] | None:
    """What changed, from GitHub (merge commits carry the PR title). None when GitHub won't
    say (a private repository without a token, or no network): the update still shows."""
    if not url.startswith("https://github.com/"):
        return None
    repo = url.removeprefix("https://github.com/").removesuffix(".git").strip("/")
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/compare/{base}...{head}",
        headers={"accept": "application/vnd.github+json", "user-agent": "vibesynergy"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            data = json.loads(reply.read() or b"{}")
    except (OSError, ValueError):
        return None
    titles = []
    for commit in data.get("commits") or []:
        message = str((commit.get("commit") or {}).get("message") or "")
        lines = [line for line in message.splitlines() if line.strip()]
        if lines and lines[0].startswith("Merge pull request") and len(lines) > 1:
            titles.append(lines[1])
    return titles


def check(*, get_latest: Callable[[str], str | None] = latest) -> dict[str, Any] | None:
    """For a tool install or a container: is a newer commit on GitHub. None for a checkout
    (``query.about`` checks that itself) or when GitHub can't be reached."""
    info = installed()
    if info["kind"] == "checkout":
        return None
    head = get_latest(info["url"])
    if head is None or not info["commit"]:
        return None
    available = head != info["commit"]
    titles = (_titles(info["url"], info["commit"], head) or []) if available else []
    return {
        "behind": (len(titles) or 1) if available else 0,
        "count_known": bool(titles) or not available,
        "titles": titles[:20],
        "latest": head,
        "kind": info["kind"],
        "checked_at": utc_now().isoformat(),
    }


def how(kind: str) -> str | None:
    """How to update when this server can't do it itself."""
    return {
        "container": "Pull the newest image and start the container again.",
        "checkout": "In the checkout: git pull, uv sync, vibesynergy db upgrade, then restart.",
        "other": "Install it again from GitHub: uv tool install git+https://github.com/rvartanov/vibesynergy",
    }.get(kind)


# --- updating a tool install -----------------------------------------------------------------


def _uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    for candidate in (Path.home() / ".local/bin/uv", Path.home() / ".cargo/bin/uv"):
        if candidate.exists():
            return str(candidate)
    return None


RESTORE_LOCK_TIMEOUT = 60  # seconds a restore waits for the write lock


def _private_folder(folder: Path) -> None:
    """Create ``folder`` (and parents) and keep it to its owner."""
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)


def _revisions(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
    try:
        return conn.execute("select version_num from alembic_version").fetchall()
    except sqlite3.Error:  # no such table: a database that was never migrated
        return []


def _backup_uri(path: Path) -> str:
    """Read-only address of a finished backup file. The live database is in WAL mode and so
    is every copy of it; a plain read-only open of such a copy leaves ``-wal`` and ``-shm``
    files next to it. A backup is never written again, so it is opened as immutable, which
    creates nothing. Only a copy that came with a filled ``-wal`` file is opened the plain
    way, so that what is in there is read too."""
    wal = path.with_name(path.name + "-wal")
    try:
        filled = wal.stat().st_size > 0
    except OSError:
        filled = False
    return f"file:{path}?mode=ro" if filled else f"file:{path}?mode=ro&immutable=1"


def _remove_backup(path: Path) -> None:
    for name in (path.name, path.name + "-wal", path.name + "-shm"):
        path.with_name(name).unlink(missing_ok=True)


def backup_is_usable(path: Path, revision: list[tuple[Any, ...]] | None = None) -> bool:
    """Whether a backup file opens, passes SQLite's check, holds at least one table and (when
    ``revision`` is given) carries that migration revision. A file of zero bytes opens as an
    empty database and passes SQLite's check, so it is refused on having no tables."""
    try:
        conn = sqlite3.connect(_backup_uri(path), uri=True)
    except sqlite3.Error:
        return False
    try:
        if conn.execute("pragma quick_check").fetchall() != [("ok",)]:
            return False
        if not conn.execute("select 1 from sqlite_master where type = 'table' limit 1").fetchall():
            return False
        return revision is None or _revisions(conn) == revision
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _fsync_folder(folder: Path) -> None:
    """Make a rename in ``folder`` durable (not possible on every platform: then a no-op)."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def backups(folder: Path, prefix: str = "before-update") -> list[Path]:
    """Backups in ``folder``, newest first, that are complete and readable. A copy that was
    cut short is never in this list, so it can never be the one restored."""
    found = sorted(folder.glob(f"{prefix}-*.sqlite"), reverse=True)
    return [path for path in found if backup_is_usable(path)]


def backup_database(db_path: Path, folder: Path, prefix: str = "before-update") -> Path:
    """An online copy of the database (safe while the service writes). It is written under a
    temporary name in the same folder, checked (SQLite's integrity check and the migration
    revision of the source), flushed to disk and only then renamed to its final name, so an
    interrupted or failed copy never looks like a backup. Only after that are the oldest
    usable copies beyond the newest few removed; the copies kept are never replaced by a
    broken one."""
    _private_folder(folder)
    target = folder / f"{prefix}-{utc_now().strftime('%Y%m%d-%H%M%S-%f')}.sqlite"
    temp = folder / f".{target.name}.{os.getpid()}.tmp"
    _remove_stale_temp(folder)
    source = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        try:
            # A backup holds everything the database does: only its owner reads it (#677 S04).
            os.close(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            dest = sqlite3.connect(temp)
            try:
                source.backup(dest)
                dest.commit()
            finally:
                dest.close()  # also when the copy failed or ran out of space
            if not backup_is_usable(temp, _revisions(source)):
                raise sqlite3.DatabaseError("the copy failed its integrity or revision check")
            with temp.open("rb") as handle:
                os.fsync(handle.fileno())
            os.replace(temp, target)
            _fsync_folder(folder)
        except BaseException:
            for leftover in (temp, temp.with_name(temp.name + "-journal")):
                leftover.unlink(missing_ok=True)
            raise
    finally:
        source.close()
    for old in backups(folder, prefix)[KEEP_BACKUPS:]:
        _remove_backup(old)
    return target


def _remove_stale_temp(folder: Path, older_than: float = 3600) -> None:
    """Temporary copies a killed process left behind (an hour old, so never a running one)."""
    for path in folder.glob(".*.tmp*"):
        try:
            if time.time() - path.stat().st_mtime > older_than:
                path.unlink(missing_ok=True)
        except OSError:
            continue


def restore_drill(backup: Path, scratch: Path) -> dict[str, Any]:
    """Restore ``backup`` into the empty folder ``scratch`` and check the result: integrity,
    structure, migration revision and row counts against the backup itself. Returns numbers
    only (how long the restore took, how old the backup is, rows per table), never content;
    ``ok`` says whether the copy can be relied on."""
    started = time.monotonic()
    target = scratch / "restored.sqlite"
    beside = [backup.with_name(backup.name + end) for end in ("-wal", "-shm")]
    there = [path for path in beside if path.exists()]
    counts: dict[str, int] = {}
    try:
        restore_database(backup, target)
        seconds = round(time.monotonic() - started, 3)
        ok = backup_is_usable(target) and schema_fingerprint(target) == schema_fingerprint(backup)
    finally:
        for path in beside:  # what reading the backup left next to it; the folder stays as it was
            if path not in there:
                path.unlink(missing_ok=True)
    if ok:
        reference = sqlite3.connect(_backup_uri(backup), uri=True)
        copy = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        try:
            for table in _tables(reference):
                counts[table] = copy.execute(f"select count(*) from {_quote(table)}").fetchone()[0]
                ok = (
                    ok
                    and counts[table]
                    == (reference.execute(f"select count(*) from {_quote(table)}").fetchone()[0])
                )
        finally:
            reference.close()
            copy.close()
    age = max(0.0, time.time() - backup.stat().st_mtime)
    return {"ok": ok, "restore_seconds": seconds, "backup_age_seconds": round(age), "rows": counts}


def schema_fingerprint(db_path: Path) -> str:
    """The database's structure and migration revision as one comparable value."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "select type, name, coalesce(sql, '') from sqlite_master order by type, name"
        ).fetchall()
        try:
            revision = conn.execute("select version_num from alembic_version").fetchall()
        except sqlite3.Error:
            revision = []
    finally:
        conn.close()
    return hashlib.sha256(repr((rows, revision)).encode()).hexdigest()


def restore_database(backup: Path, db_path: Path, guard: Callable[[], None] | None = None) -> None:
    """Put a backup back in place of the database, safely while the service has it open:
    SQLite's own backup replaces the content in one transaction.

    ``guard`` runs once the restore holds the database's write lock and before anything is
    replaced; when it raises, nothing is put back. From that moment no other connection or
    process can commit a write until the restore is done, so what the guard saw is what the
    restore replaces. (The backup is copied a page at a time: after the first page SQLite
    keeps the destination's write lock until the last page is in.) The guard must not open
    the database file itself: closing such a handle drops this process's locks on the file.

    Raises ``sqlite3.OperationalError`` when the lock cannot be had within
    ``RESTORE_LOCK_TIMEOUT``."""
    source = sqlite3.connect(f"file:{backup}?mode=ro", uri=True)
    try:
        if guard is not None and source.execute("pragma page_count").fetchone()[0] < 2:
            # One page is copied and committed in the same step: the guard would come too late.
            raise sqlite3.OperationalError("the backup holds no tables")
        dest = sqlite3.connect(db_path, timeout=RESTORE_LOCK_TIMEOUT)
        try:
            checked = False

            def progress(status: int, remaining: int, total: int) -> None:
                nonlocal checked
                if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    # The write lock was not had within the time-out; the backup call would
                    # otherwise retry for ever.
                    raise sqlite3.OperationalError("database is locked")
                if guard is not None and not checked and status == sqlite3.SQLITE_OK:
                    checked = True  # the first page is in: the lock is held, nothing committed
                    guard()

            with dest:
                source.backup(dest, pages=1 if guard is not None else -1, progress=progress)
        finally:
            dest.close()
    finally:
        source.close()


class RestoreRefused(RuntimeError):
    """The database was written to after the backup, or that cannot be ruled out: putting the
    backup back could lose a write."""

    def __init__(self, tables: list[str], reason: str | None = None) -> None:
        self.tables = tables
        self.reason = reason or (
            "the database changed after the backup was made (in: "
            + ", ".join(tables)
            + "), and putting it back would lose those changes"
        )
        super().__init__(
            f"The backup is not put back: {self.reason}. The migration stopped halfway;"
            " restore the backup by hand once nothing writes any more."
        )


_READ_HEADER = "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read(28))"


def _change_counter(db_path: Path) -> bytes:
    """The file change counter in the database header: every commit in a rollback journal
    mode raises it, and it can be read while SQLite keeps readers out.

    Read by another process, never by this one: closing a handle on the database file drops
    every lock this process holds on it (the restore's own included), after which another
    process could write in the middle of the restore."""
    out = subprocess.run(
        [sys.executable, "-I", "-c", _READ_HEADER, str(db_path)],
        capture_output=True,
        timeout=30,
        check=False,
    )
    if out.returncode != 0 or len(out.stdout) != 28:
        raise OSError("the database header could not be read")
    return out.stdout[24:28]


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _tables(conn: sqlite3.Connection) -> dict[str, str]:
    """Ordinary tables and how they are defined; SQLite's own, alembic's revision and
    virtual tables (their content lives in shadow tables, which are listed) left out."""
    rows = conn.execute("select name, coalesce(sql, '') from sqlite_master where type = 'table'")
    return {
        name: sql
        for name, sql in rows
        if not name.startswith("sqlite_")
        and name != "alembic_version"
        and not sql.upper().startswith("CREATE VIRTUAL")
    }


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"pragma table_info({_quote(table)})")]


def _content(conn: sqlite3.Connection, table: str, columns: list[str]) -> str:
    digest = hashlib.sha256()
    cols = ", ".join(_quote(c) for c in columns)
    try:
        rows = conn.execute(f"select {cols} from {_quote(table)} order by rowid")
    except sqlite3.OperationalError:  # WITHOUT ROWID: a scan goes in key order
        rows = conn.execute(f"select {cols} from {_quote(table)}")
    for row in rows:
        digest.update(repr(row).encode())
    return digest.hexdigest()


def changed_since_backup(backup: Path, live: sqlite3.Connection) -> list[str]:
    """Tables of the backup whose rows differ in the live database: writes made after the
    backup. A table the migration altered is compared on the columns the backup has (columns
    the migration added are not a write). A table that is gone, or that lost or renamed a
    column, cannot be compared, so it counts as changed: that errs towards refusing."""
    old = sqlite3.connect(f"file:{backup}?mode=ro", uri=True)
    try:
        now = _tables(live)
        changed = []
        for name in _tables(old):
            columns = _columns(old, name)
            if (
                name not in now
                or not set(columns) <= set(_columns(live, name))
                or _content(old, name, columns) != _content(live, name, columns)
            ):
                changed.append(name)
        return sorted(changed)
    finally:
        old.close()


def restore_after_failed_migration(backup: Path | None, db_path: Path) -> bool:
    """A migration that stops halfway leaves tables changed without the revision moving, and
    it cannot run again. When the structure differs from the backup made just before, put
    that backup back. Returns whether it did.

    The service may keep writing during an update (#305). The restore takes the database's
    write lock first, compares every table of the backup with the live one while holding it
    (altered tables on the columns the backup has), and only then replaces the content, so no
    write can land between the check and the restore. When any table differs, the lock
    cannot be had, or the check itself fails, it raises ``RestoreRefused`` and leaves the
    database (and the backup) as they are."""
    if backup is None or not backup.exists():
        return False
    try:
        return _restore_if_unchanged(backup, db_path)
    except (sqlite3.Error, OSError, subprocess.SubprocessError) as exc:
        # Not checked is not restored: whatever went wrong, the database stays as it is.
        raise RestoreRefused([], f"the database could not be checked and locked ({exc})") from exc


def _restore_if_unchanged(backup: Path, db_path: Path) -> bool:
    if schema_fingerprint(backup) == schema_fingerprint(db_path):
        return False

    def compare() -> tuple[list[str], bytes | None]:
        """The changed tables, and in a rollback journal mode the file's change counter of
        the state that was compared (None in WAL mode, where the file does not show commits)."""
        live = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, isolation_level=None)
        try:
            live.execute("begin")  # one snapshot for the whole comparison
            changed = changed_since_backup(backup, live)
            wal = live.execute("pragma journal_mode").fetchone()[0].lower() == "wal"
            # Still inside the read transaction: in a rollback journal mode nobody can commit
            # while it is open, so this is the counter of exactly what was compared.
            counter = None if wal else _change_counter(db_path)
            live.execute("commit")
            return changed, counter
        finally:
            live.close()

    # First an early look without the write lock: a refusal here changes nothing.
    changed, counter = compare()
    if changed:
        raise RestoreRefused(changed)

    def guard() -> None:
        # The write lock is ours now: nothing can commit from here to the end of the restore.
        if counter is None:
            # WAL: readers go on, so compare again; this is what the restore replaces.
            changed, now = compare()
            if now is not None:
                raise RestoreRefused([], "the journal mode changed during the check")
        else:
            # A rollback journal mode keeps readers out as well. Every commit raises the
            # file's change counter, so an unchanged counter means nothing was committed
            # since the comparison above.
            changed = []
            if _change_counter(db_path) != counter:
                raise RestoreRefused([], "a write was made just before the restore")
        if changed:
            raise RestoreRefused(changed)

    try:
        restore_database(backup, db_path, guard)
    except sqlite3.OperationalError as exc:
        raise RestoreRefused([], f"the database stayed busy ({exc})") from exc
    return True


def _service_active() -> bool:
    out = _run(["systemctl", "--user", "is-active", SERVICE], timeout=10)
    return bool(out and out.stdout.strip() in ("active", "activating", "reloading"))


def _head_revision(db_path: Path) -> str | None:
    """The migration revision the database is at now."""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        rows = _revisions(conn)
    finally:
        conn.close()
    return str(rows[0][0]) if len(rows) == 1 else None


def running_instance(settings: Any) -> dict[str, Any] | None:
    """Ask the portal on this machine which build it runs (``/version``): commit, database
    revision and start time. None when it does not answer or the portal is switched off."""
    from vibesynergy.portal.app import portal_enabled, portal_port

    if not portal_enabled(settings):
        return None
    url = f"http://127.0.0.1:{portal_port(settings)}/version"
    try:
        with urllib.request.urlopen(url, timeout=5) as reply:  # fixed local URL
            data = json.loads(reply.read() or b"{}")
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _is_new_instance(
    seen: dict[str, Any] | None, commit: str | None, revision: str | None, since: datetime
) -> str | None:
    """None when ``seen`` is the instance that was just started on the new commit and
    revision; otherwise what is wrong, in a few words."""
    if seen is None:
        return "the service does not answer yet"
    if not commit or not revision:
        return "the expected commit or database revision is unknown"
    if str(seen.get("commit") or "")[:7] != commit[:7]:
        return "the service still runs another version"
    if seen.get("schema") != revision:
        return "the service reads another database revision"
    try:
        started = datetime.fromisoformat(str(seen.get("started_at")))
    except ValueError:
        return "the service does not say when it started"
    if started < since:
        return "the service was not restarted"
    return None


def _restart_and_verify(
    settings: Any, record: dict[str, Any], restart: bool, note: Callable[[str], None]
) -> str | None:
    """Restart the service and wait until the new instance proves itself: the commit and
    database revision this update installed, and a start after the restart was asked for (an
    old instance that is still running is "active" too). Returns what is missing, or None
    when verified. ``record["states"]`` gets ``started`` and ``verified``."""
    states = record["states"]
    if not restart:
        note("Restart the service to run the new version: systemctl --user restart " + SERVICE)
        return "the service was not restarted (not asked for)"
    if not _service_active():
        note("No running user service found: restart VibeSynergy yourself.")
        return "no running user service to restart"
    note("Restarting the service")
    asked = utc_now()
    out = _run(["systemctl", "--user", "restart", SERVICE], timeout=120)
    if out is None or out.returncode != 0:
        return "the restart was refused (the old version may still run)"
    problem = "the service did not come back after the restart"
    commit, revision = record.get("commit"), _head_revision(settings.db_path)
    for _ in range(VERIFY_TRIES):
        time.sleep(VERIFY_WAIT)
        if not _service_active():
            problem = "the service did not come back after the restart"
            continue
        states["started"] = True
        seen = running_instance(settings)
        if not settings.portal.get("enabled", True):
            return "the portal is switched off, so the new version could not be asked for"
        problem = _is_new_instance(seen, commit, revision, asked) or ""
        if not problem:
            states["verified"] = True
            note(f"The new version ({str(commit)[:7]}) runs")
            return None
    return problem


def run(
    settings: Any,
    *,
    restart: bool,
    say: Callable[[str], None] = print,
    rev: str | None = None,
) -> dict[str, Any]:
    """Update a tool install: install ``rev`` (default: the newest commit on ``main``), backup,
    migrations, restart. Nothing is pushed, tagged or released. Writes the result to
    ``deploy.json`` and a log to ``reports/update-*.log``; returns the record."""
    info = installed()
    if info["kind"] != "tool":
        raise ValueError(how(info["kind"]) or "This install can't update itself.")
    uv = _uv()
    if uv is None:
        raise ValueError("uv is not found; update with: uv tool install --force git+" + DEFAULT_URL)
    target = rev or latest(info["url"])
    if not target:
        raise ValueError("Can't reach GitHub to find the newest version; give one with --rev.")
    check_rev(target)
    lines: list[str] = []

    def note(text: str) -> None:
        lines.append(f"{utc_now().isoformat(timespec='seconds')} {text}")
        say(text)

    record: dict[str, Any] = {
        "at": utc_now().isoformat(),
        "result": "failed",
        "migrated": False,
        "states": dict.fromkeys(STATES, False),
    }
    try:
        record["rev"] = target
        record["previous"] = _previous_evidence(settings, info)
        # ``uv tool upgrade`` would put back the revision pinned in the uv receipt, so the
        # wanted revision is installed explicitly.
        note(f"Installing {target[:12]}")
        install = _run([uv, "tool", "install", "--force", f"git+{info['url']}@{target}"], 900)
        if install is None or install.returncode != 0:
            raise RuntimeError(
                f"uv tool install failed: {safe_tail(install.stderr if install else '', 500)}"
            )
        note((safe_tail(install.stderr or install.stdout, 200).splitlines() or ["installed"])[-1])
        # Tested dependency set (#677 S01): the install above resolves freely, the release was
        # tested with the versions in uv.lock. The new version carries that set; install it
        # again with the set as constraints so the running versions are the tested ones.
        pinned = _tested_set()
        if pinned is None:
            note("This version carries no tested dependency set; the dependencies are as resolved.")
        else:
            note("Installing the tested dependency versions")
            with tempfile.TemporaryDirectory() as folder:
                copy = Path(folder) / "constraints.txt"
                copy.write_bytes(pinned.read_bytes())
                pin = _run(
                    [
                        uv,
                        "tool",
                        "install",
                        "--force",
                        "-c",
                        str(copy),
                        f"git+{info['url']}@{target}",
                    ],
                    900,
                )
            if pin is None or pin.returncode != 0:
                record["rolled_back"] = _reinstall(uv, info, note, settings)
                raise RuntimeError(
                    f"installing the tested dependency versions failed: "
                    f"{safe_tail(pin.stderr if pin else '', 500)}"
                )
        # The backup right before the migration, not before the (minutes long) upgrade: the
        # service keeps writing meanwhile, and every write after the backup is one a restore
        # would have to give up (#305).
        try:
            backup = backup_database(settings.db_path, settings.data_dir / "backups")
        except (OSError, sqlite3.Error) as exc:
            record["rolled_back"] = _reinstall(uv, info, note, settings)
            raise RuntimeError(f"the database could not be backed up: {exc}") from exc
        record["backup"] = str(backup)
        note(f"Database backed up to {backup}")
        command = Path(sys.prefix) / "bin" / "vibesynergy"
        migrate = _run([str(command), "db", "upgrade"], timeout=900)
        if migrate is None or migrate.returncode != 0:
            output = safe_tail(migrate.stdout if migrate else "", 500)
            # Back to where it was: the database as it was before, and the version that ran.
            # The service was not restarted, so it keeps working on what it had. A restore
            # that would drop writes made since the backup is refused and left to the owner.
            try:
                if restore_after_failed_migration(backup, settings.db_path):
                    note("The database is back as it was before the update")
            except RestoreRefused as exc:
                record["restore_refused"] = exc.tables or [exc.reason]
                note(str(exc))
            record["rolled_back"] = _reinstall(uv, info, note, settings)
            raise RuntimeError(f"db upgrade failed (the backup is {backup}): {output}")
        record["migrated"] = True
        record["states"]["installed"] = record["states"]["migrated"] = True
        note("Database up to date")
        _, failed, detail = (migrate.stdout or "").partition(NOT_UPDATED)
        if failed:
            # The new version runs fine on it, so no rollback; the fixed line is what the
            # deploy workflow reports (#1004).
            record["knowledge_base"] = "not updated"
            note(f"{NOT_UPDATED}{safe_tail(detail[:500], 500)}")
        after = _run([str(command), "version"], timeout=60)
        record["commit"] = _new_commit()
        record["release"] = _new_release(str(command))
        if after is not None:
            note(safe_tail(after.stdout, 200) or "new version installed")
        problem = _restart_and_verify(settings, record, restart, note)
        if problem:
            record["problem"] = problem
            record["result"] = "partial"
            note(
                f"Update incomplete: {problem}. The new version is installed and the database "
                "is migrated; it is not shown to run yet."
            )
        else:
            record["result"] = "ok"
    except (RuntimeError, OSError, sqlite3.Error) as exc:
        note(f"Update failed: {exc}")
        if record.get("rolled_back") and info.get("commit"):
            record["rolled_back_to"] = info["commit"][:7]
            note(f"Rolled back to {info['commit'][:7]}")
        elif "rolled_back" in record:
            note("Not rolled back: put the previous version back by hand before a restart.")
    finally:
        _write(settings, record, lines)
    return record


def _tested_set() -> Path | None:
    """The dependency set the installed version was tested with (``constraints.txt``, the
    export of ``uv.lock`` that the wheel carries), or None for a version that has none. Read
    fresh: this process still runs the old code, the files are the new version's."""
    found = sorted(
        Path(sys.prefix).glob("lib/python*/site-packages/vibesynergy/_docs/constraints.txt")
    )
    return found[0] if found else None


def check_rev(rev: str) -> str:
    """A revision for ``uv tool install git+url@rev``: a commit, tag or branch name, never an
    option or a URL part."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}", rev) or ".." in rev:
        raise ValueError(f"{rev!r} is not a commit, tag or branch name.")
    return rev


def _reinstall(
    uv: str, info: dict[str, Any], note: Callable[[str], None], settings: Any = None
) -> bool:
    """Install the commit that ran before the update again, with the dependency versions it
    ran with when those were kept (``keep_previous``)."""
    commit, url = info.get("commit"), info.get("url")
    if not commit or not url:
        note("The previous version could not be put back by itself: its commit is unknown.")
        return False
    kept = _kept_set(settings, commit) if settings is not None else None
    out = None
    if kept is not None:
        try:
            with tempfile.TemporaryDirectory() as folder:
                copy = Path(folder) / "constraints.txt"
                copy.write_bytes(kept.read_bytes())
                out = _run(
                    [uv, "tool", "install", "--force", "-c", str(copy), f"git+{url}@{commit}"],
                    timeout=900,
                )
        except OSError:
            out = None  # an unreadable kept set never stands in the way of the rollback
        if out is None or out.returncode != 0:
            note("The kept dependency set did not install; the previous commit is resolved fresh.")
            out = None
        else:
            note("The kept dependency versions are used")
    if out is None:
        out = _run([uv, "tool", "install", "--force", f"git+{url}@{commit}"], timeout=900)
    if out is None or out.returncode != 0:
        note(
            f"Putting the previous version back failed: {safe_tail(out.stderr if out else '', 300)}"
        )
        return False
    note(f"The previous version ({commit[:7]}) is installed again")
    return True


def _new_release(command: str) -> dict[str, Any] | None:
    """Version, commit and dependency fingerprint of the install that just happened, asked of
    the new code (this process still runs the old one)."""
    out = _run([command, "version", "--json"], timeout=60)
    if out is None or out.returncode != 0:
        return None
    try:
        value = json.loads(out.stdout)
    except ValueError:
        return None
    keys = ("version", "commit", "packages", "packages_digest")
    return {k: value[k] for k in keys if k in value} if isinstance(value, dict) else None


def _new_commit() -> str | None:
    """The commit the upgrade installed (read fresh: this process still runs the old code)."""
    receipt = list(Path(sys.prefix).glob("lib/python*/site-packages/vibesynergy-*.dist-info"))
    for dist in receipt:
        try:
            data = json.loads((dist / "direct_url.json").read_text())
        except (OSError, ValueError):
            continue
        commit = (data.get("vcs_info") or {}).get("commit_id")
        if commit:
            return commit
    return None


@functools.cache
def package_set() -> tuple[str, ...]:
    """Every installed package of this environment as ``name==version``, sorted, without
    VibeSynergy itself: the dependency set that actually runs (#677 S01). Cannot change
    while the process runs."""
    found: set[str] = set()
    for dist in metadata.distributions():
        try:
            name, version = dist.metadata["Name"], dist.version
        except (AttributeError, KeyError, TypeError, OSError):
            continue  # a damaged entry: left out, never a reason to fail
        if name and version and name.lower().replace("_", "-") != "vibesynergy":
            found.add(f"{name.lower().replace('_', '-')}=={version}")
    return tuple(sorted(found))


def packages_digest(packages: Iterable[str] | None = None) -> str:
    """A short fingerprint of a dependency set: equal sets give the same text, so two installs
    (or an install and the tested set) can be compared at a glance."""
    lines = package_set() if packages is None else tuple(sorted(packages))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def release_evidence() -> dict[str, Any]:
    """What this install is, for the release record: version, commit, and the dependency set
    by count and fingerprint (no package names beyond what ``uv.lock`` already publishes)."""
    from vibesynergy.query import about

    build = about.build()
    return {
        "version": build["version"],
        "commit": build["commit"],
        "packages": len(package_set()),
        "packages_digest": packages_digest(),
    }


def _previous_evidence(settings: Any, info: dict[str, Any]) -> dict[str, Any]:
    """What runs before the update, for the record, and whether its dependency set was kept.
    Evidence is never a reason to fail an update, so nothing raised here gets out."""
    try:
        previous = {k: v for k, v in release_evidence().items() if k != "packages"}
    except Exception:
        previous = {}
    try:
        previous["kept"] = keep_previous(settings, info)
    except Exception:
        previous["kept"] = False
    return previous


PREVIOUS = "previous-package"  # folder in the data dir: the set the last install ran with


def keep_previous(settings: Any, info: dict[str, Any]) -> bool:
    """Keep what is about to be replaced, so a rollback restores the same versions and not a
    fresh resolution (#677 S01): the exact dependency set and the commit, one generation.
    Never fatal: without it a rollback installs the previous commit as before."""
    if not info.get("commit"):
        return False
    folder = settings.data_dir / PREVIOUS
    try:
        _private_folder(folder)
        evidence = {
            **release_evidence(),
            "commit": info["commit"],  # the install being replaced, as the uv receipt names it
            "at": utc_now().isoformat(),
            "url": _URL_USERINFO.sub("", str(info.get("url") or "")) or None,
        }
        for name, content in (
            ("constraints.txt", "\n".join(package_set()) + "\n"),
            ("release.json", json.dumps(evidence, indent=2)),
        ):
            tmp = folder / f"{name}.tmp"
            fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(content)
            os.replace(tmp, folder / name)
    except OSError:
        return False
    return True


def _kept_set(settings: Any, commit: str) -> Path | None:
    """The kept dependency set, when it belongs to ``commit``."""
    folder = settings.data_dir / PREVIOUS
    try:
        meta = json.loads((folder / "release.json").read_text())
    except (OSError, ValueError):
        return None
    pins = folder / "constraints.txt"
    return pins if meta.get("commit") == commit and pins.is_file() else None


def _append_history(reports: Path, record: dict[str, Any]) -> None:
    """One line per update in ``reports/releases.jsonl``, kept (``deploy.json`` holds only the
    last): when, result, what ran before and what runs now, and the dependency fingerprints."""
    release = record.get("release") or {}
    previous = record.get("previous") or {}
    line = {
        "at": record.get("at"),
        "result": record.get("result"),
        "rev": record.get("rev"),
        "version": release.get("version"),
        "commit": record.get("commit"),
        "packages_digest": release.get("packages_digest"),
        "previous_version": previous.get("version"),
        "previous_commit": previous.get("commit"),
        "previous_packages_digest": previous.get("packages_digest"),
        "rolled_back": record.get("rolled_back"),
    }
    try:
        fd = os.open(reports / "releases.jsonl", os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as handle:
            handle.write(json.dumps(line) + "\n")
    except OSError:
        pass  # evidence is never a reason to fail an update


KEEP_UPDATE_LOGS = 20


def _prune_logs(reports: Path) -> None:
    """Keep the newest update logs (#677 S04). Only the files ``update`` writes itself: the
    release history and other scripts' logs stay. Never a reason to fail an update."""
    stamped = f"update-{'[0-9]' * 8}-{'[0-9]' * 6}.log"  # the name sorts by time
    for old in sorted(reports.glob(stamped), reverse=True)[KEEP_UPDATE_LOGS:]:
        try:
            old.unlink(missing_ok=True)
        except OSError:
            continue


def _write(settings: Any, record: dict[str, Any], lines: list[str]) -> None:
    reports = settings.data_dir / "reports"
    _private_folder(reports)
    stamp = utc_now().strftime("%Y%m%d-%H%M%S")
    log = reports / f"update-{stamp}.log"
    fd = os.open(log, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write("\n".join(lines) + "\n")
    _prune_logs(reports)
    _append_history(reports, record)
    target = settings.data_dir / "deploy.json"
    tmp = target.with_suffix(".tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps(record, indent=2))
    os.replace(tmp, target)


# --- "Update now" from the portal ------------------------------------------------------------


def unit_state() -> dict[str, Any] | None:
    """The running update, if any (the transient unit is gone once it has finished)."""
    out = _run(["systemctl", "--user", "show", f"{UNIT}.service", "-p", "ActiveState"], 10)
    if out is None or out.returncode != 0:
        return None
    state = out.stdout.strip().partition("=")[2]
    return {"unit": UNIT, "running": state in ("activating", "active", "reloading")}


def start() -> None:
    """Run ``vibesynergy update --yes --restart`` in its own transient user unit, so the
    restart of the service does not end it."""
    command = Path(sys.prefix) / "bin" / "vibesynergy"
    out = _run(
        [
            "systemd-run",
            "--user",
            f"--unit={UNIT}",
            "--collect",
            "--quiet",
            str(command),
            "update",
            "--yes",
            "--restart",
        ],
        timeout=20,
    )
    if out is None or out.returncode != 0:
        detail = safe_tail(out.stderr if out else "systemd-run is not available", 200)
        raise ValueError(f"The update could not be started: {detail}")
