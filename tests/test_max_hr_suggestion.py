"""The max-HR suggestion on Zones & thresholds (#695): a robust maximum from the stream, the
source activity, Ignore with undo, and one sport's own activities. Synthetic data only."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from vibesynergy.derive import unify
from vibesynergy.model import Activity, Stream
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import activity_effort, hr_peak, thresholds

WRITE = {"x-vibesynergy": "portal", "origin": "http://127.0.0.1:8447"}
TODAY = date(2026, 11, 1)


@pytest.fixture(autouse=True)
def low_threshold(request):
    """A threshold far below the peaks, so these tests are about the peak itself."""
    if "runtime" in request.fixturenames and "ordinary" not in request.node.name:
        rt = request.getfixturevalue("runtime")
        thresholds.set_value(rt.engine, sport="run", metric="lthr", value=125, today=TODAY)


def test_ordinary_training_gives_no_maximum_until_a_maximal_effort(runtime) -> None:
    for index in range(4):
        _session(runtime, f"o{index}", 5 + index, "running", 157.0, _real(155.0))
    unify.rebuild(runtime.engine)
    waiting = {"metric": "max_hr", "value": None, "sessions": 4, "needs": "maximal"}

    def about():
        return thresholds.about_you(runtime.engine, TODAY, runtime.parquet)["max_hr"]

    assert _run_card(runtime)["derived"] == [waiting] and about() is None
    own = thresholds._highest_hr(runtime.engine, "run", TODAY, runtime.parquet)["activity_id"]
    # Below the threshold it can never be the maximum, whatever the effort was.
    activity_effort.set_effort(runtime.engine, runtime.raw, own, rpe=10)
    assert _run_card(runtime)["derived"][0]["value"] == 155 and about()["value"] == 155
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=160, today=TODAY)
    assert _run_card(runtime)["derived"] == [waiting] and about() is None
    # Far enough above the threshold it needs no marked effort.
    activity_effort.set_effort(runtime.engine, runtime.raw, own, rpe=4)
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=147, today=TODAY)
    assert _run_card(runtime)["derived"][0]["value"] == 155
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=149, today=TODAY)
    assert _run_card(runtime)["derived"] == [waiting]


def test_ordinary_running_is_not_judged_by_the_bike_threshold(runtime) -> None:
    for index in range(4):
        _session(runtime, f"o{index}", 5 + index, "running", 160.0, _real(158.0))
    unify.rebuild(runtime.engine)
    thresholds.set_value(runtime.engine, sport="ride", metric="lthr", value=150, today=TODAY)
    assert _run_card(runtime)["derived"][0]["value"] is None


def _steady(n: int = 600, level: float = 150.0) -> list[float]:
    return [level] * n


def test_a_short_spike_is_not_a_peak_but_a_sustained_maximum_is() -> None:
    times = [float(i) for i in range(600)]
    spiky = _steady()
    spiky[300:303] = [215.0, 218.0, 214.0]  # three samples: a sensor artefact
    assert hr_peak.robust_peak(times, spiky) == pytest.approx(150.0)
    # A climb to a sustained maximum counts, at about the level it was held.
    sustained = _steady()
    sustained[480:500] = [150.0 + 2 * i for i in range(20)]
    sustained[500:515] = [188.0] * 15
    assert 186 <= hr_peak.robust_peak(times, sustained) <= 188
    # A 10 s plateau far above its surroundings is a spike too, not a maximum.
    plateau = _steady()
    plateau[300:310] = [200.0] * 10
    assert hr_peak.robust_peak(times, plateau) == pytest.approx(150.0)


def test_gaps_impossible_values_and_short_streams_are_handled() -> None:
    assert hr_peak.robust_peak([], []) is None
    assert hr_peak.robust_peak([0.0, 1.0, 2.0], [150.0, 150.0, 150.0]) is None  # under 10 s
    times = [float(i) for i in range(60)]
    values: list[float | None] = [160.0] * 60
    values[10] = None
    values[20] = 0.0
    values[30] = 300.0
    assert hr_peak.robust_peak(times, values) == pytest.approx(160.0)


def test_one_reading_of_a_sparse_stream_is_never_held_long_enough() -> None:
    # One reading a minute, or two readings a second apart, say nothing about ten seconds.
    assert hr_peak.robust_peak([0.0, 60.0, 120.0], [150.0, 218.0, 150.0]) is None
    assert hr_peak.robust_peak([0.0, 60.0, 61.0, 120.0], [150.0, 218.0, 218.0, 150.0]) is None
    # Every ten seconds is too few, whatever the clock starts at.
    for start in (0.0, 1_790_000_000.0):
        assert hr_peak.robust_peak([start + 10.0 * i for i in range(60)], [150.0] * 60) is None
    # A watch that records every few seconds still gives a peak.
    times = [5.0 * i for i in range(60)]
    assert hr_peak.robust_peak(times, [150.0] * 60) == pytest.approx(150.0)


def _put(rt, records, key) -> None:
    stored = rt.raw.put(
        source="files", dataset="test", item_key=key, payload=key.encode(), content_type="x/y"
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="files", raw_item_id=stored.id)


def _session(
    rt,
    key: str,
    days_ago: int,
    sport: str,
    summary: float | None,
    hr=None,
    name=None,
    every: int = 1,
) -> None:
    day = TODAY - timedelta(days=days_ago)
    start = datetime(day.year, day.month, day.day, 7, tzinfo=UTC)
    records: list = []
    if hr is not None:
        times = [start + timedelta(seconds=i * every) for i in range(len(hr))]
        rt.parquet.write_stream(Stream(key, {"t": times, "hr": hr}))
    records.append(
        Activity(
            key, start, day, sport, elapsed_s=600.0, max_hr=summary, fit_id=key if hr else None,
            name=name or f"Synthetic {key}",
        )
    )  # fmt: skip
    _put(rt, records, key)


def _real(level: float) -> list[float]:
    stream = _steady()
    stream[450:470] = [150.0 + (level - 150.0) * i / 19 for i in range(20)]
    stream[470:490] = [level] * 20
    return stream


def _run_card(rt, sport: str = "run") -> dict:
    data = thresholds.overview(rt.engine, today=TODAY, parquet=rt.parquet)
    return next(s for s in data["sports"] if s["sport"] == sport)


def _seed_run(rt) -> None:
    spiky = _steady()
    spiky[300:303] = [214.0, 216.0, 215.0]
    _session(rt, "a-spike", 5, "running", 216.0, spiky, name="Spiky tempo run")
    _session(rt, "b-real", 12, "running", 186.0, _real(184.0), name="Hill repeats")
    _session(rt, "c-easy", 19, "running", 170.0, _real(168.0))
    _session(rt, "d-easy", 26, "running", 165.0, _real(163.0))
    unify.rebuild(rt.engine)


def test_the_spike_does_not_give_a_suggestion_the_sustained_maximum_does(runtime) -> None:
    _seed_run(runtime)
    found = _run_card(runtime)["derived"][0]
    assert found["value"] == 184 and found["source"] == "stream"
    assert found["name"] == "Hill repeats" and found["activity_id"].endswith("b-real")
    assert found["date"] == (TODAY - timedelta(days=12)).isoformat()
    # Without streams the same data would have offered the artefact: the old summary maximum.
    assert thresholds.derived_max_hr(runtime.engine, "run", TODAY, None)["value"] != 216


def test_a_lone_summary_peak_without_a_stream_is_not_trusted(runtime) -> None:
    for index, peak in enumerate((205, 160, 158)):
        _session(runtime, f"x{index}", 5 + index * 7, "running", float(peak))
    unify.rebuild(runtime.engine)
    # 205 has no stream and no other session within 10 bpm: it is skipped; 160 and 158 agree.
    assert _run_card(runtime)["derived"][0]["value"] == 160


def _spiky(level: float, spike: float) -> list[float]:
    stream = _steady(level=level)
    stream[300:303] = [spike] * 3
    return stream


def test_a_stream_above_its_summary_maximum_is_not_skipped(runtime) -> None:
    # The summary and the stream of one activity can come from two devices.
    _session(runtime, "a", 5, "running", 186.0, _real(185.0))
    _session(runtime, "b", 12, "running", 180.0, _real(190.0))
    _session(runtime, "c", 19, "running", 160.0, _real(158.0))
    unify.rebuild(runtime.engine)
    assert _run_card(runtime)["derived"][0]["value"] == 190


def test_many_sessions_with_a_spike_do_not_hide_the_real_maximum(runtime) -> None:
    for index in range(31):
        _session(runtime, f"s{index}", 3 + index, "running", 210.0, _spiky(150.0, 210.0))
    _session(runtime, "real", 60, "running", 190.0, _real(190.0))
    unify.rebuild(runtime.engine)
    assert _run_card(runtime)["derived"][0]["value"] == 190


def test_a_good_stream_counts_with_an_impossible_or_missing_summary(runtime) -> None:
    _session(runtime, "a", 5, "running", 225.0, _real(192.0))
    _session(runtime, "b", 12, "running", 170.0, _real(168.0))
    _session(runtime, "c", 19, "running", 165.0, _real(163.0))
    _session(runtime, "d", 26, "running", 165.0, _real(163.0))
    unify.rebuild(runtime.engine)
    assert _run_card(runtime)["derived"][0]["value"] == 192
    _session(runtime, "e", 33, "running", None, _real(195.0))
    unify.rebuild(runtime.engine)
    assert _run_card(runtime)["derived"][0]["value"] == 195


def test_a_stream_with_too_few_readings_counts_by_its_summary(runtime) -> None:
    for index, level in enumerate((185.0, 180.0, 160.0)):
        _session(runtime, f"m{index}", 5 + index, "running", level, [level] * 60, every=12)
    unify.rebuild(runtime.engine)
    found = _run_card(runtime)["derived"][0]
    assert (found["value"], found["source"]) == (185, "summary")


def test_a_spike_does_not_back_up_the_summary_of_a_session_without_a_stream(runtime) -> None:
    _session(runtime, "a", 5, "running", 218.0, _spiky(150.0, 218.0))
    _session(runtime, "b", 12, "running", 215.0)
    _session(runtime, "c", 19, "running", 165.0, _real(163.0))
    unify.rebuild(runtime.engine)
    assert _run_card(runtime)["derived"][0]["value"] == 163
    # A session whose stream held about that value does back it up.
    _session(runtime, "d", 26, "running", 210.0, _real(208.0))
    unify.rebuild(runtime.engine)
    assert _run_card(runtime)["derived"][0]["value"] == 215


def test_a_peak_too_low_to_be_a_maximum_is_not_offered(runtime) -> None:
    for index in range(3):
        _session(runtime, f"e{index}", 5 + index, "running", 180.0, _spiky(80.0, 180.0))
    unify.rebuild(runtime.engine)
    # Saving 80 as a maximum is refused, so it is not offered, here or under About you.
    assert not any(d.get("value") for d in _run_card(runtime)["derived"])
    assert thresholds.about_you(runtime.engine, TODAY, runtime.parquet)["max_hr"] is None


def test_a_stream_is_read_once_until_its_file_changes(runtime, monkeypatch) -> None:
    _seed_run(runtime)
    reads: list[str] = []
    real = type(runtime.parquet).read_stream
    monkeypatch.setattr(
        type(runtime.parquet),
        "read_stream",
        lambda self, key: reads.append(key) or real(self, key),
    )
    assert _run_card(runtime)["derived"][0]["value"] == 184
    first = len(reads)
    assert first and len(set(reads)) == first
    assert _run_card(runtime)["derived"][0]["value"] == 184
    assert len(reads) == first
    _session(runtime, "c-easy", 19, "running", 170.0, _real(195.0))
    assert _run_card(runtime)["derived"][0]["value"] == 195
    assert len(reads) == first + 1


def test_ignore_hides_the_same_value_from_the_same_activity_and_undo_brings_it_back(
    runtime, monkeypatch
) -> None:
    # The portal looks back a year from its own today: keep it at the day of the seeded runs.
    monkeypatch.setattr("vibesynergy.portal.thresholds_api.today_in", lambda zone: TODAY)
    _seed_run(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1:8447")
    offered = _run_card(runtime)["derived"][0]
    body = {"sport": "run", "activity_id": offered["activity_id"], "value": offered["value"]}
    reply = client.post("/api/thresholds/ignore", json=body, headers=WRITE)
    assert reply.status_code == 200
    run = next(s for s in reply.json()["data"]["sports"] if s["sport"] == "run")
    # The next-best sustained peak is offered instead; the ignored one is in the history.
    assert run["derived"][0]["value"] == 168
    history = next(m for m in run["metrics"] if m["metric"] == "max_hr")["history"]
    ignored = next(h for h in history if h["status"] == "ignored")
    assert ignored["value"] == 184 and ignored["activity_id"] == offered["activity_id"]
    # The plan is untouched.
    assert next(m for m in run["metrics"] if m["metric"] == "max_hr")["plan"] is None
    # What is not on offer cannot be ignored.
    assert client.post("/api/thresholds/ignore", json=body, headers=WRITE).status_code == 400
    # Undo takes the ignore back: the suggestion returns, the history says so.
    undone = client.post(f"/api/thresholds/{ignored['id']}/undo", headers=WRITE)
    assert undone.status_code == 200
    run = next(s for s in undone.json()["data"]["sports"] if s["sport"] == "run")
    assert run["derived"][0]["value"] == 184
    history = next(m for m in run["metrics"] if m["metric"] == "max_hr")["history"]
    assert [h["status"] for h in history] == ["withdrawn"]
    assert client.post(f"/api/thresholds/{ignored['id']}/undo", headers=WRITE).status_code == 400


def test_a_swim_suggestion_never_comes_from_a_run(runtime) -> None:
    _seed_run(runtime)
    for index, level in enumerate((160.0, 158.0, 150.0)):
        _session(runtime, f"s{index}", 6 + index * 9, "lap_swimming", level + 2, _real(level))
    unify.rebuild(runtime.engine)
    own = thresholds._highest_hr(runtime.engine, "swim", TODAY, runtime.parquet)["activity_id"]
    activity_effort.set_effort(runtime.engine, runtime.raw, own, rpe=10)  # a maximal swim
    swim = _run_card(runtime, "swim")["derived"][0]
    assert swim["value"] == 160 and "s0" in swim["activity_id"]
    assert _run_card(runtime, "run")["derived"][0]["value"] == 184
    # The About you maximum is the highest across sports, from the same robust peaks.
    about = thresholds.about_you(runtime.engine, TODAY, runtime.parquet)
    assert about["max_hr"]["value"] == 184
