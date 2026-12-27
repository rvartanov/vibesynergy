"""Mobility (#126, #229 phase 4a): a builder option next to strength, a session library from
the knowledge base only, Garmin's mobility workout type, Yoga in intervals.icu, plan against
done, and the revision entry that names the method's defaults."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from typer.testing import CliRunner

from vibesynergy import alerts, i18n
from vibesynergy.cli.main import app as cli_app
from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    garmin_strength,
    kb_seeds,
    knowledge,
    plan,
    plan_builder,
    plan_model,
    plan_revision,
    sport_types,
    week_progress,
    workout_library,
    workout_method,
)
from vibesynergy.store.schema import plan_session

TODAY = date(2026, 11, 9)  # a Monday
RACE = date(2027, 3, 7)
MOBILITY_IDS = ("mobility_hips", "mobility_ankle", "mobility_thoracic", "mobility_general")


def _without_mobility(body: str) -> str:
    """The article as an install has it before the KB change: no [mobility…] tables."""
    head, sep, block = body.partition("```toml\n")
    toml, end, tail = block.rpartition("```")
    kept = re.split(r"(?m)^(?=\[)", toml)
    toml = "".join(t for t in kept if not t.startswith("[mobility"))
    return head + sep + toml.rstrip("\n") + "\n" + end + tail


def _set_method(rt, body: str) -> None:
    knowledge.upsert_article(
        rt.engine,
        slug=workout_method.SLUG,
        title=workout_method.TITLE,
        topic=workout_method.TOPIC,
        body_md=body,
        author="athlete",
        status="active",
    )


def _settings(rt, mobility: dict[str, Any] | None = None, **extra: Any) -> None:
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown 70.3", "date": RACE.isoformat()}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "hours_min": 6,
                "hours_max": 10,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": True,
                "tests": True,
                **({"mobility": mobility} if mobility is not None else {}),
                **extra,
            }
        },
    )


def _plan(rt) -> str:
    return plan_model.create_plan(
        rt.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 12 - 1),
        reason="new season",
        author="athlete",
    )["plan_id"]


def _mobility(week: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if s["sport"] == "mobility"]


# --- the library: from the knowledge base only ----------------------------------------------


def test_the_seed_has_four_complete_mobility_sessions_for_garmins_mobility_type() -> None:
    method = workout_method.seed_method()
    assert method.missing == [] and method.settings["mobility"]["per_week"] == 2
    for tid in MOBILITY_IDS:
        for lang in ("nl", "en"):
            done = workout_library.render(tid, lang, method)
            assert (done["sport"], done["type"], done["load"]) == ("mobility", "Yoga", "easy")
            block = garmin_strength.parse_block(done["text"])
            assert block is not None and block.sport == "mobility"
            # Complete on its own: every step has a duration or reps and its text.
            for step in block.steps:
                assert step.label and (step.seconds or step.reps), (tid, step)
            garmin_strength.check_description(done["text"])
            assert done["text"].splitlines()[0].startswith(("Materiaal:", "Gear:"))
    # The length sets the rounds: as many as come closest to it.
    short = garmin_strength.parse_block(workout_library.render("mobility_hips", minutes=8)["text"])
    long = garmin_strength.parse_block(workout_library.render("mobility_hips", minutes=24)["text"])
    assert short and long
    assert [s.sets for s in short.steps if s.label.startswith("Duif")] == [1]
    assert [s.sets for s in long.steps if s.label.startswith("Duif")] == [3]


def test_mobility_rests_between_exercises_as_the_method_says() -> None:
    """The method's ``change_over_s`` is a rest step on the watch after each set, none after
    the last exercise; without it (an older article) a session has no rests."""
    method = workout_method.seed_method()
    assert method.settings["mobility"]["change_over_s"] == 15
    done = workout_library.render("mobility_hips", method=method, minutes=16)
    block = garmin_strength.parse_block(done["text"])
    assert block and {s.rest for s in block.steps} == {15}
    assert "- 16m free" in done["text"]
    workout = garmin_strength.build_workout("Mob", done["text"], block)
    steps = workout["workoutSegments"][0]["workoutSteps"]
    *repeats, last = steps[-2:]
    assert "skipLastRestStep" not in repeats[0]
    assert repeats[0]["workoutSteps"][-1]["stepType"]["stepTypeKey"] == "rest"
    assert last["skipLastRestStep"] is True

    body = workout_method.seed_body() or ""
    old = workout_method.from_body(body.replace("change_over_s = 15\n", ""), version=1)
    assert old.missing == [] and old.problems == []
    plain = workout_library.render("mobility_hips", method=old)["text"]
    assert "rest=" not in plain


def test_every_mobility_session_of_the_seed_is_complete_and_reaches_garmin() -> None:
    """#292: the four kinds of session (a block in or after strength, a short session,
    activation before a session, a focus session) are templates of the knowledge base. Each
    one renders as Garmin's mobility workout, each exercise with its cue, its hold or reps and
    a lighter and a harder variant; the rules it cites are in the seeds."""
    method = workout_method.seed_method()
    ids = [tid for tid in method.templates if tid.startswith("mobility_")]
    kinds = ("mobility_block_", "mobility_activate_", "mobility_focus_")
    assert all(any(t.startswith(k) for t in ids) for k in kinds)
    assert {"mobility_run", "mobility_ride", "mobility_swim", "mobility_after_hard"} <= set(ids)
    assert "mobility_rest_day" in ids
    catalogue = {t["id"]: t for t in workout_library.catalogue("nl", method)}
    rules = {r["id"] for s in kb_seeds.load() for r in s.rules}
    for tid in ids:
        assert catalogue[tid]["sport"] == "mobility", tid
        values = method.values(tid)
        assert 3 <= len(values["exercises"]) <= 6, tid
        assert set(values.get("kb_rules") or []) <= rules, tid
        for lang in ("nl", "en"):
            done = workout_library.render(tid, lang, method)
            assert (done["sport"], done["type"], done["load"]) == ("mobility", "Yoga", "easy")
            garmin_strength.check_description(done["text"])
            block = garmin_strength.parse_block(done["text"])
            assert block is not None and block.sport == "mobility"
            for step in block.steps:
                assert step.seconds or step.reps, (tid, step)
        if tid in MOBILITY_IDS:
            continue
        for exercise in values["exercises"]:
            label = exercise["label"]
            assert "Lichter:" in label["nl"] and "Zwaarder:" in label["nl"], tid
            assert "Easier:" in label["en"] and "Harder:" in label["en"], tid
        if tid.startswith("mobility_activate_"):
            # Activation before a session: dynamic only, no hold.
            assert all("reps" in e for e in values["exercises"]), tid


def test_an_article_without_mobility_has_no_mobility_and_no_seed_fallback(runtime) -> None:
    body = knowledge.get_article(runtime.engine, workout_method.SLUG)["body_md"]
    _set_method(runtime, _without_mobility(body))
    method = workout_method.load(runtime.engine)
    assert not any(method.has(tid) for tid in MOBILITY_IDS)
    assert "mobility" not in method.settings
    seeded = {tid for tid in workout_method.seed_method().templates if tid.startswith("mobility_")}
    assert set(MOBILITY_IDS) <= seeded
    assert set(method.missing) == {"mobility", *seeded}
    assert not [t for t in workout_library.catalogue("nl", method) if t["sport"] == "mobility"]
    with pytest.raises(ValueError, match="not in the workout method yet"):
        workout_library.render("mobility_hips", "nl", method)
    # Leaving mobility out is no lint warning; the other templates are as before.
    assert workout_method.lint_body(_without_mobility(body)) == []
    assert method.fallback == {}


def test_a_partial_mobility_table_is_named_and_not_filled_in(runtime) -> None:
    body = knowledge.get_article(runtime.engine, workout_method.SLUG)["body_md"]
    broken = body.replace('placement = "after_easy"\n', "", 1)
    broken = broken.replace("round_minutes = 8\n", "", 1)  # the first template: hips
    method = workout_method.from_body(broken, version=9)
    assert "mobility" not in method.settings and not method.has("mobility_hips")
    assert {"mobility.placement", "mobility_hips.round_minutes"} <= set(method.missing)
    assert {"mobility.placement", "mobility_hips.round_minutes"} <= set(
        workout_method.lint_body(broken)
    )
    assert method.has("mobility_ankle")


# --- the builder setting ---------------------------------------------------------------------


def test_the_mobility_setting_is_checked_and_defaults_come_from_the_method(runtime) -> None:
    assert plan_builder.validate({"mobility": {"on": True, "per_week": 3}}) == {
        "mobility": {"on": True, "per_week": 3}
    }
    for bad in (
        {"on": True, "per_week": 0},
        {"minutes": 2},
        {"placement": "after_hard"},
        {"often": 2},
        "yes",
    ):
        with pytest.raises(ValueError, match="mobility"):
            plan_builder.validate({"mobility": bad})
    _plan(runtime)
    info = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)
    assert info["settings"]["mobility"] == {"on": False}
    assert info["choices"]["mobility"] == {
        "defaults": {"per_week": 2, "minutes": 15, "placement": "after_easy"},
    }


def test_switch_mobility_keeps_every_other_choice(runtime) -> None:
    _settings(runtime, {"on": False, "minutes": 20}, rest_days=[0])
    assert plan_builder.switch_mobility(runtime.settings.data_dir, True) == {
        "on": True,
        "minutes": 20,
    }
    stored = prefs.load(runtime.settings.data_dir)["plan_builder"]
    # The rest days of before #339 are stored as the training days.
    assert stored["training_days"] == [1, 2, 3, 4, 5, 6] and stored["sport"] == "triathlon"


def test_the_cli_switches_mobility_on_and_says_what_it_uses(runtime) -> None:
    result = CliRunner().invoke(cli_app, ["plan", "mobility", "on"])
    assert result.exit_code == 0, result.output
    assert prefs.load(runtime.settings.data_dir)["plan_builder"]["mobility"] == {"on": True}
    assert "'per_week': 2" in result.output
    assert CliRunner().invoke(cli_app, ["plan", "mobility", "maybe"]).exit_code != 0


# --- placing mobility in the season ---------------------------------------------------------


def test_mobility_goes_after_easy_sessions_never_on_a_hard_or_race_day(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True})
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    used = []
    for week in season["weeks"]:
        mobility = _mobility(week)
        for s in mobility:
            same_day = [x for x in week["sessions"] if x["date"] == s["date"] and x is not s]
            loads = {x.get("load") for x in same_day}
            assert "easy" in loads and "hard" not in loads and None not in loads, s
            assert s["date"] != season["race_date"]
            assert (s["load"], s["placement"]) == ("easy", "after_easy")
            assert abs(s["minutes"] - 15) <= 3  # what its exercises take (#1111)
            used.append(s["template"])
        assert len(mobility) <= 2
        assert len({s["date"] for s in mobility}) == len(mobility)
    # The method's rotation for a triathlon, the swim one included, in turn.
    # (the start follows from the week, #679 P05; then each one before one comes again)
    order = ["mobility_hips", "mobility_thoracic", "mobility_ankle", "mobility_general"]
    assert set(used[:4]) == set(order)
    # Mobility never counts against the week's hours.
    plain = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    assert [w["hours"] for w in plain["weeks"]] == [w["hours"] for w in season["weeks"]]
    # The values from the method are named, so they can be changed.
    note = next(n for n in season["notes"] if n["kind"] == "mobility")
    assert (note["per_week"], note["minutes"], note["placement"]) == (2, 15, "after_easy")
    assert "2 keer per week, 15 minuten, na een rustige training" in note["text"]


def test_chosen_frequency_and_placement_are_no_longer_used(runtime) -> None:
    """#339: mobility is a tick; how often, how long and when come from the method. Values
    stored before are ignored (and named once in the builder until the next save)."""
    _plan(runtime)
    _settings(runtime, {"on": True})
    plain = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    _settings(
        runtime,
        {"on": True, "placement": "rest_day", "per_week": 1, "minutes": 40, "days": [4]},
        training_days=[0, 1, 2, 3, 5, 6],
    )
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    for week in season["weeks"]:
        for s in _mobility(week):
            assert s["placement"] == "after_easy" and abs(s["minutes"] - 15) <= 3
    note = next(n for n in season["notes"] if n["kind"] == "mobility")
    assert note["from_method"] == ["per_week", "minutes", "placement"]
    assert len(plain["weeks"]) == len(season["weeks"])
    stored = plan_builder.chosen_settings(runtime.settings.data_dir)
    assert {"mobility.per_week", "mobility.minutes", "mobility.placement", "mobility.days"} <= set(
        plan_builder.unused(stored)
    )


def test_a_run_plan_rotates_the_run_templates_only(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True}, sport="run", distance="marathon")
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    used = {s["template"] for w in season["weeks"] for s in _mobility(w)}
    assert used == {"mobility_hips", "mobility_ankle", "mobility_general"}


def test_without_the_kb_rules_there_is_no_mobility_and_the_rule_is_named(runtime) -> None:
    body = knowledge.get_article(runtime.engine, workout_method.SLUG)["body_md"]
    _set_method(runtime, _without_mobility(body))
    _plan(runtime)
    _settings(runtime, {"on": True})
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    assert not [s for w in season["weeks"] for s in _mobility(w)]
    missing = [n for n in season["notes"] if n["kind"] == "kb_rule_missing"]
    assert missing[-1]["rule"] == "mobility" and missing[-1]["article"] == "workout-method"
    info = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)
    assert info["choices"]["mobility"]["defaults"] is None


def test_mobility_off_changes_nothing(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    assert not [s for w in season["weeks"] for s in _mobility(w)]
    assert not [
        n
        for n in season["notes"]
        if n["kind"] in ("mobility", "kb_rule_missing") and n.get("article") == "workout-method"
    ]


# --- applying: the revision, its entry and its notice ---------------------------------------


def test_apply_writes_mobility_as_yoga_and_the_entry_names_the_defaults(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True})
    out = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="Mobiliteit aan",
        author="client:coach-runner",
        cause={"kind": "settings"},
        horizon_end=TODAY + timedelta(days=8),
    )
    with runtime.engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(plan_session.c.sport == "Yoga")
            ).mappings()
        ]
    assert rows
    first = min(rows, key=lambda r: r["date"])
    assert first["slot"] == "mobility" and first["id"].endswith(":mobility")
    assert first["workout"]["template"]["id"] in MOBILITY_IDS
    assert first["workout"]["layer"] == "season"
    assert "sport mobility" in first["workout"]["garmin_block"]
    revision = plan_revision.get(runtime.engine, out["revision"])
    flag = next(f for f in revision["flags"] if f["kind"] == "mobility")
    assert flag["per_week"] == 2
    entry = plan_revision.entry(revision)
    assert "Mobiliteit: 2 keer per week, 15 minuten, na een rustige training" in str(entry)
    text = alerts.plan_revision_text(revision, i18n.translator("nl"))
    assert "Mobiliteit: 2 keer per week, 15 minuten, na een rustige training" in text
    text = alerts.plan_revision_text(revision, i18n.translator("en"))
    assert "Mobility: 2 a week, 15 minutes, after an easy session" in text


def test_a_planned_mobility_session_reaches_garmin_as_a_mobility_workout(runtime) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=2)
    built = workout_library.render("mobility_ankle", "nl", workout_method.load(runtime.engine))
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name=built["name"],
        sport="mobility",
        description=built["text"],
        reason="r",
        author="athlete",
    )
    wanted = garmin_strength.desired(runtime.engine, TODAY, mark={})
    (want,) = wanted.values()
    workout = want["workout"]
    assert workout["sportType"] == {"sportTypeId": 11, "sportTypeKey": "mobility"}
    assert want["name"].startswith(garmin_strength.TYPE_MARKS["mobility"])
    steps = workout["workoutSegments"][0]["workoutSteps"]

    def flat(items):
        for item in items:
            yield item
            yield from flat(item.get("workoutSteps") or [])

    every = list(flat(steps))
    # Garmin has no foam roll for the calf: the closest exercise gives the watch a name (#1066).
    roller = [s for s in every if "Foamroller" in (s.get("description") or "")]
    assert roller and all(s["exerciseName"] == "STRETCH_CALF" for s in roller)
    assert roller[0]["endCondition"]["conditionTypeKey"] == "time"
    stretches = [s for s in every if s.get("category") == "WARM_UP"]
    assert {s["exerciseName"] for s in stretches} >= {"ANKLE_CIRCLES", "STRETCH_CALF"}
    # A mobility workout flows on: no lap-button pause between stations.
    assert not [
        s for s in every if (s.get("endCondition") or {}).get("conditionTypeKey") == "lap.button"
    ]


def test_the_block_checks_the_sport_line_and_timed_steps() -> None:
    with pytest.raises(garmin_strength.BlockError, match="first line"):
        garmin_strength.parse_block('[garmin]\ntimed time=30s "Rol"\nsport mobility')
    with pytest.raises(garmin_strength.BlockError, match="first line"):
        garmin_strength.parse_block("[garmin]\nsport rowing")
    with pytest.raises(garmin_strength.BlockError, match="timed step"):
        garmin_strength.parse_block("[garmin]\nsport mobility\ntimed sets=2")
    with pytest.raises(garmin_strength.BlockError, match="no exercise or timed step"):
        garmin_strength.parse_block('[garmin]\nsport mobility\nwarmup time=2m "Los"')
    block = garmin_strength.parse_block('[garmin]\nsport mobility\ntimed time=1m "Rol"')
    assert block is not None and block.sport == "mobility" and block.steps[0].seconds == 60


def test_mobility_is_understood_as_yoga() -> None:
    assert sport_types.normalise("mobility") == "Yoga"
    assert sport_types.normalise("Mobiliteit") == "Yoga"
    assert plan.family("Yoga") == plan.family("mobility") == "mobility"
    # Pilates is a sport of its own (#673), grouped under core and stability in reports.
    assert plan.family("pilates") == "pilates"
    assert plan.report_family("pilates") == "core"
    assert plan.report_family("mobility") == "mobility"
    assert plan.family("strength_training") == "strength"


# --- plan against done -----------------------------------------------------------------------


def _done(rt, day: date, sport: str, ident: str) -> None:
    stored = rt.raw.put(
        source="garmin",
        dataset="activities",
        item_key=ident,
        payload=b"{}",
        content_type="application/json",
    )
    with rt.engine.begin() as conn:
        write_records(
            conn,
            [
                Activity(
                    ident,
                    datetime(day.year, day.month, day.day, 18, tzinfo=UTC),
                    day,
                    sport,
                    name=sport,
                    moving_s=900.0,
                )
            ],
            source="garmin",
            raw_item_id=stored.id,
        )
    unify.rebuild(rt.engine)


@pytest.mark.parametrize("done_sport", ["mobility", "yoga"])
def test_a_mobility_or_yoga_activity_does_a_planned_mobility_session(runtime, done_sport) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=1)
    built = workout_library.render("mobility_general", "nl", workout_method.load(runtime.engine))
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name=built["name"],
        sport="Yoga",
        description=built["text"],
        reason="r",
        author="athlete",
    )
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name="Kracht",
        sport="WeightTraining",
        description='[garmin]\nSQUAT/GOBLET_SQUAT sets=2 reps=15 rest=75s "Goblet squat"\n\n- 40m',
        reason="r",
        author="athlete",
    )
    _done(runtime, day, done_sport, f"{done_sport}-1")
    out = plan.plan(runtime.engine, Window(day, day), day + timedelta(days=1))
    by_sport = {i["sport"]: i for i in out["items"] if i["kind"] in plan.TRAINING_KINDS}
    assert by_sport["mobility"]["status"] == "done"
    # The strength session that day is not done by it.
    assert by_sport["strength_training"]["status"] == "missed"


def test_a_planned_pilates_class_typed_yoga_is_pilates_not_mobility(runtime) -> None:
    """#673: a Pilates class (intervals.icu type Yoga) is done by a Pilates activity, reported
    in the core and stability row; a mobility activity does not do it."""
    _plan(runtime)
    day = TODAY + timedelta(days=1)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name="Pilatesles",
        sport="Yoga",
        description='Les\n\n[garmin]\npilates "Pilatesles"\n\n- 60m',
        reason="r",
        author="athlete",
    )
    item = plan.item_family({"sport": "Yoga", "title": "Pilatesles"})
    assert item == "pilates"
    assert plan.item_family({"sport": "Yoga", "title": "Mobiliteit"}) == "mobility"
    _done(runtime, day, "pilates", "pilates-1")
    out = plan.plan(runtime.engine, Window(day, day), day + timedelta(days=1))
    (planned,) = [i for i in out["items"] if i["kind"] in plan.TRAINING_KINDS]
    assert planned["status"] in ("done", "changed")
    week = week_progress.week_progress(
        runtime.engine, day - timedelta(days=day.weekday()), day + timedelta(days=1)
    )
    rows = {s["family"] for s in week["sports"]}
    assert "core" in rows and "pilates" not in rows and "mobility" not in rows


def test_a_pilates_class_planned_as_strength_is_still_done_by_pilates(runtime) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=1)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name="Pilatesles",
        sport="WeightTraining",
        description='Les\n\n[garmin]\npilates "Pilatesles"\n\n- 60m',
        reason="r",
        author="athlete",
    )
    _done(runtime, day, "pilates", "pilates-1")
    out = plan.plan(runtime.engine, Window(day, day), day + timedelta(days=1))
    (item,) = [i for i in out["items"] if i["kind"] in plan.TRAINING_KINDS]
    assert item["status"] in ("done", "changed")  # shorter than planned: matched all the same
    assert item["done_by"][0]["id"].endswith("pilates-1")


# --- the portal ------------------------------------------------------------------------------


def test_the_builder_api_has_the_mobility_choice_and_saves_it(runtime) -> None:
    _plan(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    data = client.get("/api/plan/builder", headers=headers).json()["data"]
    assert data["choices"]["mobility"]["defaults"]["placement"] == "after_easy"
    saved = client.post(
        "/api/prefs",
        json={"changes": {"plan_builder": {"mobility": {"on": True, "placement": "rest_day"}}}},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    data = client.get("/api/plan/builder", headers=headers).json()["data"]
    assert data["settings"]["mobility"] == {"on": True, "placement": "rest_day"}
    refused = client.post(
        "/api/prefs",
        json={"changes": {"plan_builder": {"mobility": {"per_week": 9}}}},
        headers=headers,
    )
    assert refused.status_code == 400
