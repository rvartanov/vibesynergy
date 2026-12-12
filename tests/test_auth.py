"""Portal login core (query/auth.py): passwords, one-time links, 2FA, sessions, the brake."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from vibesynergy.query import auth
from vibesynergy.store.schema import auth_session, auth_token

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"


@pytest.fixture(autouse=True)
def frozen_auth_clock(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(auth.time, "time", lambda: 1_800_000_000.0)
    monkeypatch.setattr(auth, "utc_now", lambda: datetime.fromtimestamp(1_800_000_000, UTC))


@pytest.fixture
def acc(runtime):
    return auth.create_account(runtime.engine, EMAIL)


def test_one_account_by_email_and_no_password_yet(runtime, acc):
    assert acc["email"] == EMAIL and acc["password_hash"] is None and auth.methods(acc) == []
    with pytest.raises(auth.AuthError):
        auth.create_account(runtime.engine, "other@example.com")


def test_passwords_are_hashed_and_checked(runtime, acc):
    stored = auth.hash_password(GOOD)
    assert stored.startswith("scrypt$") and GOOD not in stored
    assert auth.verify_password(GOOD, stored) and not auth.verify_password("wrong", stored)
    assert not auth.verify_password(GOOD, None)
    for weak in ("kort", "password1234", "aaaaaaaaaaaaaaaa", EMAIL, "athlete"):
        with pytest.raises(auth.AuthError):
            auth.check_password(weak, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    assert auth.verify_password(GOOD, auth.account(runtime.engine)["password_hash"])


def test_a_link_works_once_and_only_while_fresh(runtime, acc):
    token = auth.issue_token(runtime.engine, acc["id"], "login", auth.LINK_TTL)
    with runtime.engine.connect() as conn:
        stored = conn.execute(select(auth_token.c.hash)).scalar_one()
    assert token not in stored  # only the hash is kept
    assert auth.use_token(runtime.engine, token, "reset") is None  # wrong purpose
    assert auth.use_token(runtime.engine, token, "login") == acc["id"]
    assert auth.use_token(runtime.engine, token, "login") is None  # spent
    old = auth.issue_token(runtime.engine, acc["id"], "login", auth.LINK_TTL)
    new = auth.issue_token(runtime.engine, acc["id"], "login", auth.LINK_TTL)
    # An earlier link stays good: asking for another one must not cancel it.
    assert auth.use_token(runtime.engine, old, "login") == acc["id"]
    code = auth.issue_token(runtime.engine, acc["id"], "mfa_mail", auth.CODE_TTL)
    auth.issue_token(runtime.engine, acc["id"], "mfa_mail", auth.CODE_TTL)
    assert auth.use_token(runtime.engine, code, "mfa_mail") is None  # a newer code replaces it
    with runtime.engine.begin() as conn:
        conn.execute(update(auth_token).values(expires_at=auth.utc_now() - timedelta(seconds=1)))
    assert auth.use_token(runtime.engine, new, "login") is None  # expired


def test_totp_codes_and_no_replay():
    secret = auth.new_totp_secret()
    now = 1_800_000_000.0
    code = auth._totp(secret, int(now // 30))
    counter = auth.totp_check(secret, code, now=now)
    assert counter == int(now // 30)
    assert auth.totp_check(secret, code, last=counter, now=now) is None  # used once
    assert auth.totp_check(secret, "000000", now=now) in (None, counter)  # almost never valid
    assert auth.totp_check(secret, "12345", now=now) is None
    # RFC 6238 test vector (SHA-1, secret "12345678901234567890", T=59 -> 94287082, 8 digits).
    rfc = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert auth._totp(rfc, 1) == "287082"


def test_totp_setup_backup_codes_and_second_factor(runtime, acc):
    settings = runtime.settings
    secret = auth.start_totp(settings, "s1")
    with pytest.raises(auth.AuthError):
        auth.confirm_totp(runtime.engine, settings, acc["id"], "000001", "s1")
    code = auth._totp(secret, int(auth.time.time() // 30))
    codes = auth.confirm_totp(runtime.engine, settings, acc["id"], code, "s1")
    assert len(codes) == 10 and auth.methods(auth.account(runtime.engine)) == ["totp"]
    assert not auth.check_second_factor(runtime.engine, settings, acc["id"], code)  # replay
    assert auth.check_second_factor(runtime.engine, settings, acc["id"], codes[0])
    assert not auth.check_second_factor(runtime.engine, settings, acc["id"], codes[0])  # spent
    assert auth.backup_codes_left(settings) == 9


def test_a_backup_code_works_once_under_concurrent_requests(runtime, acc, monkeypatch):
    """#306: two requests with the same backup code at the same moment: one gets in."""
    import threading
    import time

    settings = runtime.settings
    secret = auth.start_totp(settings, "s1")
    code = auth._totp(secret, int(auth.time.time() // 30))
    codes = auth.confirm_totp(runtime.engine, settings, acc["id"], code, "s1")
    slow_check = auth.totp_check

    def slow(*args, **kwargs):  # widen the window between reading and writing the codes
        time.sleep(0.3)
        return slow_check(*args, **kwargs)

    monkeypatch.setattr(auth, "totp_check", slow)
    results: list[bool] = []
    start = threading.Barrier(2)

    def use() -> None:
        start.wait()
        results.append(auth.check_second_factor(runtime.engine, settings, acc["id"], codes[1]))

    threads = [threading.Thread(target=use) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [False, True]
    assert auth.backup_codes_left(settings) == 9


def test_mailed_code_as_second_factor(runtime, acc, monkeypatch):
    from vibesynergy import mailer

    monkeypatch.setattr(mailer, "configured", lambda settings: True)
    auth.set_mail_mfa(runtime.engine, runtime.settings, acc["id"], True)
    code = auth.issue_token(runtime.engine, acc["id"], auth.mfa_mail_purpose("s1"), auth.CODE_TTL)
    assert len(code) == 6 and code.isdigit()
    assert not auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], "999999x")
    assert auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], code, "s1")
    assert not auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], code, "s1")


def test_sessions_hashed_idle_and_log_out_everywhere(runtime, acc):
    token = auth.new_session(runtime.engine, acc["id"], mfa_ok=True, client="1.2.3.4")
    with runtime.engine.connect() as conn:
        assert conn.execute(select(auth_session.c.id)).scalar_one() != token
    assert auth.session(runtime.engine, token).mfa_ok
    other = auth.new_session(runtime.engine, acc["id"], mfa_ok=True)
    assert len(auth.sessions(runtime.engine, acc["id"], token)) == 2
    assert auth.end_all_sessions(runtime.engine, acc["id"], keep=token) == 1
    assert auth.session(runtime.engine, other) is None and auth.session(runtime.engine, token)
    with runtime.engine.begin() as conn:
        conn.execute(update(auth_session).values(last_seen=auth.utc_now() - timedelta(days=15)))
    assert auth.session(runtime.engine, token) is None  # idle too long
    auth.set_password(runtime.engine, acc["id"], GOOD)  # a new password ends sessions


def test_a_new_password_or_logging_out_everywhere_ends_every_link(runtime, acc):
    """#310: links and codes sent before stop working at that moment."""
    engine = runtime.engine
    sent = [
        auth.issue_token(engine, acc["id"], "reset", auth.LINK_TTL),
        auth.issue_token(engine, acc["id"], "reset", auth.LINK_TTL),
        auth.issue_token(engine, acc["id"], "login", auth.LINK_TTL),
    ]
    auth.set_password(engine, acc["id"], GOOD)
    assert [
        auth.use_token(engine, t, p) for t, p in zip(sent, ("reset", "reset", "login"), strict=True)
    ] == [
        None,
        None,
        None,
    ]
    link = auth.issue_token(engine, acc["id"], "login", auth.LINK_TTL)
    code = auth.issue_token(engine, acc["id"], "mfa_mail", auth.CODE_TTL)
    auth.end_all_sessions(engine, acc["id"])
    assert auth.use_token(engine, link, "login") is None
    assert auth.use_token(engine, code, "mfa_mail") is None
    fresh = auth.issue_token(engine, acc["id"], "login", auth.LINK_TTL)
    assert auth.use_token(engine, fresh, "login") == acc["id"]  # a link sent after works


def test_waiting_for_the_second_factor_is_not_logged_in(runtime, acc):
    pending = auth.new_session(runtime.engine, acc["id"], mfa_ok=False)
    assert auth.session(runtime.engine, pending).mfa_ok is False
    full = auth.complete_mfa(runtime.engine, pending)
    assert auth.session(runtime.engine, pending) is None  # replaced, not upgraded in place
    assert auth.session(runtime.engine, full).mfa_ok


def test_the_brake_after_repeated_failures(runtime, acc):
    for _ in range(auth.MAX_FAILURES_EMAIL):
        assert not auth.locked(runtime.engine, EMAIL, "1.1.1.1")
        auth.note_attempt(runtime.engine, EMAIL, "1.1.1.1", ok=False)
    assert auth.locked(runtime.engine, EMAIL, "9.9.9.9")  # the address is locked
    assert auth.locked(runtime.engine, EMAIL.upper(), "9.9.9.9")
    assert not auth.locked(runtime.engine, "else@example.com", "9.9.9.9")


@pytest.mark.parametrize("change", ["cancel", "replace", "off", "expire", "confirm"])
def test_totp_confirm_rechecks_setup_after_waiting_for_lock(runtime, acc, monkeypatch, change):
    from contextlib import contextmanager

    from vibesynergy.core.secrets import SecretStore

    settings = runtime.settings
    secret = auth.start_totp(settings, "s1")
    code = auth._totp(secret, int(auth.time.time() // 30))
    original_lock = SecretStore.lock
    waiting = True
    locked = False
    original_set = SecretStore.set

    def checked_set(self, name, value):
        if name == auth.SECRET_DOC:
            assert locked, "TOTP mutations must hold the setup lock"
        return original_set(self, name, value)

    @contextmanager
    def intervening_lock(self, name):
        nonlocal waiting, locked
        if waiting:
            waiting = False
            # Another request finishes before this confirmation acquires the lock.
            if change == "cancel":
                auth.cancel_totp(settings, "s1")
            elif change == "replace":
                auth.start_totp(settings, "s2")
            elif change == "off":
                auth.disable_totp(runtime.engine, settings, acc["id"])
            elif change == "expire":
                monkeypatch.setattr(auth.time, "time", lambda: 1_800_000_000.0 + 31 * 60)
            else:
                auth.confirm_totp(runtime.engine, settings, acc["id"], code, "s1")
        with original_lock(self, name):
            locked = True
            try:
                yield
            finally:
                locked = False

    monkeypatch.setattr(SecretStore, "lock", intervening_lock)
    monkeypatch.setattr(SecretStore, "set", checked_set)
    with pytest.raises(auth.AuthError, match="Start setting up"):
        auth.confirm_totp(runtime.engine, settings, acc["id"], code, "s1")
    assert not waiting
    assert bool(auth.account(runtime.engine)["mfa_totp"]) == (change == "confirm")
    if change == "replace":
        assert auth.pending_totp(settings, "s2") is not None


def test_scoped_mail_codes_can_coincide_and_are_spent_atomically(runtime, acc, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    auth._set_mfa(runtime.engine, acc["id"], mail=True)
    monkeypatch.setattr(auth.secrets, "choice", lambda alphabet: "4")
    for session_id in ("s1", "s2"):
        code = auth.issue_token(
            runtime.engine, acc["id"], auth.mfa_mail_purpose(session_id), auth.CODE_TTL
        )
        assert code == "444444"
    assert not auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], code)
    assert not auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], code, "s3")
    start = Barrier(2)

    def consume():
        start.wait(timeout=5)
        return auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], code, "s1")

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(consume) for _ in range(2)]
        assert sorted(f.result(timeout=10) for f in futures) == [False, True]
    assert auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], code, "s2")
