"""MCP tools: lab results (#219).

Behind the ``lab.read`` and ``lab.write`` scopes, which no token has unless its owner added
them (Settings, Sharing).
"""

from __future__ import annotations

from typing import Any

from vibesynergy.mcp.identity import current_connection
from vibesynergy.mcp.server import DESTRUCTIVE, READ, ToolKit, _date
from vibesynergy.query import lab_results


def register(kit: ToolKit) -> None:
    engine = kit.engine
    tool = kit.tool
    today = kit.today
    envelope = kit.envelope

    @tool(READ, "lab.read")
    def vibesynergy_lab_results(
        test: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        """The lab results the athlete stored, oldest first: id, date, test, name, value,
        unit, the lab's reference range, outside (low, high or null) and note. test narrows
        to one test (key or name, e.g. 'ferritin'); start and end (YYYY-MM-DD) to a period.
        Also lists the common tests with their usual units. A value outside its range is a
        signal to weigh with everything else, not a diagnosis: where fitting, advise the
        athlete to talk to a doctor. Health data: never put it in public or shared text."""
        return envelope(
            {
                "results": lab_results.results(
                    engine,
                    test=test,
                    start=_date(start) if start else None,
                    end=_date(end) if end else None,
                ),
                "tests": [
                    {"test": key, "name": name, "unit": unit}
                    for key, (name, unit) in lab_results.TESTS.items()
                ],
            }
        )

    @tool(DESTRUCTIVE, "lab.write")
    def vibesynergy_lab_result_set(
        id: str | None = None,
        test: str | None = None,
        value: float | None = None,
        unit: str | None = None,
        date: str | None = None,
        ref_low: float | None = None,
        ref_high: float | None = None,
        note: str | None = None,
        clear: list[str] | None = None,
        delete: bool = False,
        undo: bool = False,
    ) -> dict[str, Any]:
        """Store, change or delete one lab result. Only what the athlete gave or confirmed:
        copy value, unit and reference range from their lab report, never fill in a range
        yourself. New: test (a key or name from vibesynergy_lab_results, or any other name),
        value and date (default today); unit defaults to the listed test's usual one. With
        id: change the given fields (clear empties ref_low, ref_high or note), delete=true
        removes it, undo=true takes back its last change. The same result stored again
        returns the existing one (already_stored)."""
        author = f"client:{current_connection().client}"
        if delete or undo:
            if not id:
                raise ValueError("delete and undo need the id of a result")
            act = lab_results.delete if delete else lab_results.undo
            return envelope(act(engine, id, author=author))
        day = _date(date) if date else None
        if id:
            return envelope(
                lab_results.change(
                    engine,
                    id,
                    day=day,
                    test=test,
                    value=value,
                    unit=unit,
                    ref_low=ref_low,
                    ref_high=ref_high,
                    note=note,
                    clear=tuple(clear or ()),
                    author=author,
                    today=today(),
                )
            )
        if test is None or value is None:
            raise ValueError("a new result needs test and value")
        return envelope(
            lab_results.add(
                engine,
                day=day or today(),
                test=test,
                value=value,
                unit=unit,
                ref_low=ref_low,
                ref_high=ref_high,
                note=note,
                author=author,
                today=today(),
            )
        )
