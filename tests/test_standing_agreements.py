"""Standing agreements: an exercise instead of another one and variation, in every session the
app builds, now and after every rebuild, until the athlete changes or stops them. Made-up data."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from vibesynergy.query import (
    limits,
    plan_builder,
    plan_changes,
    plan_model,
    plan_revision,
    standing_agreements,
    workout_library,
    workout_method,
    workout_rerender,
)
from vibesynergy.store.schema import plan_revision as revision_table
from vibesynergy.store.schema import plan_session

TODAY = date(2031, 1, 1)  # a Wednesday
MONDAY = date(2031, 1, 6)
SQUAT, THRUST = "SQUAT/BARBELL_BACK_SQUAT", "HIP_RAISE/BARBELL_HIP_THRUST_WITH_BENCH"
RDL = "DEADLIFT/ROMANIAN_DEADLIFT"
SINGLE = "DEADLIFT/SINGLE_LEG_ROMANIAN_DEADLIFT_WITH_DUMBBELL"
START = "2031-01-06"


def _choice(**more: Any) -> dict[str, Any]:
    swap = {"id": "a1", "replace": RDL, "with": SINGLE, "weeks": "all", "from": START, **more}
    return standing_agreements.validate({"swaps": [swap]})


def _method(choice: dict[str, Any], **more: Any) -> Any:
    method = standing_agreements.with_choice(None, workout_method.load(None), choice)
    for key, value in more.items():
        setattr(method.agreements, key, value)
    return method


def _render(method: Any, template: str, day: date, **params: Any) -> dict[str, Any]:
    return workout_library.render(template, "en", method, on=day, **params)


def _codes(text: str) -> list[str]:
    block = text.split("[garmin]\n")[1].split("\n\n")[0].split("\n")
    return [line.split(" ")[0] for line in block if "/" in line.split(" ")[0]]


def test_a_swap_takes_the_place_with_its_own_dose_and_changes_nothing_else() -> None:
    plain = _render(workout_method.load(None), "strength_mt_b", MONDAY)
    done = _render(_method(_choice()), "strength_mt_b", MONDAY)
    assert f'{SINGLE} sets=3 reps=8 side=both rest=90s "Single-leg' in done["text"]
    before, after = _codes(plain["text"]), _codes(done["text"])
    assert [SINGLE if c == RDL else c for c in before] == after
    assert [(a["was"].split()[0], a["now"].split()[0]) for a in done["agreed"]] == [(RDL, SINGLE)]
    assert workout_rerender.stamp(done, workout_method.load(None), "en")["agreed"]


def test_a_swap_only_in_one_workout_from_its_day_and_with_the_athletes_dose() -> None:
    method = _method(_choice(workouts=["strength_mt_b"], sets=2, reps=6, side="both", rest_s=60))
    assert (
        f"{SINGLE} sets=2 reps=6 side=both rest=60s"
        in (_render(method, "strength_mt_b", MONDAY)["text"])
    )
    assert RDL in _render(method, "strength_mt_a", MONDAY)["text"]
    assert RDL in _render(method, "strength_mt_b", MONDAY - timedelta(days=1))["text"]


def test_every_other_week_counts_from_the_week_it_starts() -> None:
    method = _method(_choice(weeks="other", **{"from": "2031-01-08"}))
    days = [date(2031, 1, 9) + timedelta(weeks=n) for n in range(4)]
    assert [SINGLE in _render(method, "strength_sm", d)["text"] for d in days] == [
        True,
        False,
        True,
        False,
    ]


def test_a_limit_or_missing_equipment_keeps_the_new_exercise_out() -> None:
    row = {"id": "l1", "text": "No deadlifts on one leg", "start": TODAY, "end": None}
    rule = {"code": SINGLE, "label": "single-leg", "action": "exclude", "said": ""}
    rows = [{**row, "status": "active", "reading": {"exercises": [rule]}}]
    if not limits.exercise_rules(rows, MONDAY):  # the stored row's own day fields
        rows = [{**rows[0], "from_date": TODAY, "until": None}]
    assert limits.exercise_rules(rows, MONDAY)
    assert RDL in _render(_method(_choice(), limits=rows), "strength_mt_b", MONDAY)["text"]
    method = _method(_choice())
    method.equipment = {"off": ["dumbbells"]}
    text = _render(method, "strength_mt_b", MONDAY)["text"]
    assert RDL in text
    assert SINGLE not in text


def test_an_exercise_that_is_in_the_workout_already_does_not_come_twice() -> None:
    codes = _codes(_render(_method(_choice(**{"with": THRUST})), "strength_mt_b", MONDAY)["text"])
    assert codes.count(THRUST) == 1
    assert RDL in codes


def test_the_setting_says_what_is_wrong() -> None:
    for wrong, says in (
        ({"with": RDL}, "same"),
        ({"with": "DEADLIFT/MADE_UP"}, "Garmin"),
        ({"weeks": "sometimes"}, "weeks"),
        ({"from": "soon"}, "date"),
        ({"reps": 5, "time": "30s"}, "not both"),
        ({"sets": 0}, "sets"),
    ):
        with pytest.raises(ValueError, match=says):
            _choice(**wrong)
    one = _choice()["swaps"][0]
    with pytest.raises(ValueError, match="already"):
        standing_agreements.validate({"swaps": [one, {**one, "id": "a2", "with": THRUST}]})
    # Another workout, or the other weeks, is no clash.
    both = [
        {**one, "workouts": ["strength_mt_a"]},
        {**one, "id": "a2", "workouts": ["strength_sm"]},
    ]
    assert len(standing_agreements.validate({"swaps": both})["swaps"]) == 2
    turns = [
        {**one, "weeks": "other"},
        {**one, "id": "a2", "with": THRUST, "weeks": "other", "from": "2031-01-13"},
    ]
    assert len(standing_agreements.validate({"swaps": turns})["swaps"]) == 2


def _vary(kind: str, **more: Any) -> Any:
    return _method(standing_agreements.validate({"vary": {kind: START}}), **more)


def test_variation_stays_in_its_group_and_two_sessions_take_turns() -> None:
    method = _vary("strength")
    table = method.settings[workout_method.VARIATION]
    group = {e["code"]: g["id"] for g in table["groups"] for e in g["exercises"]}
    seen: dict[str, set[bool]] = {"strength_mt_a": set(), "strength_mt_b": set()}
    for week in range(20):
        day = MONDAY + timedelta(weeks=week)
        single = {}
        for template in seen:
            plain = _codes(_render(workout_method.load(None), template, day)["text"])
            codes = _codes(_render(method, template, day)["text"])
            changed = [(a, b) for a, b in zip(plain, codes, strict=True) if a != b]
            assert len(changed) <= table["most"]
            assert len(set(codes)) == len(codes)
            assert all(group[a] == group[b] for a, b in changed)
            single[template] = SINGLE in codes
            seen[template].add(SINGLE in codes)
    assert all(found == {True, False} for found in seen.values())


@pytest.mark.parametrize("kind", ["core", "mobility"])
def test_every_light_workout_keeps_its_functions_and_reads(kind: str) -> None:
    method, plain = _vary(kind), workout_method.load(None)
    table = method.settings[workout_method.VARIATION]
    group = {e["code"]: g["id"] for g in table["groups"] for e in g["exercises"]}
    turned = 0
    for template in [t for t in method.templates if t.startswith(f"{kind}_")]:
        for week in range(0, 8):
            day = MONDAY + timedelta(weeks=week)
            before = _codes(_render(plain, template, day)["text"])
            after = _codes(_render(method, template, day)["text"])
            assert [group.get(c, c) for c in before] == [group.get(c, c) for c in after]
            turned += before != after
    assert turned


def test_nothing_new_and_heavy_starts_shortly_before_a_race() -> None:
    race = MONDAY + timedelta(weeks=10)
    quiet = [(race - timedelta(days=28), race)]
    method = _vary("strength", quiet=quiet)

    def legs(day: date) -> list[str]:
        table = method.settings[workout_method.VARIATION]
        heavy = {e["code"] for g in table["groups"] if g["loaded"] for e in g["exercises"]}
        return [c for c in _codes(_render(method, "strength_mt_a", day)["text"]) if c in heavy]

    assert len({tuple(legs(quiet[0][0] + timedelta(days=n))) for n in range(29)}) == 1


def test_the_first_week_of_a_new_heavy_exercise_has_fewer_sets() -> None:
    method = _vary("strength")
    days = [MONDAY + timedelta(weeks=n) for n in range(12)]
    lines = [
        next(
            (x for x in _render(method, "strength_mt_b", d)["text"].split("\n") if SINGLE in x), ""
        )
        for d in days
    ]
    found = [x for x in lines if x]
    assert "sets=2" in found[0]
    assert "sets=3" in found[1]


def test_a_heavy_exercise_stays_its_own_number_of_weeks() -> None:
    method = _vary("strength")
    groups = method.settings[workout_method.VARIATION]["groups"]
    heavy = {e["code"]: g for g in groups if g["loaded"] for e in g["exercises"]}
    days = [MONDAY + timedelta(weeks=n, days=1) for n in range(48)]
    seen = [
        {c for c in _codes(_render(method, "strength_mt_a", d)["text"]) if c in heavy} for d in days
    ]
    turns = [n for n in range(1, 48) if seen[n] != seen[n - 1]]
    weeks = min(g["weeks"] for g in heavy.values())
    assert turns and all(n % weeks == 0 for n in turns)


def test_a_limit_in_the_other_language_keeps_the_exercise_out() -> None:
    names = standing_agreements.names(None, {SINGLE})[SINGLE]
    member = standing_agreements._member(workout_method.load(None), SINGLE)
    dutch = (member.get("label") or names)["nl"]
    rule = {"label_contains": dutch, "action": "exclude", "said": ""}
    rows = [
        {"id": "l1", "text": "x", "from_date": TODAY, "until": None, "status": "active"}
        | {"start": TODAY, "end": None, "reading": {"exercises": [rule]}}
    ]
    assert limits.exercise_rules(rows, MONDAY)
    text = _render(_method(_choice(), limits=rows), "strength_mt_b", MONDAY)["text"]
    assert SINGLE not in text


def test_what_garmins_name_says_an_exercise_is_done_with_counts_as_equipment() -> None:
    from vibesynergy.query.workouts import _load_catalog

    known = workout_method.load(None).settings[workout_method.STRENGTH_KIT]["needs"]
    code = next(
        f"{a}/{b}"
        for a, b in sorted(_load_catalog()[0])
        if a == "SQUAT" and "BARBELL" in b and f"{a}/{b}" not in known
    )
    method = _method(_choice(**{"with": code}))
    assert code in _render(method, "strength_mt_b", MONDAY)["text"]
    method.equipment = {"off": ["barbell"]}
    assert code not in _render(method, "strength_mt_b", MONDAY)["text"]


# --- the plan ----------------------------------------------------------------------------------


@pytest.fixture
def plan(runtime, monkeypatch):
    from vibesynergy.coach_runner import replan

    monkeypatch.setattr(replan, "queue_now", lambda *a, **k: pytest.fail("no replan for this"))
    engine = runtime.engine
    plan_id = plan_model.create_plan(
        engine,
        name="Made up",
        start=date(2030, 12, 30),
        end=date(2031, 3, 30),
        reason="test",
        author="test",
    )["plan_id"]
    method = workout_method.load(engine)
    sessions = []
    for week in range(4):
        for day, template in ((1, "strength_mt_a"), (3, "strength_mt_b")):
            when = MONDAY + timedelta(weeks=week, days=day)
            done = workout_library.render(template, "en", method, on=when)
            sessions.append(
                {
                    "id": f"{plan_id}:{when}:strength",
                    "date": when,
                    "name": done["name"],
                    "sport": "WeightTraining",
                    "description": done["text"],
                    "slot": "strength",
                    "template": workout_rerender.stamp(done, method, "en"),
                }
            )
    plan_revision.apply(
        engine,
        reason="made",
        author="client:coach-runner",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=date(2031, 3, 30),
        plan_id=plan_id,
        sessions=sessions,
    )
    return plan_id


def _rows(rt: Any) -> dict[date, dict[str, Any]]:
    with rt.engine.connect() as conn:
        return {r["date"]: dict(r) for r in conn.execute(select(plan_session)).mappings()}


def _texts(rt: Any) -> dict[date, str]:
    return {d: plan_model.session_text(r) for d, r in _rows(rt).items()}


CHANGE = {"set": {"replace": "Romanian deadlift", "with": SINGLE, "workouts": ["strength_mt_b"]}}


def test_a_new_agreement_is_shown_first_then_followed_and_undone_in_one_step(runtime, plan) -> None:
    before = _texts(runtime)
    data_dir = runtime.settings.data_dir
    shown = standing_agreements.preview(runtime.engine, data_dir, CHANGE, TODAY)
    assert shown["changed"] == 4
    assert {s["date"] for s in shown["sessions"]} == {
        (MONDAY + timedelta(weeks=n, days=3)).isoformat() for n in range(4)
    }
    assert [c["kind"] for c in shown["considerations"]] == ["differs"]
    assert _texts(runtime) == before
    assert standing_agreements.chosen(data_dir) == {}

    done = standing_agreements.save(runtime, CHANGE, TODAY)
    assert done["changed"] == 4
    after = _texts(runtime)
    for day, text in after.items():
        assert (SINGLE in text) == (day.weekday() == 3)
        if day.weekday() != 3:
            assert text == before[day]
    plan_revision.revert(runtime.engine, done["revision"], author="athlete", today=TODAY)
    assert standing_agreements.restore(runtime.engine, data_dir, done["revision"])
    assert _texts(runtime) == before
    assert standing_agreements.chosen(data_dir).get("swaps") in (None, [])


def test_stopping_puts_the_methods_exercise_back(runtime, plan) -> None:
    before = _texts(runtime)
    done = standing_agreements.save(runtime, CHANGE, TODAY)
    ident = done["swaps"][0]["id"]
    changed = {**done["swaps"][0], "weeks": "other"}
    changed = {k: v for k, v in changed.items() if not k.endswith("_name")}
    standing_agreements.save(runtime, {"set": changed}, TODAY)
    thursdays = [t for d, t in sorted(_texts(runtime).items()) if d.weekday() == 3]
    # From tomorrow, so counted from this week: the second and fourth week have it.
    assert [SINGLE in t for t in thursdays] == [False, True, False, True]
    standing_agreements.save(runtime, {"stop": ident}, TODAY)
    assert _texts(runtime) == before
    assert not any(standing_agreements.of_session(r) for r in _rows(runtime).values())


def test_a_session_written_by_hand_follows_once_and_keeps_what_the_athlete_put_back(
    runtime, plan
) -> None:
    day = MONDAY + timedelta(days=3)
    row = _rows(runtime)[day]
    own = f'My own words.\n\n[garmin]\n{RDL} sets=4 reps=6 weight=50kg "Deadlift"\n\n- 20m free'

    def write(text: str) -> None:
        plan_model.set_session(
            runtime.engine,
            session_id=row["id"],
            day=day,
            name="My own session",
            sport="WeightTraining",
            description=text,
            author="athlete",
            reason="my own",
        )

    write(own)
    every = {"set": {"replace": RDL, "with": SINGLE}}
    done = standing_agreements.save(runtime, every, TODAY)
    text = _texts(runtime)[day]
    assert f"{SINGLE} sets=4 reps=8 side=both" in text
    assert "My own words." in text
    # He puts the old one back: another agreement later leaves his session alone.
    write(own)
    standing_agreements.save(
        runtime, {"set": {"replace": "CORE/INCHWORM", "with": "SQUAT/GOBLET_SQUAT"}}, TODAY
    )
    assert RDL in _texts(runtime)[day]
    standing_agreements.save(runtime, {"stop": done["swaps"][0]["id"]}, TODAY)
    assert RDL in _texts(runtime)[day]


def test_a_hand_written_session_gets_its_own_line_back(runtime, plan) -> None:
    day = MONDAY + timedelta(days=3)
    plan_model.set_session(
        runtime.engine,
        session_id=_rows(runtime)[day]["id"],
        day=day,
        name="My own session",
        sport="WeightTraining",
        description=f'[garmin]\n{RDL} sets=4 reps=6 weight=50kg "Deadlift"\n\n- 20m free',
        author="athlete",
        reason="my own",
    )
    done = standing_agreements.save(runtime, {"set": {"replace": RDL, "with": SINGLE}}, TODAY)
    assert SINGLE in _texts(runtime)[day]
    standing_agreements.save(runtime, {"stop": done["swaps"][0]["id"]}, TODAY)
    assert f"{RDL} sets=4 reps=6 weight=50kg" in _texts(runtime)[day]


def test_an_exercise_put_back_for_one_day_stays(runtime, plan) -> None:
    day = MONDAY + timedelta(days=3)
    row, before = _rows(runtime)[day], _texts(runtime)[day]
    done = standing_agreements.save(runtime, CHANGE, TODAY)
    plan_model.set_session(
        runtime.engine,
        session_id=row["id"],
        day=day,
        name=row["name"],
        sport=row["sport"],
        description=before,
        author="portal",
        reason="the ordinary one today",
    )
    for vary in ({"strength": True}, {"core": True}):
        standing_agreements.save(runtime, {"vary": vary}, TODAY)
        assert _texts(runtime)[day] == before
    data_dir = runtime.settings.data_dir
    for only in ({"only_limits": True}, {"only_equipment": True}, {}):
        found = workout_rerender.changes(runtime.engine, TODAY, TODAY, data_dir=data_dir, **only)
        assert not found["changes"]
    assert done["changed"] == 4


def test_an_exercise_put_back_stays_after_any_number_of_later_changes(runtime, plan) -> None:
    day = MONDAY + timedelta(days=3)
    row, before = _rows(runtime)[day], _texts(runtime)[day]
    standing_agreements.save(runtime, CHANGE, TODAY)
    plan_model.set_session(
        runtime.engine,
        session_id=row["id"],
        day=day,
        name=row["name"],
        sport=row["sport"],
        description=before,
        author="portal",
        reason="the ordinary one today",
    )
    other = next(c for c in _codes(before) if c != RDL and c.startswith(("LUNGE", "HIP_RAISE")))
    new = "SQUAT/GOBLET_SQUAT"
    assert new not in _codes(before)
    standing_agreements.save(runtime, {"set": {"replace": other, "with": new}}, TODAY)
    codes = _codes(_texts(runtime)[day])
    assert new in codes and RDL in codes and SINGLE not in codes
    # The app wrote the session itself just now: it still is the athlete's.
    found = workout_rerender.changes(
        runtime.engine, TODAY, TODAY, data_dir=runtime.settings.data_dir
    )
    assert not found["changes"]
    standing_agreements.save(runtime, {"vary": {"strength": True}}, TODAY)
    assert _codes(_texts(runtime)[day]) == codes
    standing_agreements.save(runtime, {"stop": "a2"}, TODAY)
    assert _texts(runtime)[day] == before


def test_a_change_by_id_keeps_what_it_does_not_name(runtime) -> None:
    given = {"replace": RDL, "with": SINGLE, "weeks": "other", "from": START, "sets": 3}
    engine = runtime.engine
    one = {"set": {**given, "workouts": ["strength_mt_b"]}}
    first = standing_agreements.changed(engine, {}, one, TODAY)
    more = standing_agreements.changed(engine, first, {"set": {"id": "a1", "reps": 6}}, TODAY)
    assert more["swaps"] == [{**first["swaps"][0], "reps": 6}]
    bare = {"set": {"id": "a1", "sets": None, "workouts": []}}
    left = standing_agreements.changed(engine, more, bare, TODAY)["swaps"][0]
    assert "sets" not in left and "workouts" not in left and left["from"] == START
    with pytest.raises(ValueError, match="workouts"):
        odd = {"set": {**given, "workouts": ["strength_made_up"]}}
        standing_agreements.changed(engine, {}, odd, TODAY)
    for time in ("0s", "9999s"):
        with pytest.raises(ValueError, match="time"):
            _choice(time=time)


def test_the_undo_also_reaches_a_session_built_in_between(runtime, plan) -> None:
    from sqlalchemy import update

    before = _texts(runtime)
    done = standing_agreements.save(runtime, CHANGE, TODAY)
    # As if the app built this one after the change: the undo does not know it.
    day = MONDAY + timedelta(weeks=1, days=3)
    row = _rows(runtime)[day]
    plan_revision.revert(runtime.engine, done["revision"], author="portal", today=TODAY)
    with runtime.engine.begin() as conn:
        conn.execute(
            update(plan_session)
            .where(plan_session.c.id == row["id"])
            .values(workout=row["workout"], description=row["description"])
        )
    assert SINGLE in _texts(runtime)[day]
    data_dir = runtime.settings.data_dir
    assert standing_agreements.restore(runtime.engine, data_dir, done["revision"], TODAY)
    assert _texts(runtime) == before


def test_variation_can_start_and_stop_in_the_plan(runtime, plan) -> None:
    before = _texts(runtime)
    done = standing_agreements.save(runtime, {"vary": {"strength": True}}, TODAY)
    assert done["changed"]
    assert _texts(runtime) != before
    standing_agreements.save(runtime, {"vary": {"strength": False}}, TODAY)
    assert _texts(runtime) == before


def test_a_moved_session_stays_the_athletes_own_after_a_swap(runtime, plan) -> None:
    day = MONDAY + timedelta(days=3)
    row = _rows(runtime)[day]
    plan_model.move_session(
        runtime.engine,
        session_id=row["id"],
        day=day + timedelta(days=1),
        author="portal",
        reason="a day later",
    )
    standing_agreements.save(runtime, CHANGE, TODAY)
    assert SINGLE in _texts(runtime)[day + timedelta(days=1)]
    season = {
        "language": "en",
        "weeks": [
            {
                "start": MONDAY.isoformat(),
                "phase": "build",
                "kind": "load",
                "sports": {"run": 3.0},
                "sessions": [],
            }
        ],
    }
    done = plan_builder.merge(runtime.engine, plan, season, first=TODAY, today=TODAY)
    kept = done["kept"]
    assert {k["session"]: k["why"] for k in kept if "session" in k}.get(row["id"]) == "agreement"


def test_every_rebuild_and_new_plan_follows_the_agreement(runtime, monkeypatch) -> None:
    from strength_kb import seed_strength

    from vibesynergy.portal import prefs
    from vibesynergy.query import race_events

    seed_strength(runtime)
    engine, data_dir = runtime.engine, runtime.settings.data_dir
    done = race_events.add(
        engine,
        {"name": "Autumn run", "date": "2031-06-01", "sport": "run", "priority": "A"}
        | {"distance_km": 21.1},
        reason="test",
        author="test",
    )
    settings = {
        "goal": {"race": done["race"]["id"]},
        "sport": "run",
        "distance": "half",
        "strength": True,
        "agreements": standing_agreements.validate(
            {"swaps": _choice()["swaps"], "vary": {"core": START}}
        ),
    }
    prefs.save(data_dir, {"plan_builder": settings})
    plan_model.create_plan(
        engine,
        name="Made up",
        start=date(2030, 12, 30),
        end=date(2031, 6, 1),
        reason="test",
        author="test",
    )
    for _ in range(2):
        plan_builder.apply(engine, data_dir, TODAY, reason="build", author="athlete")
        with engine.connect() as conn:
            every = [dict(r) for r in conn.execute(select(plan_session)).mappings()]
        strong = [r for r in every if "strength_" in str((r["workout"] or {}).get("template"))]
        rows = [r for r in strong if r["date"].isoformat() >= START]
        texts = [plan_model.session_text(r) for r in rows]
        assert len(texts) > 5
        assert any(SINGLE in t for t in texts)
        assert not any(RDL in t for t in texts)
        assert all(
            standing_agreements.of_session(r) for r in rows if SINGLE in plan_model.session_text(r)
        )
    # Written again from the method, nothing about the exercises is different.
    found = workout_rerender.changes(engine, TODAY, TODAY, data_dir=data_dir)["changes"]
    assert not [c for c in found if RDL in c.get("description", "")]


def test_an_agreement_built_with_the_season_goes_back_with_it(runtime, plan) -> None:
    """The builder already followed it, so no session is left to change: the undo still knows."""
    from vibesynergy.portal import prefs

    engine, data_dir = runtime.engine, runtime.settings.data_dir
    shown = _texts(runtime)
    standing_agreements.save(runtime, CHANGE, TODAY)
    choice = standing_agreements.chosen(data_dir)
    built = plan_revision.latest(engine, 1)[0]["id"]
    with engine.begin() as conn:  # as if one revision of the builder wrote them
        conn.execute(update(revision_table).values(cause={"kind": "settings"}))
    done = standing_agreements.fit(
        engine, data_dir, TODAY, author="athlete", reason="made-up", before={}, revision=built
    )
    assert done == {"revision": built, "changed": 0}
    plan_revision.revert(engine, built, author="athlete", today=TODAY)
    assert standing_agreements.restore(engine, data_dir, built, TODAY)
    assert choice["swaps"] and not standing_agreements.chosen(data_dir)["swaps"]
    assert _texts(runtime) == shown
    assert "agreements" in prefs.load(data_dir)["plan_builder"]


def test_an_undo_leaves_a_newer_agreement_alone(runtime, plan) -> None:
    """Made after this change was saved, and before its revision was written."""
    engine, data_dir = runtime.engine, runtime.settings.data_dir
    standing_agreements.save(runtime, CHANGE, TODAY)
    mine = standing_agreements.chosen(data_dir)
    built = plan_revision.latest(engine, 1)[0]["id"]
    newer = {**mine, "vary": {"core": "2031-01-01"}}
    plan_changes.save_settings(data_dir, {"agreements": newer})
    with engine.begin() as conn:
        conn.execute(update(revision_table).values(cause={"kind": "settings"}))
    standing_agreements.fit(
        engine,
        data_dir,
        TODAY,
        author="athlete",
        reason="made-up",
        before={},
        after=mine,
        revision=built,
    )
    with engine.connect() as conn:
        found = select(revision_table.c.cause).where(revision_table.c.id == built)
        cause = conn.execute(found).scalar_one()
    assert cause["agreements"]["after"] == mine
    assert not standing_agreements.restore(engine, data_dir, built, TODAY)
    assert standing_agreements.chosen(data_dir)["vary"] == {"core": "2031-01-01"}


def test_the_setting_does_not_wake_the_ai_coach(runtime) -> None:
    from vibesynergy.coach_runner import replan

    before = replan._settings(runtime)
    plan_changes.save_settings(runtime.settings.data_dir, {"agreements": _choice()})
    assert replan._settings(runtime) == before


def test_the_shipped_groups_hold_known_exercises_and_the_seed_stands_in() -> None:
    from vibesynergy.query import exercise_library

    table = workout_method.load(None).settings[workout_method.VARIATION]
    library = exercise_library.load(None)
    codes = [e["code"] for g in table["groups"] for e in g["exercises"]]
    assert len(set(codes)) == len(codes)
    assert set(codes) <= set(library.codes)
    # Seated calf raises never take the place of standing ones (VAR-6).
    assert not any("SEATED_CALF" in c for c in codes)
    seed = workout_method._seed_tables()
    _, _, problems, _, settings = workout_method.merge_all({"variation": {"most": 0}}, seed)
    assert settings["variation"] == table
    assert any("variation" in p for p in problems)


def test_a_change_that_waited_leaves_what_was_agreed_since(runtime, plan) -> None:
    from vibesynergy.query import plan_proposals

    data_dir = runtime.settings.data_dir
    asked = {"set": {"replace": RDL, "with": SINGLE, "from": START}}
    held = standing_agreements.changed(runtime.engine, {}, asked, TODAY)
    since = {"set": {"replace": "CORE/INCHWORM", "with": "SQUAT/GOBLET_SQUAT", "from": START}}
    standing_agreements.save(runtime, since, TODAY)
    plan_proposals.execute(
        runtime.engine,
        plan_proposals.SETTINGS_TOOL,
        {"settings": {"agreements": held}, "agreement": asked},
        author="client:made-up",
        reason="variation",
        data_dir=data_dir,
    )
    swaps = standing_agreements.chosen(data_dir)["swaps"]
    assert [(s["id"], s["with"]) for s in swaps] == [("a1", "SQUAT/GOBLET_SQUAT"), ("a2", SINGLE)]
