"""Work that every test repeats with the same outcome, done once per test process (#951).

Signatures of endpoints and MCP tools:

Nearly every test of the portal, the chat or the MCP server builds its own app on its own
database: some 400 endpoints and 160 tools, each with new functions that hold that database.
FastAPI and the MCP library then read every signature again and build its validators, which was
a third of the work of the whole test run. The functions differ per app, but the code behind
them, and so the outcome, does not. The outcome is kept per code object and handed out with
the new function in it.

An outcome is only used again when the annotations and defaults are the same too. An endpoint
with dependencies is never kept, because those can hold a database of their own.

TOML: the plan builder reads the method articles from the database for every draft, and parsing
the same text again took a quarter of the plan audit. Each reader still gets objects of its own.
"""

from __future__ import annotations

import copy
import dataclasses
import inspect
import pickle
import tomllib
from collections.abc import Callable
from typing import Any

import pytest


def _signature(fn: Callable[..., Any]) -> tuple[Any, Any] | None:
    """The code behind ``fn`` and what else decides its signature; None when that is unknown."""
    inner = inspect.unwrap(fn)
    code = getattr(inner, "__code__", None)
    if code is None or getattr(inner, "__self__", None) is not None:
        return None
    rest = (inner.__annotations__, repr(inner.__defaults__), repr(inner.__kwdefaults__))
    return code, rest


def _keep_tools(patch: pytest.MonkeyPatch) -> None:
    from mcp.server.mcpserver.tools.base import Tool

    build = Tool.from_function.__func__
    kept: dict[Any, tuple[Any, Tool]] = {}

    def from_function(cls: type[Tool], fn: Callable[..., Any], **options: Any) -> Tool:
        signature = _signature(fn)
        if cls is not Tool or signature is None:
            return build(cls, fn, **options)
        code, rest = signature
        rest = (*rest, fn.__name__, fn.__doc__, options)
        known = kept.get(code)
        if known is None or known[0] != rest:
            known = kept[code] = (rest, build(cls, fn, **options))
        tool = known[1].model_copy(update={"fn": fn})
        tool.parameters = copy.deepcopy(tool.parameters)
        return tool

    patch.setattr(Tool, "from_function", classmethod(from_function))


def _keep_endpoints(patch: pytest.MonkeyPatch) -> None:
    from fastapi import routing

    build = routing._build_dependant_with_parameterless_dependencies
    field = routing.create_model_field
    kept: dict[Any, tuple[Any, Any]] = {}
    fields: dict[Any, Any] = {}

    def dependant(*, path: str, call: Callable[..., Any], dependencies: Any) -> Any:
        signature = _signature(call)
        if dependencies or signature is None:
            return build(path=path, call=call, dependencies=dependencies)
        code, rest = signature
        known = kept.get((path, code))
        if known is None or known[0] != rest:
            made = build(path=path, call=call, dependencies=dependencies)
            if made[0].dependencies:
                return made
            known = kept[path, code] = (rest, made)
        found, body, embed = known[1]
        return dataclasses.replace(found, call=call, dependencies=[]), list(body), embed

    def create_model_field(name: str, type_: Any, **options: Any) -> Any:
        try:
            key = (name, type_, *sorted(options.items()))
            if key not in fields:
                fields[key] = field(name=name, type_=type_, **options)
        except TypeError:  # something that cannot be a key
            return field(name=name, type_=type_, **options)
        return fields[key]

    patch.setattr(routing, "_build_dependant_with_parameterless_dependencies", dependant)
    patch.setattr(routing, "create_model_field", create_model_field)


def _keep_toml(patch: pytest.MonkeyPatch) -> None:
    parse = tomllib.loads
    kept: dict[str, bytes] = {}

    def loads(text: str, /, **options: Any) -> dict[str, Any]:
        if options or type(text) is not str:
            return parse(text, **options)
        if text not in kept:
            kept[text] = pickle.dumps(parse(text), pickle.HIGHEST_PROTOCOL)
        return pickle.loads(kept[text])

    patch.setattr(tomllib, "loads", loads)


def install(patch: pytest.MonkeyPatch) -> None:
    _keep_tools(patch)
    _keep_endpoints(patch)
    _keep_toml(patch)
