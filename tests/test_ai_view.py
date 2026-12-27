"""What an AI sees (``ai_view``): nothing read from Strava's API, everything else as before."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import anyio
import pytest
from mcp import Client
from sqlalchemy import select, text

from vibesynergy import ai_view
from vibesynergy.coach_runner import context, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.mcp.server import build_server
from vibesynergy.model import Stream
from vibesynergy.query import (
    activity_effort,
    agent_events,
    annotations,
    best_source,
    coach,
    coach_workouts,
    journal,
    own_load,
    publication,
    race_test_marks,
    session_purpose,
    sql,
    text_sync,
    training,
    views,
    workout_texts,
)
from vibesynergy.query.snapshot import SnapshotReader
from vibesynergy.store.parquet import ParquetStore
from vibesynergy.store.schema import (
    activity,
    activity_lap,
    activity_purpose_override,
    activity_unified,
    media_item,
    metadata,
    note,
    workout_text,
)

DAY = date(2026, 3, 2)
START = datetime(2026, 3, 2, 8, tzinfo=UTC)
PLANTED = "planted by strava"  # in every text that comes from Strava's API below
LAP_M = 7771.0  # the length of a lap from Strava's API
# That number at the start of a value, however it is rounded; never the fraction of a timestamp.
LAP_SHOWN = re.compile(r"(?<![\d.])7771(?!\d)")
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
                source="strava", activity_source_id="11", lap_index=1, distance_m=LAP_M, **lap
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
    assert not LAP_SHOWN.search(answer)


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
    assert not LAP_SHOWN.search(json.dumps(found, default=str))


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
        # SQLite tells the authorizer the name of a CTE as it tells that of a view.
        "WITH activity AS (SELECT * FROM auth_account) SELECT * FROM activity",
        "WITH activity AS (SELECT * FROM raw_item) SELECT * FROM activity",
        "WITH note AS (SELECT * FROM publication_ledger) SELECT * FROM note",
        "WITH raw_item AS (SELECT * FROM text_sync) SELECT * FROM raw_item",
        "SELECT * FROM (SELECT * FROM mcp_pat) AS note",
        "WITH activity AS (SELECT * FROM sqlite_master) SELECT * FROM activity",
        "SELECT * FROM sqlite_temp_master",
        "WITH workout_text AS (SELECT * FROM ai_workout_text) SELECT * FROM workout_text",
        "WITH workout_text AS (SELECT * FROM workout_text) SELECT * FROM workout_text",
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
        # other sources' data, texts and ids VibeSynergy made itself. publication_ledger does
        # hold the text a block was put in: nothing an AI gets reads it (``publication``
        # works on the full runtime and ``for_agent`` leaves the text out).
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


def test_a_due_task_leaves_the_strava_copies_out(rt) -> None:
    context = {"activity_id": "garmin:1", "sources": ["garmin:1", "strava:11"]}
    event = {"type": "coach.due", "data": {"task": "insight", "context": context}}
    seen = agent_events._for_agent(event)["data"]
    assert seen["context"] == {"activity_id": "garmin:1", "sources": ["garmin:1"]}
    assert seen["task"] == "insight"
    assert len(context["sources"]) == 2  # the stored event stays whole
    chat = {"type": "coach.due", "data": {"task": "chat", "context": {"message_id": 1}}}
    assert agent_events._for_agent(chat) == chat


def test_a_purpose_for_a_workout_the_ai_cannot_see_changes_nothing(rt) -> None:
    with pytest.raises(LookupError):
        session_purpose.set_override(ai_view.engine(rt.engine), "strava:12", "leisure")
    with rt.engine.connect() as conn:
        assert conn.execute(select(activity_purpose_override)).all() == []
    session_purpose.set_override(rt.engine, "strava:12", "leisure")  # the athlete can


def test_a_test_run_only_gets_workouts_the_ai_can_see(rt, monkeypatch) -> None:
    planned = [{"session_id": "s1", "name": "Looptest", "sport": "Run"}]
    monkeypatch.setattr(race_test_marks, "test_sessions", lambda engine, day: planned)
    cfg = runner_settings.load(rt)
    [(session, ids)] = schedule.tests_done(rt, cfg, DAY)
    assert session == "s1" and "garmin:1" in ids
    assert "strava:12" not in ids
    [(_, every)] = race_test_marks.tests_done(rt.engine, DAY)
    assert "strava:12" in every  # the mark itself still counts them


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
    there = publication.for_agent(
        {**preview, "destination": "garmin", "stats_source": "strava", "undo_description": PLANTED}
    )
    assert PLANTED not in json.dumps(there)
    garmin = publication.for_agent({**preview, "destination": "garmin"})
    assert garmin["description"] == PLANTED


def test_the_update_fills_the_table_and_a_failure_does_not_stop_it(rt, monkeypatch) -> None:
    assert not ai_view.fill(rt)
    with rt.engine.begin() as conn:
        conn.execute(text("DELETE FROM activity_unified_ai"))
    with monkeypatch.context() as patched:
        patched.setattr(best_source, "rebuild", lambda *_: 1 / 0)
        rt.migrate()
    rt.migrate()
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


def test_an_old_strava_title_stays_hidden_after_it_changed_there(rt) -> None:
    ai = ai_view.engine(rt.engine)
    workout_texts.set_texts(rt.engine, "garmin:1", private="Benen zwaar.")  # keeps the title
    with rt.engine.begin() as conn:
        conn.execute(text("UPDATE activity SET name = 'Renamed' WHERE source_id = '11'"))
    unify.rebuild(rt.engine)
    assert PLANTED not in json.dumps(workout_texts.history(ai, "garmin:1"))
    assert workout_texts.texts(ai, "garmin:1")["name"]["text"] == "Morning run"


def test_the_migration_marks_the_strava_titles_kept_before(rt) -> None:
    from vibesynergy.store import db

    now = datetime.now(UTC)
    seeds = [("garmin:1", f"{PLANTED} title"), ("strava_export:13", "Export title")]
    with rt.engine.begin() as conn:
        for group, title in seeds:
            conn.execute(
                workout_text.insert().values(
                    group_id=group,
                    field="name",
                    text=title,
                    source="garmin",
                    kind="seed",
                    at=now,
                )
            )
        conn.execute(text("UPDATE activity SET name = name || ' ' WHERE source_id = '11'"))
        conn.execute(text("DROP TABLE activity_unified_ai"))
        conn.execute(text("UPDATE alembic_version SET version_num = '0112'"))
    db.upgrade(rt.engine)
    with rt.engine.connect() as conn:
        found = dict(conn.execute(select(workout_text.c.group_id, workout_text.c.source)).all())
    assert found == {"garmin:1": "strava", "strava_export:13": "garmin"}


def test_a_name_stored_under_the_strava_copy_is_the_athletes_own(rt) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            workout_text.insert().values(
                group_id="strava:11", field="name", text="My own title", source="vs",
                kind="edit", at=datetime.now(UTC),
            )
        )  # fmt: skip
    unify.rebuild(rt.engine)
    with ai_view.engine(rt.engine).connect() as conn:
        assert "My own title" in set(conn.execute(select(activity_unified.c.name)).scalars())


def test_a_note_with_a_text_removed_on_strava_is_hidden(rt) -> None:
    with rt.engine.begin() as conn:
        conn.execute(text("UPDATE activity SET extra = '{}' WHERE source = 'strava_export'"))
    journal.import_activity_notes(rt.engine)
    with rt.engine.begin() as conn:
        conn.execute(text("UPDATE activity SET extra = '{}' WHERE source = 'strava'"))
    journal.import_activity_notes(rt.engine)
    with ai_view.engine(rt.engine).connect() as conn:
        assert conn.execute(select(note.c.text)).all() == []


def test_the_ai_does_not_change_the_load_the_portal_shows(rt) -> None:
    columns = "kind, sport, valid_from, subject_id, boundaries, threshold, max_value"
    with rt.engine.begin() as conn:
        conn.execute(text("UPDATE activity SET sport = 'cycling'"))
        for values in (
            "'power', 'cycling', '2020-01-01', 1, '[]', 250, NULL",
            "'hr', 'cycling', '2020-01-01', 1, '[]', 165, 190",
        ):
            conn.execute(
                text(
                    f"INSERT INTO zone_set (source, {columns}, extra, raw_item_id, updated_at) "
                    f"SELECT 'garmin', {values}, '{{}}', raw_item_id, updated_at "
                    "FROM activity LIMIT 1"
                )
            )
    unify.rebuild(rt.engine)
    day, athlete = Window(DAY, DAY), {"max_hr": 190, "resting_hr": 50}
    training.activity_loads(rt.engine, day, athlete, parquet=rt.parquet)
    shown = training.own_loads(rt.engine, day, ["garmin:1"])
    ai = ai_view.engine(rt.engine)
    training.activity_loads(ai, day, athlete, parquet=rt.parquet)
    assert training.own_loads(rt.engine, day, ["garmin:1"]) == shown
    # The AI's own is without Strava's power, and still from the athlete's own heart rate.
    ai_view.runtime(rt)
    with ai.connect() as conn:
        for reader in (ai, SnapshotReader(conn)):
            (load,) = training.own_loads(reader, day, ["garmin:1"]).values()
            assert load > 0 and {"garmin:1": load} != shown


def test_a_load_an_ai_may_not_read_as_stored_is_worked_out_once(rt, monkeypatch) -> None:
    """The daily coaching page reads as the AI several times per visit. It read the streams of
    every workout that Strava added something to again each time, seconds per page."""
    seconds = [START + timedelta(seconds=s, milliseconds=s % 7) for s in range(3500)]
    pulse = [None if s % 50 == 0 else 130.0 + s % 40 for s in range(3500)]
    columns = {"t": seconds, "hr": pulse, "speed": [3.0] * 3500}
    rt.parquet.write_stream(Stream("file-1", columns))
    with rt.engine.begin() as conn:
        conn.execute(text("UPDATE activity SET fit_id = 'file-1' WHERE source = 'garmin'"))
    unify.rebuild(rt.engine)
    reads: list[str] = []
    real = ParquetStore.read_stream

    def counted(self, fit_id, columns=None):
        reads.append(fit_id)
        return real(self, fit_id, columns)

    monkeypatch.setattr(ParquetStore, "read_stream", counted)
    day, athlete = Window(DAY, DAY), {"max_hr": 190, "resting_hr": 50}
    ai = ai_view.engine(rt.engine)

    def as_the_ai(_n: int) -> dict:
        with ai.connect() as conn:
            found = training.activity_loads(SnapshotReader(conn), day, athlete, parquet=rt.parquet)
        return next(item for item in found if item["id"] == "garmin:1")

    with ThreadPoolExecutor(4) as pool:  # pages that ask at the same moment share the work
        items = list(pool.map(as_the_ai, range(8)))
    assert reads == ["file-1"]
    assert items[0]["method"] == "hr_stream" and all(item == items[0] for item in items)
    # Reading only two columns, and whole numbers for the times, changes nothing in the load.
    inputs = training.ThresholdTimeline(rt.engine, athlete).on(DAY)
    detail = own_load.hr_stream_detail(
        [t.timestamp() for t in seconds],
        pulse,
        inputs.effective_lthr("run")[0],
        inputs.rest_hr,
        inputs.top("run"),
    )
    assert detail is not None and items[0]["load"] == detail[0]
    # A new threshold is a new load, not the remembered one.
    athlete["resting_hr"] = 60
    changed = as_the_ai(0)["load"]
    assert changed != items[0]["load"] and len(reads) == 2
    # So is a stream that was written again.
    rt.parquet.write_stream(Stream("file-1", {"t": seconds[:3400], "hr": [150.0] * 3400}))
    assert as_the_ai(0)["load"] != changed and len(reads) == 3


def test_the_portal_does_not_call_the_ais_advice_out_of_date(rt) -> None:
    seen = ai_view.runtime(rt)
    meta = coach_workouts.write_meta(seen, entry_type="evening", for_date=DAY)
    entry = {"entry_type": "evening", "for_date": DAY.isoformat(), "meta": meta}
    documents = coach.snapshot(rt.engine)
    assert coach_workouts.coach_entry_freshness(entry, documents, rt) == "current"


def test_the_delivery_times_leave_strava_out(rt) -> None:
    from vibesynergy.query import latency

    latency.stamp(rt.engine, "strava", "12", fetched_at=datetime.now(UTC))
    latency.stamp(rt.engine, "garmin", "1", fetched_at=datetime.now(UTC))
    assert [r["source"] for r in latency.recent(ai_view.engine(rt.engine))] == ["garmin"]


def test_a_restored_text_stays_what_it_was(rt) -> None:
    ai = ai_view.runtime(rt).engine
    workout_texts.set_texts(rt.engine, "garmin:1", name="Mine")  # keeps the title before it
    [seed] = [
        v for v in workout_texts.history(rt.engine, "garmin:1", "name") if PLANTED in v["text"]
    ]
    workout_texts.restore(rt.engine, seed["version"])
    assert workout_texts.texts(rt.engine, "garmin:1")["name"]["text"] == f"{PLANTED} title"
    for _ in range(2):
        assert PLANTED not in json.dumps(workout_texts.texts(ai, "garmin:1"))
        assert PLANTED not in json.dumps(workout_texts.history(ai, "garmin:1"))
        with ai.connect() as conn:
            assert PLANTED not in str(conn.execute(select(activity_unified.c.name)).all())
        unify.rebuild(rt.engine)
    # A later change keeps that title out of what was there before, too.
    workout_texts.set_texts(rt.engine, "garmin:1", name="Mine again")
    assert PLANTED not in json.dumps(workout_texts.history(ai, "garmin:1"))
    own = workout_texts.history(rt.engine, "garmin:1", "name")[-2]
    assert own["text"] == "Mine"
    workout_texts.restore(rt.engine, own["version"])
    assert workout_texts.texts(ai, "garmin:1")["name"]["text"] == "Mine"


def test_a_text_of_several_sources_is_strava_text(rt) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            text("UPDATE activity SET extra = :e WHERE source = 'garmin'"),
            {"e": json.dumps({"description": "Garmin words"})},
        )
    found = workout_texts.derive(rt.engine, "garmin:1")["public"]
    assert PLANTED in found["text"] and "Garmin words" in found["text"]
    assert found["source"] == "strava"
    kept: list = []
    text_sync._first_sync(
        rt, "garmin:1", "public", found["text"], {"garmin": {"public": "More words", "name": ""}},
        ["garmin"], {}, lambda *a, **k: kept.append(k["source"]), False, found["source"],
    )  # fmt: skip
    assert kept == ["strava"]


def test_a_merge_with_a_restored_strava_text_stays_strava_text(rt) -> None:
    ai = ai_view.runtime(rt).engine
    workout_texts.set_texts(rt.engine, "garmin:1", public="Mine")
    [old] = [
        v for v in workout_texts.history(rt.engine, "garmin:1", "public") if PLANTED in v["text"]
    ]
    for _ in range(2):  # the second time from the restored version itself
        workout_texts.restore(rt.engine, old["version"])
        old = workout_texts.history(rt.engine, "garmin:1", "public")[0]
        workout_texts.set_texts(rt.engine, "garmin:1", public="Mine again")
        assert PLANTED not in json.dumps(workout_texts.history(ai, "garmin:1"))
    workout_texts.restore(rt.engine, old["version"])
    current = workout_texts.texts(rt.engine, "garmin:1")["public"]
    remote = {"garmin": {"public": "Garmin words", "name": ""}}
    now = datetime.now(UTC)
    text_sync._decide(rt, "garmin:1", "public", current, remote, {}, {}, now)
    assert "Garmin words" in workout_texts.texts(rt.engine, "garmin:1")["public"]["text"]
    assert PLANTED not in json.dumps(workout_texts.history(ai, "garmin:1"))
    assert PLANTED not in json.dumps(workout_texts.texts(ai, "garmin:1"))


def test_a_preview_for_an_agent_has_no_place_or_hour() -> None:
    where = {"source": "https://example.test", "latitude": 1.234, "longitude": 5.678}
    state = {"status": "ok", "provenance": {**where, "time": "2026-03-02T08:00", "language": "nl"}}
    seen = publication.for_agent({"plugins": {"weather": state, "quote": {"status": "off"}}})
    assert seen["plugins"]["weather"] == {
        "status": "ok",
        "provenance": {"source": "https://example.test", "language": "nl"},
    }
    assert state["provenance"]["latitude"] == 1.234  # the portal's own stays whole


def test_basics_filled_from_strava_are_strava_figures(rt) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            text("UPDATE activity SET avg_hr = NULL, distance_m = NULL WHERE source = 'garmin'")
        )
    unify.rebuild(rt.engine)
    block = annotations.preview(rt, "garmin:1", language="nl")
    assert block["stats_source"] == "strava"
