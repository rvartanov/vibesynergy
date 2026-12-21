"""#339: the builder's choices follow from each other, training days, and the choices no
longer used. The main race decides the sport, the sport and distance decide the methods
(the KB method's ``sports`` and ``distances``), and without a main race only a method that
says ``no_race``. Checked over the whole combination of race sport x builder sport x method
on the seed methods, and refused server side (``plan_changes``) as the form refuses them.
All races are made up."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from test_plan_methods import DOCS, METHODS, _method_kb, _workout_kb
from tests_helpers import add_race

from vibesynergy.portal import prefs
from vibesynergy.query import plan_builder, plan_changes, plan_methods

TODAY = date(2026, 11, 9)
RACE_DAY = date(2027, 5, 23)
RACE_SPORTS = ("run", "trail", "triathlon", "ride", "swim", "duathlon", None)


def _defs() -> dict[str, Any]:
    return {
        ident: plan_methods.definition(
            {
                "slug": f"method-{ident}",
                "body_md": (DOCS / f"method-{ident}.md").read_text(encoding="utf-8"),
                "version": 1,
            }
        )
        for ident in METHODS
    }


@pytest.fixture
def kb(runtime):
    _workout_kb(runtime)
    _method_kb(runtime)
    return runtime


def _expected(
    race_sport: str | None, sport: str, distance: str, defn: Any, none: bool, defs: dict[str, Any]
) -> bool:
    allowed = plan_builder.RACE_PLAN_SPORTS.get(str(race_sport or ""))
    if not none and allowed and sport not in allowed:
        return False
    if not defn.fits(sport, distance):
        return False
    # A method plans a goal only when a method fills every sport of it (#801).
    if plan_methods.season_gaps(defn, defs, {"sport": sport, "distance": distance})["gaps"]:
        return False
    return not none or defn.no_race


def test_every_combination_of_race_sport_and_method_is_judged_consistently(kb) -> None:
    defs = _defs()
    races = [{"id": f"r-{s}", "sport": s} for s in RACE_SPORTS]
    seen = {True: 0, False: 0}
    for race_sport in RACE_SPORTS:
        for none in (False, True):
            goal = {"none": True} if none else {"race": f"r-{race_sport}"}
            for sport, spec in plan_builder.SPORTS.items():
                for distance in spec["distances"]:
                    for ident, defn in defs.items():
                        chosen = {
                            "goal": goal,
                            "sport": sport,
                            "distance": distance,
                            "type": "trail" if race_sport == "trail" else spec["types"][0],
                            "method": ident,
                        }
                        found = plan_builder.choice_problems(kb.engine, chosen, races)
                        want = _expected(race_sport, sport, distance, defn, none, defs)
                        assert (not found) is want, (race_sport, none, sport, distance, ident)
                        seen[want] += 1
    # Both kinds occur: the check is not trivially true or false.
    assert seen[True] and seen[False]


def test_the_stay_fit_method_is_the_seed_method_without_a_race() -> None:
    """#287: "No race" offers the stay-fit method, for every builder sport and distance."""
    defs = _defs()
    assert [d.id for d in defs.values() if d.no_race] == ["stayfit"]
    for sport, spec in plan_builder.SPORTS.items():
        for distance in spec["distances"]:
            assert defs["stayfit"].fits(sport, distance), (sport, distance)


def test_a_trail_race_needs_the_trail_type(kb) -> None:
    races = [{"id": "t", "sport": "trail"}]
    base = {"goal": {"race": "t"}, "sport": "run", "distance": "ultra", "method": "friel"}
    assert plan_builder.choice_problems(kb.engine, {**base, "type": "trail"}, races) == []
    kinds = [
        p["kind"] for p in plan_builder.choice_problems(kb.engine, {**base, "type": "road"}, races)
    ]
    assert kinds == ["type"]


def test_no_race_is_a_valid_setting_but_needs_a_method_for_it(kb) -> None:
    assert plan_builder.validate({"goal": {"none": True}}) == {"goal": {"none": True}}
    with pytest.raises(ValueError, match="not both"):
        plan_builder.validate({"goal": {"none": True, "race": "x"}})
    found = plan_builder.choice_problems(
        kb.engine,
        {"goal": {"none": True}, "sport": "run", "distance": "10k", "method": "friel"},
        [],
    )
    assert [p["kind"] for p in found] == ["no_race"] and "friel needs a race" in found[0]["text"]
    stay = {"goal": {"none": True}, "sport": "run", "distance": "10k", "method": "stayfit"}
    assert plan_builder.choice_problems(kb.engine, stay, []) == []


def test_the_server_refuses_an_inconsistent_set_and_lets_others_through(kb) -> None:
    rt = kb
    add_race(rt.engine, "Lakeside triathlon", RACE_DAY, "A", sport="triathlon", id="tri-a")
    base = {"goal": {"race": "tri-a"}, "distance": "olympic", "type": "road"}
    run = {"goal": {"race": "tri-a"}, "sport": "run", "distance": "10k", "type": "road"}
    bad = [{"subject": "settings", "settings": {**run, "method": "friel"}}]
    checked = plan_changes.check_all(rt.engine, bad)
    with pytest.raises(plan_changes.ChangeError, match="main race is triathlon"):
        plan_changes.check_choices(rt.engine, rt.settings.data_dir, TODAY, checked)
    wrong_method = [
        {"subject": "settings", "settings": {**base, "sport": "triathlon", "method": "hansons"}}
    ]
    checked = plan_changes.check_all(rt.engine, wrong_method)
    with pytest.raises(plan_changes.ChangeError, match="hansons does not fit"):
        plan_changes.check_choices(rt.engine, rt.settings.data_dir, TODAY, checked)
    good = [{"subject": "settings", "settings": {**base, "sport": "triathlon", "method": "friel"}}]
    plan_changes.check_choices(
        rt.engine, rt.settings.data_dir, TODAY, plan_changes.check_all(rt.engine, good)
    )
    # A change of other settings is never refused for an older set.
    prefs.save(rt.settings.data_dir, {"plan_builder": {**run, "method": "friel"}})
    other = [{"subject": "settings", "settings": {"training_days": [0, 2, 4, 6]}}]
    plan_changes.check_choices(
        rt.engine, rt.settings.data_dir, TODAY, plan_changes.check_all(rt.engine, other)
    )


# --- training days ---------------------------------------------------------------------------


def test_rest_days_become_training_days() -> None:
    assert plan_builder.validate({"rest_days": [0, 4]}) == {"training_days": [1, 2, 3, 5, 6]}
    assert plan_builder.validate({"rest_days": []}) == {"training_days": list(range(7))}
    assert plan_builder.validate({"training_days": [5, 1, 1]}) == {"training_days": [1, 5]}
    with pytest.raises(ValueError, match="at least 2"):
        plan_builder.validate({"training_days": [3]})
    with pytest.raises(ValueError, match="do not agree"):
        plan_builder.validate({"training_days": [1, 2], "rest_days": [0]})
    assert plan_builder.rest_days({"training_days": [1, 2, 3, 5, 6]}) == [0, 4]
    assert plan_builder.rest_days({"rest_days": [6]}) == [6]  # stored before, unread
    assert plan_builder.rest_days({}) == []


def test_stored_rest_days_read_and_save_as_training_days(runtime) -> None:
    data_dir = runtime.settings.data_dir
    found = plan_builder._migrated({"rest_days": [0], "sport": "run"})  # pyright: ignore[reportPrivateUsage]
    assert found == {"training_days": [1, 2, 3, 4, 5, 6], "sport": "run"}
    prefs.save(data_dir, {"plan_builder": {"rest_days": [0]}})
    assert prefs.load(data_dir)["plan_builder"] == {"training_days": [1, 2, 3, 4, 5, 6]}


# --- choices no longer used ------------------------------------------------------------------


def test_choices_no_longer_used_are_listed_and_removed_by_a_save() -> None:
    stored = plan_builder.validate(
        {
            "doubles": False,
            "strength_place": {"days": [2]},
            "mobility": {"on": True, "per_week": 3, "placement": "rest_day"},
            "core": {"on": False, "days": [1]},
            "preferences": {"max_per_day": 2, "swim_days": [1]},
        }
    )
    assert plan_builder.unused(stored) == [
        "max_per_day",
        "doubles",
        "strength_place",
        "mobility.per_week",
        "mobility.placement",
        "core.days",
    ]
    # The builder form's save: dropped keys set to None, mobility and core only on or off.
    change = plan_builder.validate(
        {
            "doubles": None,
            "strength_place": None,
            "mobility": {"on": True},
            "core": {"on": False},
            "preferences": {"swim_days": [1]},
        },
        removals=True,
    )
    assert change["doubles"] is None
    after = plan_builder.merge_settings(stored, change)
    assert plan_builder.unused(after) == []
    assert "doubles" not in after and "strength_place" not in after
    # Stored as such (no None): the plain check leaves the removals out.
    assert plan_builder.validate({"doubles": None}) == {}


def test_a_main_race_known_only_by_its_name_is_never_refused(kb) -> None:
    """goal.new has no sport: its name only suggests one (#339), so no sport is refused for
    it; the form shows the hint and may preselect a triathlon."""
    base = {"sport": "run", "distance": "10k", "method": "friel"}
    for name in ("Lakeside triathlon", "Rondje Pride Run", "Ultra cycling 300 km", "Swimrun"):
        chosen = {"goal": {"new": {"name": name, "date": "2027-05-23"}}, **base}
        assert plan_builder.choice_problems(kb.engine, chosen, []) == [], name


@pytest.mark.parametrize(
    ("name", "sport"),
    [
        ("Rondje Pride Run", "run"),
        ("Ultra cycling 300 km", "ride"),
        ("Swimrun Lakeside", None),
        ("Aquathlon Hometown", None),
        ("Hometown Duathlon", "duathlon"),
        ("Halve triathlon Lakeside", "triathlon"),
        ("Winter Trail 38km", "trail"),
        ("Zwemloop", "swim"),
        ("Hometown race", None),
    ],
)
def test_a_race_name_suggests_a_sport_by_whole_words(name, sport) -> None:
    """The words the form reads (``sport_words``), as plan_choices.js applies them."""
    assert _suggested(name) == sport


def _suggested(name: str) -> str | None:
    import re

    from vibesynergy.query import races

    hints = races.sport_words()["hints"]
    found = next((s for s, p in hints if re.search(p, name, re.IGNORECASE)), None)
    return None if found == "other" else found


def _triathlon(name: str) -> bool:
    import re

    from vibesynergy.query import races

    return bool(re.search(races.sport_words()["triathlon"], name, re.IGNORECASE))


def test_only_a_whole_word_triathlon_name_may_preselect() -> None:
    from vibesynergy.query import races

    assert _triathlon("Halve triathlon Lakeside")
    assert _triathlon("Ironman Hometown")
    assert _triathlon("Cross triatlon XXL")
    assert not _triathlon("Triathlondag Hometown")
    assert not _triathlon("Swimrun")
    # The race list keeps its reading; swimrun and aquathlon are no swim or run there.
    assert races.guess_sport("Swimrun Lakeside", "Swim") == "other"
    assert races.guess_sport("Rondje Pride Run") == "run"


def test_an_approved_proposal_is_checked_again_when_applied(kb) -> None:
    """A held settings change is applied later (plan_proposals): checked against what is
    stored then; removing a choice no longer used is not a change for the plan."""
    rt = kb
    add_race(rt.engine, "Lakeside triathlon", RACE_DAY, "A", sport="triathlon", id="tri-a")
    data_dir = rt.settings.data_dir
    prefs.save(data_dir, {"plan_builder": {"goal": {"race": "tri-a"}, "sport": "triathlon"}})
    with pytest.raises(ValueError, match="main race is triathlon"):
        plan_changes.save_settings(
            data_dir, {"sport": "run", "distance": "10k"}, engine=rt.engine, today=TODAY
        )
    prefs.save(data_dir, {"plan_builder": {"doubles": False, "hours_min": 5}})
    saved = plan_changes.save_settings(
        data_dir, {"doubles": None, "hours_min": 6}, engine=rt.engine, today=TODAY
    )
    assert saved["changed"] == ["hours_min"]
    assert "doubles" not in prefs.load(data_dir)["plan_builder"]
