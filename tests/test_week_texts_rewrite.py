"""#501: the one-time rewrite of the plan's week texts into the coach writing style.

Once, the replan run is asked to rewrite this week's note and the next three that are still
plain prose, as one logged plan revision with undo. The rewrite itself is the AI coach's
(prompt, not code); the code finds the weeks, asks once and names the cause. A push or a
notice shows the lead line of a text in the card notation, never its markers. Synthetic data
only."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from test_coach_runner import KEY
from test_replan_task import _now, _today

from vibesynergy.coach_runner import replan, report
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.text import is_card_text, lead_line
from vibesynergy.query import plan_model, plan_revision
from vibesynergy.runtime import Runtime

CARD = (
    "# Easy build-up week\nBuild gently; Tuesday is the busy day."
    "\n\n## Per day\n### Tue\n- Run 1h30"
)


@pytest.fixture
def rt(runtime):
    opened = Runtime.open(replace(runtime.settings, coach_runner={"replan": True}))
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _plan(rt) -> tuple[str, str]:
    """A plan that starts today: week 1 is this week. Returns its id and this Monday."""
    today = _today(rt)
    pid = plan_model.create_plan(
        rt.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=60),
        reason="new",
        author="athlete",
    )["plan_id"]
    return pid, (today - timedelta(days=today.weekday())).isoformat()


def test_the_notation_is_recognised_and_the_lead_line_has_no_markers() -> None:
    assert is_card_text(CARD) and is_card_text("Easy week.\n! Skip the swim.")
    assert not is_card_text("Focus: easy week. Run 52' Thu.\nSecond line.")
    assert lead_line(CARD) == "Build gently; Tuesday is the busy day."
    assert lead_line("# Only a title\n## Totals\n- Bike 5h") == "Only a title"
    assert lead_line("Plain first paragraph\nstill it.\n\nSecond.") == (
        "Plain first paragraph still it."
    )
    assert report.excerpt({"text": CARD}) == "Build gently; Tuesday is the busy day."
    assert report.excerpt({"text": "A plain report.\n\nMore."}) == "A plain report."


def test_plain_week_notes_are_rewritten_once_in_one_revision(rt) -> None:
    pid, this_monday = _plan(rt)
    plan_model.set_week(
        rt.engine,
        week=1,
        note="Focus: easy build-up. Run 52' Thursday, long run Sunday.",
        reason="note",
        author="athlete",
        plan_id=pid,
    )
    now = _now()
    asked = replan.add_week_texts(rt, now)
    assert asked == [this_monday]
    assert replan.add_week_texts(rt, now + timedelta(hours=1)) == []  # once
    pending = replan.state(rt)["pending"]["changes"]
    assert pending == {"week_texts": {"weeks": [this_monday]}}

    cause = replan.cause_of(rt, pending)
    assert cause["kind"] == "week_text"
    assert cause["items"][0]["weeks"] == [this_monday]
    # The cause is clear, so the revision is not flagged "no clear cause".
    assert "week_text" in plan_revision.CLEAR_CAUSES
    lines = replan.start_lines({"cause": cause, "revision": None, "from_day": None})
    assert "coach-writing-style" in lines and this_monday in lines
    assert "revision_tune" in lines


def test_nothing_is_asked_for_notes_already_in_the_notation(rt) -> None:
    pid, _ = _plan(rt)
    plan_model.set_week(rt.engine, week=1, note=CARD, reason="note", author="athlete", plan_id=pid)
    assert replan.add_week_texts(rt, _now()) == []
    assert "pending" not in replan.state(rt) or "week_texts" not in (
        replan.state(rt)["pending"].get("changes") or {}
    )
