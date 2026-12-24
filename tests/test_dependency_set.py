"""Tests and delivery use the same dependency versions (#677 S01).

``docs/constraints.txt`` is the export of ``uv.lock`` the wheel carries; the updater installs a
tool with it as constraints; ``tools/lock_parity.py`` compares an install with it. All data is
synthetic."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from vibesynergy import updater

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import lock_parity  # noqa: E402

OLD, NEW = "a" * 40, "b" * 40
EXPORT = [
    "uv",
    "export",
    "--frozen",
    "--no-dev",
    "--no-emit-project",
    "--no-hashes",
    "--no-header",
    "--no-annotate",
]


def test_the_shipped_set_is_the_export_of_the_lock() -> None:
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    out = subprocess.run(EXPORT, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert (ROOT / "docs" / "constraints.txt").read_text(encoding="utf-8") == out.stdout, (
        "docs/constraints.txt is out of date: run "
        "`uv export --frozen --no-dev --no-emit-project --no-hashes --no-header --no-annotate "
        "> docs/constraints.txt`"
    )


def test_parity_names_every_kind_of_difference() -> None:
    tested = lock_parity.pins(
        "alpha==1.0\nBeta_Two==2.0\ngamma==3.0\ndelta==4.0 ; sys_platform == 'win32'\n"
    )
    have = {"alpha": "1.0", "beta-two": "2.1", "extra": "9", "pip": "1", "vibesynergy": "0"}
    assert lock_parity.differences(tested, have) == [
        "differs: beta-two tested 2.0, installed 2.1",
        "missing: gamma==3.0",
        "not in the tested set: extra==9",
    ]
    assert lock_parity.differences(tested, {**have, "beta-two": "2.0", "gamma": "3.0"}) == [
        "not in the tested set: extra==9"
    ]


def test_a_missing_package_whose_marker_applies_here_is_reported() -> None:
    tested = lock_parity.pins(
        "alpha==1.0 ; sys_platform != 'emscripten'\n"
        "beta==2.0 ; implementation_name != 'PyPy' and python_full_version >= '3.9'\n"
        "gamma==3.0 ; sys_platform == 'emscripten'\n"
        "delta==4.0 ; python_full_version < '3.9' or sys_platform == 'emscripten'\n"
        "omega==5.0 ; python_version >= '3.9'\n"
    )
    assert lock_parity.differences(tested, {}) == [
        "missing: alpha==1.0",
        "missing: beta==2.0",
        "missing: omega==5.0",
    ]


@pytest.mark.parametrize("marker", ["(os_name == 'nt')", "extra == 'x'", "os_name in 'nt'"])
def test_a_marker_the_check_cannot_read_is_an_error_not_a_pass(marker) -> None:
    with pytest.raises(ValueError, match="marker"):
        lock_parity.differences(lock_parity.pins(f"alpha==1.0 ; {marker}\n"), {})


def test_this_environment_matches_the_lock() -> None:
    # The test environment is `uv sync --locked`: it has the dev tools on top, so only the
    # versions of the shipped set are compared.
    tested = lock_parity.pins((ROOT / "docs" / "constraints.txt").read_text(encoding="utf-8"))
    have = lock_parity.installed()
    wrong = [
        d for d in lock_parity.differences(tested, have) if d.startswith(("differs", "missing"))
    ]
    assert not wrong, wrong


# --- the updater installs the tested set ---------------------------------------------------


def _tool_with_set(monkeypatch, tmp_path: Path, *, shipped: bool) -> None:
    monkeypatch.delenv("VIBESYNERGY_CONTAINER", raising=False)
    venv = tmp_path / "venv"
    monkeypatch.setattr(updater.sys, "prefix", str(venv))
    venv.mkdir(exist_ok=True)
    (venv / "uv-receipt.toml").write_text("")
    if shipped:
        docs = venv / "lib" / "python3.12" / "site-packages" / "vibesynergy" / "_docs"
        docs.mkdir(parents=True)
        (docs / "constraints.txt").write_text("alpha==1.0\n")
    direct = {"url": "https://github.com/o/r", "vcs_info": {"vcs": "git", "commit_id": OLD}}
    monkeypatch.setattr(updater, "_direct_url", lambda: direct)
    real = updater.installed
    monkeypatch.setattr(updater, "installed", lambda root=None: real(root or tmp_path / "pkg"))
    monkeypatch.setattr(updater, "_uv", lambda: "/bin/uv")
    monkeypatch.setattr(updater, "_new_commit", lambda: NEW)
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)


def _update(runtime, monkeypatch, fail_pinned: bool = False):
    calls: list[list[str]] = []

    def run(args, timeout=30):
        calls.append(args)
        constrained = "-c" in args
        code = 1 if constrained and fail_pinned else 0
        if args[:3] == ["systemctl", "--user", "is-active"]:
            return subprocess.CompletedProcess(args, 0, "active\n", "")
        return subprocess.CompletedProcess(args, code, "ok\n", "boom\n" if code else "")

    monkeypatch.setattr(updater, "_run", run)
    runtime.settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(runtime.settings.db_path) as conn:
        conn.execute("create table if not exists t (x)")
    said: list[str] = []
    record = updater.run(runtime.settings, restart=False, say=said.append, rev=NEW)
    return record, calls, said


def test_an_update_installs_the_version_with_the_tested_set_as_constraints(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool_with_set(monkeypatch, tmp_path, shipped=True)
    record, calls, _ = _update(runtime, monkeypatch)
    installs = [c for c in calls if c[1:3] == ["tool", "install"]]
    # installed and migrated; without a restart the update is "partial" by design (#676)
    assert record["states"]["installed"] and record["states"]["migrated"]
    assert record["result"] == "partial" and "not restarted" in record["problem"]
    assert len(installs) == 2 and "-c" not in installs[0] and "-c" in installs[1]
    assert installs[1][-1] == f"git+https://github.com/o/r@{NEW}"


def test_a_version_without_a_tested_set_is_installed_as_before(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool_with_set(monkeypatch, tmp_path, shipped=False)
    record, calls, said = _update(runtime, monkeypatch)
    # installed and migrated; without a restart the update is "partial" by design (#676)
    assert record["states"]["installed"] and record["states"]["migrated"]
    assert record["result"] == "partial" and "not restarted" in record["problem"]
    assert len([c for c in calls if c[1:3] == ["tool", "install"]]) == 1
    assert any("no tested dependency set" in line for line in said)


def test_a_failing_pinned_install_puts_the_previous_version_back(
    runtime, monkeypatch, tmp_path
) -> None:
    _tool_with_set(monkeypatch, tmp_path, shipped=True)
    record, calls, _ = _update(runtime, monkeypatch, fail_pinned=True)
    assert record["result"] == "failed" and not record["migrated"]
    assert record["rolled_back"] is True
    assert calls[-1][-1] == f"git+https://github.com/o/r@{OLD}"
    assert not any(c[1:3] == ["db", "upgrade"] for c in calls)
