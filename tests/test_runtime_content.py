"""Runtime content gets the release checks of code (#687 O05).

The wheel and the image carry the coach protocol, the workout method, the KB seeds, the coach
prompts and the plan methods (``pyproject.toml`` force-include). A change to one of them must
start the same workflows as a code change: CI (behaviour tests, wheel check), the container
build and, for the plan builder's input, the plan audit. Synthetic paths only."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import runtime_content  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"


def _glob(pattern: str) -> re.Pattern[str]:
    """A GitHub path filter pattern: ``**`` crosses folders, ``*`` and ``?`` do not."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


def runs(workflow: str, event: str, path: str) -> bool:
    """Whether a change to ``path`` alone starts the workflow on ``event``; the last pattern
    that matches wins, a ``!`` pattern excludes."""
    doc = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    trigger = doc.get("on", doc.get(True)) or {}
    patterns = (trigger.get(event) or {}).get("paths")
    if patterns is None:
        return event in trigger  # no path filter: every change runs
    verdict = False
    for pattern in patterns:
        negate = pattern.startswith("!")
        if _glob(pattern.lstrip("!")).match(path):
            verdict = not negate
    return verdict


INVENTORY = runtime_content.inventory()


def test_the_inventory_lists_every_kind_of_runtime_content():
    assert "docs/kb/seeds.toml" in INVENTORY
    assert "docs/COACH_PROTOCOL.md" in INVENTORY
    assert "docs/workout-method.md" in INVENTORY
    assert any(p.startswith("docs/coach-prompts/") for p in INVENTORY)
    assert any(p.startswith("docs/plan-methods/") for p in INVENTORY)
    assert any(p.startswith("docs/kb/en/") for p in INVENTORY)
    assert all(dest.startswith("vibesynergy/_docs/") for dest in INVENTORY.values())


@pytest.mark.parametrize("path", sorted(INVENTORY))
def test_a_change_to_runtime_content_runs_ci_and_the_image_build(path):
    for workflow in ("ci.yml", "container.yml"):
        for event in ("push", "pull_request"):
            assert runs(workflow, event, path), f"{path} does not start {workflow} on {event}"


def test_the_image_copies_every_source_of_the_inventory():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copied = set(re.findall(r"^COPY\s+(?!--)(\S+)\s+\S+$", dockerfile, re.MULTILINE))
    for source in runtime_content.force_include():
        assert source in copied or source.rstrip("/") in copied, f"Dockerfile misses {source}"
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for source in runtime_content.force_include():
        assert f"!{source}" in ignore, f".dockerignore keeps {source} out of the image"


@pytest.mark.parametrize(
    ("path", "ci", "image", "plan_audit", "docs_check"),
    [
        # plain documentation: only the docs check
        ("docs/FEATURES.md", False, False, False, True),
        # one coach prompt
        ("docs/coach-prompts/morning.md", True, True, True, True),
        # one plan method
        ("docs/plan-methods/method-8020.md", True, True, True, True),
        # one KB article
        ("docs/kb/en/form-zones.md", True, True, True, True),
        # the manifest only (not Markdown)
        ("docs/kb/seeds.toml", True, True, True, False),
    ],
)
def test_five_sample_changes_start_the_expected_workflows(path, ci, image, plan_audit, docs_check):
    assert runs("ci.yml", "pull_request", path) is ci
    assert runs("container.yml", "pull_request", path) is image
    assert runs("plan-audit.yml", "pull_request", path) is plan_audit
    assert runs("docs.yml", "pull_request", path) is docs_check


def test_the_filters_do_not_widen_to_other_documentation():
    for path in ("docs/MCP.md", "docs/design/README.md", "CONTRIBUTING.md", "docs/kb-notes.md"):
        assert not runs("ci.yml", "push", path), path
        assert not runs("container.yml", "pull_request", path), path


def test_the_wheel_carries_the_inventory_byte_for_byte(tmp_path):
    out = tmp_path / "wheel"
    build = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if build.returncode != 0:
        pytest.skip(f"the wheel cannot be built here: {build.stderr[-200:]}")
    (wheel,) = out.glob("*.whl")
    assert runtime_content.wheel_hashes(wheel) == runtime_content.repo_hashes()
