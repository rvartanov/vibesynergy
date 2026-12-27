"""The workout library: templates that render to plan text the rest already reads."""

from __future__ import annotations

import pytest

from vibesynergy.query import exercise_time, workout_method
from vibesynergy.query import garmin_endurance as ge
from vibesynergy.query import garmin_strength as gs
from vibesynergy.query import workout_library as wl
from vibesynergy.query.workout_model import parse_intervals

RELATIVE = {"pct_ftp", "pct_lthr", "hr_zone", "pace_zone", "none"}


def _swim_table():
    return workout_method.seed_method().settings[workout_method.GARMIN_SWIM]


def _targets(steps):
    for step in steps:
        if step["kind"] == "repeat":
            yield from _targets(step["steps"])
        elif "target" in step:
            yield step["target"]["type"]


@pytest.mark.parametrize("template", [t.id for t in wl.TEMPLATES if t.sport != "strength"])
def test_every_template_renders_to_text_that_parses_back_and_reaches_garmin(template) -> None:
    for lang in ("nl", "en"):
        out = wl.render(template, lang)
        parsed = parse_intervals(out["text"])
        assert not parsed.unparsed and parsed.steps, (template, lang)
        assert set(_targets(parsed.steps)) <= RELATIVE  # ICU-6: never absolute watts or bpm
        assert out["seconds"] > 0 and "{" not in out["name"]
    values = {"ftp": 300, "lthr": 170, "max_hr": 190, "css": 120}
    build = {"run": ge.build_run, "ride": ge.build_ride}.get(out["sport"])
    workout = build("x", parsed, values) if build else ge.build_swim("x", parsed, _swim_table())
    assert workout["workoutSegments"][0]["workoutSteps"]


def test_parameters_scale_the_workout_and_are_checked() -> None:
    short = wl.render("ride_force", reps=4, work_min=5)
    longer = wl.render("ride_force", reps=4, work_min=6)
    assert short["name"] == "Kracht op de fiets 4x5'" and longer["name"].endswith("4x6'")
    assert "- 6m 75-85% 50-60rpm" in longer["text"]
    assert wl.render("run_easy", "en", minutes=30)["name"] == "Short easy run 30'"
    with pytest.raises(ValueError, match="takes minutes"):
        wl.render("run_easy", watts=200)
    with pytest.raises(ValueError, match="positive"):
        wl.render("run_easy", minutes=0)
    with pytest.raises(ValueError, match="unknown template"):
        wl.render("run_marathon")


def test_catalogue_names_an_easier_alternative_that_exists() -> None:
    catalogue = wl.catalogue("en")
    ids = {t["id"] for t in catalogue}
    for t in catalogue:
        assert t["easier"] is None or t["easier"] in ids
        assert t["load"] in ("easy", "moderate", "hard")
    hard = [t for t in catalogue if t["load"] == "hard" and "test" not in t["phases"]]
    assert all(t["easier"] for t in hard)  # a hard day always has a fallback (PLAN-1)


@pytest.mark.parametrize("template", [t.id for t in wl.TEMPLATES if t.sport == "strength"])
def test_strength_templates_are_valid_garmin_blocks_without_weights(template) -> None:
    out = wl.render(template, minutes=45)
    block = gs.parse_block(out["text"])  # raises on an exercise outside Garmin's library
    assert block is not None and len(block.steps) >= 5
    assert "weight=" not in out["text"]  # the coach adds weights from the athlete's history
    assert out["type"] == "WeightTraining"
    # The method sets what is in it, so the session says how long that takes (#1111).
    assert out["seconds"] == (exercise_time.minutes(out["text"]) or 0) * 60
    assert out["text"].endswith(f"- {out['seconds'] // 60}m free")


def test_run_names_say_the_kind_of_run() -> None:
    """Herstelloop, Korte duurloop, Lange duurloop."""
    assert wl.render("run_recovery", "nl", minutes=25)["name"] == "Herstelloop 25'"
    assert wl.render("run_easy", "nl", minutes=30)["name"] == "Korte duurloop 30'"
    assert wl.render("run_long", "nl", minutes=110)["name"] == "Lange duurloop 110'"


def test_no_deadlift_from_the_floor() -> None:
    """The RDL, not the deadlift from the floor: easier on the lower back."""
    for template in wl.TEMPLATES:
        if template.sport != "strength":
            continue
        assert "BARBELL_DEADLIFT" not in wl.render(template.id, "nl")["text"], template.id


def _leaves(steps):
    for step in steps:
        if step["kind"] == "repeat":
            yield from _leaves(step["steps"])
        else:
            yield step


def _sized_templates() -> list[str]:
    method = workout_method.seed_method()
    return [t.id for t in wl.TEMPLATES if "minutes" in wl.defaults(t.id, method)]


@pytest.mark.parametrize("template", _sized_templates())
def test_no_length_gives_a_zero_or_negative_step(template) -> None:
    """#290 F5: "Duurrit Z2 20'" had a main step of minus five minutes. Whatever minutes the
    plan asks, every step has a length above zero and the text parses back."""
    if wl.BY_ID[template].garmin is not None:
        return  # strength, mobility and core have exercises, not steps
    for minutes in (1, 5, 10, 15, 20, 25, 26, 30, 45, 90):
        out = wl.render(template, "nl", minutes=minutes)
        parsed = parse_intervals(out["text"])
        assert not parsed.unparsed and parsed.steps, (template, minutes, parsed.unparsed)
        for step in _leaves(parsed.steps):
            assert (step.get("duration_s") or 0) > 0 or (step.get("distance_m") or 0) > 0, (
                template,
                minutes,
                step,
            )


def test_a_short_endurance_ride_is_one_easy_step_of_the_asked_length() -> None:
    """Too short for the warm-up, the main part's shortest length (``min_minutes`` of the
    work step in the workout method) and the cool-down: the main step alone."""
    method = workout_method.seed_method()
    work = method.values("ride_endurance")["steps"]["work"]
    assert work.get("min_minutes"), "the seed names the shortest main part"
    out = wl.render("ride_endurance", "nl", minutes=20)
    parsed = parse_intervals(out["text"])
    assert [s["kind"] for s in parsed.steps] == ["work"]
    assert out["seconds"] == 20 * 60 and "20'" in out["name"]
    # Long enough: the warm-up, the main part and the cool-down as before.
    full = parse_intervals(wl.render("ride_endurance", "nl", minutes=60)["text"])
    assert [s["kind"] for s in full.steps] == ["warmup", "work", "cooldown"]


def test_a_knowledge_base_without_the_shortest_main_part_still_gives_no_negative_step() -> None:
    """An installed workout method that predates ``min_minutes`` on the main step: the
    main part must still be longer than nothing, else the main step alone."""
    seed = workout_method.seed_body() or ""
    body = seed.replace(", min_minutes = 10", "")
    assert body != seed
    method = workout_method.from_body(body, version=1)
    # The seed fills a value the article lacks; take it out to see the engine without it.
    for template in ("ride_endurance", "ride_brick", "run_long"):
        method.values(template)["steps"]["work"].pop("min_minutes", None)
    for template in ("ride_endurance", "ride_brick", "run_long"):
        for minutes in (5, 10, 20, 25, 26):
            out = wl.render(template, "nl", method, minutes=minutes)
            parsed = parse_intervals(out["text"])
            assert not parsed.unparsed
            assert all((s.get("duration_s") or 0) > 0 for s in _leaves(parsed.steps))
            assert out["seconds"] == minutes * 60


def test_render_refuses_a_step_without_a_length() -> None:
    """The last guard: a template whose values give a step of no length is refused, never
    rendered (a workout with such a step cannot be sent to a watch)."""
    seed = workout_method.seed_body() or ""
    body = seed.replace(
        "warmup = { minutes = 10, hr_zone = [1] }\nwork = { hr_zone = [2]",
        "warmup = { minutes = 0, hr_zone = [1] }\nwork = { hr_zone = [2]",
    )
    assert body != seed
    method = workout_method.from_body(body, version=1)
    with pytest.raises(ValueError, match="length"):
        wl.render("run_long", "nl", method, minutes=60)


def test_a_brick_name_shows_whole_minutes() -> None:
    """#788: a brick sized to a fractional length is named in whole minutes."""
    assert wl.render("run_brick", "nl", minutes=22.5)["name"] == "Brickloop Z2 23'"
    assert wl.render("run_brick", "en", minutes=22.4)["name"].endswith("22'")


def test_an_interval_name_keeps_the_length_of_the_work() -> None:
    """#969: half a minute of work was "1'" in the name and 30 seconds on the watch."""

    def name(lang: str, **params) -> str:
        return wl.render("run_intervals", lang, **params)["name"]

    assert name("en", reps=8, work_min=0.5).endswith("8x30s")
    assert name("en", reps=5, work_min=3.5).endswith("5x3.5'")
    assert name("nl", reps=5, work_min=3.5).endswith("5x3,5'")
    assert name("nl", reps=5, work_min=3.0).endswith("5x3'")


def test_a_mobility_session_with_its_change_overs_fits_its_minutes() -> None:
    """#969: three rounds of ``mobility_ride`` took 16 minutes and 15 seconds of the 15."""
    done = wl.render("mobility_ride", "en", minutes=15)
    assert "sets=2" in done["text"] and "sets=3" not in done["text"]
    assert "sets=3" in wl.render("mobility_run", "en", minutes=15)["text"]
