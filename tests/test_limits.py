"""Limits (#332): lasting conditions the athlete trains around, next to the complaints.

One free text is the limit; VibeSynergy reads it ("Understood as …"), the athlete corrects
it by changing the wording and the AI coach by correcting the reading; every change is kept
with the plan revision it caused; ended limits stay. The builder and the workout library
leave out what a limit excludes. All texts, names and dates are made up.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import anyio
import pytest
from alembic import command
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import create_engine, inspect, select, text
from strength_kb import seed_strength

from vibesynergy.i18n import Translator
from vibesynergy.mcp import roles
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    coach,
    garmin_strength,
    limits,
    plan_builder,
    plan_changes,
    plan_model,
    plan_revision,
    workout_library,
    workout_method,
)
from vibesynergy.store import db
from vibesynergy.store.schema import athlete_limit_change, plan_session

TODAY = date(2026, 11, 9)  # a Monday
RACE = date(2027, 3, 7)
PORTAL = {"x-vibesynergy": "portal"}


# --- reading the athlete's words ------------------------------------------------------------


def test_the_parser_reads_exercises_sports_dates_and_kind() -> None:
    jumping = limits.parse("No jumping while the knee is sore", TODAY)
    assert jumping["exercises"] == [
        {
            "label": "jumping",
            "action": "exclude",
            "code": "PLYO",
            "said": "No jumping while the knee is sore",
        }
    ]
    assert jumping["sports"] == [] and jumping["until"] is None and not jumping["temporary"]

    pressing = limits.parse("no overhead pressing for now, my shoulder needs rest", TODAY)
    assert pressing["exercises"][0]["code"] == "SHOULDER_PRESS"
    assert pressing["temporary"] and pressing["until"] is None

    # A kind of training (trail) pauses nothing: the AI coach reads it; the date is read.
    trail = limits.parse("no trail runs until the end of January, I prefer the road", TODAY)
    assert trail["sports"] == [] and trail["exercises"] == []
    assert trail["until"] == "2027-01-31" and trail["kind"] == "preference"

    # Dutch, a sport pause (only suggested: the parser never pauses a sport by itself), a
    # date without a year (the next one) and advised.
    swim = limits.parse("geen zwemmen tot 15 maart, advies van de fysio", TODAY)
    assert swim["sports"] == [] and swim["suggested_sports"] == ["swim"]
    assert swim["until"] == "2027-03-15" and swim["kind"] == "advised"
    assert "waits for your confirmation" in limits.understood(swim)

    # "only" takes care, "no" leaves out; for n weeks gives the end.
    mixed = limits.parse("no box jumps, lunges only half depth for 3 weeks", TODAY)
    actions = {e["code"]: e["action"] for e in mixed["exercises"]}
    assert actions == {"PLYO": "exclude", "LUNGE": "adjust"}
    assert mixed["until"] == (TODAY + timedelta(days=21)).isoformat()


# Words that look like a limit but ask nothing the parser may act on: no sport is paused or
# suggested and no exercise left out, except what is named as the instruction itself.
@pytest.mark.parametrize(
    ("words", "excluded", "suggested"),
    [
        ("geen hardlopen op asfalt", set(), []),
        ("ik wil niet stoppen met hardlopen", set(), []),
        ("not more than 3 runs a week", set(), []),
        ("no running in the dark", set(), []),
        ("geen hardlopen in de ochtend", set(), []),
        ("zonder hartslagband hardlopen", set(), []),
        ("liever niet fietsen in de regen", set(), []),
        ("no swimming in cold water", set(), []),
        ("no gym on weekdays", set(), []),
        ("no running before 1 march", set(), ["run"]),  # an end date, as a suggestion
        ("don't run after strength training", set(), []),
        ("no problem with running, just no jumps", {"PLYO"}, []),  # the jumps are the ask
        ("geen pijn bij hardlopen, wel bij squats", set(), []),
        ("no running two days in a row", set(), []),  # not "rows"
    ],
)
def test_the_parser_leaves_conditions_and_other_noes_alone(words, excluded, suggested) -> None:
    reading = limits.parse(words, TODAY)
    assert reading["sports"] == []
    assert reading["suggested_sports"] == suggested
    assert {e["code"] for e in reading["exercises"] if e["action"] == "exclude"} == excluded
    if suggested:
        assert reading["until"] == "2027-02-28"  # "before 1 March": until the day before


def test_a_qualifier_narrows_an_exercise_to_care_never_to_more() -> None:
    method_exercises = [
        {"code": "DEADLIFT/ROMANIAN_DEADLIFT", "label": "Romanian deadlift"},
        {"code": "DEADLIFT/BARBELL_DEADLIFT", "label": "Deadlift"},
        {"code": "SQUAT/GOBLET_SQUAT", "label": "Goblet squat"},
        {"code": "SQUAT/BARBELL_BACK_SQUAT", "label": "Back squat"},
    ]

    def run(words: str) -> tuple[list[str], list[dict[str, Any]]]:
        reading = limits.parse(words, TODAY)
        rule = {"id": "lim_x", "text": words, "exercises": reading["exercises"]}
        kept, changed = limits.filter_exercises(method_exercises, [rule])
        return [e["code"] for e in kept], changed

    kept, changed = run("no deadlift from the floor")
    assert "DEADLIFT/ROMANIAN_DEADLIFT" in kept and not changed[0]["dropped"]
    kept, changed = run("no squats with a barbell, goblet is fine")
    assert "SQUAT/GOBLET_SQUAT" in kept and "SQUAT/BARBELL_BACK_SQUAT" in kept
    assert changed[0]["adjusted"] == ["Back squat"]  # the goblet squat is left alone
    # Unsure (a condition after it): take care, not leave out.
    assert limits.parse("geen squats bij pijn", TODAY)["exercises"][0]["action"] == "adjust"
    # Named without a request: nothing.
    assert limits.parse("I love squats", TODAY)["exercises"] == []


def test_understood_as_in_both_languages() -> None:
    reading = limits.parse("no box jumps, lunges only half depth until 1-2-2027", TODAY)
    assert limits.understood(reading) == (
        "Leave out jumping; take care with lunges; until 01-02-2027"
    )
    assert limits.understood(reading, Translator("nl")) == (
        "Laat springen weg; let op bij uitvalspassen; tot 01-02-2027"
    )
    nothing = limits.parse("I'd rather train in the morning", TODAY)
    assert "AI coach reads your words" in limits.understood(nothing)


def test_a_corrected_reading_is_checked() -> None:
    with pytest.raises(ValueError, match="Garmin exercise code"):
        limits.check_reading({"exercises": [{"code": "box jumps", "action": "exclude"}]})
    with pytest.raises(ValueError, match=r"reading\.sports"):
        limits.check_reading({"sports": ["trail"]})
    with pytest.raises(ValueError, match="unknown fields"):
        limits.check_reading({"severity": 3})
    ok = limits.check_reading(
        {"exercises": [{"label_contains": "box", "action": "exclude"}], "until": "2027-01-01"}
    )
    assert ok["temporary"] and ok["exercises"][0]["label"] == "box"


# --- add, change, end, with history ---------------------------------------------------------


def test_add_change_and_end_keep_every_version(runtime) -> None:
    engine = runtime.engine
    saved = limits.add(engine, "No jumping while the knee is sore", author="portal", today=TODAY)
    ident = saved["limit"]["id"]
    assert saved["limit"]["read_by"] == "parser" and saved["how"] == "added"

    changed = limits.change(
        engine, ident, author="client:made-up-app", today=TODAY, text="No jumping, no lunges"
    )
    assert changed["how"] == "changed"
    assert {e["code"] for e in changed["limit"]["reading"]["exercises"]} == {"PLYO", "LUNGE"}

    # The AI coach corrects the reading; the text stays the source.
    corrected = limits.change(
        engine,
        ident,
        author="client:coach-runner",
        today=TODAY,
        reading={"exercises": [{"code": "PLYO", "label": "jumping", "action": "exclude"}]},
        reason="lunges are fine with care, said the athlete",
    )
    assert corrected["limit"]["read_by"] == "ai"
    assert corrected["limit"]["text"] == "No jumping, no lunges"
    # Nothing new: no history row.
    assert (
        limits.change(engine, ident, author="portal", today=TODAY, text="No jumping, no lunges")[
            "change_id"
        ]
        is None
    )

    ended = limits.end(engine, ident, author="portal", today=TODAY + timedelta(days=30))
    item = ended["limit"]
    assert item["status"] == "ended" and item["ended_on"] == "2026-12-09"
    actions = [h["action"] for h in item["history"]]
    assert actions == ["end", "reading", "change", "add"]  # newest first
    change_row = item["history"][2]
    assert change_row["old_text"] == "No jumping while the knee is sore"
    assert change_row["new_text"] == "No jumping, no lunges"
    assert change_row["author"] == "client:made-up-app"
    # Ended stays, and cannot be changed or ended again.
    assert [i["id"] for i in limits.listing(engine, TODAY)] == [ident]
    assert limits.active_rows(engine) == []
    with pytest.raises(ValueError, match="has ended"):
        limits.change(engine, ident, author="portal", today=TODAY, text="again")
    with pytest.raises(ValueError, match="already ended"):
        limits.end(engine, ident, author="portal", today=TODAY)


def test_an_advised_limit_ended_early_asks_who_cleared_it(runtime) -> None:
    saved = limits.add(
        runtime.engine, "no runs until 1 March, my physio's advice", author="portal", today=TODAY
    )
    ident = saved["limit"]["id"]
    with pytest.raises(ValueError, match="who cleared it"):
        limits.end(runtime.engine, ident, author="portal", today=TODAY)
    done = limits.end(runtime.engine, ident, author="portal", today=TODAY, reason="my own decision")
    assert done["limit"]["end_reason"] == "my own decision"


def test_a_limit_shapes_only_its_period(runtime) -> None:
    saved = limits.add(runtime.engine, "no swimming for 2 weeks", author="portal", today=TODAY)
    # A sport pause read from the words does nothing until the athlete confirms it.
    assert limits.paused_sports(limits.active_rows(runtime.engine), TODAY) == {}
    confirmed = limits.change(
        runtime.engine, saved["limit"]["id"], author="portal", today=TODAY, confirm_sports=True
    )
    assert confirmed["limit"]["reading"]["sports"] == ["swim"]
    assert confirmed["limit"]["history"][0]["action"] == "confirm" and confirmed["reshapes"]
    # A new wording that still asks for it keeps the confirmed pause.
    reworded = limits.change(
        runtime.engine,
        saved["limit"]["id"],
        author="portal",
        today=TODAY,
        text="no swimming for 2 weeks please",
    )
    assert reworded["limit"]["reading"]["sports"] == ["swim"]
    rows = limits.active_rows(runtime.engine)
    assert "swim" in limits.paused_sports(rows, TODAY + timedelta(days=3))
    assert limits.paused_sports(rows, TODAY + timedelta(days=15)) == {}
    assert limits.paused_sports(rows, TODAY - timedelta(days=1)) == {}
    later = limits.get(runtime.engine, saved["limit"]["id"], TODAY + timedelta(days=15))
    assert later["past_until"] is True


# --- the workout library and the builder -----------------------------------------------------


def _strength_template(method) -> tuple[str, dict[str, Any]]:
    for template in workout_library.TEMPLATES:
        if template.sport == "strength" and method.has(template.id):
            codes = [e["code"] for e in method.values(template.id).get("exercises") or []]
            if any(c.startswith("SQUAT/") for c in codes):
                return template.id, workout_library.defaults(template.id, method)
    raise AssertionError("the seed has a strength workout with a squat")


def test_render_leaves_out_an_excluded_exercise_and_says_why() -> None:
    method = workout_method.seed_method()
    template, params = _strength_template(method)
    plain = workout_library.render(template, "nl", method, **params)
    assert "SQUAT/" in plain["text"] and "limits" not in plain
    rules = [
        {
            "id": "lim_x",
            "text": "geen squats",
            "exercises": [{"code": "SQUAT", "label": "squats", "action": "exclude"}],
        }
    ]
    limited = workout_library.render(template, "nl", method, limits=rules, **params)
    assert "SQUAT/" not in limited["text"]
    assert "Aangepast voor je beperking: zonder " in limited["text"]
    assert limited["limits"][0]["dropped"]
    assert limits.touched(limited["text"]) and not limits.touched(plain["text"])
    # A more specific rule to take care with keeps that one exercise.
    keep = next(
        e["code"]
        for e in method.values(template).get("exercises")
        if e["code"].startswith("SQUAT/")
    )
    rules[0]["exercises"].append(
        {"code": keep, "label": "that squat", "action": "adjust", "said": "only to knee height"}
    )
    careful = workout_library.render(template, "en", method, limits=rules, **params)
    assert keep in careful["text"] and "take care with" in careful["text"]
    # The athlete's words on that exercise's own step, and in the workout's line.
    (step,) = [line for line in careful["text"].splitlines() if line.startswith(keep)]
    assert "only to knee height" in step
    assert "(“only to knee height”)" in careful["text"]


def test_the_cue_is_the_instruction_that_names_the_exercise_never_the_complaint() -> None:
    complaint = "My lower back gets stiff after long days at the desk"
    words = (
        f"{complaint}. No deadlift from the floor. "
        "RDL only to knee height, back neutral and slow on the way down."
    )
    reading = limits.parse(words, TODAY)
    rule = {"id": "lim_x", "text": words, "exercises": reading["exercises"]}
    method_exercises = [
        {"code": "DEADLIFT/ROMANIAN_DEADLIFT", "label": "Romanian deadlift"},
        {"code": "DEADLIFT/BARBELL_DEADLIFT", "label": "Deadlift"},
        {"code": "PLANK/PLANK", "label": "Plank"},
    ]
    kept, _changed = limits.filter_exercises(method_exercises, [rule])
    steps = {e["code"]: e["label"] for e in kept}
    rdl = steps["DEADLIFT/ROMANIAN_DEADLIFT"]
    assert "only to knee height, back neutral and slow on the way down" in rdl
    assert "…" not in rdl
    assert "from the floor" in steps["DEADLIFT/BARBELL_DEADLIFT"]
    assert steps["PLANK/PLANK"] == "Plank"
    assert not any(complaint.casefold() in label.casefold() for label in steps.values())
    assert not any("desk" in e.get("said", "") for e in reading["exercises"])
    # Cut, when ever needed, at a word and not in it.
    long = limits.short("word " * 60)
    assert len(long) <= limits.SAID_MAX and long.endswith("word…")


# The complaint names the exercise too (the shape that slipped through, #332): made up.
COMPLAINT_SHAPES = (
    (
        "en",
        "My lower back gets stiff after heavy deadlifts and long days at the desk.",
        "No deadlift from the floor.",
        "RDL only to knee height, back neutral and slow on the way down.",
    ),
    (
        "nl",
        "Mijn onderrug wordt stijf na zware deadlifts en lange dagen achter het bureau.",
        "Geen deadlift vanaf de vloer.",
        "RDL alleen tot kniehoogte, rug neutraal en rustig naar beneden.",
    ),
)
METHOD_DEADLIFTS = [
    {"code": "DEADLIFT/ROMANIAN_DEADLIFT", "label": "Romanian deadlift"},
    {"code": "DEADLIFT/BARBELL_DEADLIFT", "label": "Deadlift"},
]


@pytest.mark.parametrize(("lang", "complaint", "floor", "rdl"), COMPLAINT_SHAPES)
def test_a_complaint_naming_the_exercise_is_never_its_cue(lang, complaint, floor, rdl) -> None:
    words = f"{complaint} {floor} {rdl}"
    reading = limits.parse(words, TODAY)
    said = {e["code"]: e["said"] for e in reading["exercises"]}
    assert said == {
        "DEADLIFT": floor.rstrip("."),
        "DEADLIFT/ROMANIAN_DEADLIFT": rdl.rstrip("."),
    }
    rule = {"id": "lim_x", "text": words, "exercises": reading["exercises"]}
    kept, changed = limits.filter_exercises(METHOD_DEADLIFTS, [rule])
    steps = {e["code"]: e["label"] for e in kept}
    assert steps["DEADLIFT/ROMANIAN_DEADLIFT"] == f"Romanian deadlift: {rdl.rstrip('.')}"
    assert steps["DEADLIFT/BARBELL_DEADLIFT"] == f"Deadlift: {floor.rstrip('.')}"
    (line,) = limits.workout_lines(changed, lang)
    assert complaint.rstrip(".") not in line and "…" not in line
    assert rdl.rstrip(".") in line and floor.rstrip(".") in line


@pytest.mark.parametrize(("lang", "complaint", "floor", "rdl"), COMPLAINT_SHAPES)
def test_a_stored_reading_with_the_complaint_glued_on_renders_clean(
    lang, complaint, floor, rdl
) -> None:
    """A reading stored before the fix ("<complaint>; <instruction>") renders without the
    complaint, so a re-render cleans the sessions without reading the words again."""
    glued = [
        {
            "code": "DEADLIFT/ROMANIAN_DEADLIFT",
            "action": "adjust",
            "said": f"{complaint.rstrip('.')}; {rdl.rstrip('.')}",
        },
        {
            "code": "DEADLIFT",
            "action": "adjust",
            "said": f"{complaint.rstrip('.')}; {floor.rstrip('.')}",
        },
    ]
    kept, changed = limits.filter_exercises(
        METHOD_DEADLIFTS, [{"id": "lim_x", "text": "t", "exercises": glued}]
    )
    steps = {e["code"]: e["label"] for e in kept}
    assert steps["DEADLIFT/ROMANIAN_DEADLIFT"] == f"Romanian deadlift: {rdl.rstrip('.')}"
    assert steps["DEADLIFT/BARBELL_DEADLIFT"] == f"Deadlift: {floor.rstrip('.')}"
    assert not any(complaint.rstrip(".") in x for x in limits.workout_lines(changed, lang))


def test_a_cue_too_long_drops_whole_clauses_and_keeps_the_one_naming_the_exercise() -> None:
    other = "No deadlift from the floor, not even with a light bar or a trap bar or kettlebells"
    rdl = "RDL only to knee height, back neutral and slow on the way down, three seconds"
    rules = [
        {
            "id": "lim_a",
            "text": "a",
            "exercises": [{"code": "DEADLIFT", "action": "adjust", "said": other}],
        },
        {
            "id": "lim_b",
            "text": "b",
            "exercises": [{"code": "DEADLIFT/ROMANIAN_DEADLIFT", "action": "adjust", "said": rdl}],
        },
    ]
    assert len(f"{other}; {rdl}") > limits.SAID_MAX
    kept, _changed = limits.filter_exercises(METHOD_DEADLIFTS[:1], rules)
    assert kept[0]["label"] == f"Romanian deadlift: {rdl}"  # whole, and only the RDL one
    # An AI coach's short reading that names no exercise stays as it is.
    assert limits.instructions("keep the back neutral, slow") == ["keep the back neutral, slow"]
    assert limits.instructions("My back is stiff after heavy deadlifts; RDL only light") == [
        "RDL only light"
    ]


def test_a_long_limit_shows_its_instruction_not_its_start() -> None:
    method = workout_method.seed_method()
    template, params = _strength_template(method)
    words = "My physio and I talked for a long time about my knee and my plans. " * 4
    words += "No squats."
    reading = limits.parse(words, TODAY)
    rules = [{"id": "lim_x", "text": words, "exercises": reading["exercises"]}]
    out = workout_library.render(template, "en", method, limits=rules, **params)
    (line,) = [x for x in out["text"].splitlines() if x.startswith("Adjusted for your limit")]
    assert "(“No squats”)" in line and "My physio" not in line and len(line) < 240


def test_a_workout_with_no_exercise_left_is_dropped_never_empty(runtime) -> None:
    method = workout_method.seed_method()
    template, params = _strength_template(method)
    codes = {e["code"].split("/")[0] for e in method.values(template).get("exercises") or []}
    rules = [
        {
            "id": "lim_x",
            "text": "nothing of it",
            "exercises": [{"code": c, "label": c, "action": "exclude"} for c in codes],
        }
    ]
    with pytest.raises(workout_library.EmptiedByLimits):
        workout_library.render(template, "nl", method, limits=rules, **params)
    reading = {"exercises": rules[0]["exercises"]}
    assert any("leaves no exercise" in w for w in limits.conflicts(runtime.engine, reading))


def _settings(rt) -> None:
    seed_strength(rt)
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
            }
        },
    )


def _sessions(season: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for w in season["weeks"] for s in w["sessions"]]


def test_the_builder_leaves_out_an_excluded_exercise_and_a_paused_sport(runtime) -> None:
    _settings(runtime)
    before = _sessions(plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY))
    strength = [s for s in before if s["sport"] == "strength"]
    assert strength and any("SQUAT/" in s["description"] for s in strength)
    assert any(s["sport"] == "swim" for s in before)

    limits.add(runtime.engine, "no squats or lunges", author="portal", today=TODAY)
    until = TODAY + timedelta(days=28)
    # Suggested only: the swims stay until the athlete confirms the pause.
    swim = limits.add(
        runtime.engine, f"no swimming until {until.isoformat()}", author="portal", today=TODAY
    )
    unconfirmed = _sessions(plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY))
    assert any(s["sport"] == "swim" and date.fromisoformat(s["date"]) <= until for s in unconfirmed)
    limits.change(
        runtime.engine, swim["limit"]["id"], author="portal", today=TODAY, confirm_sports=True
    )
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    after = _sessions(season)
    for s in after:
        if s["sport"] == "strength":
            assert "SQUAT/" not in s["description"] and "LUNGE/" not in s["description"]
            assert "Aangepast voor je beperking" in s["description"]
    swims = [date.fromisoformat(s["date"]) for s in after if s["sport"] == "swim"]
    assert swims and min(swims) > until  # paused for the period only
    assert any(n["kind"] == "limit" for n in season["notes"])


# --- the plan follows: one revision with cause, undo and the history's link ------------------


def _plan(rt) -> str:
    return plan_model.create_plan(
        rt.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 20),
        reason="new season",
        author="athlete",
    )["plan_id"]


def _strength_rows(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.status == "planned", plan_session.c.sport == "WeightTraining"
                )
            ).mappings()
            if not (r["slot"] or "").startswith("core")
        ]


def test_a_new_limit_is_one_revision_with_undo(runtime) -> None:
    _settings(runtime)
    _plan(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="client:coach-runner",
        cause={"kind": "build"},
        horizon_end=TODAY + timedelta(days=8),
    )
    assert any("SQUAT/" in plan_model.session_text(r) for r in _strength_rows(runtime))

    saved = limits.add(runtime.engine, "no squats", author="portal", today=TODAY)
    followed = limits.follow(runtime, saved, author="portal", today=TODAY)
    assert followed and followed["revision"] and not followed.get("error")
    rows = _strength_rows(runtime)
    assert rows and not any("SQUAT/" in plan_model.session_text(r) for r in rows)
    revision = plan_revision.get(runtime.engine, followed["revision"])
    assert revision["cause"]["kind"] == "limit"
    assert "Limit added" in revision["cause"]["text"] or "Beperking" in revision["cause"]["text"]
    assert revision["author"] == "athlete"  # never an agreement a later revision keeps
    with runtime.engine.connect() as conn:
        linked = conn.execute(
            select(athlete_limit_change.c.revision).where(
                athlete_limit_change.c.id == saved["change_id"]
            )
        ).scalar()
    assert linked == followed["revision"]

    # Undo brings the squats back, and takes the limit back with it (a history row), so a
    # later rebuild does not leave them out again.
    undone = plan_revision.revert(
        runtime.engine, followed["revision"], author="athlete", today=TODAY, reason="undo"
    )
    assert undone["limits"] == [saved["limit"]["id"]]
    assert any("SQUAT/" in plan_model.session_text(r) for r in _strength_rows(runtime))
    after = limits.get(runtime.engine, saved["limit"]["id"], TODAY)
    assert after["status"] == "ended" and after["history"][0]["action"] == "undo"
    assert after["history"][0]["revision"] == followed["revision"]
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="rebuild",
        author="client:coach-runner",
        cause={"kind": "build"},
        horizon_end=TODAY + timedelta(days=8),
    )
    assert any("SQUAT/" in plan_model.session_text(r) for r in _strength_rows(runtime))

    # A new limit, then ended: the sessions are built as the method has them again and the
    # workout line goes.
    plan_revision_count = len(plan_revision.latest(runtime.engine, limit=50))
    again = limits.add(runtime.engine, "no squats now", author="portal", today=TODAY)
    limits.follow(runtime, again, author="portal", today=TODAY)
    assert not any("SQUAT/" in plan_model.session_text(r) for r in _strength_rows(runtime))
    ended = limits.end(runtime.engine, again["limit"]["id"], author="portal", today=TODAY)
    limits.follow(runtime, ended, author="portal", today=TODAY)
    rows = _strength_rows(runtime)
    assert any("SQUAT/" in plan_model.session_text(r) for r in rows)
    assert not any(limits.touched(plan_model.session_text(r)) for r in rows)
    assert len(plan_revision.latest(runtime.engine, limit=50)) > plan_revision_count


def test_undo_of_a_changed_limit_restores_its_old_words(runtime) -> None:
    _settings(runtime)
    _plan(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="client:coach-runner",
        cause={"kind": "build"},
        horizon_end=TODAY + timedelta(days=8),
    )
    saved = limits.add(runtime.engine, "no planks", author="portal", today=TODAY)
    ident = saved["limit"]["id"]
    changed = limits.change(runtime.engine, ident, author="portal", today=TODAY, text="no squats")
    followed = limits.follow(runtime, changed, author="portal", today=TODAY)
    assert followed and followed["revision"]
    plan_revision.revert(runtime.engine, followed["revision"], author="athlete", today=TODAY)
    back = limits.get(runtime.engine, ident, TODAY)
    assert back["status"] == "active" and back["text"] == "no planks"
    assert [e["code"] for e in back["reading"]["exercises"]] == ["PLANK"]


def test_follow_names_the_limit_in_the_cause(runtime) -> None:
    saved = limits.add(runtime.engine, "no planks", author="portal", today=TODAY)
    from vibesynergy.coach_runner import replan

    cause = replan.cause_of(runtime, {"limits": {"added": [saved["limit"]["id"]]}})
    assert cause["kind"] == "limit" and "no planks" in cause["text"]
    # Without a plan there is nothing to revise, and the limit stands.
    out = plan_changes.follow(
        runtime, limits={"added": [saved["limit"]["id"]]}, author="athlete", today=TODAY
    )
    assert out["revision"] is None


def test_the_replan_fingerprint_sees_a_limit_and_its_end(runtime) -> None:
    from vibesynergy.coach_runner import replan

    before = limits.fingerprint(runtime.engine, TODAY)
    saved = limits.add(
        runtime.engine, "no swimming for 1 week", author="portal", today=TODAY, confirm_sports=True
    )
    now = limits.fingerprint(runtime.engine, TODAY)
    found = replan.limit_changes(before, now)
    assert found == {"added": [saved["limit"]["id"]], "sports": [saved["limit"]["id"]]}
    later = limits.fingerprint(runtime.engine, TODAY + timedelta(days=9))
    assert replan.limit_changes(now, later)["ended"] == [saved["limit"]["id"]]


# --- portal ------------------------------------------------------------------------------------


def test_the_complaints_page_shows_limits_understood_and_correctable(runtime) -> None:
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    added = api.post(
        "/api/diary/limit?lang=nl",
        json={"text": "Geen springen zolang mijn knie zeurt"},
        headers=PORTAL,
    )
    assert added.status_code == 200, added.text
    item = added.json()["data"]
    assert item["understood"].startswith("Laat springen weg")
    # Corrected by changing the wording: read again.
    changed = api.post(
        f"/api/diary/limit/{item['id']}?lang=nl",
        json={"action": "change", "text": "Geen springen en geen uitvalspassen"},
        headers=PORTAL,
    )
    assert changed.status_code == 200, changed.text
    assert "uitvalspassen" in changed.json()["data"]["understood"]
    page = api.get("/api/injuries", params={"lang": "nl"}).json()["data"]
    (listed,) = [x for x in page["limits"] if x["id"] == item["id"]]
    assert [h["action"] for h in listed["history"]] == ["change", "add"]
    assert listed["history"][0]["author"] == "portal"
    # A sport pause read from the words waits for one tap.
    swim = api.post(
        "/api/diary/limit?lang=nl", json={"text": "geen zwemmen voor 2 weken"}, headers=PORTAL
    ).json()["data"]
    assert swim["reading"]["suggested_sports"] == ["swim"] and swim["reading"]["sports"] == []
    tapped = api.post(
        f"/api/diary/limit/{swim['id']}?lang=nl", json={"action": "confirm"}, headers=PORTAL
    )
    assert tapped.status_code == 200, tapped.text
    assert tapped.json()["data"]["reading"]["sports"] == ["swim"]
    ended = api.post(f"/api/diary/limit/{item['id']}", json={"action": "end"}, headers=PORTAL)
    assert ended.status_code == 200 and ended.json()["data"]["status"] == "ended"
    empty = api.post("/api/diary/limit", json={"text": "  "}, headers=PORTAL)
    assert empty.status_code == 400


PUBLIC = "server.example.ts.net"


def test_a_share_link_with_write_access_writes_limits_named_in_the_history(runtime) -> None:
    from dataclasses import replace

    from vibesynergy.api.app import create_app
    from vibesynergy.portal import share
    from vibesynergy.portal.share import Share
    from vibesynergy.runtime import Runtime

    for pages in (("injuries",), ("diary",)):
        writer = Share("y", "physio", pages, can_write=True)
        assert writer.allows("POST", "/diary/limit")
        assert writer.allows("POST", "/diary/limit/lim_1")
        reader = Share("z", "physio", pages, can_write=False)
        assert not reader.allows("POST", "/diary/limit")
    settings = replace(runtime.settings, server={"public_url": f"https://{PUBLIC}"})
    rt = Runtime.open(settings)
    try:
        client = TestClient(create_app(rt, with_mcp=False), base_url=f"https://{PUBLIC}")
        headers = {"x-vibesynergy": "portal", "origin": f"https://{PUBLIC}"}
        code, _ = share.create(rt.engine, "Physio", ["injuries"], can_write=False)
        refused = client.post(
            f"/vibesynergy/share/{code}/api/diary/limit",
            json={"text": "no planks"},
            headers=headers,
        )
        assert refused.status_code == 403
        code, link = share.create(rt.engine, "Physio", ["injuries"], can_write=True)
        base = f"/vibesynergy/share/{code}"
        added = client.post(f"{base}/api/diary/limit", json={"text": "no planks"}, headers=headers)
        assert added.status_code == 200, added.text
        item = added.json()["data"]
        ended = client.post(
            f"{base}/api/diary/limit/{item['id']}", json={"action": "end"}, headers=headers
        )
        assert ended.status_code == 200, ended.text
        (listed,) = limits.listing(rt.engine, TODAY)
        link_id = link["id"] if isinstance(link, dict) else link
        assert [h["author"] for h in listed["history"]] == [f"share:{link_id}"] * 2
        assert listed["history"][0]["author_name"] == "Physio"
    finally:
        rt.close()


# --- MCP: rights like the injury log, and the move out of coach memory ----------------------


def _call(rt, client: str, scopes: frozenset[str], tool: str, **arguments):
    async def go():
        tokens = set_connection(client, scopes=scopes, label=f"App {client}")
        try:
            async with Client(build_server(rt)) as session:
                return await session.call_tool(tool, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _data(result) -> dict:
    assert not result.is_error, result.content[0].text
    return result.structured_content["data"]


def test_mcp_limit_rights_own_and_primary_direct_advisory_proposes(runtime) -> None:
    from vibesynergy.query import plan_proposals

    roles.set_role(runtime.engine, "oa-advisor", roles.ADVISORY)
    roles.set_role(runtime.engine, "oa-primary", roles.PRIMARY)
    roles.set_role(runtime.engine, "oa-own", roles.OWN)
    diary = frozenset({"read", "diary.write"})
    read_only = _call(
        runtime, "oa-reader", frozenset({"read"}), "vibesynergy_limit_add", text="no planks"
    )
    assert read_only.is_error and "isn't allowed" in read_only.content[0].text

    # The athlete's own agent and the primary AI coach write at once, named in the history.
    added = _data(_call(runtime, "oa-own", diary, "vibesynergy_limit_add", text="no planks"))
    assert added["understood"].startswith("Leave out planks")
    lunges = _data(_call(runtime, "oa-primary", diary, "vibesynergy_limit_add", text="no lunges"))
    assert lunges["status"] == "active"
    assert lunges["history"][0]["author"] == "client:oa-primary"

    # The primary corrects the reading at once, also one that asks less.
    loosening = {"exercises": [], "until": (TODAY + timedelta(days=1)).isoformat()}
    changed = _data(
        _call(
            runtime,
            "oa-primary",
            diary,
            "vibesynergy_limit_change",
            limit_id=lunges["id"],
            reading=loosening,
        )
    )
    assert changed["read_by"] == "ai" and changed["reading"]["exercises"] == []
    history = limits.get(runtime.engine, lunges["id"], TODAY)["history"]
    assert history[0]["action"] == "reading" and history[0]["author"] == "client:oa-primary"
    assert history[0]["old_reading"]["exercises"]  # the old reading is kept
    ended = _data(
        _call(runtime, "oa-primary", diary, "vibesynergy_limit_end", limit_id=added["id"])
    )
    assert ended["status"] == "ended"

    # An advisory AI coach: a proposal, nothing written until the athlete approves it.
    held = _data(_call(runtime, "oa-advisor", diary, "vibesynergy_limit_add", text="no burpees"))
    assert held["status"] == "waiting" and held["written"] is False
    assert held["proposal"]["summary"]["action"] == "limit_add"
    assert "no burpees" not in [x["text"] for x in limits.listing(runtime.engine, TODAY)]
    held_change = _data(
        _call(
            runtime,
            "oa-advisor",
            diary,
            "vibesynergy_limit_change",
            limit_id=lunges["id"],
            reading={"exercises": []},
        )
    )
    assert held_change["status"] == "waiting"
    assert plan_proposals.approve(runtime, held["proposal_id"])["status"] == "approved"
    assert "no burpees" in [x["text"] for x in limits.listing(runtime.engine, TODAY)]

    listed = _data(_call(runtime, "oa-reader", frozenset({"read"}), "vibesynergy_limits"))
    assert listed["limits"][0]["history"][0]["author"].startswith("client:")
    injuries = _data(_call(runtime, "oa-reader", frozenset({"read"}), "vibesynergy_injuries"))
    assert {x["text"] for x in injuries["limits"]} >= {"no lunges", "no burpees"}
    state = _data(_call(runtime, "oa-reader", frozenset({"read"}), "vibesynergy_coach_state"))
    assert lunges["id"] in [x["id"] for x in state["limits"]]


def test_an_approved_limit_starts_on_the_athletes_own_day(runtime, monkeypatch) -> None:
    from vibesynergy.core import timeutil
    from vibesynergy.query import plan_proposals

    zones: list[str] = []

    def local_day(zone: str) -> date:
        zones.append(zone)
        return date(2027, 1, 1)  # already the next day where he lives

    monkeypatch.setattr(timeutil, "today_in", local_day)
    roles.set_role(runtime.engine, "oa-advisor", roles.ADVISORY)
    held = _data(
        _call(
            runtime,
            "oa-advisor",
            frozenset({"read", "diary.write"}),
            "vibesynergy_limit_add",
            text="no planks",
        )
    )
    plan_proposals.approve(runtime, held["proposal_id"])
    (item,) = limits.listing(runtime.engine, TODAY)
    assert item["started_on"] == "2027-01-01"
    assert runtime.settings.timezone in zones


def test_a_limit_agreed_in_the_chat_applies_with_undo_when_the_app_may(runtime) -> None:
    from vibesynergy.query import chat_approval

    _settings(runtime)
    _plan(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="client:coach-runner",
        cause={"kind": "build"},
        horizon_end=TODAY + timedelta(days=8),
    )
    roles.set_role(runtime.engine, "oa-advisor", roles.ADVISORY)
    diary = frozenset({"read", "diary.write"})
    agreed = {"athlete_confirmed": True, "confirmation": "yes, leave out squats"}
    # The setting off: a proposal, with the reason.
    held = _data(
        _call(runtime, "oa-advisor", diary, "vibesynergy_limit_add", text="no squats", **agreed)
    )
    assert held["status"] == "waiting" and held["held_because"] == ["setting_off"]
    assert limits.listing(runtime.engine, TODAY) == []
    # Words that are no yes: still a proposal.
    assert chat_approval.blockers(
        runtime,
        "vibesynergy_limit_add",
        {"text": "no squats"},
        confirmation="maybe later",
        today=TODAY,
        horizon=(TODAY, TODAY + timedelta(days=8)),
    ) == ["not_yes"]
    chat_approval.set_enabled(runtime.engine, "oa-advisor", True)
    done = _data(
        _call(
            runtime,
            "oa-advisor",
            diary,
            "vibesynergy_limit_add",
            text="no squats",
            idempotency_key="k-1",
            **agreed,
        )
    )
    assert done["status"] == "applied" and done["written"] is True
    (item,) = limits.listing(runtime.engine, TODAY)
    assert item["status"] == "active" and item["history"][0]["author"] == "client:oa-advisor"
    revision = item["history"][0]["revision"]
    assert revision and done["undo"]["call"]["tool"] == "vibesynergy_plan_revision_revert"
    # Undo reverts the revision it caused, which takes the limit back too.
    chat_approval.undo(runtime, done["change_id"])
    after = limits.get(runtime.engine, item["id"], TODAY)
    assert after["status"] == "ended" and after["history"][0]["action"] == "undo"


def test_a_coach_memory_item_moves_into_limits_word_for_word(runtime) -> None:
    words = "No overhead pressing; my shoulder prefers it"
    coach.memory_write(
        runtime.engine,
        "add",
        reason="the athlete said so",
        actor="client:made-up-coach",
        kind="preference",
        text=words,
    )
    item = coach.state(runtime.engine, "context")["active"]["payload"]["constraints"][0]
    # An advisory AI coach may not move it, and coach.write is needed.
    roles.set_role(runtime.engine, "oa-advisor", roles.ADVISORY)
    refused = _call(
        runtime,
        "oa-advisor",
        frozenset({"read", "coach.write", "diary.write"}),
        "vibesynergy_limit_from_memory",
        item_id=item["id"],
        apply=True,
    )
    assert refused.is_error and "Refused by this connection's role" in refused.content[0].text
    # The primary AI coach may (shown here without applying it).
    roles.set_role(runtime.engine, "oa-primary", roles.PRIMARY)
    preview = _call(
        runtime,
        "oa-primary",
        frozenset({"read", "coach.write", "diary.write"}),
        "vibesynergy_limit_from_memory",
        item_id=item["id"],
    )
    assert _data(preview)["applied"] is False
    roles.set_role(runtime.engine, "oa-own", roles.OWN)
    no_scope = _call(
        runtime,
        "oa-own",
        frozenset({"read", "diary.write"}),
        "vibesynergy_limit_from_memory",
        item_id=item["id"],
    )
    assert no_scope.is_error and "isn't allowed" in no_scope.content[0].text
    full = frozenset({"read", "coach.write", "diary.write"})
    shown = _data(
        _call(runtime, "oa-own", full, "vibesynergy_limit_from_memory", item_id=item["id"])
    )
    assert shown["applied"] is False and limits.listing(runtime.engine, TODAY) == []
    moved = _data(
        _call(
            runtime, "oa-own", full, "vibesynergy_limit_from_memory", item_id=item["id"], apply=True
        )
    )
    assert moved["applied"] and moved["limit"]["text"] == words
    assert moved["limit"]["origin"] == f"memory:{item['id']}"
    assert moved["limit"]["history"][0]["action"] == "from_memory"
    after = coach.state(runtime.engine, "context")["active"]["payload"]["constraints"]
    assert [r["active"] for r in after if r["id"] == item["id"]] == [False]
    again = _call(
        runtime, "oa-own", full, "vibesynergy_limit_from_memory", item_id=item["id"], apply=True
    )
    assert again.is_error


# --- migration ---------------------------------------------------------------------------------


def test_migration_0085_creates_and_drops_the_limit_tables(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    try:
        db.upgrade(engine, "0084")
        assert "athlete_limit" not in inspect(engine).get_table_names()
        db.upgrade(engine, "0085")
        tables = set(inspect(engine).get_table_names())
        assert {"athlete_limit", "athlete_limit_change"} <= tables
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM athlete_limit")).scalar() == 0
        cfg = db._alembic_config()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "0084")
        tables = set(inspect(engine).get_table_names())
        assert not {"athlete_limit", "athlete_limit_change"} & tables
    finally:
        engine.dispose()


def test_an_interrupted_move_from_memory_finishes_on_the_next_call(runtime) -> None:
    coach.memory_write(
        runtime.engine,
        "add",
        reason="the athlete said so",
        actor="client:made-up-coach",
        kind="preference",
        text="no planks",
    )
    item = coach.state(runtime.engine, "context")["active"]["payload"]["constraints"][0]
    # The limit was written, then the move stopped before the memory item was retired.
    limits.add(
        runtime.engine, "no planks", author="cli", today=TODAY, origin=f"memory:{item['id']}"
    )
    done = limits.from_memory(runtime.engine, item["id"], author="cli", today=TODAY)
    assert done["applied"] and done.get("completed")
    assert len(limits.listing(runtime.engine, TODAY)) == 1  # not added twice
    after = coach.state(runtime.engine, "context")["active"]["payload"]["constraints"]
    assert [r["active"] for r in after if r["id"] == item["id"]] == [False]
    with pytest.raises(ValueError, match="already"):
        limits.from_memory(runtime.engine, item["id"], author="cli", today=TODAY)


# --- a limit with an empty reading reaches every strength, core and swim session (#736) -------

CUE_WORDS = "keep it calm while my sleep is poor"


def test_an_unread_limit_is_a_cue_on_strength_core_and_swim_sessions_only() -> None:
    method = workout_method.seed_method()
    rule = [{"id": "lim_x", "text": CUE_WORDS, "exercises": [], "cue": True}]
    seen = set()
    for template in workout_library.TEMPLATES:
        if not method.has(template.id):
            continue
        params = workout_library.defaults(template.id, method)
        plain = workout_library.render(template.id, "en", method, **params)
        done = workout_library.render(template.id, "en", method, limits=rule, **params)
        if template.sport in ("strength", "core", "swim"):
            seen.add(template.sport)
            assert f"Adjusted for your limit: keep this in mind: “{CUE_WORDS}”." in done["text"]
            assert limits.touched(done["text"]) and done["limits"][0]["cue"] == CUE_WORDS
            assert done["seconds"] == plain["seconds"]
        else:
            assert done["text"] == plain["text"] and "limits" not in done
    assert seen == {"strength", "core", "swim"}
    nl = workout_library.render("swim_endurance", "nl", method, limits=rule)
    assert f"Aangepast voor je beperking: houd dit in gedachten: “{CUE_WORDS}”." in nl["text"]


def test_a_limit_with_a_reading_is_no_cue_and_an_ended_one_leaves_none(runtime) -> None:
    read = limits.add(runtime.engine, "no squats", author="portal", today=TODAY)["limit"]
    empty = limits.add(runtime.engine, CUE_WORDS, author="portal", today=TODAY)["limit"]
    rules = limits.exercise_rules(limits.active_rows(runtime.engine), TODAY)
    assert [r["id"] for r in rules if r.get("cue")] == [empty["id"]]
    assert any(r["id"] == read["id"] and not r.get("cue") for r in rules)
    limits.end(runtime.engine, empty["id"], author="portal", today=TODAY)
    assert not [
        r for r in limits.exercise_rules(limits.active_rows(runtime.engine), TODAY) if r.get("cue")
    ]


def test_the_builder_puts_an_unread_limit_on_every_light_and_swim_session(runtime) -> None:
    _settings(runtime)
    limits.add(runtime.engine, CUE_WORDS, author="portal", today=TODAY)
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    sessions = _sessions(season)
    cued = [s for s in sessions if s["sport"] in ("strength", "core", "swim")]
    assert cued and all(CUE_WORDS in s["description"] for s in cued)
    assert not [
        s for s in sessions if s["sport"] in ("run", "ride") and CUE_WORDS in s["description"]
    ]
    assert any(n["kind"] == "limit" and "aandachtspunt" in n["text"] for n in season["notes"])


def test_an_unread_limit_reaches_the_stored_sessions_and_leaves_with_its_end(runtime) -> None:
    _settings(runtime)
    _plan(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="client:coach-runner",
        cause={"kind": "build"},
        horizon_end=TODAY + timedelta(days=8),
    )
    saved = limits.add(runtime.engine, CUE_WORDS, author="portal", today=TODAY)
    assert limits.follow(runtime, saved, author="portal", today=TODAY)
    rows = _strength_rows(runtime)
    assert rows and all(CUE_WORDS in plan_model.session_text(r) for r in rows)
    ended = limits.end(runtime.engine, saved["limit"]["id"], author="portal", today=TODAY)
    limits.follow(runtime, ended, author="portal", today=TODAY)
    assert not any(limits.touched(plan_model.session_text(r)) for r in _strength_rows(runtime))


def test_an_excluded_exercise_with_a_substitute_is_swapped_in_build_and_rerender() -> None:
    method = workout_method.seed_method()
    template, params = _strength_template(method)
    rules = [
        {
            "id": "lim_s",
            "text": "no squats, a synthetic curl instead",
            "exercises": [
                {
                    "code": "SQUAT",
                    "label": "squats",
                    "action": "exclude",
                    "instead": {"code": "LEG_CURL/LEG_CURL", "label": "Machine leg curl"},
                }
            ],
        }
    ]
    plain = workout_library.render(template, "en", method, **params)
    swapped = workout_library.render(template, "en", method, limits=rules, **params)
    assert "SQUAT/" not in swapped["text"]
    assert "LEG_CURL/LEG_CURL" in swapped["text"]
    # Several squats in the method become one substitute, never the same exercise twice.
    assert swapped["text"].count("LEG_CURL/LEG_CURL sets=") == 1
    assert plain["text"].count(" sets=") > swapped["text"].count(" sets=") >= 1
    assert "swapped Machine leg curl (" in swapped["text"]  # the caution line stays
    assert limits.touched(swapped["text"])
    item = swapped["limits"][0]
    assert item["swapped"] and len(item["swapped"]) == 1  # the other squats are left out
    # A second limit that excludes the substitute too leaves the exercise out.
    rules.append(
        {
            "id": "lim_t",
            "text": "no leg curl",
            "exercises": [{"code": "LEG_CURL", "label": "leg curl", "action": "exclude"}],
        }
    )
    both = workout_library.render(template, "en", method, limits=rules, **params)
    assert "SQUAT/" not in both["text"] and "LEG_CURL/LEG_CURL" not in both["text"]


def test_a_substitute_is_checked_and_shown_in_the_reading() -> None:
    reading = limits.check_reading(
        {
            "exercises": [
                {
                    "code": "PUSH_UP",
                    "label": "push-ups",
                    "action": "exclude",
                    "instead": {
                        "code": "BENCH_PRESS/KETTLEBELL_CHEST_PRESS",
                        "label": "Machine press",
                    },
                }
            ]
        }
    )
    assert reading["exercises"][0]["instead"]["label"] == "Machine press"
    assert "Machine press instead of push-ups" in limits.understood(reading)
    with pytest.raises(ValueError):
        limits.check_reading(
            {"exercises": [{"code": "PUSH_UP", "action": "adjust", "instead": {"code": "A/B"}}]}
        )
    with pytest.raises(ValueError):
        limits.check_reading(
            {"exercises": [{"code": "PUSH_UP", "action": "exclude", "instead": {"code": "bad"}}]}
        )


def test_a_limit_with_a_substitute_rewrites_the_planned_strength_sessions(runtime) -> None:
    _settings(runtime)
    _plan(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="client:coach-runner",
        cause={"kind": "build"},
        horizon_end=TODAY + timedelta(days=8),
    )
    saved = limits.add(runtime.engine, "no squats", author="portal", today=TODAY)
    changed = limits.change(
        runtime.engine,
        saved["limit"]["id"],
        author="client:coach-runner",
        today=TODAY,
        reading={
            "exercises": [
                {
                    "code": "SQUAT",
                    "label": "squats",
                    "action": "exclude",
                    "instead": {"code": "LEG_CURL/LEG_CURL", "label": "Machine leg curl"},
                }
            ]
        },
    )
    followed = limits.follow(runtime, changed, author="portal", today=TODAY)
    assert followed and followed["revision"] and not followed.get("error")
    texts = [plan_model.session_text(r) for r in _strength_rows(runtime)]
    assert texts and not any("SQUAT/" in t for t in texts)
    assert any("LEG_CURL/LEG_CURL" in t for t in texts)


PRESS = "BENCH_PRESS/KETTLEBELL_CHEST_PRESS"


def _rule(code: str, action: str, **extra) -> dict:
    return {"code": code, "label": code.lower(), "action": action, **extra}


def _limit(ident: str, *rules: dict) -> dict:
    return {"id": ident, "text": "made-up", "exercises": list(rules)}


NO_PUSH_UP = _limit(
    "lim_p", _rule("PUSH_UP", "exclude", instead={"code": PRESS, "label": "Machine press"})
)
PUSH_UP = {"code": "PUSH_UP/PUSH_UP", "label": "Push-up"}


def test_a_substitute_that_a_limit_allows_by_name_is_used() -> None:
    """The most specific rule decides about the substitute too."""
    other = _limit("lim_b", _rule("BENCH_PRESS", "exclude"), _rule(PRESS, "allow"))
    kept, _ = limits.filter_exercises([PUSH_UP], [NO_PUSH_UP, other])
    assert [e["code"] for e in kept] == [PRESS]
    strict = _limit("lim_b", _rule("BENCH_PRESS", "exclude"))
    assert limits.filter_exercises([PUSH_UP], [NO_PUSH_UP, strict])[0] == []


def test_a_substitute_carries_the_instruction_of_another_limit() -> None:
    light = _limit("lim_l", _rule("BENCH_PRESS", "adjust", said="use a light weight"))
    (kept,), changed = limits.filter_exercises([PUSH_UP], [NO_PUSH_UP, light])
    assert kept["code"] == PRESS and kept["label"] == "Machine press: use a light weight"
    by_id = {c["id"]: c for c in changed}
    assert by_id["lim_p"]["swapped"] == ["Machine press (Push-up)"]
    assert by_id["lim_l"]["adjusted"] == ["Machine press"]
    assert by_id["lim_l"]["said"] == ["use a light weight"]


def test_a_substitute_already_in_the_workout_is_not_added_in_either_order() -> None:
    press = {"code": PRESS, "label": "Chest press", "sets": 3}
    for order in ([PUSH_UP, press], [press, PUSH_UP]):
        kept, _ = limits.filter_exercises(order, [NO_PUSH_UP])
        assert kept == [press]


def test_a_quote_in_a_substitute_or_instruction_keeps_the_watch_block_readable() -> None:
    method = workout_method.seed_method()
    template, params = _strength_template(method)
    swap = {"code": "LEG_CURL/LEG_CURL", "label": 'Curl on 12" bench \\'}
    rule = _limit("lim_q", _rule("SQUAT", "exclude", instead=swap))
    done = workout_library.render(template, "en", method, limits=[rule], **params)
    block = garmin_strength.parse_block(done["text"])
    assert block is not None
    assert "Curl on 12' bench /" in {step.label for step in block.steps}


def test_a_library_session_an_ai_coach_writes_keeps_to_the_limits(runtime) -> None:
    from vibesynergy.query import plan_concepts

    _plan(runtime)
    day = (date.today() + timedelta(days=3)).isoformat()
    limits.add(runtime.engine, "no planks", author="portal", today=date.today())
    session = {"date": day, "template_id": "core_runner", "template_params": {"minutes": 20}}

    async def write():
        async with Client(build_server(runtime)) as client:
            return await client.call_tool(
                "vibesynergy_plan_session_set", {"reason": "r", **session}
            )

    done = anyio.run(write)
    ident = _data(done)["session_id"]
    with runtime.engine.connect() as conn:
        row = conn.execute(select(plan_session).where(plan_session.c.id == ident)).mappings().one()
    items, _, _ = plan_concepts.parse_items(
        runtime.engine, sessions=[session], weeks=None, targets=None
    )
    for text_ in (plan_model.session_text(dict(row)), items[0]["description"]):
        assert "Aangepast voor je beperking" in text_ and "PLANK/" not in text_
