"""What the portal refuses is said in the reader's language: a plain refusal
(``ValueError("…")``) is a key of the Dutch catalogue, which the page looks up (``js/api.js``),
and one with a number or a name in it is an ``i18n.Refusal`` with {placeholders}, which the
server writes. The modules below hold what the screens can run into."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vibesynergy.core.timeutil import today_in
from vibesynergy.i18n import ENGLISH, Refusal, dutch_catalogue, translator
from vibesynergy.portal.app import create_portal_app

SRC = Path(__file__).parents[1] / "src" / "vibesynergy"

MODULES = [
    "history.py",
    "uploads.py",
    "portal/api.py",
    "portal/start_api.py",
    "portal/thresholds_api.py",
    "portal/settings_api.py",
    "portal/routes/core.py",
    "portal/routes/data.py",
    "portal/routes/health.py",
    "portal/routes/lab.py",
    "portal/routes/routes.py",
    "portal/routes/views.py",
    "portal/routes/workouts.py",
    "query/about.py",
    "query/best_source.py",
    "query/body_sizes.py",
    "query/calendar_items.py",
    "query/change_entry.py",
    "query/equipment_plan.py",
    "query/gear_map.py",
    "query/journal.py",
    "query/lab_results.py",
    "query/limits.py",
    "query/manual_entries.py",
    "query/routes.py",
    "query/schedule.py",
    "query/thresholds.py",
    "query/workout_gear.py",
    "query/workout_texts.py",
    "query/workouts.py",
]

# Only a program can send these: a page offers the choices, sends the right kind of value and
# takes an id from what it shows. The start of the text, as written in the code.
NOT_FROM_A_PAGE = (
    "no active link",
    "no complaint {",
    "no coach-memory item",
    "no history fill",
    "no injury {",
    "no lab result",
    "no limit {",
    "no note {",
    "no open injury at",
    "no place {",
    "no planned session",
    "no text version",
    "text version {version} belongs",
    "lab result {result_id",
    "coach-memory item {item_id",
    "a gear ref is required",
    "ref is ",
    "an activity is needed",
    "author is required",
    "unknown ",
    "subject must",
    "kind must",
    "status must",
    "field must",
    "source must",
    "sport must be one of",
    "sport is one of",
    "action must be",
    "action is change",
    "kind is note",
    "clear takes",
    "{name} must be",
    "{k} must be",
    "{metric} is not a threshold",
    "{field} must be text",
    "{sid} has no dataset",
    "{request.source} has no dataset",
    "{source} datasets to fill",
    "{path.name} is not a Garmin",
    "reading",
    "items: a list",
    "Give items or pool_m",
    "available takes no dates",
    "A period needs items",
    "choices maps",
    "a Garmin gear uuid",
    "the pattern is an object",
    "pain_night is",
    "give injury_id",
    "nothing to change: give pain",
    "give at least one of",
    "give latitude and longitude",
    "days are weekdays",
    "week must be a date",
    "lag must be",
    "not a moment to put",
    "[server] must",
    "Share links use",
    "Only Garmin and Strava can",
    "Unknown photo and video right",
    "the sync writes",
    "only the name and the public",
    "an automatic name comes",
)


def _raised(path: Path) -> list[tuple[int, str, str]]:
    """(line, "plain" or "refusal" or "built", text) of every refusal a module writes."""
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args):
            continue
        if node.func.id not in ("ValueError", "Refusal"):
            continue
        given = node.args[0]
        for text in [given.body, given.orelse] if isinstance(given, ast.IfExp) else [given]:
            if isinstance(text, ast.Constant):
                kind = "refusal" if node.func.id == "Refusal" else "plain"
                found.append((node.lineno, kind, str(text.value)))
            elif isinstance(text, ast.JoinedStr):
                found.append((node.lineno, "built", ast.unparse(text)[2:-1]))
    return found


def test_every_refusal_a_page_can_get_has_a_dutch_text() -> None:
    dutch = dutch_catalogue()
    missing, used = [], set()
    for name in MODULES:
        for line, kind, text in _raised(SRC / name):
            exempt = next((start for start in NOT_FROM_A_PAGE if text.startswith(start)), None)
            if exempt:
                used.add(exempt)
            elif kind == "built":
                missing.append(f"{name}:{line}: use i18n.Refusal with placeholders: {text}")
            elif text not in dutch:
                missing.append(f"{name}:{line}: add to static/i18n/nl/: {text}")
    assert not missing, "\n".join(missing)
    assert used == set(NOT_FROM_A_PAGE), sorted(set(NOT_FROM_A_PAGE) - used)


def test_a_refusal_keeps_its_placeholders_in_dutch() -> None:
    dutch = dutch_catalogue()
    for name in MODULES:
        for _line, kind, text in _raised(SRC / name):
            names = set(re.findall(r"\{(\w+)\}", text))
            if kind == "refusal" and text in dutch:
                assert set(re.findall(r"\{(\w+)\}", dutch[text])) == names, text


def test_a_refusal_is_written_in_a_language_with_its_field_name() -> None:
    refused = Refusal(
        "{name}: give a number from {low} to {high}.", name=ENGLISH("Weight"), low=20, high=400
    )
    assert str(refused) == "Weight: give a number from 20 to 400."
    assert refused.say(translator("nl")) == "Gewicht: vul een getal in van 20 tot en met 400."


@pytest.mark.parametrize(
    ("path", "sent", "dutch", "field"),
    [
        ("manual/weight", {"kg": 900}, "Gewicht: vul een getal in van 20 tot en met 400 kg.", "kg"),
        (
            "manual/blood-pressure",
            {"systolic": 80, "diastolic": 120},
            "De bovendruk moet hoger zijn dan de onderdruk.",
            "systolic",
        ),
        (
            "manual/sizes",
            {"values": {"body.girth.waist": 900}},
            "Taille: vul een getal in van 5 tot en met 300 cm.",
            "body.girth.waist",
        ),
        (
            "thresholds/set",
            {"sport": "bike", "metric": "lthr", "value": 20, "method": "field"},
            "Drempelhartslag (LTHR): vul een waarde in van 80 tot en met 220 bpm.",
            None,
        ),
        (
            "thresholds/set",
            {"sport": "run", "metric": "threshold_pace", "value": 20, "method": "field"},
            "Drempeltempo: vul een waarde in van 2:00 tot en met 15:00 min/km.",
            None,
        ),
        (
            "gear-own",
            {"name": "x" * 150, "kind": "other"},
            "Geef het materiaal een naam van hoogstens 80 tekens.",
            None,
        ),
    ],
)
def test_the_portal_refuses_in_the_language_of_the_page(runtime, path, sent, dutch, field) -> None:
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal", "origin": "http://localhost", "accept-language": "nl"}
    reply = client.post(f"/api/{path}", json=sent, headers=headers)
    body = reply.json()
    assert reply.status_code == 400
    assert body["error"] == dutch
    assert body.get("values", {}).get("field") == field


def test_a_day_in_the_future_names_the_date_field(runtime) -> None:
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal", "origin": "http://localhost", "accept-language": "nl"}
    day = today_in(runtime.settings.timezone).replace(year=2999).isoformat()
    body = client.post("/api/manual/weight", json={"kg": 80, "date": day}, headers=headers).json()
    assert body == {"error": "Deze datum ligt in de toekomst.", "values": {"field": "date"}}


def test_the_limits_are_in_the_units_you_fill_in(runtime) -> None:
    from vibesynergy.portal import prefs
    from vibesynergy.query import manual_entries, thresholds

    prefs.save(runtime.settings.data_dir, {"localisation": {"region": "us", "custom": {}}})
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal", "origin": "http://localhost"}

    def refused(path: str, sent: dict) -> str:
        reply = client.post(f"/api/{path}", json=sent, headers=headers)
        assert reply.status_code == 400
        return reply.json()["error"]

    assert refused("manual/weight", {"kg": 18.14}) == (
        "Weight: give a number from 44.1 to 881.8 lb."
    )
    assert refused("manual/sizes", {"values": {"body.girth.waist": 900}}) == (
        "Waist: give a number from 2 to 118.1 in."
    )
    pace = {"sport": "run", "metric": "threshold_pace", "value": 20, "method": "field"}
    assert refused("thresholds/set", pace) == (
        "Threshold pace: give a value from 3:14 to 24:08 min/mi."
    )
    # A tool takes the stored unit, so what chat and MCP read says that one.
    with pytest.raises(Refusal, match=r"from 20 to 400 kg\.$"):
        manual_entries.add_weight(runtime, day="2026-01-05", clock=None, kg=900)
    with pytest.raises(Refusal, match=r"from 120 to 900 s/km\.$"):
        thresholds.validate("run", "threshold_pace", 20)


NOT_HERE = {"error": "This activity is not here, or not any more.", "code": "no_activity"}


@pytest.mark.parametrize("activity", ["garmin:999", "nonsense"])
def test_a_missing_activity_gets_one_answer_everywhere(runtime, activity) -> None:
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal", "origin": "http://localhost"}
    for path in ("", "-route", "-weather", "-efforts", "-media", "-texts"):
        reply = client.get(f"/api/activity{path}", params={"id": activity}, headers=headers)
        assert (reply.status_code, reply.json()) == (404, NOT_HERE), path
    for path, sent in (
        ("diary/note", {"text": "Legs heavy", "activity_id": activity}),
        ("activity-media/remove", {"id": activity, "media": "media-not-there"}),
    ):
        reply = client.post(f"/api/{path}", json=sent, headers=headers)
        assert (reply.status_code, reply.json()) == (404, NOT_HERE), path
