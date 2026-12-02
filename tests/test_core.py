"""Core and stability (#250): a builder option next to strength and mobility, a session library
from the knowledge base only, Garmin's strength type with flowing exercise steps, fixed core
moments and (when the method says so) strength sessions counting toward it, plan against
done, and the revision entry that names the method's defaults.

All names, dates and data are synthetic."""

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
    knowledge,
    plan,
    plan_builder,
    plan_model,
    plan_revision,
    workout_library,
    workout_method,
)
from vibesynergy.store.schema import plan_session

TODAY = date(2026, 11, 9)  # a Monday
RACE = date(2027, 3, 7)
CORE_IDS = ("core_anti_rotation", "core_hip_stability", "core_runner", "core_swimmer")


def _without_core(body: str) -> str:
    """The article as an install has it before the KB change: no [core…] tables."""
    head, sep, block = body.partition("```toml\n")
    toml, end, tail = block.rpartition("```")
    kept = re.split(r"(?m)^(?=\[)", toml)
    toml = "".join(t for t in kept if not t.startswith("[core"))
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


def _article(rt) -> str:
    return knowledge.get_article(rt.engine, workout_method.SLUG)["body_md"]


def _settings(rt, core: dict[str, Any] | None = None, **extra: Any) -> None:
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
                **({"core": core} if core is not None else {}),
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


def _core(week: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if s["sport"] == "core"]


def _draft(rt) -> dict[str, Any]:
    return plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)


def _flat(items):
    for item in items:
        yield item
        yield from _flat(item.get("workoutSteps") or [])


# --- the library: from the knowledge base only ----------------------------------------------


def test_the_seed_has_four_complete_core_sessions_on_garmins_strength_type() -> None:
    method = workout_method.seed_method()
    assert method.missing == []
    assert method.settings["core"] == {
        "per_week": 2,
        "minutes": 20,
        "placement": "after_easy",
        "strength_counts": False,
        "rotation": {
            "run": ["core_runner", "core_hip_stability", "core_anti_rotation"],
            "triathlon": [
                "core_runner",
                "core_swimmer",
                "core_hip_stability",
                "core_anti_rotation",
            ],
        },
    }
    for tid in CORE_IDS:
        for lang in ("nl", "en"):
            done = workout_library.render(tid, lang, method)
            assert (done["sport"], done["type"]) == ("core", "WeightTraining")
            assert done["load"] in ("easy", "moderate")
            block = garmin_strength.parse_block(done["text"])
            assert block is not None and block.sport == "core"
            # Complete on its own: every step has a duration or reps and its cue.
            for step in block.steps:
                assert step.label and (step.seconds or step.reps), (tid, step)
            garmin_strength.check_description(done["text"])
            assert done["text"].splitlines()[0].startswith(("Materiaal:", "Gear:"))
    # The length sets the rounds: one per round_minutes of the method.
    long = garmin_strength.parse_block(workout_library.render("core_runner", minutes=30)["text"])
    assert long and {s.sets for s in long.steps} == {3}


def test_an_article_without_core_has_no_core_and_no_seed_fallback(runtime) -> None:
    body = _without_core(_article(runtime))
    _set_method(runtime, body)
    method = workout_method.load(runtime.engine)
    assert not any(method.has(tid) for tid in CORE_IDS)
    assert "core" not in method.settings
    assert set(method.missing) == {"core", *CORE_IDS}
    assert not [t for t in workout_library.catalogue("nl", method) if t["sport"] == "core"]
    with pytest.raises(ValueError, match="not in the workout method yet"):
        workout_library.render("core_runner", "nl", method)
    # Leaving core out is no lint warning.
    assert workout_method.lint_body(body) == []


def test_a_partial_core_table_is_named_and_not_filled_in(runtime) -> None:
    body = _article(runtime)
    broken = body.replace("strength_counts = false\n", "", 1)
    broken = broken.replace('rotation = { run = ["core_runner"', 'rotation = { run = ["core_x"', 1)
    method = workout_method.from_body(broken, version=9)
    assert "core" not in method.settings
    assert "core.strength_counts" in method.missing
    assert "core.strength_counts" in workout_method.lint_body(broken)
    assert method.has("core_runner")


# --- the builder setting ---------------------------------------------------------------------


def test_the_core_setting_is_checked_and_defaults_come_from_the_method(runtime) -> None:
    assert plan_builder.validate({"core": {"on": True, "placement": "with_strength"}}) == {
        "core": {"on": True, "placement": "with_strength"}
    }
    for bad in ({"per_week": 8}, {"minutes": 4}, {"placement": "before_run"}, {"x": 1}, "on"):
        with pytest.raises(ValueError, match="core"):
            plan_builder.validate({"core": bad})
    _plan(runtime)
    info = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)
    assert info["settings"]["core"] == {"on": False}
    assert info["choices"]["core"] == {
        "placements": ["after_easy", "rest_day", "with_strength"],
        "defaults": {
            "per_week": 2,
            "minutes": 20,
            "placement": "after_easy",
            "strength_counts": False,
        },
    }


def test_switch_core_and_the_cli_keep_every_other_choice(runtime) -> None:
    _settings(runtime, {"on": False, "minutes": 25}, rest_days=[0])
    assert plan_builder.switch_core(runtime.settings.data_dir, True) == {"on": True, "minutes": 25}
    stored = prefs.load(runtime.settings.data_dir)["plan_builder"]
    assert stored["rest_days"] == [0] and stored["sport"] == "triathlon"
    result = CliRunner().invoke(cli_app, ["plan", "core", "off"])
    assert result.exit_code == 0, result.output
    assert prefs.load(runtime.settings.data_dir)["plan_builder"]["core"] == {
        "on": False,
        "minutes": 25,
    }
    assert "'per_week': 2" in result.output
    assert CliRunner().invoke(cli_app, ["plan", "core", "maybe"]).exit_code != 0


# --- placing core in the season --------------------------------------------------------------


def test_core_goes_after_easy_sessions_never_on_a_hard_or_race_day(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    plain = _draft(runtime)
    _settings(runtime, {"on": True})
    season = _draft(runtime)
    used = []
    for week in season["weeks"]:
        core = _core(week)
        for s in core:
            same_day = [
                x
                for x in week["sessions"]
                if x["date"] == s["date"] and x is not s and x["sport"] != "mobility"
            ]
            loads = {x.get("load") for x in same_day}
            assert "easy" in loads and "hard" not in loads and None not in loads, s
            assert s["date"] != season["race_date"]
            assert (s["placement"], s["minutes"]) == ("after_easy", 20)
            used.append(s["template"])
        assert len(core) <= 2
        assert len({s["date"] for s in core}) == len(core)
    # The method's rotation for a triathlon, the swimmer's round included, in turn.
    assert used[:4] == ["core_runner", "core_swimmer", "core_hip_stability", "core_anti_rotation"]
    # Core never counts against the week's hours, and never replaces a session.
    assert [w["hours"] for w in plain["weeks"]] == [w["hours"] for w in season["weeks"]]
    assert [len(w["sessions"]) for w in plain["weeks"]] == [
        len(w["sessions"]) - len(_core(w)) for w in season["weeks"]
    ]
    # The values from the method are named, so they can be changed.
    note = next(n for n in season["notes"] if n["kind"] == "core")
    assert (note["per_week"], note["minutes"], note["placement"]) == (2, 20, "after_easy")
    assert (
        "Core en stabiliteit: 2 keer per week, 20 minuten, na een rustige training"
        in (note["text"])
    )


def test_with_strength_and_rest_day_placements(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True, "placement": "with_strength", "per_week": 2, "minutes": 15})
    season = _draft(runtime)
    placed = 0
    for week in season["weeks"]:
        for s in _core(week):
            same_day = [x for x in week["sessions"] if x["date"] == s["date"]]
            assert any(x["sport"] == "strength" for x in same_day)
            others = [x for x in same_day if x["sport"] not in ("strength", "core")]
            hard_other = [x for x in others if x["load"] == "hard"]
            assert not hard_other and s["minutes"] == 15
            placed += 1
    assert placed
    # Every value chosen: nothing to name.
    assert not [n for n in season["notes"] if n["kind"] == "core"]
    _settings(runtime, {"on": True, "placement": "rest_day", "per_week": 1}, rest_days=[4])
    season = _draft(runtime)
    for week in season["weeks"][:-1]:
        core = _core(week)
        assert len(core) == 1
        assert date.fromisoformat(core[0]["date"]).weekday() == 4
        assert [s for s in week["sessions"] if s["date"] == core[0]["date"]] == core


def test_core_and_mobility_avoid_sharing_a_day_when_they_can(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True, "per_week": 1}, mobility={"on": True, "per_week": 1})
    season = _draft(runtime)
    for week in season["weeks"][:4]:
        days = {s["date"] for s in week["sessions"] if s["sport"] == "mobility"}
        assert not [s for s in _core(week) if s["date"] in days]


def test_a_fixed_pilates_moment_stands_for_one_core_session(runtime) -> None:
    _plan(runtime)
    pilates = {"day": 0, "kind": "pilates", "name": "Pilatesles", "minutes": 60}
    _settings(runtime, {"on": True, "per_week": 2})
    before = [len(_core(w)) for w in _draft(runtime)["weeks"]]
    _settings(runtime, {"on": True, "per_week": 2}, fixed=[pilates])
    weeks = _draft(runtime)["weeks"]
    after = [len(_core(w)) for w in weeks]
    assert sum(after) < sum(before)
    for week, n in zip(weeks[:-1], before[:-1], strict=True):
        assert len(_core(week)) == max(n - 1, 0) or len(_core(week)) <= 1
        # No core session on the class's day.
        assert not [s for s in _core(week) if date.fromisoformat(s["date"]).weekday() == 0]


def test_strength_sessions_count_when_the_method_says_so(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True, "per_week": 2})
    before = sum(len(_core(w)) for w in _draft(runtime)["weeks"])
    _set_method(
        runtime,
        _article(runtime).replace("strength_counts = false", "strength_counts = true", 1),
    )
    weeks = _draft(runtime)["weeks"]
    for week in weeks:
        strength = [s for s in week["sessions"] if s["sport"] == "strength"]
        assert len(_core(week)) <= max(2 - len(strength), 0)
    assert sum(len(_core(w)) for w in weeks) < before


def test_without_the_kb_rules_there_is_no_core_and_the_rule_is_named(runtime) -> None:
    _set_method(runtime, _without_core(_article(runtime)))
    _plan(runtime)
    _settings(runtime, {"on": True})
    season = _draft(runtime)
    assert not [s for w in season["weeks"] for s in _core(w)]
    missing = [n for n in season["notes"] if n["kind"] == "kb_rule_missing"]
    assert missing[-1]["rule"] == "core" and missing[-1]["article"] == "workout-method"
    assert "geen coresessies" in missing[-1]["text"]
    info = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)
    assert info["choices"]["core"]["defaults"] is None


def test_core_off_changes_nothing(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    season = _draft(runtime)
    assert not [s for w in season["weeks"] for s in _core(w)]
    assert not [n for n in season["notes"] if n["kind"] == "core"]


# --- applying: the revision, its entry and its notice ---------------------------------------


def test_apply_writes_core_sessions_in_their_own_slot_and_names_the_defaults(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True})
    out = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="Core aan",
        author="client:coach-runner",
        cause={"kind": "settings"},
        horizon_end=TODAY + timedelta(days=8),
    )
    with runtime.engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(plan_session.c.slot.like("core%"))
            ).mappings()
        ]
    assert rows
    first = min(rows, key=lambda r: r["date"])
    assert first["sport"] == "WeightTraining" and first["id"].endswith(":core")
    assert first["workout"]["template"]["id"] in CORE_IDS
    assert "sport core" in first["workout"]["garmin_block"]
    revision = plan_revision.get(runtime.engine, out["revision"])
    flag = next(f for f in revision["flags"] if f["kind"] == "core")
    assert flag["per_week"] == 2
    entry = plan_revision.entry(revision)
    assert "Core en stabiliteit: 2 keer per week, 20 minuten" in str(entry)
    text = alerts.plan_revision_text(revision, i18n.translator("nl"))
    assert "Core en stabiliteit: 2 keer per week, 20 minuten, na een rustige training" in text
    text = alerts.plan_revision_text(revision, i18n.translator("en"))
    assert "Core and stability: 2 a week, 20 minutes, after an easy session" in text


def test_a_planned_core_session_reaches_garmin_as_a_flowing_strength_workout(runtime) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=2)
    built = workout_library.render("core_anti_rotation", "nl", workout_method.load(runtime.engine))
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name=built["name"],
        sport="WeightTraining",
        slot="core",
        description=built["text"],
        reason="r",
        author="athlete",
    )
    (want,) = garmin_strength.desired(runtime.engine, TODAY, mark={}).values()
    workout = want["workout"]
    assert workout["sportType"] == {"sportTypeId": 5, "sportTypeKey": "strength_training"}
    assert want["name"].startswith(garmin_strength.TYPE_MARKS["strength_training"])
    every = list(_flat(workout["workoutSegments"][0]["workoutSteps"]))
    # The Pallof hold has no Garmin exercise: a timed step with its text.
    pallof = [s for s in every if "Pallof" in (s.get("description") or "")]
    assert pallof and all("category" not in s for s in pallof)
    exercises = {s.get("category") for s in every if s.get("category")}
    assert {"PLANK", "HIP_STABILITY", "HYPEREXTENSION"} <= exercises
    # A core round flows on: no lap-button pause between stations.
    assert not [
        s for s in every if (s.get("endCondition") or {}).get("conditionTypeKey") == "lap.button"
    ]


def test_the_block_takes_sport_core_as_its_first_line_only() -> None:
    block = garmin_strength.parse_block('[garmin]\nsport core\ntimed time=30s "Pallof"')
    assert block is not None and block.sport == "core"
    with pytest.raises(garmin_strength.BlockError, match="first line"):
        garmin_strength.parse_block('[garmin]\nPLANK/PLANK time=30s "Plank"\nsport core')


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
                    moving_s=1200.0,
                )
            ],
            source="garmin",
            raw_item_id=stored.id,
        )
    unify.rebuild(rt.engine)


def _planned_core(rt, day: date) -> None:
    built = workout_library.render("core_runner", "nl", workout_method.load(rt.engine))
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name=built["name"],
        sport="WeightTraining",
        slot="core",
        description=built["text"],
        reason="r",
        author="athlete",
    )


@pytest.mark.parametrize("done_sport", ["core", "pilates", "strength_training"])
def test_a_core_pilates_or_strength_activity_does_a_planned_core_session(
    runtime, done_sport
) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=1)
    _planned_core(runtime, day)
    _done(runtime, day, done_sport, f"{done_sport}-1")
    out = plan.plan(runtime.engine, Window(day, day), day + timedelta(days=1))
    (item,) = [i for i in out["items"] if i["kind"] in plan.TRAINING_KINDS]
    assert item["sport"] == "core"
    assert item["status"] in ("done", "changed"), item
    assert item["done_by"][0]["id"].endswith(f"{done_sport}-1")


def test_a_yoga_activity_does_not_do_a_planned_core_session(runtime) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=1)
    _planned_core(runtime, day)
    _done(runtime, day, "yoga", "yoga-1")
    out = plan.plan(runtime.engine, Window(day, day), day + timedelta(days=1))
    (item,) = [i for i in out["items"] if i["kind"] in plan.TRAINING_KINDS]
    assert item["status"] == "missed"


# --- the portal ------------------------------------------------------------------------------


def test_the_builder_api_has_the_core_choice_and_saves_it(runtime) -> None:
    _plan(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    data = client.get("/api/plan/builder", headers=headers).json()["data"]
    assert data["choices"]["core"]["defaults"]["placement"] == "after_easy"
    saved = client.post(
        "/api/prefs",
        json={"changes": {"plan_builder": {"core": {"on": True, "placement": "with_strength"}}}},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    data = client.get("/api/plan/builder", headers=headers).json()["data"]
    assert data["settings"]["core"] == {"on": True, "placement": "with_strength"}
    refused = client.post(
        "/api/prefs",
        json={"changes": {"plan_builder": {"core": {"placement": "before_run"}}}},
        headers=headers,
    )
    assert refused.status_code == 400
