"""#61 (the former #62): the weekly look back at the AI coach's own work. Code only, no model.

All data is synthetic.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import insert, select, update

from vibesynergy.query import harness_audit, predictions
from vibesynergy.store.schema import (
    agent_event,
    audit_log,
    coach_decision_log,
    coach_run,
    kb_article,
    kb_rule,
    plan_proposal,
)

MONDAY = date(2026, 11, 2)  # the week looked back at: 02-11 to 08-11
NOW = datetime(2026, 11, 9, 9, 0, tzinfo=UTC)  # the Monday after it


def at(day: date, hour: int = 8) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


def run(rt, day: date, job: str = "morning", status: str = "done", cost: float = 0.1, **more):
    with rt.engine.begin() as conn:
        conn.execute(
            insert(coach_run).values(
                {
                    "job": job,
                    "run_key": day.isoformat(),
                    "for_date": day,
                    "trigger": "schedule",
                    "status": status,
                    "attempts": 1,
                    "model": "fake:model",
                    "started_at": at(day),
                    "updated_at": at(day),
                    "finished_at": at(day),
                    "turns": 1,
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "cache_write_tokens": 0,
                    "cache_read_tokens": 0,
                    "cost_usd": cost,
                    **more,
                }
            )
        )


def entry(rt, day: date, entry_type: str = "morning", **meta) -> int:
    with rt.engine.begin() as conn:
        return conn.execute(
            insert(coach_decision_log)
            .values(
                subject_id=1,
                at=at(day),
                kind="coach",
                author="test",
                entry_type=entry_type,
                for_date=day,
                text="An easy day.",
                meta=meta,
            )
            .returning(coach_decision_log.c.id)
        ).scalar_one()


def rules(rt, now: datetime = NOW) -> dict:
    return {f["rule"]: f for f in harness_audit.check(rt, now)["findings"]}


def week(start: date = MONDAY) -> list[date]:
    return [start + timedelta(days=n) for n in range(7)]


def test_a_quiet_week_has_no_findings_and_lists_what_ran(runtime):
    for day in week():
        run(runtime, day)
    found = harness_audit.check(runtime, NOW)
    assert (found["week"], found["from"], found["to"]) == ("2026-W45", "2026-11-02", "2026-11-08")
    assert found["findings"] == []
    assert found["tasks"] == [
        {"task": "morning", "runs": 7, "failed": 0, "contract": 0, "budget": 0}
    ]


def test_failed_and_contract_runs_are_told_apart(runtime):
    days = week()
    run(runtime, days[0], status="failed", error="no answer")
    run(runtime, days[1], status="failed", harness={"contract": ["no summary"]})
    run(runtime, days[2], status="budget")
    for day in days[3:]:
        run(runtime, day)
    found = rules(runtime)
    assert set(found) == {"task_failed", "contract_broken", "budget_stopped"}
    failed = found["task_failed"]
    assert (failed["task"], failed["n"], failed["total"], failed["level"]) == (
        "morning",
        1,
        7,
        "info",
    )
    assert found["contract_broken"]["n"] == 1
    assert "no summary" in found["contract_broken"]["evidence"]


def test_a_task_that_mostly_fails_is_a_warning(runtime):
    for n, day in enumerate(week()):
        run(runtime, day, status="failed" if n < 3 else "done")
    assert rules(runtime)["task_failed"]["level"] == "warning"


def test_runs_outside_the_week_do_not_count(runtime):
    run(runtime, MONDAY - timedelta(days=1), status="failed")
    run(runtime, MONDAY + timedelta(days=7), status="failed")
    assert rules(runtime) == {}


def missed(rt, day: date, task: str = "morning"):
    with rt.engine.begin() as conn:
        conn.execute(
            insert(agent_event).values(
                id=f"evt-{task}-{day}",
                type="coach.run_missed",
                version=1,
                occurred_at=at(day, 12),
                data={"task": task, "date": day.isoformat()},
            )
        )


def test_a_missed_report_counts_unless_it_was_caught_up(runtime):
    missed(runtime, MONDAY)
    missed(runtime, MONDAY + timedelta(days=1))
    entry(runtime, MONDAY + timedelta(days=1))  # caught up later that day
    found = rules(runtime)["task_missed"]
    assert (found["task"], found["n"]) == ("morning", 1)
    assert found["evidence"] == "2026-11-02"


def test_a_report_that_is_off_or_was_tried_is_not_missed(runtime):
    from vibesynergy.coach_runner import settings as runner_settings

    missed(runtime, MONDAY, "evening")
    missed(runtime, MONDAY)
    run(runtime, MONDAY, status="budget")
    runner_settings.save(runtime, {"schedule": {"evening": {"on": False}}})
    assert set(rules(runtime)) == {"budget_stopped"}


def test_only_tasks_with_runs_that_are_alike_count(runtime):
    for n in range(1, 15):
        run(runtime, MONDAY - timedelta(days=n), "chat", cost=0.01)
        run(runtime, MONDAY - timedelta(days=n), "replan", cost=0, turns=0)
    run(runtime, MONDAY, "chat", cost=2)
    run(runtime, MONDAY, "replan", cost=0.4)
    for day in week():
        run(runtime, day, "keep_warm", status="failed")
    found = harness_audit.check(runtime, NOW)
    assert found["findings"] == []
    assert [task["task"] for task in found["tasks"]] == ["replan"]


@pytest.mark.parametrize(("before", "now"), [(0.001, 0.01), (0.1, 0.15)], ids=["cents", "a little"])
def test_small_cost_changes_are_not_news(runtime, before, now):
    for n in range(1, 15):
        run(runtime, MONDAY - timedelta(days=n), cost=before)
    for day in week():
        run(runtime, day, cost=now)
    assert rules(runtime) == {}


def test_runs_in_a_plan_have_no_price_to_compare(runtime):
    for n in range(1, 15):
        run(runtime, MONDAY - timedelta(days=n), cost=0.1)
    for day in week():
        run(runtime, day, cost=0.9, harness={"billing": "plan"})
    assert rules(runtime) == {}


def test_proposals_that_wait_too_long(runtime):
    def values(created: datetime, status: str = "open") -> dict:
        return {
            "created_at": created,
            "author": "test",
            "role": "primary",
            "tool": "vibesynergy_plan_session_move",
            "arguments": {},
            "reason": "test",
            "summary": {},
            "status": status,
        }

    with runtime.engine.begin() as conn:
        for row in (
            values(NOW - timedelta(days=4)),
            values(NOW - timedelta(days=2)),
            values(NOW - timedelta(days=9), "rejected"),
        ):
            conn.execute(insert(plan_proposal).values(row))
    found = rules(runtime)["proposal_waiting"]
    assert found["n"] == 1
    assert "plan" in found["evidence"]


BEFORE = at(MONDAY - timedelta(days=30))


def knowledge_rules(rt, **active: bool):
    with rt.engine.begin() as conn:
        conn.execute(
            insert(kb_article).values(
                id="a1",
                slug="made-up",
                topic="test",
                title="Made up",
                body_md="",
                evidence_grade="B",
                status="active",
                version=1,
                created_at=BEFORE,
                updated_at=BEFORE,
                author="test",
            )
        )
        for ident, on in active.items():
            conn.execute(
                insert(kb_rule).values(
                    id=ident.replace("_", "-"),
                    article_id="a1",
                    text="Made up.",
                    grade="B",
                    active=on,
                    version=1,
                    created_at=BEFORE,
                    updated_at=BEFORE,
                )
            )


def test_rules_an_entry_leans_on_must_be_in_use(runtime):
    knowledge_rules(runtime, ZZZ_1=True, ZZZ_2=False)
    entry(runtime, MONDAY, kb_rules=["ZZZ-1", "zzz-2", "ZZZ-9", "ZZZ-1..2"])
    entry(runtime, MONDAY + timedelta(days=1), kb_rules=["ZZZ-9"])
    found = rules(runtime)["rule_not_in_use"]
    assert found["n"] == 2
    assert found["evidence"] == "ZZZ-2, ZZZ-9"


def test_a_rule_switched_off_after_the_entry_is_no_finding(runtime):
    knowledge_rules(runtime, ZZZ_1=True, ZZZ_2=True)
    entry(runtime, MONDAY, kb_rules=["ZZZ-1", "ZZZ-2"])
    with runtime.engine.begin() as conn:
        conn.execute(
            update(kb_rule)
            .where(kb_rule.c.id == "ZZZ-2")
            .values(active=False, updated_at=at(MONDAY + timedelta(days=2)))
        )
    assert rules(runtime) == {}


def predicted(rt, day: date, error: float, horizon: int = 1):
    ident = entry(rt, day, "note")
    with rt.engine.begin() as conn:
        predictions.insert_for_entry(
            conn,
            ident,
            [
                {
                    "for_date": day,
                    "horizon_days": horizon,
                    "metric": "hrv.night_avg",
                    "predicted": 50.0,
                    "actual": 50.0 + error,
                    "error": error,
                    "scored_at": at(day, 20),
                }
            ],
        )


SUNDAY = MONDAY + timedelta(days=6)


def test_predictions_that_drift(runtime):
    for n in range(28, 84, 3):
        predicted(runtime, SUNDAY - timedelta(days=n), 2.0 if n % 2 else -2.0)
    for n in range(20):
        predicted(runtime, SUNDAY - timedelta(days=n), 5.0)
    found = rules(runtime)["prediction_drift"]
    assert (found["metric"], found["days"]) == ("hrv.night_avg", 1)
    assert found["label"] and found["label"] != "hrv.night_avg"
    assert (found["before"], found["now"]) == (2.0, 5.0)


def test_steady_few_or_further_ahead_is_no_drift(runtime):
    for n in range(84):
        predicted(runtime, SUNDAY - timedelta(days=n), 2.0)
    for n in range(20):  # a week ahead is harder: not held against a day ahead
        predicted(runtime, SUNDAY - timedelta(days=n), 9.0, horizon=7)
    for n in range(0, 84, 7):  # four scored in the last weeks say too little
        predicted(runtime, SUNDAY - timedelta(days=n), 9.0 if n < 28 else 1.0, horizon=3)
    assert rules(runtime) == {}


def test_it_runs_once_a_week_and_keeps_the_outcome(runtime):
    run(runtime, MONDAY, status="failed")
    monday_night = datetime(2026, 11, 9, 1, 0, tzinfo=UTC)
    assert harness_audit.weekly(runtime, monday_night) is None  # Sunday's runs may still end
    assert harness_audit.weekly(runtime, NOW)["week"] == "2026-W45"
    assert harness_audit.weekly(runtime, NOW + timedelta(days=3)) is None
    with runtime.engine.connect() as conn:
        (row,) = conn.execute(
            select(audit_log).where(audit_log.c.action == harness_audit.ACTION)
        ).all()
    assert row.outcome == "findings"
    assert harness_audit.latest(runtime)["findings"][0]["rule"] == "task_failed"
    assert harness_audit.weekly(runtime, NOW + timedelta(days=7))["week"] == "2026-W46"
    assert harness_audit.latest(runtime)["week"] == "2026-W46"


def test_the_alerts_check_runs_it_and_a_failure_does_not_stop_the_alerts(runtime, monkeypatch):
    from vibesynergy import alerts

    seen = []
    monkeypatch.setattr(harness_audit, "weekly", lambda rt: seen.append(rt) or 1 / 0)
    alerts.check(runtime)
    assert seen == [runtime]


def test_the_settings_page_and_an_ai_app_read_the_outcome(runtime):
    from vibesynergy.query import coach_runner

    assert coach_runner.overview(runtime)["audit"] is None
    run(runtime, MONDAY, status="failed")
    harness_audit.weekly(runtime, NOW)
    assert coach_runner.overview(runtime)["audit"]["findings"][0]["task"] == "morning"


def test_a_run_counts_in_the_week_it_ran_in_not_that_of_its_workout(runtime):
    long_ago = MONDAY - timedelta(days=30)
    run(
        runtime,
        long_ago,
        job="insight",
        status="failed",
        error="no answer",
        started_at=at(MONDAY + timedelta(days=2)),
    )
    found = rules(runtime)["task_failed"]
    assert (found["task"], found["n"]) == ("insight", 1)
    assert found["evidence"] == "2026-11-04: no answer"
    # A run of this week's workout that ran after the week is the next look's.
    run(runtime, MONDAY, job="replan", status="failed", started_at=at(MONDAY + timedelta(days=7)))
    assert [t["task"] for t in harness_audit.check(runtime, NOW)["tasks"]] == ["insight"]
