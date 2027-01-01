"""Swim technique drills by weekly focus and the athlete's kit."""

from __future__ import annotations

from vibesynergy.query import swim_drills, workout_library, workout_method, workout_model

PLAN = workout_method.seed_method().settings[workout_method.SWIM_DRILLS]


def test_four_week_rotation_and_kit_fallback() -> None:
    assert [swim_drills.focus_for_week(PLAN, w) for w in (46, 47, 48, 49, 50, 51)] == [
        "balance",
        "catch",
        "open_water",
        "breathing",
        "length",
        "balance",
    ]
    full = swim_drills.drill_cues(PLAN, "length")
    assert "Pull · boei+paddles" in full and "Catch-up · zoomers" in full
    bare = swim_drills.drill_cues(PLAN, "length", equipment=())
    assert "Pull" in bare and "Catch-up" in bare and not any("·" in c for c in bare)
    assert swim_drills.hundred_cue(PLAN, "length", equipment=()) == "Rustig"


def test_technique_workout_names_each_drill_and_round_trips() -> None:
    done = workout_library.render("swim_technique", "nl", week=47)
    text = done["text"]
    assert "focus deze week: catch en trek" in text
    assert text.count("Sculling · boei 50mtr") == 2  # each drill twice
    assert "Middel drill" not in text
    parsed = workout_model.parse_intervals(text)
    assert not parsed.unparsed
    assert (
        workout_model.to_intervals(workout_model.Workout(steps=parsed.steps, intro=parsed.intro))
        == text
    )


def test_a_short_session_names_only_the_drills_it_holds() -> None:
    """Every drill that is explained is a step, and every step is explained."""
    for week in range(1, 6):
        for drills in (2, 4, 6, 8):
            text = workout_library.render("swim_technique", "nl", week=week, drills=drills)["text"]
            named = [x[2:].split(":")[0] for x in text.splitlines() if x.startswith("• ")]
            assert len(named) == drills // 2
            assert all(text.count(f"{cue} 50mtr") == 2 for cue in named), (week, drills)
            assert text.count(" 50mtr") == drills


def test_every_drill_has_instructions_in_both_languages() -> None:
    """the drills come with their instructions."""
    for focus in PLAN["focus"].values():
        for drill in focus["drills"]:
            assert drill["how"]["nl"] and drill["how"]["en"], drill["plain"]
    for week in range(46, 51):
        text = workout_library.render("swim_technique", "nl", week=week)["text"]
        assert "Drills:\n• " in text
        assert len(workout_model.parse_intervals(text).intro) <= 1024  # Garmin's description


# --- the rotation comes from the knowledge base (#155) -----------------------------------------


def _body() -> str:
    return workout_method.seed_body() or ""


def test_the_seed_gives_todays_rotation_without_problems() -> None:
    method = workout_method.from_body(_body(), version=1)
    assert method.settings[workout_method.SWIM_DRILLS] == PLAN
    assert method.problems == [] and method.fallback == {}
    assert workout_method.lint_body(_body()) == []
    assert PLAN["foci"] == ["balance", "catch", "open_water", "breathing", "length"]
    assert [d["cue"]["nl"] for d in PLAN["focus"]["balance"]["drills"]] == [
        "Superman · snorkel",
        "Zijkick · zoomers",
        "6-1-6 · zoomers",
        "Rotatie · boei",
    ]
    assert swim_drills.intro(PLAN, "length", "en").startswith(
        "Technique, this week's focus: stroke length. Each drill 2x50;"
    )


def test_a_changed_rotation_applies_to_the_next_workout() -> None:
    own = _body().replace(
        'foci = ["balance", "catch", "open_water", "breathing", "length"]',
        'foci = ["length", "catch"]',
    )
    assert own != _body()
    method = workout_method.from_body(own, version=2)
    assert method.problems == []
    plan = method.settings[workout_method.SWIM_DRILLS]
    assert [swim_drills.focus_for_week(plan, w) for w in (1, 2, 3)] == ["length", "catch", "length"]
    text = workout_library.render("swim_technique", "nl", method, week=1)["text"]
    assert "focus deze week: slaglengte" in text


def test_a_wrong_value_falls_back_to_the_seed_and_is_reported() -> None:
    # A drill without its instruction, and a focus that is not a table.
    broken = (
        _body()
        .replace('how = { nl = "Tel je slagen', 'hoe = { nl = "Tel je slagen', 1)
        .replace('name = { nl = "ademhaling", en = "breathing" }', "name = 3", 1)
    )
    assert broken != _body()
    method = workout_method.from_body(broken, version=2)
    assert method.settings[workout_method.SWIM_DRILLS] == PLAN  # the seed's values
    assert any(p.startswith("swim_drills.focus.length ") for p in method.problems)
    assert any(p.startswith("swim_drills.focus.breathing ") for p in method.problems)
    assert set(method.fallback[workout_method.SWIM_DRILLS]) == {"focus.length", "focus.breathing"}
    assert (
        "swim_drills.focus.length"
        in workout_library.render("swim_technique", "nl", method, week=1)["method"]["fallback"]
    )
    assert "swim_drills.focus.length" in workout_method.lint_body(broken)
    # The intro must keep its {focus} place; otherwise the seed's intro is used.
    no_slot = _body().replace("Technique, this week's focus: {focus}.", "Technique.")
    method = workout_method.from_body(no_slot, version=3)
    assert method.settings[workout_method.SWIM_DRILLS]["intro"] == PLAN["intro"]
    assert "swim_drills.intro has the wrong form" in method.problems
    assert method.fallback[workout_method.SWIM_DRILLS] == ["intro"]


def test_an_article_without_the_table_uses_the_seed_and_says_so() -> None:
    start = _body().index("\n[swim_drills]\n")
    end = _body().index("\n[run_power]\n")
    older = _body()[:start] + _body()[end:]
    method = workout_method.from_body(older, version=2)
    assert method.settings[workout_method.SWIM_DRILLS] == PLAN
    assert method.fallback[workout_method.SWIM_DRILLS] == ["*"]
    assert "swim_drills" in workout_method.lint_body(older)
    same = workout_library.render("swim_technique", "nl", workout_method.seed_method(), week=47)
    assert workout_library.render("swim_technique", "nl", method, week=47)["text"] == same["text"]
