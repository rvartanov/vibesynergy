"""#259: more replan triggers, each from its KB rule. A partial week, a missed key session,
unplanned extra load, an injury cleared, low readiness, a new threshold, fitness off the
plan's curve, a race result, the end of the season and the methods' own triggers. Which
triggers exist, their thresholds and their action come only from the KB; a trigger without
its rule never fires and is named. Each occurrence fires once. Synthetic data only."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel, done, tool_use
from tests_helpers import add_race, free_start

from vibesynergy.coach_runner import replan, replan_triggers, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.query import (
    athlete_threshold,
    knowledge,
    plan_model,
    plan_proposals,
    plan_revision,
)
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import (
    activity_load,
    activity_unified,
    audit_log,
    daily_unified,
    injury,
)

DOCS = Path(__file__).resolve().parents[1] / "docs" / "plan-methods"
RECENT = """[recent]
lookback_weeks = 4
max_ramp = 0.1
missed_share = 0.5
missed_in_average = false
missed_is_recovery = true
injury_max_ramp = 0.0
hold_below_form_pct = -30
test_fresh_weeks = 6
"""
TRIGGERS = """
[triggers.partial_week]
action = "tune"

[triggers.missed_key]
action = "tune"
roles = ["key1", "long"]
grace_days = 2
lookback_days = 7

[triggers.extra_load]
action = "tune"
lookback_days = 3
min_load = 200
min_hours = 3.0
races = true

[triggers.injury_cleared]
action = "replan"
kinds = ["injury"]
lookback_days = 7

[triggers.low_readiness]
action = "tune"
days = 3
baseline_days = 14
hrv_z_below = -1.0
rhr_up_bpm = 5
readiness_below = 25

[triggers.new_threshold]
action = "rerender"
metrics = ["ftp", "lthr", "css", "threshold_pace"]
min_change_pct = 2.0

[triggers.fitness_drift]
action = "replan"
weeks = 2
margin_pct = 15.0

[triggers.race_result]
action = "tune"
priorities = ["B", "C"]
lookback_days = 3

[triggers.season_end]
action = "replan"
lookback_days = 3
"""


@pytest.fixture(autouse=True)
def _every_check(monkeypatch) -> None:
    """The heavier detectors run on every check here (not once per quarter hour)."""
    monkeypatch.setattr(replan_triggers, "HEAVY_EVERY", timedelta(0))


# A fixed Wednesday: tests never read the real date (a Monday adds last week's partial-week check).
FROZEN_NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _now() -> datetime:
    return FROZEN_NOW


def _today(rt) -> date:
    return _now().astimezone(runner.zone(rt)).date()


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _kb(rt, triggers: str = TRIGGERS) -> None:
    knowledge.upsert_article(
        rt.engine,
        slug="season-method",
        title="Seizoensmethode",
        topic="season-method",
        body_md=f"# Seizoensmethode\n\n```toml\n{RECENT}{triggers}\n```\n",
        author="athlete",
        status="active",
    )


def _method_kb(rt, *ids: str) -> None:
    for ident in ids:
        body = (DOCS / f"method-{ident}.md").read_text(encoding="utf-8")
        knowledge.upsert_article(
            rt.engine,
            slug=f"method-{ident}",
            title=body.splitlines()[0].lstrip("# "),
            topic="plan-methods",
            body_md=body,
            author="athlete",
            status="active",
        )


def _plan(rt, hours: dict[str, float] | None = None, weeks_back: int = 8) -> str:
    today = _today(rt)
    start = _monday(today) - timedelta(days=7 * weeks_back)
    pid = plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=7 * 30 - 1),
        reason="new season",
        author="athlete",
    )["plan_id"]
    for n in range(1, weeks_back + 4):
        plan_model.set_week(
            rt.engine,
            week=n,
            phase="base",
            kind="load",
            hours=hours or {"run": 4.0},
            reason="season layer",
            author="athlete",
        )
    return pid


_IDS = iter(range(1, 100_000))


def _activity(rt, day: date, sport: str, hours: float, **extra: Any) -> str:
    now = _now()
    ident = f"act-{next(_IDS)}"
    load = extra.pop("load", None)
    with rt.engine.begin() as conn:
        conn.execute(
            activity_unified.insert(),
            {
                "group_id": ident,
                "subject_id": 1,
                "start_utc": free_start(rt.engine, day, sport),
                "local_date": day,
                "sport": sport,
                "name": extra.pop("name", "Training"),
                "elapsed_s": hours * 3600,
                "moving_s": hours * 3600,
                "primary_source": "garmin",
                "sources": [f"garmin:{ident}"],
                "updated_at": now,
                **extra,
            },
        )
        if load is not None:
            conn.execute(
                activity_load.insert(),
                {
                    "group_id": ident,
                    "inputs": "x",
                    "method": "test",
                    "load": load,
                    "computed_at": now,
                },
            )
    return ident


def _session(rt, day: date, name: str = "Duurloop Z2 40'", template: str | None = None) -> str:
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name=name,
        sport="Run",
        description="- 40m Z2 HR",
        reason="plan",
        author="athlete",
        template={"id": template, "params": {}} if template else None,
    )["session_id"]


def _check(rt, now: datetime | None = None) -> dict[str, Any] | None:
    return replan.check(rt, now or _now())


def _fired(found: dict[str, Any] | None) -> list[str]:
    return [n.split(":", 1)[0] for n in ((found or {}).get("triggers") or {}).get("fired") or []]


def _audit(rt, action: str) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [
            r.detail
            for r in conn.execute(select(audit_log).where(audit_log.c.action == action)).all()
        ]


# --- the rules: only from the KB -------------------------------------------------------------


def test_without_kb_rules_nothing_fires_and_every_trigger_is_named(runtime) -> None:
    _plan(runtime)
    today = _today(runtime)
    assert _check(runtime) is None  # the baseline
    # A partial week last week would fire, but there is no rule.
    _activity(runtime, _monday(today) - timedelta(days=6), "running", 0.5)
    assert not _fired(_check(runtime))
    off = replan.state(runtime)["triggers_off"]
    assert {o["id"] for o in off} >= set(replan_triggers.CORE)
    assert all(o["missing"] == [f"triggers.{o['id']}"] for o in off)
    assert _audit(runtime, replan.OFF)[-1]["off"] == off


def test_a_rule_with_a_key_missing_stays_off_and_is_named(runtime) -> None:
    kb = {"recent": {"missed_share": 0.5}}
    rules = {"extra_load": {"action": "tune", "lookback_days": 3}}
    assert replan_triggers.missing_keys("extra_load", rules["extra_load"], kb) == [
        "triggers.extra_load.min_load|min_hours|races"
    ]
    assert replan_triggers.missing_keys("partial_week", {"action": "tune"}, {}) == [
        "recent.missed_share"
    ]
    assert replan_triggers.missing_keys("x", {"action": "tune"}, kb) == ["triggers.x.kind"]
    assert "triggers.missed_key.action" in replan_triggers.missing_keys(
        "missed_key", {"action": "now", "roles": ["long"], "grace_days": 1, "lookback_days": 7}, kb
    )
    on, off, _roles = replan_triggers.rules(
        runtime.engine, {}, ["run"], {"recent": {"missed_share": 0.5}, "triggers": rules}
    )
    assert on == []
    assert next(o for o in off if o["id"] == "extra_load")["why"] == "rule"


# --- training done versus planned -----------------------------------------------------------


def test_a_partial_week_fires_once(runtime) -> None:
    _kb(runtime)
    _plan(runtime, {"run": 4.0})
    today = _today(runtime)
    _check(runtime)
    last_monday = _monday(today) - timedelta(days=7)
    _activity(runtime, last_monday + timedelta(days=1), "running", 1.0)  # 1 of 4 hours
    found = _check(runtime)
    assert _fired(found) == ["partial_week"]
    info = replan.state(runtime)["last"]
    assert info["changes"]["triggers"]["fired"] == [f"partial_week:{last_monday.isoformat()}"]
    logged = _audit(runtime, replan.ACTION)[-1]
    data = logged["triggers"][f"partial_week:{last_monday.isoformat()}"]
    assert data["action"] == "tune" and data["source"] == "season-method"
    assert data["data"]["done_h"] == 1.0 and data["data"]["planned_h"] == 4.0
    assert _check(runtime) is None  # once
    # Enough hours: no signal.
    _activity(runtime, last_monday + timedelta(days=2), "running", 2.0)
    assert not _fired(_check(runtime))


def _ctx(rt, role_tables) -> replan_triggers.Ctx:
    from vibesynergy.query import season_method

    today = _today(rt)
    pid = plan_model.leading_plan(rt.engine)
    assert pid
    return replan_triggers.Ctx(
        rt.engine, today, pid, ["run"], season_method.load(rt.engine), role_tables, {}
    )


def test_a_missed_key_session_the_ai_coach_did_not_move(runtime) -> None:
    _kb(runtime)
    _plan(runtime)
    today = _today(runtime)
    long_day = today - timedelta(days=4)
    easy_day = today - timedelta(days=5)
    sid = _session(runtime, long_day, "Lange duurloop", template="run_long")
    _session(runtime, easy_day, template="run_easy")
    inst = replan_triggers.Instance(
        "missed_key",
        "missed_key",
        "tune",
        {"roles": ["key1", "long"], "grace_days": 2, "lookback_days": 7},
        "season-method",
    )
    roles = [({"run": {"easy": "run_easy", "long": "run_long", "key1": "run_intervals"}}, None)]
    found = replan_triggers._missed_key(_ctx(runtime, roles), inst)  # pyright: ignore[reportPrivateUsage]
    assert list(found) == [sid] and found[sid]["template"] == "run_long"
    # Done that day: not missed.
    _activity(runtime, long_day, "running", 1.5)
    assert replan_triggers._missed_key(_ctx(runtime, roles), inst) == {}  # pyright: ignore[reportPrivateUsage]
    # Without the method's roles the trigger cannot run: it is off, named.
    with pytest.raises(replan_triggers.Off):
        replan_triggers._missed_key(_ctx(runtime, []), inst)  # pyright: ignore[reportPrivateUsage]


def test_unplanned_extra_load_is_seen_but_changes_nothing_by_itself(runtime) -> None:
    _kb(runtime)
    _plan(runtime)
    today = _today(runtime)
    _check(runtime)
    _session(runtime, today - timedelta(days=1))
    _activity(runtime, today - timedelta(days=1), "running", 3.5)  # planned: no signal
    _activity(runtime, today - timedelta(days=2), "running", 1.0, load=80)  # small
    assert not _fired(_check(runtime))
    big = _activity(runtime, today - timedelta(days=2), "cycling", 1.5, load=240)
    race = _activity(runtime, today - timedelta(days=3), "running", 0.5, purpose="race")
    assert "extra_load" not in _fired(
        _check(runtime)
    )  # one extra training is no reason for a proposal
    info = replan.state(runtime)["fingerprint"]["signals"]["on"]["extra_load"]["data"]
    assert info[big]["why"] == ["load"] and info[race]["why"] == ["race"]


# --- health and readiness ----------------------------------------------------------------------


def test_an_injury_cleared_fires_a_replan(runtime) -> None:
    _kb(runtime)
    _plan(runtime)
    today = _today(runtime)
    now = _now()
    with runtime.engine.begin() as conn:
        conn.execute(
            injury.insert().values(
                id="inj_1",
                subject_id=1,
                body_part="calf",
                side="left",
                kind="injury",
                title="Calf",
                onset=today - timedelta(days=20),
                status="active",
                notes="",
                created_at=now,
                updated_at=now,
            )
        )
    _check(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(
            injury.update().values(status="resolved", resolved_on=today - timedelta(days=1))
        )
    found = _check(runtime)
    assert _fired(found) == ["injury_cleared"]
    info = replan.state(runtime)["fingerprint"]["signals"]["on"]["injury_cleared"]
    assert info["action"] == "replan"


def _daily(rt, day: date, metric: str, value: float) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            daily_unified.insert().values(
                subject_id=1, date=day, metric=metric, value=value, unit="x", source="garmin"
            )
        )


def test_low_readiness_for_several_days_fires_once_per_streak(runtime) -> None:
    _kb(runtime)
    _plan(runtime)
    today = _today(runtime)
    for k in range(20, 3, -1):
        _daily(runtime, today - timedelta(days=k), "hr.resting", 48 + (k % 2))
    _check(runtime)
    for k in (2, 1):
        _daily(runtime, today - timedelta(days=k), "hr.resting", 57)
    assert not _fired(_check(runtime))  # two days (today's value not in yet): no streak
    _daily(runtime, today, "hr.resting", 58)
    assert _fired(_check(runtime)) == ["low_readiness"]
    entry = replan.state(runtime)["fingerprint"]["signals"]["on"]["low_readiness"]
    assert entry["keys"] == [f"low@{(today - timedelta(days=2)).isoformat()}"]
    _daily(runtime, today - timedelta(days=3), "hr.resting", 49)
    assert _check(runtime) is None  # the same streak: once
    assert entry["data"][entry["keys"][0]]["signals"] == ["rhr_up_bpm"]


# --- tests and fitness ---------------------------------------------------------------------------


def test_a_new_threshold_fires_a_rerender_and_a_small_change_does_not(runtime) -> None:
    _kb(runtime)
    _plan(runtime, {"ride": 5.0})

    def confirm(value: float) -> None:
        found = athlete_threshold.propose_threshold(
            runtime.engine, sport="bike", metric="ftp", value=value, unit="W", method="test"
        )
        athlete_threshold.confirm_threshold(runtime.engine, found["id"])

    confirm(250)
    _check(runtime)
    assert not _fired(_check(runtime))
    confirm(252)  # under 2 %
    assert not _fired(_check(runtime))
    confirm(262)
    found = _check(runtime)
    assert _fired(found) == ["new_threshold"]
    key = found["triggers"]["fired"][0].split(":", 1)[1]  # pyright: ignore[reportOptionalSubscript]
    assert key == "bike.ftp=262"
    data = replan.state(runtime)["fingerprint"]["signals"]["on"]["new_threshold"]["data"][key]
    assert data["before"] == 250 and data["value"] == 262 and data["sport"] == "ride"
    assert _check(runtime) is None


def test_fitness_behind_the_plans_curve_for_weeks_fires_once(runtime) -> None:
    _kb(runtime)
    _plan(runtime, weeks_back=10)
    today = _today(runtime)
    this_monday = _monday(today)
    # Planned: a session every other day for ten weeks; done: the first six weeks, then little.
    day = this_monday - timedelta(days=70)
    while day < this_monday:
        plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=day,
            name="Duurloop",
            sport="Run",
            description="- 60m Z2 HR",
            reason="plan",
            author="athlete",
        )
        done_load = 70.0 if day < this_monday - timedelta(days=28) else 5.0
        _activity(runtime, day, "running", 1.0, load=done_load)
        day += timedelta(days=2)
    from vibesynergy.store.schema import athlete_threshold as t

    with runtime.engine.begin() as conn:  # an LTHR, so the planned steps have a load
        conn.execute(
            t.insert().values(
                sport="run",
                metric="lthr",
                value=165,
                unit="bpm",
                method="test",
                status="current",
                history=[],
                date_set=today - timedelta(days=200),
                created_at=_now(),
                updated_at=_now(),
            )
        )
    signals = replan_triggers.signals(runtime, today)
    entry = signals["on"]["fitness_drift"]
    assert len(entry["keys"]) == 1 and entry["keys"][0].startswith("behind@")
    data = entry["data"][entry["keys"][0]]
    assert data["direction"] == "behind" and data["weeks"] >= 2 and data["diff_pct"] <= -15
    # The streak keeps its key: it does not fire again next week.
    again = replan_triggers.signals(runtime, today, previous=signals)
    assert again["on"]["fitness_drift"]["keys"] == entry["keys"]


def test_a_b_race_result_and_the_end_of_the_season(runtime) -> None:
    _kb(runtime)
    _plan(runtime)
    today = _today(runtime)
    b = add_race(runtime.engine, "Hometown 10K", today - timedelta(days=1), "B", sport="run")
    a = add_race(runtime.engine, "Hometown Marathon", today - timedelta(days=2), "A", sport="run")
    _check(runtime)
    _activity(runtime, today - timedelta(days=1), "running", 0.75, distance_m=10000)
    found = _check(runtime)
    assert found == {"triggers": {"fired": [f"race_result:{b}"]}}
    # The A race was already over at the baseline: a new A race over fires the season end.
    _check(runtime)
    assert a
    c = add_race(runtime.engine, "Hometown Half", today - timedelta(days=1), "A", sport="run")
    found = _check(runtime)
    assert f"season_end:{c}" in found["triggers"]["fired"]  # pyright: ignore[reportOptionalSubscript]
    info = replan.state(runtime)["fingerprint"]["signals"]["on"]["season_end"]["data"][c]
    assert info["next_a"] is None
    cause = replan.cause_of(
        runtime,
        {"triggers": {"fired": [f"season_end:{c}"]}},
        {f"season_end:{c}": {"trigger": "season_end", "family": "season_end", "data": info}},
    )
    assert cause["kind"] == "trigger"
    assert "Plan je volgende seizoen" in cause["text"] or "Plan your next season" in cause["text"]


# --- method-specific triggers ------------------------------------------------------------------


def _tests(rt, speeds: list[float]) -> None:
    today = _today(rt)
    for k, speed in enumerate(speeds):
        day = today - timedelta(days=30 * (len(speeds) - k))
        _activity(rt, day, "running", 0.5, purpose="test", avg_speed=speed)


def test_a_method_trigger_fires_only_for_that_method(runtime) -> None:
    _kb(runtime)
    _method_kb(runtime, "maf", "polarised")
    _plan(runtime)
    prefs.save(runtime.settings.data_dir, {"plan_builder": {"method": "polarised", "sport": "run"}})
    _check(runtime)
    _tests(runtime, [3.00, 3.01, 3.01])  # no gain over three tests
    assert not _fired(_check(runtime))
    signals = replan.state(runtime)["fingerprint"]["signals"]
    assert "maf_stagnation" not in signals["on"]
    assert "grey_zone" in signals["on"]  # polarised's own trigger
    prefs.save(runtime.settings.data_dir, {"plan_builder": {"method": "maf", "sport": "run"}})
    _check(runtime)  # the MAF trigger appears: its baseline already has the stagnation
    signals = replan.state(runtime)["fingerprint"]["signals"]
    assert "grey_zone" not in signals["on"]
    assert signals["on"]["maf_stagnation"]["source"] == "method-maf"
    assert signals["on"]["maf_stagnation"]["action"] == "replan"
    _tests(runtime, [3.00])  # a fourth test, still no gain: a new occurrence
    found = _check(runtime)
    assert _fired(found) == ["maf_stagnation"]


def test_a_method_overrides_a_season_trigger_and_a_sport_method_acts_on_its_sport(runtime) -> None:
    _kb(runtime)
    _method_kb(runtime, "friel", "coggan", "css", "norwegian")
    on, off, _roles = replan_triggers.rules(runtime.engine, {"method": "friel"}, ["run"])
    threshold = next(i for i in on if i.id == "new_threshold")
    assert threshold.action == "replan" and threshold.source == "method-friel"
    assert threshold.rule["min_change_pct"] == 2.0  # the season method's key stays
    chosen = {"method": "friel", "sport": "triathlon", "sport_methods": {"ride": "coggan"}}
    on, off, _roles = replan_triggers.rules(runtime.engine, chosen, ["run", "ride", "swim"])
    base = next(i for i in on if i.id == "new_threshold")
    ride = next(i for i in on if i.id == "new_threshold.ride")
    assert base.exclude == ["ride"] and not base.applies("ride") and base.applies("run")
    assert ride.sports == ["ride"] and ride.action == "rerender"
    assert ride.rule["metrics"] == ["ftp"] and ride.source == "method-coggan"
    # A trigger whose data VibeSynergy does not have stays off, named.
    on, off, _roles = replan_triggers.rules(runtime.engine, {"method": "norwegian"}, ["run"])
    assert {
        "id": "lactate_high",
        "source": "method-norwegian",
        "missing": [],
        "why": "no_data",
    } in off
    assert all(i.id != "lactate_high" for i in on)


def test_the_method_articles_triggers_are_complete() -> None:
    import tomllib

    fence = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)
    kb = {"recent": {"missed_share": 0.5}}
    seen = 0
    for path in sorted(DOCS.glob("method-*.md")):
        found = fence.search(path.read_text(encoding="utf-8"))
        assert found
        for tid, rule in (tomllib.loads(found.group(1)).get("triggers") or {}).items():
            merged = {"min_change_pct": 2.0, **rule} if tid == "new_threshold" else rule
            if tid == "new_threshold" and "metrics" not in merged:
                merged["metrics"] = ["ftp"]
            if tid == "race_result":
                merged = {"priorities": ["B"], "lookback_days": 3, **rule}
            assert replan_triggers.missing_keys(tid, merged, kb) == [], (path.name, tid)
            seen += 1
    assert seen >= 10


# --- the run: the cause, the revision and the lightest action --------------------------------


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, coach_runner={"replan": True})
    opened = Runtime.open(settings)
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def test_a_half_week_gives_a_proposal_that_names_it_and_changes_nothing(rt) -> None:
    _kb(rt)
    _plan(rt)
    today = _today(rt)
    # The revision tool checks "on or before today" against the real clock, not FROZEN_NOW.
    real_today = datetime.now(UTC).astimezone(runner.zone(rt)).date()
    session = _session(rt, max(today, real_today) + timedelta(days=3))
    name = f"partial_week:{(_monday(today) - timedelta(days=7)).isoformat()}"
    info = {
        name: {
            "trigger": "partial_week",
            "family": "partial_week",
            "action": "tune",
            "source": "season-method",
            "data": {"monday": name.split(":")[1], "done_h": 1.0, "planned_h": 4.0},
        }
    }
    args = {
        "reason": "Rustiger na een halve week.",
        "sessions": [{"session_id": session, "remove": True}],
    }
    before = plan_revision.latest(rt.engine, 1)
    model = FakeModel(tool_use("vibesynergy_revision_tune", args), done())
    payload = {"changes": {"triggers": {"fired": [name]}}, "trigger_info": info}
    result = runner.run(
        rt, "replan", "replan-partial", today, trigger="replan", payload=payload, client=model
    )
    assert result.status == "done", result.error
    assert plan_revision.latest(rt.engine, 1) == before
    waiting = plan_proposals.pending(rt.engine)
    assert len(waiting) == 1 and waiting[0]["summary"]["action"] == "adjust"
    text = waiting[0]["summary"]["cause"]
    assert "1.0" in text and "4.0" in text
    first = model.requests[0]
    assert "Signaal partial_week" in str(first)
    # His yes carries it out, with the cause in the revision.
    plan_proposals.approve(rt, waiting[0]["id"])
    newest = plan_revision.latest(rt.engine, 1)[0]
    assert newest["cause"]["kind"] == "trigger"
    item = newest["cause"]["items"][0]
    assert item["trigger"] == "partial_week" and item["data"]["planned_h"] == 4.0


def test_a_rerender_without_changes_needs_no_model_call(rt) -> None:
    _kb(rt)
    _plan(rt)
    today = _today(rt)
    _session(rt, today + timedelta(days=3))  # written by hand: never rebuilt
    name = "new_threshold:bike.ftp=262"
    info = {
        name: {
            "trigger": "new_threshold",
            "family": "new_threshold",
            "action": "rerender",
            "source": "season-method",
            "data": {"sport": "ride", "metric": "ftp", "value": 262, "before": 250},
        }
    }
    model = FakeModel()  # any call would fail
    payload = {"changes": {"triggers": {"fired": [name]}}, "trigger_info": info}
    result = runner.run(
        rt, "replan", "replan-rerender", today, trigger="replan", payload=payload, client=model
    )
    assert result.status == "done" and result.stop == "no_change", result.error
    assert model.requests == []


def test_a_replan_trigger_rebuilds_from_next_monday(rt) -> None:
    today = _today(rt)
    found = {"triggers": {"fired": ["injury_cleared:inj_1@x"]}}
    info = {"injury_cleared:inj_1@x": {"action": "replan"}}
    first = replan.first_affected(rt, found, {}, today, info)
    assert first == today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    assert (
        replan.first_affected(rt, found, {}, today, {"injury_cleared:inj_1@x": {"action": "tune"}})
        is None
    )
