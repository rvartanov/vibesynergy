"""Passkeys for the portal login (#405): register, sign in without the second step, remove,
and every way a ceremony must be refused. A software authenticator stands in for the
device (tests/passkey_helpers.py); all data is synthetic."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from passkey_helpers import SoftAuthenticator
from sqlalchemy import select, update

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth, passkey
from vibesynergy.store.schema import audit_log, auth_passkey_challenge

pytestmark = pytest.mark.auth

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"
ORIGIN = "http://localhost"
WRITE = {"x-vibesynergy": "portal", "origin": ORIGIN}


@pytest.fixture
def app(runtime):
    return create_portal_app(runtime)


@pytest.fixture
def portal(app):
    return TestClient(app, base_url=ORIGIN)


@pytest.fixture
def account(runtime):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    return acc


def _login(portal) -> None:
    reply = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert reply.json() == {"next": "done"}


def _register(portal, device: SoftAuthenticator, name: str = "Phone") -> dict:
    options = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    assert options.status_code == 200, options.text
    reply = portal.post(
        "/auth/passkey/register",
        json={"credential": device.create(options.json()), "name": name},
        headers=WRITE,
    )
    assert reply.status_code == 200, reply.text
    return reply.json()


def _signin(portal, device: SoftAuthenticator, **kwargs):
    options = portal.post("/auth/passkey/signin/start", json={}, headers=WRITE)
    assert options.status_code == 200, options.text
    return portal.post(
        "/auth/passkey/signin",
        json={"credential": device.get(options.json(), **kwargs)},
        headers=WRITE,
    )


def _actions(runtime) -> list[tuple[str, str]]:
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(audit_log.c.action, audit_log.c.outcome)).all()
    return [(a, o) for a, o in rows]


def _enable_totp(runtime, portal) -> None:
    secret = portal.post("/auth/totp/start", json={"current": GOOD}, headers=WRITE).json()["secret"]
    code = auth._totp(secret, int(auth.time.time() // 30))
    assert portal.post("/auth/totp/confirm", json={"code": code}, headers=WRITE).status_code == 200
    assert auth.methods(auth.account(runtime.engine)) == ["totp"]


def test_register_sign_in_without_the_second_step_and_remove(runtime, portal, account):
    _login(portal)
    _enable_totp(runtime, portal)
    device = SoftAuthenticator(ORIGIN)
    added = _register(portal, device, "  Chrome  on   Android ")
    assert added["name"] == "Chrome on Android"
    options = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    public = options.json()["publicKey"]
    # Discoverable, user verification required, no attestation, this device excluded.
    assert public["authenticatorSelection"]["residentKey"] == "required"
    assert public["authenticatorSelection"]["userVerification"] == "required"
    assert public["attestation"] == "none" and public["rp"]["id"] == "localhost"
    assert [c["id"] for c in public["excludeCredentials"]] == [
        device.create(options.json())["rawId"]
    ]
    portal.post("/auth/logout", headers=WRITE)
    assert portal.get("/api/meta").status_code == 401

    # Two-step verification is on, and still the passkey needs no second step.
    signin = portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).json()
    assert "allowCredentials" not in signin["publicKey"]  # no address needed
    assert signin["publicKey"]["userVerification"] == "required"
    reply = portal.post(
        "/auth/passkey/signin", json={"credential": device.get(signin)}, headers=WRITE
    )
    assert reply.status_code == 200 and reply.json() == {"next": "done"}
    assert portal.get("/api/meta").status_code == 200
    assert portal.get("/auth/state").json()["logged_in"] is True
    assert ("auth.login.passkey", "ok") in _actions(runtime)

    listed = portal.get("/auth/account").json()["passkeys"]
    assert [p["name"] for p in listed] == ["Chrome on Android"]
    assert listed[0]["last_used_at"] and listed[0]["created_at"]

    # Removing the last passkey: the password and its second step still work.
    assert portal.post(
        "/auth/passkey/remove", json={"id": listed[0]["id"]}, headers=WRITE
    ).json() == {"removed": True}
    assert portal.get("/auth/account").json()["passkeys"] == []
    portal.post("/auth/logout", headers=WRITE)
    step = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert step.json() == {"next": "mfa", "method": "totp", "methods": ["totp"]}
    # A removed passkey is not known any more.
    portal.post("/auth/logout", headers=WRITE)
    gone = _signin(portal, device)
    assert gone.status_code == 401 and gone.json()["error"] == passkey.NOT_KNOWN


def test_adding_a_passkey_needs_the_full_sign_in_and_the_password(runtime, portal, account):
    # Not signed in at all.
    start = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    assert start.status_code == 401
    _login(portal)
    _enable_totp(runtime, portal)
    portal.post("/auth/logout", headers=WRITE)
    # Password passed, second step not yet: no downgrade to "password only".
    step = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert step.json()["next"] == "mfa"
    start = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    assert start.status_code == 401
    finish = portal.post(
        "/auth/passkey/register", json={"credential": {}, "name": "x"}, headers=WRITE
    )
    assert finish.status_code == 401


def test_adding_a_passkey_asks_the_password_again(runtime, portal, account):
    _login(portal)
    for current in (None, "wrong-password-here"):
        reply = portal.post(
            "/auth/passkey/register/start", json={"current": current}, headers=WRITE
        )
        assert reply.status_code == 400
    assert ("auth.recheck", "refused") in _actions(runtime)


def test_wrong_origin_and_wrong_rp_id_are_refused(runtime, portal, account):
    _login(portal)
    device = SoftAuthenticator(ORIGIN)
    options = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    evil = device.create(options.json(), origin="https://evil.example.test")
    reply = portal.post(
        "/auth/passkey/register", json={"credential": evil, "name": "x"}, headers=WRITE
    )
    assert reply.status_code == 400 and reply.json()["error"] == passkey.REFUSED
    _register(portal, device)
    portal.post("/auth/logout", headers=WRITE)

    assert _signin(portal, device, origin="http://localhost:9").status_code == 401
    other = SoftAuthenticator(
        ORIGIN, rp_id="evil.example.test", key=device.key, credential_id=device.credential_id
    )
    other.user_handle = device.user_handle
    assert _signin(portal, other).status_code == 401
    assert portal.get("/api/meta").status_code == 401
    assert ("auth.login.passkey", "refused") in _actions(runtime)


def test_a_challenge_is_used_once_and_expires(runtime, portal, account):
    _login(portal)
    device = SoftAuthenticator(ORIGIN)
    _register(portal, device)
    portal.post("/auth/logout", headers=WRITE)

    options = portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).json()
    answer = device.get(options)
    cookie = portal.cookies.get("vs_passkey")
    assert portal.post("/auth/passkey/signin", json={"credential": answer}, headers=WRITE).json()
    portal.post("/auth/logout", headers=WRITE)
    # Replayed: the same answer with the same ceremony cookie.
    portal.cookies.set("vs_passkey", cookie, path="/auth/passkey")
    replay = portal.post("/auth/passkey/signin", json={"credential": answer}, headers=WRITE)
    assert replay.status_code == 401 and replay.json()["error"] == passkey.EXPIRED

    # Expired: a ceremony older than its lifetime.
    options = portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).json()
    with runtime.engine.begin() as conn:
        conn.execute(
            update(auth_passkey_challenge).values(expires_at=auth.utc_now() - timedelta(seconds=1))
        )
    late = portal.post(
        "/auth/passkey/signin", json={"credential": device.get(options)}, headers=WRITE
    )
    assert late.status_code == 401 and late.json()["error"] == passkey.EXPIRED


def test_a_challenge_from_another_browser_or_session_is_refused(runtime, app, account):
    first, second = TestClient(app, base_url=ORIGIN), TestClient(app, base_url=ORIGIN)
    _login(first)
    device = SoftAuthenticator(ORIGIN)
    _register(first, device)
    first.post("/auth/logout", headers=WRITE)

    # Sign-in started in one browser, finished in another (without its cookie).
    options = first.post("/auth/passkey/signin/start", json={}, headers=WRITE).json()
    other = second.post(
        "/auth/passkey/signin", json={"credential": device.get(options)}, headers=WRITE
    )
    assert other.status_code == 401 and other.json()["error"] == passkey.EXPIRED

    # Adding started in one session, finished in another session with the same cookie.
    _login(first)
    _login(second)
    options = first.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    second.cookies.set("vs_passkey", first.cookies.get("vs_passkey"), path="/auth/passkey")
    new = SoftAuthenticator(ORIGIN)
    reply = second.post(
        "/auth/passkey/register",
        json={"credential": new.create(options.json()), "name": "x"},
        headers=WRITE,
    )
    assert reply.status_code == 400 and reply.json()["error"] == passkey.EXPIRED
    assert len(first.get("/auth/account").json()["passkeys"]) == 1


def test_user_verification_is_required(runtime, portal, account):
    _login(portal)
    weak = SoftAuthenticator(ORIGIN, user_verified=False)
    options = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    reply = portal.post(
        "/auth/passkey/register",
        json={"credential": weak.create(options.json()), "name": "x"},
        headers=WRITE,
    )
    assert reply.status_code == 400
    device = SoftAuthenticator(ORIGIN)
    _register(portal, device)
    portal.post("/auth/logout", headers=WRITE)
    device.user_verified = False
    assert _signin(portal, device).status_code == 401
    device.user_verified = True
    assert _signin(portal, device).json() == {"next": "done"}


def test_a_counter_that_goes_back_is_a_cloned_passkey(runtime, portal, account):
    _login(portal)
    device = SoftAuthenticator(ORIGIN, counter=5)
    _register(portal, device)
    portal.post("/auth/logout", headers=WRITE)
    assert _signin(portal, device).json() == {"next": "done"}  # 6 > 5
    portal.post("/auth/logout", headers=WRITE)
    device.counter = 2  # the clone's counter lags behind
    clone = _signin(portal, device)
    assert clone.status_code == 401
    assert ("auth.login.passkey", "clone") in _actions(runtime)


def test_a_passkey_without_a_counter_keeps_working(runtime, portal, account):
    _login(portal)
    device = SoftAuthenticator(ORIGIN, step=0)
    _register(portal, device)
    for _ in range(2):
        portal.post("/auth/logout", headers=WRITE)
        assert _signin(portal, device).json() == {"next": "done"}


def test_an_unknown_passkey_is_refused(runtime, portal, account):
    _login(portal)
    _register(portal, SoftAuthenticator(ORIGIN))
    portal.post("/auth/logout", headers=WRITE)
    stranger = SoftAuthenticator(ORIGIN)
    reply = _signin(portal, stranger)
    assert reply.status_code == 401 and reply.json()["error"] == passkey.NOT_KNOWN
    assert ("auth.login.passkey", "unknown") in _actions(runtime)


def test_the_lockout_holds_for_passkeys_too(runtime, portal, account):
    _login(portal)
    device = SoftAuthenticator(ORIGIN)
    _register(portal, device)
    portal.post("/auth/logout", headers=WRITE)
    options = portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).json()
    for _ in range(auth.MAX_FAILURES_CLIENT):
        auth.note_attempt(runtime.engine, "someone@example.com", "testclient", False)
    locked = portal.post(
        "/auth/passkey/signin", json={"credential": device.get(options)}, headers=WRITE
    )
    assert locked.status_code == 429
    # A locked address cannot start a new ceremony either.
    assert portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).status_code == 429
    assert ("auth.login.passkey", "locked") in _actions(runtime)
    assert portal.get("/api/meta").status_code == 401


def test_failed_passkeys_count_as_failed_attempts(runtime, portal, account):
    _login(portal)
    _register(portal, SoftAuthenticator(ORIGIN))
    portal.post("/auth/logout", headers=WRITE)
    for _ in range(auth.MAX_FAILURES_CLIENT):
        _signin(portal, SoftAuthenticator(ORIGIN))
    assert auth.lock_reason(runtime.engine, EMAIL, "testclient") == "client"


def test_the_relying_party_comes_from_the_config(runtime):
    settings = runtime.settings
    settings.portal["hosts"] = ["vs.example.org"]
    settings.server["aliases"] = ["other.example.net"]
    rp = passkey.relying_party
    assert rp(settings, "https://vs.example.org") == ("https://vs.example.org", "vs.example.org")
    assert rp(settings, "http://localhost:8447") == ("http://localhost:8447", "localhost")
    assert rp(settings, "https://other.example.net:8446") == (
        "https://other.example.net:8446",
        "other.example.net",
    )
    for bad in (
        None,
        "",
        "https://evil.example.test",  # not in the config
        "http://vs.example.org",  # plain http on a real name
        "http://127.0.0.1:8447",  # an address, not a name
        "https://vs.example.org/login",
        "null",
    ):
        with pytest.raises(passkey.PasskeyError):
            rp(settings, bad)
    # One passkey for every name under a parent domain, when the config says so.
    settings.portal["hosts"] = ["vs.example.org", "app.example.org"]
    settings.portal["passkey_rp_id"] = "example.org"
    assert rp(settings, "https://app.example.org")[1] == "example.org"
    assert rp(settings, "https://other.example.net")[1] == "other.example.net"


def test_sign_in_needs_an_origin(runtime, portal, account):
    reply = portal.post("/auth/passkey/signin/start", json={}, headers={"x-vibesynergy": "portal"})
    assert reply.status_code == 400 and reply.json()["error"] == passkey.NO_ADDRESS


def test_no_passkeys_behind_a_share_link(runtime):
    shared = TestClient(create_portal_app(runtime, share_mode=True), base_url=ORIGIN)
    assert shared.post("/auth/passkey/signin/start", json={}, headers=WRITE).status_code == 404


@pytest.mark.parametrize("value", ['"https://example.org"', '"example.org:443"', "true", '"x"'])
def test_a_bad_passkey_rp_id_is_refused(tmp_path, value):
    from vibesynergy.core.config import ConfigError, load_settings

    path = tmp_path / "config.toml"
    path.write_text(f'[user]\ntimezone = "Europe/Amsterdam"\n\n[portal]\npasskey_rp_id = {value}\n')
    with pytest.raises(ConfigError, match="passkey_rp_id"):
        load_settings(path)
    path.write_text(
        '[user]\ntimezone = "Europe/Amsterdam"\n\n[portal]\npasskey_rp_id = "example.org"\n'
    )
    assert load_settings(path).portal["passkey_rp_id"] == "example.org"


# --- review follow-ups: recovery, mails, malformed answers, more refusals -------------------


@pytest.fixture
def mail(monkeypatch):
    from vibesynergy import mailer

    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mailer, "configured", lambda settings: True)
    monkeypatch.setattr(
        mailer,
        "send",
        lambda settings, to, subject, body, html=None: sent.append((to, subject, body)),
    )
    return sent


def test_adding_and_removing_a_passkey_is_mailed(runtime, portal, account, mail):
    _login(portal)
    _register(portal, SoftAuthenticator(ORIGIN), "Work laptop")
    added = [m for m in mail if m[1] == "New passkey for VibeSynergy"]
    assert added and added[0][0] == EMAIL and "Work laptop" in added[0][2]
    listed = portal.get("/auth/account").json()["passkeys"]
    portal.post("/auth/passkey/remove", json={"id": listed[0]["id"]}, headers=WRITE)
    removed = [m for m in mail if m[1] == "Passkey removed from VibeSynergy"]
    assert removed and "Work laptop" in removed[0][2]
    # In Dutch when the browser asks for Dutch.
    nl = {**WRITE, "accept-language": "nl-NL"}
    _register_with(portal, SoftAuthenticator(ORIGIN), nl)
    assert mail[-1][1] == "Nieuwe toegangssleutel bij VibeSynergy"


def _register_with(portal, device, headers):
    options = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=headers)
    reply = portal.post(
        "/auth/passkey/register",
        json={"credential": device.create(options.json()), "name": "x"},
        headers=headers,
    )
    assert reply.status_code == 200, reply.text


def test_recovery_with_reset_mfa_removes_every_passkey(runtime, portal, account, monkeypatch):
    from typer.testing import CliRunner

    from vibesynergy.cli.main import app as cli

    _login(portal)
    device = SoftAuthenticator(ORIGIN)
    _register(portal, device)
    _register(portal, SoftAuthenticator(ORIGIN))
    runner = CliRunner()
    plain = runner.invoke(cli, ["password-reset", "--show"])
    assert plain.exit_code == 0, plain.output
    assert "2 passkey(s) keep working" in plain.output and "--reset-mfa" in plain.output
    assert len(passkey.passkeys(runtime.engine, account["id"])) == 2
    reset = runner.invoke(cli, ["password-reset", "--reset-mfa", "--show"])
    assert reset.exit_code == 0, reset.output
    assert "Every passkey is removed (2)" in reset.output
    assert passkey.passkeys(runtime.engine, account["id"]) == []
    portal.post("/auth/logout", headers=WRITE)
    assert _signin(portal, device).json()["error"] == passkey.NOT_KNOWN


@pytest.mark.parametrize(
    "spoil",
    [
        lambda a: a["response"].update(authenticatorData=a["response"]["authenticatorData"][:10]),
        lambda a: a["response"].update(authenticatorData="!!not-base64!!"),
        lambda a: a["response"].update(clientDataJSON="e30"),  # "{}"
        lambda a: a["response"].update(signature=""),
        lambda a: a["response"].pop("signature"),
        lambda a: a.update(rawId=12345),
    ],
)
def test_a_malformed_answer_is_refused_and_counted(runtime, portal, account, spoil):
    _login(portal)
    device = SoftAuthenticator(ORIGIN)
    _register(portal, device)
    portal.post("/auth/logout", headers=WRITE)
    options = portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).json()
    answer = device.get(options)
    spoil(answer)
    reply = portal.post("/auth/passkey/signin", json={"credential": answer}, headers=WRITE)
    assert reply.status_code == 401, reply.text
    assert ("auth.login.passkey", "refused") in _actions(runtime)
    with runtime.engine.connect() as conn:
        from vibesynergy.store.schema import auth_attempt

        failed = conn.execute(
            select(auth_attempt.c.id).where(
                auth_attempt.c.key == "client:testclient", auth_attempt.c.ok.is_(False)
            )
        ).all()
    assert failed


def test_a_malformed_registration_is_refused(runtime, portal, account):
    _login(portal)
    options = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    created = SoftAuthenticator(ORIGIN).create(options.json())
    created["response"]["attestationObject"] = created["response"]["attestationObject"][:20]
    reply = portal.post(
        "/auth/passkey/register", json={"credential": created, "name": "x"}, headers=WRITE
    )
    assert reply.status_code == 400 and reply.json()["error"] == passkey.REFUSED


def test_bad_signature_missing_presence_and_wrong_user_are_refused(runtime, portal, account):
    from cryptography.hazmat.primitives.asymmetric import ec

    _login(portal)
    device = SoftAuthenticator(ORIGIN)
    _register(portal, device)
    portal.post("/auth/logout", headers=WRITE)
    # The same credential id, signed with another key.
    forger = SoftAuthenticator(
        ORIGIN,
        credential_id=device.credential_id,
        key=ec.generate_private_key(ec.SECP256R1()),
        counter=100,
    )
    forger.user_handle = device.user_handle
    assert _signin(portal, forger).status_code == 401
    # The user-present flag missing.
    device.user_present = False
    assert _signin(portal, device).status_code == 401
    device.user_present = True
    # A user handle of another account, and none at all.
    real = device.user_handle
    device.user_handle = b"someone-else-entirely-0000000000"
    assert _signin(portal, device).status_code == 401
    device.user_handle = None
    assert _signin(portal, device).status_code == 401
    device.user_handle = real
    assert _signin(portal, device).json() == {"next": "done"}
    assert portal.get("/api/meta").status_code == 200


def test_starting_sign_ins_is_limited_per_client(runtime, portal, account):
    for _ in range(auth.MAX_CEREMONIES_CLIENT):
        assert portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).status_code == 200
    assert portal.post("/auth/passkey/signin/start", json={}, headers=WRITE).status_code == 429


def test_the_fido2_library_does_not_log_credential_ids():
    import logging

    assert logging.getLogger("fido2").getEffectiveLevel() >= logging.WARNING


def test_junk_passkey_answers_do_not_slow_the_owner_elsewhere(runtime, app, account):
    """A failed passkey counts against the visitor, never against the owner's address."""
    stranger = TestClient(app, base_url=ORIGIN, client=("203.0.113.7", 50000))
    owner = TestClient(app, base_url=ORIGIN, client=("198.51.100.9", 50000))
    _login(owner)
    device = SoftAuthenticator(ORIGIN)
    _register(owner, device)
    owner.post("/auth/logout", headers=WRITE)
    for _ in range(auth.MAX_FAILURES_EMAIL + 5):
        _signin(stranger, SoftAuthenticator(ORIGIN))
    assert auth.email_wait(runtime.engine, EMAIL) == timedelta(0)
    assert auth.lock_reason(runtime.engine, EMAIL, "198.51.100.9") is None
    assert _signin(owner, device).json() == {"next": "done"}
    owner.post("/auth/logout", headers=WRITE)
    _login(owner)


def test_recovery_ends_every_session_and_ceremony_at_once(runtime, app, account):
    from typer.testing import CliRunner

    from vibesynergy.cli.main import app as cli

    thief = TestClient(app, base_url=ORIGIN)
    _login(thief)
    options = thief.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    signin = TestClient(app, base_url=ORIGIN)
    signin.post("/auth/passkey/signin/start", json={}, headers=WRITE)
    reset = CliRunner().invoke(cli, ["password-reset", "--reset-mfa", "--show"])
    assert reset.exit_code == 0, reset.output
    assert "Every device is logged out (1 sessions)" in reset.output
    assert thief.get("/api/meta").status_code == 401
    with runtime.engine.connect() as conn:
        assert conn.execute(select(auth_passkey_challenge)).all() == []
    # The ceremony started before the reset cannot be finished.
    reply = thief.post(
        "/auth/passkey/register",
        json={"credential": SoftAuthenticator(ORIGIN).create(options.json()), "name": "x"},
        headers=WRITE,
    )
    assert reply.status_code == 401
    assert passkey.passkeys(runtime.engine, account["id"]) == []


def test_the_passkey_mail_names_the_source_not_the_proxy(runtime, account, mail):
    app = create_portal_app(runtime)
    agent = "Mozilla/5.0 (Windows NT 10.0; rv:1.0) Gecko/1 Firefox/120.0"
    visitor = TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50000))  # the local proxy
    headers = {**WRITE, "user-agent": agent}
    visitor.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=headers)
    _register_with(visitor, SoftAuthenticator(ORIGIN), {**headers, "x-forwarded-for": "192.0.2.8"})
    body = [m for m in mail if m[1] == "New passkey for VibeSynergy"][-1][2]
    assert "Source: 192.0.2.8 (Windows · Firefox)" in body
    _register_with(visitor, SoftAuthenticator(ORIGIN), headers)  # no header: only the proxy
    body = [m for m in mail if m[1] == "New passkey for VibeSynergy"][-1][2]
    assert "Source: via your server's proxy (address unknown) (Windows · Firefox)" in body


def test_only_a_top_level_same_origin_ceremony_is_accepted(runtime, portal, account):
    """#677: embedded or cross-origin sign-in is not supported, whatever top origin it names."""
    _login(portal)
    device = SoftAuthenticator(ORIGIN)
    _register(portal, device)  # a normal, top-level ceremony on the exact origin works
    portal.post("/auth/logout", headers=WRITE)
    assert _signin(portal, device).status_code == 200
    portal.post("/auth/logout", headers=WRITE)

    for top in (None, ORIGIN, "https://evil.example.test"):
        embedded = SoftAuthenticator(
            ORIGIN,
            key=device.key,
            credential_id=device.credential_id,
            counter=device.counter,
            cross_origin=True,
            top_origin=top,
        )
        embedded.user_handle = device.user_handle
        assert _signin(portal, embedded).status_code == 401, top
    assert portal.get("/api/meta").status_code == 401
    assert _signin(portal, device).status_code == 200  # the device itself still works


def test_an_embedded_registration_is_refused(runtime, portal, account):
    _login(portal)
    embedded = SoftAuthenticator(ORIGIN, top_origin="https://evil.example.test")
    options = portal.post("/auth/passkey/register/start", json={"current": GOOD}, headers=WRITE)
    reply = portal.post(
        "/auth/passkey/register",
        json={"credential": embedded.create(options.json()), "name": "x"},
        headers=WRITE,
    )
    assert reply.status_code == 400 and reply.json()["error"] == passkey.REFUSED


def test_the_library_default_for_the_top_origin_is_an_error():
    """The pyproject filter turns the library's warning into an error, so the server must
    state its policy itself (the warning showed 162 times in a test run)."""
    from fido2.server import Fido2Server
    from fido2.webauthn import PublicKeyCredentialRpEntity

    passkey._server("http://localhost", "localhost")  # states the policy: no warning
    with pytest.raises(DeprecationWarning):
        Fido2Server(PublicKeyCredentialRpEntity(id="localhost", name="x"))
