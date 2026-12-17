"""API coach runner (docs/COACH_RUNNER.md).

Runs the AI coach on a model API from inside VibeSynergy instead of routines in an AI app:
the morning, evening and weekly jobs on the scheduler, and the public insight of a workout
(when VibeSynergy publishes it, after a text change, or ``activity.published``). The model
gets VibeSynergy's own MCP tools in-process, writes its coach entry with
``vibesynergy_coach_write``, and the entry is mailed as the report. Off by default; switched
on in Coach → Settings once an API key is set.

Modules: ``settings`` (switch, cap, key), ``pricing`` (cost from usage), ``model`` (the model
client; tests use a fake), ``tools`` (the in-process tool box), ``prompts`` (docs/coach-prompts),
``runner`` (one run: loop, budget, report), ``schedule`` (when jobs are due, the job queue).
"""

from __future__ import annotations

# No model is named here: the athlete chooses each from the provider's own list in Settings →
# AI coach (the AI list, 07-12-2026; ``settings.LEGACY_MODEL`` keeps older installs as they ran).
MODEL_KINDS = ("coach", "insight")  # coach: morning, evening, week review; insight: the line
from vibesynergy.coach_runner import registry  # noqa: E402  (tasks live in the registry)

JOBS = registry.live()
REPORT_JOBS = registry.reports()
