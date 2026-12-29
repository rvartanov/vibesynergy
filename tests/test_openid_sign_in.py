"""Log in with your own sign-in service (#1139): off by default, connect, sign in, renew,
sign out, and every wrong answer refused. A made-up service on this computer."""

from __future__ import annotations

import contextlib
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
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


def confirm(portal, shown=None):
    """The yes to the name the page shows (or showed)."""
    waiting = portal.get("/auth/account").json()["service"]["waiting"]
    return post(
        portal, "/auth/openid/connect/confirm", {"id": shown or (waiting or {}).get("id", "x")}
    )


def ask_to_connect(portal, outside):
    start = post(portal, "/auth/openid/connect/start", {"current": GOOD})
    assert start.status_code == 200, start.text
    portal.get(go(outside, start.json()["url"]))
    return portal.get("/auth/account").json()["service"]["waiting"]


def connect(portal, outside):
    password_login(portal)
    start = post(portal, "/auth/openid/connect/start", {"current": GOOD})
    assert start.status_code == 200, start.text
    back = portal.get(go(outside, start.json()["url"]))
    assert back.headers["location"] == "/#/settings/account"
    assert confirm(portal).status_code == 200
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
    for _ in range(auth.MAX_CEREMONIES_CLIENT + 1):  # and does not count as another way in
        assert post(portal, "/auth/openid/start").status_code == 404
    assert auth.ceremony_allowed(runtime.engine, "testclient")
    before = len(rows(runtime, audit_log))
    back = portal.get(openid_sign_in.CALLBACK_PATH + "?code=x&state=y")
    assert back.headers["location"].startswith("/login?service=off")
    assert len(rows(runtime, audit_log)) == before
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
    [row] = [r for r in rows(rt, auth_session) if r["openid_grant"]]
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
        {"auth_time": 4_000_000_000},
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
    # The answer to another request, from an older tab or a stranger's link: this one goes on.
    before = len(rows(rt, audit_log))
    for other in (url.replace("state=", "state=x"), openid_sign_in.CALLBACK_PATH):
        assert "service=expired" in portal.get(other).headers["location"]
    assert len(rows(rt, audit_log)) == before
    assert portal.get(url).headers["location"] == "/"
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
    outside.status, outside.token_error = 401, "invalid_client"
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
        outside.logout_token(jti=None),
        outside.logout_token(exp=1_000_000_000),
        outside.id_token(),
        "rubbish",
    ):
        assert tell(bad) == 400
    assert tell(outside.logout_token(sid="another")) == 200 and logged_in(portal)
    assert tell(outside.logout_token()) == 200 and not logged_in(portal)
    outside.sid = "sid-2"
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
    assert portal.get("/auth/account").json()["service"]["waiting"]["name"] == "Person A"
    assert rows(rt, auth_openid) == []  # not before the yes
    # Another session of the same account cannot say yes to it.
    other = TestClient(portal.app, base_url=BASE, follow_redirects=False)
    password_login(other)
    assert other.get("/auth/account").json()["service"]["waiting"] is None
    assert confirm(other).status_code == 400
    assert post(portal, "/auth/openid/connect/cancel").status_code == 200
    assert confirm(portal).status_code == 400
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
    "value",
    [
        "http://login.example.test",
        "login.example.test",
        "https://a:b@x.test",
        "https://",
        "https://a.test\\@b.test",
    ],
)
def test_the_service_needs_a_safe_address(value):
    with pytest.raises(ValueError):
        openid_client.clean_issuer(value)


@pytest.mark.parametrize(
    "elsewhere",
    [
        "https://evil.example/token",
        "https://login.example.test.evil.example/token",
        "https://login.example.test@evil.example/token",
        "https://evil.example\\@login.example.test/token",
        "https://login.example.test\\@evil.example/token",
        "https://login.example.test/token#part",
        "https://login.example.test/to ken",
        "https://login.example.test:444/token",
        "http://login.example.test/token",
        "//login.example.test/token",
        "https://login.example.test",
        None,
    ],
)
def test_only_an_address_on_the_very_same_origin(elsewhere):
    assert not openid_client.same_origin(elsewhere, "https://login.example.test/base")
    assert openid_client.same_origin(
        "https://login.example.test/token?a=1", "https://login.example.test/base"
    )


@pytest.mark.parametrize("elsewhere", ["https://evil.example/token", None])
def test_the_secret_goes_only_to_the_service_itself(outside, monkeypatch, elsewhere):
    provider = openid_client.Provider(outside.issuer, CLIENT, SECRET)
    monkeypatch.setattr(
        provider,
        "_read",
        lambda url: {"issuer": outside.issuer, "token_endpoint": elsewhere},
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


def test_the_command_line(tmp_path, monkeypatch):
    from vibesynergy.cli.main import app

    config = tmp_path / "config.toml"
    config.write_text(
        f'[user]\ntimezone = "Europe/Amsterdam"\n[server]\ncanonical_url = "{BASE}"\n'
    )
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    run = CliRunner().invoke
    secret = tmp_path / "secret"
    secret.write_text(SECRET + "\n")
    assert run(app, ["init", "--config", str(config)]).exit_code == 0
    assert (tmp_path / "data" / "db" / "vibesynergy.sqlite").exists()  # never this computer's own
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


# --- what ends while something is on its way ---------------------------------------------------


def between(monkeypatch, target, name, action):
    """Do ``action`` right before ``target.name`` runs, once."""
    real, left = getattr(target, name), [action]

    def wrapped(*args, **kwargs):
        if left:
            left.pop()()
        return real(*args, **kwargs)

    monkeypatch.setattr(target, name, wrapped)


def tell(rt, outside, **changes):
    """The service's own message that a sign-in ended, without a browser."""
    found = openid_sign_in.service(rt.settings)
    ended = found.provider.ended(outside.logout_token(**changes))
    return openid_sign_in.signed_out(rt.engine, rt.settings, found, ended)


ENDINGS = {
    "this sign-in": lambda rt, outside: tell(rt, outside),
    "all of the person": lambda rt, outside: tell(rt, outside, sid=None),
    "disconnected": lambda rt, outside: openid_sign_in.disconnect(
        rt.engine, rt.settings, auth.account(rt.engine)["id"]
    ),
    "switched off": lambda rt, outside: openid_sign_in.switch_off(rt.engine, rt.settings),
}


@pytest.mark.parametrize("ending", ENDINGS)
def test_a_sign_in_that_ended_on_its_way_gives_no_session(rt, portal, outside, monkeypatch, ending):
    connect(portal, outside)
    password_login(portal)
    [own] = [
        r["id"]
        for r in rows(rt, auth_session)
        if r["id"] == auth._hash(portal.cookies["vs_session"])
    ]
    between(monkeypatch, auth, "new_session", lambda: ENDINGS[ending](rt, outside))
    assert "/login?service=" in sign_in(portal, outside).headers["location"]
    assert not [r for r in rows(rt, auth_session) if r["openid_grant"]]
    assert own in [r["id"] for r in rows(rt, auth_session)]  # what the browser had stays


@pytest.mark.parametrize("ending", ENDINGS)
def test_a_sign_in_that_ended_during_the_second_step_gives_no_session(
    rt, portal, outside, monkeypatch, ending
):
    connect(portal, outside)
    auth._set_mfa(rt.engine, auth.account(rt.engine)["id"], totp=True)
    outside.acr = "example:link"
    sign_in(portal, outside)
    monkeypatch.setattr(auth, "check_second_factor", lambda *a: True)
    between(monkeypatch, auth, "complete_mfa", lambda: ENDINGS[ending](rt, outside))
    assert post(portal, "/auth/mfa", {"code": "123456"}).status_code >= 400
    assert not [r for r in rows(rt, auth_session) if r["openid_grant"]]
    assert portal.get("/api/dashboard").status_code == 401


def test_a_waiting_session_becomes_a_full_one_once(rt):
    pending = auth.new_session(rt.engine, auth.account(rt.engine)["id"], mfa_ok=False)
    full = auth.complete_mfa(rt.engine, pending)
    for spent in (pending, full):
        with pytest.raises(auth.AuthError):
            auth.complete_mfa(rt.engine, spent)
    assert auth.session(rt.engine, full).mfa_ok


@pytest.mark.parametrize("sid", [None, "sid-1"], ids=["everywhere", "same session there"])
def test_a_repeated_sign_out_leaves_a_later_sign_in(rt, portal, outside, sid):
    """Also when the service gives every sign-in from one session there the same ``sid``."""
    connect(portal, outside)
    sign_in(portal, outside)
    found = openid_sign_in.service(rt.settings)
    ended = found.provider.ended(outside.logout_token(sid=sid))
    assert openid_sign_in.signed_out(rt.engine, rt.settings, found, ended) == 1
    assert not logged_in(portal)
    assert sign_in(portal, outside).headers["location"] == "/"
    assert openid_sign_in.signed_out(rt.engine, rt.settings, found, ended) == 0
    assert logged_in(portal)
    # A new message counts, also from a part of the service whose clock is behind.
    behind = int(utc_now().timestamp()) - 30
    assert tell(rt, outside, sid=sid, jti="another", iat=behind) == 1
    assert not logged_in(portal)


def test_connected_again_lets_no_older_sign_in_through(rt, portal, outside):
    connect(portal, outside)
    old = go(outside, post(portal, "/auth/openid/start").json()["url"])
    cookies = dict(portal.cookies)
    account_id = auth.account(rt.engine)["id"]
    openid_sign_in.disconnect(rt.engine, rt.settings, account_id)
    portal.cookies.clear()
    connect(portal, outside)
    portal.cookies.set("vs_openid", cookies["vs_openid"], path="/auth/openid")
    assert "service=not_connected" in portal.get(old).headers["location"]
    assert not logged_in(portal)


def test_a_request_made_while_the_connection_goes_is_not_kept(rt, portal, outside, monkeypatch):
    password_login(portal)
    account_id = auth.account(rt.engine)["id"]
    between(
        monkeypatch,
        openid_client.Provider,
        "leave",
        lambda: openid_sign_in.disconnect(rt.engine, rt.settings, account_id),
    )
    assert post(portal, "/auth/openid/connect/start", {"current": GOOD}).status_code >= 400
    assert rows(rt, auth_openid_request) == []


def test_an_older_answer_leaves_the_cookie_of_a_newer_sign_in(rt, portal, outside):
    connect(portal, outside)
    url = go(outside, post(portal, "/auth/openid/start").json()["url"])
    assert "vs_openid=" not in portal.get(url).headers.get("set-cookie", "")


def test_a_yes_is_only_for_the_name_that_was_shown(rt, portal, outside):
    password_login(portal)
    first = ask_to_connect(portal, outside)
    outside.person = {"sub": "subject-b", "name": "Person B"}
    second = ask_to_connect(portal, outside)
    assert confirm(portal, first["id"]).status_code == 400
    assert rows(rt, auth_openid) == []
    assert second["name"] == "Person B" and confirm(portal, second["id"]).status_code == 200


def test_disconnecting_ends_every_request_to_connect(rt, portal, outside, monkeypatch):
    other = TestClient(portal.app, base_url=BASE, follow_redirects=False)
    for browser in (portal, other):
        password_login(browser)
    late = ask_to_connect(other, outside)
    on_its_way = go(
        outside, post(portal, "/auth/openid/connect/start", {"current": GOOD}).json()["url"]
    )
    account_id = auth.account(rt.engine)["id"]
    between(
        monkeypatch,
        openid_sign_in,
        "hold",
        lambda: openid_sign_in.disconnect(rt.engine, rt.settings, account_id),
    )
    assert "service=expired" in portal.get(on_its_way).headers["location"]
    assert confirm(other, late["id"]).status_code == 400
    assert rows(rt, auth_openid) == [] and rows(rt, auth_openid_request) == []


def test_a_new_renewal_token_survives_a_clean_up(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    between(monkeypatch, auth, "new_session", lambda: openid_sign_in.prune(rt.engine, rt.settings))
    sign_in(portal, outside)
    openid_sign_in.prune(rt.engine, rt.settings)
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    assert portal.get("/api/dashboard").status_code == 200 and outside.renewals == 1


# --- a service that is slow or loses its answer --------------------------------------------------


def test_a_renewal_token_is_never_sent_twice(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    sign_in(portal, outside)
    real, sent = openid_client.Provider._send, []

    def lost(self, url, form, line):
        answer = real(self, url, form, line)
        if form and form["grant_type"] == "refresh_token":
            sent.append(form["refresh_token"])
            raise openid_client.ServiceError("unknown", "answer")
        return answer

    monkeypatch.setattr(openid_client.Provider, "_send", lost)
    lapse(rt, openid_until=utc_now() + timedelta(minutes=5))
    assert portal.get("/api/dashboard").status_code == 200  # the last answer still counts
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    for _ in range(3):
        openid_sign_in._no_answer.clear()
        assert portal.get("/api/dashboard").status_code == 401
    assert len(sent) == 1 and outside.renewals == 1


def test_after_an_error_of_a_machine_in_between_the_token_counts_as_spent(rt, portal, outside):
    connect(portal, outside)
    sign_in(portal, outside)
    outside.status = 503
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    assert portal.get("/api/dashboard").status_code == 401
    outside.status = None
    openid_sign_in._no_answer.clear()
    assert portal.get("/api/dashboard").status_code == 401 and outside.renewals == 0


@pytest.mark.parametrize("ending", ENDINGS)
def test_a_clock_that_is_set_back_lets_nothing_through(rt, portal, outside, monkeypatch, ending):
    connect(portal, outside)
    back = go(outside, post(portal, "/auth/openid/start").json()["url"])
    with monkeypatch.context() as clock:
        clock.setattr(openid_sign_in, "utc_now", lambda: utc_now() - timedelta(minutes=5))
        ENDINGS[ending](rt, outside)
    portal.get(back)
    assert not logged_in(portal)


def test_a_sign_out_message_is_known_as_long_as_it_is_good(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    good = int((utc_now() + timedelta(days=3)).timestamp())
    found = openid_sign_in.service(rt.settings)
    ended = found.provider.ended(outside.logout_token(exp=good))
    assert openid_sign_in.signed_out(rt.engine, rt.settings, found, ended) == 0
    later = utc_now() + timedelta(days=2)
    monkeypatch.setattr(openid_sign_in, "utc_now", lambda: later)
    with rt.engine.begin() as conn:
        assert not openid_sign_in._mark(conn, openid_sign_in._ended_id(found, "jti", ended.id))
    with pytest.raises(openid_client.ServiceError):
        found.provider.ended(outside.logout_token(exp=good + 40 * 86400))


def test_only_who_has_a_renewal_gives_it_back(rt, portal, outside):
    connect(portal, outside)
    sign_in(portal, outside)
    session_id = openid_sign_in._hash(portal.cookies["vs_session"])
    first = openid_sign_in._claim(rt.engine, session_id)
    assert first and openid_sign_in._claim(rt.engine, session_id) is None
    lapse(rt, openid_asking=utc_now() - timedelta(seconds=1))  # it slept too long
    second = openid_sign_in._claim(rt.engine, session_id)
    assert second
    openid_sign_in._release(rt.engine, session_id, first)
    assert openid_sign_in._claimed(rt.engine, session_id)
    openid_sign_in._release(rt.engine, session_id, second)
    assert not openid_sign_in._claimed(rt.engine, session_id)


def test_after_no_answer_a_renewal_elsewhere_is_waited_for_too(rt, portal, outside):
    import threading
    import time

    connect(portal, outside)
    sign_in(portal, outside)
    session_id = openid_sign_in._hash(portal.cookies["vs_session"])
    openid_sign_in._no_answer[session_id] = time.monotonic()
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    lapse(rt, openid_asking=utc_now() + timedelta(minutes=1))
    answer = {"openid_asking": None, "openid_until": utc_now() + timedelta(hours=1)}
    later = threading.Timer(0.5, lapse, (rt,), answer)
    later.start()
    assert portal.get("/api/dashboard").status_code == 200
    later.join()
    assert outside.renewals == 0


@pytest.mark.parametrize(
    "status, error, kind",
    [
        (400, "invalid_grant", "ended"),
        (400, "invalid_request", "unavailable"),
        (401, "invalid_client", "unavailable"),
        (400, "invalid_client", "unknown"),
        (401, "invalid_request", "unknown"),
        (401, "invalid_grant", "unknown"),
        (503, "invalid_client", "unknown"),
        (400, {}, "unknown"),
        (401, ["invalid_client"], "unknown"),
        (400, None, "unknown"),
    ],
)
def test_what_a_refusal_says_about_the_token(monkeypatch, status, error, kind):
    provider = openid_client.Provider("http://127.0.0.1:9", CLIENT, SECRET)
    monkeypatch.setattr(provider, "address", lambda name: "http://127.0.0.1:9/token")
    monkeypatch.setattr(provider, "_ask", lambda url, form: (status, {"error": error}))
    with pytest.raises(openid_client.ServiceError) as caught:
        provider.renew("r")
    assert caught.value.kind == kind


def test_a_late_answer_does_not_replace_a_newer_one(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    sign_in(portal, outside)
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    newer = utc_now() + timedelta(minutes=55)
    # Its claim ran out right before the answer was written, and another one renewed it.
    between(
        monkeypatch,
        openid_sign_in,
        "_change",
        lambda: lapse(rt, openid_asking=None, openid_asker=None, openid_until=newer),
    )
    assert portal.get("/api/dashboard").status_code == 200
    with rt.engine.connect() as conn:
        kept = conn.execute(select(auth_session.c.openid_until)).scalars().all()
    assert newer in kept


def test_a_session_that_runs_out_while_claiming_waits(rt, portal, outside, monkeypatch):
    import threading

    connect(portal, outside)
    sign_in(portal, outside)
    lapse(rt, openid_until=utc_now() + timedelta(minutes=5))  # due, and it still counts
    lapse(rt, openid_asking=utc_now() + timedelta(minutes=1))
    answer = {"openid_asking": None, "openid_until": utc_now() + timedelta(hours=1)}
    later = threading.Timer(0.5, lapse, (rt,), answer)

    def runs_out():
        lapse(rt, openid_until=utc_now() - timedelta(seconds=1))
        later.start()

    between(monkeypatch, openid_sign_in, "_claim", runs_out)
    assert portal.get("/api/dashboard").status_code == 200
    later.join()


def test_the_secret_never_goes_through_a_proxy(outside, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    provider = openid_client.Provider(outside.issuer, CLIENT, SECRET)
    assert provider.address("token_endpoint").startswith(outside.issuer)


def test_the_next_address_is_tried(monkeypatch):
    import socket
    import socketserver
    import threading

    class Answer(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.recv(4096)
            self.request.sendall(b"HTTP/1.1 200 OK\r\ncontent-length: 2\r\n\r\n{}")

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Answer) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        good = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))
        unknown = (9999, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0))
        monkeypatch.setattr(openid_client.socket, "getaddrinfo", lambda *a, **k: [unknown, good])
        base = f"http://localhost:{port}"
        assert openid_client.Provider(base, CLIENT, SECRET)._ask(base + "/x") == (200, {})
        server.shutdown()


def test_a_name_that_is_not_found_in_time_holds_nothing(monkeypatch):
    import socket
    import threading
    import time

    go_on, looked = threading.Event(), []

    def silent(*args, **kwargs):
        looked.append(args)
        go_on.wait(20)
        raise socket.gaierror("no name")

    monkeypatch.setattr(openid_client.socket, "getaddrinfo", silent)
    monkeypatch.setattr(openid_client, "LONGEST", 0.3)
    provider = openid_client.Provider("https://sign-in.example", CLIENT, SECRET)
    try:
        for _ in range(openid_client.MOST_ASKING + 2):  # more than may ask at the same time
            started = time.monotonic()
            with pytest.raises(openid_client.ServiceError) as caught:
                provider._ask("https://sign-in.example/token", {"grant_type": "refresh_token"})
            assert caught.value.args != ("busy",) and time.monotonic() - started < 2
            assert caught.value.kind == "unavailable"  # never reached: the token is not spent
            time.sleep(0.1)
        assert len(looked) == 1
    finally:
        go_on.set()


def test_a_renewal_in_another_process_is_waited_for(rt, portal, outside):
    import threading

    connect(portal, outside)
    sign_in(portal, outside)
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    # The other process has it in hand, and its answer comes a moment later.
    lapse(rt, openid_asking=utc_now() + timedelta(minutes=1))
    answer = {"openid_asking": None, "openid_until": utc_now() + timedelta(hours=1)}
    later = threading.Timer(0.5, lapse, (rt,), answer)
    later.start()
    assert portal.get("/api/dashboard").status_code == 200
    later.join()
    assert outside.renewals == 0
    # One that stopped halfway holds nobody up for good.
    gone = utc_now() - timedelta(seconds=1)
    lapse(rt, openid_until=gone, openid_asking=gone)
    assert portal.get("/api/dashboard").status_code == 200 and outside.renewals == 1


def test_a_service_that_cannot_be_reached_took_nothing():
    provider = openid_client.Provider("http://127.0.0.1:9", CLIENT, SECRET)
    with pytest.raises(openid_client.ServiceError) as caught:
        provider._ask("http://127.0.0.1:9/token", {"grant_type": "refresh_token"})
    assert caught.value.kind == "unavailable"


def test_a_dripping_answer_ends_in_time(monkeypatch):
    import socketserver
    import threading
    import time

    stop = threading.Event()

    class Drip(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.recv(4096)
            self.request.sendall(b"HTTP/1.1 200 OK\r\nx-slow: ")  # never past the headers
            while not stop.wait(0.05):
                try:
                    self.request.sendall(b" ")
                except OSError:
                    return

    monkeypatch.setattr(openid_client, "LONGEST", 0.5)
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Drip) as server:
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        started = time.monotonic()
        with pytest.raises(openid_client.ServiceError) as caught:
            openid_client.Provider(base, CLIENT, SECRET)._ask(base + "/x")
        assert caught.value.kind == "unknown" and time.monotonic() - started < 3
        for _ in range(100):  # and its thread is free for the next question
            if "sign-in-service" not in [t.name for t in threading.enumerate()]:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("still asking")
        stop.set()
        server.shutdown()


def test_a_slow_service_does_not_hold_the_portal(rt, outside, monkeypatch):
    """More sign-out messages than the portal has threads, at a service that does not answer."""
    import threading
    import time

    import requests
    from browser_helpers import portal_server

    answer, asked = threading.Event(), threading.Event()

    def silent(self, kid, at_once, wrong=None):
        asked.set()
        answer.wait(20)
        raise openid_client.ServiceError("unavailable", "answer")

    monkeypatch.setattr(openid_client.Provider, "_key", silent)
    message = {"logout_token": outside.logout_token()}
    with portal_server(create_portal_app(rt)) as base:
        send = [
            threading.Thread(
                target=requests.post,
                args=(base + openid_sign_in.LOGOUT_PATH, message),
                kwargs={"timeout": 30},
            )
            for _ in range(60)
        ]
        for one in send:
            one.start()
        try:
            assert asked.wait(10)
            time.sleep(0.5)
            assert requests.get(base + "/auth/state", timeout=5).status_code == 200
        finally:
            answer.set()
            for one in send:
                one.join()


def test_other_ways_in_never_wait_for_the_service(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    sign_in(portal, outside)
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))

    def never(*args):
        raise AssertionError("asked the service")

    monkeypatch.setattr(openid_sign_in, "renew_if_due", never)
    assert not logged_in(portal)
    post(portal, "/auth/passkey/signin/start")
    post(portal, "/auth/link/use", {"token": "x"})
    password_login(portal)
    assert logged_in(portal) and post(portal, "/auth/logout").status_code == 200


def test_every_route_for_somebody_logged_in_renews(rt):
    """A route that asks for a session must be on the gate's list, or it stops after an hour."""
    import inspect

    from vibesynergy.portal import auth_api, auth_gate

    source = inspect.getsource(auth_api)
    for part in source.split("@router.")[1:]:
        path = part.split('"')[1]
        if "= me(request)" in part:
            assert path.startswith(auth_gate.LOGGED_IN), path


def test_the_migration_there_and_back(tmp_path):
    from sqlalchemy import inspect as look

    from vibesynergy.store import db

    engine = db.create_db_engine(tmp_path / "a.db")
    db.upgrade(engine)
    acc = auth.create_account(engine, EMAIL)
    own = auth.new_session(engine, acc["id"], mfa_ok=True)
    through = {"openid_grant": "g", "openid_sid": "s", "openid_asking": utc_now()}
    through["openid_asker"] = "a"
    until = {"openid_until": utc_now() + timedelta(hours=1)}
    outside = auth.new_session(engine, acc["id"], mfa_ok=True, openid={**through, **until})
    from alembic import command

    config = db._alembic_config()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0118")
    assert not [t for t in look(engine).get_table_names() if t.startswith("auth_openid")]
    db.upgrade(engine)
    assert auth.session(engine, own) and auth.session(engine, outside) is None


def rotate(outside):
    outside.key, outside.kid = Ed25519PrivateKey.generate(), "key-2"


@pytest.mark.parametrize(
    "new", [Ed25519PrivateKey.generate, lambda: ec.generate_private_key(ec.SECP256R1())]
)
def test_a_new_key_under_the_same_name_ends_nothing(rt, portal, outside, monkeypatch, new):
    connect(portal, outside)
    sign_in(portal, outside)
    outside.key = new()

    def tell():
        token = outside.logout_token()
        return portal.post(openid_sign_in.LOGOUT_PATH, data={"logout_token": token}).status_code

    assert tell() == 503 and logged_in(portal)
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    assert portal.get("/api/dashboard").status_code == 200 and outside.renewals == 1
    assert tell() == 200 and not logged_in(portal)
    # Signed with a key the service never had: refused once its list is looked at again.
    monkeypatch.setattr(openid_client, "KEY_AGAIN", 0.0)
    listed, outside.key = outside.key, Ed25519PrivateKey.generate()
    made_up, outside.key = outside.logout_token(), listed
    sent = portal.post(openid_sign_in.LOGOUT_PATH, data={"logout_token": made_up})
    assert sent.status_code == 400


def test_a_new_key_of_the_service_ends_nothing(rt, portal, outside, monkeypatch):
    connect(portal, outside)
    sign_in(portal, outside)

    def tell():
        token = outside.logout_token()
        return portal.post(openid_sign_in.LOGOUT_PATH, data={"logout_token": token}).status_code

    # A message anybody can send waits its turn to look a key up: ask again later.
    rotate(outside)
    assert tell() == 503 and logged_in(portal)
    # What the service itself just gave is looked up now.
    lapse(rt, openid_until=utc_now() - timedelta(minutes=5))
    assert portal.get("/api/dashboard").status_code == 200 and outside.renewals == 1
    assert tell() == 200 and not logged_in(portal)
    outside.kid = "key-3"  # not even in what it lists now
    monkeypatch.setattr(openid_client, "KEY_AGAIN", 0.0)
    outside.key = Ed25519PrivateKey.generate()
    listed = outside.logout_token()
    outside.kid = "key-4"
    refused = portal.post(openid_sign_in.LOGOUT_PATH, data={"logout_token": listed})
    assert refused.status_code == 400


@pytest.mark.parametrize("path", ["/api/dashboard", "/auth/account"])
def test_a_session_in_use_does_not_go_idle(rt, portal, outside, path):
    connect(portal, outside)
    sign_in(portal, outside)

    def seen():
        [row] = [r for r in rows(rt, auth_session) if r["openid_grant"]]
        return row["last_seen"]

    for _ in range(3):  # each visit after the service's own time ran out
        earlier = seen() - auth.SESSION_IDLE / 2 - timedelta(hours=1)
        lapse(rt, last_seen=earlier, openid_until=utc_now() - timedelta(minutes=5))
        assert portal.get(path).status_code == 200
        assert utc_now() - seen() < timedelta(minutes=5)


def test_a_certificate_that_is_not_trusted_took_nothing(tmp_path):
    """The question goes out only once the certificate is good, so its token is still unspent."""
    import datetime
    import ipaddress
    import socket
    import ssl
    import threading

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "service-a")])
    now = datetime.datetime.now(datetime.UTC)
    address = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))])
    made = x509.CertificateBuilder().subject_name(name).issuer_name(name)
    made = made.public_key(key.public_key()).serial_number(1).add_extension(address, False)
    made = made.not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
    pem = tmp_path / "own.pem"
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    signed = made.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
    pem.write_bytes(private + signed)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    heard: list[bytes] = []

    def serve(listener):
        with contextlib.suppress(OSError):
            line, _ = listener.accept()
            with line, context.wrap_socket(line, server_side=True) as safe:
                heard.append(safe.recv(4096))

    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=serve, args=(listener,), daemon=True)
        thread.start()
        base = f"https://127.0.0.1:{listener.getsockname()[1]}"
        with pytest.raises(openid_client.ServiceError) as caught:
            openid_client.Provider(base, CLIENT, SECRET)._ask(base + "/token", {"a": "b"})
        thread.join(5)
    assert caught.value.kind == "unavailable" and not any(heard)
