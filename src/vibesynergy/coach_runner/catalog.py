"""The models each AI provider offers, and the reasoning each model takes (#295, #291).

Coach → Settings picks a task's model from the provider's own list, fetched with the
athlete's key from the provider's model-list endpoint (Anthropic ``GET /v1/models``, the
OpenAI format ``GET {base}/models`` for OpenAI, xAI and a local server). The list is kept in
the runner's store for ``TTL`` and fetched again on the page's refresh button; when a fetch
fails the last list stays, with the error and when it happened. Before the first fetch the
page offers the list it offered before (``FALLBACK``); free typing always works, for servers
without a list.

Reasoning: Anthropic's list says per model which thinking settings and effort levels it
takes (``capabilities``). The OpenAI format lists only ids, so ``REASONING_HINTS`` is the one
small mapping: which model ids take ``reasoning_effort`` and which levels (docs/COACH_RUNNER.md).
A model without either has no reasoning setting, and the page hides it.

The key is only sent to its own provider; it is never stored here, logged or put in an error.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from vibesynergy.core.timeutil import utc_now

log = logging.getLogger(__name__)

CACHE_DOC = "model_lists"
TTL = timedelta(hours=12)
TIMEOUT = 15.0
# Every reasoning value, in order from least to most. "off" only where a model can think
# or not (a thinking budget); a level model always thinks, at the level asked.
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
LEVELS = ("off", *EFFORT_LEVELS)
# A thinking budget per level, for models that take a budget instead of a level (tokens;
# 1024 is the API's minimum).
BUDGETS = {"low": 1024, "medium": 4000, "high": 8000}
# The list the settings offered before the lists were fetched: shown until the first fetch
# succeeds, marked as such, and never used to refuse a model.
FALLBACK: dict[str, tuple[str, ...]] = {
    "anthropic": (
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-sonnet-5",
        "claude-haiku-5-5",
        "claude-haiku-4-5-20251001",
    ),
    "openai": ("gpt-5", "gpt-5-mini"),
    "xai": ("grok-4",),
    "local": ("llama3.1", "qwen2.5"),
}
# Where a provider's list does not say which reasoning a model takes (the OpenAI format
# lists only ids), or a model is not in the fetched list: (provider, pattern on the model id,
# kind, values). First match wins; no match is no reasoning setting. The Claude lines are the
# rule the runner used before the lists (#96).
REASONING_HINTS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("anthropic", r"^claude-haiku-4-5", "budget", ("off", *BUDGETS)),
    ("anthropic", r"^claude", "effort", EFFORT_LEVELS),
    ("openai", r"^(o\d|gpt-[5-9])(?!.*-chat)", "effort", ("low", "medium", "high")),
    ("xai", r"^grok-3-mini", "effort", ("low", "high")),
)
# Models in an OpenAI-format list that cannot hold a conversation (embeddings, speech,
# images): left out of the picker.
NOT_CHAT = re.compile(
    r"embed|tts|whisper|dall-e|moderation|transcribe|audio|realtime|image|imagine|video|search",
    re.IGNORECASE,
)
NONE: dict[str, Any] = {"kind": "none", "values": []}


class CatalogError(Exception):
    """A list could not be fetched; the message is plain English and never holds the key."""


# --- what a model takes ------------------------------------------------------------------


def anthropic_reasoning(capabilities: Any) -> dict[str, Any]:
    """The reasoning a Claude model takes, from its ``capabilities`` in the model list:
    effort levels (with adaptive thinking), a thinking budget, or nothing."""
    caps = capabilities if isinstance(capabilities, dict) else {}

    def supported(node: Any) -> bool:
        return isinstance(node, dict) and node.get("supported") is True

    thinking = caps.get("thinking") if isinstance(caps.get("thinking"), dict) else {}
    types = thinking.get("types") if isinstance(thinking.get("types"), dict) else {}
    adaptive = supported(types.get("adaptive"))
    effort = caps.get("effort") if isinstance(caps.get("effort"), dict) else {}
    if supported(effort):
        values = [level for level in EFFORT_LEVELS if supported(effort.get(level))]
        if values:
            return {"kind": "effort", "values": values, "adaptive": adaptive}
    if supported(thinking) and supported(types.get("enabled")):
        return {"kind": "budget", "values": ["off", *BUDGETS]}
    return dict(NONE)


def hinted(provider: str, model: str) -> dict[str, Any]:
    """The reasoning a model takes when its list does not say (``REASONING_HINTS``)."""
    for name, pattern, kind, values in REASONING_HINTS:
        if name == provider and re.search(pattern, model):
            spec: dict[str, Any] = {"kind": kind, "values": list(values)}
            if provider == "anthropic" and kind == "effort":
                spec["adaptive"] = True
            return spec
    return dict(NONE)


def resolve(spec: dict[str, Any], chosen: str | None) -> str | None:
    """The value a run sends: the chosen one when the model takes it; otherwise the nearest
    lower one it takes (the lowest when none is lower); None when it has no setting."""
    values = list(spec.get("values") or [])
    if spec.get("kind") == "none" or not values:
        return None
    if chosen in values:
        return chosen
    rank = LEVELS.index(chosen) if chosen in LEVELS else LEVELS.index("high")
    lower = [v for v in values if LEVELS.index(v) <= rank]
    return lower[-1] if lower else values[0]


# --- fetching ----------------------------------------------------------------------------


def _iso_from_unix(value: Any) -> str:
    try:
        return datetime.fromtimestamp(int(value), UTC).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _anthropic(key: str) -> list[dict[str, Any]]:
    import anthropic

    client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=TIMEOUT)
    try:
        found = [m.to_dict(mode="json") for m in client.models.list(limit=1000)]
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
        raise CatalogError(f"the API key was refused ({exc.status_code})") from exc
    except anthropic.APIStatusError as exc:
        raise CatalogError(f"the provider answered with an error ({exc.status_code})") from exc
    except anthropic.APIConnectionError as exc:
        raise CatalogError("could not reach the provider") from exc
    return [
        {
            "id": str(m["id"]),
            "name": str(m.get("display_name") or ""),
            "created": str(m.get("created_at") or ""),
            "reasoning": anthropic_reasoning(m.get("capabilities")),
            # The most a response of it may write, where the list says (#382 step 3c).
            **({"max_output": int(m["max_tokens"])} if _count(m.get("max_tokens")) else {}),
            # The size of its context window, where the list says.
            **(
                {"context": int(m["max_input_tokens"])} if _count(m.get("max_input_tokens")) else {}
            ),
        }
        for m in found
        if m.get("id")
    ]


def _openai_format(provider: str, base_url: str, key: str | None) -> list[dict[str, Any]]:
    import requests

    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        response = requests.get(base_url.rstrip("/") + "/models", headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise CatalogError("could not reach the provider") from exc
    status = response.status_code
    if status in (401, 403):
        raise CatalogError(f"the API key was refused ({status})")
    if status == 404:
        raise CatalogError("this server has no model list (404)")
    if status >= 400:
        raise CatalogError(f"the provider answered with an error ({status})")
    try:
        rows = response.json().get("data")
    except (ValueError, AttributeError) as exc:
        raise CatalogError("the model list could not be read") from exc
    if not isinstance(rows, list):
        raise CatalogError("the model list could not be read")
    out = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id") or NOT_CHAT.search(str(row["id"])):
            continue
        model = str(row["id"])
        out.append(
            {
                "id": model,
                "name": str(row.get("display_name") or row.get("name") or ""),
                "created": _iso_from_unix(row.get("created")),
                "reasoning": hinted(provider, model),
            }
        )
    return out


def fetch_models(provider: str, key: str | None, base_url: str | None) -> list[dict[str, Any]]:
    """One call to the provider's model list. Tests replace this; CI never reaches a provider."""
    if provider == "anthropic":
        if not key:
            raise CatalogError("no API key")
        return _anthropic(key)
    if not base_url:
        raise CatalogError("no address for the server")
    if provider != "local" and not key:
        raise CatalogError("no API key")
    return _openai_format(provider, base_url, key)


def _account_list(provider: str, rows: Any) -> list[dict[str, Any]]:
    """A signed-in ChatGPT account's list: ``models`` with ``slug``, ``display_name`` and
    ``visibility``; only those meant for a picker (``visibility`` "list")."""
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("visibility", "list") != "list":
            continue
        model = str(row.get("slug") or row.get("id") or "")
        if not model or NOT_CHAT.search(model):
            continue
        out.append(
            {
                "id": model,
                "name": str(row.get("display_name") or ""),
                "created": _iso_from_unix(row.get("created")),
                "reasoning": hinted(provider, model),
            }
        )
    return out


def fetch_signed_in_models(
    provider: str,
    token: str,
    base_url: str | None,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The model list of a signed-in account (#399). Tests replace this."""
    if provider == "anthropic":
        import anthropic

        client = anthropic.Anthropic(
            api_key=None, auth_token=token, base_url=base_url, max_retries=1, timeout=TIMEOUT
        )
        try:
            found = [m.to_dict(mode="json") for m in client.models.list(limit=1000)]
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise CatalogError(f"the sign-in was refused ({exc.status_code})") from exc
        except anthropic.APIStatusError as exc:
            raise CatalogError(f"the provider answered with an error ({exc.status_code})") from exc
        except anthropic.APIConnectionError as exc:
            raise CatalogError("could not reach the provider") from exc
        return [
            {
                "id": str(m["id"]),
                "name": str(m.get("display_name") or ""),
                "created": str(m.get("created_at") or ""),
                "reasoning": anthropic_reasoning(m.get("capabilities")),
            }
            for m in found
            if m.get("id")
        ]
    import requests

    url = (base_url or "").rstrip("/") + "/models"
    try:
        response = requests.get(
            url,
            headers={**(headers or {}), "Authorization": f"Bearer {token}"},
            params=params,
            timeout=TIMEOUT,
            allow_redirects=False,  # the token goes to this address only
        )
    except requests.RequestException as exc:
        raise CatalogError("could not reach the provider") from exc
    if response.status_code in (401, 403):
        raise CatalogError(f"the sign-in was refused ({response.status_code})")
    if response.status_code >= 400:
        raise CatalogError(f"the provider answered with an error ({response.status_code})")
    try:
        body = response.json()
    except ValueError as exc:
        raise CatalogError("the model list could not be read") from exc
    if not isinstance(body, dict):
        raise CatalogError("the model list could not be read")
    if isinstance(body.get("models"), list):
        return _account_list(provider, body["models"])
    rows = body.get("data")
    if not isinstance(rows, list):
        raise CatalogError("the model list could not be read")
    return _account_list(provider, rows)


def _newest_first(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique = {m["id"]: m for m in models}
    by_id = sorted(unique.values(), key=lambda m: m["id"])
    return sorted(by_id, key=lambda m: m.get("created") or "", reverse=True)


def _store(rt):
    from vibesynergy.coach_runner import settings as runner_settings

    return runner_settings.store(rt)


def _saved(rt) -> dict[str, Any]:
    doc = _store(rt).get(CACHE_DOC)
    return dict(doc) if isinstance(doc, dict) else {}


def refresh(rt, provider: str) -> dict[str, Any]:
    """Fetch the provider's list now and keep it; on failure keep the last list and note the
    error. Returns the provider's view (``view``)."""
    from vibesynergy.coach_runner import settings as runner_settings

    if provider not in runner_settings.PROVIDERS:
        raise runner_settings.RunnerSettingsError("Choose one of the listed providers.")
    doc = _saved(rt)
    entry = dict(doc.get(provider) or {})
    now = utc_now().isoformat()
    base_url = (
        runner_settings.load(rt).local_url
        if provider == "local"
        else runner_settings.PROVIDER_URLS.get(provider)
    )
    from vibesynergy.coach_runner import signin

    try:
        if signin.linked(rt, provider):
            # The signed-in account's own list (#399), with its token; it wins over the key.
            found = signin.config(rt, provider)
            models = fetch_signed_in_models(
                provider,
                signin.access_token(rt, provider),
                found.get("base_url") or None,
                headers=signin.request_headers(rt, provider),
                params=found.get("models_query") or None,
            )
        else:
            models = fetch_models(provider, runner_settings.api_key(rt, provider), base_url)
    except (CatalogError, signin.OAuthError) as exc:
        entry.update(error=str(exc), error_at=now)
        log.info("model list for %s not fetched: %s", provider, exc)
    except Exception as exc:  # a list must never break the settings page
        entry.update(error="the model list could not be read", error_at=now)
        log.warning("model list for %s failed: %s", provider, type(exc).__name__)
    else:
        entry = {"models": _newest_first(models), "fetched_at": now, "error": None}
    doc[provider] = entry
    _store(rt).set(CACHE_DOC, doc)
    return view(rt, provider)


def stale(entry: dict[str, Any], now: datetime | None = None) -> bool:
    """No list, or one older than ``TTL``; a failed try counts as a try for ``TTL`` too, so a
    page load does not ask a provider that is down again and again."""
    last = entry.get("error_at") or entry.get("fetched_at")
    if not last:
        return True
    try:
        at = datetime.fromisoformat(str(last))
    except ValueError:
        return True
    return (now or utc_now()) - at >= TTL


def refresh_if_stale(rt, provider: str) -> dict[str, Any]:
    if stale(_saved(rt).get(provider) or {}):
        return refresh(rt, provider)
    return view(rt, provider)


def view(rt, provider: str) -> dict[str, Any]:
    """What the page shows of a provider's list: the models (newest first), when they were
    fetched, the last error, and whether it is the provider's own list or the fallback."""
    entry = _saved(rt).get(provider) or {}
    fetched = bool(entry.get("fetched_at"))
    models = (
        list(entry.get("models") or [])
        if fetched
        else [
            {"id": m, "name": "", "created": "", "reasoning": hinted(provider, m)}
            for m in FALLBACK.get(provider, ())
        ]
    )
    return {
        "source": "provider" if fetched else "fallback",
        "models": models,
        "fetched_at": entry.get("fetched_at"),
        "error": entry.get("error"),
        "error_at": entry.get("error_at"),
        "stale": stale(entry),
    }


def state(rt) -> dict[str, dict[str, Any]]:
    from vibesynergy.coach_runner import settings as runner_settings

    return {p: view(rt, p) for p in runner_settings.PROVIDERS}


def listed(rt, provider: str) -> list[str] | None:
    """The ids in the provider's fetched list, or None when there is no fetched list (then
    a model can't be checked and free typing goes)."""
    entry = _saved(rt).get(provider) or {}
    if not entry.get("fetched_at"):
        return None
    return [str(m.get("id")) for m in entry.get("models") or []]


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _listed_count(rt, provider: str, model: str, field: str) -> int | None:
    entry = _saved(rt).get(provider) or {}
    for found in entry.get("models") or []:
        if found.get("id") == model and _count(found.get(field)):
            return int(found[field])
    return None


def output_limit(rt, provider: str, model: str) -> int | None:
    """The most one response of the model may write, when its provider's list says."""
    return _listed_count(rt, provider, model, "max_output")


def context_limit(rt, provider: str, model: str) -> int | None:
    """The size of the model's context window, when its provider's list says."""
    return _listed_count(rt, provider, model, "context")


def reasoning(rt, provider: str, model: str) -> dict[str, Any]:
    """The reasoning a model takes: from the provider's list where it says, else the hints."""
    entry = _saved(rt).get(provider) or {}
    for found in entry.get("models") or []:
        if found.get("id") == model and isinstance(found.get("reasoning"), dict):
            return found["reasoning"]
    return hinted(provider, model)


def hints() -> list[dict[str, Any]]:
    """The hints for the page, which works out the options of a model typed by hand."""
    return [
        {"provider": p, "pattern": pattern, "kind": kind, "values": list(v)}
        for p, pattern, kind, v in REASONING_HINTS
    ]
