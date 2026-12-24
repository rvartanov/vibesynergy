"""#733: a week's note goes stale when its hours or sessions change under it, and a check
compares a note with its week (hours, race priority). Synthetic weeks and made-up names."""

from __future__ import annotations

from datetime import date, timedelta

from vibesynergy.query import (
    plan_checks,
    plan_invariants,
    plan_model,
    plan_revision,
    plan_week_notes,
)

TODAY = date(2027, 1, 4)  # a Monday
NEXT = TODAY + timedelta(days=7)
CARD = "# Easy week\nKeep it calm.\n\n## Totals\n- Cycling 5h\n- Running 1h30\n"


def test_the_total_of_a_card_note_is_its_totals_block() -> None:
    assert plan_week_notes.total_hours(CARD) == 6.5
    assert plan_week_notes.total_hours("A week of 6 hours, calm.") == 6.0
    assert plan_week_notes.total_hours("Long ride 4h30 on Saturday.") is None  # a session


def test_hours_within_tolerance_match_and_far_off_ones_do_not() -> None:
    assert plan_week_notes.mismatches(CARD, hours=6.75, races=[]) == []
    assert plan_week_notes.mismatches(CARD, hours=9.0, races=[]) == ["hours 6.5 h, week 9 h"]
    assert plan_week_notes.mismatches(CARD, hours=9.0, races=[], race_week=True) == []
    assert plan_week_notes.mismatches("", hours=9.0, races=[]) == []


def test_a_race_priority_in_the_note_must_be_the_races() -> None:
    race = {"title": "Parkside race", "priority": "B"}
    wrong = "Recovery week. Parkside race (C-race) on Saturday."
    assert plan_week_notes.mismatches(wrong, hours=None, races=[race]) == [
        "race Parkside race is B, note says C"
    ]
    assert plan_week_notes.mismatches("Parkside race, a B race.", hours=None, races=[race]) == []
    # no title: the priority named must be one of the week's races
    assert plan_week_notes.mismatches("A C-race this week.", hours=None, races=[race]) == [
        "race B in the week, note says C"
    ]
    assert (
        plan_week_notes.mismatches("Your A-race is in six weeks.", hours=None, races=[race]) == []
    )


def _season(note: str, hours: float, races: list[dict] | None = None) -> dict:
    week = {
        "start": "2027-01-11",
        "kind": "load",
        "hours": hours,
        "races": races or [],
        "note": note,
    }
    return {"weeks": [week], "notes": []}


def test_the_invariant_flags_an_outdated_note_and_passes_a_draft() -> None:
    assert plan_invariants.INVARIANTS["week.note_matches"].level == "week"
    found = plan_invariants._note_matches(None, None, _season(CARD, 9.0), None, None)
    assert [(f.invariant, f.where) for f in found] == [("week.note_matches", "2027-01-11")]
    assert plan_invariants._note_matches(None, None, _season(CARD, 6.5), None, None) == []
    draft = {"weeks": [{"start": "2027-01-11", "kind": "load", "hours": 9.0, "races": []}]}
    assert plan_invariants._note_matches(None, None, draft, None, None) == []


def test_the_finding_reads_in_both_languages() -> None:
    import re

    from vibesynergy import i18n

    pattern, text = plan_checks.TEXTS["week.note_matches"][0]
    seen = "hours 6.5 h, week 9 h"
    groups = re.search(pattern, seen).groupdict()  # type: ignore[union-attr]
    nl = i18n.Translator("nl")(text, week="week 2", **groups)
    assert "verouderd" in nl and "9" in nl


def _plan(rt) -> str:
    return plan_model.create_plan(
        rt.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=60),
        reason="new",
        author="athlete",
    )["plan_id"]


def _revise(rt, **week) -> dict:
    return plan_revision.apply(
        rt.engine,
        reason="made-up change",
        author="athlete",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=TODAY + timedelta(days=60),
        weeks=[{"monday": NEXT, **week}],
    )


def _stale(done: dict) -> list[str]:
    return [w for f in done["flags"] if f["kind"] == "week_note_stale" for w in f["weeks"]]


def test_a_changed_week_with_an_old_note_is_marked_stale(runtime) -> None:
    _plan(runtime)
    first = _revise(runtime, phase="build", kind="load", hours={"run": 4.0}, note=CARD)
    assert _stale(first) == []  # the note was written with the week
    changed = _revise(runtime, hours={"run": 8.0})
    assert _stale(changed) == [NEXT.isoformat()]
    rewritten = _revise(
        runtime, hours={"run": 9.0}, note=CARD.replace("Cycling 5h", "Cycling 7h30")
    )
    assert _stale(rewritten) == []  # hours and note moved together


def test_a_phase_change_alone_does_not_mark_the_note(runtime) -> None:
    _plan(runtime)
    _revise(runtime, phase="build", kind="load", hours={"run": 4.0}, note=CARD)
    assert _stale(_revise(runtime, phase="peak")) == []


def test_a_week_without_a_note_is_never_stale(runtime) -> None:
    _plan(runtime)
    _revise(runtime, phase="build", kind="load", hours={"run": 4.0})
    assert _stale(_revise(runtime, hours={"run": 8.0})) == []


def test_a_session_that_moves_to_another_week_makes_both_notes_stale(runtime) -> None:
    _plan(runtime)
    for monday in (NEXT, NEXT + timedelta(days=7)):
        plan_revision.apply(
            runtime.engine,
            reason="notes",
            author="athlete",
            cause={"kind": "settings"},
            today=TODAY,
            horizon_end=TODAY + timedelta(days=60),
            weeks=[{"monday": monday, "hours": {"run": 4.0}, "note": "A calm week."}],
        )
    sunday = NEXT + timedelta(days=6)
    made = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=sunday,
        name="Easy run",
        sport="Run",
        description="- 40m Z2 HR",
        reason="made-up",
        author="athlete",
    )
    moved = plan_revision.apply(
        runtime.engine,
        reason="moved",
        author="athlete",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=TODAY + timedelta(days=60),
        sessions=[
            {
                "id": made["session_id"],
                "date": sunday + timedelta(days=1),
                "name": "Easy run",
                "sport": "Run",
                "description": "- 40m Z2 HR",
            }
        ],
    )
    assert _stale(moved) == [NEXT.isoformat(), (NEXT + timedelta(days=7)).isoformat()]


def test_the_english_article_is_no_race_priority() -> None:
    race = {"title": "Parkside race", "priority": "B"}
    for right in (
        "Parkside race (B-race): enjoy it as a race, not a test.",
        "Parkside race is a B race.\n- A race is a good test of your pacing.",
        "Parkside race: make the race a good day.",
    ):
        assert plan_week_notes.mismatches(right, hours=None, races=[race]) == [], right
    for text in ("your A-race", "an a-race", "your A race", "(A race)", "race A", "priority A"):
        assert plan_week_notes.priorities(text) == ["A"], text
    assert plan_week_notes.priorities("A wedstrijd in juni") == ["A"]
    assert plan_week_notes.priorities("a b race, then a C race") == ["B", "C"]


def test_a_main_race_is_compared_with_the_note_of_its_week(runtime) -> None:
    from tests_helpers import add_race

    _plan(runtime)
    day = NEXT + timedelta(days=5)
    add_race(runtime.engine, "Hometown race", day, "A")
    _revise(
        runtime, phase="race", kind="race", hours={"run": 3.0}, note="Hometown race is your C-race."
    )
    found = plan_checks.check(runtime.engine, runtime.settings.data_dir)
    notes = [f["seen"] for f in found["findings"] if f["id"] == "week.note_matches"]
    assert notes == ["race Hometown race is A, note says C"]


def test_a_look_back_at_another_race_is_no_claim_about_this_one() -> None:
    race = {"title": "Example Marathon", "priority": "A"}
    for right in (
        "Taper for Example Marathon. Same warm-up as in your B-race three weeks ago.",
        "Example Marathon: pace it more evenly than your B-race.",
        "Example Marathon, na je B-race van vorige maand.",
        "Rustig, je B-race was drie weken geleden.",
    ):
        assert plan_week_notes.mismatches(right, hours=None, races=[race]) == [], right
    wrong = "Example Marathon, your B-race, is on Sunday."
    assert plan_week_notes.mismatches(wrong, hours=None, races=[race]) == [
        "race Example Marathon is A, note says B"
    ]
