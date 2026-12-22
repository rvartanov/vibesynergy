"""The portal behind the login: the gate, the login API, links, 2FA and sessions."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth

pytestmark = pytest.mark.auth

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"
WRITE = {"x-vibesynergy": "portal"}


@pytest.fixture(autouse=True)
def frozen_auth_clock(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(auth.time, "time", lambda: 1_800_000_000.0)
    monkeypatch.setattr(auth, "utc_now", lambda: datetime.fromtimestamp(1_800_000_000, UTC))


@pytest.fixture
def portal(runtime):
    return TestClient(create_portal_app(runtime), base_url="http://localhost")


@pytest.fixture
def mail(monkeypatch):
    from vibesynergy import mailer

    sent = []
    monkeypatch.setattr(mailer, "configured", lambda settings: True)
    monkeypatch.setattr(
        mailer,
        "send",
        lambda settings, to, subject, body, html=None: sent.append((to, subject, body)),
    )
    return sent


def _token_from(body: str, key: str) -> str:
    return body.split(f"#{key}=", 1)[1].split()[0]


def test_everything_is_behind_the_login(portal):
    assert portal.get("/api/dashboard").status_code == 401
    page = portal.get("/", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login?next=/"
    assert portal.get("/login").status_code == 200
    assert portal.get("/auth/state").json()["logged_in"] is False


def test_first_login_by_link_then_choose_a_password(runtime, portal, mail):
    acc = auth.create_account(runtime.engine, EMAIL)
    token = auth.issue_token(runtime.engine, acc["id"], "setup", auth.SETUP_TTL)
    reply = portal.post("/auth/link/use", json={"token": token}, headers=WRITE)
    assert reply.status_code == 200 and reply.json() == {"next": "password"}
    assert "httponly" in reply.headers["set-cookie"].lower()
    assert portal.post("/auth/link/use", json={"token": token}, headers=WRITE).status_code == 401
    assert (
        portal.post("/auth/password", json={"password": "kort"}, headers=WRITE).status_code == 400
    )
    assert portal.post("/auth/password", json={"password": GOOD}, headers=WRITE).status_code == 200
    assert portal.get("/api/meta").status_code == 200  # logged in
    portal.post("/auth/logout", headers=WRITE)
    assert portal.get("/api/meta").status_code == 401


def test_password_login_and_the_same_answer_for_unknown_addresses(runtime, portal, mail):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    bad = portal.post(
        "/auth/login", json={"email": EMAIL, "password": "wrong-wrong-wrong"}, headers=WRITE
    )
    unknown = portal.post(
        "/auth/login", json={"email": "x@example.com", "password": GOOD}, headers=WRITE
    )
    assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()
    ok = portal.post("/auth/login", json={"email": EMAIL.upper(), "password": GOOD}, headers=WRITE)
    assert ok.json() == {"next": "done"}
    assert any("Nieuwe login" in s or "New login" in s for _, s, _ in mail)
    assert portal.post("/auth/link", json={"email": "x@example.com"}, headers=WRITE).json() == {
        "sent": True
    }


def _age_attempts(runtime, seconds: float) -> None:
    """Move every recorded attempt this far into the past."""
    from datetime import timedelta

    from vibesynergy.store.schema import auth_attempt

    with runtime.engine.begin() as conn:
        for row in conn.execute(auth_attempt.select()).mappings().all():
            conn.execute(
                auth_attempt.update()
                .where(auth_attempt.c.id == row["id"])
                .values(at=row["at"] - timedelta(seconds=seconds))
            )


def test_wrong_passwords_for_the_email_slow_down_but_do_not_lock_out(runtime, portal):
    """Past the limit the email waits a little longer per failure; once that wait has
    passed, the right password works again (a stranger cannot keep the owner out)."""
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    for _ in range(auth.MAX_FAILURES_EMAIL):
        portal.post(
            "/auth/login", json={"email": EMAIL, "password": "wrong-wrong-wrong"}, headers=WRITE
        )
    waiting = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert waiting.status_code == 429 and "Wait a minute" in waiting.json()["error"]
    _age_attempts(runtime, auth.EMAIL_DELAY.total_seconds() + 1)
    ok = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert ok.status_code == 200, ok.text


def test_the_email_wait_grows_up_to_a_minute(runtime):
    from datetime import timedelta

    for _ in range(auth.MAX_FAILURES_EMAIL - 1):
        auth.note_attempt(runtime.engine, EMAIL, "198.51.100.1", False)
    assert auth.email_wait(runtime.engine, EMAIL) == timedelta(0)
    waits = []
    for n in range(12):
        auth.note_attempt(runtime.engine, EMAIL, f"198.51.100.{n + 2}", False)
        waits.append(auth.email_wait(runtime.engine, EMAIL))
    assert waits[0] <= auth.EMAIL_DELAY < waits[1] < waits[2] < waits[3]  # doubling
    assert all(w <= auth.EMAIL_DELAY_MAX for w in waits) and waits[-1] > timedelta(seconds=30)


def test_a_client_address_is_still_locked_hard(runtime):
    client = "198.51.100.7"
    for n in range(auth.MAX_FAILURES_CLIENT):
        auth.note_attempt(runtime.engine, f"other{n}@example.com", client, False)
    assert auth.lock_reason(runtime.engine, EMAIL, client) == "client"
    _age_attempts(runtime, 120)  # the email waits are long over; the lock is not
    assert auth.lock_reason(runtime.engine, EMAIL, client) == "client"
    assert auth.lock_reason(runtime.engine, EMAIL, "198.51.100.8") is None


def test_an_ipv6_network_is_locked_as_one_visitor(runtime):
    """One connection has a whole /64: a new address inside it is not a new visitor."""
    for n in range(auth.MAX_FAILURES_CLIENT):
        auth.note_attempt(
            runtime.engine, f"other{n}@example.com", f"2001:db8:0:1::{n + 1:x}", False
        )
    assert auth.lock_reason(runtime.engine, EMAIL, "2001:db8:0:1:ffff::9") == "client"
    assert auth.lock_reason(runtime.engine, EMAIL, "2001:db8:0:2::1") is None


def test_an_ipv6_network_that_logged_in_before_stays_known(runtime):
    auth.note_client_attempt(runtime.engine, "2001:db8:0:1::20", True)
    assert auth.known_client(runtime.engine, "2001:db8:0:1::21")
    assert not auth.known_client(runtime.engine, "2001:db8:0:2::20")


def test_mails_and_passkey_starts_count_an_ipv6_network_as_one_visitor(runtime):
    mails = [
        auth.mail_allowed(runtime.engine, "link", f"2001:db8:0:1::{n + 1:x}")
        for n in range(auth.MAX_MAILS_CLIENT + 1)
    ]
    assert mails == [True] * auth.MAX_MAILS_CLIENT + [False]
    starts = [
        auth.ceremony_allowed(runtime.engine, f"2001:db8:0:1::{n + 1:x}")
        for n in range(auth.MAX_CEREMONIES_CLIENT + 1)
    ]
    assert starts == [True] * auth.MAX_CEREMONIES_CLIENT + [False]
    assert auth.ceremony_allowed(runtime.engine, "2001:db8:0:2::1")


def test_the_audit_log_keeps_the_full_ipv6_address(runtime):
    from sqlalchemy import select

    from vibesynergy.store.schema import audit_log

    auth.create_account(runtime.engine, EMAIL)
    portal = TestClient(
        create_portal_app(runtime), base_url="http://localhost", client=("127.0.0.1", 50000)
    )
    seen = {**WRITE, "x-forwarded-for": "2001:db8:0:1::42"}
    body = {"email": EMAIL, "password": "niet-het-goede"}
    assert portal.post("/auth/login", json=body, headers=seen).status_code == 401
    with runtime.engine.connect() as conn:
        details = conn.execute(
            select(audit_log.c.detail).where(audit_log.c.action == "auth.login")
        ).scalars()
        assert [d["client"] for d in details] == ["2001:db8:0:1::42"]


def test_an_address_that_logged_in_before_is_not_slowed_by_strangers(runtime):
    home = "198.51.100.20"
    auth.note_attempt(runtime.engine, EMAIL, home, True)
    for n in range(auth.MAX_FAILURES_EMAIL + 6):
        auth.note_attempt(runtime.engine, EMAIL, f"203.0.113.{n}", False)
    assert auth.lock_reason(runtime.engine, EMAIL, "198.51.100.99") == "email"
    assert auth.lock_reason(runtime.engine, EMAIL, home) is None


def test_strangers_cannot_use_up_the_mail_quota_of_a_known_address(runtime):
    home = "198.51.100.30"
    auth.note_attempt(runtime.engine, EMAIL, home, True)
    for n in range(auth.MAX_MAILS_ALL):
        auth.mail_allowed(runtime.engine, "link", f"203.0.113.{n}")
    assert not auth.mail_allowed(runtime.engine, "link", "203.0.113.200")  # the total is used
    assert auth.mail_allowed(runtime.engine, "link", home)  # its own count still has room


def test_link_by_mail_and_password_reset(runtime, portal, mail):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    portal.post("/auth/link", json={"email": EMAIL}, headers=WRITE)
    link = _token_from(mail[-1][2], "link")
    assert portal.post("/auth/link/use", json={"token": link}, headers=WRITE).json() == {
        "next": "done"
    }
    portal.post("/auth/logout", headers=WRITE)
    portal.post("/auth/reset", json={"email": EMAIL}, headers=WRITE)
    reset = _token_from(mail[-1][2], "reset")
    new = "een-heel-nieuw-wachtwoord-11"
    assert (
        portal.post(
            "/auth/reset/use", json={"token": reset, "password": "kort"}, headers=WRITE
        ).status_code
        == 400
    )
    assert portal.post(
        "/auth/reset/use", json={"token": reset, "password": new}, headers=WRITE
    ).json() == {"next": "done"}
    assert auth.verify_password(new, auth.account(runtime.engine)["password_hash"])


def test_a_reset_link_sent_before_stops_after_a_reset(runtime, portal, mail):
    """#310: two reset links; using one ends the other."""
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    portal.post("/auth/reset", json={"email": EMAIL}, headers=WRITE)
    first = _token_from(mail[-1][2], "reset")
    portal.post("/auth/reset", json={"email": EMAIL}, headers=WRITE)
    second = _token_from(mail[-1][2], "reset")
    new = "een-heel-nieuw-wachtwoord-11"
    used = portal.post("/auth/reset/use", json={"token": second, "password": new}, headers=WRITE)
    assert used.json() == {"next": "done"}
    old = portal.post(
        "/auth/reset/use",
        json={"token": first, "password": "nog-een-ander-wachtwoord-12"},
        headers=WRITE,
    )
    assert old.status_code == 401
    assert auth.verify_password(new, auth.account(runtime.engine)["password_hash"])


def test_a_reset_stores_the_password_after_the_second_factor(runtime, portal, mail):
    """#310: with the app as second factor, a reset link alone changes nothing."""
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    secret = auth.start_totp(runtime.settings, "s1")
    code = auth._totp(secret, int(auth.time.time() // 30))
    codes = auth.confirm_totp(runtime.engine, runtime.settings, acc["id"], code, "s1")
    portal.post("/auth/reset", json={"email": EMAIL}, headers=WRITE)
    reset = _token_from(mail[-1][2], "reset")
    new = "een-heel-nieuw-wachtwoord-11"
    step = portal.post("/auth/reset/use", json={"token": reset, "password": new}, headers=WRITE)
    assert step.json() == {"next": "mfa", "method": "totp", "methods": ["totp"]}
    assert auth.verify_password(GOOD, auth.account(runtime.engine)["password_hash"])
    assert portal.post("/auth/mfa", json={"code": "000000x"}, headers=WRITE).status_code == 401
    assert auth.verify_password(GOOD, auth.account(runtime.engine)["password_hash"])
    done = portal.post("/auth/mfa", json={"code": codes[0]}, headers=WRITE)
    assert done.json() == {"next": "done"}
    assert auth.verify_password(new, auth.account(runtime.engine)["password_hash"])
    assert portal.get("/api/meta").status_code == 200  # signed in with the new password set


def test_second_factor_by_app_and_by_mail(runtime, portal, mail):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    # Changing how you log in asks for the password again.
    assert portal.post("/auth/totp/start", json={}, headers=WRITE).status_code == 400
    secret = portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE).json()["secret"]
    code = auth._totp(secret, int(auth.time.time() // 30))
    codes = portal.post("/auth/totp/confirm", json={"code": code}, headers=WRITE).json()[
        "backup_codes"
    ]
    portal.post("/auth/logout", headers=WRITE)
    step = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE).json()
    assert step == {"next": "mfa", "method": "totp", "methods": ["totp"]}
    assert portal.get("/api/meta").status_code == 401  # not in yet
    assert portal.post("/auth/mfa", json={"code": "000000x"}, headers=WRITE).status_code == 401
    assert portal.post("/auth/mfa", json={"code": codes[0]}, headers=WRITE).json() == {
        "next": "done"
    }
    assert portal.get("/api/meta").status_code == 200
    off = {"on": False, "current": "wrong-password-here"}
    assert portal.post("/auth/mfa/mail", json=off, headers=WRITE).status_code == 400
    assert auth.methods(auth.account(runtime.engine)) == ["totp"]
    # The code by mail is added next to the app: both are on, the app is asked for first.
    portal.post("/auth/mfa/mail", json={"on": True, "current": GOOD}, headers=WRITE)
    assert auth.methods(auth.account(runtime.engine)) == ["totp", "mail"]
    portal.post("/auth/logout", headers=WRITE)
    sent = len(mail)
    step = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert step.json() == {"next": "mfa", "method": "totp", "methods": ["totp", "mail"]}
    assert len(mail) == sent  # no code mailed unless asked for
    assert portal.get("/auth/state").json()["methods"] == ["totp", "mail"]
    assert portal.post("/auth/mfa/send", headers=WRITE).json() == {"sent": True}
    mailed = mail[-1][2].split("code: ", 1)[1][:6]
    assert portal.post("/auth/mfa", json={"code": mailed}, headers=WRITE).json() == {"next": "done"}


def test_mail_only_second_step_mails_the_code_at_sign_in(runtime, portal, mail):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    auth._set_mfa(runtime.engine, acc["id"], mail=True)
    step = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert step.json() == {"next": "mfa", "method": "mail", "methods": ["mail"]}
    mailed = mail[-1][2].split("code: ", 1)[1][:6]
    assert portal.post("/auth/mfa", json={"code": mailed}, headers=WRITE).json() == {"next": "done"}


def test_mail_code_cannot_be_asked_for_without_a_waiting_session_or_the_method(
    runtime, portal, mail
):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    assert portal.post("/auth/mfa/send", headers=WRITE).status_code == 401  # not signed in
    auth._set_mfa(runtime.engine, acc["id"], totp=True)  # the app only: no mail method
    portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert portal.post("/auth/mfa/send", headers=WRITE).status_code == 401
    assert not any("code:" in m[2] for m in mail)


def test_each_method_is_added_and_removed_on_its_own_with_a_security_mail(
    runtime, portal, mail, monkeypatch
):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    secret = portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE).json()["secret"]
    code = auth._totp(secret, int(auth.time.time() // 30))
    portal.post("/auth/totp/confirm", json={"code": code}, headers=WRITE)
    portal.post("/auth/mfa/mail", json={"on": True, "current": GOOD}, headers=WRITE)
    subjects = [m[1] for m in mail]
    assert "Authenticator app turned on for VibeSynergy" in subjects
    assert "Code by mail turned on for VibeSynergy" in subjects
    assert all("Source:" in m[2] for m in mail if "turned on" in m[1])
    # Removing needs the password, and takes away only that method.
    wrong = {"current": "wrong-password-here"}
    assert portal.post("/auth/totp/off", json=wrong, headers=WRITE).status_code == 400
    assert auth.methods(auth.account(runtime.engine)) == ["totp", "mail"]
    portal.post("/auth/totp/off", json={"current": GOOD}, headers=WRITE)
    assert auth.methods(auth.account(runtime.engine)) == ["mail"]
    assert auth.backup_codes_left(runtime.settings) == 0
    portal.post("/auth/mfa/mail", json={"on": False, "current": GOOD}, headers=WRITE)
    assert auth.methods(auth.account(runtime.engine)) == []
    subjects = [m[1] for m in mail]
    assert "Authenticator app turned off for VibeSynergy" in subjects
    assert "Code by mail turned off for VibeSynergy" in subjects


def test_a_pending_authenticator_setup_survives_a_reload_and_expires(runtime, portal):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert portal.get("/auth/account").json()["totp_pending"] is None
    started = portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE).json()
    again = portal.get("/auth/account").json()["totp_pending"]  # the page reloaded
    assert again["secret"] == started["secret"] and again["uri"] == started["uri"]
    assert 0 < again["expires_in"] <= 30 * 60
    # Starting again hands back the same secret; the pending one is not active yet.
    restart = portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE).json()
    assert restart["secret"] == started["secret"]
    assert auth.methods(auth.account(runtime.engine)) == []
    code = auth._totp(started["secret"], int(auth.time.time() // 30))
    assert portal.post("/auth/totp/confirm", json={"code": code}, headers=WRITE).status_code == 200
    assert portal.get("/auth/account").json()["totp_pending"] is None
    # It can be cancelled.
    auth.disable_totp(runtime.engine, runtime.settings, acc["id"])
    portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE)
    portal.post("/auth/totp/cancel", headers=WRITE)
    assert portal.get("/auth/account").json()["totp_pending"] is None
    late = portal.post("/auth/totp/confirm", json={"code": "123456"}, headers=WRITE)
    assert late.status_code == 400


def test_pending_setup_state_machine(runtime):
    acc = auth.create_account(runtime.engine, EMAIL)
    settings, t0 = runtime.settings, 1_000_000.0
    assert auth.pending_totp(settings, "s1", t0) is None
    secret = auth.start_totp(settings, "s1", t0)
    assert auth.pending_totp(settings, "s1", t0 + 60)["secret"] == secret
    assert auth.pending_totp(settings, "s2", t0 + 60) is None  # another session never sees it
    assert auth.start_totp(settings, "s1", t0 + 120) == secret
    # Expired after 30 minutes: gone, and a new start makes a new secret.
    assert auth.pending_totp(settings, "s1", t0 + 31 * 60) is None
    code = auth._totp(secret, int((t0 + 31 * 60) // 30))
    with pytest.raises(auth.AuthError):
        auth.confirm_totp(runtime.engine, settings, acc["id"], code, "s1", t0 + 31 * 60)
    assert auth.start_totp(settings, "s1", t0 + 31 * 60) != secret
    # Another session's confirm is refused; a cancel clears it.
    with pytest.raises(auth.AuthError):
        auth.confirm_totp(runtime.engine, settings, acc["id"], "123456", "s2", t0 + 31 * 60)
    auth.cancel_totp(settings, "s1")
    assert auth.pending_totp(settings, "s1", t0 + 31 * 60) is None
    # With the app on, a second setup is refused.
    now = time_now()
    s2 = auth.start_totp(settings, "s1", now)
    code = auth._totp(s2, int(now // 30))
    auth.confirm_totp(runtime.engine, settings, acc["id"], code, "s1", now)
    with pytest.raises(auth.AuthError):
        auth.start_totp(settings, "s1")


def time_now() -> float:
    return auth.time.time()


def test_writes_still_need_the_portal_header(runtime, portal):
    assert portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}).status_code == 403


def test_a_login_link_still_comes_when_the_password_is_locked(runtime, portal, mail):
    # Someone guessing passwords must not close the one way back in.
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    for _ in range(auth.MAX_FAILURES_EMAIL):
        portal.post("/auth/login", json={"email": EMAIL, "password": "wrong-wrong"}, headers=WRITE)
    portal.post("/auth/link", json={"email": EMAIL}, headers=WRITE)
    assert len(mail) == 1
    link = _token_from(mail[0][2], "link")
    assert portal.post("/auth/link/use", json={"token": link}, headers=WRITE).status_code == 200


def test_link_and_reset_mails_are_limited(runtime, portal, mail):
    auth.create_account(runtime.engine, EMAIL)
    for _ in range(auth.MAX_MAILS_CLIENT + 3):
        reply = portal.post("/auth/link", json={"email": EMAIL}, headers=WRITE)
        assert reply.json() == {"sent": True}  # the same answer, sent or not
    assert len(mail) == auth.MAX_MAILS_CLIENT
    # Every link that was sent still works: a later request does not cancel an earlier one.
    first = _token_from(mail[0][2], "link")
    assert portal.post("/auth/link/use", json={"token": first}, headers=WRITE).status_code == 200
    for _ in range(auth.MAX_MAILS_CLIENT + 3):
        portal.post("/auth/reset", json={"email": EMAIL}, headers=WRITE)
    assert len(mail) == 2 * auth.MAX_MAILS_CLIENT + 1  # + the "new login" notice


def test_update_now_needs_only_the_login(runtime, portal, monkeypatch):
    """Logged in, Update now starts without a password; logged out, the gate refuses it."""
    from vibesynergy.query import about

    started = []
    monkeypatch.setattr(about, "start_update", lambda rt: started.append(1) or {"started": "u"})
    assert portal.post("/api/settings/update", json={}, headers=WRITE).status_code == 401
    assert not started
    acc = auth.create_account(runtime.engine, EMAIL)
    token = auth.issue_token(runtime.engine, acc["id"], "setup", auth.SETUP_TTL)
    assert portal.post("/auth/link/use", json={"token": token}, headers=WRITE).status_code == 200
    assert portal.post("/auth/password", json={"password": GOOD}, headers=WRITE).status_code == 200
    reply = portal.post("/api/settings/update", json={}, headers=WRITE)
    assert reply.status_code == 200 and started == [1]
    assert about.about(runtime)["confirm"] == "none"


@pytest.mark.parametrize("entry", ["password", "oauth"])
def test_automatic_mfa_mail_shares_resend_limit(runtime, portal, mail, entry):
    from starlette.requests import Request

    from vibesynergy.portal import auth_api

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    auth._set_mfa(runtime.engine, acc["id"], mail=True)
    for _ in range(auth.MAX_MAILS_CLIENT + 1):
        if entry == "password":
            reply = portal.post(
                "/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE
            )
            assert reply.status_code == 200
            assert reply.json() == {"next": "mfa", "method": "mail", "methods": ["mail"]}
        else:
            # OAuth's approve handler calls this same helper after checking the password.
            request = Request({"type": "http", "headers": [], "client": ("testclient", 0)})
            step = auth_api.start_session(runtime, request, acc["id"])
            assert step.next == "mfa"
    assert len(mail) == auth.MAX_MAILS_CLIENT
    if entry == "password":
        reply = portal.post("/auth/mfa/send", headers=WRITE)
        assert reply.status_code == 429
        assert reply.json() == {"error": "Too many mails. Try again in a little while."}
        assert len(mail) == auth.MAX_MAILS_CLIENT


@pytest.mark.parametrize("failure_at", ["configured", "send"])
def test_security_mail_failure_preserves_confirmed_totp(
    runtime, portal, mail, monkeypatch, caplog, failure_at
):
    from vibesynergy import mailer

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    secret = portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE).json()["secret"]

    def fail(*args, **kwargs):
        raise ValueError("synthetic confidential detail")

    monkeypatch.setattr(mailer, failure_at, fail)
    code = auth._totp(secret, int(auth.time.time() // 30))
    caplog.clear()
    reply = portal.post("/auth/totp/confirm", json={"code": code}, headers=WRITE)
    assert reply.status_code == 200
    codes = reply.json()["backup_codes"]
    assert len(codes) == auth.BACKUP_CODES
    assert auth.check_second_factor(runtime.engine, runtime.settings, acc["id"], codes[0])
    assert "Auth mail failed: ValueError" in caplog.text
    assert "synthetic confidential detail" not in caplog.text
    assert EMAIL not in caplog.text


def test_cancel_totp_only_affects_callers_setup(runtime, portal):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    other = TestClient(create_portal_app(runtime), base_url="http://localhost")
    for client in (portal, other):
        client.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    secret = portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE).json()["secret"]
    assert other.post("/auth/totp/cancel", headers=WRITE).json() == {"ok": True}
    assert portal.get("/auth/account").json()["totp_pending"]["secret"] == secret
    assert portal.post("/auth/totp/cancel", headers=WRITE).json() == {"ok": True}
    assert portal.get("/auth/account").json()["totp_pending"] is None


def test_mailed_codes_are_bound_to_pending_browser_session(runtime, portal, mail, monkeypatch):
    digits = iter("111111222222333333")
    monkeypatch.setattr(auth.secrets, "choice", lambda alphabet: next(digits))
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    auth._set_mfa(runtime.engine, acc["id"], mail=True)
    other = TestClient(create_portal_app(runtime), base_url="http://localhost")
    portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    first = mail[-1][2].split("code: ", 1)[1][:6]
    other.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert other.post("/auth/mfa", json={"code": first}, headers=WRITE).status_code == 401
    assert other.post("/auth/mfa/send", headers=WRITE).status_code == 200
    second = mail[-1][2].split("code: ", 1)[1][:6]
    assert portal.post("/auth/mfa", json={"code": first}, headers=WRITE).json() == {"next": "done"}
    assert other.post("/auth/mfa", json={"code": second}, headers=WRITE).json() == {"next": "done"}
