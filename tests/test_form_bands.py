"""The absolute form bands come from the knowledge base through one reader (#281).

Made-up numbers only. The reader is ``fitness_model.bands``; the label on the load, the
safety rules, the coach brief's load block and the form chart all take the bands from it.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

from conftest import drop_workout_method
from test_runtime_repeats import _put, _ride
from tests_helpers import as_seed

from vibesynergy.query import fitness_model, knowledge, safety_floor, training

ARTICLE = """# Vorm

```toml
[zones]
transition = 20
fresh = 5
grey = -10
optimal = -30

[absolute]
fresh = {fresh}
neutral = {neutral}
optimal_training = {deep}
```
"""


# The numbers of the product seed docs/kb/form-zones.md, read from it, not copied here.
SEED = fitness_model._seed_lower()


def _article(fresh=8, neutral=-4, deep=-20) -> str:
    return ARTICLE.format(fresh=fresh, neutral=neutral, deep=deep)


def _write(engine, body: str) -> None:
    knowledge.upsert_article(
        as_seed(engine, "form-zones"),
        slug="form-zones",
        author="user",
        title="Vorm",
        topic="training-load",
        body_md=body,
    )


def _floor(deep_tsb: float, tsb: float) -> dict:
    bands = fitness_model.FormBands((10.0, 0.0, deep_tsb), "kb", 3).payload()
    return safety_floor.evaluate({"tsb": tsb, "form_bands": bands, "injuries": [], "tags": []})


def test_the_present_numbers_are_the_fallback_and_label_as_before() -> None:
    found = fitness_model.fallback_bands("test")
    assert found.lower == (5.0, -10.0, -30.0) and found.deep == -30.0
    expected = {
        6: "fresh",
        5: "neutral",
        -9.9: "neutral",
        -10: "optimal training",
        -29.9: "optimal training",
        -30: "overreaching risk",
        -50: "overreaching risk",
    }
    for tsb, band in expected.items():
        assert found.label(tsb) == band, tsb
    assert found.label(None) is None


def test_parse_bands_needs_every_bound_going_down() -> None:
    assert fitness_model.parse_bands(_article()) == (8.0, -4.0, -20.0)
    assert fitness_model.parse_bands("no block") is None
    assert fitness_model.parse_bands(_article().replace("neutral = -4\n", "")) is None
    assert fitness_model.parse_bands(_article(neutral=9)) is None  # not below fresh
    assert fitness_model.parse_bands(_article(deep="'x'")) is None


def test_an_installed_seed_gives_the_bands_from_the_article(runtime) -> None:
    from vibesynergy.query import kb_seeds

    drop_workout_method(runtime)
    seed = next(s for s in kb_seeds.load() if s.slug == "form-zones")
    _write(runtime.engine, seed.body_md)
    found = fitness_model.bands(runtime.engine)
    assert found.source == "kb" and found.reason is None and found.lower == SEED


def test_the_knowledge_base_value_wins(runtime) -> None:
    _write(runtime.engine, _article())
    found = fitness_model.bands(runtime.engine)
    assert found.source == "kb" and found.lower == (8.0, -4.0, -20.0)
    assert found.label(-25) == "overreaching risk" and found.label(-5) == "optimal training"
    # The zones in the same article are untouched.
    assert fitness_model.zones(runtime.engine) is not None


def test_a_missing_value_uses_the_named_and_logged_fallback(runtime, caplog) -> None:
    drop_workout_method(runtime)
    fitness_model._warned.clear()
    with caplog.at_level(logging.WARNING, logger=fitness_model.log.name):
        found = fitness_model.bands(runtime.engine)
        fitness_model.bands(runtime.engine)
    assert found.source == "fallback" and "missing" in (found.reason or "")
    assert found.lower == SEED
    assert found.payload()["source"] == "fallback"
    assert len([r for r in caplog.records if "form bands" in r.getMessage()]) == 1  # once

    # An article without the table says that, not "missing".
    _write(runtime.engine, _article().replace("[absolute]", "[other]"))
    other = fitness_model.bands(runtime.engine)
    assert other.source == "fallback" and "[absolute]" in (other.reason or "")


def _four_weeks(runtime, day: date) -> None:
    """A first training 40 days before ``day``: long enough to judge form."""
    from vibesynergy.derive import unify

    _put(runtime, "garmin", [_ride("first", day - timedelta(days=40), 8, 100.0)], "first")
    unify.rebuild(runtime.engine)


def test_the_load_label_and_payload_use_the_reader(runtime) -> None:
    _four_weeks(runtime, date(2026, 9, 20))
    _write(runtime.engine, _article())
    from vibesynergy.core.timeutil import Window

    result = training.training_load(
        runtime.engine, Window(date(2026, 9, 1), date(2026, 9, 20)), load="vibesynergy"
    )
    assert result["form_bands"] == fitness_model.bands(runtime.engine).payload()
    assert result["form_bands"]["deep_tsb"] == -20.0
    assert result["current"]["form"] == fitness_model.bands(runtime.engine).label(
        result["current"]["tsb"]
    )


def test_the_safety_rule_and_the_chart_line_are_the_same_bound() -> None:
    # The chart is given ``form_bands.deep_tsb``; the rule judges on the same payload.
    for deep in (-30.0, -20.0, -12.5):
        payload = fitness_model.FormBands((10.0, 0.0, deep), "kb", 1).payload()
        assert payload["deep_tsb"] == deep
        assert "tsb_deep" in _floor(deep, deep - 0.5)["rules"]
        assert "tsb_deep" not in _floor(deep, deep)["rules"]  # the rule is "below", as before
        assert "tsb_deep" not in _floor(deep, deep + 5)["rules"]


def test_the_rule_without_bands_uses_the_named_fallback(caplog) -> None:
    fitness_model._warned.clear()
    with caplog.at_level(logging.WARNING, logger=fitness_model.log.name):
        floor = safety_floor.evaluate({"tsb": -31, "injuries": [], "tags": []})
    assert "tsb_deep" in floor["rules"]
    assert any("form bands" in r.getMessage() for r in caplog.records)
    assert (
        "tsb_deep" not in safety_floor.evaluate({"tsb": -29, "injuries": [], "tags": []})["rules"]
    )


def test_without_the_seed_there_are_no_bands(monkeypatch) -> None:
    monkeypatch.setattr(fitness_model, "_seed_lower", lambda: None)
    found = fitness_model.fallback_bands("no seed")
    assert found.source == "none" and found.deep is None and found.label(-50) is None
    floor = safety_floor.evaluate(
        {"tsb": -90, "form_bands": found.payload(), "injuries": [], "tags": []}
    )
    assert "tsb_deep" not in floor["rules"]
    assert fitness_model.deep_signal([["2026-09-01", 0, 1, 1, -90]], found) is None


def _rows(*forms: float) -> list[list]:
    return [[f"2026-09-{i + 1:02d}", 0, 40, 40 - f, f] for i, f in enumerate(forms)]


def test_deep_signal_gives_value_band_and_since_when() -> None:
    bands = fitness_model.FormBands((5.0, -10.0, -30.0), "kb", 2)
    found = fitness_model.deep_signal(_rows(-5, -35, -40, -32), bands)
    assert found is not None
    assert found["tsb"] == -32 and found["band"] == "overreaching risk"
    assert found["below_deep"] is True and found["deep_tsb"] == -30
    assert found["since"] == "2026-09-02" and found["days_below"] == 3
    assert found["bands_source"] == "kb"
    # Not below: a signal all the same, with no "since".
    calm = fitness_model.deep_signal(_rows(-35, -20), bands)
    assert calm is not None and calm["below_deep"] is False and calm["since"] is None
    assert calm["band"] == "optimal training"
    assert fitness_model.deep_signal([], bands) is None


def test_the_daily_coach_gets_deep_form_as_a_signal_not_a_rule() -> None:
    from vibesynergy.query import daily_coach

    inputs = {"form": fitness_model.deep_signal(_rows(-40), fitness_model.fallback_bands("t"))}
    assert inputs["form"]["below_deep"] is True
    # The signal blocks nothing: the coach's safety rules do not read it.
    assert daily_coach.safety(inputs) == {"level": "ok", "rules": []}


def test_signals_carry_the_bands_from_the_load() -> None:
    bands = fitness_model.FormBands((8.0, -4.0, -20.0), "kb", 2).payload()
    load = {"tsb": -22, "form": "overreaching risk", "acwr": 1.0, "form_bands": bands}
    assert safety_floor.signals_from_dashboard({}, load, [], False)["form_bands"] == bands
    assert safety_floor.signals_from_coach_inputs({"load": load})["form_bands"] == bands


def test_no_band_number_is_left_in_the_chart_or_the_rules() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "vibesynergy"
    chart = (root / "portal/static/js/fitness_chart.js").read_text()
    assert "-30" not in chart.replace("knowledge base's", "")
    assert "tsb_deep" not in str(safety_floor.THRESHOLDS)
    assert "FALLBACK_ABSOLUTE" not in (root / "query/fitness_model.py").read_text()
    assert "overreaching risk" not in (root / "query/training.py").read_text()


def test_a_captured_morning_carries_the_form_signal(runtime) -> None:
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import daily_coach

    day = today_in(runtime.settings.timezone)
    _four_weeks(runtime, day)
    captured = daily_coach.capture(runtime, day, "morning")["inputs"]
    signal = captured["form"]
    assert signal["date"] == str(day) and signal["below_deep"] is False
    assert signal["deep_tsb"] == fitness_model.bands(runtime.engine).deep
    assert captured["safety"]["level"] == "ok"  # a signal, not a rule
