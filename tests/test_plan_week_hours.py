"""#679 P04: a week's hours as separate fields (synthetic data only)."""

from __future__ import annotations

from vibesynergy.query import plan_week_hours as pwh


def _limit(table):
    def call(sport, role):
        return table.get((sport, role))

    return call


def _s(sport, minutes, role="easy", **extra):
    return {"sport": sport, "minutes": minutes, "role": role, **extra}


def test_fields_are_separate_and_in_range():
    sessions = [
        _s("run", 60),
        _s("run", 90, "long"),
        _s("core", 20, None),
        _s("mobility", 15, None),
    ]
    got = pwh.week_hours(
        2.5, sessions, _limit({("run", "easy"): (30, 75), ("run", "long"): (60, 120)})
    )
    assert got == {
        "target_min": 150.0,
        "feasible_min": 90.0,
        "feasible_max": 195.0,
        "counted_min": 150.0,
        "non_counting_min": 35.0,
        "covers": "all",
        "reason": None,
    }


def test_minima_above_target_is_named():
    sessions = [_s("run", 60), _s("run", 60), _s("run", 90, "long")]
    got = pwh.week_hours(
        2.0, sessions, _limit({("run", "easy"): (60, 90), ("run", "long"): (90, 150)})
    )
    assert got["reason"] == pwh.MINIMA_ABOVE_TARGET
    assert got["counted_min"] == 210 and got["target_min"] == 120


def test_maxima_below_target_is_named():
    sessions = [_s("run", 45), _s("run", 45)]
    got = pwh.week_hours(3.0, sessions, _limit({("run", "easy"): (30, 45)}))
    assert got["reason"] == pwh.MAXIMA_BELOW_TARGET and got["feasible_max"] == 90


def test_no_maximum_means_no_upper_bound():
    got = pwh.week_hours(5.0, [_s("run", 60)], None)
    assert got["feasible_max"] is None and got["reason"] is None


def test_fixed_counts_only_when_chosen_and_same_names_stay_apart():
    a = {"kind": "run", "day": 1, "name": "Club", "counts_toward_hours": True}
    b = {"kind": "run", "day": 3, "name": "Club", "counts_toward_hours": False}
    on = _s("run", 60, None, fixed=True, moment=pwh.moment_key(a), name="Club")
    off = _s("run", 60, None, fixed=True, moment=pwh.moment_key(b), name="Club")
    assert pwh.counts(on, [a, b]) and not pwh.counts(off, [a, b])
    assert pwh.counts({**off, "counts": True}, [b])
    got = pwh.week_hours(1.0, [on, off], None, [a, b])
    assert got["counted_min"] == 60 and got["non_counting_min"] == 60


def test_event_moment_key():
    assert pwh.moment_key({"event_id": "e1", "name": "x"}) == "event:e1"


def test_endurance_only_counts_supporting_work_apart():
    sessions = [_s("run", 60), _s("ride", 60), _s("strength", 40, None), _s("core", 20, None)]
    everything = pwh.week_hours(2.0, sessions, None)
    assert everything["covers"] == "all"
    assert everything["counted_min"] == 160 and everything["non_counting_min"] == 20
    endurance = pwh.week_hours(2.0, sessions, None, (), pwh.COVERS_ENDURANCE)
    assert endurance["covers"] == "endurance"
    assert endurance["counted_min"] == 120 and endurance["non_counting_min"] == 60
    assert pwh.covers_of({"hours_covers": "endurance"}) == "endurance"
    assert pwh.covers_of({"hours_covers": "bogus"}) == "all" and pwh.covers_of({}) == "all"


def test_a_session_outside_its_limits_does_not_stretch_the_feasible_range():
    limit = _limit({("run", "easy"): (60, 90)})
    short = pwh.week_hours(0.5, [_s("run", 30)], limit)
    assert (short["feasible_min"], short["counted_min"]) == (60, 30)
    assert short["reason"] == pwh.MINIMA_ABOVE_TARGET
    long = pwh.week_hours(2.0, [_s("run", 120)], limit)
    assert (long["feasible_max"], long["counted_min"]) == (90, 120)
    assert long["reason"] == pwh.MAXIMA_BELOW_TARGET
    # Without a KB minimum the builder's floor is no limit a short session breaks.
    assert pwh.week_hours(0.25, [_s("run", 15)], None)["feasible_min"] == 15
