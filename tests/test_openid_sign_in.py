"""Log in with your own sign-in service (#1139): off by default, connect, sign in, renew,
sign out, and every wrong answer refused. A made-up service on this computer."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from openid_helpers import CLIENT, SECRET, STRONG, fake_service
from sqlalchemy import select, update
from typer.testing import CliRunner

from vibesynergy.core import openid_client
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth, openid_sign_in
from vibesynergy.store.schema import audit_log, auth_openid, auth_openid_request, auth_session

pytestmark = pytest.mark.auth

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"
WRITE = {"x-vibesynergy": "portal"}
BASE = "https://app.example.test"


@pytest.fixture
def outside():
    with fake_service() as service:
        yield service


@pytest.fixture
def rt(runtime, outside):
    runtime.settings.server["canonical_url"] = BASE
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    openid_sign_in.configure(
        runtime.engine, runtime.settings, outside.issuer, CLIENT, SECRET, "Example", STRONG
    )
    openid_sign_in._no_answer.clear()
    return runtime


@pytest.fixture
def portal(rt):
    return TestClient(create_portal_app(rt), base_url=BASE, follow_redirects=False)


def post(portal, path, body=None):
    return portal.post(path, json=body or {}, headers=WRITE)


def go(outside, url):
    """The browser at the service: the address it is sent back to."""
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    back = outside.authorize(query)
    assert back.startswith(BASE + openid_sign_in.CALLBACK_PATH)
    return back


def password_login(portal):
    assert post(portal, "/auth/login", {"email": EMAIL, "password": GOOD}).status_code == 200


def connect(portal, outside):
    password_login(portal)
    start = post(portal, "/auth/openid/connect/start", {"current": GOOD})
    assert start.status_code == 200, start.text
    back = portal.get(go(outside, start.json()["url"]))
    assert back.headers["location"] == "/#/settings/account"
    assert post(portal, "/auth/openid/connect/confirm").status_code == 200
    portal.cookies.clear()


def sign_in(portal, outside, next_page="/"):
    start = post(portal, "/auth/openid/start", {"next": next_page})
    assert start.status_code == 200, start.text
    return portal.get(go(outside, start.json()["url"]))


def logged_in(portal):
    return portal.get("/auth/state").json()["logged_in"]


def rows(rt, table):
    with rt.engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(table)).mappings()]


def lapse(rt, **values):
    with rt.engine.begin() as conn:
        conn.execute(update(auth_session).values(**values))


def test_off_by_default(runtime):
    runtime.settings.server["canonical_url"] = BASE
    auth.create_account(runtime.engine, EMAIL)
    portal = TestClient(create_portal_app(runtime), base_url=BASE, follow_redirects=False)
    assert portal.get("/auth/state").json()["service"] is None
    assert post(portal, "/auth/openid/start").status_code == 404
    back = portal.get(openid_sign_in.CALLBACK_PATH + "?code=x&state=y")
    assert back.headers["location"].startswith("/login?service=off")
    assert portal.post(openid_sign_in.LOGOUT_PATH, data={"logout_token": "x"}).status_code == 400


def test_connect_then_sign_in(rt, portal, outside):
    connect(portal, outside)
    assert outside.asked[-1]["prompt"] == "login"
    [link] = rows(rt, auth_openid)
    assert (link["subject"], link["name"]) == ("subject-a", "Person A")
    assert not logged_in(portal)
    back = sign_in(portal, outside, "/#/plan")
    assert back.status_code == 303 and back.headers["location"] == "/#/plan"
    assert "prompt" not in outside.asked[-1]
    assert outside.asked[-1]["code_challenge_method"] == "S256"
    assert portal.get("/api/dashboard").status_code == 200
    session = portal.get("/auth/account").json()
    assert session["service"]["connected"]["name"] == "Person A"
    # Nothing of the service's tokens or the secret is readable outside the encrypted store.
    [row] = [r for r in rows(rt, auth_session) if r["openid_until"]]
    assert row["openid_until"] <= utc_now() + timedelta(hours=1, seconds=5)
    assert not any(token in str(row) for token in outside.refresh)
    for path in rt.settings.secrets_dir.rglob("*"):
        if path.is_file():
            assert SECRET.encode() not in path.read_bytes()


def test_an_unknown_person_gets_no_account_and_no_session(rt, portal, outside):
    outside.person = {"sub": "subject-b", "name": EMAIL, "email": EMAIL}
    back = sign_in(portal, outside)
    assert back.headers["location"].startswith("/login?service=not_connected")
    assert not logged_in(portal) and rows(rt, auth_openid) == []


def test_refused_at_the_service(portal, outside):
    outside.error = "access_denied"
    back = sign_in(portal, outside)
    assert back.headers["location"].startswith("/login?service=not_allowed")


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "another"},
        {"nonce": None},
        {"aud": "client-b"},
        {"aud": [CLIENT, "client-b"]},
        {"azp": "client-b"},
        {"iss": "https://other.example.test"},
        {"exp": 1_000_000_000},
        {"iat": 4_000_000_000},
        {"sub": None},
        {"exp": None},
    ],
)
def test_a_wrong_token_is_refused(rt, portal, outside, claims):
    connect(portal, outside)
    outside.claims = claims
    back = sign_in(portal, outside)
    assert back.headers["location"].startswith("/login?service=refused")
    assert not logged_in(portal)


def test_another_signature_or_kind_is_refused(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    sign = outside.sign
    other = Ed25519PrivateKey.generate()
    monkeypatch.setattr(
        outside, "sign", lambda claims, typ="JWT", key=None: sign(claims, typ, other)
    )
    assert "service=refused" in sign_in(portal, outside).headers["location"]
    monkeypatch.setattr(
        outside, "sign", lambda claims, typ="JWT", key=None: sign(claims, "logout+jwt")
    )
    assert "service=refused" in sign_in(portal, outside).headers["location"]
    monkeypatch.setattr(
        outside,
        "sign",
        lambda claims, typ="JWT", key=None: openid_client.jwt.encode(
            claims, "", algorithm="none", headers={"kid": outside.kid}
        ),
    )
    assert "service=refused" in sign_in(portal, outside).headers["location"]
    assert not logged_in(portal)


def test_state_belongs_to_the_browser_and_works_once(rt, portal, outside):
    connect(portal, outside)
    url = go(outside, post(portal, "/auth/openid/start").json()["url"])
    stranger = TestClient(portal.app, base_url=BASE, follow_redirects=False)
    assert "service=expired" in stranger.get(url).headers["location"]
    cookies = dict(portal.cookies)
    assert portal.get(url).headers["location"] == "/"
    stranger.cookies.set("vs_openid", cookies["vs_openid"], path="/auth/openid")
    assert "service=expired" in stranger.get(url).headers["location"]
    portal.cookies.clear()
    url = go(outside, post(portal, "/auth/openid/start").json()["url"])
    wrong = url.replace("state=", "state=x")
    assert "service=refused" in portal.get(wrong).headers["location"]
    assert "service=expired" in portal.get(url).headers["location"]  # spent


def test_the_second_step_after_a_weak_sign_in(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    acc = auth.account(rt.engine)
    auth._set_mfa(rt.engine, acc["id"], totp=True)
    assert sign_in(portal, outside).headers["location"] == "/"  # strong: replaces it
    portal.cookies.clear()
    outside.acr = "example:link"
    back = sign_in(portal, outside, "/#/plan")
    assert back.headers["location"].startswith("/login?next=")
    assert portal.get("/api/dashboard").status_code == 401
    assert portal.get("/auth/state").json()["mfa_pending"] is True
    monkeypatch.setattr(auth, "check_second_factor", lambda *a: a[3] == "123456")
    assert post(portal, "/auth/mfa", {"code": "123456"}).json()["next"] == "done"
    [row] = [
        r for r in rows(rt, auth_session) if r["id"] == auth._hash(portal.cookies["vs_session"])
    ]
    assert row["mfa_ok"] and row["openid_until"]  # still the service's session
    assert row["openid_grant"] and row["openid_sid"] == "sid-1"


def test_a_session_goes_on_only_while_the_service_agrees(rt, portal, outside):
    connect(portal, outside)
    sign_in(portal, outside)
    assert portal.get("/api/dashboard").status_code == 200 and outside.renewals == 0
    # Nearly over, and over: asked again, with a new renewal token each time.
    for left in (timedelta(minutes=5), timedelta(minutes=-5)):
        lapse(rt, openid_until=utc_now() + left)
        assert portal.get("/api/dashboard").status_code == 200
    assert outside.renewals == 2
    # No answer: closed, but not ended; it goes on when the service answers again.
    outside.status = 500
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    assert portal.get("/api/dashboard").status_code == 401
    outside.status = None
    openid_sign_in._no_answer.clear()
    assert portal.get("/api/dashboard").status_code == 200
    # A no ends it, without the word that drops the browser's drafts.
    outside.refresh.clear()
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    refused = portal.get("/api/dashboard")
    assert refused.status_code == 401 and "code" not in refused.json()
    openid_sign_in.prune(rt.engine, rt.settings)
    assert not openid_sign_in._store(rt.settings).get(openid_sign_in.SESSIONS_DOC)


def test_waiting_requests_ask_a_silent_service_once(rt, portal, outside, monkeypatch):
    import threading
    import time

    connect(portal, outside)
    sign_in(portal, outside)
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    asked = []

    def silent(self, refresh):
        asked.append(refresh)
        time.sleep(0.3)
        raise openid_client.ServiceError("unavailable", "answer")

    monkeypatch.setattr(openid_client.Provider, "renew", silent)
    token = portal.cookies["vs_session"]
    calls = [
        threading.Thread(target=openid_sign_in.renew_if_due, args=(rt.engine, rt.settings, token))
        for _ in range(5)
    ]
    for c in calls:
        c.start()
    for c in calls:
        c.join()
    assert len(asked) == 1


def test_a_renewal_for_somebody_else_ends_the_session(rt, portal, outside):
    connect(portal, outside)
    sign_in(portal, outside)
    outside.person = {"sub": "subject-b", "name": "Person B"}
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    assert portal.get("/api/dashboard").status_code == 401


def test_sign_out_at_the_service(rt, portal, outside):
    connect(portal, outside)
    own = TestClient(portal.app, base_url=BASE, follow_redirects=False)
    password_login(own)

    def tell(token):
        return portal.post(openid_sign_in.LOGOUT_PATH, data={"logout_token": token}).status_code

    sign_in(portal, outside)
    for bad in (
        outside.logout_token(typ="JWT"),
        outside.logout_token(nonce="x"),
        outside.logout_token(events={}),
        outside.logout_token(aud="client-b"),
        outside.logout_token(sub=None, sid=None),
        outside.logout_token(exp=1_000_000_000),
        outside.id_token(),
        "rubbish",
    ):
        assert tell(bad) == 400
    assert tell(outside.logout_token(sid="another")) == 200 and logged_in(portal)
    assert tell(outside.logout_token()) == 200 and not logged_in(portal)
    sign_in(portal, outside)
    assert tell(outside.logout_token(sid=None)) == 200 and not logged_in(portal)
    assert logged_in(own)  # from the app's own sign-in: goes on
    big = portal.post(openid_sign_in.LOGOUT_PATH, content=b"x" * 40_000)
    assert big.status_code == 400
    # Only this one address is open to a post without the portal's header.
    assert portal.post("/auth/openid/start", json={}).status_code == 403


def test_connecting_asks_the_password_and_a_yes(rt, portal, outside):
    assert post(portal, "/auth/openid/connect/start", {"current": GOOD}).status_code == 401
    password_login(portal)
    assert post(portal, "/auth/openid/connect/start", {"current": "wrong"}).status_code == 400
    start = post(portal, "/auth/openid/connect/start", {"current": GOOD})
    portal.get(go(outside, start.json()["url"]))
    assert portal.get("/auth/account").json()["service"]["waiting"] == {"name": "Person A"}
    assert rows(rt, auth_openid) == []  # not before the yes
    # Another session of the same account cannot say yes to it.
    other = TestClient(portal.app, base_url=BASE, follow_redirects=False)
    password_login(other)
    assert other.get("/auth/account").json()["service"]["waiting"] is None
    assert post(other, "/auth/openid/connect/confirm").status_code == 400
    assert post(portal, "/auth/openid/connect/cancel").status_code == 200
    assert post(portal, "/auth/openid/connect/confirm").status_code == 400
    assert rows(rt, auth_openid) == [] and rows(rt, auth_openid_request) == []


def test_connecting_needs_a_sign_in_of_this_moment_in_the_same_session(rt, portal, outside):
    password_login(portal)
    outside.claims = {"auth_time": int(utc_now().timestamp()) - 600}
    start = post(portal, "/auth/openid/connect/start", {"current": GOOD})
    back = portal.get(go(outside, start.json()["url"]))
    assert back.headers["location"] == "/?service=refused#/settings/account"
    outside.claims = {}
    start = post(portal, "/auth/openid/connect/start", {"current": GOOD})
    url = go(outside, start.json()["url"])
    password_login(portal)  # another session in the same browser
    assert "service=expired" in portal.get(url).headers["location"]
    assert rows(rt, auth_openid) == []


def test_no_connection_without_a_password(rt, portal, outside):
    acc = auth.account(rt.engine)
    with rt.engine.begin() as conn:
        conn.execute(update(auth.auth_account).values(password_hash=None))
    token = auth.new_session(rt.engine, acc["id"], mfa_ok=True)
    portal.cookies.set("vs_session", token)
    reply = post(portal, "/auth/openid/connect/start")
    assert reply.status_code == 400 and "password" in reply.json()["error"]


def test_disconnect_ends_what_came_through_it(rt, portal, outside):
    connect(portal, outside)
    own = TestClient(portal.app, base_url=BASE, follow_redirects=False)
    password_login(own)
    sign_in(portal, outside)
    assert post(own, "/auth/openid/disconnect", {"current": "wrong"}).status_code == 400
    assert post(own, "/auth/openid/disconnect", {"current": GOOD}).json() == {"logged_in": True}
    assert not logged_in(portal) and logged_in(own)
    assert "service=not_connected" in sign_in(portal, outside).headers["location"]


def test_the_page_goes_on_without_the_service(rt, portal, outside, monkeypatch):
    gone = openid_client.ServiceError("unavailable", "answer")

    def fail(*args, **kwargs):
        raise gone

    monkeypatch.setattr(openid_client.Provider, "_ask", fail)
    assert portal.get("/auth/state").json()["service"] == {"name": "Example", "blocker": None}
    reply = post(portal, "/auth/openid/start")
    assert reply.status_code == 503 and "another way" in reply.json()["error"]
    password_login(portal)
    assert logged_in(portal)


def test_only_on_the_canonical_address(rt, outside):
    rt.settings.server["aliases"] = ["alias.example.test"]
    portal = TestClient(create_portal_app(rt), base_url="https://alias.example.test")
    assert portal.get("/auth/state").json()["service"]["blocker"]
    assert post(portal, "/auth/openid/start").status_code == 400


@pytest.mark.parametrize(
    "path", ["//evil.example", "/\\evil.example", "https://evil.example", "/a\nb", ""]
)
def test_the_page_after_signing_in_is_on_this_portal(path):
    assert openid_sign_in.safe_next(path) == "/"


@pytest.mark.parametrize(
    "value", ["http://login.example.test", "login.example.test", "https://a:b@x.test", "https://"]
)
def test_the_service_needs_a_safe_address(value):
    with pytest.raises(ValueError):
        openid_client.clean_issuer(value)


def test_the_secret_goes_only_to_the_service_itself(outside, monkeypatch):
    provider = openid_client.Provider(outside.issuer, CLIENT, SECRET)
    monkeypatch.setattr(
        provider,
        "_read",
        lambda url: {"issuer": outside.issuer, "token_endpoint": "https://evil.example/token"},
    )
    with pytest.raises(openid_client.ServiceError):
        provider.address("token_endpoint")


def test_another_service_or_off_forgets_the_connection(rt, portal, outside):
    connect(portal, outside)
    sign_in(portal, outside)
    openid_sign_in.configure(rt.engine, rt.settings, outside.issuer, CLIENT, SECRET, "Renamed")
    assert logged_in(portal)
    openid_sign_in.configure(rt.engine, rt.settings, outside.issuer, "client-b", SECRET, "Example")
    assert not logged_in(portal) and rows(rt, auth_openid) == []
    openid_sign_in.switch_off(rt.engine, rt.settings)
    assert portal.get("/auth/state").json()["service"] is None


def test_the_command_line(tmp_path):
    from vibesynergy.cli.main import app

    config = tmp_path / "config.toml"
    config.write_text(
        f'[user]\ntimezone = "Europe/Amsterdam"\n[server]\ncanonical_url = "{BASE}"\n'
        f'[storage]\ndata_dir = "{tmp_path / "data"}"\nsecrets_dir = "{tmp_path / "secrets"}"\n'
    )
    run = CliRunner().invoke
    secret = tmp_path / "secret"
    secret.write_text(SECRET + "\n")
    assert run(app, ["init", "--config", str(config)]).exit_code == 0
    off = run(app, ["sign-in-service", "status", "--config", str(config)])
    assert "off" in off.output and BASE + openid_sign_in.CALLBACK_PATH in off.output
    args = ["--issuer", "https://login.example.test", "--client-id", CLIENT, "--name", "Example"]
    done = run(
        app,
        ["sign-in-service", "set", *args, "--secret-file", str(secret), "--config", str(config)],
    )
    assert done.exit_code == 0, done.output
    assert "https://login.example.test" in done.output and SECRET not in done.output
    assert run(app, ["sign-in-service", "off", "--config", str(config)]).exit_code == 0


def test_the_audit_log_names_every_step(rt, portal, outside):
    connect(portal, outside)
    sign_in(portal, outside)
    actions = {r["action"] for r in rows(rt, audit_log)}
    assert {"auth.service.add", "auth.login.service"} <= actions
