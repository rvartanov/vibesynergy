"""Lab results (#219): store, change, delete, undo, the MCP tools and their rights, and that
the values stay out of SQL, the audit log and everything that publishes. Made-up values."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import anyio
import pytest
from mcp import Client
from sqlalchemy import select

from vibesynergy.coach_runner import context
from vibesynergy.core.timeutil import today_in
from vibesynergy.mcp import scopes
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import lab_results, publication_insight, sql
from vibesynergy.store.schema import audit_log, daily_metric, lab_result_change

TODAY = date(2026, 3, 16)
DAY = date(2026, 3, 2)
BOTH = frozenset({"lab.read", "lab.write"})


def _add(engine, **kwargs):
    base = {"day": DAY, "test": "ferritin", "value": 41.5, "author": "user", "today": TODAY}
    return lab_results.add(engine, **{**base, **kwargs})


def _call(rt, granted: frozenset[str], tool: str, **arguments):
    async def go():
        tokens = set_connection("pat:lab", scopes=granted, label="Lab app")
        try:
            async with Client(build_server(rt)) as client:
                return await client.call_tool(tool, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _data(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)["data"]


def test_add_change_delete_and_undo(runtime) -> None:
    engine = runtime.engine
    saved = _add(engine, ref_low=50, ref_high=200)
    assert saved["unit"] == "µg/L" and saved["outside"] == "low" and saved["name"] == "Ferritin"
    assert _add(engine)["already_stored"] is True

    changed = lab_results.change(
        engine, saved["id"], value="55,5", clear=("ref_high",), author="user", today=TODAY
    )
    assert changed["value"] == 55.5 and changed["ref_high"] is None and changed["outside"] is None
    assert lab_results.undo(engine, saved["id"], author="user")["value"] == 41.5

    assert lab_results.delete(engine, saved["id"], author="user")["deleted"]
    assert lab_results.results(engine) == []
    with pytest.raises(ValueError, match="deleted"):
        lab_results.delete(engine, saved["id"], author="user")
    assert lab_results.undo(engine, saved["id"], author="user")["ref_high"] == 200

    with engine.connect() as conn:
        actions = [
            r.action
            for r in conn.execute(select(lab_result_change).order_by(lab_result_change.c.id))
        ]
    assert actions == ["add", "change", "undo", "delete", "undo"]


def test_undoing_the_add_takes_the_result_away(runtime) -> None:
    saved = _add(runtime.engine)
    assert lab_results.undo(runtime.engine, saved["id"], author="user")["deleted"]
    assert lab_results.results(runtime.engine) == []


@pytest.mark.parametrize(
    "wrong",
    [
        {"day": TODAY + timedelta(days=1)},
        {"value": "none"},
        {"value": float("nan")},
        {"ref_low": 5, "ref_high": 1},
        {"test": " "},
        {"test": "Made-up marker"},  # no usual unit for a test of its own
    ],
)
def test_input_is_checked(runtime, wrong) -> None:
    with pytest.raises(ValueError):
        _add(runtime.engine, **wrong)


def test_own_test_names_and_the_latest_outside_range(runtime) -> None:
    engine = runtime.engine
    _add(engine, test="Made-up marker", unit="U/L", value=9, ref_high=5)
    _add(engine, day=DAY - timedelta(days=30), value=10, ref_low=50)
    _add(engine, value=80, ref_low=50)  # the later one is inside: no signal for ferritin
    assert len(lab_results.results(engine, test="made-up MARKER")) == 1
    found = lab_results.outside_range(engine, TODAY)
    assert [(f["name"], f["outside"]) for f in found] == [("Made-up marker", "high")]
    assert lab_results.outside_range(engine, DAY - timedelta(days=1))[0]["name"] == "Ferritin"


def test_the_rights_are_opt_in_and_separate_from_read(runtime) -> None:
    assert {"lab.read", "lab.write"} <= scopes.OPT_IN_SCOPES
    assert not {"lab.read", "lab.write"} & set(scopes.expand_scopes([scopes.LEGACY_SCOPE]))
    everything_else = frozenset(scopes.SCOPES) - BOTH
    assert _call(runtime, everything_else, "vibesynergy_lab_results").is_error
    refused = _call(
        runtime, everything_else, "vibesynergy_lab_result_set", test="ferritin", value=1
    )
    assert refused.is_error
    assert lab_results.results(runtime.engine) == []


def test_mcp_write_and_read(runtime) -> None:
    today = today_in(runtime.settings.timezone).isoformat()
    tool = "vibesynergy_lab_result_set"
    saved = _data(
        _call(runtime, BOTH, tool, test="Ferritin", value=12.25, ref_low=30, note="made up")
    )
    assert saved["date"] == today and saved["outside"] == "low"
    _data(_call(runtime, BOTH, tool, id=saved["id"], value=33.75))
    found = _data(_call(runtime, BOTH, "vibesynergy_lab_results", test="ferritin"))
    assert [r["value"] for r in found["results"]] == [33.75]
    assert _data(_call(runtime, BOTH, tool, id=saved["id"], delete=True))["deleted"]
    assert _data(_call(runtime, BOTH, tool, id=saved["id"], undo=True))["value"] == 33.75

    with runtime.engine.connect() as conn:
        rows = conn.execute(select(audit_log).where(audit_log.c.scope.in_(tuple(BOTH)))).all()
        kept = json.dumps([r.detail for r in rows])
        assert conn.execute(select(daily_metric)).first() is None  # never a metric
    assert rows
    for private in ("12.25", "33.75", "made up", "erritin"):
        assert private not in kept


def test_the_sql_tool_cannot_read_lab_results(runtime) -> None:
    _add(runtime.engine)
    for table in ("lab_result", "lab_result_change"):
        with pytest.raises(ValueError):
            sql.run(Path(runtime.engine.url.database), f"SELECT * FROM {table}")


def test_only_the_tools_and_the_coach_use_the_results() -> None:
    """Nothing that publishes, shares or pushes to another service may import them."""
    root = Path(lab_results.__file__).parents[1]
    users = {
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if "migrations" not in path.parts
        and any(word in path.read_text() for word in ("lab_results", "lab_result,"))
    }
    assert users <= {
        # The names of the tools: the chat reads them, never while it writes public text.
        "coach_runner/chat.py",
        "coach_runner/chat_tools.py",
        # Only the tool's name, to leave out an answer that used it.
        "query/chat.py",
        "coach_runner/context.py",
        # Only to refuse a public line that names a test (``private``).
        "query/publication_insight.py",
        "mcp/server.py",
        "mcp/tools/lab.py",
        # The owner's own page; no share link lists its routes (test_lab_portal.py).
        "portal/routes/lab.py",
        "query/lab_results.py",
        "store/schema.py",
    }


def test_the_coach_gets_a_signal_only_outside_range(runtime) -> None:
    def part(build):
        return build()

    assert context._lab_signal(runtime, TODAY, part, {}) == {}
    _add(runtime.engine, ref_low=50)
    assert context._lab_signal(runtime, TODAY, part, {})["lab_outside_range"][0]["outside"] == "low"


def test_a_public_line_never_names_a_listed_test() -> None:
    """Every test of the list, by key and by name, is a private word in a public line."""
    for key, (name, _unit) in lab_results.TESTS.items():
        for word in (name, key.replace("_", " ")):
            line = f"Solid session, {word} was fine."
            assert publication_insight.normalise(line) is None, word
            with pytest.raises(publication_insight.InsightError):
                publication_insight.validate(line)
            with pytest.raises(publication_insight.InsightError):
                publication_insight.validate_name(f"Run {word}")
    for line in ("Je bloedwaarden zijn goed.", "Lab results came back fine.", "Labuitslag ok."):
        assert publication_insight.normalise(line) is None, line
    for fine in ("Steady tempo, even splits and a strong last lap.", "Label: endurance run."):
        assert publication_insight.normalise(fine) == fine


def test_a_public_line_never_names_a_test_of_the_athletes_own(runtime) -> None:
    engine = runtime.engine
    line = "Strong run; the made-up Marker is back to normal."
    assert publication_insight.validate(line, engine) == line
    saved = _add(engine, test="Made-up marker", unit="U/L", value=9)
    lab_results.delete(engine, saved["id"], author="user")  # a deleted one stays private
    assert lab_results.named_in(engine, line)
    assert not lab_results.named_in(engine, "A made-up markering on the road.")
    assert publication_insight.normalise(line, engine) is None
    with pytest.raises(publication_insight.InsightError):
        publication_insight.validate(line, engine)
    with pytest.raises(publication_insight.InsightError):
        publication_insight.validate_name("Made-up marker run", engine)


def test_the_insight_task_gets_no_lab_signal(runtime) -> None:
    _add(runtime.engine, ref_low=50)
    block = context._safety(runtime, TODAY, {"task": "insight"})
    assert set(block) == {"injuries"}
    assert "41.5" not in json.dumps(block, default=str)


def test_a_chat_function_that_writes_public_text_gets_no_lab_signal(runtime) -> None:
    """Texts (#665) writes the name and public text of an activity: no lab values there.
    Every function with such a tool is covered, also one added later."""
    from vibesynergy.coach_runner import functions

    _add(runtime.engine, ref_low=50)
    writers = [f for f in functions.FUNCTIONS.values() if f.tools & context.PUBLIC_TEXT_TOOLS]
    assert "texts" in {f.id for f in writers}
    for fn in writers:
        block = context._safety(runtime, TODAY, {"task": "function", "function_id": fn.id})
        assert "lab_outside_range" not in block and "41.5" not in json.dumps(block, default=str)
        text = context.packs(runtime, ("safety",), TODAY, function_id=fn.id)["text"]
        assert "41.5" not in text and "erritin" not in text
    # Another function, and the chat itself, only hear that there is one to look up.
    for cache in ({"task": "function", "function_id": "daily"}, {"task": "chat"}):
        found = context._safety(runtime, TODAY, cache)["lab_outside_range"]
        assert "vibesynergy_lab_results" in found
        assert "41.5" not in found and "erritin" not in found
    morning = context._safety(runtime, TODAY, {"task": "morning"})
    assert morning["lab_outside_range"][0]["value"] == 41.5
