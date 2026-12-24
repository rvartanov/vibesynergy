"""#1002: reading an article gives the article as it is now, not every older version with it."""

from __future__ import annotations

import json

import pytest

from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.query import knowledge

SLUG = "made-up-method"


@pytest.fixture
def box(runtime) -> ToolBox:
    for n in range(1, 7):
        knowledge.upsert_article(
            runtime.engine,
            slug=SLUG,
            title="Made-up method",
            topic="planning",
            body_md=f"Marker-{n}. " + f"Easy days stay easy, wording {n}. " * 200,
            author="user",
        )
    return ToolBox(runtime, COACH_SCOPES)


def _get(box: ToolBox, **arguments) -> tuple[dict, str]:
    text, error = box.call("vibesynergy_kb_get", {"slug": SLUG, **arguments})
    assert not error, text
    return json.loads(text)["data"], text


def test_an_article_comes_without_the_text_of_its_older_versions(box) -> None:
    found, text = _get(box)
    assert "Marker-6" in found["body_md"] and "Marker-1" not in text and "Marker-5" not in text
    assert [v["version"] for v in found["history"]] == [1, 2, 3, 4, 5, 6]
    assert set(found["history"][0]) == set(knowledge.VERSION_KEYS)
    assert all("diff" not in c for c in found["changes"])
    assert len(text) < len(found["body_md"]) + 5000  # about the article itself


def test_every_version_comes_when_asked_for(box) -> None:
    found, text = _get(box, versions=True)
    assert "Marker-1" in text and found["history"][0]["body_md"].startswith("Marker-1")
