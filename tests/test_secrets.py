"""Credential store: every store encrypts, legacy plaintext is migrated transparently."""

from __future__ import annotations

import json
import os
import stat

import pytest
from typer.testing import CliRunner

from vibesynergy.cli.main import app
from vibesynergy.core import secrets as secrets_module
from vibesynergy.core.secrets import (
    CREDENTIAL_NAME,
    SecretError,
    SecretStore,
    encrypt_all,
    key_source,
)

SECRET = "synthetic-refresh-token-7f3a"


@pytest.fixture(autouse=True)
def isolate_credentials(monkeypatch):
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    secrets_module._log_once.cache_clear()


def _legacy(root, source, name, value):
    """A plaintext document as versions before the encrypted default wrote it."""
    SecretStore(root, source, encrypted=False).set(name, value)
    return root / source / f"{name}.json"


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("strava", "tokens"),
        ("garmin", "tokens"),
        ("withings", "app"),
        ("mail", "password"),
        ("github", "token"),
        ("mcp", "passphrase"),
        ("alerts", "state"),
    ],
)
def test_every_store_writes_encrypted_with_owner_only_modes(tmp_path, source, name):
    root = tmp_path / "config" / "secrets"
    store = SecretStore(root, source)
    store.set(name, {"value": SECRET})
    enc = root / source / f"{name}.enc"
    assert SECRET.encode() not in enc.read_bytes()
    assert not (root / source / f"{name}.json").exists()
    assert _mode(enc) == 0o600 and _mode(enc.parent) == 0o700
    assert _mode(tmp_path / "config" / "keys" / "secrets.key") == 0o600
    assert SecretStore(root, source).get(name) == {"value": SECRET}


def test_plaintext_read_rewrites_it_encrypted(tmp_path):
    root = tmp_path / "c" / "secrets"
    plain = _legacy(root, "garmin", "tokens", {"value": SECRET})
    assert SecretStore(root, "garmin").get("tokens") == {"value": SECRET}
    enc = root / "garmin" / "tokens.enc"
    assert not plain.exists() and enc.exists()
    assert SECRET.encode() not in enc.read_bytes()
    assert _mode(enc) == 0o600
    before = enc.read_bytes()
    assert SecretStore(root, "garmin").get("tokens") == {"value": SECRET}
    assert enc.read_bytes() == before  # a second read leaves the encrypted file alone


def test_newer_plaintext_beats_an_older_encrypted_copy(tmp_path):
    """Older versions kept writing ``.json`` next to an ``.enc``: the newest one wins."""
    root = tmp_path / "c" / "secrets"
    SecretStore(root, "strava").set("tokens", {"refresh": "old"})
    enc = root / "strava" / "tokens.enc"
    os.utime(enc, ns=(1_000_000_000, 1_000_000_000))
    _legacy(root, "strava", "tokens", {"refresh": "new"})
    assert SecretStore(root, "strava").get("tokens") == {"refresh": "new"}
    assert not (root / "strava" / "tokens.json").exists()
    assert SecretStore(root, "strava").get("tokens") == {"refresh": "new"}


def test_older_plaintext_next_to_newer_encrypted_is_ignored_and_cleaned(tmp_path):
    root = tmp_path / "c" / "secrets"
    SecretStore(root, "strava").set("tokens", {"refresh": "current"})
    plain = root / "strava" / "tokens.json"
    plain.write_text(json.dumps({"refresh": "stale"}))  # a leftover copy, older than the .enc
    os.utime(plain, ns=(1_000_000_000, 1_000_000_000))
    assert SecretStore(root, "strava").get("tokens") == {"refresh": "current"}
    assert [m.action for m in encrypt_all(root)] == ["stale-plaintext-removed"]
    assert not plain.exists()
    assert SecretStore(root, "strava").get("tokens") == {"refresh": "current"}


def test_encrypt_all_is_idempotent_and_dry_run_writes_nothing(tmp_path):
    root = tmp_path / "c" / "secrets"
    _legacy(root, "mail", "password", {"password": SECRET})
    _legacy(root, "withings", "app", {"client_secret": SECRET})
    SecretStore(root, "caldav").set("account", {"password": SECRET})
    (root / "publication").mkdir(mode=0o700)
    (root / "publication" / "strava-1.lock").touch()  # lock files are not documents

    preview = encrypt_all(root, dry_run=True)
    assert [(m.source, m.name, m.action) for m in preview] == [
        ("mail", "password", "encrypted"),
        ("withings", "app", "encrypted"),
    ]
    assert (root / "mail" / "password.json").exists()
    assert not (root / "mail" / "password.enc").exists()

    enc_before = (root / "caldav" / "account.enc").read_bytes()
    assert len(encrypt_all(root)) == 2
    assert not list(root.glob("*/*.json"))
    assert (root / "caldav" / "account.enc").read_bytes() == enc_before  # untouched
    assert _mode(root / "mail" / "password.enc") == 0o600
    assert encrypt_all(root) == []
    assert SecretStore(root, "mail").get("password") == {"password": SECRET}
    assert SecretStore(root, "withings").get("app") == {"client_secret": SECRET}


def test_wrong_key_names_the_document_and_the_key_file(tmp_path):
    root = tmp_path / "c" / "secrets"
    SecretStore(root, "github").set("token", {"token": SECRET})
    key = tmp_path / "c" / "keys" / "secrets.key"
    key.write_bytes(os.urandom(32))
    with pytest.raises(SecretError) as err:
        SecretStore(root, "github").get("token")
    message = str(err.value)
    assert "github/token" in message and "another key" in message and str(key) in message
    assert SECRET not in message
    key.unlink()
    with pytest.raises(SecretError, match="no key at") as missing:
        SecretStore(root, "github").get("token")
    assert CREDENTIAL_NAME in str(missing.value) and "systemd-run" in str(missing.value)  # #620


def test_cli_encrypt_dry_run_then_apply_never_prints_values(tmp_path, monkeypatch):
    config = tmp_path / "cfg" / "config.toml"
    config.parent.mkdir()
    config.write_text(f'data_dir = "{tmp_path / "data"}"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    root = config.parent / "secrets"
    _legacy(root, "mail", "password", {"password": SECRET})
    runner = CliRunner()

    dry = runner.invoke(app, ["secrets", "encrypt", "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert "would encrypt mail/password" in dry.output and SECRET not in dry.output
    assert (root / "mail" / "password.json").exists()

    done = runner.invoke(app, ["secrets", "encrypt"])
    assert done.exit_code == 0, done.output
    assert "encrypted mail/password" in done.output and SECRET not in done.output
    assert not (root / "mail" / "password.json").exists()

    again = runner.invoke(app, ["secrets", "encrypt"])
    assert again.exit_code == 0 and "Nothing to do" in again.output


def _credential_dir(tmp_path, key: bytes):
    cred = tmp_path / "creds"
    cred.mkdir()
    (cred / CREDENTIAL_NAME).write_bytes(key)
    return cred


def test_credential_key_is_used_and_never_written_to_the_data_dir(tmp_path, monkeypatch):
    cred = _credential_dir(tmp_path, b"\x07" * 32)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(cred))
    root = tmp_path / "cfg" / "secrets"
    SecretStore(root, "github").set("token", {"t": SECRET})
    assert not (tmp_path / "cfg" / "keys").exists()
    assert SecretStore(root, "github").get("token") == {"t": SECRET}
    assert key_source(root).startswith("credential (")
    # The same documents do not open with another key.
    (cred / CREDENTIAL_NAME).write_bytes(b"\x08" * 32)
    with pytest.raises(SecretError, match=f"another key.*credential.*{CREDENTIAL_NAME}"):
        SecretStore(root, "github").get("token")


def test_missing_credential_falls_back_to_the_file_with_one_warning(tmp_path, monkeypatch, caplog):
    root = tmp_path / "cfg" / "secrets"
    SecretStore(root, "github").set("token", {"t": SECRET})
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path / "empty"))
    with caplog.at_level("WARNING"):
        SecretStore(root, "github").set("token", {"t": SECRET})
        SecretStore(root, "github").get("token")
    assert (tmp_path / "cfg" / "keys" / "secrets.key").exists()
    assert key_source(root).startswith("file (")
    warnings = [r for r in caplog.records if CREDENTIAL_NAME in r.getMessage()]
    assert len(warnings) == 1 and SECRET not in caplog.text


def test_without_credentials_directory_the_file_is_used(tmp_path, monkeypatch):
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    root = tmp_path / "cfg" / "secrets"
    SecretStore(root, "github").set("token", {"t": 1})
    assert key_source(root).startswith("file (")


def test_cli_key_source_prints_the_source_never_the_key(tmp_path, monkeypatch):
    config = tmp_path / "cfg" / "config.toml"
    config.parent.mkdir()
    config.write_text(f'data_dir = "{tmp_path / "data"}"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    root = config.parent / "secrets"
    SecretStore(root, "sample").set("account", {"value": SECRET})
    out = CliRunner().invoke(app, ["secrets", "key-source"])
    assert out.exit_code == 0 and out.output.startswith("file (")
    cred = _credential_dir(tmp_path, (root.parent / "keys" / "secrets.key").read_bytes())
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(cred))
    out = CliRunner().invoke(app, ["secrets", "key-source"])
    assert out.exit_code == 0 and out.output.strip() == f"credential ({CREDENTIAL_NAME})"


def test_missing_credential_refuses_creation(tmp_path, monkeypatch, caplog):
    root = tmp_path / "secrets"
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path / "empty"))
    with pytest.raises(SecretError, match=CREDENTIAL_NAME):
        SecretStore(root, "sample").set("account", {"value": SECRET})
    assert not (tmp_path / "keys").exists()
    assert CREDENTIAL_NAME in caplog.text and "using the key file" not in caplog.text


def test_ciphertext_in_another_store_blocks_new_key(tmp_path):
    root = tmp_path / "secrets"
    original = SecretStore(root, "first")
    original.set("account", {"value": SECRET})
    path = tmp_path / "keys" / "secrets.key"
    key = path.read_bytes()
    path.unlink()
    with pytest.raises(SecretError, match="no key at"):
        SecretStore(root, "second").set("account", {})
    assert not path.exists()
    assert not (root / "second" / "account.enc").exists()
    path.write_bytes(key)
    assert original.get("account") == {"value": SECRET}


def test_migration_equal_and_conflicting_keys(tmp_path, monkeypatch, caplog):
    root = tmp_path / "secrets"
    store = SecretStore(root, "sample")
    store.set("account", {"value": SECRET})
    cred = _credential_dir(tmp_path, (tmp_path / "keys" / "secrets.key").read_bytes())
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(cred))
    with caplog.at_level("INFO"):
        assert key_source(root).startswith("credential (")
        assert store.get("account") == {"value": SECRET}
    assert caplog.text.count("key file can now be removed") == 1
    (cred / CREDENTIAL_NAME).write_bytes(b"x" * 32)
    with pytest.raises(
        SecretError, match="different keys; keep the one that opens your secrets"
    ) as err:
        store.set("account", {})
    assert "x" * 32 not in str(err.value) + caplog.text


def test_cli_verify_authenticates_ciphertext_without_migrating(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(f'data_dir = "{tmp_path / "data"}"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    cred = _credential_dir(tmp_path, b"k" * 32)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(cred))
    root = tmp_path / "secrets"
    args = ["secrets", "key-source", "--verify"]
    runner = CliRunner()
    empty = runner.invoke(app, args)
    assert empty.exit_code == 1 and "no encrypted document" in empty.output
    SecretStore(root, "sample").set("account", {"value": SECRET})
    plain = _legacy(root, "sample", "account", {"value": SECRET})
    ok = runner.invoke(app, args)
    assert ok.exit_code == 0 and ok.output.strip() == f"credential ({CREDENTIAL_NAME})"
    (cred / CREDENTIAL_NAME).write_bytes(b"w" * 32)
    failed = runner.invoke(app, args)
    assert failed.exit_code == 1 and "another key" in failed.output
    assert CREDENTIAL_NAME in failed.output and SECRET not in failed.output
    assert "w" * 32 not in failed.output and plain.exists()


@pytest.mark.parametrize("key", [b"x" * 31, b"x" * 33, b" " * 32, bytes(32)])
def test_cli_rejects_damaged_credential(tmp_path, monkeypatch, key):
    config = tmp_path / "config.toml"
    config.write_text(f'data_dir = "{tmp_path / "data"}"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(_credential_dir(tmp_path, key)))
    out = CliRunner().invoke(app, ["secrets", "key-source"])
    assert out.exit_code == 1 and "damaged" in out.output and CREDENTIAL_NAME in out.output


def test_cli_rejects_unreadable_credential_with_existing_file(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(f'data_dir = "{tmp_path / "data"}"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    SecretStore(tmp_path / "secrets", "sample").set("account", {})
    cred = _credential_dir(tmp_path, b"k" * 32)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(cred))
    original_open = os.open

    def open_except_credential(path, *args, **kwargs):
        if path == cred / CREDENTIAL_NAME:
            raise PermissionError(13, "Permission denied")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_except_credential)
    out = CliRunner().invoke(app, ["secrets", "key-source"])
    assert out.exit_code == 1
    assert CREDENTIAL_NAME in out.output and "Permission denied" in out.output


@pytest.mark.parametrize("kind", ["symlink", "fifo"])
def test_credential_requires_regular_file_without_following_links(tmp_path, monkeypatch, kind):
    cred = tmp_path / "creds"
    cred.mkdir()
    path = cred / CREDENTIAL_NAME
    if kind == "fifo":
        os.mkfifo(path)
    else:
        target = tmp_path / "target"
        target.write_bytes(b"x" * 32)
        path.symlink_to(target)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(cred))
    with pytest.raises(SecretError, match=CREDENTIAL_NAME):
        SecretStore(tmp_path / "secrets", "sample").set("account", {})


def test_file_permissions_warn_once_and_still_work(tmp_path, caplog):
    store = SecretStore(tmp_path / "secrets", "sample")
    store.set("account", {"value": SECRET})
    path = tmp_path / "keys" / "secrets.key"
    path.chmod(0o644)
    path.parent.chmod(0o711)
    for _ in range(2):
        assert store.get("account") == {"value": SECRET}
    assert caplog.text.count(f"chmod 600 {path}") == 1
    assert caplog.text.count(f"chmod 700 {path.parent}") == 1


def test_relative_credentials_directory_ignored(tmp_path, monkeypatch, caplog):
    cred = _credential_dir(tmp_path, b"k" * 32)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", cred.name)
    root = tmp_path / "secrets"
    SecretStore(root, "sample").set("account", {})
    assert key_source(root).startswith("file (")
    assert "relative CREDENTIALS_DIRECTORY" in caplog.text


def test_database_backup_never_contains_the_key(tmp_path, monkeypatch):
    import sqlite3

    from vibesynergy import updater

    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    # Key file placed inside the data dir on purpose: the worst case for a backup.
    data = tmp_path / "data"
    root = data / "cfg" / "secrets"
    SecretStore(root, "github").set("token", {"t": SECRET})
    key = (data / "cfg" / "keys" / "secrets.key").read_bytes()
    db = data / "db.sqlite"
    sqlite3.connect(db).execute("create table t (x)").connection.close()
    saved = updater.backup_database(db, data / "backups")
    files = list((data / "backups").iterdir())
    assert files == [saved] and saved.suffix == ".sqlite"
    assert key not in saved.read_bytes()
