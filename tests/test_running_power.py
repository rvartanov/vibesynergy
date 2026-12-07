"""Running power: threshold and zones from the run test, set on the platforms too (#327).

All data here is made up (laps, streams, devices); Garmin and intervals.icu are fakes.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_threshold_tests import _activity, _by_metric, _mark, _raw
from test_thresholds import TODAY, FakeGarmin, FakeIcu, _icu_settings

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import (
    knowledge,
    threshold_push,
    threshold_tests,
    thresholds,
    views,
    workout_method,
)
from vibesynergy.store.schema import activity
from vibesynergy.store.schema import athlete_threshold as threshold_table

SEVEN = {"model": "made_up_seven", "upper_pct": [80, 88, 95, 105, 115, 128]}


def _with_device(rt, gid: str, device: str | None, sport: str = "running") -> None:
    """The source row of a fixture activity, with the device that recorded it."""
    source, source_id = gid.split(":", 1)
    with rt.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source=source,
                source_id=source_id,
                subject_id=1,
                start_utc=utc_now(),
                local_date=TODAY,
                sport=sport,
                device=device,
                extra={},
                raw_item_id=_raw(rt),
                updated_at=utc_now(),
            )
        )


def _run_test(rt, gid: str = "garmin:31", *, power: float | None = 250.0) -> str:
    gid = _activity(
        rt,
        gid,
        "running",
        elapsed=3300,
        laps=[
            {"seconds": 900, "distance_m": 2500, "avg_power": 180},
            {"seconds": 1800, "distance_m": 6000, "avg_power": power},  # the 30' test
            {"seconds": 600, "distance_m": 1500, "avg_power": 170},
        ],
    )
    _mark(rt, gid)
    return gid


def _method_change(rt, old: str, new: str) -> None:
    body = knowledge.get_article(rt.engine, workout_method.SLUG)["body_md"]
    assert old in body
    proposal = knowledge.propose_change(
        rt.engine,
        kind="article",
        target=workout_method.SLUG,
        rationale="made-up test values",
        author="client:coach",
        changes={"body_md": body.replace(old, new)},
    )
    knowledge.approve_proposal(rt.engine, proposal["id"], actor="user")


# --- the method -----------------------------------------------------------------------------


def test_the_seed_holds_the_running_power_method() -> None:
    method = workout_method.seed_method()
    model = method.settings[workout_method.RUN_POWER]
    assert model["upper_pct"] == sorted(model["upper_pct"])
    assert model["model"]
    assert method.values("run_test")["evaluation"]["power_pct"] > 0


def test_an_article_without_running_power_has_no_zones_and_names_it() -> None:
    body = workout_method.seed_body() or ""
    start = body.index("\n[run_power]\n") + 1
    end = body.index("\n[fixed_kinds]\n") + 1
    method = workout_method.from_body(body[:start] + body[end:], version=2)
    assert workout_method.RUN_POWER not in method.settings
    assert workout_method.RUN_POWER in method.missing


@pytest.mark.parametrize(
    "table",
    [
        '[run_power]\nmodel = "x"\nupper_pct = [90, 80]\n',  # not ascending
        "[run_power]\nupper_pct = [80, 90]\n",  # no model
    ],
)
def test_a_running_power_table_in_the_wrong_form_is_not_used(table: str) -> None:
    body = workout_method.seed_body() or ""
    start = body.index("\n[run_power]\n") + 1
    end = body.index("\n[fixed_kinds]\n") + 1
    method = workout_method.from_body(body[:start] + table + "\n" + body[end:], version=2)
    assert workout_method.RUN_POWER not in method.settings


# --- the run test ---------------------------------------------------------------------------


def test_the_run_test_gives_a_running_power_threshold_with_its_source(runtime):
    gid = _run_test(runtime)
    _with_device(runtime, gid, "Made-up watch 1")
    result = threshold_tests.propose(runtime.engine, runtime.parquet, gid)
    values, _ = _by_metric(result)
    # The seed: power_pct = 100 over the same 30' lap as the pace.
    assert values["threshold_power"]["value"] == 250
    assert values["threshold_power"]["basis"]["lap"] == 2
    assert values["threshold_power"]["power_source"] == "Made-up watch 1"
    assert "power_source" not in values["threshold_pace"]
    with runtime.engine.connect() as conn:
        row = (
            conn.execute(
                select(threshold_table).where(threshold_table.c.metric == "threshold_power")
            )
            .mappings()
            .one()
        )
    assert row["status"] == "proposed" and row["source_device"] == "Made-up watch 1"
    proposal = next(
        p
        for p in thresholds.overview(runtime.engine, today=TODAY, icu_settings=lambda: [])[
            "proposals"
        ]
        if p["metric"] == "threshold_power"
    )
    assert proposal["power_source"] == "Made-up watch 1"


def test_the_share_comes_from_the_method(runtime):
    _method_change(
        runtime,
        "evaluation = { lthr_last_minutes = 20, power_pct = 100 }",
        "evaluation = { lthr_last_minutes = 20, power_pct = 90 }",
    )
    gid = _run_test(runtime)
    values, _ = _by_metric(threshold_tests.evaluate(runtime.engine, runtime.parquet, gid))
    assert values["threshold_power"]["value"] == 225


def test_without_the_method_the_run_test_gives_no_running_power(runtime):
    _method_change(
        runtime,
        "evaluation = { lthr_last_minutes = 20, power_pct = 100 }",
        "evaluation = { lthr_last_minutes = 20 }",
    )
    gid = _run_test(runtime)
    values, missing = _by_metric(threshold_tests.evaluate(runtime.engine, runtime.parquet, gid))
    assert "threshold_power" not in values
    assert missing["threshold_power"]["reason"] == "no_power_method"
    assert "lthr" in values or "threshold_pace" in values  # the rest of the test stands


def test_a_run_without_power_says_why(runtime):
    gid = _run_test(runtime, power=None)
    values, missing = _by_metric(threshold_tests.evaluate(runtime.engine, runtime.parquet, gid))
    assert "threshold_power" not in values
    assert missing["threshold_power"]["reason"] == "no_run_power"


def test_running_power_from_the_stream_over_the_test_lap(runtime):
    power = [150.0] * 900 + [260.0] * 1800 + [140.0] * 600
    gid = _activity(
        runtime,
        "garmin:32",
        "running",
        elapsed=3300,
        stream={"power": power},
        laps=[
            {"seconds": 900, "distance_m": 2500},
            {"seconds": 1800, "distance_m": 6000},
            {"seconds": 600, "distance_m": 1500},
        ],
    )
    _mark(runtime, gid)
    values, _ = _by_metric(threshold_tests.evaluate(runtime.engine, runtime.parquet, gid))
    assert values["threshold_power"]["value"] == 260
    assert values["threshold_power"]["basis"]["power_from"] == "stream"


# --- zones, the overview and the coach -------------------------------------------------------


def test_running_power_zones_come_from_the_method(runtime):
    thresholds.set_value(
        runtime.engine,
        sport="run",
        metric="threshold_power",
        value=250,
        today=TODAY,
        power_source="Made-up foot pod",
    )
    data = thresholds.overview(runtime.engine, today=TODAY, icu_settings=lambda: [])
    run = next(s for s in data["sports"] if s["sport"] == "run")
    power = run["zones"]["power"]
    model = workout_method.seed_method().settings[workout_method.RUN_POWER]
    assert power["model"] == model["model"]
    assert [z["high"] for z in power["zones"][:-1]] == [
        round(p / 100 * 250) for p in model["upper_pct"]
    ]
    assert power["zones"][-1]["high"] is None
    plan = next(m for m in run["metrics"] if m["metric"] == "threshold_power")["plan"]
    assert plan["power_source"] == "Made-up foot pod"
    assert run["metrics"][3]["history"][0]["power_source"] == "Made-up foot pod"
    coach = thresholds.for_coach(runtime.engine, today=TODAY, icu_settings=lambda: [])
    assert coach["sports"]["run"]["values"]["threshold_power"]["power_source"] == (
        "Made-up foot pod"
    )
    assert "power_source" not in coach["sports"]["run"]["values"].get("lthr", {})


def test_no_running_power_zones_without_the_model():
    assert thresholds.derived_zones("run", {"threshold_power": 250}, None) == {}
    zones = thresholds.derived_zones("run", {"threshold_power": 200}, SEVEN)
    assert [z["low"] for z in zones["power"]["zones"]] == [0, 161, 177, 191, 211, 231, 257]


def test_the_cycling_ftp_records_its_source_without_a_warning(runtime):
    row = thresholds.set_value(
        runtime.engine,
        sport="bike",
        metric="ftp",
        value=280,
        today=TODAY,
        power_source="Made-up power meter",
    )
    assert row["power_source"] == "Made-up power meter"
    gid = _activity(runtime, "garmin:33", "cycling")
    _with_device(runtime, gid, "Made-up trainer", sport="cycling")
    detail = views.activity_detail(runtime.engine, runtime.parquet, gid)
    assert detail["activity"]["power_source"] is None


def test_a_power_source_on_another_metric_is_not_kept(runtime):
    row = thresholds.set_value(
        runtime.engine, sport="run", metric="lthr", value=170, today=TODAY, power_source="x"
    )
    assert row["power_source"] is None


def _run_with_power(rt, gid: str, device: str | None) -> str:
    gid = _activity(rt, gid, "running")
    with rt.engine.begin() as conn:
        from vibesynergy.store.schema import activity_unified

        conn.execute(
            activity_unified.update()
            .where(activity_unified.c.group_id == gid)
            .values(avg_power=240.0)
        )
    _with_device(rt, gid, device)
    return gid


def test_a_run_with_power_from_another_source_is_warned(runtime):
    thresholds.set_value(
        runtime.engine,
        sport="run",
        metric="threshold_power",
        value=250,
        today=TODAY,
        power_source="Made-up foot pod",
    )
    other = _run_with_power(runtime, "garmin:34", "Made-up watch 2")
    same = _run_with_power(runtime, "garmin:35", "made-up FOOT pod")
    unknown = _run_with_power(runtime, "garmin:36", "123456")  # a bare device id names nothing
    check = views.activity_detail(runtime.engine, runtime.parquet, other)["activity"][
        "power_source"
    ]
    assert check["differs"] is True
    assert check["activity_source"] == "Made-up watch 2"
    assert check["threshold_source"] == "Made-up foot pod"
    assert not views.activity_detail(runtime.engine, runtime.parquet, same)["activity"][
        "power_source"
    ]["differs"]
    assert not views.activity_detail(runtime.engine, runtime.parquet, unknown)["activity"][
        "power_source"
    ]["differs"]


# --- the platforms ---------------------------------------------------------------------------


def test_intervals_gets_the_running_power_and_its_zones(runtime):
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_power", value=250, today=TODAY
    )
    fake = FakeIcu(_icu_settings())
    result = threshold_push.push_intervals(runtime, "run", client_factory=lambda: fake)
    assert result["ok"] is True, result
    sent = fake.sent[0][1]
    model = workout_method.seed_method().settings[workout_method.RUN_POWER]
    assert sent["ftp"] == 250
    assert sent["power_zones"] == [*map(float, model["upper_pct"]), 999.0]
    assert len(sent["power_zone_names"]) == len(sent["power_zones"])
    # Read back: the plan and intervals.icu agree, so no mismatch on the zones.
    data = thresholds.overview(runtime.engine, today=TODAY, icu_settings=lambda: fake.settings)
    run = next(s for s in data["sports"] if s["sport"] == "run")
    assert not [m for m in run["mismatches"] if m["metric"] in ("power_zones", "threshold_power")]


def test_other_running_power_zones_in_intervals_are_a_mismatch(runtime):
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_power", value=250, today=TODAY
    )
    settings = _icu_settings()
    settings[1].update(ftp=250, power_zones=[55, 75, 90, 105, 120, 150, 999])
    data = thresholds.overview(runtime.engine, today=TODAY, icu_settings=lambda: settings)
    run = next(s for s in data["sports"] if s["sport"] == "run")
    assert [m["metric"] for m in run["mismatches"] if m["platform"] == "intervals"] == [
        "power_zones"
    ]


def test_garmin_gets_seven_running_power_floors_from_a_seven_zone_method(runtime, monkeypatch):
    monkeypatch.setattr(thresholds, "run_power_model", lambda engine: SEVEN)
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_power", value=200, today=TODAY
    )
    fake = FakeGarmin()
    result = threshold_push.push_garmin(runtime, "run", api_factory=lambda: fake)
    assert result["ok"] is True, result
    put = fake.client.puts[-1][1][0]
    assert put["sport"] == "RUNNING" and put["functionalThresholdPower"] == 200
    assert [put[f"zone{n}Floor"] for n in range(1, 8)] == [0, 161, 177, 191, 211, 231, 257]
    assert result["after"]["power"]["floors"] == [0, 161, 177, 191, 211, 231, 257]


def test_garmin_scales_its_own_floors_when_the_method_has_not_seven_zones(runtime):
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_power", value=200, today=TODAY
    )
    fake = FakeGarmin()
    result = threshold_push.push_garmin(runtime, "run", api_factory=lambda: fake)
    assert result["ok"] is True, result
    assert "power_zones" in result["skipped"]  # Garmin keeps seven zones, the seed has five
    put = fake.client.puts[-1][1][0]
    assert put["functionalThresholdPower"] == 200
    assert put["zone1Floor"] == 125  # 250 of 400 W, scaled to 200 W
