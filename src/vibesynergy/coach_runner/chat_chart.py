"""A chart under an answer in the chat (#1046). The AI coach names the metrics and the period;
the portal reads the stored values itself and draws them, so a chart never holds a number the
model wrote. The model gets the summary of the same values, to talk about what is shown."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import catalog, periods
from vibesynergy.query import series as qs

TOOL = "chat_chart_show"
MAX_METRICS = 3
DEFAULT_PERIOD = "last_28d"
DEFINITION: dict[str, Any] = {
    "name": TOOL,
    "description": (
        "Show a chart of his values under your answer, when he asks how "
        "something develops. metrics: 1 to 3 ids (hrv.night_avg, body.weight; all: "
        "vibesynergy_catalog). period: last_28d, last_90d, 2026-09; or start and "
        "end. Say what the summary means, list no numbers."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "metrics": {"type": "array", "items": {"type": "string"}},
            "period": {"type": "string"},
            "start": {"type": "string"},
            "end": {"type": "string"},
        },
        "required": ["metrics"],
        "additionalProperties": False,
    },
}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def show(engine: Engine, args: dict[str, Any], item: dict[str, Any], today: date) -> str:
    """``item`` gets which chart to draw, with fixed dates: an old answer keeps showing the
    period it was about. ValueError says what cannot be shown."""
    given = args.get("metrics")
    asked = [m for m in given if isinstance(m, str)] if isinstance(given, list) else []
    metrics = list(dict.fromkeys(asked))
    if not 1 <= len(metrics) <= MAX_METRICS:
        raise ValueError(f"give 1 to {MAX_METRICS} metric ids")
    catalog.check_metrics(engine, metrics)
    span = periods.resolve(
        _text(args.get("period")),
        _text(args.get("start")),
        _text(args.get("end")),
        today=today,
        default=DEFAULT_PERIOD,
    )
    first = qs.first_date(engine, metrics)
    if first and span.start < first <= span.end:  # "all time" starts at the first value
        span = periods.Window(first, span.end)
    stats = qs.stats(engine, metrics, span)
    shown = [m for m in metrics if stats[m]["n"]]
    if not shown:
        raise ValueError("There are no values in this period, so there is nothing to show.")
    known = catalog.catalogue(engine, coverage=False)
    item["result"] = {
        "kind": "chart",
        "start": str(span.start),
        "end": str(span.end),
        "metrics": [
            {
                "id": m,
                "label": known.get(m, {}).get("label"),
                "unit": known.get(m, {}).get("unit"),
            }
            for m in shown
        ],
    }
    out: dict[str, Any] = {
        "shown": "under your answer",
        "period": {"start": str(span.start), "end": str(span.end)},
        "summary": {m: stats[m] for m in shown},
    }
    if empty := [m for m in metrics if m not in shown]:
        out["no_values"] = empty
    return json.dumps(out)
