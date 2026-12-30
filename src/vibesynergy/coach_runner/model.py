"""The model client: one Messages API call per turn, as plain dicts.

``ModelClient`` is all the runner needs, so tests pass a scripted fake and never reach the
network. ``AnthropicClient`` is the real one (the ``anthropic`` SDK, streaming so long turns
don't hit HTTP timeouts); its ``stream`` also hands the text deltas on, for the chat (#382).
``stream`` below uses that where a client has it and otherwise gives the whole answer at once.
Responses come back as dicts (``content`` blocks, ``stop_reason``,
``usage``); the runner appends ``content`` unchanged, thinking blocks included, as the API
asks.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from vibesynergy.core.timeutil import utc_now

NO_TOOLS = "this model cannot use tools; the AI coach needs a model that can (pick another)"


def capabilities(provider: str, model: str) -> set[str]:
    """What a model can do, as far as the harness knows before calling it. Only ``tool_use``
    is required (the output contract is checked at the write, whatever the model); thinking,
    effort and prompt caching make a run cheaper or better and are left out of the request
    when the provider lacks them (#96). Every provider here speaks tool use; a local model
    that cannot is caught on its first reply (``NO_TOOLS``). Prompt caching with breakpoints
    exists in the Messages format only. Which reasoning a model takes is ``catalog.reasoning``
    (#291), not this."""
    if provider != "anthropic":
        return {"tool_use"}
    if model.startswith("claude-haiku-4-5"):
        return {"tool_use", "thinking", "prompt_cache"}
    return {"tool_use", "thinking", "effort", "prompt_cache"}


def request_options(
    provider: str, model: str, reasoning: str | None, spec: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The request fields for what this model can do beyond tool use; nothing for a
    provider without them, so the same run works there, only without those extras.

    ``reasoning`` is the task's level (#291), already fitted to the model (``catalog.resolve``);
    ``spec`` is what the model takes (``catalog.reasoning``; the hints when not given). Claude
    gets adaptive thinking with ``output_config.effort``, or a thinking budget; the OpenAI
    format gets ``reasoning_effort``. None of it is in the shared cached prefix (#260)."""
    from vibesynergy.coach_runner import catalog

    spec = spec or catalog.hinted(provider, model)
    values = spec.get("values") or []
    can = capabilities(provider, model)
    out: dict[str, Any] = {}
    if provider == "anthropic":
        if spec.get("kind") == "effort":
            if spec.get("adaptive", True):
                out["thinking"] = {"type": "adaptive"}
            if reasoning in values:
                out["output_config"] = {"effort": reasoning}
        elif spec.get("kind") == "budget" and reasoning in catalog.BUDGETS:
            out["thinking"] = {"type": "enabled", "budget_tokens": catalog.BUDGETS[reasoning]}
    elif spec.get("kind") == "effort" and reasoning in values:
        if provider == "openrouter":
            # OpenRouter's own reasoning object; "none" switches thinking off.
            out["reasoning"] = {"effort": "none" if reasoning == "off" else reasoning}
        else:
            # Google takes "none" for off on the models that can stop thinking.
            out["reasoning_effort"] = "none" if reasoning == "off" else reasoning
    if "prompt_cache" in can:
        # Moves a breakpoint to the end of the conversation every turn, so each turn
        # reads the previous ones from the cache. The 5-minute cache: the turns of one run
        # are seconds apart. The shared prefix has its own breakpoints (``caching``, #260).
        out["cache_control"] = {"type": "ephemeral"}
    return out


# What VibeSynergy can steer of each provider's prompt cache (#260), for Coach → Settings.
CACHE_CONTROL = {
    "anthropic": ("breakpoints", "ttl", "keep_warm"),
    "openai": ("cache_key",),
    "google": (),
    "xai": ("conversation_id",),
    "openrouter": (),
    "compatible": (),
    "local": ("server_hints",),
}


class ModelError(Exception):
    """A call failed. ``retry`` says whether trying again later can help; ``usage`` is what
    a call that broke off mid-stream had spent (the response's ``usage`` form), or None.
    ``context``: the request did not fit the model's context window (#382 step 3c).
    ``cost_unknown``: the call may have been billed without saying for what (a timeout);
    ``usage`` is then a conservative estimate. ``refused``: what the provider said about it."""

    def __init__(
        self,
        message: str,
        *,
        retry: bool,
        usage: dict[str, Any] | None = None,
        context: bool = False,
        cost_unknown: bool = False,
        refused: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.refused = refused or {}
        self.retry = retry
        self.usage = usage
        self.context = context
        self.cost_unknown = cost_unknown


# A provider's codes for an allowance that is used up: waiting a moment does not help.
LIMIT_CODES = frozenset(
    {"subscription_sharing_usage_limit_exceeded", "usage_limit_reached", "insufficient_quota"}
)
_CODE = re.compile(r"[A-Za-z0-9_.-]{1,80}")
_FAR = 60 * 86400  # a reset further away is no reset of a usage limit


def refusal(status: int, body: Any, headers: Any = None) -> dict[str, Any]:
    """What a provider says about a refused call, without its own words (they may hold account
    data): ``status``, its ``code``, ``wait_s`` (Retry-After) and ``resets_at`` (UTC, ISO) when
    it says when a limit starts again."""
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    out: dict[str, Any] = {"status": status} if status else {}
    named = (error.get("code"), error.get("type"))
    code = next((str(c) for c in named if c and _CODE.fullmatch(str(c))), None)
    if code:
        out["code"] = code
    with contextlib.suppress(TypeError, ValueError, AttributeError, OverflowError):
        out["wait_s"] = max(0.0, float(str((headers or {}).get("retry-after"))))
    with contextlib.suppress(KeyError, ValueError, OverflowError):
        now = utc_now().timestamp()
        at = error.get("resets_at")
        at = float(str(at)) if at is not None else now + float(str(error["resets_in_seconds"]))
        if now - 60 <= at <= now + _FAR:
            out["resets_at"] = datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")
    return out


# The stop reason of a response that ran into the end of the context window, and how a
# provider words a request refused for being too long for it.
CONTEXT_FULL = "model_context_window_exceeded"
_TOO_LONG = re.compile(
    r"prompt is too long|context.?(length|window)|maximum context|too many (input )?tokens",
    re.IGNORECASE,
)


def too_long(text: Any) -> bool:
    """Whether a refusal says the request does not fit the context window."""
    return bool(_TOO_LONG.search(str(text or "")))


IMAGE_CHARS = 15_000  # what one image counts for in an estimate: about 5,000 tokens


def _measured(value: Any) -> Any:
    """A request with each image as ``IMAGE_CHARS`` characters: a provider bills an image by
    its size on the page, not by the length of its encoded text."""
    if isinstance(value, dict):
        if value.get("type") == "base64" and "data" in value:
            return {**value, "data": "x" * IMAGE_CHARS}
        return {k: _measured(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_measured(v) for v in value]
    if isinstance(value, str) and value.startswith("data:image/"):
        return "x" * IMAGE_CHARS
    return value


def _image_url(block: dict[str, Any]) -> str:
    """An image block of the Messages format as the data address the other formats take."""
    source = block["source"]
    return f"data:{source['media_type']};base64,{source['data']}"


def estimate(body: Any, asked: int | None) -> dict[str, int]:
    """A conservative usage for a call whose cost is not known: everything sent as input
    (about three characters a token) and the whole output asked for."""
    import json

    sent = len(json.dumps(_measured(body), default=str)) // 3
    return {"input_tokens": sent, "output_tokens": int(asked or UNKNOWN_OUTPUT)}


UNKNOWN_OUTPUT = 16_000  # the output counted for a lost call that asked for no number

_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


def _reported(usage: Any) -> bool:
    """Whether an answer's ``usage`` says anything: a token count above 0 or a cost."""
    if not isinstance(usage, dict):
        return False
    if isinstance(usage.get("cost_usd"), int | float):
        return True
    for key in _USAGE_KEYS:
        try:
            if int(usage.get(key) or 0) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def with_usage(answer: dict[str, Any], body: Any, provider: str = "") -> dict[str, Any]:
    """An answer whose provider reported no usage, counted high instead of as nothing (a
    run must never be free to the monthly cap): what was sent and what came back, at about
    two characters a token, at the dearest known price, as a reported cost. A warning is
    logged. An answer with usage is returned as it is."""
    import json
    import logging

    if _reported(answer.get("usage")):
        return answer
    from . import pricing

    produced = 0
    for block in answer.get("content") or []:
        if block.get("type") == "text":
            produced += len(block.get("text") or "")
        elif block.get("type") == "tool_use":
            produced += len(json.dumps(block.get("input") or {}, default=str))
        else:
            produced += len(json.dumps(block, default=str))
    sent = len(json.dumps(_measured(body), default=str)) // 2 + 1
    written = produced // 2 + 1
    price = pricing.dearest()
    cost = (sent * price["input"] + written * price["output"]) / 1_000_000
    logging.getLogger(__name__).warning(
        "coach runner: %s answered without usage; counted high (%d in, %d out, $%.4f)",
        provider or "the provider",
        sent,
        written,
        cost,
    )
    usage = {"input_tokens": sent, "output_tokens": written, "cost_usd": cost}
    return {**answer, "usage": usage, "usage_estimated": True}


# What a request asks per response when the model's own output limit is not known (#382
# step 3c): the Messages API needs a number, so it asks high; a model with a lower limit
# refuses with its own maximum (``accepted_limit``) and the call is made again with that.
# The OpenAI format sends no number then: the provider's own maximum holds.
ASK_OUTPUT = 128_000
_LIMIT_SAID = re.compile(r"max_tokens:?\s*\d+\s*>\s*(\d+)")


def accepted_limit(error: Exception) -> int | None:
    """The most output a model takes, when a refusal of ``max_tokens`` says it."""
    found = _LIMIT_SAID.search(str(error))
    return int(found.group(1)) if found else None


class ModelClient(Protocol):
    def create(self, request: dict[str, Any]) -> dict[str, Any]: ...


# The room for a call whose answer is short: a line, a few sentences. A model that always
# thinks spends it on thinking first, so a tight number leaves nothing for the answer (#921);
# how long the answer is, the instruction says.
SHORT_OUTPUT = 4_000


# A bearer token from a signed-in account (#399): ``token()`` gives the current one,
# ``token(rejected=old)`` a refreshed one after the provider refused ``old``.
TokenSource = Callable[..., str]
# Usage on a signed-in account is part of the athlete's plan: no per-token price here (#399).
PLAN = "plan"


class AnthropicClient:
    """Anthropic's Messages API, with an API key or (#399) a signed-in account's bearer
    token. On the token path a refused token is refreshed and the call tried once more."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        token: TokenSource | None = None,
        base_url: str | None = None,
    ) -> None:
        import logging

        import anthropic

        # At debug level this library writes whole requests to the log: chats, or the picture
        # of a lab report. Its own import can set that level (ANTHROPIC_LOG), so after it.
        logging.getLogger("anthropic").setLevel(logging.INFO)
        self._sdk = anthropic
        self._token = token
        self._base_url = base_url or None
        self.billing = PLAN if token is not None else "api"
        if token is not None:
            self._bearer = token()
            self._client = self._with_token(self._bearer)
        else:
            self._client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=600.0)

    def _with_token(self, bearer: str):
        return self._sdk.Anthropic(
            api_key=None,
            auth_token=bearer,
            base_url=self._base_url,
            max_retries=2,
            timeout=600.0,
        )

    def create(self, request: dict[str, Any]) -> dict[str, Any]:
        if request.get("max_tokens") == 0:
            # A keep-warm call (#260): it only reads the cached prefix and answers
            # nothing; a request with max_tokens 0 may not stream.
            return self._call(lambda: self._client.messages.create(**request)).to_dict()
        return self.stream(request, lambda _text: None)

    def stream(
        self,
        request: dict[str, Any],
        on_text: Callable[[str], None],
        stop: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """One call, passing each text delta to ``on_text`` as it comes (the chat, #382).
        ``stop`` is asked between events: when it says yes the call ends there, with the
        text so far and ``stop_reason`` ``stopped`` (an unfinished tool call is dropped)."""

        seen: list[Any] = []  # the stream, to read what a failed call had spent

        def run() -> Any:
            with self._client.messages.stream(**request) as stream:
                seen.append(stream)
                for event in stream:
                    if stop is not None and stop():
                        try:
                            snapshot = stream.current_message_snapshot
                        except AssertionError:  # stopped before the message began
                            return None
                        return _stopped(snapshot.to_dict())
                    if getattr(event, "type", "") == "text":
                        on_text(event.text)
                return stream.get_final_message()

        try:
            found = self._call(run)
        except ModelError as exc:
            # A call that broke off mid-stream was billed for what it read and wrote so far.
            with contextlib.suppress(Exception):
                exc.usage = seen[0].current_message_snapshot.usage.to_dict()
            raise
        if found is None:  # stopped before the message began: nothing came back
            return {"role": "assistant", "content": [], "stop_reason": STOPPED, "usage": {}}
        return with_usage(found if isinstance(found, dict) else found.to_dict(), request)

    def _call(self, fn: Callable[[], Any]) -> Any:
        sdk = self._sdk
        try:
            try:
                return fn()
            except sdk.AuthenticationError:
                if self._token is None:
                    raise
                # The signed-in account's token was refused: refresh it once and try again.
                try:
                    self._bearer = self._token(rejected=self._bearer)
                except ValueError as exc:
                    raise token_failure(exc) from exc
                self._client = self._with_token(self._bearer)
                return fn()
        except (sdk.AuthenticationError, sdk.PermissionDeniedError) as exc:
            what = "the sign-in" if self._token is not None else "the API key"
            raise ModelError(f"{what} was refused ({exc.status_code})", retry=False) from exc
        except sdk.NotFoundError as exc:
            raise ModelError("the model or endpoint was not found (404)", retry=False) from exc
        except sdk.RateLimitError as exc:
            said = refusal(429, exc.body, exc.response.headers)
            raise ModelError("rate limited by the API (429)", retry=True, refused=said) from exc
        except sdk.BadRequestError as exc:
            message = f"the API refused the request (400): {exc.message}"
            raise ModelError(message, retry=False, context=too_long(exc.message)) from exc
        except sdk.APIStatusError as exc:
            retry = exc.status_code >= 500 or exc.status_code in (408, 409)
            said = refusal(exc.status_code, exc.body, exc.response.headers)
            raise ModelError(f"API error {exc.status_code}", retry=retry, refused=said) from exc
        except sdk.APIConnectionError as exc:
            raise ModelError("could not reach the API", retry=True) from exc


STOPPED = "stopped"  # the athlete stopped the answer (the chat's stop button)
# A content block of an OpenAI-format answer that only that client reads: the provider's
# reasoning details, handed back on the next call of the same tool loop (OpenRouter).
REASONING_DETAILS = "reasoning_details"
# What a run says when a signed-in account cannot be used (#399); plain sentences the page
# translates (i18n), never a token or a provider's raw error.
SIGNED_OUT = "The sign-in with the provider has ended. Sign in again under Settings → AI coach."
PLAN_LIMIT = (
    "Your plan's usage limit for the AI coach is reached. Check your usage with the provider."
)
BROKE_OFF = "the answer broke off before it was complete"
SIGNIN_UNREACHABLE = (
    "The provider's sign-in could not be checked just now. It is tried again later."
)


def token_failure(exc: Exception) -> ModelError:
    """A signed-in token that could not be had: a provider that could not be reached (or
    answered oddly) is tried again later; a refused or missing link means sign in again."""
    if getattr(exc, "code", "") in ("network", "token_failed"):
        return ModelError(SIGNIN_UNREACHABLE, retry=True)
    return ModelError(SIGNED_OUT, retry=False)


PLAN_NOT_ELIGIBLE = "This account's plan cannot be used by the AI coach. Use an API key instead."
PLAN_UNAVAILABLE = (
    "The provider could not check your plan's usage just now. It is tried again later."
)


def _stopped(message: dict[str, Any]) -> dict[str, Any]:
    """A message cut off by the stop button: its text blocks only, ``stop_reason`` stopped."""
    content = [b for b in message.get("content") or [] if b.get("type") == "text"]
    return {**message, "content": content, "stop_reason": STOPPED}


def stream(
    client: ModelClient,
    request: dict[str, Any],
    on_text: Callable[[str], None],
    stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Stream one call where the client can (``stream``); a client that cannot gets the
    whole answer at the end, passed on as one piece."""
    streaming = getattr(client, "stream", None)
    if callable(streaming):
        return streaming(request, on_text, stop)
    response = client.create(request)
    for block in response.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
            on_text(block["text"])
    return response


class OpenAICompatClient:
    """OpenAI's Chat Completions format: OpenAI, Google (its OpenAI-compatible endpoint), xAI,
    OpenRouter, any other OpenAI-compatible API and local servers (Ollama, LM Studio, vLLM)
    speak it. The runner keeps
    talking in Anthropic's Messages shape; this client
    translates the request (system, messages with tool_use / tool_result, tools) and the
    answer (text, tool_calls, finish_reason, usage) both ways. The reasoning level goes as
    ``reasoning_effort`` where the model takes it (#291); Claude's thinking settings, cache
    hints and thinking blocks have no counterpart and are left out.

    Prompt caching (#260): these providers cache an identical start of the request on their
    own; the runner keeps that start stable. On top, per provider: OpenAI gets
    ``prompt_cache_key`` (``cache_key``) so the calls land on the same cache; xAI gets the
    ``x-grok-conv-id`` header with the same key; a local server gets ``cache_prompt``
    (llama.cpp) and ``keep_alive`` (Ollama) only when ``local_hints`` is on, because a
    server that does not know them may refuse the request.

    What a provider adds to an answer and wants back on the next call of the same tool loop
    is carried through: Google's ``extra_content`` on a tool call (its thought signature;
    Gemini 3 refuses the next call without it) and OpenRouter's ``reasoning_details`` on the
    assistant message. OpenRouter's ``reasoning`` object carries the level there, and the cost
    it reports per answer (``usage.cost``) is kept as ``cost_usd``. ``prices``: list prices
    by model (OpenRouter's list), for ``runner.run_cost`` when no cost is reported. A
    redirect is never followed: the key goes to this address only."""

    LOCAL_KEEP_ALIVE = "60m"

    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        *,
        http=None,
        provider: str = "openai",
        cache_key: str | None = None,
        local_hints: bool = False,
        prices: dict[str, dict[str, float]] | None = None,
        streaming: bool | None = None,
    ) -> None:
        import functools

        import requests

        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = api_key
        # Streamed (#382 step 3c), so a long answer is not lost to a timeout: the read
        # timeout runs between pieces, not over the whole answer. An injected ``http``
        # answers in one piece unless asked otherwise.
        self._streaming = http is None if streaming is None else streaming
        self._http = http or functools.partial(requests.post, allow_redirects=False)
        self.prices = dict(prices or {})
        self._requests = requests
        self._provider = provider
        self._cache_key = cache_key
        self._local_hints = local_hints

    def cache_fields(self) -> tuple[dict[str, Any], dict[str, str]]:
        """(body fields, headers) that steer the provider's prompt cache."""
        body: dict[str, Any] = {}
        headers: dict[str, str] = {}
        if self._provider == "openai" and self._cache_key:
            body["prompt_cache_key"] = self._cache_key
        elif self._provider == "xai" and self._cache_key:
            headers["x-grok-conv-id"] = self._cache_key
        elif self._provider == "local" and self._local_hints:
            body["cache_prompt"] = True
            body["keep_alive"] = self.LOCAL_KEEP_ALIVE
        return body, headers

    @staticmethod
    def to_openai(request: dict[str, Any]) -> dict[str, Any]:
        import json

        system = request.get("system") or ""
        if isinstance(system, list):
            system = "\n\n".join(b.get("text", "") for b in system if b.get("type") == "text")
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
        for message in request.get("messages") or []:
            content = message.get("content")
            if isinstance(content, str):
                messages.append({"role": message["role"], "content": content})
                continue
            texts = [b.get("text", "") for b in content if b.get("type") == "text"]
            if message["role"] == "assistant":
                calls = [
                    {
                        "id": b["id"],
                        "type": "function",
                        "function": {
                            "name": b["name"],
                            "arguments": json.dumps(b.get("input") or {}),
                        },
                        **({"extra_content": b["extra_content"]} if b.get("extra_content") else {}),
                    }
                    for b in content
                    if b.get("type") == "tool_use"
                ]
                out: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts) or None}
                if calls:
                    out["tool_calls"] = calls
                details = [
                    d
                    for b in content
                    if b.get("type") == REASONING_DETAILS
                    for d in b.get("details") or []
                ]
                if details:
                    out["reasoning_details"] = details
                messages.append(out)
                continue
            for b in content:
                if b.get("type") == "tool_result":
                    value = b.get("content")
                    if isinstance(value, list):
                        value = "\n".join(x.get("text", "") for x in value if isinstance(x, dict))
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": b["tool_use_id"],
                            "content": str(value or ""),
                        }
                    )
            if any(b.get("type") == "image" for b in content):
                # In their order: a line that says which picture follows stands before it.
                parts = [
                    {"type": "image_url", "image_url": {"url": _image_url(b)}}
                    if b.get("type") == "image"
                    else {"type": "text", "text": b.get("text", "")}
                    for b in content
                    if b.get("type") in ("image", "text")
                ]
                messages.append({"role": "user", "content": parts})
            elif texts:
                messages.append({"role": "user", "content": "\n".join(texts)})
        body: dict[str, Any] = {"model": request["model"], "messages": messages}
        if request.get("tools"):
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t.get("description", ""),
                        "parameters": t.get("input_schema") or {"type": "object"},
                    },
                }
                for t in request["tools"]
            ]
        if request.get("max_tokens"):
            body["max_tokens"] = request["max_tokens"]
        if request.get("reasoning_effort"):  # the task's reasoning level (#291)
            body["reasoning_effort"] = request["reasoning_effort"]
        if isinstance(request.get("reasoning"), dict):  # OpenRouter's form of it
            body["reasoning"] = request["reasoning"]
        return body

    @staticmethod
    def from_openai(data: dict[str, Any]) -> dict[str, Any]:
        import json

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content: list[dict[str, Any]] = []
        if isinstance(message.get("reasoning_details"), list) and message["reasoning_details"]:
            content.append({"type": REASONING_DETAILS, "details": message["reasoning_details"]})
        if message.get("content"):
            content.append({"type": "text", "text": message["content"]})
        for call in message.get("tool_calls") or []:
            fn = call.get("function") or {}
            try:
                arguments = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                arguments = {}
            block = {
                "type": "tool_use",
                "id": call.get("id"),
                "name": fn.get("name"),
                "input": arguments,
            }
            if isinstance(call.get("extra_content"), dict):
                block["extra_content"] = call["extra_content"]
            content.append(block)
        finish = choice.get("finish_reason")
        stop = {"tool_calls": "tool_use", "length": "max_tokens"}.get(finish or "", "end_turn")
        if stop == "end_turn" and any(b["type"] == "tool_use" for b in content):
            # Some providers end a turn with tool calls on "stop": the calls still need
            # running and answering, as in ``ResponsesClient``.
            stop = "tool_use"
        usage = data.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        try:
            prompt = int(usage.get("prompt_tokens") or 0)
            cached = min(prompt, int(details.get("cached_tokens") or 0))
            written = int(usage.get("completion_tokens") or 0)
            # Thinking is billed as output; a provider that leaves it out of
            # completion_tokens (Google) still counts it in total_tokens.
            written = max(written, int(usage.get("total_tokens") or 0) - prompt)
        except (TypeError, ValueError):
            prompt, cached, written = 0, 0, 0
        counted: dict[str, Any] = {
            "input_tokens": prompt - cached,
            "output_tokens": written,
            "cache_read_input_tokens": cached,
        }
        cost = usage.get("cost")
        if isinstance(cost, int | float) and not isinstance(cost, bool) and cost >= 0:
            counted["cost_usd"] = float(cost)  # what the provider charged (OpenRouter)
        return {
            "role": "assistant",
            "content": content,
            "stop_reason": stop,
            # The cached part of the prompt as a cache read (#260), the rest as input.
            "usage": counted,
        }

    def create(self, request: dict[str, Any]) -> dict[str, Any]:
        return self.stream(request, lambda _text: None)

    def stream(
        self,
        request: dict[str, Any],
        on_text: Callable[[str], None],
        stop: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        extra, cache_headers = self.cache_fields()
        headers.update(cache_headers)
        body = {**self.to_openai(request), **extra}
        if self._provider == "openai" and "max_tokens" in body:
            # OpenAI's reasoning models refuse max_tokens; every OpenAI model takes this.
            body["max_completion_tokens"] = body.pop("max_tokens")
        asked = request.get("max_tokens")
        if self._streaming:
            body["stream"] = True
            if self._provider != "local":
                # Without it a streamed answer ends without usage (OpenAI, xAI, Google and
                # OpenRouter all take it); a local server may not know the field.
                body["stream_options"] = {"include_usage": True}
        try:
            if self._streaming:
                response = self._http(
                    self._url, json=body, headers=headers, timeout=(15, 300), stream=True
                )
            else:
                response = self._http(self._url, json=body, headers=headers, timeout=600)
        except self._requests.Timeout as exc:
            # Sent, maybe billed, no answer: its cost is not known, so it counts high.
            raise ModelError(
                "the API did not answer in time",
                retry=True,
                usage=estimate(body, asked),
                cost_unknown=True,
            ) from exc
        except self._requests.RequestException as exc:
            raise ModelError("could not reach the API", retry=True) from exc
        status = getattr(response, "status_code", 200)
        if status in (401, 403):
            raise ModelError(f"the API key was refused ({status})", retry=False)
        if status == 404:
            raise ModelError("the model or endpoint was not found (404)", retry=False)
        said = {}
        if status >= 400:
            try:
                said = refusal(status, response.json(), getattr(response, "headers", None))
            except (ValueError, AttributeError):  # no JSON
                said = refusal(status, None, getattr(response, "headers", None))
        if status == 429:
            raise ModelError("rate limited by the API (429)", retry=True, refused=said)
        if status >= 400:
            text = getattr(response, "text", "")[:200]
            if status == 400 and "tool" in text.lower() and "support" in text.lower():
                raise ModelError(NO_TOOLS, retry=False)
            # A service may say that this call must not be made again: the work may be done.
            # (503 is before any work, whatever it says.)
            done = status >= 500 and status != 503 and _never_again(response)
            raise ModelError(
                f"API error {status}: {text}",
                retry=status >= 500 and not done,
                usage=estimate(body, asked) if done else None,
                cost_unknown=done,
                context=status in (400, 413) and too_long(text),
                refused=said,
            )
        kind = str((getattr(response, "headers", None) or {}).get("content-type") or "")
        try:
            if self._streaming and "event-stream" in kind:
                return self._counted(self._read_stream(response, on_text, stop), body)
            answer = self._counted(self.from_openai(response.json()), body)
        except ModelError as exc:
            if exc.cost_unknown and exc.usage is None:
                exc.usage = estimate(body, asked)
            raise
        except self._requests.RequestException as exc:
            raise ModelError(
                BROKE_OFF, retry=True, usage=estimate(body, asked), cost_unknown=True
            ) from exc
        except (ValueError, AttributeError, KeyError, TypeError, IndexError) as exc:
            # A 200 with an HTML page, an empty body or another shape (seen with local servers).
            raise ModelError(
                f"the API answered in a form that could not be read ({type(exc).__name__})",
                retry=True,
            ) from exc
        for block in answer["content"]:
            if block.get("type") == "text":
                on_text(block["text"])
        return answer

    def _counted(self, answer: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        """The answer, counted high when the provider left out its usage (``with_usage``);
        a local server costs nothing, so its answer stays as it is."""
        return answer if self._provider == "local" else with_usage(answer, body, self._provider)

    @staticmethod
    def _read_stream(
        response, on_text: Callable[[str], None], stop: Callable[[], bool] | None
    ) -> dict[str, Any]:
        """A streamed Chat Completions answer, put together as one ``from_openai`` body."""
        text: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        finish: str | None = None
        usage: dict[str, Any] = {}
        details: list[Any] = []  # OpenRouter's reasoning_details, sent back next turn
        for event in ResponsesClient._events(response):
            if event.get("error"):
                # The status was sent already, so a failure on the way comes as a part.
                raise ModelError(
                    BROKE_OFF,
                    retry=not _never_again(response),
                    cost_unknown=True,
                    refused=refusal(0, event),
                )
            if event.get("usage"):
                usage = event["usage"]
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    text.append(delta["content"])
                    on_text(delta["content"])
                if isinstance(delta.get("reasoning_details"), list):
                    _merge_details(details, delta["reasoning_details"])
                for call in delta.get("tool_calls") or []:
                    found = calls.setdefault(
                        _slot(calls, call), {"id": None, "name": "", "arguments": ""}
                    )
                    fn = call.get("function") or {}
                    found["id"] = call.get("id") or found["id"]
                    found["name"] += fn.get("name") or ""
                    found["arguments"] += fn.get("arguments") or ""
                    if isinstance(call.get("extra_content"), dict):
                        # Google's thought signature; Gemini 3 refuses the next call without it.
                        found["extra_content"] = call["extra_content"]
                finish = choice.get("finish_reason") or finish
            if stop is not None and stop():
                answer = OpenAICompatClient.from_openai(
                    {"choices": [{"message": {"content": "".join(text)}}], "usage": usage}
                )
                return {**answer, "stop_reason": STOPPED}
        message: dict[str, Any] = {"content": "".join(text) or None}
        if details:
            message["reasoning_details"] = details
        if calls:
            message["tool_calls"] = [
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {"name": c["name"], "arguments": c["arguments"]},
                    **({"extra_content": c["extra_content"]} if c.get("extra_content") else {}),
                }
                for _, c in sorted(calls.items())
            ]
        return OpenAICompatClient.from_openai(
            {"choices": [{"message": message, "finish_reason": finish}], "usage": usage}
        )


def _never_again(response: Any) -> bool:
    """Whether the service says that this call must not be repeated by itself."""
    headers = getattr(response, "headers", None) or {}
    return str(headers.get("x-should-retry") or "").lower() == "false"


def _slot(calls: dict[int, dict[str, Any]], call: dict[str, Any]) -> int:
    """Which streamed tool call a piece belongs to: its ``index``. A provider that leaves
    the index out (some send each parallel call whole) gets a new slot whenever a new
    ``id`` arrives, so two calls are never glued together; a piece without index or id
    goes on the last call."""
    index = call.get("index")
    if index is not None and not isinstance(index, bool):
        with contextlib.suppress(TypeError, ValueError):
            return int(index)
    last = max(calls) if calls else -1
    found = call.get("id")
    if last < 0 or (found and calls[last]["id"] not in (None, found)):
        return last + 1
    return last


def _merge_details(into: list[Any], pieces: list[Any]) -> None:
    """Streamed ``reasoning_details`` pieces put together: text fields of the same ``index``
    are joined, other fields (a signature, encrypted data) take the latest value."""
    for piece in pieces:
        if not isinstance(piece, dict):
            continue
        same = next(
            (
                d
                for d in into
                if "index" in piece
                and d.get("index") == piece.get("index")
                and d.get("type") == piece.get("type")
            ),
            None,
        )
        if same is None:
            into.append(dict(piece))
            continue
        for key, value in piece.items():
            if key in ("text", "summary") and isinstance(value, str):
                same[key] = (same.get(key) or "") + value
            elif value is not None:
                same[key] = value


class OpenAIClient:
    """OpenAI with an API key: its newer models (``RESPONSES_ONLY``) call tools through the
    Responses API only, the older ones keep Chat Completions. The model of each request says
    which."""

    RESPONSES_ONLY = re.compile(r"^gpt-(5\.6|[6-9])")
    billing = "api"

    def __init__(self, base_url: str, api_key: str, *, cache_key: str | None = None, http=None):
        self._chat = OpenAICompatClient(base_url, api_key, cache_key=cache_key, http=http)
        self._responses = ResponsesClient(
            base_url,
            lambda rejected=None: api_key,
            http=http,
            namespace=False,
            billing="api",
            cache_key=cache_key,
        )

    def _for(self, request: dict[str, Any]) -> OpenAICompatClient | ResponsesClient:
        newer = self.RESPONSES_ONLY.search(str(request.get("model") or ""))
        return self._responses if newer else self._chat

    def create(self, request: dict[str, Any]) -> dict[str, Any]:
        return self._for(request).create(request)

    def stream(
        self,
        request: dict[str, Any],
        on_text: Callable[[str], None],
        stop: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        return self._for(request).stream(request, on_text, stop)


class ResponsesClient:
    """OpenAI's Responses API with a signed-in ChatGPT account's token (#399), or with an API
    key (``billing="api"``, through ``OpenAIClient``).

    Both routes (the ChatGPT backend, and OpenAI's sharing program) work on
    ``POST {base}/responses`` only, with ``store: false`` and ``stream: true`` on every call,
    the system text as ``instructions`` (system messages are refused) and no
    ``max_output_tokens``. The sharing program wants function tools grouped in a namespace
    (``namespace=True``, developers.openai.com/siwc); the ChatGPT backend wants plain function
    tools and the account headers (``namespace=False``, ``headers``). Like ``OpenAICompatClient``
    it translates the runner's Messages shape both ways: text, tool calls (``function_call``
    and ``function_call_output`` items), the reasoning level and the usage. The answer
    streams; it counts only after ``response.completed``. A refused token is refreshed and
    the call tried once more; a field the provider names as unsupported is left out and the
    call tried once more.
    """

    NAMESPACE = "coach"
    DEADLINE_S = 900.0  # one whole answer, however slowly it streams
    MAX_LINE = 1_000_000  # one server-sent event line, in bytes

    def __init__(
        self,
        base_url: str,
        token: TokenSource,
        *,
        http=None,
        headers: dict[str, str] | None = None,
        namespace: bool = True,
        billing: str = PLAN,
        cache_key: str | None = None,
    ) -> None:
        import requests

        self._extra = dict(headers or {})
        self._namespace = namespace  # False: plain function tools (the ChatGPT backend)
        self._url = base_url.rstrip("/") + "/responses"
        self._token = token
        self._bearer: str | None = None
        self._http = http or requests.post
        self._requests = requests
        self.billing = billing  # "api": an API key, paid per token
        self._cache_key = cache_key

    @classmethod
    def to_responses(cls, request: dict[str, Any], *, namespace: bool = True) -> dict[str, Any]:
        import json

        system = request.get("system") or ""
        if isinstance(system, list):
            system = "\n\n".join(b.get("text", "") for b in system if b.get("type") == "text")
        items: list[dict[str, Any]] = []
        for message in request.get("messages") or []:
            content = message.get("content")
            role = message.get("role")
            if isinstance(content, str):
                items.append({"role": role, "content": content})
                continue
            texts = [b.get("text", "") for b in content if b.get("type") == "text"]
            if role == "assistant":
                if texts and any(texts):
                    items.append({"role": "assistant", "content": "\n".join(texts)})
                for b in content:
                    if b.get("type") == "tool_use":
                        items.append(
                            {
                                "type": "function_call",
                                "call_id": b["id"],
                                "name": b["name"],
                                "arguments": json.dumps(b.get("input") or {}),
                            }
                        )
                continue
            for b in content:
                if b.get("type") == "tool_result":
                    value = b.get("content")
                    if isinstance(value, list):
                        value = "\n".join(x.get("text", "") for x in value if isinstance(x, dict))
                    items.append(
                        {
                            "type": "function_call_output",
                            "call_id": b["tool_use_id"],
                            "output": str(value or ""),
                        }
                    )
            if any(b.get("type") == "image" for b in content):
                # In their order: a line that says which picture follows stands before it.
                parts = [
                    {"type": "input_image", "image_url": _image_url(b)}
                    if b.get("type") == "image"
                    else {"type": "input_text", "text": b.get("text", "")}
                    for b in content
                    if b.get("type") in ("image", "text")
                ]
                items.append({"role": "user", "content": parts})
            elif texts:
                items.append({"role": "user", "content": "\n".join(texts)})
        body: dict[str, Any] = {
            "model": request["model"],
            "input": items,
            "store": False,
            "stream": True,
        }
        if system:
            body["instructions"] = system
        if request.get("tools"):
            functions = [
                {
                    "type": "function",
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema") or {"type": "object"},
                    "strict": False,
                }
                for t in request["tools"]
            ]
            body["tools"] = (
                [
                    {
                        "type": "namespace",
                        "name": cls.NAMESPACE,
                        "description": "Tools to read and write the athlete's data.",
                        "tools": functions,
                    }
                ]
                if namespace
                else functions
            )
        if request.get("reasoning_effort"):  # the task's reasoning level (#291)
            body["reasoning"] = {"effort": request["reasoning_effort"]}
        return body

    @classmethod
    def from_responses(cls, data: dict[str, Any]) -> dict[str, Any]:
        """The final response (``response.completed``) in the runner's Messages shape."""
        import json

        content: list[dict[str, Any]] = []
        for item in data.get("output") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "message":
                text = "".join(
                    part.get("text", "")
                    for part in item.get("content") or []
                    if isinstance(part, dict) and part.get("type") == "output_text"
                )
                if text:
                    content.append({"type": "text", "text": text})
            elif item.get("type") == "function_call":
                try:
                    arguments = json.loads(item.get("arguments") or "{}")
                except ValueError:
                    arguments = {}
                name = str(item.get("name") or "")
                # A call from the namespace may come back qualified with its name.
                name = name.removeprefix(f"{cls.NAMESPACE}.")
                content.append(
                    {
                        "type": "tool_use",
                        "id": item.get("call_id") or item.get("id"),
                        "name": name,
                        "input": arguments if isinstance(arguments, dict) else {},
                    }
                )
        incomplete = (data.get("incomplete_details") or {}).get("reason")
        if any(b["type"] == "tool_use" for b in content):
            stop = "tool_use"
        elif data.get("status") == "incomplete" and incomplete == "max_output_tokens":
            stop = "max_tokens"
        else:
            stop = "end_turn"
        usage = data.get("usage") or {}
        details = usage.get("input_tokens_details") or {}
        try:
            prompt = int(usage.get("input_tokens") or 0)
            cached = min(prompt, int(details.get("cached_tokens") or 0))
            output = int(usage.get("output_tokens") or 0)
        except (TypeError, ValueError):
            prompt, cached, output = 0, 0, 0
        return {
            "role": "assistant",
            "content": content,
            "stop_reason": stop,
            "usage": {
                "input_tokens": prompt - cached,
                "output_tokens": output,
                "cache_read_input_tokens": cached,
            },
        }

    @staticmethod
    def _error(status: int, body: Any, headers: Any = None) -> ModelError:
        """A refused call as a plain sentence; the plan's own limits get their own."""
        found = ResponsesClient._plain(status, body)
        found.refused = refusal(status, body, headers)
        return found

    @staticmethod
    def _plain(status: int, body: Any) -> ModelError:
        error = body.get("error") if isinstance(body, dict) else None
        error = error if isinstance(error, dict) else {}
        code = str(error.get("code") or "")
        if "usage_limit_reached" in (code, error.get("type")) or code in LIMIT_CODES:
            return ModelError(PLAN_LIMIT, retry=False)
        if code in ("subscription_sharing_user_not_eligible", "subscription_sharing_invalid_user"):
            return ModelError(PLAN_NOT_ELIGIBLE, retry=False)
        if code.startswith("subscription_sharing_") and code.endswith("_unavailable"):
            return ModelError(PLAN_UNAVAILABLE, retry=True)
        if status in (401, 403):
            return ModelError(f"the sign-in was refused ({status})", retry=False)
        if status == 404:
            return ModelError("the model or endpoint was not found (404)", retry=False)
        if status == 429:
            return ModelError("rate limited by the API (429)", retry=True)
        if status == 400 and "tool" in code and "support" in code:
            return ModelError(NO_TOOLS, retry=False)
        label = f" ({code})" if code.replace("_", "").isalnum() else ""
        full = status in (400, 413) and too_long(f"{code} {error.get('message') or ''}")
        return ModelError(
            f"API error {status}{label}", retry=status >= 500 or status == 0, context=full
        )

    @classmethod
    def _lines(cls, response) -> Any:
        """The lines of the stream, refusing one longer than ``MAX_LINE`` and a stream that
        runs past ``DEADLINE_S``."""
        import time

        deadline = time.monotonic() + cls.DEADLINE_S
        buffer = b""
        for chunk in response.iter_content(chunk_size=16384):
            buffer += chunk.encode() if isinstance(chunk, str) else chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                if len(line) > cls.MAX_LINE or time.monotonic() > deadline:
                    raise ModelError(BROKE_OFF, retry=True)
                yield line.rstrip(b"\r").decode("utf-8", "replace")
            if len(buffer) > cls.MAX_LINE or time.monotonic() > deadline:
                raise ModelError(BROKE_OFF, retry=True)
        if buffer:
            yield buffer.decode("utf-8", "replace")

    @classmethod
    def _events(cls, response) -> Any:
        """The server-sent events of a streamed answer, as dicts."""
        import json

        for line in cls._lines(response):
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                event = json.loads(payload)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event

    def create(self, request: dict[str, Any]) -> dict[str, Any]:
        return self.stream(request, lambda _text: None)

    def stream(
        self,
        request: dict[str, Any],
        on_text: Callable[[str], None],
        stop: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        body = self.to_responses(request, namespace=self._namespace)
        if self._cache_key:
            body["prompt_cache_key"] = self._cache_key
        dropped = False
        refreshed = self.billing != PLAN  # an API key has nothing to refresh
        while True:
            if self._bearer is None:
                self._bearer = self._signed_in(None)
            headers = {
                **self._extra,
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Authorization": f"Bearer {self._bearer}",
            }
            try:
                response = self._http(
                    self._url,
                    json=body,
                    headers=headers,
                    timeout=(15, 300),
                    stream=True,
                    allow_redirects=False,  # the token goes to this address only
                )
            except self._requests.RequestException as exc:
                if self.billing != PLAN and isinstance(exc, self._requests.ReadTimeout):
                    raise self._lost("the API did not answer in time", body) from exc
                raise ModelError("could not reach the API", retry=True) from exc
            status = getattr(response, "status_code", 200)
            if status == 401 and not refreshed:
                refreshed = True
                self._close(response)
                self._bearer = self._signed_in(self._bearer)
                continue
            if status >= 300:
                try:
                    found = response.json()
                except (ValueError, AttributeError):
                    found = {}
                error = found.get("error") if isinstance(found, dict) else None
                param = str((error or {}).get("param") or "") if isinstance(error, dict) else ""
                code = str((error or {}).get("code") or "") if isinstance(error, dict) else ""
                top = param.split(".")[0]
                if (
                    code == "subscription_sharing_unsupported_capability"
                    and top in body
                    and top not in ("model", "input", "store", "stream")
                    and not dropped
                ):
                    dropped = True  # leave the field out that the plan path does not take
                    body.pop(top)
                    continue
                self._close(response)
                if status in (401, 403) and self.billing != PLAN:
                    raise ModelError(f"the API key was refused ({status})", retry=False)
                raise self._error(status, found, getattr(response, "headers", None))
            try:
                answer = self._read(response, on_text, stop)
            except ModelError as exc:
                # The answer had started, so it may be billed: count it high when the
                # provider does not say what it used.
                if self.billing != PLAN and not _reported(exc.usage):
                    exc.usage, exc.cost_unknown = estimate(body, None), True
                raise
            except self._requests.RequestException as exc:
                if self.billing != PLAN:
                    raise self._lost(BROKE_OFF, body) from exc
                raise ModelError(BROKE_OFF, retry=True) from exc
            finally:
                self._close(response)
            # Paid per token: an answer without usage (stopped halfway) counts high.
            return answer if self.billing == PLAN else with_usage(answer, body, "openai")

    @staticmethod
    def _lost(message: str, body: dict[str, Any]) -> ModelError:
        """A paid call without an answer: its cost is not known, so it counts high."""
        return ModelError(message, retry=True, usage=estimate(body, None), cost_unknown=True)

    @staticmethod
    def _close(response) -> None:
        close = getattr(response, "close", None)
        if callable(close):
            close()

    def _signed_in(self, rejected: str | None) -> str:
        try:
            return self._token(rejected=rejected)
        except ValueError as exc:  # OAuthError: no link, a refused refresh, or unreachable
            raise token_failure(exc) from exc

    def _read(self, response, on_text, stop) -> dict[str, Any]:
        texts: list[str] = []
        for event in self._events(response):
            kind = event.get("type")
            if kind == "response.output_text.delta":
                delta = str(event.get("delta") or "")
                texts.append(delta)
                if delta:
                    on_text(delta)
                if stop is not None and stop():
                    self._close(response)
                    text = "".join(texts)
                    content = [{"type": "text", "text": text}] if text else []
                    return {
                        "role": "assistant",
                        "content": content,
                        "stop_reason": STOPPED,
                        "usage": {},
                    }
            elif kind == "response.completed":
                return self.from_responses(event.get("response") or {})
            elif kind == "response.incomplete":
                found = event.get("response") or {}
                if (found.get("incomplete_details") or {}).get("reason") == "max_output_tokens":
                    return self.from_responses(found)
                raise ModelError(BROKE_OFF, retry=True, usage=_usage_of(found))
            elif kind in ("response.failed", "error"):
                found = event.get("response") or {}
                error = (
                    found.get("error") if kind == "response.failed" else event.get("error", event)
                )
                failed = self._error(0, {"error": error if isinstance(error, dict) else {}})
                failed.usage = _usage_of(found)
                raise failed
        raise ModelError(BROKE_OFF, retry=True)


def _usage_of(response: dict[str, Any]) -> dict[str, Any] | None:
    usage = response.get("usage")
    if not isinstance(usage, dict):
        return None
    return ResponsesClient.from_responses({"usage": usage})["usage"]
