"""Girths and skinfolds typed in by hand (#955); made-up values only."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import body_sizes, manual_entries, public_health
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import daily_unified

HOST = "server.example.test"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{HOST}:8447"}
WAIST = "body.girth.waist"
THIGH = "body.girth.thigh"
TRICEPS = "body.skinfold.triceps"
ABDOMINAL = "body.skinfold.abdominal"


@pytest.fixture
def portal(runtime):
    settings = replace(runtime.settings, server={"public_url": f"https://{HOST}"})
    rt = Runtime.open(settings)
    client = TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447")
    yield rt, client, today_in(settings.timezone)
    rt.close()


def _save(client, values, path="sizes", **body):
    return client.post(f"/api/manual/{path}", json={"values": values, **body}, headers=WRITE)


def _daily(rt, metric):
    with rt.engine.connect() as conn:
        return {
            str(r.date): r.value
            for r in conn.execute(select(daily_unified).where(daily_unified.c.metric == metric))
        }


def _sizes(client):
    return client.get("/api/body").json()["data"]["sizes"]


def test_only_what_was_measured_is_stored_and_shown(portal) -> None:
    rt, client, today = portal
    old = today - timedelta(days=30)
    _save(client, {WAIST: "85,0", THIGH: 56}, date=str(old))
    new = _save(client, {WAIST: 84, THIGH: "", TRICEPS: None}).json()["data"]
    assert new["values"] == {WAIST: 84}
    assert _daily(rt, WAIST) == {str(old): 85, str(today): 84}
    assert _daily(rt, THIGH) == {str(old): 56}
    places = {p["metric"]: p for p in _sizes(client)["latest"]["places"]}
    assert (places[WAIST]["change"], places[WAIST]["since"]) == (-1, str(old))
    assert places[THIGH]["value"] == 56 and places[THIGH]["change"] is None


def test_a_sum_is_only_compared_with_the_same_places(portal) -> None:
    _, client, today = portal
    days = [str(today - timedelta(days=n)) for n in (60, 30, 0)]
    _save(client, {TRICEPS: 9, ABDOMINAL: 13}, date=days[0])
    _save(client, {TRICEPS: 8}, date=days[1])
    _save(client, {TRICEPS: 8, ABDOMINAL: 12}, date=days[2])
    total = _sizes(client)["latest"]["skinfold_sum"]
    assert (total["value"], total["change"], total["since"]) == (20, -2, days[0])
    assert total["places"] == [TRICEPS, ABDOMINAL]


def test_change_and_delete_can_be_taken_back(portal) -> None:
    rt, client, today = portal
    first = _save(client, {WAIST: 84, THIGH: 56}, time="08:15").json()["data"]
    yesterday = str(today - timedelta(days=1))
    changed = _save(client, {WAIST: 83}, id=first["id"], date=yesterday).json()["data"]
    assert _daily(rt, WAIST) == {yesterday: 83} and _daily(rt, THIGH) == {}
    client.post("/api/manual/sizes", json=changed["before"], headers=WRITE)
    assert _daily(rt, WAIST) == {str(today): 84} and _daily(rt, THIGH) == {str(today): 56}
    assert _sizes(client)["entries"][0]["time"] == "08:15"

    gone = client.post("/api/manual/sizes/remove", json={"id": first["id"]}, headers=WRITE)
    assert gone.json()["data"]["before"]["values"] == {WAIST: 84, THIGH: 56}
    assert _sizes(client)["entries"] == [] and _daily(rt, WAIST) == {}


def test_correcting_the_first_of_a_day_does_not_make_it_the_last(portal) -> None:
    rt, client, today = portal
    first = _save(client, {WAIST: 84}).json()["data"]
    _save(client, {WAIST: 85})
    _save(client, {WAIST: 83}, id=first["id"])
    assert _daily(rt, WAIST) == {str(today): 85}
    gone = client.post("/api/manual/sizes/remove", json={"id": first["id"]}, headers=WRITE)
    before = {k: v for k, v in gone.json()["data"]["before"].items() if k != "id"}
    client.post("/api/manual/sizes", json=before, headers=WRITE)
    assert [e["values"][WAIST] for e in _sizes(client)["entries"]] == [83, 85]
    assert _daily(rt, WAIST) == {str(today): 85}


def test_two_changes_at_once_leave_no_value_behind(portal, monkeypatch) -> None:
    rt, client, today = portal
    ident = _save(client, {WAIST: 84}, date=str(today)).json()["data"]["id"]
    put, waiting = rt.raw.put, [{THIGH: 55}, None]

    def meanwhile(**kwargs):
        if waiting:
            values = waiting.pop(0)
            if values:
                body_sizes.save(rt, day=str(today), clock=None, values=values, entry_id=ident)
        return put(**kwargs)

    monkeypatch.setattr(rt.raw, "put", meanwhile)
    body_sizes.save(rt, day=str(today), clock=None, values={WAIST: 83}, entry_id=ident)
    assert _daily(rt, WAIST) == {str(today): 83}
    assert _daily(rt, THIGH) == {}

    def deleted(**kwargs):
        manual_entries.remove(rt, ident)
        return put(**kwargs)

    monkeypatch.setattr(rt.raw, "put", deleted)
    with pytest.raises(ValueError, match="not there any more"):
        body_sizes.save(rt, day=str(today), clock=None, values={WAIST: 82}, entry_id=ident)
    assert _daily(rt, WAIST) == {}


def test_the_change_is_between_the_numbers_shown(portal) -> None:
    _, client, today = portal
    _save(client, {WAIST: 84.24}, date=str(today - timedelta(days=9)))
    _save(client, {WAIST: 84.2})
    change = _sizes(client)["latest"]["places"][0]["change"]
    assert str(change) == "0.0"


def test_a_change_of_one_entry_leaves_the_others(portal) -> None:
    rt, client, today = portal
    morning = _save(client, {WAIST: 84}, time="08:00").json()["data"]
    _save(client, {WAIST: 85}, time="20:00")
    _save(client, {WAIST: 83}, id=morning["id"], time="08:00")
    assert _daily(rt, WAIST) == {str(today): 85}
    assert [e["values"][WAIST] for e in _sizes(client)["entries"]] == [83, 85]


@pytest.mark.parametrize(
    "body",
    [
        {"values": {}},
        {"values": {WAIST: " "}},
        {"values": {WAIST: 840}},
        {"values": {TRICEPS: "much"}},
        {"values": {WAIST: "nan"}},
        {"values": {"body.weight": 80}},
        {"values": {WAIST: 84}, "date": "2999-01-01"},
        {"values": {WAIST: 84}, "date": "0001-01-01"},
        {"values": {WAIST: 84}, "added": "0001-01-01T00:00:00+14:00"},
        {"values": {WAIST: 84}, "id": "manual-none"},
    ],
)
def test_refused(portal, body) -> None:
    _, client, _ = portal
    assert client.post("/api/manual/sizes", json=body, headers=WRITE).status_code == 400
    assert _sizes(client)["entries"] == []


def test_a_weigh_in_is_not_a_size_entry(portal) -> None:
    rt, client, _ = portal
    weight = client.post("/api/manual/weight", json={"kg": 80}, headers=WRITE).json()["data"]
    for path, body in (("sizes/remove", {}), ("sizes", {"values": {WAIST: 84}})):
        reply = client.post(f"/api/manual/{path}", json={"id": weight["id"], **body}, headers=WRITE)
        assert reply.status_code == 400
    assert _daily(rt, "body.weight")


def test_every_place_is_in_the_catalogue() -> None:
    from vibesynergy.query.catalog import KNOWN

    assert {m: KNOWN[m].unit for m in body_sizes.SITES} == {
        m: body_sizes.unit(m) for m in body_sizes.SITES
    }


@pytest.mark.parametrize(
    "text",
    [
        "Taille 2 cm kleiner, sterk gelopen.",
        "Je heupomtrek daalt.",
        "Lower skinfolds and a fast finish.",
        "Your waist is smaller.",
        "Thigh circumference up, strong ride.",
        "Je middelomtrek is gedaald.",
        "Vetplooien dunner.",
        "Omtrek bovenbeen +1 cm.",
        "Je bovenbeen is 1 cm dikker.",
        "Je heupen zijn smaller.",
        "Hip measurement down 2 cm.",
        "Abdominal circumference smaller.",
        "Lost 2 cm off the thighs.",
        "Je omtrek neemt af.",
        "Waist 84 cm, good legs.",
        "Waist down 2 cm.",
        "Your waist has shrunk.",
        "Je taille is nu 84 cm.",
        "Thigh 56 cm.",
        "Heup: 98 cm.",
        "Waist -2 cm",
        "Omtrek 84 cm.",
        "2 cm off your waist.",
        "Je taille neemt af.",
        "Waist-to-hip ratio improved.",
    ],
)
def test_sizes_stay_out_of_public_text(text) -> None:
    assert public_health.found(text)


@pytest.mark.parametrize(
    "text",
    [
        "Rustige duurloop in de omtrek van het dorp.",
        "Core: waist rotations 2 x 10",
        "Run with waist pack",
        "Band around the waist: resisted sprints",
        "Rope around waist, sled pull 4 x 20 m",
        "Hands on your waist, 10 squats",
        "Waist circles 2 x 10",
        "Legs felt good on a smaller gear",
        "Arms relaxed, take smaller steps",
        "Lower the bar to 2 cm from the chest",
        "Elastiek om je middel, 4 x 20 m",
        "Elastiek om je taille, zijwaarts stappen",
        "Keep your waist still and turn the shoulders",
        "Waist bag run",
        "Tighten the girth before the ride",
        "Arm maat 12, been maat 3",
    ],
)
def test_ordinary_words_stay_allowed(text) -> None:
    assert not public_health.found(text)


def test_the_pages_behind_a_share_link_leave_them_out(portal) -> None:
    """A link shows weight and blood pressure; it was never made for girths."""
    rt, client, _ = portal
    _save(client, {WAIST: 84.37})
    app = create_portal_app(rt)

    async def behind_a_link(scope, receive, send):
        await app(dict(scope, vibesynergy_share=object()), receive, send)

    shared = TestClient(behind_a_link, base_url=f"https://{HOST}:8447")
    assert "84.37" in client.get("/api/day").text
    for page in ("body", "today", "day"):
        reply = shared.get(f"/api/{page}")
        assert reply.status_code == 200 and "84.37" not in reply.text, page
