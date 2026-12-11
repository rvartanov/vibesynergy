"""The manual release workflow's permissions, credentials and image dispatch."""

import re
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"


def _workflow(name):
    # BaseLoader keeps GitHub's YAML `on` key rather than YAML 1.1's boolean True.
    return yaml.load((WORKFLOWS / name).read_text(), Loader=yaml.BaseLoader)


def test_release_workflow_is_manual_and_scoped() -> None:
    workflow = _workflow("release.yml")
    assert set(workflow["on"]) == {"workflow_dispatch"}
    urgent = workflow["on"]["workflow_dispatch"]["inputs"]["urgent"]
    assert urgent["type"] == "boolean" and urgent["default"] == "false"
    assert workflow["permissions"] == {}
    assert workflow["concurrency"] == {"group": "release", "cancel-in-progress": "false"}
    assert set(workflow["jobs"]) == {"release"}
    job = workflow["jobs"]["release"]
    assert job["permissions"] == {"contents": "write", "actions": "write"}
    assert job["runs-on"] == "ubuntu-24.04" and int(job["timeout-minutes"]) > 0
    steps = job["steps"]
    assert "$GITHUB_REF" in steps[0]["run"] and "refs/heads/main" in steps[0]["run"]
    assert "exit 1" in steps[0]["run"]
    actions = [step for step in steps if "uses" in step]
    assert actions
    for step in actions:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", step["uses"])
    checkout = next(step for step in actions if step["uses"].startswith("actions/checkout@"))
    assert checkout["with"]["persist-credentials"] == "false"
    auth = next(step for step in steps if step.get("run") == "gh auth setup-git")
    assert auth["env"]["GH_TOKEN"] == "${{ github.token }}"
    release = next(step for step in steps if step.get("id") == "release")
    assert release["env"]["TZ"] == "Europe/Amsterdam"
    assert release["env"]["RELEASE_URL"] == "${{ github.server_url }}/${{ github.repository }}.git"
    assert 'vibesynergy release --url "$RELEASE_URL" "${args[@]}"' in release["run"]
    dispatch = steps[-1]
    assert dispatch["if"] == "steps.release.outputs.new == 'true'"
    assert dispatch["run"] == 'gh workflow run container.yml --ref "v$VERSION"'


def test_container_dispatch_builds_tags_without_allowing_pr_publication() -> None:
    workflow = _workflow("container.yml")
    assert "workflow_dispatch" in workflow["on"]
    assert workflow["jobs"]["image"]["if"].startswith("github.event_name == 'workflow_dispatch' ||")
    publish = workflow["jobs"]["publish"]
    assert publish["if"] == (
        "github.event_name == 'push' || (github.event_name == 'workflow_dispatch' && "
        "startsWith(github.ref, 'refs/tags/v'))"
    )
    assert publish["needs"] == "image"
