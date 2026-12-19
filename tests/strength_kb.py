"""The season method's ``[strength]`` for tests that build without a season-method article
(#737: the builder has no strength rule of its own; the knowledge base gives it)."""

from __future__ import annotations

from typing import Any

from tests_helpers import as_seed

from vibesynergy.query import knowledge, season_method

BLOCK = """[strength]
phases = { base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
per_week = { base = 2, build = 1, peak = 1 }
place = ["hard_day"]
stop_days_before_A = 10
"""  # noqa: E501


def seed_strength(rt: Any) -> None:
    """Add the block to the season-method article, or make a bare one; keep other tables."""
    found = season_method.article(rt.engine)
    if found is not None and "[strength]" in found["body_md"]:
        return
    body = found["body_md"] if found else "# Seizoensmethode\n\n```toml\n```\n"
    body = body.replace("```toml\n", "```toml\n" + BLOCK + "\n", 1)
    knowledge.upsert_article(
        as_seed(rt.engine, "season-method"),
        slug="season-method",
        title="Seizoensmethode",
        topic="season-method",
        body_md=body,
        author="athlete",
        status="active",
    )
