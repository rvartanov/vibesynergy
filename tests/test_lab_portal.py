"""Health → Lab results in the portal (#219): the page's API, and that no share link sees it.
Synthetic values only."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from fastapi.testclient import TestClient

from vibesynergy.api.app import create_app
from vibesynergy.portal import share
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import lab_results
from vibesynergy.runtime import Runtime

PUBLIC = "server.example.test"
WRITE = {"x-vibesynergy": "portal"}
ENTRY = {"date": "2026-09-01", "test": "ferritin", "value": 21.5, "unit": "µg/L"}


def test_add_change_delete_and_undo(runtime) -> None:
    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1")
    reply = client.post(
        "/api/lab-results",
        json={**ENTRY, "ref_low": 30, "ref_high": 400, "note": "synthetic"},
        headers=WRITE,
    )
    assert reply.status_code == 200, reply.text
    saved = reply.json()["data"]
    assert saved["outside"] == "low"
    # An empty bound or note in the form clears it.
    changed = client.post(
        f"/api/lab-results/{saved['id']}",
        json={**ENTRY, "value": 40, "ref_low": 30, "ref_high": None, "note": None},
        headers=WRITE,
    ).json()["data"]
    assert (changed["value"], changed["ref_high"], changed["note"]) == (40, None, None)
    listed = client.get("/api/lab-results").json()["data"]
    assert [r["id"] for r in listed["results"]] == [saved["id"]]
    assert {"test": "ferritin", "name": "Ferritin", "unit": "µg/L"} in listed["tests"]
    base = f"/api/lab-results/{saved['id']}"
    assert client.post(f"{base}/delete", json={}, headers=WRITE).status_code == 200
    assert client.get("/api/lab-results").json()["data"]["results"] == []
    assert client.post(f"{base}/undo", json={}, headers=WRITE).status_code == 200
    assert len(client.get("/api/lab-results").json()["data"]["results"]) == 1
    assert client.post("/api/lab-results", json=ENTRY).status_code == 403  # no header


def test_results_from_a_file_are_stored_together_and_taken_back(runtime) -> None:
    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1")

    def send(path: str, body: dict) -> dict:
        reply = client.post(f"/api/lab-results/{path}", json=body, headers=WRITE)
        assert reply.status_code == 200, reply.text
        return reply.json()["data"]

    def listed() -> list[str]:
        return [r["id"] for r in client.get("/api/lab-results").json()["data"]["results"]]

    other = {"date": "2026-09-01", "test": "Synthetic marker", "value": 1.5, "unit": "mmol/L"}
    # One that is refused stores none of them.
    refused = {**other, "date": "2999-01-01"}
    reply = client.post(
        "/api/lab-results/import", json={"results": [ENTRY, refused]}, headers=WRITE
    )
    assert reply.status_code == 400
    assert listed() == []
    first = send("import", {"results": [ENTRY]})["results"][0]
    saved = send("import", {"results": [ENTRY, other, {**other, "value": 2}]})["results"]
    assert [bool(r.get("already_stored")) for r in saved] == [True, False, False]
    # The same result with the unit written another way is there already.
    again = send("import", {"results": [{**ENTRY, "unit": "ug/l"}]})["results"][0]
    assert (again["id"], again["already_stored"]) == (first["id"], True)
    # Undo takes back what this import added; a result changed since stays.
    mine = [r["id"] for r in saved[1:]]
    send(mine[1], {**other, "value": 3})
    assert send("import/undo", {"ids": mine})["deleted"] == mine[:1]
    assert set(listed()) == {first["id"], mine[1]}
    assert client.post("/api/lab-results/import", json={"results": [ENTRY]}).status_code == 403


def test_no_share_link_sees_the_lab_results(runtime) -> None:
    settings = replace(runtime.settings, server={"public_url": f"https://{PUBLIC}"})
    rt = Runtime.open(settings)
    try:
        lab_results.add(
            rt.engine,
            day=date(2026, 9, 1),
            test="ferritin",
            value=21.5,
            author="portal",
            today=date(2026, 9, 2),
        )
        code, _ = share.create(rt.engine, "Synthetic reader", [share.ALL], can_write=True)
        client = TestClient(create_app(rt, with_mcp=False), base_url=f"https://{PUBLIC}")
        base = f"/vibesynergy/share/{code}/api"
        assert "lab" not in client.get(f"{base}/meta").json()["data"]["share"]["pages"]
        assert client.get(f"{base}/lab-results").status_code == 403
        headers = {**WRITE, "origin": f"https://{PUBLIC}"}
        for path in ("lab-results", "lab-results/x", "lab-results/x/delete", "lab-results/import"):
            assert client.post(f"{base}/{path}", json=ENTRY, headers=headers).status_code == 403
        assert not [
            route
            for page in share.PAGES.values()
            for routes in page.values()
            for route in routes
            if "lab" in route
        ]
    finally:
        rt.close()
