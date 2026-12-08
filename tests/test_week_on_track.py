"""The week view's "on track" threshold comes from the KB (#424 phase c), and the RunSynergy
role of a calendar item (athlete or trainer) decides whether a group training waits for you."""

from __future__ import annotations

from vibesynergy.query import kb_seeds, runsynergy, schedule, week_on_track

BODY = """
```toml
[default]
behind_min = 15
behind_share = 0.10

[sports.swim]
behind_min = 5

[methods.strict]
behind_share = 0.05

[methods.strict.sports.run]
behind_min = 0
behind_share = 0
```
"""


def test_the_seed_holds_the_owners_threshold() -> None:
    body = next(s for s in kb_seeds.load() if s.slug == week_on_track.SLUG).body_md
    kb = week_on_track.parse(body)
    assert week_on_track.threshold(kb, "run") == {"behind_min": 15.0, "behind_share": 0.10}
    assert week_on_track.load(None)["default"] == {"behind_min": 15.0, "behind_share": 0.10}


def test_most_specific_threshold_wins_per_key() -> None:
    kb = week_on_track.parse(BODY)
    assert week_on_track.threshold(kb, "swim") == {"behind_min": 5.0, "behind_share": 0.10}
    strict = {"behind_min": 15.0, "behind_share": 0.05}
    assert week_on_track.threshold(kb, "ride", "strict") == strict
    assert week_on_track.threshold(kb, "run", "strict") == {"behind_min": 0.0, "behind_share": 0.0}
    assert week_on_track.threshold(week_on_track.parse("no block"), "run") is None


def test_judge_uses_the_larger_of_minutes_and_share() -> None:
    rule = {"behind_min": 15.0, "behind_share": 0.10}
    assert week_on_track.judge(2700, 3600, rule) == {"state": "on_track", "behind_s": 900.0}
    assert week_on_track.judge(2600, 3600, rule)["state"] == "behind"
    # A long week: 10% of 10 h is an hour, more than 15 min.
    assert week_on_track.judge(33000, 36000, rule)["state"] == "on_track"
    assert week_on_track.judge(4000, 3600, rule)["state"] == "ahead"
    assert week_on_track.judge(0, 0, rule)["state"] == "on_track"
    assert week_on_track.judge(0, 3600, None)["state"] is None


def test_a_bad_value_is_left_out_not_guessed() -> None:
    kb = week_on_track.parse("```toml\n[default]\nbehind_min = -3\nbehind_share = 2\n```")
    assert kb["default"] == {}


def test_runsynergy_role_of_a_calendar_item() -> None:
    assert runsynergy.calendar_role({"runsynergy": {"role": "runner"}}) == "athlete"
    assert runsynergy.calendar_role({"runsynergy": {"role": "coach"}}) == "trainer"
    assert runsynergy.calendar_role({"runsynergy": {"role": "runner", "removed": True}}) is None
    assert runsynergy.calendar_role({}) is None


def test_item_origin_is_derived_from_what_is_stored() -> None:
    assert schedule.item_origin("runsynergy") == "runsynergy"
    assert schedule.item_origin("vibesynergy", runsynergy=True) == "runsynergy"
    assert schedule.item_origin("fixed_moment") == "plan"
    assert schedule.item_origin("vibesynergy") == "own"
