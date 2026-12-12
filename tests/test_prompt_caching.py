"""Prompt caching of the AI coach runner (#260): one stable shared prefix, the TTL, keep warm,
re-run collapsing, the cost and cache report and the per-provider cache fields.

The model is a scripted fake; nothing leaves the test. All data is synthetic.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_coach_runner import KEY, FakeModel, done, tool_use

from vibesynergy.coach_runner import caching, pricing, runner, triggers
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import OpenAICompatClient
from vibesynergy.coach_runner.tools import ToolBox
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

TAILNET = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{TAILNET}:8447"}
DAY = date(2026, 11, 2)


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, server={"public_url": f"https://{TAILNET}"})
    rt = Runtime.open(settings)
    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    yield rt
    rt.close()


def usage(inp=1000, out=200, write=0, read=0, write_1h=0):
    found = {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_creation_input_tokens": write,
        "cache_read_input_tokens": read,
    }
    if write_1h:
        found["cache_creation"] = {
            "ephemeral_5m_input_tokens": write - write_1h,
            "ephemeral_1h_input_tokens": write_1h,
        }
    return found


def one_turn(**u):
    return {
        "content": [{"type": "text", "text": "Klaar."}],
        "stop_reason": "end_turn",
        "usage": usage(**u),
    }


def first_request(rt, job, key, day, **u):
    model = FakeModel(one_turn(**u))
    runner.run(rt, job, key, day, client=model)
    return model.requests[0]


# --- the shared prefix ------------------------------------------------------------------------


def test_the_cached_prefix_is_byte_identical_across_days_runs_and_tasks(rt):
    one = first_request(rt, "morning", "a", DAY)
    two = first_request(rt, "morning", "b", DAY + timedelta(days=1))
    other = first_request(rt, "evening", "c", DAY + timedelta(days=2))
    assert json.dumps(one["tools"]) == json.dumps(two["tools"]) == json.dumps(other["tools"])
    assert json.dumps(one["system"][:2]) == json.dumps(two["system"][:2])
    assert json.dumps(one["system"][:2]) == json.dumps(other["system"][:2])
    # The same task's prompt block is the same too; another task has its own.
    assert one["system"][2] == two["system"][2] and other["system"][2] != one["system"][2]
    names = [t["name"] for t in one["tools"]]
    assert names == sorted(names)  # a fixed tool order
    prefix = "\n".join(block["text"] for block in one["system"][:2])
    for day in (DAY, DAY + timedelta(days=1)):
        assert day.isoformat() not in prefix  # nothing per run in the prefix
    assert '<context name="athlete"' in prefix and '<context name="coach_memory"' in prefix
    # The run's own context (date, safety, races) comes after the breakpoints.
    start = one["messages"][0]["content"]
    assert DAY.isoformat() in start and '<context name="safety"' in start
    assert '<context name="athlete"' not in start and '<context name="race_calendar"' in start
    rows = [runner.get_run(rt, "morning", k)["harness"]["cache"] for k in ("a", "b")]
    assert rows[0]["fingerprint"] == rows[1]["fingerprint"]
    assert rows[0]["family"] == "coach" and rows[0]["provider"] == "anthropic"


def test_breakpoints_and_ttl(rt):
    first = first_request(rt, "morning", "a", DAY)
    one_hour = {"type": "ephemeral", "ttl": "1h"}
    assert first["system"][1]["cache_control"] == one_hour  # the shared prefix
    assert first["system"][2]["cache_control"] == one_hour  # the task's prompt
    assert "cache_control" not in first["system"][0]
    assert first["cache_control"] == {"type": "ephemeral"}  # the moving 5-minute breakpoint
    runner_settings.save(rt, {"caching": {"ttl": "5m"}})
    short = first_request(rt, "morning", "b", DAY)
    assert short["system"][1]["cache_control"] == {"type": "ephemeral"}
    assert short["system"][2]["cache_control"] == {"type": "ephemeral"}
    assert runner.get_run(rt, "morning", "b")["harness"]["cache"]["ttl"]["prefix"] == "5m"


def test_auto_ttl_follows_the_measured_spacing():
    model = "claude-opus-5-5"
    assert caching.pick_ttl([], model)[0] == "1h"  # no history yet: runs cluster
    assert caching.pick_ttl([timedelta(minutes=20)] * 10, model)[0] == "1h"
    assert caching.pick_ttl([timedelta(hours=5)] * 10, model)[0] == "5m"
    assert caching.pick_ttl([timedelta(minutes=2)] * 10, model)[0] == "5m"


def test_a_tool_shown_for_the_shared_prefix_is_refused_outside_its_task(rt):
    model = FakeModel(
        tool_use("vibesynergy_kb_propose_change", {"kind": "rule"}, n=1),
        done(),
    )
    runner.run(rt, "morning", "a", DAY, client=model)
    names = {t["name"] for t in model.requests[0]["tools"]}
    assert "vibesynergy_kb_propose_change" in names  # in the shared tool set
    result = model.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "not available in this task" in result["content"]


def test_the_insight_family_keeps_its_own_small_tool_set(rt):
    coach = ToolBox(rt, caching.offer_scopes("coach"))
    from vibesynergy.coach_runner.tools import INSIGHT_SCOPES, INSIGHT_TOOLS

    insight = ToolBox(rt, INSIGHT_SCOPES, only=INSIGHT_TOOLS, offer=caching.offer_scopes("insight"))
    assert {t["name"] for t in insight.definitions()} <= INSIGHT_TOOLS
    assert "vibesynergy_today" in {t["name"] for t in coach.definitions()}


def test_providers_without_breakpoints_get_no_cache_markers(rt):
    runner_settings.save(rt, {"tasks": {"morning": {"provider": "openai", "model": "gpt-5"}}})
    first = first_request(rt, "morning", "a", DAY)
    assert "cache_control" not in first
    assert all("cache_control" not in block for block in first["system"])
    cache = runner.get_run(rt, "morning", "a")["harness"]["cache"]
    assert cache["provider"] == "openai" and cache["ttl"] is None


# --- per provider -----------------------------------------------------------------------------


class Http:
    def __init__(self, cached=0):
        self.calls = []
        self.cached = cached

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        body = {
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": self.cached},
            },
        }

        class Response:
            status_code = 200

            @staticmethod
            def json():
                return body

        return Response()


REQUEST = {"model": "m", "max_tokens": 100, "messages": [{"role": "user", "content": "Go"}]}


def test_openai_gets_a_cache_key_and_reports_cached_tokens():
    http = Http(cached=800)
    client = OpenAICompatClient(
        "https://api.example.test/v1", "sk-x", http=http, provider="openai", cache_key="k1"
    )
    answer = client.create(REQUEST)
    assert http.calls[0]["json"]["prompt_cache_key"] == "k1"
    assert answer["usage"]["cache_read_input_tokens"] == 800
    assert answer["usage"]["input_tokens"] == 200


def test_xai_gets_a_conversation_id_and_local_hints_only_when_on():
    http = Http()
    OpenAICompatClient(
        "https://api.example.test/v1", "xai-x", http=http, provider="xai", cache_key="k1"
    ).create(REQUEST)
    assert http.calls[0]["headers"]["x-grok-conv-id"] == "k1"
    assert "prompt_cache_key" not in http.calls[0]["json"]
    OpenAICompatClient("http://localhost/v1", None, http=http, provider="local").create(REQUEST)
    assert "cache_prompt" not in http.calls[1]["json"]
    OpenAICompatClient(
        "http://localhost/v1", None, http=http, provider="local", local_hints=True
    ).create(REQUEST)
    assert http.calls[2]["json"]["cache_prompt"] is True and http.calls[2]["json"]["keep_alive"]


# --- pricing and the report -------------------------------------------------------------------


def test_one_hour_writes_cost_twice_the_input():
    counts = pricing.tokens(usage(inp=0, out=0, write=1_000_000, write_1h=1_000_000))
    assert counts["cache_write_1h"] == 1_000_000
    assert pricing.cost_usd(counts, "claude-opus-5-5") == pytest.approx(8.0)
    short = pricing.tokens(usage(inp=0, out=0, write=1_000_000))
    assert pricing.cost_usd(short, "claude-opus-5-5") == pytest.approx(5.0)


def test_the_report_shows_runs_tokens_cost_and_hit_rate(rt):
    first_request(rt, "morning", "a", DAY, inp=1000, write=3000, read=0)
    first_request(rt, "morning", "b", DAY, inp=1000, write=0, read=4000)
    now = utc_now()
    found = caching.report(rt, now - timedelta(days=1), now + timedelta(minutes=1))
    row = next(r for r in found["jobs"] if r["job"] == "morning")
    assert row["provider"] == "anthropic" and row["runs"] == 2
    assert row["input_tokens"] == 2000 and row["cache_write_tokens"] == 3000
    assert row["cache_read_tokens"] == 4000 and row["cost_usd"] > 0
    assert row["hit_rate"] == pytest.approx(4000 / 9000, abs=1e-4)
    # In Coach → Settings, and for an AI app in vibesynergy_model_runs.
    client = TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")
    data = client.get("/api/coach-runner").json()["data"]
    assert data["cache_report"]["jobs"][0]["hit_rate"] is not None
    assert data["caching"] == {"keep_warm": True, "ttl": "auto", "local_hints": False}
    assert data["cache_control"]["anthropic"] == ["breakpoints", "ttl", "keep_warm"]
    text, error = ToolBox(rt, frozenset({"read"})).call(
        "vibesynergy_model_runs", {"model_id": "ai_coach"}
    )
    assert not error
    jobs = json.loads(text)["data"]["jobs"]
    assert any(j["job"] == "morning" and j["hit_rate"] for j in jobs)


def test_the_report_names_the_parts_that_changed_in_the_prefix(rt):
    from sqlalchemy import update

    from vibesynergy.store.schema import coach_run

    first_request(rt, "morning", "a", DAY)
    first_request(rt, "morning", "b", DAY)
    rows = runner.get_run(rt, "morning", "a")
    cache = dict(rows["harness"]["cache"])
    # As if the coach memory changed before the second run: the prefix is written again.
    changed = {**cache, "fingerprint": "other", "parts": {**cache["parts"], "coach_memory": "x"}}
    with rt.engine.begin() as conn:
        conn.execute(
            update(coach_run)
            .where(coach_run.c.run_key == "b")
            .values(harness={**rows["harness"], "cache": changed})
        )
    now = utc_now()
    found = caching.report(rt, now - timedelta(days=1), now + timedelta(minutes=1))
    assert found["prefix_rebuilds"][-1]["changed"] == ["coach_memory"]


# --- keep warm --------------------------------------------------------------------------------


def _window_around(rt, moment):
    local = moment.astimezone(runner.zone(rt))
    start = (local - timedelta(hours=1)).strftime("%H:%M")
    end = (local + timedelta(hours=2)).strftime("%H:%M")
    runner_settings.save(rt, {"contact": {"on": True, "start": start, "end": end}})


def _evening_at(rt, moment):
    local = moment.astimezone(runner.zone(rt))
    runner_settings.save(
        rt, {"schedule": {"evening": {"on": True, "time": local.strftime("%H:%M")}}}
    )


def _everything_off(rt):
    off = {job: {"on": False} for job in ("morning", "evening", "weekly", "monthly", "kb")}
    runner_settings.save(rt, {"schedule": off})


def test_keep_warm_when_a_next_call_is_expected_and_it_is_cheaper(rt, monkeypatch):
    _everything_off(rt)
    run = first_request(rt, "morning", "a", DAY, write=20_000)
    now = utc_now() + timedelta(minutes=52)
    _window_around(rt, now)
    cfg = runner_settings.load(rt)
    quiet = caching.decide(rt, cfg, "coach", now)
    assert quiet["keep"] is False and quiet["why"] == "no call expected within the hour"
    _evening_at(rt, now + timedelta(minutes=25))
    cfg = runner_settings.load(rt)
    found = caching.decide(rt, cfg, "coach", now)
    assert found["keep"] is True and found["chance"] == 1.0
    assert found["cost_usd"] < found["write_cost_usd"]  # visible in the report
    items = caching.due(rt, cfg, now)
    assert len(items) == 1 and items[0]["job"] == caching.KEEP_WARM_JOB
    model = FakeModel(
        {"content": [], "stop_reason": "max_tokens", "usage": usage(inp=3, out=0, read=21_000)}
    )
    # The test lives at `now`, 52 minutes ahead of the real clock. The call itself stamps its
    # start with the clock of the caching module: put that clock at `now` too, so a slow
    # machine cannot move the refreshed expiry back into the lead window (a second keep-warm
    # with another minute in its run key).
    monkeypatch.setattr(caching, "utc_now", lambda: now)
    result = caching.keep_warm(rt, items[0]["run_key"], DAY, items[0]["payload"], client=model)
    assert result.status == "done" and result.cost_usd > 0
    sent = model.requests[0]
    assert sent["max_tokens"] == 0 and "cache_control" not in sent
    assert sent["tools"] == run["tools"] and sent["system"] == run["system"][:2]
    assert sent["thinking"] == run["thinking"]  # the same settings as the real calls
    row = runner.get_run(rt, caching.KEEP_WARM_JOB, items[0]["run_key"])
    assert row["cache_read_tokens"] == 21_000 and row["status"] == "done"
    # It counts toward the month and shows in the report; no second one for this expiry.
    assert runner.usage(rt)["cost_usd"] >= row["cost_usd"]
    report = caching.report(rt, utc_now() - timedelta(days=1), utc_now() + timedelta(hours=2))
    assert report["keep_warm"]["calls"] == 1
    assert report["keep_warm"]["last_decision"]["write_cost_usd"] > 0
    # The call refreshed the lifetime: the prefix is no longer about to expire, so no second one.
    assert caching.decide(rt, cfg, "coach", now)["why"] == "not about to expire"
    assert caching.due(rt, cfg, now) == []


def test_no_keep_warm_when_off_outside_active_hours_or_for_other_providers(rt):
    _everything_off(rt)
    first_request(rt, "morning", "a", DAY)
    now = utc_now() + timedelta(minutes=52)
    _evening_at(rt, now + timedelta(minutes=25))
    local = now.astimezone(runner.zone(rt))
    runner_settings.save(
        rt,
        {
            "contact": {
                "on": True,
                "start": (local + timedelta(hours=3)).strftime("%H:%M"),
                "end": (local + timedelta(hours=5)).strftime("%H:%M"),
            }
        },
    )
    cfg = runner_settings.load(rt)
    assert caching.decide(rt, cfg, "coach", now)["why"] == "outside the active hours"
    _window_around(rt, now)
    runner_settings.save(rt, {"caching": {"keep_warm": False}})
    cfg = runner_settings.load(rt)
    assert caching.decide(rt, cfg, "coach", now)["why"] == "switched off"
    runner_settings.save(
        rt,
        {
            "caching": {"keep_warm": True},
            "tasks": {"morning": {"provider": "openai", "model": "gpt-5"}},
        },
    )
    first_request(rt, "morning", "b", DAY)
    cfg = runner_settings.load(rt)
    found = caching.decide(rt, cfg, "coach", utc_now() + timedelta(minutes=52))
    assert found["keep"] is False and "provider" in found["why"]


def test_a_keep_warm_after_the_prefix_changed_is_skipped(rt):
    first_request(rt, "morning", "a", DAY)
    model = FakeModel()
    payload = {"family": "coach", "model": "claude-opus-5-5", "fingerprint": "stale"}
    result = caching.keep_warm(rt, "coach-x", DAY, payload, client=model)
    assert result.status == "skipped" and result.stop == "prefix_changed"
    assert model.requests == []


# --- re-run collapsing ------------------------------------------------------------------------


def test_the_collapse_window_is_a_setting(rt):
    cfg = runner_settings.load(rt)
    assert cfg.advice["collapse_minutes"] == triggers.DEFAULT_COLLAPSE_MINUTES
    runner_settings.save(rt, {"advice": {"collapse_minutes": 20}})
    cfg = runner_settings.load(rt)
    assert triggers.collapse_window(cfg) == timedelta(minutes=20)
    assert triggers.max_wait(cfg) == timedelta(minutes=60)
    assert cfg.advice["max_runs"] == triggers.DEFAULT_MAX_RUNS  # the daily cap stays
    with pytest.raises(runner_settings.RunnerSettingsError):
        runner_settings.save(rt, {"advice": {"collapse_minutes": 0}})
    with pytest.raises(runner_settings.RunnerSettingsError):
        runner_settings.save(rt, {"caching": {"ttl": "2h"}})
    client = TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")
    saved = client.post(
        "/api/coach-runner/settings",
        json={"advice": {"collapse_minutes": 5}, "caching": {"keep_warm": False, "ttl": "1h"}},
        headers=WRITE,
    ).json()["data"]
    assert saved["advice"]["collapse_minutes"] == 5
    assert saved["caching"]["keep_warm"] is False and saved["caching"]["ttl"] == "1h"
