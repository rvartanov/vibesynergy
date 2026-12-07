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
from collections.abc import Callable
from typing import Any, Protocol

NO_TOOLS = "this model cannot use tools; the AI coach needs a model that can (pick another)"


# What the harness may use when the provider has it. Only ``tool_use`` is required (the
# output contract is checked at the write, whatever the model); the rest makes a run
# cheaper or better and is left out of the request when the provider lacks it (#96).
OPTIONAL = ("thinking", "effort", "prompt_cache")


def capabilities(provider: str, model: str) -> set[str]:
    """What a model can do, as far as the harness knows before calling it. Every provider
    here speaks tool use; a local model that cannot is caught on its first reply
    (``NO_TOOLS``). Prompt caching with breakpoints exists in the Messages format only. Which
    reasoning a model takes is ``catalog.reasoning`` (#291), not this."""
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
        out["reasoning_effort"] = reasoning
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
    "xai": ("conversation_id",),
    "local": ("server_hints",),
}


class ModelError(Exception):
    """A call failed. ``retry`` says whether trying again later can help; ``usage`` is what
    a call that broke off mid-stream had spent (the response's ``usage`` form), or None."""

    def __init__(self, message: str, *, retry: bool, usage: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.retry = retry
        self.usage = usage


class ModelClient(Protocol):
    def create(self, request: dict[str, Any]) -> dict[str, Any]: ...


class AnthropicClient:
    def __init__(self, api_key: str) -> None:
        import anthropic

        self._sdk = anthropic
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=600.0)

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
        if found is None:
            return {"role": "assistant", "content": [], "stop_reason": STOPPED, "usage": {}}
        return found if isinstance(found, dict) else found.to_dict()

    def _call(self, fn: Callable[[], Any]) -> Any:
        sdk = self._sdk
        try:
            return fn()
        except (sdk.AuthenticationError, sdk.PermissionDeniedError) as exc:
            raise ModelError(f"the API key was refused ({exc.status_code})", retry=False) from exc
        except sdk.NotFoundError as exc:
            raise ModelError("the model or endpoint was not found (404)", retry=False) from exc
        except sdk.RateLimitError as exc:
            raise ModelError("rate limited by the API (429)", retry=True) from exc
        except sdk.BadRequestError as exc:
            message = f"the API refused the request (400): {exc.message}"
            raise ModelError(message, retry=False) from exc
        except sdk.APIStatusError as exc:
            retry = exc.status_code >= 500 or exc.status_code in (408, 409)
            raise ModelError(f"API error {exc.status_code}", retry=retry) from exc
        except sdk.APIConnectionError as exc:
            raise ModelError("could not reach the API", retry=True) from exc


STOPPED = "stopped"  # the athlete stopped the answer (the chat's stop button)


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
    """OpenAI's Chat Completions format: OpenAI, xAI and local servers (Ollama, LM Studio,
    vLLM) speak it. The runner keeps talking in Anthropic's Messages shape; this client
    translates the request (system, messages with tool_use / tool_result, tools) and the
    answer (text, tool_calls, finish_reason, usage) both ways. The reasoning level goes as
    ``reasoning_effort`` where the model takes it (#291); Claude's thinking settings, cache
    hints and thinking blocks have no counterpart and are left out.

    Prompt caching (#260): these providers cache an identical start of the request on their
    own; the runner keeps that start stable. On top, per provider: OpenAI gets
    ``prompt_cache_key`` (``cache_key``) so the calls land on the same cache; xAI gets the
    ``x-grok-conv-id`` header with the same key; a local server gets ``cache_prompt``
    (llama.cpp) and ``keep_alive`` (Ollama) only when ``local_hints`` is on, because a
    server that does not know them may refuse the request."""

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
    ) -> None:
        import requests

        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = api_key
        self._http = http or requests.post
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
                    }
                    for b in content
                    if b.get("type") == "tool_use"
                ]
                out: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts) or None}
                if calls:
                    out["tool_calls"] = calls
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
            if texts:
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
        return body

    @staticmethod
    def from_openai(data: dict[str, Any]) -> dict[str, Any]:
        import json

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content: list[dict[str, Any]] = []
        if message.get("content"):
            content.append({"type": "text", "text": message["content"]})
        for call in message.get("tool_calls") or []:
            fn = call.get("function") or {}
            try:
                arguments = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                arguments = {}
            content.append(
                {
                    "type": "tool_use",
                    "id": call.get("id"),
                    "name": fn.get("name"),
                    "input": arguments,
                }
            )
        finish = choice.get("finish_reason")
        stop = {"tool_calls": "tool_use", "length": "max_tokens"}.get(finish or "", "end_turn")
        usage = data.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        try:
            prompt = int(usage.get("prompt_tokens") or 0)
            cached = min(prompt, int(details.get("cached_tokens") or 0))
        except (TypeError, ValueError):
            prompt, cached = 0, 0
        return {
            "role": "assistant",
            "content": content,
            "stop_reason": stop,
            # The cached part of the prompt as a cache read (#260), the rest as input.
            "usage": {
                "input_tokens": prompt - cached,
                "output_tokens": usage.get("completion_tokens", 0),
                "cache_read_input_tokens": cached,
            },
        }

    def create(self, request: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        extra, cache_headers = self.cache_fields()
        headers.update(cache_headers)
        body = {**self.to_openai(request), **extra}
        if self._provider == "openai" and "max_tokens" in body:
            # OpenAI's reasoning models refuse max_tokens; every OpenAI model takes this.
            body["max_completion_tokens"] = body.pop("max_tokens")
        try:
            response = self._http(self._url, json=body, headers=headers, timeout=600)
        except self._requests.RequestException as exc:
            raise ModelError("could not reach the API", retry=True) from exc
        status = getattr(response, "status_code", 200)
        if status in (401, 403):
            raise ModelError(f"the API key was refused ({status})", retry=False)
        if status == 404:
            raise ModelError("the model or endpoint was not found (404)", retry=False)
        if status == 429:
            raise ModelError("rate limited by the API (429)", retry=True)
        if status >= 400:
            text = getattr(response, "text", "")[:200]
            if status == 400 and "tool" in text.lower() and "support" in text.lower():
                raise ModelError(NO_TOOLS, retry=False)
            raise ModelError(f"API error {status}: {text}", retry=status >= 500)
        try:
            return self.from_openai(response.json())
        except (ValueError, AttributeError, KeyError, TypeError, IndexError) as exc:
            # A 200 with an HTML page, an empty body or another shape (seen with local servers).
            raise ModelError(
                f"the API answered in a form that could not be read ({type(exc).__name__})",
                retry=True,
            ) from exc
