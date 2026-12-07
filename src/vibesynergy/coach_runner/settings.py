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

import math
import re
from dataclasses import dataclass, field
from typing import Any

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log

STORE = "coach_runner"
SETTINGS_DOC = "settings"
KEY_DOC = "api_key"
# AI providers, in the order and with the names of the owner's AI list (shared standard 1j,
# 07-12-2026): Anthropic (Claude), OpenAI, Google (Gemini), xAI (Grok), OpenRouter and a
# local server. Anthropic speaks its Messages API; the others the OpenAI format (Google
# through its OpenAI-compatible endpoint). A key per provider, in this store; the local
# server needs its address and maybe no key. OpenAI (device code) and OpenRouter (OAuth with
# PKCE, which hands out a key) can also be linked by signing in (``signin``, #399); a linked
# account wins over the key. Anthropic signs in only where an installer has its approval;
# Google and xAI are key only.
PROVIDERS = ("anthropic", "openai", "google", "xai", "openrouter", "local")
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
    "catch_up",
)
# Tasks started by an event, not a clock: their switch is "on" in the task; the
# reports keep theirs in the schedule. The chat (#382) is switched the same way.
EVENT_TASKS = ("test", "injury", "checkin", "insight", "replan", "chat", "catch_up")
STATE_DOC = "state"

DEFAULT_CAP_USD = 95.0
DEFAULT_MAX_TURNS = 40
DEFAULT_MAX_OUTPUT_TOKENS = 60_000  # per run, all turns together
RESPONSE_MAX_TOKENS = 16_000  # per model response
# One chat turn (#382): at most this many model calls (each may call tools), this many
# output tokens over them, and the newest messages sent in full (older ones live in the
# rolling summary). It also reads at most this many input tokens over its calls (cached ones
# included) and gets each tool result cut at this many characters.
# ``[coach_runner] chat_max_rounds``, ``chat_max_output_tokens``, ``chat_history_messages``,
# ``chat_max_input_tokens`` and ``chat_tool_result_chars`` in config.toml change them.
DEFAULT_CHAT_MAX_ROUNDS = 8
DEFAULT_CHAT_MAX_OUTPUT_TOKENS = 12_000
DEFAULT_CHAT_HISTORY = 12
DEFAULT_CHAT_MAX_INPUT_TOKENS = 400_000
DEFAULT_CHAT_TOOL_RESULT_CHARS = 20_000
# A turn while a function is active in the chat (#382 step 3b, "make my plan"): building a
# plan is heavy work (open a concept, write weeks and sessions, check, rework), so it gets
# its own, higher ceilings. ``[coach_runner] chat_function_max_rounds``,
# ``chat_function_max_output_tokens`` and ``chat_function_max_input_tokens`` change them;
# the monthly limit holds as for every turn.
DEFAULT_CHAT_FUNCTION_MAX_ROUNDS = 24
DEFAULT_CHAT_FUNCTION_MAX_OUTPUT_TOKENS = 48_000
DEFAULT_CHAT_FUNCTION_MAX_INPUT_TOKENS = 1_500_000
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
}
REASONING_CHOICES = ("off", *EFFORTS)
# Three model levels (#382 step 3c): each a provider, a model and a reasoning level. Every
# task points to a level instead of carrying its own model: light for short routine work,
# medium for the daily advice, the reviews and the chat, heavy for building or revising a
# plan. A task may keep its own choice instead (``OWN``), as every task had before levels;
# the chat picks its level per turn itself (``coach_runner.chat``).
MEDIUM = "medium"
LEVELS = ("light", MEDIUM, "heavy")
OWN = "own"
TASK_LEVELS = {
    "insight": "light",
    "checkin": "light",
    "catch_up": "light",
    "replan": "heavy",
    "block": "heavy",
}  # every other task: medium
LEVEL_REASONING = {"light": "low", "medium": "medium", "heavy": "high"}
# Settings saved before the levels have none: each level starts from the model of the task
# that fits it best, and a task whose model and reasoning match its level's points to it;
# any other keeps its own choice, so nothing chosen is lost.
LEVEL_SEEDS = {"light": "insight", "medium": "chat", "heavy": "replan"}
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
    max_output_tokens: int
    effort: str
    api_key_set: bool
    schedule: dict[str, dict[str, Any]]
    models: dict[str, str]
    tasks: dict[str, dict[str, Any]]
    keys: dict[str, bool]
    local_url: str | None
    # The advice during the day (#90, #169): {"limited": the tick box, "max_runs": automatic
    # updates per day, 0 = off, "collapse_minutes"}.
    advice: dict[str, Any] = field(default_factory=dict)
    # When an AI coach may reach the athlete (#119): {"on", "start", "end"}, local time.
    contact: dict[str, Any] = field(default_factory=dict)
    # Prompt caching (#260): {"keep_warm", "ttl", "local_hints"}.
    caching: dict[str, Any] = field(default_factory=dict)
    # Whether config.toml sets ``effort``: then it is every task's default level (#291).
    effort_set: bool = False
    # One chat turn's ceilings (#382).
    chat_max_rounds: int = DEFAULT_CHAT_MAX_ROUNDS
    chat_max_output_tokens: int = DEFAULT_CHAT_MAX_OUTPUT_TOKENS
    chat_history: int = DEFAULT_CHAT_HISTORY
    chat_max_input_tokens: int = DEFAULT_CHAT_MAX_INPUT_TOKENS
    chat_tool_result_chars: int = DEFAULT_CHAT_TOOL_RESULT_CHARS
    # A turn while a function is active (#382 step 3b).
    chat_function_max_rounds: int = DEFAULT_CHAT_FUNCTION_MAX_ROUNDS
    chat_function_max_output_tokens: int = DEFAULT_CHAT_FUNCTION_MAX_OUTPUT_TOKENS
    chat_function_max_input_tokens: int = DEFAULT_CHAT_FUNCTION_MAX_INPUT_TOKENS
    # The three model levels (#382 step 3c): {level: {"provider", "model", "reasoning"}}.
    levels: dict[str, dict[str, str]] = field(default_factory=dict)

    # Providers the athlete signed in to (#399): {"openai": True, ...}.
    linked: dict[str, bool] = field(default_factory=dict)

    def usable(self, provider: str) -> bool:
        if provider == "local":
            return bool(self.local_url)
        return bool(self.keys.get(provider) or self.linked.get(provider))


def store(rt) -> SecretStore:
    return SecretStore(rt.settings.secrets_dir, STORE)


def _number(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) and number > 0 else default


def load(rt) -> RunnerSettings:
    cfg = rt.settings.coach_runner or {}
    saved = store(rt).get(SETTINGS_DOC) or {}
    effort = str(cfg.get("effort") or DEFAULT_EFFORT)
    set_effort = _set_effort(rt)
    linked = _linked(rt)
    return RunnerSettings(
        linked=linked,
        enabled=bool(saved.get("enabled", False)),
        monthly_cap_usd=_number(
            saved.get("monthly_cap_usd"), _number(cfg.get("monthly_cap_usd"), DEFAULT_CAP_USD)
        ),
        max_turns=int(_number(cfg.get("max_turns"), DEFAULT_MAX_TURNS)),
        max_output_tokens=int(_number(cfg.get("max_output_tokens"), DEFAULT_MAX_OUTPUT_TOKENS)),
        effort=effort if effort in EFFORTS else DEFAULT_EFFORT,
        api_key_set=any(api_key(rt, p) for p in PROVIDERS)
        or bool(saved.get("local_url"))
        or any(linked.values()),
        schedule=_schedule(saved.get("schedule"), saved.get("schedule_version")),
        models=(models := _models(saved.get("models"), legacy := _legacy(saved))),
        levels=(
            levels := _levels(saved.get("levels"), saved.get("tasks"), models, set_effort, legacy)
        ),
        tasks=_tasks(saved.get("tasks"), models, levels, set_effort, legacy),
        keys={p: bool(api_key(rt, p)) for p in PROVIDERS},
        local_url=saved.get("local_url") or None,
        advice=_advice(saved.get("advice")),
        contact=_contact(saved.get("contact")),
        caching=_caching(saved.get("caching")),
        effort_set=effort in EFFORTS and bool(cfg.get("effort")),
        chat_max_rounds=int(_number(cfg.get("chat_max_rounds"), DEFAULT_CHAT_MAX_ROUNDS)),
        chat_max_output_tokens=int(
            _number(cfg.get("chat_max_output_tokens"), DEFAULT_CHAT_MAX_OUTPUT_TOKENS)
        ),
        chat_history=int(_number(cfg.get("chat_history_messages"), DEFAULT_CHAT_HISTORY)),
        chat_max_input_tokens=int(
            _number(cfg.get("chat_max_input_tokens"), DEFAULT_CHAT_MAX_INPUT_TOKENS)
        ),
        chat_tool_result_chars=int(
            _number(cfg.get("chat_tool_result_chars"), DEFAULT_CHAT_TOOL_RESULT_CHARS)
        ),
        chat_function_max_rounds=int(
            _number(cfg.get("chat_function_max_rounds"), DEFAULT_CHAT_FUNCTION_MAX_ROUNDS)
        ),
        chat_function_max_output_tokens=int(
            _number(
                cfg.get("chat_function_max_output_tokens"),
                DEFAULT_CHAT_FUNCTION_MAX_OUTPUT_TOKENS,
            )
        ),
        chat_function_max_input_tokens=int(
            _number(
                cfg.get("chat_function_max_input_tokens"), DEFAULT_CHAT_FUNCTION_MAX_INPUT_TOKENS
            )
        ),
    )


def _set_effort(rt) -> str | None:
    """config.toml's ``effort`` when it sets a valid one: then every default level."""
    effort = (rt.settings.coach_runner or {}).get("effort")
    return str(effort) if effort in EFFORTS else None


def _linked(rt) -> dict[str, bool]:
    from vibesynergy.coach_runner import signin

    return {p: signin.linked(rt, p) for p in signin.PROVIDERS}


def has_access(rt, doc: dict[str, Any] | None = None) -> bool:
    """A key, a linked account or a local server: something the runner can call."""
    doc = doc if doc is not None else (store(rt).get(SETTINGS_DOC) or {})
    return (
        any(api_key(rt, p) for p in PROVIDERS)
        or bool(doc.get("local_url"))
        or any(_linked(rt).values())
    )


def default_reasoning(cfg: RunnerSettings, task: str) -> str:
    """The task's reasoning level when none is chosen (#291): its model level's default, or
    for a task with its own choice the task's own default."""
    if cfg.effort_set:
        return cfg.effort
    level = (cfg.tasks.get(task) or {}).get("level")
    if level in LEVELS:
        return LEVEL_REASONING[level]
    return DEFAULT_REASONING.get(task, DEFAULT_EFFORT)


def level_reasoning(cfg: RunnerSettings, level: str) -> str:
    """A model level's reasoning level when none is chosen."""
    return cfg.effort if cfg.effort_set else LEVEL_REASONING[level]


def level_choice(cfg: RunnerSettings, level: str) -> dict[str, str]:
    """A model level's provider, model and reasoning level (its chosen one or default). The
    model is "" while none is chosen (``chosen``)."""
    spec = cfg.levels.get(level) or _default_level(level, cfg.models)
    return {
        "level": level,
        "provider": spec["provider"],
        "model": spec["model"],
        "reasoning": spec.get("reasoning") or level_reasoning(cfg, level),
    }


def choice(cfg: RunnerSettings, task: str) -> dict[str, str]:
    """What a task runs on: its level's provider, model and reasoning, or its own choice
    (``level`` ``own``)."""
    spec = cfg.tasks.get(task) or {}
    level = spec.get("level") or TASK_LEVELS.get(task, MEDIUM)
    if level in LEVELS:
        return level_choice(cfg, level)
    return {
        "level": OWN,
        "provider": spec.get("provider") or "",
        "model": spec.get("model") or "",
        "reasoning": spec.get("reasoning") or default_reasoning(cfg, task),
    }


def chosen(pick: dict[str, str]) -> bool:
    """Whether a choice (``choice``, ``level_choice``) names a provider and a model; a new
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


def _advice(saved: Any) -> dict[str, Any]:
    from vibesynergy.coach_runner import triggers

    saved = saved if isinstance(saved, dict) else {}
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


def _default_level(level: str, models: dict[str, str]) -> dict[str, str]:
    """A level nothing was saved for: the model of its kind (``_models``), or nothing."""
    model = models["insight" if level == "light" else "coach"]
    return {"provider": LEGACY_PROVIDER if model else "", "model": model, "reasoning": ""}


def _own(mine: dict[str, Any], default: str) -> dict[str, str]:
    """A task's own provider, model and reasoning level as saved. ``default`` is the model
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


def _old_reasoning(task: str, effort: str | None) -> str:
    """The reasoning level a task without its own choice ran on before the levels: config's
    ``effort`` when set, else the task's default (#291)."""
    return effort or DEFAULT_REASONING.get(task, DEFAULT_EFFORT)


def _levels(
    saved: Any,
    tasks: Any,
    models: dict[str, str],
    effort: str | None = None,
    legacy: bool = True,
) -> dict[str, dict[str, str]]:
    """The three model levels. Saved ones as saved (a level saved as "standard" before it
    was renamed is medium); before any was saved, each starts from what the task that fits
    it best (``LEVEL_SEEDS``) ran on, its reasoning included, so that task keeps running on
    exactly that. In a new install (``legacy`` false) a level starts with nothing chosen."""
    saved = saved if isinstance(saved, dict) else {}
    if "standard" in saved and MEDIUM not in saved:
        saved = {**saved, MEDIUM: saved["standard"]}
    tasks = tasks if isinstance(tasks, dict) else {}
    out = {}
    for level in LEVELS:
        mine = saved.get(level)
        if isinstance(mine, dict):
            out[level] = _own(mine, _default_level(level, models)["model"])
            continue
        if saved or not legacy:
            out[level] = _default_level(level, models)
            continue
        seed_task = LEVEL_SEEDS[level]
        seed = tasks.get(seed_task) if isinstance(tasks.get(seed_task), dict) else {}
        found = _own(seed, models["insight" if seed_task == "insight" else "coach"])
        ran_on = found["reasoning"] or _old_reasoning(seed_task, effort)
        # "" when that is the level's own default: the level then follows config's effort.
        default = effort or LEVEL_REASONING[level]
        out[level] = {**found, "reasoning": "" if ran_on == default else ran_on}
    return out


def _migrated_level(
    task: str, own: dict[str, str], levels: dict[str, dict[str, str]], effort: str | None
) -> str:
    """The level of a task saved before the levels (or never saved): its level only when
    that runs on exactly the provider, model and reasoning level the task ran on before,
    old defaults included; else its own choice, so an upgrade changes nothing that runs."""
    level = TASK_LEVELS.get(task, MEDIUM)
    spec = levels[level]
    before = (own["provider"], own["model"], own["reasoning"] or _old_reasoning(task, effort))
    after = (
        spec["provider"],
        spec["model"],
        spec.get("reasoning") or effort or LEVEL_REASONING[level],
    )
    return level if before == after else OWN


def _tasks(
    saved: Any,
    models: dict[str, str],
    levels: dict[str, dict[str, str]] | None = None,
    effort: str | None = None,
    legacy: bool = True,
) -> dict[str, dict[str, Any]]:
    """Per task its model level (#382 step 3c) and its own provider, model and reasoning
    level (used when ``level`` is ``own``; its "" is the task's old default). Settings saved
    before #291 have no reasoning level and load with the default; a task saved before the
    levels, or never saved, gets one (``_migrated_level``). ``effort`` is config.toml's
    ``effort`` when it sets one. In a new install (``legacy`` false) a task without a saved
    level points to its own level (``TASK_LEVELS``)."""
    saved = saved if isinstance(saved, dict) else {}
    levels = levels or _levels(None, saved, models, effort, legacy)
    out = {}
    for task in TASKS:
        mine = saved.get(task) if isinstance(saved.get(task), dict) else {}
        default = models["insight" if task == "insight" else "coach"]
        own = _own(mine, default)
        level = mine.get("level")
        if level == "standard":  # its name before it was renamed
            level = MEDIUM
        if level not in (*LEVELS, OWN):
            level = (
                _migrated_level(task, own, levels, effort)
                if legacy
                else TASK_LEVELS.get(task, MEDIUM)
            )
        out[task] = {"level": level, **own}
        if task in EVENT_TASKS:
            out[task]["on"] = mine.get("on") is not False
    return out


def _model_name(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 100 and " " not in value


def _models(saved: Any, legacy: bool = True) -> dict[str, str]:
    """The model per kind of run, as saved before the per-task choice (coach, insight):
    the one saved, else ``LEGACY_MODEL`` for settings from before the choice was needed,
    else nothing ("")."""
    from vibesynergy.coach_runner import MODEL_KINDS

    saved = saved if isinstance(saved, dict) else {}
    fallback = LEGACY_MODEL if legacy else ""
    return {kind: saved[kind] if _model_name(saved.get(kind)) else fallback for kind in MODEL_KINDS}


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
    """A provider, model and reasoning level (of a level or a task) with ``spec`` on top,
    checked against the provider's list."""
    merged = {**before, **spec}
    if merged.get("provider") not in PROVIDERS:
        raise RunnerSettingsError("Choose one of the listed providers.")
    model = str(merged.get("model") or "").strip()
    if not model or len(model) > 100 or " " in model:
        raise RunnerSettingsError("Give the model's name as the provider writes it.")
    reasoning = _check_model(rt, before, merged["provider"], model, merged)
    return {"provider": merged["provider"], "model": model, "reasoning": reasoning}


def _key_doc(provider: str) -> str:
    return KEY_DOC if provider == "anthropic" else f"{KEY_DOC}_{provider}"


def api_key(rt, provider: str = "anthropic") -> str | None:
    """The stored key, for the model client only. Never return it to a page."""
    value = (store(rt).get(_key_doc(provider)) or {}).get("key")
    return str(value) if value else None


def _audit(rt, action: str, fields: list[str], actor: str) -> None:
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
    """Save the switch, the cap and/or the schedule. Switching on needs a stored key."""
    unknown = set(changes) - {
        "enabled",
        "monthly_cap_usd",
        "schedule",
        "models",
        "tasks",
        "local_url",
        "advice",
        "contact",
        "caching",
        "levels",
    }
    if unknown:
        raise RunnerSettingsError("Unknown setting.")
    doc = dict(store(rt).get(SETTINGS_DOC) or {})
    # Settings from before a model had to be chosen stay as they are, so they keep running
    # on what they ran on; a new install's document is marked on its first save.
    legacy = _legacy(doc)
    if not isinstance(doc.get("levels"), dict) and {"levels", "tasks"} & set(changes):
        # The levels and each task's level are kept as they load now, so a change of a
        # level cannot move a task that kept its own.
        models = _models(doc.get("models"), legacy)
        effort = _set_effort(rt)
        doc["levels"] = _levels(None, doc.get("tasks"), models, effort, legacy)
        doc["tasks"] = _tasks(doc.get("tasks"), models, doc["levels"], effort, legacy)
    if "enabled" in changes:
        enabled = changes["enabled"]
        if not isinstance(enabled, bool):
            raise RunnerSettingsError("Choose on or off.")
        if enabled and not (has_access(rt, doc) or changes.get("local_url")):
            raise RunnerSettingsError("Add an API key first.")
        doc["enabled"] = enabled
    if "monthly_cap_usd" in changes:
        cap = changes["monthly_cap_usd"]
        if isinstance(cap, bool) or not isinstance(cap, int | float) or not math.isfinite(cap):
            raise RunnerSettingsError("The monthly limit must be an amount in dollars.")
        if not 1 <= cap <= MAX_CAP_USD:
            raise RunnerSettingsError("The monthly limit must be between $1 and $1000.")
        doc["monthly_cap_usd"] = round(float(cap), 2)
    if "models" in changes:
        from vibesynergy.coach_runner import MODEL_KINDS

        value = changes["models"]
        if not isinstance(value, dict) or set(value) - set(MODEL_KINDS):
            raise RunnerSettingsError("Unknown setting.")
        if not all(_model_name(model) for model in value.values()):
            raise RunnerSettingsError("Give the model's name as the provider writes it.")
        doc["models"] = {**_models(doc.get("models"), legacy), **value}
    if "local_url" in changes:
        url = str(changes["local_url"] or "").strip()
        if url and not re.match(r"^https?://[^\s]+$", url):
            raise RunnerSettingsError(
                "Give the local server's address, e.g. http://localhost:11434/v1."
            )
        doc["local_url"] = url or None
    if "levels" in changes:
        value = changes["levels"]
        if not isinstance(value, dict) or set(value) - set(LEVELS):
            raise RunnerSettingsError("Unknown setting.")
        current_levels = _levels(
            doc.get("levels"),
            doc.get("tasks"),
            _models(doc.get("models"), legacy),
            _set_effort(rt),
            legacy,
        )
        for level, spec in value.items():
            if not isinstance(spec, dict) or set(spec) - {"provider", "model", "reasoning"}:
                raise RunnerSettingsError("Unknown setting.")
            current_levels[level] = _checked_choice(rt, current_levels[level], spec)
        doc["levels"] = current_levels
    if "tasks" in changes:
        value = changes["tasks"]
        if not isinstance(value, dict) or set(value) - set(TASKS):
            raise RunnerSettingsError("Unknown setting.")
        models = _models(doc.get("models"), legacy)
        effort = _set_effort(rt)
        current = _tasks(
            doc.get("tasks"),
            models,
            _levels(doc.get("levels"), None, models, effort, legacy),
            effort,
            legacy,
        )
        for task, spec in value.items():
            allowed = {"level", "provider", "model", "reasoning"} | (
                {"on"} if task in EVENT_TASKS else set()
            )
            if not isinstance(spec, dict) or set(spec) - allowed:
                raise RunnerSettingsError("Unknown setting.")
            if "on" in spec and not isinstance(spec["on"], bool):
                raise RunnerSettingsError("Choose on or off.")
            level = spec.get("level")
            if level is None and {"provider", "model", "reasoning"} & set(spec):
                level = OWN  # a model chosen for the task itself (as before the levels)
            if level is not None and level not in (*LEVELS, OWN):
                raise RunnerSettingsError("Choose light, medium, heavy or an own model.")
            own = {k: spec[k] for k in ("provider", "model", "reasoning") if k in spec}
            mine = current[task]
            if own:
                mine = {**mine, **_checked_choice(rt, mine, own)}
            current[task] = {**mine, "level": level or mine["level"]}
            if task in EVENT_TASKS:
                current[task]["on"] = (
                    spec["on"] if "on" in spec else current[task].get("on") is not False
                )
        doc["tasks"] = current
    if "advice" in changes:
        from vibesynergy.coach_runner import triggers

        value = changes["advice"]
        if not isinstance(value, dict) or set(value) - {"limited", "max_runs", "collapse_minutes"}:
            raise RunnerSettingsError("Unknown setting.")
        current_advice = _advice(doc.get("advice"))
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
    if "contact" in changes:
        from vibesynergy.coach_runner import contact

        try:
            doc["contact"] = contact.check(changes["contact"], _contact(doc.get("contact")))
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
    if not legacy:
        doc["choice_version"] = CHOICE_VERSION
    doc["updated_at"] = utc_now().isoformat()
    store(rt).set(SETTINGS_DOC, doc)
    _audit(rt, "coach_runner.settings", sorted(changes), actor)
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
    _audit(rt, "coach_runner.api_key", [f"api_key:{provider}"], actor)
    return load(rt)


def clear_api_key(rt, *, provider: str = "anthropic", actor: str = "portal") -> RunnerSettings:
    """Remove a key; the runner switches off when no provider is left."""
    store(rt).delete(_key_doc(provider))
    switch_off_without_access(rt)
    _audit(rt, "coach_runner.api_key.clear", [f"api_key:{provider}"], actor)
    return load(rt)


def switch_off_without_access(rt) -> None:
    """After a key or a link is removed: switch the runner off when nothing is left."""
    doc = dict(store(rt).get(SETTINGS_DOC) or {})
    if doc.get("enabled") and not has_access(rt, doc):
        doc["enabled"] = False
        store(rt).set(SETTINGS_DOC, doc)


def state(rt) -> dict[str, Any]:
    return dict(store(rt).get(STATE_DOC) or {})


def save_state(rt, value: dict[str, Any]) -> None:
    store(rt).set(STATE_DOC, value)
