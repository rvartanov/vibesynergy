"""#677: the portal says whether a 401 is a revoked session (drafts go) or just an ended
one (an expired session keeps its row; the same athlete signing in again keeps drafts), and
/api/meta names the signed-in athlete as an opaque id."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth
from vibesynergy.store.schema import auth_session

pytestmark = pytest.mark.auth

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"
ORIGIN = "http://localhost"
WRITE = {"x-vibesynergy": "portal", "origin": ORIGIN}


@pytest.fixture
def portal(runtime):
    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    client = TestClient(create_portal_app(runtime), base_url=ORIGIN)
    client.account_id = acc["id"]
    return client


def _login(portal) -> None:
    reply = portal.post("/auth/login", json={"email": EMAIL, "password": GOOD}, headers=WRITE)
    assert reply.json() == {"next": "done"}


def test_meta_names_the_athlete(portal):
    _login(portal)
    assert portal.get("/api/meta").json()["data"]["athlete"] == str(portal.account_id)


def test_a_revoked_session_is_marked_and_an_expired_one_is_not(runtime, portal):
    _login(portal)
    with runtime.engine.begin() as conn:
        conn.execute(update(auth_session).values(expires_at=utc_now() - timedelta(minutes=1)))
    expired = portal.get("/api/meta")
    assert expired.status_code == 401 and "code" not in expired.json()

    _login(portal)
    auth.end_all_sessions(runtime.engine, portal.account_id)
    revoked = portal.get("/api/meta")
    assert revoked.status_code == 401 and revoked.json()["code"] == "session_revoked"
    # No cookie at all: nothing was revoked.
    assert "code" not in TestClient(portal.app, base_url=ORIGIN).get("/api/meta").json()


def test_cleaning_up_does_not_turn_an_expired_session_into_a_revoked_one(runtime, portal):
    _login(portal)
    with runtime.engine.begin() as conn:
        conn.execute(update(auth_session).values(expires_at=utc_now() - timedelta(days=1)))
    auth.clean(runtime.engine)
    expired = portal.get("/api/meta")
    assert expired.status_code == 401 and "code" not in expired.json()
    auth.clean(runtime.engine, utc_now() + auth.SESSION_KEPT)
    assert portal.get("/api/meta").json()["code"] == "session_revoked"
