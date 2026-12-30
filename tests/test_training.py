import pytest


def test_vibesynergy_load_is_the_default_and_the_only_fitness(runtime) -> None:
    # VibeSynergy's own model is the load everywhere; intervals.icu's is gone (11-11-2026).
    from dataclasses import replace
    from datetime import UTC, date, datetime

    from vibesynergy.core.timeutil import Window
    from vibesynergy.derive import unify
    from vibesynergy.model import Activity
    from vibesynergy.normalize.normaliser import write_records
    from vibesynergy.query import thresholds, training

    day = date(2026, 11, 3)
    stored = runtime.raw.put(
        source="garmin", dataset="t", item_key="v", payload=b"v", content_type="text/plain"
    )
    ride = Activity(
        "r1",
        datetime(2026, 11, 3, 9, tzinfo=UTC),
        day,
        "cycling",
        moving_s=3600.0,
        norm_power=200.0,
    )
    # The first ride is four weeks older, so form is judged.
    first = replace(
        ride,
        source_id="r0",
        start_utc=datetime(2026, 10, 1, 9, tzinfo=UTC),
        local_date=date(2026, 10, 1),
    )
    with runtime.engine.begin() as conn:
        write_records(conn, [first, ride], source="garmin", raw_item_id=stored.id)
    unify.rebuild(runtime.engine)
    thresholds.set_value(runtime.engine, sport="bike", metric="ftp", value=200.0, date_set=day)
    span = Window(day, day)
    loads = training.activity_loads(runtime.engine, span)
    assert round(sum(x["load"] for x in loads if x["date"] == day)) == 100  # an hour at FTP
    out = training.training_load(runtime.engine, span, warmup_days=0)
    with pytest.raises(ValueError):
        training.training_load(runtime.engine, span, load="intervals")
    assert out["source"] == "vibesynergy" and out["columns"][7] == "source"
    assert out["rows"][-1][1] == 100.0 and out["current"]["form_zone"]
    # The coach, the assessments and the rhythm read hr_profile (8-11: a None crashed them).
    assert "max_hr" in out["hr_profile"]
    assert training.training_load(runtime.engine, span, warmup_days=0)["load"] == "vibesynergy"
