"""Guards for a tool loop of the AI coach (#382 step 3c), shared by the chat and the
scheduled runs: no token limits of our own, but no loops and no half outputs.

``response_limit`` is what one response may write: the model's own output limit (from its
provider's list, or learnt from a refusal that names it), never a cap of ours, and never
more than the context window has left where that is known. ``create`` makes a call and
learns such a refusal. ``LoopGuard`` watches a loop's rounds by what they change: the same
call with the same answer again, the same error again, or rounds in a row that change no
state and read nothing new end the loop. Text never counts as progress, and tool results
are compared without their volatile fields (times, durations, the id of the write itself).
``drop_thinking`` keeps a loop going when its system prompt or tools changed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from vibesynergy.coach_runner import catalog
from vibesynergy.coach_runner.model import (
    ASK_OUTPUT,
    REASONING_DETAILS,
    ModelError,
    accepted_limit,
)
from vibesynergy.coach_runner.tools import REPEATED_META

SAME_CALL_LIMIT = 3  # the same call with the same answer this many times
SAME_ERROR_LIMIT = 3  # the same tool error this many times
IDLE_ROUNDS_LIMIT = 5  # this many tool rounds in a row that change nothing
CONTINUATIONS_LIMIT = 3  # a text cut at the model's limit goes on at most this often
CUTS_LIMIT = 3  # tool calls cut at the model's limit in a row
# Room kept free in the context window beside the estimate of what is sent.
CONTEXT_MARGIN = 2_000
PICTURE_TOKENS = 5_000  # a page of a scan, the largest picture the chat sends

# The output limit a model gave in a refusal, per (provider, model): used from then on.
_LEARNT: dict[tuple[str, str], int] = {}

# Fields of a tool result that differ between two calls that change nothing.
_VOLATILE = frozenset(
    {
        "timestamp",
        "time",
        "now",
        "duration",
        "duration_ms",
        "elapsed",
        "elapsed_ms",
        "seconds",
        "took_ms",
        "run_id",
        "audit_id",
        "revision_id",
        "change_id",
        "undo",
        "undo_id",
        "request_id",
        "version",
        "versions",
        "cost_usd",
    }
)
_TOP_VOLATILE = frozenset({"id"})  # the id of the write itself, on the top level only
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?")


def response_limit(rt, provider: str, model: str, *, context_left: int | None = None) -> int | None:
    """The most one response may write: the model's own limit, else the most the Messages
    API client asks (it needs a number; the OpenAI format then sends none and the
    provider's own maximum holds); within what the context window has left, when known."""
    limit = _LEARNT.get((provider, model)) or catalog.output_limit(rt, provider, model)
    if limit is None and provider == "anthropic":
        limit = ASK_OUTPUT
    if context_left is not None and context_left > 0:
        limit = min(limit, context_left) if limit else context_left
    return limit


def _tokens(messages: Any) -> int:
    """A high estimate of what messages take: a picture by its size on screen, not by the
    length of its data (#1014)."""
    pictures = 0

    def bare(value: Any) -> Any:
        nonlocal pictures
        if isinstance(value, list):
            return [bare(v) for v in value]
        if not isinstance(value, dict):
            return value
        if value.get("type") == "image":
            pictures += 1
            return None
        return {k: bare(v) for k, v in value.items()}

    return len(json.dumps(bare(messages), default=str)) // 3 + pictures * PICTURE_TOKENS


def context_left(rt, provider: str, model: str, last_read: int, messages: Any) -> int | None:
    """What the context window has left for the answer: its size from the provider's
    list, less what the last call read and an estimate of what came after it. None when
    the window's size is not known."""
    window = catalog.context_limit(rt, provider, model)
    if not window:
        return None
    sent = last_read or _tokens(messages)
    return max(1_000, window - sent - CONTEXT_MARGIN)


def create(
    call: Callable[[dict[str, Any]], dict[str, Any]],
    request: dict[str, Any],
    key: tuple[str, str],
) -> dict[str, Any]:
    """One model call; a refusal that names the model's output limit is learnt and the
    call made again with that limit."""
    try:
        return call(request)
    except ModelError as exc:
        limit = accepted_limit(exc)
        asked = request.get("max_tokens")
        if not limit or not asked or limit >= asked:
            raise
        _LEARNT[key] = limit
        again = {**request, "max_tokens": limit}
        budget = (again.get("thinking") or {}).get("budget_tokens")
        if budget and budget >= limit:
            again.pop("thinking")  # a thinking budget must stay below max_tokens
        return call(again)


def fit_thinking(request: dict[str, Any]) -> None:
    """A thinking budget must stay below max_tokens; without room for it, none."""
    budget = (request.get("thinking") or {}).get("budget_tokens")
    cap = request.get("max_tokens")
    if budget and cap and budget >= cap:
        request.pop("thinking")


def drop_thinking(messages: list[dict[str, Any]], request: dict[str, Any]) -> None:
    """Take the model's earlier thinking out of ``messages``, in place, after the system
    prompt or the tools changed inside a tool loop. A thinking block is signed together with
    everything before it, so with another prefix the provider refuses the request ("bound to
    a different conversation"). All of it goes, never a part: a gap is refused too. Two kinds
    stay, because they are not bound to the prefix and the next call needs them: the thinking
    of a model on a thinking budget, and another maker's reasoning details."""
    if (request.get("thinking") or {}).get("type") == "enabled":
        return
    gone = {"thinking", "redacted_thinking"}
    if str(request.get("model") or "").startswith("anthropic/"):  # as OpenRouter names them
        gone.add(REASONING_DETAILS)
    for n, message in enumerate(messages):
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            continue
        kept = [b for b in content if b.get("type") not in gone]
        if len(kept) < len(content):
            # A response cut off while it was still thinking holds nothing else.
            messages[n] = {**message, "content": kept or [{"type": "text", "text": "…"}]}


def _stable(value: Any, top: bool = False) -> Any:
    if isinstance(value, dict):
        return {
            k: _stable(v)
            for k, v in sorted(value.items())
            if k not in _VOLATILE
            and not str(k).endswith("_at")
            and not (top and k in _TOP_VOLATILE)
        }
    if isinstance(value, list):
        return [_stable(v) for v in value]
    if isinstance(value, str):
        return _STAMP.sub("", value)
    return value


def stable(text: Any) -> str:
    """A tool result without its volatile fields, to compare two results by what they say."""
    raw = str(text)
    try:
        found = json.loads(raw)
    except ValueError:
        return _STAMP.sub("", raw).strip()
    meta = found.get("meta") if isinstance(found, dict) else None
    if isinstance(meta, dict):  # given once per run, so a repeat of the call lacks it
        found["meta"] = {k: v for k, v in meta.items() if k not in REPEATED_META}
    return json.dumps(_stable(found, top=True), sort_keys=True, default=str)


class LoopGuard:
    """Watches the rounds of one tool loop. ``is_write`` tells a tool that changes state
    from one that reads; ``state`` (optional) gives a fingerprint of the state the loop
    works on (the content of the plan concept it builds), read before and after a round.

    Progress in a round is a real change: the state's fingerprint changed, a write that was
    not made before (another tool or other arguments) succeeded, or a read gave an answer
    not seen before in the loop. Text is never progress. ``tool`` and ``end_round`` return
    the name of the guard that ends the loop, or None."""

    def __init__(
        self,
        is_write: Callable[[str], bool],
        state: Callable[[], Any] | None = None,
    ) -> None:
        self._is_write = is_write
        self._state = state
        self._calls: dict[tuple[str, str], tuple[int, str]] = {}
        self._errors: dict[tuple[str, str], int] = {}
        self._writes: set[tuple[str, str]] = set()
        self._facts: set[str] = set()
        self._before: Any = None
        self._progress = False
        self.idle = 0
        self.cuts = 0

    @property
    def wrote(self) -> bool:
        """A write succeeded in this loop: what it made stands, so the loop is never run
        again as a whole."""
        return bool(self._writes)

    def start_round(self) -> None:
        self._progress = False
        self._before = self._state() if self._state is not None else None

    def tool(self, name: str, arguments: Any, text: Any, is_error: bool) -> str | None:
        args = json.dumps(arguments, sort_keys=True, default=str)
        answer = stable(text)
        key = (name, args)
        count, before = self._calls.get(key, (0, None))
        count = count + 1 if before == answer else 1
        self._calls[key] = (count, answer)
        if is_error:
            wrong = (name, answer[:500])
            self._errors[wrong] = self._errors.get(wrong, 0) + 1
            if self._errors[wrong] >= SAME_ERROR_LIMIT:
                return "same_error"
        elif self._is_write(name):
            if key not in self._writes:
                self._writes.add(key)
                self._progress = True
        elif answer not in self._facts:
            self._facts.add(answer)
            self._progress = True
        if count >= SAME_CALL_LIMIT:
            return "same_call"
        return None

    def end_round(self) -> str | None:
        if self._state is not None and self._state() != self._before:
            self._progress = True
        self.idle = 0 if self._progress else self.idle + 1
        if self.idle >= IDLE_ROUNDS_LIMIT:
            return "no_progress"
        return None
