"""Do the 7-night averages (#322) say more about the check-in than single nights and the
vendor's scores? Read-only, on an install's own store.

    uv run python tools/recovery_validation.py --db PATH [--days 365] [--end 2026-11-20]
        [--timezone Europe/Amsterdam] [--min-pairs 20]

Opens the database with SQLite's ``mode=ro`` and writes nothing. For every morning it pairs
each measure with that morning's check-in scores and prints the rank correlation (Spearman)
with the number of mornings. Sick days and nights the sleep check marks are left out of the
own measures, the single nights and the vendor's scores alike. Correlation is not causation,
many pairs are tested, and the output is personal: it does not belong in the repository.
"""

from __future__ import annotations

import argparse
import math
import os
import statistics
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import Engine, create_engine

from vibesynergy.core.timeutil import Window
from vibesynergy.query import journal, views
from vibesynergy.query import recovery_averages as ra
from vibesynergy.query import series as qs

DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "vibesynergy"

# Stored metric ids used as they are: the single night, and the vendor's own scores.
STORED = {
    "HRV, one night": "hrv.night_avg",
    "Sleep duration, one night": "sleep.duration",
    "Resting heart rate": "hr.resting",
    "Vendor sleep score": "sleep.score",
    "Vendor readiness": "recovery.readiness",
    "Vendor body battery (max)": "recovery.body_battery.max",
}
HRV_7 = "ln HRV, 7-night average"
HRV_7_Z = "ln HRV, 7-night against own range"
SLEEP_7 = "Sleep duration, 7-night average"
BEDTIME_SD = "Bedtime spread, 7 nights"
CHECKINS = tuple(f"checkin.{field}" for field in journal.CHECKIN_FIELDS)


def measures(engine: Engine, window: Window, timezone: str) -> dict[str, dict[date, float]]:
    """{measure: {morning: value}} for every measure compared."""
    found = ra.rules(engine)
    if found["missing"]:
        raise SystemExit(f"{ra.SLUG}: {found['missing']} is not in the knowledge base")
    sick = journal.tagged_days(engine, window, list(journal.BASELINE_EXCLUDE_TAGS))
    out: dict[str, dict[date, float]] = {
        name: {d: v for d, v in ra.counted(engine, metric, window).items() if d not in sick}
        for name, metric in STORED.items()
    }
    out.update({name: {} for name in (HRV_7, HRV_7_Z, SLEEP_7, BEDTIME_SD)})
    nights = found["window_nights"]
    whole = Window(window.start - timedelta(days=nights - 1), window.end)
    sessions = views.sleep(engine, whole, timezone=timezone)["nights"]
    for day in window.days():
        if day in sick:
            continue
        got = ra.averages(engine, day, found)
        hrv, sleep = got["ln_hrv"], got["sleep_duration"]
        if hrv["enough"]:
            out[HRV_7][day] = hrv["mean_ln"]
            spread = hrv.get("range", {})
            if spread.get("sd_ln"):
                out[HRV_7_Z][day] = (hrv["mean_ln"] - spread["mean_ln"]) / spread["sd_ln"]
        if sleep["enough"]:
            out[SLEEP_7][day] = sleep["mean_s"]
        first = str(day - timedelta(days=nights - 1))
        last = [n for n in sessions if first <= str(n["local_date"]) <= str(day)]
        if len(last) >= found["min_nights"]:
            regular = views.sleep_regularity(last, timezone)
            if regular:
                out[BEDTIME_SD][day] = regular["bedtime"]["sd_min"]
    return out


def relate(
    xs: dict[date, float], ys: dict[date, float], min_pairs: int
) -> tuple[float | None, int]:
    """(Spearman rho, mornings with both); rho is None below ``min_pairs`` or without
    any variation."""
    days = sorted(xs.keys() & ys.keys())
    a, b = [xs[d] for d in days], [ys[d] for d in days]
    if len(days) < max(min_pairs, 2) or len(set(a)) < 2 or len(set(b)) < 2:
        return None, len(days)
    rho = statistics.correlation(a, b, method="ranked")
    return (None if math.isnan(rho) else rho), len(days)


def report(engine: Engine, window: Window, timezone: str, min_pairs: int) -> str:
    own = measures(engine, window, timezone)
    scores = qs.daily_values(engine, list(CHECKINS), window)
    width = max(len(name) for name in own)
    lines = [
        f"Spearman rho (mornings), {window.start} to {window.end}; "
        f"'-' below {min_pairs} mornings or without variation.",
        " " * width + "".join(f"  {c.removeprefix('checkin.'):>16}" for c in CHECKINS),
    ]
    for name, values in own.items():
        cells = []
        for metric in CHECKINS:
            rho, n = relate(values, scores[metric], min_pairs)
            cells.append(f"  {'-' if rho is None else f'{rho:+.2f}':>9} ({n:>4})")
        lines.append(f"{name:<{width}}" + "".join(cells))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--db", type=Path, default=DATA / "vibesynergy.db")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    parser.add_argument("--timezone", default="Europe/Amsterdam")
    parser.add_argument("--min-pairs", type=int, default=20)
    args = parser.parse_args(argv)
    engine = create_engine(f"sqlite:///file:{args.db}?mode=ro&uri=true")
    window = Window(args.end - timedelta(days=args.days - 1), args.end)
    print(report(engine, window, args.timezone, args.min_pairs))


if __name__ == "__main__":
    main()
