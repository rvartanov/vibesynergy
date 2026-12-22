"""Multi-night averages of HRV and sleep duration (#322, docs/design/sleep-recovery-analysis.md).

The average of ln HRV (the night average, RMSSD) over the last nights against the athlete's
own range, and the average sleep duration. The numbers only: what they mean is the AI
coach's. Window, minimums and range width are method values from the knowledge-base article
``evidence-hrv-guided-training`` (one fenced ``toml`` block); there is no value in code, so
without the block ``missing`` names it and nothing is computed. Sick days and nights the
sleep check marks are left out, as in the personal norm (``series.baseline``).
"""

from __future__ import annotations

import math
import statistics
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window
from vibesynergy.query import journal, season_method, sleep_quality
from vibesynergy.query import series as qs
from vibesynergy.store.schema import kb_article

SLUG = "evidence-hrv-guided-training"
HRV = "hrv.night_avg"
DURATION = "sleep.duration"
KEYS = ("window_nights", "min_nights", "baseline_days", "baseline_min_nights", "band_sd")


def rules(engine: Engine) -> dict[str, Any]:
    """``[averages]`` of the article, plus ``_version``; ``missing`` is the first value the
    article does not have (None when all are there)."""
    with engine.connect() as conn:
        row = conn.execute(select(kb_article).where(kb_article.c.slug == SLUG)).mappings().first()
    active = row if row is not None and row["status"] == "active" else None
    table = season_method.parse(active["body_md"]).get("averages") if active else None
    table = table if isinstance(table, dict) else {}
    out: dict[str, Any] = {}
    for key in KEYS:
        value = table.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            out[key] = None
        else:
            out[key] = value if key == "band_sd" else int(value)
    out["missing"] = next((f"averages.{k}" for k in KEYS if out[k] is None), None)
    out["_version"] = active["version"] if active else None
    return out


def counted(engine: Engine, metric: str, window: Window) -> dict[date, float]:
    """The nights of ``metric`` in ``window`` that count: no sick day, no marked night."""
    values = qs.daily_values(engine, [metric], window, exclude_tags=journal.BASELINE_EXCLUDE_TAGS)[
        metric
    ]
    marked = sleep_quality.not_counted_days(engine, metric, window)
    return {d: v for d, v in values.items() if d not in marked}


def averages(engine: Engine, day: date, found: dict[str, Any] | None = None) -> dict[str, Any]:
    """Both averages over the nights ending on ``day``. ``enough`` is false, without a number,
    below ``min_nights``; the HRV range needs ``baseline_min_nights`` before ``day``."""
    found = found or rules(engine)
    if found["missing"]:
        return {"date": str(day), "missing_rule": f"{SLUG}: {found['missing']}"}
    nights, needed = found["window_nights"], found["min_nights"]
    last = Window(day - timedelta(days=nights - 1), day)
    duration = list(counted(engine, DURATION, last).values())
    sleep: dict[str, Any] = {"nights": len(duration), "of": nights}
    sleep["enough"] = len(duration) >= needed
    if sleep["enough"]:
        sleep["mean_s"] = round(statistics.fmean(duration))
    return {
        "date": str(day),
        "ln_hrv": _ln_hrv(engine, day, last, found),
        "sleep_duration": sleep,
        "rule_version": found["_version"],
    }


def _ln_hrv(engine: Engine, day: date, last: Window, found: dict[str, Any]) -> dict[str, Any]:
    recent = [math.log(v) for v in counted(engine, HRV, last).values() if v > 0]
    out: dict[str, Any] = {"nights": len(recent), "of": found["window_nights"]}
    out["enough"] = len(recent) >= found["min_nights"]
    if not out["enough"]:
        return out
    mean = statistics.fmean(recent)
    out["mean_ln"] = round(mean, 3)
    out["rmssd_ms"] = round(math.exp(mean), 1)
    before = Window(day - timedelta(days=found["baseline_days"]), day - timedelta(days=1))
    history = [math.log(v) for v in counted(engine, HRV, before).values() if v > 0]
    if len(history) < max(found["baseline_min_nights"], 2):
        out["range"] = {"nights": len(history), "enough": False}
        return out
    centre, spread = statistics.fmean(history), statistics.stdev(history)
    low, high = centre - found["band_sd"] * spread, centre + found["band_sd"] * spread
    out["range"] = {
        "nights": len(history),
        "enough": True,
        "low_ln": round(low, 3),
        "high_ln": round(high, 3),
        "mean_ln": round(centre, 3),
        "sd_ln": round(spread, 3),
    }
    out["position"] = "below" if mean < low else "above" if mean > high else "within"
    return out
