"""What an AI sees (``ai_view``): nothing read from Strava's API, everything else as before."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import anyio
import pytest
from mcp import Client
from sqlalchemy import select, text

from vibesynergy import ai_view
from vibesynergy.coach_runner import context, runner, schedule
from vibesynergy.derive import unify
from vibesynergy.mcp.server import build_server
from vibesynergy.query import (
    activity_effort,
    agent_events,
    journal,
    publication,
    session_purpose,
    sql,
    views,
    workout_texts,
)
from vibesynergy.store.schema import (
    activity,
    activity_lap,
    activity_unified,
    media_item,
    metadata,
    note,
    workout_text,
)

DAY = date(2026, 3, 2)
START = datetime(2026, 3, 2, 8, tzinfo=UTC)
PLANTED = "planted by strava"  # in every text that comes from Strava's API below
OWN_WORDS = "from my own export"


def raw_id(rt, source: str) -> str:
    return rt.raw.put(
        source=source,
        dataset="activities",
        item_key=source,
        payload=b"{}",
        content_type="application/json",
    ).id


def add(rt, source: str, source_id: str, *, name: str, hours: int = 0, **values) -> None:
    now = datetime.now(UTC)
    row = {
        "source": source,
        "source_id": source_id,
        "subject_id": 1,
        "start_utc": START + timedelta(hours=hours),
        "local_date": DAY,
        "sport": "running",
        "name": name,
        "elapsed_s": 3600.0,
        "moving_s": 3500.0,
        "distance_m": 10000.0,
        "extra": {},
        "raw_item_id": raw_id(rt, source),
        "updated_at": now,
        **values,
    }
    with rt.engine.begin() as conn:
        conn.execute(activity.insert().values({k: v for k, v in row.items() if k in activity.c}))


@pytest.fixture
def rt(runtime):
    """Three workouts: on Garmin and Strava, only on Strava, and in the API and the export."""
    api = {"description": f"{PLANTED} text", "gear_id": "g1", "private": False}
    add(runtime, "garmin", "1", name="Morning run", avg_hr=150.0)
    add(
        runtime,
        "strava",
        "11",
        name=f"{PLANTED} title",
        avg_power=251.0,
        extra={**api, "external_id": "garmin_ping_1"},
    )
    add(runtime, "strava", "12", name=f"{PLANTED} only", hours=5, extra=api)
    add(runtime, "strava", "13", name=f"{PLANTED} both", hours=9, extra=api)
    add(
        runtime,
        "strava_export",
        "13",
        name="Export title",
        hours=9,
        extra={"description": OWN_WORDS},
    )
    raw = raw_id(runtime, "strava")
    with runtime.engine.begin() as conn:
        lap = {"extra": {}, "raw_item_id": raw, "updated_at": datetime.now(UTC)}
        conn.execute(
            activity_lap.insert().values(
                source="strava", activity_source_id="11", lap_index=1, distance_m=777.0, **lap
            )
        )
    unify.rebuild(runtime.engine)
    journal.import_activity_notes(runtime.engine)
    return runtime


def call(rt, tool: str, **arguments) -> dict:
    async def go():
        async with Client(build_server(rt)) as client:
            return await client.call_tool(tool, arguments)

    result = anyio.run(go)
    assert not result.is_error, result.content[0].text
    return result.structured_content or json.loads(result.content[0].text)


def test_the_portal_keeps_everything(rt) -> None:
    rows = {r["group_id"]: r for r in views._rows(rt.engine, select(activity_unified))}
    assert set(rows) == {"garmin:1", "strava:12", "strava:13"}
    assert rows["garmin:1"]["name"] == f"{PLANTED} title"
    assert rows["garmin:1"]["avg_power"] == 251.0


def test_an_ai_gets_the_workout_from_the_other_copies(rt) -> None:
    engine = ai_view.runtime(rt).engine
    rows = {r["group_id"]: r for r in views._rows(engine, select(activity_unified))}
    assert set(rows) == {"garmin:1", "strava:13"}  # the one only on Strava does not exist
    first, second = rows["garmin:1"], rows["strava:13"]
    assert (first["name"], first["avg_hr"], first["avg_power"]) == ("Morning run", 150.0, None)
    assert first["sources"] == ["garmin:1"]
    # A workout in the athlete's own export stays, with the export's words.
    assert (second["name"], second["primary_source"]) == ("Export title", "strava_export")


READS = [
    ("vibesynergy_activities", {}),
    ("vibesynergy_activity", {"id": "garmin:1"}),
    ("vibesynergy_activity", {"id": "strava:13"}),
    ("vibesynergy_activity_texts", {"id": "garmin:1", "history": True}),
    ("vibesynergy_day", {"date": str(DAY)}),
    ("vibesynergy_notes", {"period": "all"}),
    ("vibesynergy_gear", {}),
    ("vibesynergy_data_quality", {}),
    ("vibesynergy_activity_insights", {}),
    ("vibesynergy_events", {}),
    ("vibesynergy_media_list", {"activity_id": "garmin:1"}),
    ("vibesynergy_activity_annotation_preview", {"id": "garmin:1"}),
]


@pytest.mark.parametrize(("tool", "arguments"), READS)
def test_no_tool_gives_strava_data(rt, tool, arguments) -> None:
    add_media(rt)
    with rt.engine.begin() as conn:
        for source, kind, new, old in (
            ("strava", "import", f"{PLANTED} pulled in", None),
            ("vs", "edit", "My own title", f"{PLANTED} pulled in"),
        ):
            conn.execute(
                workout_text.insert().values(
                    group_id="garmin:1",
                    field="name",
                    text=new,
                    old_text=old,
                    source=source,
                    kind=kind,
                    at=datetime.now(UTC),
                )
            )
    answer = json.dumps(call(rt, tool, **arguments))
    assert PLANTED not in answer
    assert "777" not in answer


def add_media(rt) -> None:
    values = {
        c.name: "x"
        for c in media_item.c
        if not c.nullable and c.type.python_type is str and c.name != "id"
    }
    with rt.engine.begin() as conn:
        conn.execute(
            media_item.insert().values(
                **{
                    **values,
                    "id": "m1",
                    "group_id": "garmin:1",
                    "size": 1,
                    "width": 1,
                    "height": 1,
                    "caption": f"{PLANTED} photo",
                    "source": "strava",
                    "kind": "photo",
                    "added_at": datetime.now(UTC),
                }
            )
        )


def test_the_coach_context_has_no_strava_data(rt) -> None:
    blocks = json.dumps(context.packs(rt, ("activity", "diary"), DAY, activity_ids=["garmin:1"]))
    assert "Morning run" in blocks
    assert PLANTED not in blocks


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM activity",
        "SELECT * FROM activity_unified",
        "SELECT * FROM activity_lap",
        "SELECT * FROM note",
        "WITH a AS (SELECT * FROM activity) SELECT * FROM a",
    ],
)
def test_sql_reads_the_same_view(rt, query) -> None:
    found = sql.run(rt.settings.db_path, query)
    assert found["columns"]
    assert PLANTED not in json.dumps(found, default=str)
    assert "777" not in json.dumps(found, default=str)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM main.activity",
        'SELECT * FROM "main"."activity_unified"',
        "SELECT * FROM main.note",
        "SELECT name, (SELECT max(name) FROM main.activity) FROM activity",
        "WITH activity AS (SELECT * FROM main.activity) SELECT * FROM activity",
        "SELECT * FROM (SELECT * FROM MAIN . activity) AS activity",
        "WITH note AS (SELECT * FROM 'main'./* x */note) SELECT * FROM note",
        "WITH note AS (SELECT '/*', * FROM [main].note WHERE '*/' <> '') SELECT * FROM note",
        "WITH note AS (SELECT * FROM `main`--.\n.note) SELECT * FROM note",
        "SELECT * FROM activity_unified_ai",
        "SELECT * FROM workout_text",
        "SELECT * FROM ai_workout_text",
        "SELECT * FROM raw_item",
    ],
)
def test_sql_cannot_go_around_the_view(rt, query) -> None:
    with pytest.raises(ValueError):
        sql.run(rt.settings.db_path, query)


def test_notes_from_the_export_stay(rt) -> None:
    """The API's own text of a workout hides its note; the export's text alone shows."""
    engine = ai_view.engine(rt.engine)
    with rt.engine.connect() as conn:
        assert len(conn.execute(select(note)).all()) == 3
    with engine.connect() as conn:
        assert conn.execute(select(note)).all() == []
    with rt.engine.begin() as conn:
        conn.execute(activity.delete().where(activity.c.source == "strava"))
    journal.import_activity_notes(rt.engine)
    with engine.connect() as conn:
        assert OWN_WORDS in [r.text for r in conn.execute(select(note))]


def test_what_an_ai_writes_lands_in_the_real_tables(rt) -> None:
    seen = ai_view.runtime(rt)
    made = journal.add_note(seen.engine, text="slept badly", start=DAY, source="ai")
    workout_texts.set_texts(seen.engine, "garmin:1", name="Easy hour", source="ai")
    session_purpose.set_override(seen.engine, "garmin:1", "recovery")
    for engine in (rt.engine, seen.engine):
        assert any(n["id"] == made["id"] for n in journal.notes(engine, _window()))
        row = views.activity_detail(engine, rt.parquet, "garmin:1")["activity"]
        assert (row["name"], row["purpose"]) == ("Easy hour", "recovery")


def _window():
    from vibesynergy.core.timeutil import Window

    return Window(DAY, DAY)


def test_a_title_typed_on_strava_does_not_reach_the_ai(rt) -> None:
    workout_texts.set_texts(rt.engine, "garmin:1", name=f"{PLANTED} new", source="strava")
    whole = views.activity_detail(rt.engine, rt.parquet, "garmin:1")["activity"]["name"]
    seen = ai_view.engine(rt.engine)
    assert whole == f"{PLANTED} new"
    assert views.activity_detail(seen, rt.parquet, "garmin:1")["activity"]["name"] == "Morning run"
    unify.rebuild(rt.engine)
    assert views.activity_detail(seen, rt.parquet, "garmin:1")["activity"]["name"] == "Morning run"


def test_the_athletes_own_effort_counts_whatever_copy_it_is_stored_under(rt) -> None:
    from vibesynergy.store.schema import activity_effort as table

    with rt.engine.begin() as conn:
        conn.execute(
            table.insert().values(
                source_ref="strava:11", subject_id=1, rpe=7, updated_at=datetime.now(UTC)
            )
        )
    seen = ai_view.runtime(rt)
    assert activity_effort.for_activity(seen.engine, seen.raw, "garmin:1")["rpe"]["value"] == 7


def test_a_model_never_runs_on_the_full_runtime(rt) -> None:
    with pytest.raises(RuntimeError, match="ai_view"):
        runner._client(rt, None)


def test_every_hidden_table_exists_and_is_complete() -> None:
    """A new table with a source column must be weighed here: hide it, or name it as safe."""
    checked = {
        # No data read from Strava's API: logins and sync state, plan and calendar copies,
        # other sources' data, texts and ids VibeSynergy made itself.
        "dataset_state",
        "source_setting",
        "history_fill",
        "source_removed",
        "sleep_session",
        "sleep_stage",
        "body_measurement",
        "zone_set",
        "planned_item",
        "fit_file",
        "athlete_limit",
        "publication_ledger",
        "publication_mirror",
        "media_origin",
        "media_change",
        "media_check",
        "activity_unified_ai",
        "runsynergy_item",
        "training_plan",
        "activity_latency",
        "icu_event",
        "race_priority",
    }
    tables = {t.name for t in metadata.tables.values() if "source" in t.c}
    assert tables - checked - set(ai_view.VIEWS) == set()


def test_events_leave_the_strava_copies_out(rt) -> None:
    event = {
        "type": "activity.published",
        "data": {
            "activities": [
                {"id": "garmin:1", "sources": ["garmin:1", "strava:11"], "public": ["strava:11"]},
                {"id": "strava:12", "sources": ["strava:12"]},
            ]
        },
    }
    assert agent_events._for_agent(event)["data"]["activities"] == [
        {"id": "garmin:1", "sources": ["garmin:1"]}
    ]


def test_a_preview_for_an_agent_hides_the_text_on_strava() -> None:
    preview = {
        "destination": "strava",
        "description": PLANTED,
        "current_description": PLANTED,
        "undo_description": None,
        "owned_block": "block",
        "stats_source": "garmin",
    }
    assert publication.for_agent(preview) == {
        "destination": "strava",
        "owned_block": "block",
        "stats_source": "garmin",
        "not_shown": ["description", "current_description"],
    }
    own_figures = publication.for_agent({**preview, "stats_source": "strava"})
    assert "owned_block" not in own_figures
    garmin = publication.for_agent({**preview, "destination": "garmin"})
    assert garmin["description"] == PLANTED


def test_the_first_start_after_the_update_fills_the_table(rt) -> None:
    assert not ai_view.fill(rt)
    with rt.engine.begin() as conn:
        conn.execute(text("DELETE FROM activity_unified_ai"))
    assert ai_view.fill(rt)
    with ai_view.engine(rt.engine).connect() as conn:
        assert len(conn.execute(select(activity_unified)).all()) == 2


def test_a_write_by_the_ai_keeps_the_strava_title_in_the_history(rt) -> None:
    ai = ai_view.runtime(rt).engine
    out = workout_texts.set_texts(ai, "garmin:1", private="Benen zwaar.")
    assert PLANTED not in json.dumps(out)
    seeds = [v for v in workout_texts.history(rt.engine, "garmin:1", "name")]
    assert [(v["kind"], v["text"]) for v in seeds] == [("seed", f"{PLANTED} title")]
    assert workout_texts.history(ai, "garmin:1", "name") == []


def test_the_ai_does_not_write_over_a_name_typed_on_strava(rt) -> None:
    ai = ai_view.runtime(rt).engine
    workout_texts.take_over(rt.engine, "garmin:1", "name", f"Mine {PLANTED}", source="strava")
    seen = workout_texts.texts(ai, "garmin:1")["name"]
    assert seen["lock"]["source"] == "strava" and PLANTED not in json.dumps(seen)
    with pytest.raises(ValueError, match="locked"):
        workout_texts.set_auto_name(ai, "garmin:1", "Tempo run")


def test_a_new_insight_for_a_workout_only_on_strava_is_refused_with_the_reason(
    rt, monkeypatch
) -> None:
    from vibesynergy.coach_runner import settings as runner_settings

    config = runner_settings.load(rt)
    monkeypatch.setattr(schedule, "_active", lambda _rt: config)
    with pytest.raises(schedule.TestRunError, match="only on Strava"):
        schedule.enqueue_insight_redo(rt, "strava:12")
