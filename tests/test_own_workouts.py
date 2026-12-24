"""Own workouts and the library page (#443, phase 1): private knowledge-base articles of topic
``custom-workout``, the library's detail with steps and repeat blocks, the sport profiles read
from the workout method, and a copy with its undo. Every name and text is made up."""

from __future__ import annotations

import pytest
from test_coach_roles import rt as rt

from vibesynergy.query import (
    kb_wiki,
    knowledge,
    own_workouts,
    workout_library,
    workout_method,
    workout_model,
    workout_profiles,
)

TEXT = (
    "Synthetic cue.\n\nWarmup\n- 10m 60-75% LTHR\n\nMain set\n3x\n- 4m Z4 HR\n- 2m Z1 HR\n\n"
    "Cooldown\n- 5m free"
)


def _write(runtime, slug: str = "my-run", *, body: str | None = None, **extra) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug=slug,
        author="user",
        title=extra.pop("title", "My synthetic run"),
        body_md=body or own_workouts.body_for(sport="run", purpose="Synthetic purpose.", text=TEXT),
        topic=own_workouts.TOPIC,
        layer="private",
        **extra,
    )


def test_an_own_workout_reads_back_with_its_text_and_length(runtime) -> None:
    _write(runtime)
    [found] = own_workouts.listing(runtime.engine)
    assert found["id"] == "own:my-run" and found["own"] is True
    assert found["sport"] == "run" and found["name"] == "My synthetic run"
    assert found["seconds"] == (10 + 3 * 6 + 5) * 60
    built = own_workouts.render(runtime.engine, "own:my-run")
    assert built["text"] == TEXT and built["type"] == "Run" and built["sport"] == "run"
    with pytest.raises(ValueError):
        own_workouts.render(runtime.engine, "own:nothing")


def test_text_with_quotes_and_odd_endings_survives_the_toml_block(runtime) -> None:
    odd = "Don't stop\n- 10m free\n'"
    body = own_workouts.body_for(sport="run", purpose='Say "hi"', text=odd)
    assert own_workouts._read(body)["text"] == odd.strip()
    assert own_workouts._read(body)["purpose"] == 'Say "hi"'
    fenced = "Warmup\n- 10m free\n```\n- 5m free\n```"
    body = own_workouts.body_for(sport="run", purpose="Synthetic.", text=fenced)
    assert own_workouts._read(body)["text"] == fenced


def test_an_article_that_does_not_read_is_left_out(runtime) -> None:
    _write(runtime, "broken", body="No block here.")
    _write(runtime, "no-sport", body="x\n\n```toml\ntext = 'a'\n```\n")
    assert own_workouts.listing(runtime.engine) == []


def test_archived_own_workouts_are_not_listed(runtime) -> None:
    _write(runtime, status="archived")
    assert own_workouts.listing(runtime.engine) == []


def test_own_workouts_stay_out_of_the_knowledge_base_workouts_tab(runtime) -> None:
    _write(runtime)
    listed = [a["slug"] for a in kb_wiki.listing(runtime.engine, "workouts")["articles"]]
    assert "my-run" not in listed
    assert kb_wiki.article(runtime.engine, "my-run")["section"] == "workouts"


def test_the_library_lists_shipped_then_own_with_the_profiles(runtime) -> None:
    _write(runtime)
    method = workout_method.load(runtime.engine)
    page = own_workouts.library(runtime.engine, "en", method)
    ids = [w["id"] for w in page["workouts"]]
    assert ids[-1] == "own:my-run" and "run_easy" in ids
    shipped = next(w for w in page["workouts"] if w["id"] == "run_easy")
    assert shipped["own"] is False and shipped["seconds"] and shipped["name"]
    assert page["profiles"]["run"] == [
        "time",
        "distance",
        "lap",
        "pace",
        "heart_rate",
        "cadence",
    ]
    assert "power" in page["profiles"]["ride"] and "power" not in page["profiles"]["run"]


def test_the_detail_shows_repeat_blocks_and_greys_fields_that_do_not_fit(runtime) -> None:
    method = workout_method.load(runtime.engine)
    body = own_workouts.body_for(
        sport="run",
        purpose="Synthetic",
        text="Warmup\n- 10m 60-75%\n\nMain set\n2x\n- 3m Z4 HR\n- 1m free\n\nCooldown\n- 5m free",
    )
    _write(runtime, body=body)
    found = own_workouts.detail(runtime.engine, "own:my-run", "en", method)
    kinds = [s["kind"] for s in found["steps"]]
    assert kinds == ["warmup", "repeat", "cooldown"]
    repeat = found["steps"][1]
    assert repeat["times"] == 2 and [s["kind"] for s in repeat["steps"]] == ["work", "work"]
    # 60-75% with no unit is power (% FTP): a run has no power field.
    assert found["steps"][0]["off"] == ["power"] and found["off"] == ["power"]
    assert repeat["steps"][0]["fields"] == ["time", "heart_rate"] and not repeat["steps"][0]["off"]


def test_every_shipped_workout_fits_its_own_sport_profile(runtime) -> None:
    method = workout_method.load(runtime.engine)
    for entry in workout_library.catalogue("en", method):
        found = own_workouts.detail(runtime.engine, entry["id"], "en", method)
        assert found["off"] == [], (entry["id"], found["off"])


def test_a_strength_workout_shows_its_exercises(runtime) -> None:
    method = workout_method.load(runtime.engine)
    found = own_workouts.detail(runtime.engine, "strength_aa", "en", method)
    assert found["exercises"]
    assert any(e["kind"] == "exercise" and e["sets"] for e in found["exercises"])
    codes = [e["code"] for e in found["exercises"] if e["kind"] == "exercise"]
    assert codes and all("/" in code for code in codes)  # as the exercise library names them


def test_copy_makes_a_private_article_logged_with_an_undo(runtime) -> None:
    method = workout_method.load(runtime.engine)
    done = own_workouts.copy(runtime.engine, "run_easy", "en", method, author="user")
    copy = done["workout"]
    assert copy["own"] is True and copy["id"].startswith("own:")
    assert copy["copied_from"] == "run_easy" and copy["name"]
    article = knowledge.get_article(runtime.engine, copy["slug"])
    assert article["topic"] == own_workouts.TOPIC and article["layer"] == "private"
    shipped = workout_library.render("run_easy", "en", method)
    assert own_workouts.render(runtime.engine, copy["id"])["text"] == shipped["text"]
    entries = knowledge.kb_change_entries(runtime.engine, article=copy["slug"])
    assert [e["id"] for e in entries] == [done["change_id"]]
    assert entries[0]["undo"]["available"] is True
    knowledge.revert_change(runtime.engine, done["change_id"], author="user")
    assert own_workouts.listing(runtime.engine) == []


def test_copying_twice_gives_two_workouts_and_an_own_one_can_be_copied(runtime) -> None:
    method = workout_method.load(runtime.engine)
    first = own_workouts.copy(runtime.engine, "run_easy", "en", method, author="user")
    second = own_workouts.copy(runtime.engine, first["workout"]["id"], "en", method, author="user")
    assert first["workout"]["id"] != second["workout"]["id"]
    assert second["workout"]["copied_from"] is None
    assert len(own_workouts.listing(runtime.engine)) == 2
    with pytest.raises(LookupError):
        own_workouts.copy(runtime.engine, "no_such", "en", method, author="user")


def test_the_profiles_come_from_the_article_over_the_seed() -> None:
    seed = workout_method.seed_method()
    assert workout_profiles.profiles(seed)["swim"] == [
        "distance",
        "time",
        "lap",
        "pace",
        "stroke",
        "rest",
    ]
    # a profile with an unknown field falls back to the seed's; a new sport is taken over
    data = {"profiles": {"run": {"fields": ["time", "bogus"]}, "walking": {"fields": ["time"]}}}
    problems: list[str] = []
    found = workout_method._profiles_settings(
        data["profiles"], seed.settings[workout_method.PROFILES], problems
    )
    assert found["run"]["fields"] == seed.settings[workout_method.PROFILES]["run"]["fields"]
    assert found["walking"]["fields"] == ["time"]
    assert problems == ["profiles.run has the wrong form"]


def test_an_own_workout_is_placed_on_an_item_through_its_text(runtime) -> None:
    _write(runtime)
    built = own_workouts.render(runtime.engine, "own:my-run")
    parsed = workout_model.parse_intervals(built["text"])
    assert not parsed.unparsed and workout_model.total_seconds(parsed.steps) == built["seconds"]


# --- the portal API and the MCP tool ----------------------------------------------------------

HEADERS = {"x-vibesynergy": "portal"}


def test_the_portal_lists_opens_and_copies_workouts(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    _write(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    listed = client.get("/api/workouts", params={"lang": "en"}).json()["data"]
    assert listed["workouts"][-1]["id"] == "own:my-run" and "run" in listed["profiles"]
    one = client.get("/api/workouts/one", params={"id": "own:my-run", "lang": "en"}).json()["data"]
    assert one["steps"][1]["kind"] == "repeat" and one["own"] is True
    assert client.get("/api/workouts/one", params={"id": "nothing"}).status_code == 404
    copied = client.post(
        "/api/workouts/copy", json={"id": "run_easy", "lang": "en"}, headers=HEADERS
    )
    assert copied.status_code == 200, copied.text
    data = copied.json()["data"]
    assert data["workout"]["own"] is True and data["change_id"]
    assert (
        client.post("/api/workouts/copy", json={"id": "nope"}, headers=HEADERS).status_code == 404
    )
    # The list the item sheet picks from has the own workouts, after the shipped ones.
    sheet = client.get("/api/workout-library", params={"lang": "en"}).json()["data"]["templates"]
    own = [t for t in sheet if t.get("own")]
    assert {t["id"] for t in own} == {"own:my-run", data["workout"]["id"]}
    assert sheet[0].get("own") is None


def test_the_mcp_tool_lists_and_renders_own_workouts(runtime) -> None:
    import anyio
    from mcp import Client

    from vibesynergy.mcp.server import build_server

    _write(runtime)

    def call(arguments: dict):
        async def go():
            async with Client(build_server(runtime)) as client:
                return await client.call_tool("vibesynergy_workout_library", arguments)

        return anyio.run(go)

    listed = call({}).structured_content["data"]
    assert [w["id"] for w in listed["own"]] == ["own:my-run"]
    assert listed["profiles"]["ride"][3] == "power"
    built = call({"template_id": "own:my-run"}).structured_content["data"]
    assert built["text"] == TEXT and built["type"] == "Run"
    assert call({"template_id": "own:nothing"}).is_error


def test_an_own_workout_goes_on_an_event_date_through_the_item_path(rt) -> None:
    from datetime import timedelta

    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from test_event_workout import _plan
    from test_race_series import TUESDAY, _next, _series, _today

    from vibesynergy.portal.app import create_portal_app
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session

    _write(rt)
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    tuesday = _next(_today(rt) + timedelta(days=1), 1)
    ident = _series(
        rt, start=tuesday, rule={"byday": TUESDAY}, session={"sport": "run", "duration_min": 60}
    )
    _plan(rt)
    made = client.post(
        f"/api/races/{ident}@{tuesday.isoformat()}/workout",
        json={"template_id": "own:my-run", "lang": "en", "sport": "run"},
        headers=HEADERS,
    )
    assert made.status_code == 200, made.text
    with rt.engine.connect() as conn:
        (row,) = conn.execute(select(plan_session)).mappings()
    assert row["date"] == tuesday and row["name"] == "My synthetic run"
    assert "3x" in plan_model.session_text(row)


# --- phase 2: editing, the preview, keeping a planned workout, and the MCP template ------------


def _steps(runtime, workout_id: str = "own:my-run") -> list[dict]:
    method = workout_method.load(runtime.engine)
    found = own_workouts.detail(runtime.engine, workout_id, "en", method)
    return [
        {k: v for k, v in s.items() if k not in ("fields", "off")}
        if s["kind"] != "repeat"
        else {
            **s,
            "steps": [
                {k: v for k, v in c.items() if k not in ("fields", "off")} for c in s["steps"]
            ],
        }
        for s in found["steps"]
    ]


def test_save_edits_name_purpose_sport_and_steps_with_a_log_entry_and_undo(runtime) -> None:
    _write(runtime)
    method = workout_method.load(runtime.engine)
    before = own_workouts.detail(runtime.engine, "own:my-run", "en", method)
    steps = _steps(runtime)
    steps[1]["times"] = 5
    steps[1]["steps"][0]["duration_s"] = 300
    done = own_workouts.save(
        runtime.engine,
        "own:my-run",
        "en",
        method,
        name="Renamed run",
        purpose="New purpose.",
        sport="run",
        steps=steps,
        expected_version=before["version"],
        author="user",
    )
    saved = done["workout"]
    assert saved["name"] == "Renamed run" and saved["purpose"] == "New purpose."
    assert saved["version"] == before["version"] + 1 and saved["id"] == "own:my-run"
    assert saved["steps"][1]["times"] == 5 and saved["steps"][1]["steps"][0]["duration_s"] == 300
    assert saved["intro"] == "Synthetic cue."
    assert saved["seconds"] == (10 + 5 * 7 + 5) * 60
    [entry] = knowledge.kb_change_entries(runtime.engine, article="my-run")
    assert entry["id"] == done["change_id"] and entry["undo"]["available"] is True
    knowledge.revert_change(runtime.engine, done["change_id"], author="user")
    back = own_workouts.detail(runtime.engine, "own:my-run", "en", method)
    assert back["name"] == "My synthetic run" and back["steps"][1]["times"] == 3


def test_saving_without_a_change_makes_no_version_and_a_stale_save_is_refused(runtime) -> None:
    _write(runtime)
    method = workout_method.load(runtime.engine)
    version = own_workouts.detail(runtime.engine, "own:my-run", "en", method)["version"]
    same = own_workouts.save(
        runtime.engine,
        "own:my-run",
        "en",
        method,
        name="My synthetic run",
        purpose="Synthetic purpose.",
        sport="run",
        steps=_steps(runtime),
        expected_version=version,
        author="user",
    )
    assert same["change_id"] is None and same["workout"]["version"] == version
    with pytest.raises(knowledge.KnowledgeError) as stale:
        own_workouts.save(
            runtime.engine, "own:my-run", "en", method, name="x", purpose="", sport="run",
            steps=None, expected_version=version + 5, author="user",
        )  # fmt: skip
    assert stale.value.code == "stale"
    with pytest.raises(knowledge.KnowledgeError) as shipped:
        own_workouts.save(
            runtime.engine, "run_easy", "en", method, name="x", purpose="", sport="run",
            steps=None, expected_version=1, author="user",
        )  # fmt: skip
    assert shipped.value.code == "shipped_read_only"


def test_a_sport_that_does_not_fit_the_steps_is_saved_and_greyed_never_refused(runtime) -> None:
    _write(runtime)
    method = workout_method.load(runtime.engine)
    version = own_workouts.detail(runtime.engine, "own:my-run", "en", method)["version"]
    steps = _steps(runtime)
    steps[0]["target"] = {"type": "pct_ftp", "low": 60, "high": 70}
    done = own_workouts.save(
        runtime.engine, "own:my-run", "en", method, name="Run with power", purpose="",
        sport="run", steps=steps, expected_version=version, author="user",
    )  # fmt: skip
    assert "power" in done["workout"]["off"]
    shown = own_workouts.preview(runtime.engine, "own:my-run", "swim", steps, method)
    assert "heart_rate" in shown["off"] or "power" in shown["off"]


def test_a_step_that_cannot_be_written_is_refused_whole(runtime) -> None:
    _write(runtime)
    method = workout_method.load(runtime.engine)
    version = own_workouts.detail(runtime.engine, "own:my-run", "en", method)["version"]
    bad = [
        [],
        [{"kind": "work"}],
        [{"kind": "work", "duration_s": 0}],
        [{"kind": "oops", "duration_s": 60}],
        [{"kind": "repeat", "times": 2, "steps": []}],
        [{"kind": "repeat", "times": 2, "steps": [{"kind": "repeat", "times": 2, "steps": []}]}],
        [{"kind": "work", "duration_s": 60, "target": {"type": "pct_ftp", "low": 90, "high": 80}}],
        [{"kind": "work", "duration_s": 60, "cue": "5m"}],
    ]
    for steps in bad:
        with pytest.raises(ValueError):
            own_workouts.save(
                runtime.engine, "own:my-run", "en", method, name="x", purpose="", sport="run",
                steps=steps, expected_version=version, author="user",
            )  # fmt: skip
    assert own_workouts.detail(runtime.engine, "own:my-run", "en", method)["version"] == version


def test_preview_shows_the_structure_and_writes_nothing(runtime) -> None:
    _write(runtime)
    method = workout_method.load(runtime.engine)
    steps = _steps(runtime)
    steps.append({"kind": "work", "distance_m": 400, "cue": "strides", "cadence": [90, 95]})
    found = own_workouts.preview(runtime.engine, "own:my-run", "run", steps, method)
    assert found["steps"][-1]["distance_m"] == 400 and found["steps"][-1]["cue"] == "strides"
    assert found["text"].startswith("Synthetic cue.") and "400mtr" in found["text"]
    assert found["seconds"] is None or found["seconds"] > 0
    assert own_workouts.render(runtime.engine, "own:my-run")["text"] == TEXT


def test_a_strength_workout_keeps_its_garmin_block_when_saved(runtime) -> None:
    method = workout_method.load(runtime.engine)
    made = own_workouts.copy(runtime.engine, "strength_aa", "en", method, author="user")["workout"]
    before = own_workouts.render(runtime.engine, made["id"])["text"]
    done = own_workouts.save(
        runtime.engine, made["id"], "en", method, name="Renamed strength", purpose="",
        sport="strength", steps=None, expected_version=made["version"], author="user",
    )  # fmt: skip
    assert done["workout"]["name"] == "Renamed strength"
    assert own_workouts.render(runtime.engine, made["id"])["text"] == before


def _planned(runtime, name: str, sport: str, text: str):
    from datetime import date, timedelta

    from test_workout_method import _plan, _stored

    from vibesynergy.query import plan_model

    _plan(runtime)
    day = date.today() + timedelta(days=3)
    plan_id = plan_model.current_plan_id(runtime.engine)
    saved = plan_model.set_session(
        runtime.engine, session_id=None, day=day, name=name, sport=sport, description=text,
        reason="test", author="user", plan_id=plan_id,
    )  # fmt: skip
    return str(saved["session_id"]), _stored


def test_a_planned_workout_is_kept_in_the_library_with_an_undo(runtime) -> None:
    session_id, stored = _planned(runtime, "Synthetic tempo", "Run", TEXT)
    method = workout_method.load(runtime.engine)
    done = own_workouts.from_session(
        runtime.engine, session_id, "en", method, author="user", name=None
    )
    kept = done["workout"]
    assert kept["own"] is True and kept["name"] == "Synthetic tempo" and kept["sport"] == "run"
    assert kept["steps"][1]["kind"] == "repeat"
    assert own_workouts.render(runtime.engine, kept["id"])["text"] == TEXT
    assert stored(runtime, session_id)["name"] == "Synthetic tempo"  # the session is untouched
    knowledge.revert_change(runtime.engine, done["change_id"], author="user")
    assert own_workouts.listing(runtime.engine) == []
    with pytest.raises(LookupError):
        own_workouts.from_session(runtime.engine, "nope", "en", method, author="user")


def test_the_portal_edits_previews_and_keeps_a_planned_workout(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    _write(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    one = client.get("/api/workouts/one", params={"id": "own:my-run", "lang": "en"}).json()["data"]
    steps = _steps(runtime)
    body = {"id": "own:my-run", "sport": "run", "steps": steps}
    shown = client.post("/api/workouts/preview", json=body, headers=HEADERS)
    assert shown.status_code == 200 and shown.json()["data"]["seconds"]
    assert (
        client.post(
            "/api/workouts/preview", json={**body, "steps": []}, headers=HEADERS
        ).status_code
        == 400
    )
    saved = client.post(
        "/api/workouts/save",
        json={"id": "own:my-run", "name": "Portal name", "purpose": "p", "sport": "run",
              "steps": steps, "version": one["version"]},
        headers=HEADERS,
    )  # fmt: skip
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    assert data["workout"]["name"] == "Portal name" and data["change_id"]
    again = client.post(
        "/api/workouts/save",
        json={"id": "own:my-run", "name": "x", "sport": "run", "version": one["version"]},
        headers=HEADERS,
    )
    assert again.status_code == 409 and again.json()["error"] == "stale"
    assert (
        client.post(
            "/api/workouts/save",
            json={"id": "run_easy", "name": "x", "sport": "run", "version": 1},
            headers=HEADERS,
        ).status_code
        == 409
    )
    nothing = client.post(
        "/api/workouts/from-session", json={"session_id": "nope"}, headers=HEADERS
    )
    assert nothing.status_code == 404


def test_plan_session_set_takes_an_own_workout_as_template(runtime) -> None:
    from datetime import date, timedelta

    from test_workout_method import _call, _plan, _stored

    from vibesynergy.query import plan_model

    _write(runtime)
    _plan(runtime)
    start = date.today() + timedelta(days=2)
    result = _call(
        runtime,
        "vibesynergy_plan_session_set",
        {"reason": "r", "date": start.isoformat(), "template_id": "own:my-run"},
    )
    assert not result.is_error, result.content
    stored = _stored(runtime, result.structured_content["data"]["session_id"])
    assert stored["name"] == "My synthetic run" and stored["sport"] == "Run"
    assert stored["workout"]["template"]["id"] == "own:my-run"
    assert "3x" in plan_model.session_text(stored)
    missing = _call(
        runtime,
        "vibesynergy_plan_session_set",
        {"reason": "r", "date": start.isoformat(), "template_id": "own:nothing"},
    )
    assert missing.is_error


def test_a_new_workout_is_made_by_its_first_save_with_an_undo(runtime) -> None:
    method = workout_method.load(runtime.engine)
    steps = [
        {"kind": "warmup", "duration_s": 600},
        {"kind": "repeat", "times": 3, "steps": [{"kind": "work", "duration_s": 240}]},
    ]
    assert own_workouts.preview(runtime.engine, "", "run", steps, method)["seconds"] == 1320
    done = own_workouts.save(
        runtime.engine,
        "",
        "en",
        method,
        name="Made up parts",
        purpose="",
        sport="run",
        steps=steps,
        expected_version=0,
        author="user",
    )
    assert done["workout"]["own"] and done["workout"]["name"] == "Made up parts"
    knowledge.revert_change(runtime.engine, done["change_id"], author="user")
    assert own_workouts.listing(runtime.engine) == []


def test_the_coach_writes_a_new_workout_and_revises_it_but_never_a_shipped_one(runtime) -> None:
    fields = {"name": "Short made up", "purpose": "Synthetic.", "sport": "run", "author": "coach"}
    made = own_workouts.write(runtime.engine, text=TEXT, workout_id="run_easy", **fields)
    assert made["new"] and made["id"].startswith("own:")
    again = own_workouts.write(runtime.engine, text="- 20m free", workout_id=made["id"], **fields)
    assert again["id"] == made["id"] and not again["new"] and again["change_id"]
    assert own_workouts.render(runtime.engine, made["id"])["seconds"] == 1200
    for bad in ("", "just some words", "[garmin]\nnot an exercise"):
        with pytest.raises(ValueError):
            own_workouts.write(runtime.engine, text=bad, **fields)
    assert len(own_workouts.listing(runtime.engine)) == 1
