"""``vibesynergy support bundle`` (#677 S04): marker values go in everywhere, none comes out."""

from __future__ import annotations

import io
import json
import sqlite3
import stat
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from vibesynergy import support, updater
from vibesynergy.cli.main import app
from vibesynergy.core.secrets import SecretStore
from vibesynergy.store import db

# Synthetic stand-ins for what must never leave an install.
MARKERS = (
    "MarkerName",
    "marker@example.test",
    "marker-host.example.test",
    "192.0.2.77",
    "markertoken-0123456789abcdefghijklmnop",
    "/home/markeruser",
    "markeruser",
    "81.7",  # a health value
    "4711001",  # an account id
)


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A config, database, secret store and update records full of markers."""
    monkeypatch.delenv("VIBESYNERGY_DATA_DIR", raising=False)
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    monkeypatch.setattr(support, "_journal", lambda: None)
    data = tmp_path / "data"
    config = tmp_path / "config.toml"
    config.write_text(
        f"""
[paths]
data_dir = "{data}"
[user]
units = "metric"
timezone = "UTC"
home_town = "MarkerName"
max_hr = 181
[server]
public_url = "https://marker-host.example.test"
[mail]
username = "marker@example.test"
smtp_password = "markertoken-0123456789abcdefghijklmnop"
[sources.strava]
enabled = true
client_id = 4711001
[knowledge]
private_markers = ["MarkerName", "192.0.2.77", "81.7"]
MarkerName = true
markeruser = "x"
"marker.example.test" = "x"
[sources.markeruser]
enabled = true
[coach_runner.signin.markeruser]
enabled = true
["MarkerName section"]
x = 1
[publication]
targets = ["strava"]
[dropfolder]
dir = "/home/markeruser/drop"
"""
    )
    SecretStore(tmp_path / "secrets", "strava").set(
        "token", {"access_token": "markertoken-0123456789abcdefghijklmnop"}
    )
    (data / "db").mkdir(parents=True)
    engine = db.create_db_engine(data / "db" / "vibesynergy.sqlite")
    db.upgrade(engine)
    engine.dispose()
    conn = sqlite3.connect(data / "db" / "vibesynergy.sqlite")
    with conn:
        conn.execute(
            "INSERT INTO dataset_state (source, dataset, last_error) VALUES (?, ?, ?)",
            ("strava", "activities", "HTTPStatusError: MarkerName 81.7 marker@example.test"),
        )
    conn.close()
    reports = data / "reports"
    reports.mkdir()
    marked = " ".join(MARKERS)
    (reports / "releases.jsonl").write_text(
        json.dumps({"at": "2026-01-02T03:04:05+00:00", "result": "ok", "rev": marked,
                    "version": "0.1.0-beta.0.1", "commit": "a" * 40, "previous_version": marked})
        + f"\n{marked}\n"
    )  # fmt: skip
    (reports / "update-20260102-030405.log").write_text(
        f"2026-01-02T03:04:05+00:00 Update failed: db upgrade failed {marked} IntegrityError\n"
        f"{marked}\n"
        f"2026-01-02T03:04:06+00:00 {marked}\n"
    )
    return config


def _open(content: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(content)) as bundle:
        return {name: bundle.read(name).decode() for name in bundle.namelist()}


def _log(tmp_path: Path) -> Path:
    log = tmp_path / "service.log"
    log.write_text(
        "2026-01-02 03:04:05,001 ERROR vibesynergy.sync.engine: MarkerName marker@example.test\n"
        "Traceback (most recent call last):\n"
        '  File "/home/markeruser/src/MarkerName/venv/lib/site-packages/'
        'vibesynergy/sync/engine.py",'
        " line 12, in run\n"
        "    send('markertoken-0123456789abcdefghijklmnop')\n"
        '  File "/home/x/src/markeruser/tool.py", line 3, in main\n'
        "httpx.ConnectError: https://marker-host.example.test/4711001 192.0.2.77\n"
        "[parameters: ('MarkerName', 81.7)]\n"
        "2026-01-02 03:04:06,001 INFO vibesynergy.sync: MarkerName\n"
        'INFO:     192.0.2.77:5000 - "GET /athlete/4711001 HTTP/1.1" 500 Internal Server Error\n'
    )
    return log


def test_bundle_holds_no_marker_and_keeps_what_helps(install: Path, tmp_path: Path) -> None:
    files = _open(support.build(install, _log(tmp_path)))
    for name, text in files.items():
        for marker in MARKERS:
            # the package list and fingerprints are the code's own numbers
            if name == "version.json" and marker == "81.7":
                continue
            assert marker not in text, f"{marker} in {name}"

    health = json.loads(files["health.json"])
    assert health["secrets_key"] == "ok"
    assert health["database"]["quick_check"] == "ok"
    assert health["database"]["revision"] == [health["database"]["expected_revision"]]
    assert health["database"]["datasets"][0]["error_class"] == ["HTTPStatusError"]

    config = json.loads(files["config.json"])
    assert config["user"] == {
        "units": "metric",
        "timezone": "set",
        "max_hr": "set",
        "(other keys)": 1,
    }
    assert config["sources"]["strava"] == {"enabled": True, "client_id": "set"}
    assert config["sources"]["(other keys)"] == 1
    assert config["mail"]["smtp_password"] == "set"
    # A made-up key is counted, never shown, also when it is spelled like a setting.
    assert config["knowledge"] == {"private_markers": "set", "(other keys)": 3}
    assert config["coach_runner"] == {"signin": {"(other keys)": 1}}
    assert config["publication"]["targets"] == ["strava"]
    assert "MarkerName section" not in config

    updates = json.loads(files["updates.json"])
    assert updates["history"][0]["release"]["commit"] == "a" * 40
    assert updates["logs"] == [["2026-01-02T03:04:05+00:00 Update failed IntegrityError"]]

    assert files["log.txt"].splitlines() == [
        "2026-01-02 03:04:05,001 ERROR vibesynergy.sync.engine",
        "Traceback",
        "  vibesynergy/sync/engine.py:12 in run",
        "httpx.ConnectError",
        "HTTP GET 500",
    ]


def test_broken_install_still_gives_a_bundle(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(support, "_journal", lambda: None)
    config = tmp_path / "config.toml"
    config.write_text('[mail]\npassword = "MarkerName')  # not valid TOML
    files = _open(support.build(config))
    assert "MarkerName" not in "".join(files.values())
    assert json.loads(files["config.json"])["file"] == "unreadable"
    assert json.loads(files["health.json"]) == {"config": "ConfigError"}
    assert files["log.txt"] == "no service log found\n"


def test_every_update_phrase_is_one_the_updater_writes() -> None:
    source = Path(updater.__file__).read_text()
    for phrase in support.UPDATE_PHRASES:
        assert phrase in source


def test_command_writes_a_private_file_and_never_overwrites(install: Path, tmp_path: Path) -> None:
    target = tmp_path / "bundle.zip"
    args = ["support", "bundle", "--output", str(target), "--config", str(install)]
    first = CliRunner().invoke(app, args)
    assert first.exit_code == 0, first.output
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    before = target.read_bytes()
    again = CliRunner().invoke(app, args)
    assert again.exit_code == 1
    assert target.read_bytes() == before
