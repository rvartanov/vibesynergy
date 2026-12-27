"""AI cost proposal, part B: a smaller fixed context per task, the day's insights in one run
with the evening report, and replans once a day except for an injury or an illness.

All names and data are synthetic; the model is never called."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import datetime, time, timedelta
from pathlib import Path

import anyio
import pytest
from sqlalchemy import select
from test_coach_runner import KEY
from tests_helpers import add_race

from vibesynergy.coach_runner import (
    batching,
    caching,
    registry,
    replan,
    runner,
    schedule,
    task_tools,
)
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.tools import ToolBox, _shrink_check, slim_schema
from vibesynergy.core.config import ConfigError
from vibesynergy.core.config import _validate as validate
from vibesynergy.query.agent_events import ACTIVITY_PUBLISHED
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import injury
from vibesynergy.store.schema import job as job_table

PROMPTS = Path(__file__).resolve().parents[1] / "docs" / "coach-prompts"
OWN_LISTS = ("insight", "chat")  # their own tool lists, elsewhere


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, coach_runner={"replan": True})
    opened = Runtime.open(settings)
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _at(rt, hour: int, minute: int = 0, days: int = 0) -> datetime:
    """A moment in the athlete's time zone, ``days`` after a fixed synthetic day."""
    day = datetime(2030, 3, 4).date() + timedelta(days=days)
    return datetime.combine(day, time(hour, minute), tzinfo=runner.zone(rt))


# --- the tools each task is shown -------------------------------------------------------------


def _model_tasks() -> list[str]:
    return [t.id for t in registry.TASKS if t.runs == "model" and t.id not in OWN_LISTS]


@pytest.mark.parametrize("job", _model_tasks())
def test_every_tool_a_task_prompt_names_is_in_its_list(job) -> None:
    """A tool the prompt asks for and the task is not shown would fail the run."""
    path = PROMPTS / f"{registry.BY_ID[job].prompt}.md"
    named = set(re.findall(r"vibesynergy_[a-z_]+[a-z]", path.read_text(encoding="utf-8")))
    shown = task_tools.only(caching.family(job))
    assert shown is not None
    assert named <= shown, sorted(named - shown)


def test_each_family_sees_a_smaller_tool_list(runtime) -> None:
    every = ToolBox(runtime, caching.offer_scopes("coach")).definitions()
    full = len(json.dumps(every))
    names = {d["name"] for d in every}
    for fam, tools in task_tools.FAMILY_TOOLS.items():
        assert tools <= names, (fam, sorted(tools - names))  # no unknown tool names
        shown = ToolBox(runtime, caching.offer_scopes("coach"), only=tools).definitions()
        assert len(json.dumps(shown)) < 0.7 * full, fam
    # The day's advice: no knowledge-base writes, no intervals.icu, no threshold tests.
    coach = task_tools.only("coach") or frozenset()
    assert "vibesynergy_kb_get" in coach and "vibesynergy_kb_search" in coach
    assert "vibesynergy_kb_upsert" not in coach
    assert "vibesynergy_kb_upsert" in (task_tools.only("kb") or frozenset())
    assert "vibesynergy_revision_tune" in (task_tools.only("replan") or frozenset())


def test_the_tool_schemas_are_slimmed_without_losing_a_parameter(runtime) -> None:
    """#913: the generated titles and the null form of optional parameters go; every tool
    keeps its parameters, its required list and each parameter's types and values."""
    box = ToolBox(runtime, caching.offer_scopes("coach"))
    whole = {t.name: t.input_schema for t in anyio.run(box._server.list_tools)}
    before = json.dumps(whole)

    def says(part: dict) -> set[str]:
        """The non-null forms a parameter takes, without their titles."""
        forms = part.get("anyOf") or [part]
        kept = [{k: f[k] for k in ("type", "enum", "$ref") if k in f} for f in forms]
        return {json.dumps(f, sort_keys=True) for f in kept if f != {"type": "null"}}

    shown = {d["name"]: d["input_schema"] for d in box.definitions()}
    for name, schema in shown.items():
        full = whole[name]
        assert schema.get("required") == full.get("required"), name
        assert list(schema["properties"]) == list(full["properties"]), name
        for key, part in schema["properties"].items():
            assert says(part) == says(full["properties"][key]), (name, key)
            assert not isinstance(part.get("title"), str), (name, key)
            other = full["properties"][key].get("default")
            assert other is None or part["default"] == other, (name, key)
    assert "title" in shown["vibesynergy_kb_propose_change"]["properties"]  # a real parameter
    assert len(json.dumps(shown)) < 0.7 * len(json.dumps({n: whole[n] for n in shown}))
    assert json.dumps(whole) == before  # what an AI app over MCP gets is untouched


def test_slim_schema_keeps_a_null_that_means_something() -> None:
    null = {"type": "null"}
    given = {
        "type": "object",
        "title": "Args",
        "required": ["must"],
        "properties": {
            "must": {"anyOf": [{"type": "string"}, null], "title": "Must"},
            "count": {"anyOf": [{"type": "integer"}, null], "default": 5, "title": "Count"},
            "free": {"anyOf": [{"type": "string"}, null], "default": None, "title": "Free"},
            "many": {
                "anyOf": [{"type": "string"}, {"type": "integer"}, null],
                "default": None,
            },
        },
    }
    assert slim_schema(given) == {
        "type": "object",
        "required": ["must"],
        "properties": {
            "must": {"anyOf": [{"type": "string"}, null]},
            "count": {"anyOf": [{"type": "integer"}, null], "default": 5},
            "free": {"type": "string"},
            "many": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
        },
    }


def test_tasks_of_one_family_share_the_cached_prefix(runtime) -> None:
    """The morning run still warms the cache for a check-in; a report has its own."""
    assert caching.family("morning") == caching.family("checkin") == "coach"
    assert caching.family("weekly") == "report" and caching.family("insight") == "insight"
    day = datetime(2030, 3, 4).date()

    def prefix(job: str) -> str:
        fam = caching.family(job)
        box = ToolBox(runtime, caching.offer_scopes("coach"), only=task_tools.only(fam))
        return caching.build_prefix(runtime, fam, box.definitions(), day).fingerprint

    assert prefix("morning") == prefix("checkin") != prefix("weekly")


def test_knowledge_base_articles_are_read_on_request(runtime) -> None:
    """No article body in the shared prefix; the rules say how to read one."""
    from vibesynergy.coach_runner import context, prompts
    from vibesynergy.query import knowledge

    knowledge.upsert_article(
        runtime.engine,
        slug="synthetic-method",
        title="Synthetic method",
        body_md="A synthetic article body that only a tool call reads.",
        topic="training",
        author="test",
    )
    stable = context.stable(runtime, datetime(2030, 3, 4).date())["text"]
    assert "only a tool call reads" not in stable
    rules = prompts.harness_rules("morning")
    assert "vibesynergy_kb_search" in rules and "vibesynergy_kb_get" in rules


def test_the_chat_cuts_tool_results_at_8000_characters(runtime) -> None:
    assert runner_settings.DEFAULT_CHAT_TOOL_RESULT_CHARS == 8_000
    assert runner_settings.load(runtime).chat_tool_result_chars == 8_000


def test_a_season_sized_check_still_fits_the_chat_limit() -> None:
    """The plan check stays valid JSON at 8,000 characters, its other long lists give way
    before the findings do, and what was left out is counted."""
    findings = [
        {
            "id": f"synthetic.check_{n % 3}",
            "where": {"week": n % 30 + 1},
            "found": {"en": f"Finding {n}: " + "x" * 200, "nl": "y" * 200},
            "check": "A rule text. " * 20,
            "rests_on": {"source": "kb:synthetic", "text": "A source. " * 20},
        }
        for n in range(60)
    ]
    skipped = [{"check": f"synthetic.other_{n}", "why": "z" * 120} for n in range(80)]
    text = json.dumps({"data": {"findings": findings, "not_checked": skipped}, "meta": {}})
    out = _shrink_check(text, 8_000)
    assert len(out) <= 8_000
    data = json.loads(out)["data"]
    assert data["findings"] and data["more"]["findings_not_shown"] == 60 - len(data["findings"])
    assert data["more"]["not_checked_not_shown"] == 80 - len(data["not_checked"])


# --- the day's insights in one run with the evening report -----------------------------------


def _fixed(rt) -> None:
    """The insight timing "At a fixed time" (no time set: the evening report's)."""
    runner_settings.save(rt, {"tasks": {"insight": {"timing": "fixed"}}})


def _publish(rt, conn, event_id: str, group: str):
    return schedule.on_agent_event(
        rt,
        conn,
        {
            "type": ACTIVITY_PUBLISHED,
            "id": event_id,
            "data": {"activities": [{"id": group, "local_date": "2030-03-04"}]},
        },
    )


def _insight_jobs(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table.c.payload, job_table.c.run_after).where(
                job_table.c.kind == schedule.JOB
            )
        ).all()
    return [
        {**p, "run_after": at} for p, at in rows if isinstance(p, dict) and p["job"] == "insight"
    ]


def test_the_days_insights_wait_for_the_evening_and_go_in_one_run(rt, monkeypatch) -> None:
    _fixed(rt)
    morning = _at(rt, 8)
    monkeypatch.setattr(schedule, "utc_now", lambda: morning)
    evening = batching.evening_at(rt, runner_settings.load(rt), morning)
    with rt.engine.begin() as conn:
        assert _publish(rt, conn, "evt_a", "garmin:101") is not None
    with rt.engine.begin() as conn:
        assert _publish(rt, conn, "evt_b", "garmin:102") is None  # joins the bundle
    (job,) = _insight_jobs(rt)
    assert job["payload"]["activity_ids"] == ["garmin:101", "garmin:102"]
    assert job["payload"]["bundle"] == ["evt_a", "evt_b"]
    assert schedule._aware(job["run_after"]) == evening  # pyright: ignore[reportPrivateUsage]
    with rt.engine.connect() as conn:
        assert schedule.insight_waits(conn, "garmin:102", morning) == evening
    # After the evening moment a workout gets its insight at once, in a run of its own.
    late = evening + timedelta(minutes=30)
    monkeypatch.setattr(schedule, "utc_now", lambda: late)
    with rt.engine.begin() as conn:
        assert _publish(rt, conn, "evt_c", "garmin:103") is not None
    later = [j for j in _insight_jobs(rt) if j["run_key"] == "evt_c"]
    assert "bundle" not in later[0]["payload"]


def test_a_full_bundle_starts_a_second_one(rt, monkeypatch) -> None:
    _fixed(rt)
    monkeypatch.setattr(schedule, "utc_now", lambda: _at(rt, 9))
    for n in range(7):
        with rt.engine.begin() as conn:
            _publish(rt, conn, f"evt_{n}", f"garmin:{200 + n}")
    sizes = sorted(len(j["payload"]["activity_ids"]) for j in _insight_jobs(rt))
    assert sizes == [2, 5]


def test_insights_go_at_once_with_the_bundle_switched_off(rt, monkeypatch) -> None:
    _fixed(rt)
    rt.settings.coach_runner["insight_batch"] = False
    now = _at(rt, 8)
    monkeypatch.setattr(schedule, "utc_now", lambda: now)
    with rt.engine.begin() as conn:
        _publish(rt, conn, "evt_a", "garmin:101")
    (job,) = _insight_jobs(rt)
    assert schedule._aware(job["run_after"]) == now  # pyright: ignore[reportPrivateUsage]


def test_config_checks_the_batch_switches(runtime) -> None:
    validate(replace(runtime.settings, coach_runner={"insight_batch": False, "replan_batch": True}))
    with pytest.raises(ConfigError, match="insight_batch must be true or false"):
        validate(replace(runtime.settings, coach_runner={"insight_batch": "no"}))


# --- replans once a day, except for an injury or an illness ----------------------------------


def _start(rt, now: datetime) -> None:
    replan.due(rt, runner_settings.load(rt), now)  # the first check stores the fingerprint


def _add(rt, kind: str, now: datetime) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            injury.insert().values(
                id=f"{kind}_1",
                subject_id=1,
                body_part="general" if kind == "illness" else "calf",
                side="none",
                kind=kind,
                title="Synthetic",
                onset=now.date(),
                status="active",
                notes="",
                created_at=now,
                updated_at=now,
            )
        )


def test_a_race_change_waits_for_the_evening(rt) -> None:
    cfg = runner_settings.load(rt)
    morning = _at(rt, 8)
    _start(rt, morning)
    add_race(rt.engine, "Hometown 10K", morning.date() + timedelta(days=40), "B")
    replan.due(rt, cfg, morning)
    assert replan.due(rt, cfg, morning + timedelta(hours=2)) is None  # quiet, but waits
    evening = batching.evening_at(rt, cfg, morning)
    item = replan.due(rt, cfg, evening)
    assert item is not None and "races" in item["payload"]["changes"]


@pytest.mark.parametrize("kind", ["injury", "illness"])
def test_an_injury_or_illness_waits_for_the_evening_and_only_proposes(rt, kind) -> None:
    cfg = runner_settings.load(rt)
    morning = _at(rt, 8)
    _start(rt, morning)
    _add(rt, kind, morning)
    replan.due(rt, cfg, morning)
    assert replan.due(rt, cfg, morning + timedelta(minutes=10)) is None
    item = replan.due(rt, cfg, batching.evening_at(rt, cfg, morning))
    assert item is not None and kind in item["payload"]["changes"]
    assert replan.proposes(item["payload"]["changes"])


def test_an_older_fingerprint_has_no_illness_change(rt) -> None:
    morning = _at(rt, 8)
    _add(rt, "illness", morning - timedelta(days=3))
    current = replan.fingerprint(rt, morning.date())
    older = {k: v for k, v in current.items() if k != "illness"}
    assert "illness" not in replan.changes(older, current)
    assert replan.changes({**older, "illness": []}, current)["illness"]["started"]


def test_the_cause_names_an_illness(rt) -> None:
    cause = replan.cause_of(rt, {"illness": {"started": ["x@1"]}})
    assert cause["kind"] == "illness"


def test_one_replan_a_day_by_default(rt) -> None:
    assert replan.per_day(rt) == 1 == replan.DEFAULT_PER_DAY


def test_every_family_may_read_the_texts_the_recent_words_block_names() -> None:
    from vibesynergy.coach_runner import recent_words

    named = set(re.findall(r"vibesynergy_[a-z_]+[a-z]", recent_words.HOW))
    for fam, shown in task_tools.FAMILY_TOOLS.items():
        assert named <= shown, (fam, sorted(named - shown))


def test_a_comment_on_a_revision_does_not_wait_for_the_evening(rt) -> None:
    assert "comments" in replan.URGENT_KINDS


def test_a_write_result_is_not_cut_at_the_small_read_limit(runtime) -> None:
    """The chat reads a write's undo and link from its JSON; that result keeps the larger limit."""
    import types

    box = ToolBox(runtime, caching.offer_scopes("coach"), max_result_chars=1000)
    body = json.dumps({"data": {"status": "applied", "change_id": 7, "pad": "x" * 3000}})

    async def call_tool(name, arguments):
        block = types.SimpleNamespace(type="text", text=body)
        return types.SimpleNamespace(content=[block], is_error=False)

    box._server.call_tool = call_tool  # pyright: ignore[reportAttributeAccessIssue]
    box._allowed |= {"vibesynergy_plan_session_set", "vibesynergy_today"}
    written, _ = box.call("vibesynergy_plan_session_set", {})
    assert json.loads(written)["data"]["change_id"] == 7
    read, _ = box.call("vibesynergy_today", {})
    assert len(read) < 1200 and "[cut" in read
