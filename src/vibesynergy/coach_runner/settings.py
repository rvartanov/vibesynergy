"""The runner's switch, monthly cap, schedule and API key.

Defaults come from ``[coach_runner]`` in config.toml (``monthly_cap_usd`` 95, ``max_turns``,
``max_output_tokens``, ``effort``); the portal's switch and cap are stored in the encrypted
``coach_runner`` secret store and win, so a change applies at the next scheduler tick without a
restart. The schedule ("when the reports are made, time and day") is stored there
too: per report on or off, a local time and the weekdays (Monday is 0). The API key is stored
there too, encrypted, and never leaves it: not in a response, a log line or the audit log (only
whether one is set, and when it changed).
"""

from __future__ import annotations

import contextlib
import math
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log

STORE = "coach_runner"
SETTINGS_DOC = "settings"
KEY_DOC = "api_key"
# AI providers, in the order and with the names of the maintainer's AI list (shared standard 1j,
# 07-12-2026): Anthropic (Claude), OpenAI, Google (Gemini), xAI (Grok), OpenRouter, another
# OpenAI-compatible API and a local server. Anthropic speaks its Messages API; the others
# the OpenAI format (Google
# through its OpenAI-compatible endpoint). A key per provider, in this store; the local
# server needs its address and maybe no key. OpenAI (device code) and OpenRouter (OAuth with
# PKCE, which hands out a key) can also be linked by signing in (``signin``, #399); a linked
# account wins over the key. Anthropic signs in only where an installer has its approval;
# Google and xAI are key only.
# "compatible" is any other service or gateway that speaks the OpenAI format: like the local
# server it needs its address, and maybe a key.
PROVIDERS = ("anthropic", "openai", "google", "xai", "openrouter", "compatible", "local")
# The providers reached at an address the athlete gives, with the setting that holds it.
ADDRESSES = {"compatible": "compatible_url", "local": "local_url"}
PROVIDER_URLS = {
    "openai": "https://api.openai.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
    "xai": "https://api.x.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
TASKS = (
    "morning",
    "evening",
    "weekly",
    "monthly",
    "block",
    "race",
    "test",
    "thresholds",
    "kb",
    "injury",
    "checkin",
    "insight",
    "replan",
    "chat",
    # The chat's own lines (#421): a function the athlete starts to build or reshape his plan
    # runs on its own choice from its first turn, and the rolling summary on its own.
    "plan_chat",
    "chat_summary",
    "catch_up",
    # The check before a new version of the day's advice (``coach_runner.gate``).
    "advice_gate",
    # The answer to a reply to a report (``coach_runner.reply_answer``).
    "reply",
    # The independent look at the plan (``coach_runner.plan_review``, #61).
    "plan_review",
    # The internal review of a new or rebuilt season plan (``coach_runner.plan_panel``): the
    # chair, and the judges that look apart from each other.
    "plan_panel",
    "panel_goal",
    "panel_safety",
    "panel_method",
)
# The judges of the internal review: no switch of their own, they follow its chair.
PANEL_JUDGES = ("panel_goal", "panel_safety", "panel_method")
# Choices that follow the chat (no switch or schedule of their own).
CHAT_TASKS = ("plan_chat", "chat_summary")
# Choices that follow another task, shown on its group's list: the task they follow.
LINE_TASKS = {
    **dict.fromkeys(CHAT_TASKS, "chat"),
    "advice_gate": "morning",
    **dict.fromkeys(PANEL_JUDGES, "plan_panel"),
}
# Tasks added after settings were saved with a model for every task: they start without one,
# so an upgrade never puts them on the old one model.
NEW_TASKS = ("advice_gate", "reply", "plan_review", "plan_panel", *PANEL_JUDGES)
# Tasks started by an event, not a clock: their switch is "on" in the task; the
# reports keep theirs in the schedule. The chat (#382) is switched the same way.
EVENT_TASKS = (
    "test",
    "injury",
    "checkin",
    "insight",
    "replan",
    "chat",
    "catch_up",
    "advice_gate",
    "reply",
    "plan_review",
    "plan_panel",
)
# Who handles a task (#643): the built-in AI coach, the athlete's own agent over MCP, or both
# (``coach_runner.handler``). Saved as ``tasks.<id>.handler``; none saved is the built-in coach.
HANDLERS = ("builtin", "mcp", "both")
STATE_DOC = "state"
# When the insight of a new activity is written (``tasks.insight.timing``): at once (default),
# with the next coach run of the day, or at a fixed time (``tasks.insight.time``; none saved:
# the evening report's time). See ``coach_runner.batching``.
INSIGHT_TIMINGS = ("direct", "next_run", "fixed")
INSIGHT_DEFAULT_TIMING = "direct"

DEFAULT_CAP_USD = 95.0
# A scheduled run (#382 step 3c): no token total of its own (``max_output_tokens`` in
# config.toml sets one; without it there is none), each response up to the model's own
# output limit, the loop guard (``coach_runner.guards``), the monthly cap, and ``max_turns``
# model calls as a last-resort backstop.
DEFAULT_MAX_TURNS = 40
# One chat turn (#382). No token ceilings of our own: a response may write up to the model's
# own output limit, and a turn has no output or input total. What guards a turn is its
# behaviour (``coach_runner.chat``: the same call or error again and again, rounds that
# change nothing, a response that repeats itself), the monthly cost cap, and one last-resort
# backstop on the number of model calls, far beyond normal use (``chat_max_rounds``; for a
# turn of a function the athlete started ``chat_function_max_rounds``). An installer who
# wants a token total sets ``chat_max_output_tokens`` / ``chat_max_input_tokens`` (and the
# ``chat_function_`` ones) in ``[coach_runner]``; without them there is none. The newest
# ``chat_history_messages`` go in full (older ones live in the rolling summary), and each
# tool result is cut at ``chat_tool_result_chars`` characters.
DEFAULT_CHAT_MAX_ROUNDS = 150
DEFAULT_CHAT_HISTORY = 12
# 8,000 since the AI cost proposal (part B): a long tool result is read again on every
# following round of the turn; the model asks for a narrower period when it needs more.
DEFAULT_CHAT_TOOL_RESULT_CHARS = 8_000
DEFAULT_CHAT_FUNCTION_MAX_ROUNDS = 150
DEFAULT_EFFORT = "high"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The reasoning level per task (#291) when none is chosen: more for the tasks with many
# constraints (plan revision, the reviews, thresholds, the knowledge base), less for the short
# daily texts, least for the line under a public activity. An ``effort`` in config.toml's
# [coach_runner] is the default of every task instead, as before #291. A task's own choice is
# stored with its provider and model; "" is the default. ``catalog.resolve`` fits a level to
# what the model takes.
DEFAULT_REASONING = {
    "morning": "medium",
    "evening": "medium",
    "injury": "medium",
    "checkin": "medium",
    "chat": "medium",
    "insight": "low",
    "chat_summary": "low",
    "advice_gate": "off",
    "reply": "off",
    "plan_review": "off",
    "plan_panel": "high",
    **dict.fromkeys(PANEL_JUDGES, "high"),
}
REASONING_CHOICES = ("off", *EFFORTS)
# Every task has its own provider, model and thinking level (#421: "a model per task"). The
# three model levels of #382 step 3c (light, medium, heavy) are gone; settings saved with them
# are upgraded once (``_upgrade``): a task that pointed to a level gets exactly that level's
# provider, model and thinking level, "Plan in the chat" the heavy one and "Chat summary" the
# light one, so nothing that runs changes. ``TASKS_VERSION`` marks an upgraded document.
TASKS_VERSION = 2
# The models an older version knew by kind of run; any other saved name ran on its one model.
_OLD_MODELS = ("claude-opus-5-5", "claude-sonnet-5", "claude-haiku-4-5-20251001")
_OLD_LEVELS = ("light", "medium", "heavy")
_OLD_TASK_LEVELS = {
    "insight": "light",
    "checkin": "light",
    "catch_up": "light",
    "replan": "heavy",
    "block": "heavy",
}  # every other task: medium
_OLD_LEVEL_REASONING = {"light": "low", "medium": "medium", "heavy": "high"}
# Settings saved before the levels had none: each level started from the model of the task
# that fits it best.
_OLD_LEVEL_SEEDS = {"light": "insight", "medium": "chat", "heavy": "replan"}
# What the new chat tasks ran on under the levels.
_FROM_LEVEL = {"plan_chat": "heavy", "chat_summary": "light"}
# The recommendation per task (#421): the kind of model (``catalog.KINDS``: light = fast
# and economical, medium = balanced, heavy = most thorough) and the thinking level. Product
# configuration, shown under each task as a hint and used for the suggestion in the model
# dropdown; never applied by itself. Starting values: #382 step 3c's level per task and the
# per-task thinking defaults (#291); the comparison of #552 (docs/MODEL_COMPARISON.md) set the
# kind for the morning, evening and insight tasks. Every task of a group's role takes the same
# kind (``GROUPS``), so one choice fits the whole role: the week review follows the other
# reviews. The chat takes a light model since its helper finishes what needs more thought.
RECOMMENDED: dict[str, tuple[str, str]] = {
    "morning": ("light", "medium"),
    "evening": ("light", "medium"),
    "weekly": ("medium", "high"),
    "monthly": ("medium", "high"),
    "block": ("heavy", "high"),
    "race": ("medium", "high"),
    "test": ("medium", "high"),
    "thresholds": ("medium", "high"),
    "kb": ("medium", "high"),
    "injury": ("medium", "medium"),
    "checkin": ("light", "low"),
    "insight": ("medium", "low"),
    "replan": ("heavy", "high"),
    "chat": ("light", "low"),
    "plan_chat": ("heavy", "high"),
    "chat_summary": ("light", "low"),
    "advice_gate": ("light", "off"),
    "reply": ("light", "off"),
    "plan_review": ("medium", "off"),
    "plan_panel": ("heavy", "high"),
    **dict.fromkeys(PANEL_JUDGES, ("heavy", "high")),
}
# The groups the tasks are shown and chosen in: one main model and, where it helps, one helper
# model for the heavier tasks. The first task of a role leads: its recommendation stands for
# the role. A run always reads its own task's choice; a group's choice is written to every
# task that follows it (``js/model_groups.js``), and ``group_models`` remembers it.
GROUPS: dict[str, dict[str, tuple[str, ...]]] = {
    "chat": {"main": ("chat", "reply", "chat_summary"), "helper": ("plan_chat",)},
    "daily": {"main": ("morning", "evening", "checkin", "advice_gate"), "helper": ("injury",)},
    "plan": {"main": ("plan_review", "test", "thresholds"), "helper": ("replan",)},
    # The internal review: the judges, each best on a model of its own, and the chair.
    "panel": {"main": PANEL_JUDGES, "helper": ("plan_panel",)},
    "reviews": {"main": ("weekly", "monthly", "race"), "helper": ("block",)},
    "background": {"main": ("insight", "kb"), "code": ("catch_up",)},
}
MODEL_ROLES = ("main", "helper")
# Tasks that run as code, without a model (``registry``: ``runs="code"``): nothing to choose.
CODE_TASKS = ("catch_up",)
MAX_CAP_USD = 1000.0
EVERY_DAY = [0, 1, 2, 3, 4, 5, 6]
DEFAULT_SCHEDULE: dict[str, dict[str, Any]] = {
    # The fixed advice run (#90): 07:00, before the athlete's check-in. New data after it
    # makes a new version of the advice (coach_runner.triggers).
    "morning": {"on": True, "time": "07:00", "days": EVERY_DAY},
    "evening": {"on": True, "time": "21:45", "days": EVERY_DAY},
    "weekly": {"on": True, "time": "19:44", "days": [6]},
    # Monthly runs on a day of the month (1-28), not a weekday (task 14). Off by
    # default: the block review covers it; optional.
    "monthly": {"on": False, "time": "10:04", "days": EVERY_DAY, "monthday": 1},
    # Only on the Sunday a plan phase ends (task 12).
    "block": {"on": True, "time": "20:14", "days": [6]},
    # Only on the days a race is ``RACE_DAYS_BEFORE`` away (task 13).
    "race": {"on": True, "time": "18:04", "days": EVERY_DAY},
    # Only when the measured values disagree with the thresholds, once per signal (task 11).
    "thresholds": {"on": True, "time": "09:34", "days": [0]},
    # Knowledge-base care on a day of the month (task 18).
    "kb": {"on": True, "time": "10:34", "days": EVERY_DAY, "monthday": 15},
}
# Version 2 of the saved schedule (#90): the morning run moved to 07:00. A schedule saved
# before keeps every choice except the morning time, which follows the new default once.
SCHEDULE_VERSION = 2
# Version 2 of the saved advice settings (the AI cost proposal, PR A): at most 2 updates a day
# and 30 quiet minutes. Settings saved before keep every choice except a value still at the old
# default (10 updates, 5 minutes), which follows the new default once.
ADVICE_VERSION = 2
RACE_DAYS_BEFORE = (7, 1)
MONTHLY_JOBS = ("monthly", "kb")  # on a day of the month, not a weekday
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# What a key of each provider starts with, checked when it is saved so a key pasted under
# the wrong provider is caught there. A local server has no fixed form.
# Google's keys have no fixed form that holds for every key it issues, so none is checked.
KEY_PREFIXES = {"anthropic": "sk-ant-", "openai": "sk-", "xai": "xai-", "openrouter": "sk-or-"}
KEY_ERRORS = {
    "anthropic": "This does not look like a key for this provider (it should start with sk-ant-).",
    "openai": "This does not look like a key for this provider (it should start with sk-).",
    "xai": "This does not look like a key for this provider (it should start with xai-).",
    "openrouter": "This does not look like a key for this provider (it should start with sk-or-).",
}
ADDRESS_ERRORS = {
    "local": "Give the local server's address, e.g. http://localhost:11434/v1.",
    "compatible": "Give the address of the API, e.g. https://api.example.com/v1.",
}
# No model is chosen in code (the AI list, 07-12-2026): a new install chooses its models in
# Settings → AI coach, from the provider's own list, and until then nothing runs. Settings
# saved before this rule ran every task on one model when nothing was chosen; for those, and
# only those, that model stays what they run on, so an upgrade changes nothing that runs.
# ``CHOICE_VERSION`` in the saved document marks settings first saved under this rule; a
# document from before keeps loading as it always did.
LEGACY_PROVIDER = "anthropic"
LEGACY_MODEL = "claude-opus-5-5"
CHOICE_VERSION = 1
NO_MODEL = "No model is chosen for this task yet. Choose one under Settings → AI coach."


class RunnerSettingsError(ValueError):
    """A setting was not saved; the message is plain English for the page to translate."""


@dataclass(frozen=True)
class RunnerSettings:
    enabled: bool
    monthly_cap_usd: float
    max_turns: int
    max_output_tokens: int | None
    effort: str
    api_key_set: bool
    schedule: dict[str, dict[str, Any]]
    models: dict[str, str]
    tasks: dict[str, dict[str, Any]]
    keys: dict[str, bool]
    local_url: str | None
    compatible_url: str | None
    # The advice during the day (#90, #169): {"limited": the tick box, "max_runs": automatic
    # updates per day, 0 = off, "collapse_minutes"}.
    advice: dict[str, Any] = field(default_factory=dict)
    # When an AI coach may reach the athlete (#119): {"on", "start", "end"}, local time.
    contact: dict[str, Any] = field(default_factory=dict)
    # Full AI mode (#844, ``full_ai``): the setting plus ``active``.
    full_ai: dict[str, Any] = field(default_factory=dict)
    # Prompt caching (#260): {"keep_warm", "ttl", "local_hints"}.
    caching: dict[str, Any] = field(default_factory=dict)
    # Whether config.toml sets ``effort``: then it is every task's default level (#291).
    effort_set: bool = False
    # One chat turn's ceilings (#382).
    chat_max_rounds: int = DEFAULT_CHAT_MAX_ROUNDS
    # Token totals per turn: None (the default) is no limit; only config.toml sets one.
    chat_max_output_tokens: int | None = None
    chat_history: int = DEFAULT_CHAT_HISTORY
    chat_max_input_tokens: int | None = None
    chat_tool_result_chars: int = DEFAULT_CHAT_TOOL_RESULT_CHARS
    # A turn of a function the athlete started (#382 step 3b): its own backstop.
    chat_function_max_rounds: int = DEFAULT_CHAT_FUNCTION_MAX_ROUNDS
    chat_function_max_output_tokens: int | None = None
    chat_function_max_input_tokens: int | None = None
    # The monthly limit's own switch: off keeps the amount for later, and nothing stops on it.
    monthly_cap_on: bool = True

    def over_cap(self, spent: float) -> bool:
        """Whether ``spent`` dollars this month reach the limit; never with the limit off."""
        return self.monthly_cap_on and spent >= self.monthly_cap_usd

    # The model chosen per group and role: {"chat.main": {"provider", "model", "reasoning"}}.
    group_models: dict[str, dict[str, str]] = field(default_factory=dict)
    # The model that takes over when a provider fails (#1062, ``fallback``): {"provider",
    # "model", "reasoning"}, or {} for none.
    fallback: dict[str, str] = field(default_factory=dict)
    # Providers the athlete signed in to (#399): {"openai": True, ...}.
    linked: dict[str, bool] = field(default_factory=dict)

    def usable(self, provider: str) -> bool:
        if provider in ADDRESSES:
            return bool(self.address(provider))
        return bool(self.keys.get(provider) or self.linked.get(provider))

    def address(self, provider: str) -> str | None:
        """Where a provider without a fixed address of its own is reached."""
        return getattr(self, ADDRESSES[provider])

    def reachable(self, provider: str) -> bool:
        """Whether a task on ``provider`` can run: on it, or on the fallback model."""
        return self.usable(provider) or self.falls_back

    @property
    def falls_back(self) -> bool:
        return bool(self.fallback) and self.usable(self.fallback["provider"])


def store(rt) -> SecretStore:
    return SecretStore(rt.settings.secrets_dir, STORE)


def _optional(value: Any) -> int | None:
    """A limit config.toml may set; without one (or a value that is no positive number),
    none."""
    found = _number(value, 0.0)
    return int(found) if found > 0 else None


def _number(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) and number > 0 else default


def load(rt) -> RunnerSettings:
    from vibesynergy.coach_runner import full_ai

    cfg = rt.settings.coach_runner or {}
    saved = _upgraded(rt, store(rt).get(SETTINGS_DOC) or {})
    effort = str(cfg.get("effort") or DEFAULT_EFFORT)
    linked = _linked(rt)
    return RunnerSettings(
        linked=linked,
        enabled=bool(saved.get("enabled", False)),
        monthly_cap_usd=_number(
            saved.get("monthly_cap_usd"), _number(cfg.get("monthly_cap_usd"), DEFAULT_CAP_USD)
        ),
        monthly_cap_on=saved.get("monthly_cap_on") is not False,
        max_turns=int(_number(cfg.get("max_turns"), DEFAULT_MAX_TURNS)),
        max_output_tokens=_optional(cfg.get("max_output_tokens")),
        effort=effort if effort in EFFORTS else DEFAULT_EFFORT,
        api_key_set=any(api_key(rt, p) for p in PROVIDERS)
        or any(saved.get(name) for name in ADDRESSES.values())
        or any(linked.values()),
        schedule=_schedule(saved.get("schedule"), saved.get("schedule_version")),
        models=(models := _models(saved.get("models"), _legacy(saved))),
        tasks=_tasks(saved.get("tasks"), models),
        group_models=_group_models(saved.get("group_models")),
        fallback=_fallback(saved.get("fallback")),
        keys={p: bool(api_key(rt, p)) for p in PROVIDERS},
        local_url=saved.get("local_url") or None,
        compatible_url=saved.get("compatible_url") or None,
        advice=_advice(saved.get("advice"), saved.get("advice_version")),
        contact=_contact(saved.get("contact")),
        full_ai=full_ai.resolve(rt, saved.get("full_ai")),
        caching=_caching(saved.get("caching")),
        effort_set=effort in EFFORTS and bool(cfg.get("effort")),
        chat_max_rounds=int(_number(cfg.get("chat_max_rounds"), DEFAULT_CHAT_MAX_ROUNDS)),
        chat_max_output_tokens=_optional(cfg.get("chat_max_output_tokens")),
        chat_history=int(_number(cfg.get("chat_history_messages"), DEFAULT_CHAT_HISTORY)),
        chat_max_input_tokens=_optional(cfg.get("chat_max_input_tokens")),
        chat_tool_result_chars=int(
            _number(cfg.get("chat_tool_result_chars"), DEFAULT_CHAT_TOOL_RESULT_CHARS)
        ),
        chat_function_max_rounds=int(
            _number(cfg.get("chat_function_max_rounds"), DEFAULT_CHAT_FUNCTION_MAX_ROUNDS)
        ),
        chat_function_max_output_tokens=_optional(cfg.get("chat_function_max_output_tokens")),
        chat_function_max_input_tokens=_optional(cfg.get("chat_function_max_input_tokens")),
    )


def _set_effort(rt) -> str | None:
    """config.toml's ``effort`` when it sets a valid one: then every default level."""
    effort = (rt.settings.coach_runner or {}).get("effort")
    return str(effort) if effort in EFFORTS else None


def _linked(rt) -> dict[str, bool]:
    from vibesynergy.coach_runner import signin

    return {p: signin.linked(rt, p) for p in signin.PROVIDERS}


def has_access(rt, doc: dict[str, Any] | None = None) -> bool:
    """A key, a linked account or a server's address: something the runner can call."""
    kept: dict[str, Any] = doc if doc is not None else (store(rt).get(SETTINGS_DOC) or {})
    return (
        any(api_key(rt, p) for p in PROVIDERS)
        or any(kept.get(name) for name in ADDRESSES.values())
        or any(_linked(rt).values())
    )


def default_reasoning(cfg: RunnerSettings, task: str) -> str:
    """The task's thinking level when none is chosen (#291): config.toml's ``effort`` when it
    sets one, else the task's own default."""
    if cfg.effort_set:
        return cfg.effort
    return DEFAULT_REASONING.get(task, DEFAULT_EFFORT)


def choice(cfg: RunnerSettings, task: str) -> dict[str, str]:
    """What a task runs on: its own provider, model and thinking level (or its default). The
    model is "" while none is chosen (``chosen``)."""
    spec = cfg.tasks.get(task) or {}
    return {
        "task": task,
        "provider": spec.get("provider") or "",
        "model": spec.get("model") or "",
        "reasoning": spec.get("reasoning") or default_reasoning(cfg, task),
    }


def chosen(pick: dict[str, str]) -> bool:
    """Whether a choice (``choice``) names a provider and a model; a new
    install has none until the athlete picks one, and then nothing runs on it."""
    return bool(pick.get("provider") in PROVIDERS and pick.get("model"))


def reasoning_choice(cfg: RunnerSettings, task: str) -> str:
    """The task's chosen reasoning level, or its default."""
    return choice(cfg, task)["reasoning"]


# Prompt caching (#260, ``coach_runner.caching``). ``keep_warm``: refresh the shared cached
# prefix before it expires when a next call is expected and that is cheaper than writing it
# again (Anthropic only). ``ttl``: the cache lifetime of the prefix, "auto" (from the measured
# spacing of the runs), "5m" or "1h". ``local_hints``: send a local server its own cache
# fields (llama.cpp ``cache_prompt``, Ollama ``keep_alive``); off because a server that does
# not know them may refuse the request.
DEFAULT_CACHING: dict[str, Any] = {"keep_warm": True, "ttl": "auto", "local_hints": False}
CACHE_TTLS = ("auto", "5m", "1h")


def _caching(saved: Any) -> dict[str, Any]:
    saved = saved if isinstance(saved, dict) else {}
    out = dict(DEFAULT_CACHING)
    for key in ("keep_warm", "local_hints"):
        if isinstance(saved.get(key), bool):
            out[key] = saved[key]
    if saved.get("ttl") in CACHE_TTLS:
        out["ttl"] = saved["ttl"]
    return out


def _contact(saved: Any) -> dict[str, Any]:
    from vibesynergy.coach_runner import contact

    return contact.normalise(saved)


def _advice(saved: Any, version: Any = ADVICE_VERSION) -> dict[str, Any]:
    from vibesynergy.coach_runner import triggers

    saved = saved if isinstance(saved, dict) else {}
    if saved and version != ADVICE_VERSION:
        saved = {
            **saved,
            **{
                k: getattr(triggers, f"DEFAULT_{k.upper()}")
                for k, old in triggers.OLD_DEFAULTS.items()
                if saved.get(k) == old
            },
        }
    found = saved.get("max_runs")
    ok = isinstance(found, int) and not isinstance(found, bool)
    window = saved.get("collapse_minutes")
    fits = (
        isinstance(window, int)
        and not isinstance(window, bool)
        and triggers.COLLAPSE_MIN <= window <= triggers.COLLAPSE_MAX
    )
    # The tick box (#169): "limited" false means no daily limit. A stored number without it
    # (before the tick box) stays and counts: ticked.
    limited = saved.get("limited")
    return {
        "limited": limited if isinstance(limited, bool) else True,
        "max_runs": found if ok else triggers.DEFAULT_MAX_RUNS,
        # New data within this many quiet minutes makes one new version (#260).
        "collapse_minutes": window if fits else triggers.DEFAULT_COLLAPSE_MINUTES,
    }


def _legacy(saved: Any) -> bool:
    """Settings saved before a model had to be chosen: they ran on ``LEGACY_MODEL`` wherever
    nothing was chosen, and keep doing so. A new install (nothing saved) is not one."""
    return isinstance(saved, dict) and bool(saved) and saved.get("choice_version") is None


def _own(mine: dict[str, Any], default: str) -> dict[str, str]:
    """A task's own provider, model and thinking level as saved. ``default`` is the model
    of settings saved before the choice was needed ("" for a new install)."""
    provider = mine.get("provider") if mine.get("provider") in PROVIDERS else ""
    model = str(mine.get("model") or "")
    if not model and (not provider or provider == LEGACY_PROVIDER) and default:
        provider, model = LEGACY_PROVIDER, default
    return {
        "provider": provider,
        "model": model,
        "reasoning": mine.get("reasoning") if mine.get("reasoning") in REASONING_CHOICES else "",
    }


def _group_models(saved: Any) -> dict[str, dict[str, str]]:
    """The model chosen per group and role, as far as it still names one."""
    out = {}
    for group, roles in GROUPS.items():
        for role in MODEL_ROLES:
            mine = saved.get(f"{group}.{role}") if isinstance(saved, dict) else None
            if role in roles and isinstance(mine, dict) and chosen(own := _own(mine, "")):
                out[f"{group}.{role}"] = own
    return out


def _fallback(saved: Any) -> dict[str, str]:
    """The saved fallback model, or {} while none is chosen."""
    return own if isinstance(saved, dict) and chosen(own := _own(saved, "")) else {}


def _checked_group_models(value: Any, current: dict[str, dict[str, str]]) -> dict[str, Any]:
    """``current`` with the groups' choices of ``value``. The tasks that follow a group are
    checked against the provider's list on their own; this is what the page shows."""
    keys = {f"{group}.{role}" for group, roles in GROUPS.items() for role in roles}
    if not isinstance(value, dict) or set(value) - {k for k in keys if not k.endswith(".code")}:
        raise RunnerSettingsError("Unknown setting.")
    for spec in value.values():
        if not isinstance(spec, dict) or set(spec) != {"provider", "model", "reasoning"}:
            raise RunnerSettingsError("Unknown setting.")
        if spec["provider"] not in PROVIDERS:
            raise RunnerSettingsError("Choose one of the listed providers.")
        if not _model_name(spec["model"]):
            raise RunnerSettingsError("Give the model's name as the provider writes it.")
        if spec["reasoning"] and spec["reasoning"] not in REASONING_CHOICES:
            raise RunnerSettingsError("Choose one of the listed thinking levels.")
    return {**current, **value}


def _tasks(saved: Any, models: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Per task its own provider, model and thinking level ("" is the task's default), and an
    event task's switch. ``models`` is the model per kind of run of settings saved before the
    choice was needed ("" for a new install)."""
    saved = saved if isinstance(saved, dict) else {}
    out = {}
    for task in TASKS:
        mine = saved.get(task) if isinstance(saved.get(task), dict) else {}
        old = "" if task in NEW_TASKS else models["insight" if task == "insight" else "coach"]
        out[task] = _own(mine, old)
        if task in EVENT_TASKS:
            out[task]["on"] = mine.get("on") is not False
        if mine.get("handler") in HANDLERS:
            out[task]["handler"] = mine["handler"]  # who handles it (#643); absent: builtin
        if task == "insight":
            out[task]["timing"] = (
                mine["timing"] if mine.get("timing") in INSIGHT_TIMINGS else INSIGHT_DEFAULT_TIMING
            )
            if isinstance(mine.get("time"), str) and _TIME.match(mine["time"]):
                out[task]["time"] = mine["time"]
    return out


# --- the upgrade from the model levels (#382 step 3c) to a model per task (#421) -----------


def _old_reasoning(task: str, effort: str | None) -> str:
    """The thinking level a task without its own choice ran on before the levels: config's
    ``effort`` when set, else the task's default (#291)."""
    return effort or DEFAULT_REASONING.get(task, DEFAULT_EFFORT)


def _old_default_level(level: str, models: dict[str, str]) -> dict[str, str]:
    model = models["insight" if level == "light" else "coach"]
    return {"provider": LEGACY_PROVIDER if model else "", "model": model, "reasoning": ""}


def _old_levels(
    saved: Any, tasks: Any, models: dict[str, str], effort: str | None, legacy: bool
) -> dict[str, dict[str, str]]:
    """The three model levels as #382 step 3c loaded them: saved ones as saved (a level saved
    as "standard" is medium); before any was saved each started from the task that fits it
    best, its thinking level included; in a new install with nothing saved."""
    saved = saved if isinstance(saved, dict) else {}
    if "standard" in saved and "medium" not in saved:
        saved = {**saved, "medium": saved["standard"]}
    tasks = tasks if isinstance(tasks, dict) else {}
    out = {}
    for level in _OLD_LEVELS:
        mine = saved.get(level)
        if isinstance(mine, dict):
            out[level] = _own(mine, _old_default_level(level, models)["model"])
            continue
        if saved or not legacy:
            out[level] = _old_default_level(level, models)
            continue
        seed_task = _OLD_LEVEL_SEEDS[level]
        seed = tasks.get(seed_task) if isinstance(tasks.get(seed_task), dict) else {}
        found = _own(seed, models["insight" if seed_task == "insight" else "coach"])
        ran_on = found["reasoning"] or _old_reasoning(seed_task, effort)
        default = effort or _OLD_LEVEL_REASONING[level]
        out[level] = {**found, "reasoning": "" if ran_on == default else ran_on}
    return out


def _old_ran_on(
    task: str,
    mine: dict[str, Any],
    levels: dict[str, dict[str, str]],
    models: dict[str, str],
    effort: str | None,
    legacy: bool,
) -> dict[str, str]:
    """(provider, model, thinking level) a task ran on under the levels, defaults resolved."""
    own = _own(mine, models["insight" if task == "insight" else "coach"])
    if task in _FROM_LEVEL:
        level = _FROM_LEVEL[task]
    else:
        level = mine.get("level")
        if level == "standard":  # its name before it was renamed
            level = "medium"
        if level not in (*_OLD_LEVELS, "own"):
            # Saved before the levels, or never: #382 step 3c put it on its level only when
            # that ran on exactly what it ran on, which is the same as its own choice here.
            level = "own" if legacy else _OLD_TASK_LEVELS.get(task, "medium")
    if level == "own":
        return {**own, "reasoning": own["reasoning"] or _old_reasoning(task, effort)}
    spec = levels[level]
    return {
        "provider": spec["provider"],
        "model": spec["model"],
        "reasoning": spec.get("reasoning") or effort or _OLD_LEVEL_REASONING[level],
    }


def _upgrade(doc: dict[str, Any], effort: str | None) -> dict[str, Any]:
    """A settings document of before #421 with every task's own choice: a task that pointed
    to a model level gets that level's provider, model and thinking level, a task with its
    own choice keeps it, "Plan in the chat" gets the heavy level and "Chat summary" the light
    one. The thinking level each ran on is stored as it is, never as "" (the default), so a
    later change of config.toml's ``effort`` changes nothing. The levels are dropped."""
    legacy = _legacy(doc)
    models = _models(doc.get("models"), legacy)
    saved = doc.get("tasks") if isinstance(doc.get("tasks"), dict) else {}
    levels = _old_levels(doc.get("levels"), saved, models, effort, legacy)
    tasks = {}
    for task in TASKS:
        mine = saved.get(task) if isinstance(saved.get(task), dict) else {}
        if task in NEW_TASKS:
            ran = {"provider": "", "model": "", "reasoning": ""}
        else:
            ran = _old_ran_on(task, mine, levels, models, effort, legacy)
        # The level it ran on, written out: a later change of config.toml's ``effort``
        # must not change what an upgraded task runs on.
        spec: dict[str, Any] = {
            # A model saved without a provider ran on the one provider of then.
            "provider": ran["provider"] or (LEGACY_PROVIDER if ran["model"] else ""),
            "model": ran["model"],
            "reasoning": ran["reasoning"],
        }
        if task in EVENT_TASKS:
            spec["on"] = mine.get("on") is not False
        if mine.get("handler") in HANDLERS:
            spec["handler"] = mine["handler"]
        tasks[task] = spec
    out = {k: v for k, v in doc.items() if k != "levels"}
    out["tasks"] = tasks
    out["tasks_version"] = TASKS_VERSION
    return out


_held = threading.local()


@contextlib.contextmanager
def _locked(rt) -> Iterator[None]:
    """The settings document's lock, across processes (``SecretStore.lock``): a read,
    change and write of it never crosses another. Taken again in the same thread it is
    already held."""
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    with store(rt).lock(SETTINGS_DOC):
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0


def _upgraded(rt, doc: dict[str, Any]) -> dict[str, Any]:
    """The settings document in today's form, upgraded and stored once when it is older.
    Under the lock and read again, so a save made meanwhile is upgraded, never overwritten."""
    if not doc or doc.get("tasks_version") == TASKS_VERSION:
        return doc
    with _locked(rt):
        doc = store(rt).get(SETTINGS_DOC) or {}
        if not doc or doc.get("tasks_version") == TASKS_VERSION:
            return doc
        new = _upgrade(doc, _set_effort(rt))
        store(rt).set(SETTINGS_DOC, new)
    return new


def _set_address(rt, doc: dict[str, Any], provider: str, url: str) -> None:
    """Keep a server's address in ``doc``. Another address has its own models, so the kept list
    goes; the key of an OpenAI-compatible API is only for the server it was typed for."""
    from urllib.parse import urlsplit

    from vibesynergy.coach_runner import catalog

    name = ADDRESSES[provider]
    if (url and not re.match(r"^https?://[^\s/]+", url)) or re.search(r"\s", url):
        raise RunnerSettingsError(ADDRESS_ERRORS[provider])
    if provider == "compatible":  # pasted with the endpoint of a call: the start is asked for
        url = re.sub(r"/(chat/completions|models)?/*$", "", url)
    before = str(doc.get(name) or "")
    if url == before:
        return
    doc[name] = url or None
    catalog.forget(rt, provider)
    if provider == "compatible" and urlsplit(url)[:2] != urlsplit(before)[:2]:
        store(rt).delete(_key_doc(provider))


def _model_name(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 100 and " " not in value


def _models(saved: Any, legacy: bool = True) -> dict[str, str]:
    """The model per kind of run, as saved before the per-task choice (coach, insight):
    the one saved, else ``LEGACY_MODEL`` for settings from before the choice was needed,
    else nothing ("")."""
    from vibesynergy.coach_runner import MODEL_KINDS

    saved = saved if isinstance(saved, dict) else {}
    if legacy:
        # As those versions read it: a name outside their own list ran on the one model.
        return {
            kind: saved[kind] if saved.get(kind) in _OLD_MODELS else LEGACY_MODEL
            for kind in MODEL_KINDS
        }
    return {kind: saved[kind] if _model_name(saved.get(kind)) else "" for kind in MODEL_KINDS}


def _schedule(saved: Any, version: Any = SCHEDULE_VERSION) -> dict[str, dict[str, Any]]:
    """The defaults with what was saved on top, per report. A schedule saved before
    version 2 gets the new morning time (07:00); its other choices stay."""
    saved = saved if isinstance(saved, dict) else {}
    out = {}
    for job, default in DEFAULT_SCHEDULE.items():
        mine = saved.get(job) if isinstance(saved.get(job), dict) else {}
        out[job] = {**default, **mine}
    if saved and version != SCHEDULE_VERSION:
        out["morning"]["time"] = DEFAULT_SCHEDULE["morning"]["time"]
    return out


def default_schedule() -> dict[str, dict[str, Any]]:
    """A fresh copy of the default schedule."""
    return _schedule(None)


def _check_schedule(value: Any, current: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict) or set(value) - set(DEFAULT_SCHEDULE):
        raise RunnerSettingsError("Unknown report.")
    out = {job: dict(spec) for job, spec in current.items()}
    for job, change in value.items():
        allowed = {"on", "time", "days"} | ({"monthday"} if job in MONTHLY_JOBS else set())
        if not isinstance(change, dict) or set(change) - allowed:
            raise RunnerSettingsError("Unknown setting.")
        spec = {**out[job], **change}
        if not isinstance(spec["on"], bool):
            raise RunnerSettingsError("Choose on or off.")
        if not isinstance(spec["time"], str) or not _TIME.match(spec["time"]):
            raise RunnerSettingsError("Give the time as hours and minutes, e.g. 21:45.")
        days = spec["days"]
        if (
            not isinstance(days, list)
            or any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in days)
            or len(set(days)) != len(days)
        ):
            raise RunnerSettingsError("Choose the days from Monday to Sunday.")
        if spec["on"] and not days:
            raise RunnerSettingsError("Choose at least one day, or switch this report off.")
        if job in MONTHLY_JOBS:
            monthday = spec.get("monthday")
            if (
                isinstance(monthday, bool)
                or not isinstance(monthday, int)
                or not 1 <= monthday <= 28
            ):
                raise RunnerSettingsError("Choose a day of the month from 1 to 28.")
        if job in ("weekly", "block", "thresholds") and len(days) > 1:
            raise RunnerSettingsError("The week review runs on one day.")
        spec["days"] = sorted(days)
        out[job] = spec
    return out


def _check_model(
    rt, before: dict[str, Any], provider: str, model: str, merged: dict[str, Any]
) -> str:
    """Check a task's model and reasoning level against the provider's list (#295, #291) and
    return the level to keep. Only what changed is checked, so a model that has since left
    the list, or a level that no longer fits, does not block saving the rest of the page.
    Without a fetched list (offline, a server without one) any name goes."""
    from vibesynergy.coach_runner import catalog

    reasoning = merged.get("reasoning")
    reasoning = "" if reasoning is None else str(reasoning)
    model_changed = (provider, model) != (before.get("provider"), before.get("model"))
    if model_changed:
        ids = catalog.listed(rt, provider)
        if ids is not None and model not in ids:
            raise RunnerSettingsError(
                "This model is not in the provider's list. Refresh the list or check the name."
            )
    if reasoning and reasoning not in REASONING_CHOICES:
        raise RunnerSettingsError("Choose one of the listed thinking levels.")
    if not reasoning or not (model_changed or reasoning != before.get("reasoning")):
        return reasoning
    spec = catalog.reasoning(rt, provider, model)
    if spec.get("kind") == "none":
        if model_changed:
            return ""  # the new model has no setting: back to the default
        raise RunnerSettingsError("This model has no thinking level to choose.")
    if reasoning not in (spec.get("values") or []):
        if model_changed and reasoning == before.get("reasoning"):
            return ""  # the level the old model had does not fit the new one
        raise RunnerSettingsError("This model does not take this thinking level.")
    return reasoning


def _checked_choice(rt, before: dict[str, Any], spec: dict[str, Any]) -> dict[str, str]:
    """A task's provider, model and thinking level with ``spec`` on top,
    checked against the provider's list."""
    merged = {**before, **spec}
    if merged.get("provider") not in PROVIDERS:
        raise RunnerSettingsError("Choose one of the listed providers.")
    model = str(merged.get("model") or "").strip()
    if not model or len(model) > 100 or " " in model:
        raise RunnerSettingsError("Give the model's name as the provider writes it.")
    reasoning = _check_model(rt, before, merged["provider"], model, merged)
    return {"provider": merged["provider"], "model": model, "reasoning": reasoning}


def _checked_handler(rt, task: str, mine: dict[str, Any], value: Any) -> dict[str, Any]:
    """A task's handler (#643). The agent choices need an MCP connection with the coach write
    scope, made once; going back to the built-in coach is always allowed. The value is stored
    only when it is not the default, so an untouched install keeps no key."""
    from vibesynergy.coach_runner import handler

    if value not in HANDLERS or task not in handler.CHOOSABLE:
        raise RunnerSettingsError("Choose who handles this task.")
    if value != handler.DEFAULT and value != mine.get("handler") and not handler.mcp_connected(rt):
        raise RunnerSettingsError(handler.NOT_CONNECTED)
    out = {k: v for k, v in mine.items() if k != "handler"}
    if value != handler.DEFAULT:
        out["handler"] = value
    return out


def _checked_timing(mine: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """When the insight of a new activity is written: the choice and, for a fixed time, the
    time. A time kept from an earlier choice stays, so going back to "At a fixed time" shows
    it again."""
    timing = spec.get("timing", mine.get("timing", INSIGHT_DEFAULT_TIMING))
    if timing not in INSIGHT_TIMINGS:
        raise RunnerSettingsError("Choose when the insight is written.")
    out = {**mine, "timing": timing}
    if "time" in spec:
        if not isinstance(spec["time"], str) or not _TIME.match(spec["time"]):
            raise RunnerSettingsError("Give the time as hours and minutes, e.g. 21:45.")
        out["time"] = spec["time"]
    return out


def _key_doc(provider: str) -> str:
    return KEY_DOC if provider == "anthropic" else f"{KEY_DOC}_{provider}"


def api_key(rt, provider: str = "anthropic") -> str | None:
    """The stored key, for the model client only. Never return it to a page."""
    value = (store(rt).get(_key_doc(provider)) or {}).get("key")
    return str(value) if value else None


def audit(rt, action: str, fields: list[str], actor: str) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor=actor,
                action=action,
                detail={"fields": fields},
                target="coach_runner",
                outcome="ok",
            )
        )


def save(rt, changes: dict[str, Any], *, actor: str = "portal") -> RunnerSettings:
    """Save the switch, the cap and/or the schedule. Switching on needs a stored key. Read,
    changed and written under the document's lock (``_locked``)."""
    with _locked(rt):
        return _save(rt, changes, actor=actor)


def _save(rt, changes: dict[str, Any], *, actor: str) -> RunnerSettings:
    unknown = set(changes) - {
        "enabled",
        "monthly_cap_usd",
        "monthly_cap_on",
        "schedule",
        "models",
        "tasks",
        "group_models",
        "fallback",
        *ADDRESSES.values(),
        "advice",
        "contact",
        "caching",
        "full_ai",
    }
    if unknown:
        raise RunnerSettingsError("Unknown setting.")
    doc = dict(_upgraded(rt, store(rt).get(SETTINGS_DOC) or {}))
    # Settings from before a model had to be chosen stay as they are, so they keep running
    # on what they ran on; a new install's document is marked on its first save.
    legacy = _legacy(doc)
    if "enabled" in changes:
        enabled = changes["enabled"]
        if not isinstance(enabled, bool):
            raise RunnerSettingsError("Choose on or off.")
        if enabled and not (
            has_access(rt, doc) or any(changes.get(name) for name in ADDRESSES.values())
        ):
            raise RunnerSettingsError("Add an API key first.")
        doc["enabled"] = enabled
    if "monthly_cap_usd" in changes:
        cap = changes["monthly_cap_usd"]
        if isinstance(cap, bool) or not isinstance(cap, int | float) or not math.isfinite(cap):
            raise RunnerSettingsError("The monthly limit must be an amount in dollars.")
        if not 1 <= cap <= MAX_CAP_USD:
            raise RunnerSettingsError("The monthly limit must be between $1 and $1000.")
        doc["monthly_cap_usd"] = round(float(cap), 2)
    if "monthly_cap_on" in changes:
        if not isinstance(changes["monthly_cap_on"], bool):
            raise RunnerSettingsError("Choose on or off.")
        doc["monthly_cap_on"] = changes["monthly_cap_on"]
    if "models" in changes:
        from vibesynergy.coach_runner import MODEL_KINDS

        value = changes["models"]
        if not isinstance(value, dict) or set(value) - set(MODEL_KINDS):
            raise RunnerSettingsError("Unknown setting.")
        if not all(_model_name(model) for model in value.values()):
            raise RunnerSettingsError("Give the model's name as the provider writes it.")
        doc["models"] = {**_models(doc.get("models"), legacy), **value}
    for provider, name in ADDRESSES.items():
        if name in changes:
            _set_address(rt, doc, provider, str(changes[name] or "").strip())
    if "tasks" in changes:
        value = changes["tasks"]
        if not isinstance(value, dict) or set(value) - set(TASKS):
            raise RunnerSettingsError("Unknown setting.")
        current = _tasks(doc.get("tasks"), _models(doc.get("models"), legacy))
        for task, spec in value.items():
            allowed = {"provider", "model", "reasoning", "handler"} | (
                {"on"} if task in EVENT_TASKS else set()
            )
            if task == "insight":
                allowed |= {"timing", "time"}
            if not isinstance(spec, dict) or set(spec) - allowed:
                raise RunnerSettingsError("Unknown setting.")
            if "on" in spec and not isinstance(spec["on"], bool):
                raise RunnerSettingsError("Choose on or off.")
            own = {k: spec[k] for k in ("provider", "model", "reasoning") if k in spec}
            mine = current[task]
            if "handler" in spec:
                mine = _checked_handler(rt, task, mine, spec["handler"])
            if "timing" in spec or "time" in spec:
                mine = _checked_timing(mine, spec)
            if own:
                mine = {**mine, **_checked_choice(rt, mine, own)}
            current[task] = mine
            if task in EVENT_TASKS:
                current[task]["on"] = spec["on"] if "on" in spec else mine.get("on") is not False
        doc["tasks"] = current
    if "group_models" in changes:
        doc["group_models"] = _checked_group_models(
            changes["group_models"], _group_models(doc.get("group_models"))
        )
    if "fallback" in changes:
        value = changes["fallback"]
        if not isinstance(value, dict) or set(value) - {"provider", "model", "reasoning"}:
            raise RunnerSettingsError("Unknown setting.")
        # Empty switches it off.
        doc["fallback"] = (
            _checked_choice(rt, _fallback(doc.get("fallback")), value) if value else {}
        )
    if "advice" in changes:
        from vibesynergy.coach_runner import triggers

        value = changes["advice"]
        if not isinstance(value, dict) or set(value) - {"limited", "max_runs", "collapse_minutes"}:
            raise RunnerSettingsError("Unknown setting.")
        current_advice = _advice(doc.get("advice"), doc.get("advice_version"))
        limited = value.get("limited", current_advice["limited"])
        if not isinstance(limited, bool):
            raise RunnerSettingsError("Choose on or off.")
        runs = value.get("max_runs", current_advice["max_runs"])
        if isinstance(runs, float) and runs.is_integer():
            runs = int(runs)
        if (
            isinstance(runs, bool)
            or not isinstance(runs, int)
            or not 0 <= runs <= triggers.MAX_RUNS_LIMIT
        ):
            raise RunnerSettingsError("Choose from 0 to 1000 updates a day (0 switches them off).")
        window = value.get("collapse_minutes", current_advice["collapse_minutes"])
        if isinstance(window, float) and window.is_integer():
            window = int(window)
        if (
            isinstance(window, bool)
            or not isinstance(window, int)
            or not triggers.COLLAPSE_MIN <= window <= triggers.COLLAPSE_MAX
        ):
            raise RunnerSettingsError("Choose a wait from 1 to 60 minutes.")
        doc["advice"] = {"limited": limited, "max_runs": runs, "collapse_minutes": window}
        doc["advice_version"] = ADVICE_VERSION  # chosen now: never moved by the upgrade
    if "contact" in changes:
        from vibesynergy.coach_runner import contact

        try:
            doc["contact"] = contact.check(changes["contact"], _contact(doc.get("contact")))
        except ValueError as exc:
            raise RunnerSettingsError(str(exc)) from exc
    if "full_ai" in changes:
        from vibesynergy.coach_runner import full_ai

        # Read after ``enabled``, so both can be switched on in one save.
        runner_on = bool(doc.get("enabled")) and has_access(rt, doc)
        try:
            doc["full_ai"] = full_ai.check(
                rt, changes["full_ai"], full_ai.normalise(doc.get("full_ai")), runner_on=runner_on
            )
        except ValueError as exc:
            raise RunnerSettingsError(str(exc)) from exc
    if "caching" in changes:
        value = changes["caching"]
        if not isinstance(value, dict) or set(value) - set(DEFAULT_CACHING):
            raise RunnerSettingsError("Unknown setting.")
        merged = {**_caching(doc.get("caching")), **value}
        if not isinstance(merged["keep_warm"], bool) or not isinstance(merged["local_hints"], bool):
            raise RunnerSettingsError("Choose on or off.")
        if merged["ttl"] not in CACHE_TTLS:
            raise RunnerSettingsError("Choose automatic, 5 minutes or 1 hour.")
        doc["caching"] = merged
    current_schedule = _schedule(doc.get("schedule"), doc.get("schedule_version"))
    if "schedule" in changes:
        doc["schedule"] = _check_schedule(changes["schedule"], current_schedule)
    elif doc.get("schedule"):
        doc["schedule"] = current_schedule
    doc["schedule_version"] = SCHEDULE_VERSION
    if doc.get("advice"):
        doc["advice"] = {
            k: v
            for k, v in _advice(doc["advice"], doc.get("advice_version")).items()
            if k in ("limited", "max_runs", "collapse_minutes")
        }
    doc["advice_version"] = ADVICE_VERSION
    doc["tasks_version"] = TASKS_VERSION
    if not legacy:
        doc["choice_version"] = CHOICE_VERSION
    doc["updated_at"] = utc_now().isoformat()
    store(rt).set(SETTINGS_DOC, doc)
    audit(rt, "coach_runner.settings", sorted(changes), actor)
    return load(rt)


def key_fits(provider: str, key: str) -> bool:
    """Does the key have this provider's form? Another provider's key does not."""
    prefix = KEY_PREFIXES.get(provider)
    if prefix is None:
        return True
    others = [p for name, p in KEY_PREFIXES.items() if name != provider and len(p) > len(prefix)]
    return key.startswith(prefix) and not any(key.startswith(p) for p in others)


def set_api_key(
    rt, key: str, *, provider: str = "anthropic", actor: str = "portal"
) -> RunnerSettings:
    if provider not in PROVIDERS:
        raise RunnerSettingsError("Choose one of the listed providers.")
    text = (key or "").strip()
    if not key_fits(provider, text):
        raise RunnerSettingsError(KEY_ERRORS[provider])
    if len(text) < 8 or len(text) > 512 or " " in text:
        raise RunnerSettingsError("This does not look like an API key.")
    store(rt).set(_key_doc(provider), {"key": text, "set_at": utc_now().isoformat()})
    audit(rt, "coach_runner.api_key", [f"api_key:{provider}"], actor)
    return load(rt)


def clear_api_key(rt, *, provider: str = "anthropic", actor: str = "portal") -> RunnerSettings:
    """Remove a key; the runner switches off when no provider is left."""
    store(rt).delete(_key_doc(provider))
    switch_off_without_access(rt)
    audit(rt, "coach_runner.api_key.clear", [f"api_key:{provider}"], actor)
    return load(rt)


def switch_off_without_access(rt) -> None:
    """After a key or a link is removed: switch the runner off when nothing is left."""
    with _locked(rt):
        doc = dict(store(rt).get(SETTINGS_DOC) or {})
        if doc.get("enabled") and not has_access(rt, doc):
            doc["enabled"] = False
            store(rt).set(SETTINGS_DOC, doc)


def state(rt) -> dict[str, Any]:
    return dict(store(rt).get(STATE_DOC) or {})


def save_state(rt, value: dict[str, Any]) -> None:
    store(rt).set(STATE_DOC, value)
