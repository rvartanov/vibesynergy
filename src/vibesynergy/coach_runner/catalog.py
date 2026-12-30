"""The models each AI provider offers, and the reasoning each model takes (#295, #291).

Coach → Settings picks a model from the provider's own list, fetched with the athlete's key
from the provider's model-list endpoint: Anthropic ``GET /v1/models``; Google its own
``GET /v1beta/models`` (it says per model whether it thinks); OpenRouter ``GET /api/v1/models``
(it says per model whether it takes tools, which thinking levels and what a token costs); the
OpenAI format ``GET {base}/models`` for OpenAI, xAI, another OpenAI-compatible API and a local
server. The list is kept in
the runner's store for ``TTL`` and fetched again on the page's refresh button and after a
sign-in or unlink; when a fetch fails the last list stays, with the error and when it
happened. No list is written into the code: before the first fetch the list is empty and the
page says so; free typing always works, for servers without a list.

Reasoning ("Denkniveau" in the screen): Anthropic's and OpenRouter's lists say per model
which levels it takes. The OpenAI format lists only ids and Google only whether a model
thinks, so ``REASONING_HINTS`` is the one small mapping: which model ids take which levels
(docs/COACH_RUNNER.md). A model without either has no reasoning setting, and the page hides it.

No model is chosen here either: ``suggest`` names the newest model of the right class in a
fetched list, for the page to offer; it is never used without the athlete choosing it.

The key is only sent to its own provider's fixed https address, without following a redirect;
it is never stored here, logged or put in an error.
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
# Google's own model list (it reports per model whether it thinks); the chat goes to its
# OpenAI-compatible endpoint (``settings.PROVIDER_URLS``) on the same host.
GOOGLE_MODELS = "https://generativelanguage.googleapis.com/v1beta/models"
OPENROUTER_MODELS = "https://openrouter.ai/api/v1/models"
MAX_PAGES = 10  # Google pages its list; a list longer than this many pages is cut there
# Where a provider's list does not say which reasoning a model takes (the OpenAI format
# lists only ids), or a model is not in the fetched list: (provider, pattern on the model id,
# kind, values). First match wins; no match is no reasoning setting. The Claude lines are the
# rule the runner used before the lists (#96).
REASONING_HINTS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("anthropic", r"^claude-haiku-4-5", "budget", ("off", *BUDGETS)),
    ("anthropic", r"^claude", "effort", EFFORT_LEVELS),
    # OpenAI (developers.openai.com, the model pages, read 26-12-2026): Luna and Terra can
    # switch thinking off, the later Sol and Astra refuse that.
    ("openai", r"^gpt-(5\.6|6(\.\d+)?-(luna|terra))", "effort", ("off", *EFFORT_LEVELS)),
    ("openai", r"^gpt-6", "effort", EFFORT_LEVELS),
    ("openai", r"^(o\d|gpt-[5-9])(?!.*-chat)", "effort", ("low", "medium", "high")),
    # Google (ai.google.dev, thinking and OpenAI compatibility, read 07-12-2026): only
    # Gemini 2.5 Flash can switch thinking off ("none"); Gemini 3 and 4 always think. The
    # list says whether a model thinks at all (``thinking``); these say at which levels.
    ("google", r"^gemini-2\.5-flash", "effort", ("off", "low", "medium", "high")),
    ("google", r"^gemini-(4-(neon|hydrogen)|helium)", "effort", ("low", "medium", "high", "xhigh")),
    ("google", r"^gemini-3-pro", "effort", ("low", "high")),
    ("google", r"^gemini-", "effort", ("low", "medium", "high")),
    # xAI (docs.x.ai, reasoning, read 26-12-2026): only Grok 4.3 can switch it off.
    ("xai", r"^grok-4\.[67]", "effort", ("low", "medium", "high", "xhigh")),
    ("xai", r"^grok-4\.5", "effort", ("low", "medium", "high")),
    ("xai", r"^grok-4\.3", "effort", ("off", "low", "medium")),
    ("xai", r"^grok-3-mini", "effort", ("low", "high")),
)
# A gateway may list a model once more per thinking level, as ``model/medium``. The level is
# then fixed by the name: sending one as well asks for two, which such a gateway refuses.
_NAMED_LEVEL = "/(?:off|none|minimal|low|medium|high|xhigh|max)$"
# Another OpenAI-compatible API serves models of any maker, often as ``maker/model``: known by
# the same names, at the levels that go as ``reasoning_effort``.
REASONING_HINTS += tuple(
    ("compatible", pattern.replace("^", f"^(?!.*{_NAMED_LEVEL})(?:.*/)?", 1), kind, values)
    for _, pattern, kind, values in REASONING_HINTS
    if kind == "effort"
)
# The kind of a model (#421): light (fast and economical), medium (balanced) or heavy (most
# thorough), for the recommendation per task. Told from the provider's own family or tier in
# the model's id (Claude Haiku, Sonnet, Opus; GPT Luna, Terra and Sol, Astra; Gemini
# Flash-Lite, Hydrogen and Neon, Carbon; mini and nano; the fast variants), else, in a list
# with prices (OpenRouter), from the price as a last resort. Where it cannot be told, no kind.
KINDS = ("light", "medium", "heavy")


def _part(words: str) -> re.Pattern[str]:
    """One of ``words`` as a whole part of a model id (so "gemini" is not "mini")."""
    return re.compile(rf"(^|[-_/.:])({words})([-_/.:]|$)", re.IGNORECASE)


KIND_NAMES = (
    ("light", _part("haiku|mini|nano|lite|small|fast|tiny|luna")),
    ("heavy", _part("opus|pro|ultra|large|max|astra|carbon|argon")),
    ("medium", _part("sonnet|flash|medium|sol|terra|hydrogen|neon|helium")),
)
# Tiers above a provider's normal heavy model (a "max" or "ultra" variant, deep research, a
# "-pro" reasoning tier on a family that is not itself called Pro), models for another purpose
# or closed to new users (cyber, multi-agent, Argon) and free variants (rate limited, ``:free``
# on OpenRouter): they keep their kind but are never the suggestion. A model priced in the list
# at more than ``DEAR_FACTOR`` times the cheapest of its kind is left out of it too.
EXTREME = _part("max|ultra|deep-research|cyber|multi-agent|argon")
_PRO = _part("pro")
PRO_FAMILIES = re.compile(r"(^|/)gemini-", re.IGNORECASE)  # where Pro is the normal heavy one
DEAR_FACTOR = 2.0
# In a list with models of many makers (ids as ``maker/model``: OpenRouter, some local servers)
# the known makers go first, so the newest model of an unknown one is not the suggestion.
KNOWN_MAKERS = frozenset({"anthropic", "openai", "google", "x-ai"})
# The kinds to take when a list has none of the kind asked for, the nearest first. None: a
# model whose kind cannot be told, such as a provider's plain main model.
NEAREST: dict[str, tuple[str | None, ...]] = {
    "light": ("light", "medium", None, "heavy"),
    "medium": ("medium", None, "heavy", "light"),
    "heavy": ("heavy", None, "medium", "light"),
}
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


def anthropic_images(capabilities: Any) -> dict[str, bool]:
    """``{"images": …}`` when the model list says whether a Claude model reads images."""
    caps = capabilities if isinstance(capabilities, dict) else {}
    node = caps.get("image_input")
    if not isinstance(node, dict) or not isinstance(node.get("supported"), bool):
        return {}
    return {"images": node["supported"]}


# Which models read images, for the lists that do not say. The first match counts.
IMAGE_HINTS: tuple[tuple[str, str, bool], ...] = (
    ("anthropic", r"claude-(?:2|instant)", False),
    ("anthropic", r"claude-", True),
    (
        "openai",
        r"(?:gpt-3|gpt-4(?:-turbo-preview|-\d{4}(?:-preview)?)?$|gpt-4-32k|gpt-oss|o1-mini|o1-preview|o3-mini)",
        False,
    ),
    ("openai", r"(?:gpt-4|gpt-[5-9]|chatgpt-4o|o[1-9])", True),
    ("google", r"gemini-", True),
    ("xai", r"grok-(?:[23](?!.*vision)|code|beta)", False),
    ("xai", r"grok-", True),
)


def reads_images(rt, provider: str, model: str) -> bool | None:
    """Whether a model reads images: from the provider's list where it says, else the hints;
    None when nobody says (a local model, an unknown name)."""
    for found in (_saved(rt).get(provider) or {}).get("models") or []:
        if found.get("id") == model and isinstance(found.get("images"), bool):
            return found["images"]
    any_maker = provider == "compatible"
    name = without_level(model).rsplit("/", 1)[-1] if any_maker else model
    for of, pattern, reads in IMAGE_HINTS:
        if (any_maker or of == provider) and re.match(pattern, name):
            return reads
    return None


def without_level(model: str) -> str:
    """The name of a model without the thinking level a gateway put behind it."""
    return re.sub(_NAMED_LEVEL, "", model)


def _level_of(model: str) -> str:
    level = model.rsplit("/", 1)[-1]
    return "off" if level == "none" else level


def _named_levels(provider: str, models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A gateway's list with what the names say now, whenever it was fetched. A row that is
    another row at a fixed thinking level carries that ``level``: it can stay chosen, but the
    picker offers the model once, with its own choice of level. That model takes the levels it
    is listed with, whoever made it; one listed without levels those known for its name."""
    if provider != "compatible":
        return models
    ids = {str(m.get("id") or "") for m in models}
    levels: dict[str, set[str]] = {}
    for model in ids:
        if (plain := without_level(model)) != model and plain in ids:
            levels.setdefault(plain, set()).add(_level_of(model))
    out = []
    for m in models:
        model = str(m.get("id") or "")
        plain = without_level(model)
        listed_at = [v for v in LEVELS if v in levels.get(model, ())]
        spec = {"kind": "effort", "values": listed_at} if listed_at else hinted(provider, model)
        row = {**m, "reasoning": spec}
        # A level the picker has no choice for (minimal) stays a name of its own.
        if plain in levels and plain != model and _level_of(model) in LEVELS:
            row["level"] = _level_of(model)
        out.append(row)
    return out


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
            **anthropic_images(m.get("capabilities")),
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
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    rows = _get_json(base_url.rstrip("/") + "/models", headers).get("data")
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


def _get_json(
    url: str, headers: dict[str, str], params: dict[str, Any] | None = None
) -> dict[str, Any]:
    """One GET of a model list: a time limit, no redirect followed (the key goes to this
    address only), and a plain error without the key."""
    import requests

    try:
        response = requests.get(
            url, headers=headers, params=params, timeout=TIMEOUT, allow_redirects=False
        )
    except requests.RequestException as exc:
        raise CatalogError("could not reach the provider") from exc
    status = response.status_code
    if status in (401, 403):
        raise CatalogError(f"the API key was refused ({status})")
    if status == 404:
        raise CatalogError("this server has no model list (404)")
    if status >= 300:
        raise CatalogError(f"the provider answered with an error ({status})")
    try:
        body = response.json()
    except ValueError as exc:
        raise CatalogError("the model list could not be read") from exc
    if not isinstance(body, dict):
        raise CatalogError("the model list could not be read")
    return body


def _google(key: str) -> list[dict[str, Any]]:
    """Google's own list: the models that can write text (``generateContent``), with whether
    each thinks; the levels come from ``REASONING_HINTS``. The key goes as a header, never
    in the address."""
    out: list[dict[str, Any]] = []
    token: str | None = None
    for _ in range(MAX_PAGES):
        params: dict[str, Any] = {"pageSize": 1000}
        if token:
            params["pageToken"] = token
        body = _get_json(GOOGLE_MODELS, {"x-goog-api-key": key}, params)
        rows = body.get("models")
        if not isinstance(rows, list):
            raise CatalogError("the model list could not be read")
        for row in rows:
            if not isinstance(row, dict):
                continue
            model = str(row.get("name") or "").removeprefix("models/")
            methods = row.get("supportedGenerationMethods") or []
            if not model or "generateContent" not in methods or NOT_CHAT.search(model):
                continue
            out.append(
                {
                    "id": model,
                    "name": str(row.get("displayName") or ""),
                    "created": "",
                    "reasoning": hinted("google", model) if row.get("thinking") else dict(NONE),
                }
            )
        token = body.get("nextPageToken") or None
        if not token:
            break
    return out


# OpenRouter's thinking levels as the screen's scale; "minimal" has no place on it and
# "none" is "off" (OpenRouter's reasoning tokens guide, read 07-12-2026).
OPENROUTER_LEVELS = {"none": "off", **{level: level for level in EFFORT_LEVELS}}


def openrouter_reasoning(model: dict[str, Any]) -> dict[str, Any]:
    """The levels an OpenRouter model takes, from its list entry: ``reasoning`` with
    ``supported_efforts`` (null: any), and "off" unless thinking is ``mandatory``. A model
    that only names ``reasoning`` among its parameters takes low to high."""
    params = model.get("supported_parameters") or []
    spec = model.get("reasoning")
    if not isinstance(spec, dict):
        if "reasoning" in params:
            return {"kind": "effort", "values": ["low", "medium", "high"]}
        return dict(NONE)
    efforts = spec.get("supported_efforts")
    found = (
        {OPENROUTER_LEVELS[e] for e in efforts if e in OPENROUTER_LEVELS}
        if isinstance(efforts, list)
        else {"off", *EFFORT_LEVELS}
    )
    if spec.get("mandatory"):
        found.discard("off")
    values = [level for level in LEVELS if level in found]
    return {"kind": "effort", "values": values} if values else dict(NONE)


def _per_mtok(value: Any) -> float | None:
    """OpenRouter's price of one token (a string of dollars) per million tokens."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number * 1_000_000, 6) if number >= 0 else None


def openrouter_price(model: dict[str, Any]) -> dict[str, float] | None:
    """A model's list price per million tokens, in the shape of ``pricing.BY_MODEL``."""
    found = model.get("pricing") if isinstance(model.get("pricing"), dict) else {}
    prompt, completion = _per_mtok(found.get("prompt")), _per_mtok(found.get("completion"))
    if prompt is None or completion is None:
        return None
    read = _per_mtok(found.get("input_cache_read"))
    write = _per_mtok(found.get("input_cache_write"))
    return {
        "input": prompt,
        "output": completion,
        "cache_read": prompt if read is None else read,
        "cache_write": prompt if write is None else write,
    }


def _openrouter(key: str) -> list[dict[str, Any]]:
    """OpenRouter's list: only models that take tools (the AI coach's tool loop needs them)
    and write text, with their thinking levels and list prices."""
    rows = _get_json(OPENROUTER_MODELS, {"Authorization": f"Bearer {key}"}).get("data")
    if not isinstance(rows, list):
        raise CatalogError("the model list could not be read")
    out = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        outputs = (row.get("architecture") or {}).get("output_modalities") or ["text"]
        if "tools" not in (row.get("supported_parameters") or []) or "text" not in outputs:
            continue
        entry = {
            "id": str(row["id"]),
            "name": str(row.get("name") or ""),
            "created": _iso_from_unix(row.get("created")),
            "reasoning": openrouter_reasoning(row),
        }
        inputs = (row.get("architecture") or {}).get("input_modalities")
        if isinstance(inputs, list):
            entry["images"] = "image" in inputs
        price = openrouter_price(row)
        if price is not None:
            entry["price"] = price
        out.append(entry)
    return out


def fetch_models(provider: str, key: str | None, base_url: str | None) -> list[dict[str, Any]]:
    """One call to the provider's model list. Tests replace this; CI never reaches a provider."""
    if provider == "anthropic":
        if not key:
            raise CatalogError("no API key")
        return _anthropic(key)
    if provider in ("google", "openrouter"):
        if not key:
            raise CatalogError("no API key")
        return _google(key) if provider == "google" else _openrouter(key)
    if not base_url:
        raise CatalogError("no address for the server")
    if provider not in ("compatible", "local") and not key:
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
                "reasoning": _account_levels(row) or hinted(provider, model),
            }
        )
    return out


def _account_levels(row: dict[str, Any]) -> dict[str, Any] | None:
    """The thinking levels a signed-in account's list names for a model, or None."""
    rows = row.get("supported_reasoning_levels")
    named = {
        str(x.get("effort") if isinstance(x, dict) else x)
        for x in (rows if isinstance(rows, list) else [])
    }
    values = [v for v in LEVELS if ("none" if v == "off" else v) in named]
    return {"kind": "effort", "values": values} if values else None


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
                **anthropic_images(m.get("capabilities")),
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


def _version(model_id: str) -> tuple[int, ...]:
    """The version numbers in a model id ("gemini-3.5-flash" is (3, 5)), for a list that has
    no dates: the higher, the newer."""
    found = re.search(r"\d+(?:\.\d+)*", model_id)
    return tuple(int(n) for n in found.group().split(".")) if found else ()


def _newest_first(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique = {m["id"]: m for m in models}
    by_id = sorted(unique.values(), key=lambda m: m["id"])
    by_version = sorted(by_id, key=lambda m: _version(m["id"]), reverse=True)
    return sorted(by_version, key=lambda m: m.get("created") or "", reverse=True)


def _store(rt):
    from vibesynergy.coach_runner import settings as runner_settings

    return runner_settings.store(rt)


def _saved(rt) -> dict[str, Any]:
    doc = _store(rt).get(CACHE_DOC)
    return dict(doc) if isinstance(doc, dict) else {}


def forget(rt, provider: str) -> None:
    """Drop the kept list of a provider: it is fetched again when the page needs it."""
    doc = _saved(rt)
    if doc.pop(provider, None) is not None:
        _store(rt).set(CACHE_DOC, doc)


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
        runner_settings.load(rt).address(provider)
        if provider in runner_settings.ADDRESSES
        else runner_settings.PROVIDER_URLS.get(provider)
    )
    from vibesynergy.coach_runner import signin

    try:
        if signin.linked(rt, provider) and signin.gives_key(rt, provider):
            # A sign-in that hands out an API key (OpenRouter): the list as with any key.
            models = fetch_models(provider, signin.api_key(rt, provider), base_url)
        elif signin.linked(rt, provider):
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
    """What the page shows of a provider's list: the models (newest first) with their kind
    (``kinds``), when they were fetched, the last error, and whether a list was fetched yet
    (``source`` "provider" or "none"), with the suggestion per kind of model (``suggest``)."""
    entry = _saved(rt).get(provider) or {}
    fetched = bool(entry.get("fetched_at"))
    found = _named_levels(provider, list(entry.get("models") or [])) if fetched else []
    sorts = kinds(found)
    guess = provider not in ("compatible", "local")  # their names may tell nothing
    models = [{**m, "kind": sorts.get(str(m.get("id")))} for m in found]
    offered = [m for m in models if not m.get("level")]
    return {
        "source": "provider" if fetched else "none",
        "models": models,
        "suggested": {k: suggest(offered, k, nearest=guess) for k in KINDS},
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
    for found in _named_levels(provider, entry.get("models") or []):
        if found.get("id") == model and isinstance(found.get("reasoning"), dict):
            return found["reasoning"]
    return hinted(provider, model)


def kind_by_name(model: str) -> str | None:
    """A model's kind from its family or tier in the id, or None."""
    for kind, pattern in KIND_NAMES:
        if pattern.search(model or ""):
            return kind
    return None


def kinds(models: list[dict[str, Any]]) -> dict[str, str]:
    """The kind of each model in a fetched list that can be told: by its name, else by its
    list price within the list (the cheapest third light, the dearest third heavy). A model
    whose kind cannot be told is left out."""
    out = {}
    priced = []
    for m in models:
        model = str(m.get("id") or "")
        if not model:
            continue
        found = kind_by_name(model)
        if found:
            out[model] = found
            continue
        price = m.get("price") if isinstance(m.get("price"), dict) else {}
        cost = price.get("input")
        if isinstance(cost, int | float) and not isinstance(cost, bool) and cost > 0:
            priced.append((float(cost), model))
    if len(priced) >= 3:
        priced.sort()
        third = len(priced) / 3
        for rank, (_, model) in enumerate(priced):
            out[model] = KINDS[min(int(rank / third), 2)]
    return out


def extreme(model: str) -> bool:
    """Whether a model is a tier above the normal ones, or a free variant (``EXTREME``)."""
    model = model or ""
    if model.lower().endswith(":free") or EXTREME.search(model):
        return True
    return bool(_PRO.search(model)) and not PRO_FAMILIES.search(model)


def _listed_price(m: dict[str, Any]) -> float | None:
    price = m.get("price")
    cost = price.get("input") if isinstance(price, dict) else None
    if isinstance(cost, int | float) and not isinstance(cost, bool) and cost > 0:
        return float(cost)
    return None


def _known_maker(model: str) -> bool:
    maker, slash, _name = model.partition("/")
    return bool(slash) and maker.lower() in KNOWN_MAKERS


def _pick(found: list[dict[str, Any]]) -> str | None:
    """The newest of ``found`` (newest first): of a known maker where the list has several
    makers, and not one priced far above the cheapest (``DEAR_FACTOR``)."""
    found = [m for m in found if _known_maker(str(m["id"]))] or found
    known = [p for p in (_listed_price(m) for m in found) if p is not None]
    ceiling = min(known) * DEAR_FACTOR if len(known) > 1 else None
    for m in found:
        price = _listed_price(m)
        if ceiling is None or price is None or price <= ceiling:
            return str(m["id"])
    return None


def suggest(models: list[dict[str, Any]], kind: str, *, nearest: bool = True) -> str | None:
    """The model the page suggests for a task that recommends ``kind``: the newest of that
    kind in the fetched list (newest first), leaving out ``extreme`` ones. A list without that
    kind gives the nearest it has (``NEAREST``), and one whose models tell no kind at all (xAI)
    its newest model, so every provider has a recommendation; ``nearest=False`` (a local server,
    where a name says little) gives None then. Only a suggestion: nothing runs on it until the
    athlete chooses it."""
    sorts = kinds(models)
    usable = [m for m in models if m.get("id") and not extreme(str(m["id"]))]
    for wanted in NEAREST[kind] if nearest else (kind,):
        if model := _pick([m for m in usable if sorts.get(str(m["id"])) == wanted]):
            return model
    return None


def prices(rt, provider: str) -> dict[str, dict[str, float]]:
    """Every list price in a provider's fetched list, by model id."""
    return {
        str(m["id"]): dict(m["price"])
        for m in (_saved(rt).get(provider) or {}).get("models") or []
        if m.get("id") and isinstance(m.get("price"), dict)
    }


def hints() -> list[dict[str, Any]]:
    """The hints for the page, which works out the options of a model typed by hand."""
    return [
        {"provider": p, "pattern": pattern, "kind": kind, "values": list(v)}
        for p, pattern, kind, v in REASONING_HINTS
    ]
