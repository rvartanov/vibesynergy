"""vibesynergy_linked_services (#625): what is linked, what this connection may do, no secrets."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import anyio
import pytest
from mcp import Client

from vibesynergy.core.config import load_settings
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import linked_services
from vibesynergy.runtime import Runtime
from vibesynergy.sources.intervals_icu import credentials
from vibesynergy.sources.strava.client import merge_budget
from vibesynergy.store.schema import dataset_state

APP = "oa-test"
SECRET = "planted-secret-value"
ACCOUNT = "i99999"
READ = frozenset({"read"})
WRITES = READ | {"plan.write", "publish", "sync"}


@pytest.fixture
def rt(env):
    env.write_text(
        env.read_text()
        + '\n[server]\npublic_url = "https://vs.example.test"\n'
        + "".join(f"[sources.{s}]\nenabled = true\n" for s in ("garmin", "strava", "intervals_icu"))
    )
    runtime = Runtime.open(load_settings())
    runtime.migrate()
    yield runtime
    runtime.close()


def link(rt, *sources: str) -> None:
    for source in sources:
        if source == "intervals_icu":
            credentials.save(rt.settings.secrets_dir, SECRET, ACCOUNT)
            continue
        store = SecretStore(rt.settings.secrets_dir, source)
        store.set("tokens", {"access_token": SECRET})
        store.set("account", {"name": ACCOUNT})


def ask(rt, scopes=None) -> dict:
    async def go():
        tokens = set_connection(APP, scopes=scopes) if scopes is not None else None
        try:
            async with Client(build_server(rt)) as client:
                return await client.call_tool("vibesynergy_linked_services", {})
        finally:
            if tokens is not None:
                reset_connection(tokens)

    result = anyio.run(go)
    assert not result.is_error, result.content[0].text
    return result.structured_content or json.loads(result.content[0].text)


def by_id(answer: dict) -> dict[str, dict]:
    return {row["service"]: row for row in answer["data"]["services"]}


def fail(rt, source: str, error: str) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            dataset_state.insert().values(
                source=source, dataset="activities", last_attempt_at=utc_now(), last_error=error
            )
        )


def test_says_which_services_are_linked(rt) -> None:
    link(rt, "garmin", "intervals_icu")
    found = by_id(ask(rt))
    assert {k: (v["linked"], v["status"]) for k, v in found.items()} == {
        "garmin": (True, "ok"),
        "intervals_icu": (True, "ok"),
        "strava": (False, "not_linked"),
    }


def test_a_source_that_is_switched_off_is_not_linked(runtime) -> None:
    link(runtime, "strava")
    assert by_id(ask(runtime))["strava"]["status"] == "not_linked"


def test_a_failed_login_asks_for_a_new_sign_in(rt) -> None:
    link(rt, "garmin", "strava")
    fail(rt, "garmin", f"GarminAuthError: refused for {SECRET}")
    fail(rt, "strava", "ConnectionError: try later")
    found = by_id(ask(rt))
    assert found["garmin"]["status"] == "sign_in_needed"
    assert found["strava"]["status"] == "ok"  # not a login problem


def test_a_used_up_budget_is_a_pause_with_its_end(rt) -> None:
    link(rt, "strava")
    until = datetime.now(UTC) + timedelta(minutes=10)
    SecretStore(rt.settings.secrets_dir, "strava").set(
        "request_budget", merge_budget(None, until, "daily", soft=False)
    )
    row = by_id(ask(rt))["strava"]
    assert (row["status"], row["retry_at"]) == ("paused", until.isoformat())


def test_nothing_private_is_in_the_answer(rt) -> None:
    link(rt, "garmin", "strava", "intervals_icu")
    fail(rt, "garmin", f"GarminAuthError: {SECRET} {ACCOUNT} https://vs.example.test")
    text = json.dumps(ask(rt, READ)["data"])
    for private in (SECRET, ACCOUNT, "vs.example.test"):
        assert private not in text


@pytest.mark.parametrize("role", roles.ROLES)
@pytest.mark.parametrize("scopes", [READ, WRITES])
def test_here_matches_the_scopes_and_the_role(rt, role, scopes) -> None:
    roles.set_role(rt.engine, APP, role)
    server_scopes = build_server(rt).vibesynergy_tool_scopes  # type: ignore[attr-defined]
    for row in by_id(ask(rt, scopes)).values():
        for item in row["here"]:
            policy = roles.WRITE_POLICY.get(item["tool"])
            scope_ok = server_scopes[item["tool"]] in scopes
            role_ok = role != roles.ADVISORY or policy not in (roles.TRUSTED, roles.APPROVAL)
            assert item["allowed"] is (scope_ok and role_ok), item
            assert ("missing" in item) is not item["allowed"]
            approval = item["allowed"] and role == roles.PRIMARY and policy == roles.APPROVAL
            assert (item.get("needs") == "approval_id") is approval


def test_every_listed_tool_exists_and_every_service_has_its_own_door(rt) -> None:
    known = set(build_server(rt).vibesynergy_tool_scopes)  # type: ignore[attr-defined]
    for service in linked_services.SERVICES:
        assert set(service.tools) <= known
        assert service.elsewhere["url"].startswith("https://")
        assert service.not_supported and all(i["why"] for i in service.not_supported)
