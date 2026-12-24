"""The week-note follow-up of a plan change is one query operation (#788, #972)."""

from __future__ import annotations

from pathlib import Path

import pytest

from vibesynergy.coach_runner import replan
from vibesynergy.query import week_note_follow

ROUTES = Path(__file__).parents[1] / "src" / "vibesynergy" / "portal" / "routes"


class _Watch:
    def __init__(self, log: list) -> None:
        self.log = log

    def finish(self, revision: int | None = None) -> list[str]:
        self.log.append(("finish", revision))
        return ["2030-01-07"]

    def merge_into(self, out: dict) -> dict:
        out["stale_notes"] = ["2030-01-07"]
        return out


def test_the_notes_are_read_before_the_change_and_followed_after(monkeypatch) -> None:
    log: list = []
    monkeypatch.setattr(replan, "watch_notes", lambda rt: log.append("watch") or _Watch(log))

    def change() -> dict:
        log.append("change")
        return {"revision": 7}

    out = week_note_follow.carry_out(object(), change)
    assert log == ["watch", "change", ("finish", 7)]
    assert out == {"revision": 7, "stale_notes": ["2030-01-07"]}


def test_a_failed_change_queues_nothing(monkeypatch) -> None:
    log: list = []
    monkeypatch.setattr(replan, "watch_notes", lambda rt: _Watch(log))

    def change() -> dict:
        raise ValueError("no")

    with pytest.raises(ValueError):
        week_note_follow.carry_out(object(), change)
    assert not log


def test_without_a_runtime_only_the_change_runs() -> None:
    assert week_note_follow.carry_out(None, lambda: {"ok": True}) == {"ok": True}


def test_no_portal_route_watches_the_notes_itself() -> None:
    for path in ROUTES.glob("*.py"):
        assert "watch_notes" not in path.read_text(), path.name
