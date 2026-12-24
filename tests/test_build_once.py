"""tests/build_once.py: what is worked out once per process still belongs to each app alone."""

from __future__ import annotations

import tomllib

from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.server.mcpserver.tools.base import Tool


def _app(name: str, limit: int = 5) -> TestClient:
    app = FastAPI()

    @app.get("/{item}")
    def read(item: str, count: int = limit) -> dict[str, str | int]:
        return {"app": name, "item": item, "count": count}

    return TestClient(app)


def test_two_apps_from_the_same_code_answer_for_themselves() -> None:
    first, second, other = _app("a"), _app("b"), _app("c", limit=9)
    assert first.get("/x?count=2").json() == {"app": "a", "item": "x", "count": 2}
    assert second.get("/y").json() == {"app": "b", "item": "y", "count": 5}
    assert other.get("/z").json()["count"] == 9  # another default is another signature
    assert first.get("/x?count=many").status_code == 422


def _tool(name: str, **options: str) -> Tool:
    def which(day: int) -> str:
        """Which app this is."""
        return f"{name}{day}"

    return Tool.from_function(which, **options)


def test_a_tool_keeps_its_own_function_and_schema() -> None:
    first, second = _tool("a"), _tool("b")
    assert (first.fn(1), second.fn(2)) == ("a1", "b2")
    first.parameters["properties"].clear()
    assert "day" in second.parameters["properties"]
    assert "day" in _tool("c").parameters["properties"]
    assert _tool("d", description="Another text.").description == "Another text."


def test_each_reader_of_the_same_toml_gets_its_own_objects() -> None:
    first, second = tomllib.loads("a = [1]"), tomllib.loads("a = [1]")
    first["a"].append(2)
    assert second == {"a": [1]}
