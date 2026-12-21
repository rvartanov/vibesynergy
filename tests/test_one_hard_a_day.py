"""#761: a day holds at most one hard day's session, whatever the sport.

``plan_builder._one_hard_a_day`` leaves the first of two stacked hard sessions (a test, then
a hard before a moderate one, then the key sessions in their order) and displaces the others
for ``_relocate``, which keeps them off a day that already holds one. The sessions are made up."""

from __future__ import annotations

from typing import Any

from vibesynergy.query import plan_builder

DAY = "2026-11-10"


def _s(sport: str, role: str | None, load: str, **more: Any) -> dict[str, Any]:
    return {"date": DAY, "sport": sport, "role": role, "load": load, "template": "t", **more}


def _moved(out: list[dict[str, Any]]) -> list[tuple[str, str | None]]:
    return [(s["sport"], s.get("role")) for s in out if s.get("was")]


def test_two_hard_sessions_of_different_sports_do_not_share_a_day() -> None:
    run, swim = _s("run", "key2", "hard"), _s("swim", "key1", "hard")
    out = plan_builder._one_hard_a_day([run, swim], None)  # pyright: ignore[reportPrivateUsage]
    assert _moved(out) == [("run", "key2")]  # the swim, the lower key role, stays
    (gone,) = [s for s in out if s.get("was")]
    assert gone["eased_for"] == "hard_days" and gone["drop"] and gone["was"] is run
    assert swim in out


def test_a_test_stays_then_a_hard_before_a_moderate_session() -> None:
    test = _s("ride", "test", "hard")
    key = _s("run", "key1", "hard")
    steady = _s("swim", "key1", "moderate")
    out = plan_builder._one_hard_a_day([steady, key, test], None)  # pyright: ignore[reportPrivateUsage]
    assert _moved(out) == [("swim", "key1"), ("run", "key1")]
    out = plan_builder._one_hard_a_day([steady, key], None)  # pyright: ignore[reportPrivateUsage]
    assert _moved(out) == [("swim", "key1")]


def test_a_moderate_key_session_next_to_a_hard_one_goes_too() -> None:
    out = plan_builder._one_hard_a_day(  # pyright: ignore[reportPrivateUsage]
        [_s("swim", "key1", "moderate"), _s("run", "key2", "hard")], None
    )
    assert _moved(out) == [("swim", "key1")]


def test_light_easy_fixed_and_eased_sessions_do_not_make_a_hard_day() -> None:
    run = _s("run", "key1", "hard")
    others = [
        _s("strength", None, "hard"),
        _s("ride", "easy", "easy"),
        _s("swim", "key1", "moderate", fixed=True),  # a hard one claims the day (#784)
        _s("ride", "key2", "hard", eased_for="hard_days"),
        _s("swim", "long", "moderate"),
    ]
    out = plan_builder._one_hard_a_day([run, *others], None)  # pyright: ignore[reportPrivateUsage]
    assert out == [run, *others]


def test_a_block_session_gives_way_to_the_seasons_own_one() -> None:
    own, block = _s("run", "key1", "hard"), _s("ride", "key1", "hard", block="b1")
    out = plan_builder._one_hard_a_day([block, own], None)  # pyright: ignore[reportPrivateUsage]
    # The block's session is eased (here: no easier template, so it goes).
    assert out == [own]


def test_without_across_sports_only_a_sports_own_second_session_moves() -> None:
    sessions = [_s("run", "key1", "hard"), _s("swim", "key1", "hard")]
    out = plan_builder._one_hard_a_day(sessions, None, across=False)  # pyright: ignore[reportPrivateUsage]
    assert out == sessions
    two_runs = [_s("run", "key1", "hard"), _s("run", "key2", "hard")]
    out = plan_builder._one_hard_a_day(two_runs, None, across=False)  # pyright: ignore[reportPrivateUsage]
    assert _moved(out) == [("run", "key2")]


def test_different_days_are_left_alone() -> None:
    a, b = _s("run", "key1", "hard"), {**_s("swim", "key1", "hard"), "date": "2026-11-11"}
    assert plan_builder._one_hard_a_day([a, b], None) == [a, b]  # pyright: ignore[reportPrivateUsage]


def test_a_session_eased_to_a_long_template_is_not_read_back_as_a_second_long_one() -> None:
    from vibesynergy.query import plan_checks

    long_ride = {"date": "2026-11-14", "minutes": 150}
    eased_key = {"date": "2026-11-10", "minutes": 60}
    plan_checks._assign([eased_key, long_ride], ["long"])  # pyright: ignore[reportPrivateUsage]
    assert long_ride["role"] == "long" and "role" not in eased_key
    easy = [{"date": "2026-11-11", "minutes": 40}, {"date": "2026-11-12", "minutes": 30}]
    plan_checks._assign(easy, ["easy"])  # pyright: ignore[reportPrivateUsage]
    assert [s["role"] for s in easy] == ["easy", "easy"]


def test_the_methods_double_day_is_one_hard_day() -> None:
    """#805: a pair the method's pattern gives a time of day each stays whole."""
    am = _s("run", "key1", "hard", time="morning", double=True)
    pm = _s("run", "key2", "hard", time="evening", double=True)
    out = plan_builder._one_hard_a_day([am, pm], None)  # pyright: ignore[reportPrivateUsage]
    assert out == [am, pm]
    # A third hard session of another sport still gives way to it.
    swim = _s("swim", "key1", "hard")
    out = plan_builder._one_hard_a_day([am, pm, swim], None)  # pyright: ignore[reportPrivateUsage]
    assert _moved(out) == [("swim", "key1")]


def test_a_second_run_without_a_pair_marker_still_moves() -> None:
    out = plan_builder._one_hard_a_day(  # pyright: ignore[reportPrivateUsage]
        [_s("run", "key1", "hard"), _s("run", "key2", "hard", time="evening")], None
    )
    assert _moved(out) == [("run", "key2")]


def test_slot_times_mark_a_declared_double_day() -> None:
    class Plan:
        def __init__(self, core: bool) -> None:
            self.core = core

        def times(self, sport: str, keys: list[str]) -> dict[tuple[int, str], str]:
            return {(1, "key1"): "morning", (1, "key2"): "evening"}

        def double_core(self) -> bool:
            return self.core

    week = {"method_phase": "build", "phase": "build", "kind": "load"}
    from datetime import date

    monday = date(2026, 11, 9)
    sessions = [
        {**_s("run", "key1", "hard"), "date": "2026-11-10"},
        {**_s("run", "key2", "hard"), "date": "2026-11-10"},
        {**_s("run", "easy", "easy"), "date": "2026-11-11"},
    ]
    slotted = plan_builder._slot_times(sessions, week, Plan(True), monday)  # pyright: ignore[reportPrivateUsage]
    assert [(s.get("time"), s.get("double")) for s in slotted] == [
        ("morning", True),
        ("evening", True),
        (None, None),
    ]
    single = plan_builder._slot_times(sessions, week, Plan(False), monday)  # pyright: ignore[reportPrivateUsage]
    assert [(s.get("time"), s.get("double")) for s in single][:2] == [
        ("morning", None),
        ("evening", None),
    ]
