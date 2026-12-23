"""tools/check_review_findings.py: a pull request waits until a review bot's findings are
answered. Synthetic threads only."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

PATH = Path(__file__).parents[1] / "tools" / "check_review_findings.py"
spec = importlib.util.spec_from_file_location("check_review_findings", PATH)
assert spec is not None and spec.loader is not None
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def _comment(kind: str = "Bot", association: str = "NONE") -> dict[str, Any]:
    return {
        "url": "https://example.test/finding",
        "author": {"__typename": kind},
        "authorAssociation": association,
    }


def _thread(*comments: dict[str, Any], resolved: bool = False) -> dict[str, Any]:
    return {
        "isResolved": resolved,
        "path": "src/a.py",
        "first": {"nodes": list(comments[:1])},
        "last": {"nodes": list(comments)},
    }


@pytest.mark.parametrize(
    ("thread", "waiting"),
    [
        (_thread(_comment()), True),
        (_thread(_comment(), resolved=True), False),
        (_thread(_comment(), _comment("User", "OWNER")), False),
        (_thread(_comment(), _comment("User", "NONE")), True),  # a passer-by is no answer
        (_thread(_comment(), _comment("Bot", "COLLABORATOR")), True),  # nor is another bot
        (_thread(_comment("User", "OWNER")), False),  # a person's own remark is not held
    ],
)
def test_a_finding_waits_for_an_answer(thread, waiting) -> None:
    assert check.is_open(thread) is waiting


def test_the_outcome_names_the_open_findings() -> None:
    outcome = check.result([_thread(_comment()), _thread(_comment(), resolved=True)])
    assert outcome["conclusion"] == "failure" and outcome["output"]["title"] == "1 open finding"
    assert "https://example.test/finding" in outcome["output"]["summary"]
    assert check.result([])["conclusion"] == "success"


def test_every_page_is_read_and_the_check_run_is_updated_in_place(monkeypatch) -> None:
    calls: list[tuple[tuple[str, ...], Any]] = []

    def gh(*args: str, body: Any = None) -> Any:
        calls.append((args, body))
        if args[0] == "graphql":
            more = body["variables"]["after"] is None
            page = {"hasNextPage": more, "endCursor": "next"}
            nodes = [] if more else [_thread(_comment())]
            threads = {"pageInfo": page, "nodes": nodes}
            return {"data": {"repository": {"pullRequest": {"reviewThreads": threads}}}}
        return {"check_runs": [{"id": 5}]}

    monkeypatch.setattr(check, "gh", gh)
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/app")
    monkeypatch.setattr(sys, "argv", ["check", "--number", "3", "--sha", "abc"])
    assert check.main() == 0
    args, body = calls[-1]
    assert args == ("-X", "PATCH", "repos/someone/app/check-runs/5")
    assert body["conclusion"] == "failure"


def test_without_the_right_to_write_the_job_itself_fails(monkeypatch) -> None:
    monkeypatch.setattr(check, "threads", lambda *_: [_thread(_comment())])

    def refused(*_: Any) -> None:
        raise RuntimeError("Resource not accessible")

    monkeypatch.setattr(check, "write", refused)
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/app")
    monkeypatch.setattr(sys, "argv", ["check", "--number", "3", "--sha", "abc"])
    assert check.main() == 1


def _run(monkeypatch, threads: Any, write: Any) -> int:
    monkeypatch.setattr(check, "threads", threads)
    monkeypatch.setattr(check, "write", write)
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/app")
    monkeypatch.setattr(sys, "argv", ["check", "--number", "3", "--sha", "abc"])
    return check.main()


def _fails(*_: Any) -> None:
    raise RuntimeError("502")


def test_threads_that_cannot_be_read_turn_an_old_green_check_red(monkeypatch) -> None:
    written: list[Any] = []
    assert _run(monkeypatch, _fails, lambda *args: written.append(args[-1])) == 2
    assert written[0]["conclusion"] == "failure"


def test_an_outcome_that_was_not_written_does_not_pass(monkeypatch) -> None:
    assert _run(monkeypatch, lambda *_: [], _fails) == 2


def test_a_call_that_fails_is_tried_again(monkeypatch) -> None:
    replies = [
        check.subprocess.CompletedProcess([], 1, "", "502"),
        check.subprocess.CompletedProcess([], 0, "{}", ""),
    ]
    monkeypatch.setattr(check.time, "sleep", lambda _: None)
    monkeypatch.setattr(check.subprocess, "run", lambda *_, **__: replies.pop(0))
    assert check.gh("x") == {} and not replies
