"""#290 phase C: which changes run the plan builder audit in GitHub Actions.

CI (``ci.yml``) skips Markdown-only changes except the runtime content (#687: the method
articles, the workout and season method, the product KB seeds and the coach prompts are carried
by the wheel and the image, so they run CI too). The plan audit workflow (``plan-audit.yml``)
runs its fast set for the plan builder's input, and the full matrix weekly. The
path filters are read here and matched the way GitHub does (``*`` within a folder, ``**``
across folders, ``!`` excludes, a later pattern wins)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _paths(workflow: str, event: str) -> list[str]:
    """The ``paths`` patterns of one trigger in a workflow file (inline or block list)."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    on = text[text.index("\non:") :]
    block = re.search(rf"^  {event}:\n((?:    .*\n|\s*\n)*)", on, re.M)
    assert block, f"{workflow} has no {event} trigger"
    body = block.group(1)
    inline = re.search(r"paths:\s*\[(.*?)\]", body, re.S)
    if inline:
        return [p.strip().strip("\"'") for p in inline.group(1).split(",") if p.strip()]
    found = re.search(r"paths:\n((?:\s+- .*\n)+)", body)
    assert found, f"{workflow} {event} has no paths"
    return [line.split("- ", 1)[1].strip().strip("\"'") for line in found.group(1).splitlines()]


def _regex(glob: str) -> re.Pattern[str]:
    out = ""
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        elif glob[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(out + r"\Z")


def runs(patterns: list[str], changed: list[str]) -> bool:
    """Whether a change of these files starts the workflow."""
    for path in changed:
        hit = False
        for pattern in patterns:
            negated = pattern.startswith("!")
            if _regex(pattern.lstrip("!")).match(path):
                hit = not negated
        if hit:
            return True
    return False


@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize(
    ("changed", "ci", "audit"),
    [
        (["docs/plan-methods/method-friel.md"], True, True),
        (["docs/plan-methods/workout-method-additions.md"], True, True),
        (["docs/plan-methods/README.md"], True, True),
        (["docs/workout-method.md"], True, True),
        (["docs/kb/season-method.md"], True, True),
        (["docs/kb/seeds.toml"], True, True),
        (["docs/MCP.md"], False, False),
        (["docs/FEATURES.md", "CHANGELOG.md"], False, False),
        (["README.md"], True, False),
        (["src/vibesynergy/query/plan_builder.py"], True, False),
    ],
)
def test_a_method_text_change_runs_the_plan_audit(event, changed, ci, audit) -> None:
    assert runs(_paths("ci.yml", event), changed) is ci
    assert runs(_paths("plan-audit.yml", event), changed) is audit


def test_the_plan_audit_workflow_runs_the_fast_set_and_weekly_the_full_matrix() -> None:
    text = (WORKFLOWS / "plan-audit.yml").read_text(encoding="utf-8")
    assert re.search(r"schedule:\n\s+- cron: \"[^\"]+\"", text)
    assert "workflow_dispatch:" in text
    fast, full = text.split("\n  full:\n")
    assert "tests/test_plan_audit.py" in fast
    assert "tests/test_plan_audit_full.py" in full
    assert 'VIBESYNERGY_AUDIT_FULL: "1"' in full and "VIBESYNERGY_AUDIT_OUT" in full
    assert "actions/upload-artifact" in full
    for name in ("test_plan_audit.py", "test_plan_audit_full.py"):
        assert (Path(__file__).parent / name).is_file()
