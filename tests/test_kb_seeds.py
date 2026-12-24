"""The product knowledge base in the repository and its sync to an install (#331, step 3).

- every product article has a seed (``docs/kb/seeds.toml``) and a fresh install gets the
  whole product KB from the seeds alone, with every method offered and a season built;
- the layer field: a private article only supplements a product article, never replaces one;
- the seed sync is a three-way merge: an install's own edit is kept, a conflict is named and
  nothing is overwritten;
- the privacy lint of the seeds.

Every seed here other than the repository's own is made up, in a temporary folder.
"""

from __future__ import annotations

import textwrap
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from conftest import drop_workout_method
from sqlalchemy import select, text
from test_plan_methods import METHODS, _draft, _offered_for, _settings

from vibesynergy.query import (
    coach_prompts,
    fitness_model,
    kb_language,
    kb_seeds,
    knowledge,
    plan_methods,
    plan_rules,
    workout_method,
)
from vibesynergy.store import db
from vibesynergy.store.schema import kb_article, kb_change

TODAY = date(2026, 11, 9)
# Rules a method's season names as missing (``kb_rule_missing``) on a fresh install: content
# gaps of the product KB itself, to be filled in the method article.
# Not a core rule: without it a recovery week of these methods has no test.
KNOWN_GAPS = {
    ("block", "hard_days.recovery_tests"),
    ("reverse", "hard_days.recovery_tests"),
}


# --- the repository's seeds ----------------------------------------------------------------


def test_every_product_seed_reads_and_names_its_parts() -> None:
    seeds = kb_seeds.load()
    slugs = {s.slug for s in seeds}
    # The kinds of product text all have seeds: prompts, working method, methods, workouts,
    # reference, evidence.
    assert {coach_prompts.slug_for(job) for job in coach_prompts.JOBS} <= slugs
    assert {"method-" + m for m in METHODS} <= slugs
    assert {
        "ai-coach-loop",
        "activity-insight-rules",
        "intervals-icu-workout-authoring",
        "season-method",
        "workout-method",
        "plan-builder-help",
        "form-zones",
        "injury-method",
        "swim-data-quality",
        "swim-technique-drills",
        "mobility-method",
        "evidence-mobility",
        "ultra-method",
        "time-crunched-method",
        "fuelling-method",
        "evidence-ultra-trail",
        "evidence-ultra-fuelling",
        "evidence-time-efficient-training",
    } <= slugs
    assert len([s for s in slugs if s.startswith("evidence-")]) >= 10
    for seed in seeds:
        if seed.slug.startswith("coach-prompt-"):
            assert seed.title == coach_prompts.TITLES[seed.slug.removeprefix("coach-prompt-")]
    # Every evidence rule has its article's sources next to it.
    for seed in seeds:
        if seed.slug.startswith("evidence-") and seed.rules:
            assert seed.sources, seed.slug


def test_the_seeds_are_what_the_code_reads() -> None:
    by_slug = {s.slug: s for s in kb_seeds.load()}
    # The seed's body is the Dutch source text plus its English section (#273).
    dutch = kb_language.split(by_slug["workout-method"].body_md)["nl"]
    assert dutch == workout_method.seed_body()
    for job in coach_prompts.JOBS:
        assert by_slug[coach_prompts.slug_for(job)].body_md == coach_prompts.seed_text(job)
    # The form zones migration 0077 seeded are the seed's zones (the seed has grown since:
    # the absolute bands of #281 are in it, which the reader takes from there).
    from importlib import import_module

    form_zones = import_module("vibesynergy.store.migrations.versions.0077_form_zones")
    assert fitness_model.parse_zones(by_slug["form-zones"].body_md) == fitness_model.parse_zones(
        form_zones.BODY
    )
    assert fitness_model.parse_bands(by_slug["form-zones"].body_md) is not None


def test_every_rule_the_methods_cite_is_in_the_seeds() -> None:
    seeds = kb_seeds.load()
    rules = {r["id"] for s in seeds for r in s.rules}
    cited: set[str] = set()
    for seed in seeds:
        if seed.slug.startswith(plan_methods.PREFIX):
            defn = plan_methods.definition({"slug": seed.slug, "body_md": seed.body_md})
            cited |= set(plan_methods.cited_rules(defn, None, None))
    data, _errors = workout_method.parse(workout_method.seed_body())
    for template in (data or {}).values():
        if isinstance(template, dict):
            cited |= set(template.get("kb_rules") or [])
    assert cited and cited <= rules, sorted(cited - rules)


def test_the_product_seeds_hold_nothing_personal() -> None:
    """The generic checks: no e-mail address, IP address, private host, activity id, phone
    number or full date in any product seed. An install adds its own words with
    ``vibesynergy kb check-seeds`` ([knowledge] private_markers)."""
    assert kb_seeds.privacy_findings() == []


def test_the_privacy_lint_names_markers_and_generic_finds(tmp_path: Path) -> None:
    root = _seed_dir(
        tmp_path,
        body="Zwem met de Zebrapadgroep. Mail coach@example.org of bel +31 6 1234 5678.",
        rules='[[article.rules]]\nid = "EXA-1"\ntext = "Op 12-3-2026 gezien in strava:1234567."\n',
    )
    found = kb_seeds.privacy_findings(["Zebrapadgroep"], root=root)
    checks = {(f["where"], f["check"]) for f in found}
    assert ("body", "marker") in checks
    assert ("body", "email") in checks
    assert ("body", "phone") in checks
    assert ("EXA-1", "date") in checks
    assert ("EXA-1", "activity_id") in checks

    root = _seed_dir(
        tmp_path,
        body=(
            "<!-- Geschreven op 3 maart 2025. -->\nBel 06-12345678. Zie box.example.org:8443,"
            " http://example.org:8080/x en fd7a:115c:a1e0::1. Atleet i123456, 12/05/2025."
        ),
    )
    (root / "kb" / "notes.md").write_text("Mail iemand@example.org", encoding="utf-8")
    found = kb_seeds.privacy_findings(root=root)
    checks = {(f["slug"], f["where"], f["check"]) for f in found}
    assert checks >= {
        ("example-article", "comment", "date"),
        ("example-article", "body", "phone"),
        ("example-article", "body", "port"),
        ("example-article", "body", "ipv6"),
        ("example-article", "body", "intervals_id"),
        ("example-article", "body", "date"),
        ("kb/notes.md", "file", "email"),
    }
    # Times, paces and splits are no finds.
    (root / "kb" / "notes.md").unlink()
    clean = _seed_dir(tmp_path, body="Tempo 4:30/km, verdeling 60:40, start 10:30:00.")
    assert kb_seeds.privacy_findings(root=clean) == []


# --- a fresh install -------------------------------------------------------------------------


def test_a_fresh_install_gets_the_whole_product_kb_and_builds_every_method(runtime) -> None:
    drop_workout_method(runtime)
    with runtime.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM kb_article")).scalar() == 0
    report = kb_seeds.sync(runtime.engine)
    seeds = kb_seeds.load()
    assert report["counts"] == {"created": len(seeds)}
    listed = {a["slug"]: a for a in knowledge.active_articles(runtime.engine)}
    assert set(listed) == {s.slug for s in seeds}
    assert {a["layer"] for a in listed.values()} == {"product"}
    # Rules and sources came along, and search finds the text.
    assert knowledge.get_rule(runtime.engine, "HRV-4")["in_use"]
    assert knowledge.search(runtime.engine, "taper")
    # No product text refers to a rule or an article that is not there.
    found = knowledge.lint(runtime.engine)
    assert not [w for w in found if w["check"] in ("unknown_rule", "dead_article")], found
    # Running it again changes nothing.
    assert kb_seeds.sync(runtime.engine)["counts"] == {"unchanged": len(seeds)}
    # Every method is offered and builds a season. A rule the product KB lacks is named in
    # the season's notes; the known gaps are listed, so a new one fails here.
    gaps: set[tuple[str, str]] = set()
    for ident in METHODS:
        sport, distance = _offered_for(runtime, ident)
        defn = plan_methods.get(runtime.engine, ident)
        assert defn is not None
        rhythm = plan_methods.resolved(defn, sport, distance)["season"]["rhythm"]["default"]
        _settings(runtime, sport=sport, distance=distance, method=ident, rhythm=rhythm)
        offered = {m["id"]: m for m in plan_methods.offered(runtime.engine, sport, distance)}
        assert offered[ident]["offered"], (ident, offered[ident]["missing"])
        season = _draft(runtime)
        assert season["method"]["plan_method"]["id"] == ident
        gaps |= {(ident, n["rule"]) for n in season["notes"] if n.get("kind") == "kb_rule_missing"}
        assert season["weeks"] and season["weeks"][-1]["kind"] == "race"
    assert gaps == KNOWN_GAPS


def test_init_writes_only_missing_articles(runtime) -> None:
    drop_workout_method(runtime)
    knowledge.upsert_article(
        runtime.engine,
        slug="form-zones",
        author="athlete",
        title="Mijn vorm",
        body_md="Eigen tekst.",
        topic="training-load",
    )
    report = kb_seeds.sync(runtime.engine, create_only=True)
    assert report["counts"]["diverged"] == 1
    assert knowledge.get_article(runtime.engine, "form-zones")["body_md"] == "Eigen tekst."
    assert knowledge.get_article(runtime.engine, "season-method")["version"] == 1


# --- the three-way merge ---------------------------------------------------------------------

BODY = """# Voorbeeld

## Wat dit is
Een verzonnen artikel.

## Waarden
```toml
[alpha]
a = 1

[beta]
b = 2
```
"""


def _seed_dir(tmp_path: Path, *, body: str = BODY, rules: str | None = None) -> Path:
    root = tmp_path / "docs"
    (root / "kb").mkdir(parents=True, exist_ok=True)
    (root / "kb" / "example-article.md").write_text(body, encoding="utf-8")
    rules = (
        rules
        if rules is not None
        else textwrap.dedent(
            """
            [[article.rules]]
            id = "EXA-1"
            text = "Na drie weken een rustige week."
            grade = "B"

            [[article.sources]]
            id = "exa-source"
            citation = "Voorbeeld et al. 2020"
            """
        )
    )
    (root / "kb" / "seeds.toml").write_text(
        '[[article]]\nslug = "example-article"\nfile = "kb/example-article.md"\n'
        'title = "Voorbeeld"\ntopic = "example"\ngrade = "C"\n\n' + rules,
        encoding="utf-8",
    )
    kb_seeds._load.cache_clear()
    return root


def _body(runtime) -> str:
    return knowledge.get_article(runtime.engine, "example-article")["body_md"]


def _edit(runtime, body: str) -> None:
    knowledge.upsert_article(runtime.engine, slug="example-article", author="athlete", body_md=body)


def test_an_unedited_article_follows_the_seed_with_an_undo(runtime, tmp_path: Path) -> None:
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path))
    new = BODY.replace("a = 1", "a = 3")
    rules = '[[article.rules]]\nid = "EXA-1"\ntext = "Na twee weken een rustige week."\n'
    report = kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path, body=new, rules=rules))
    assert report["results"][0]["action"] == "updated"
    assert "a = 3" in _body(runtime)
    assert knowledge.get_rule(runtime.engine, "EXA-1")["rule"]["text"].startswith("Na twee")
    # Each write is a change with undo; the source the seed dropped stays.
    with runtime.engine.connect() as conn:
        changes = conn.execute(select(kb_change.c.kind, kb_change.c.target)).all()
    assert {(c.kind, c.target) for c in changes} == {
        ("article", "example-article"),
        ("rule", "EXA-1"),
    }
    assert knowledge.get_article(runtime.engine, "example-article")["sources"]


def test_an_own_edit_and_a_seed_update_in_other_parts_merge(runtime, tmp_path: Path) -> None:
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path))
    _edit(runtime, BODY.replace("Een verzonnen artikel.", "Een verzonnen artikel, eigen zin."))
    report = kb_seeds.sync(
        runtime.engine, root=_seed_dir(tmp_path, body=BODY.replace("b = 2", "b = 5"))
    )
    assert report["results"][0]["action"] == "merged"
    body = _body(runtime)
    assert "eigen zin" in body and "b = 5" in body
    # Synced again with the same seed: the own edit is kept, nothing more to do.
    report = kb_seeds.sync(
        runtime.engine, root=_seed_dir(tmp_path, body=BODY.replace("b = 2", "b = 5"))
    )
    assert report["results"][0]["action"] == "kept"


def test_the_upgrade_updates_unedited_articles_and_keeps_edited_ones(
    runtime, tmp_path: Path
) -> None:
    """``unedited_only`` (what ``db upgrade`` runs, #451): a new seed reaches an unedited
    article, an edited one stays as it is, also where a merge would have been possible."""
    created = kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path), unedited_only=True)
    assert created["results"][0]["action"] == "created"  # a new article still arrives
    newer = BODY.replace("b = 2", "b = 5")
    report = kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path, body=newer), unedited_only=True)
    assert report["results"][0]["action"] == "updated"
    assert "b = 5" in _body(runtime)

    _edit(runtime, newer.replace("Een verzonnen artikel.", "Een verzonnen artikel, eigen zin."))
    version = knowledge.get_article(runtime.engine, "example-article")["version"]
    newest = newer.replace("a = 1", "a = 3")
    report = kb_seeds.sync(
        runtime.engine, root=_seed_dir(tmp_path, body=newest), unedited_only=True
    )
    assert report["results"][0]["action"] == "skipped_edited"
    assert "a = 3" not in _body(runtime) and "eigen zin" in _body(runtime)
    assert knowledge.get_article(runtime.engine, "example-article")["version"] == version


def test_a_second_run_repairs_the_search_index(runtime, tmp_path: Path, monkeypatch) -> None:
    """The rebuild fails after the article was written (#1004): the report says so, and the
    next run repairs the index although no article changes and the row count is the same."""
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path), unedited_only=True)
    newer = _seed_dir(tmp_path, body=BODY.replace("Een verzonnen", "Een spiksplinternieuw"))
    rebuild = knowledge._rebuild

    def fail(conn) -> None:
        rebuild(conn)
        raise OSError("disk I/O error")

    monkeypatch.setattr(knowledge, "_rebuild", fail)
    report = kb_seeds.sync(runtime.engine, root=newer, unedited_only=True)
    assert report["results"][0]["action"] == "updated"
    assert kb_seeds.problems(report) == ["search index: OSError: disk I/O error"]
    monkeypatch.setattr(knowledge, "_rebuild", rebuild)
    assert not knowledge.search(runtime.engine, "spiksplinternieuw")
    assert knowledge.search(runtime.engine, "verzonnen")  # the old index is still whole
    assert kb_seeds.sync(runtime.engine, root=newer, apply=False)["index"] == "stale"

    report = kb_seeds.sync(runtime.engine, root=newer, unedited_only=True)
    assert report["results"][0]["action"] == "unchanged"
    assert report["index"] == "rebuilt" and not kb_seeds.problems(report)
    assert knowledge.search(runtime.engine, "spiksplinternieuw")
    assert kb_seeds.sync(runtime.engine, root=newer, unedited_only=True)["index"] == "current"
    # A dry run needs no write lock: it also answers while the service writes.
    with runtime.engine.connect() as writer:
        writer.exec_driver_sql("BEGIN IMMEDIATE")
        assert kb_seeds.sync(runtime.engine, root=newer, apply=False)["index"] == "current"


def test_a_damaged_search_index_is_made_again(runtime, tmp_path: Path) -> None:
    root = _seed_dir(tmp_path)
    kb_seeds.sync(runtime.engine, root=root)
    with runtime.engine.begin() as conn:  # the text is there, the words are not
        conn.execute(text("DELETE FROM kb_fts_data WHERE id > 10"))
    assert kb_seeds.sync(runtime.engine, root=root)["index"] == "rebuilt"
    assert knowledge.search(runtime.engine, "verzonnen")


def test_a_failed_article_is_named_without_its_text(runtime, tmp_path: Path) -> None:
    root = _seed_dir(tmp_path)
    with runtime.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TRIGGER no_write BEFORE INSERT ON kb_article "
                "BEGIN SELECT RAISE(ABORT, 'made up'); END"
            )
        )
    problems = kb_seeds.problems(kb_seeds.sync(runtime.engine, root=root))
    assert problems == ["example-article: IntegrityError: made up"]


def test_a_part_added_by_the_install_keeps_its_place(runtime, tmp_path: Path) -> None:
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path))
    _edit(runtime, BODY.replace("## Waarden", "## Eigen notitie\nAlleen hier.\n\n## Waarden"))
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path, body=BODY.replace("a = 1", "a = 2")))
    body = _body(runtime)
    assert body.index("## Eigen notitie") < body.index("## Waarden")
    assert "a = 2" in body


def test_a_conflict_is_named_and_nothing_is_overwritten(runtime, tmp_path: Path) -> None:
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path))
    _edit(runtime, BODY.replace("a = 1", "a = 7"))
    version = knowledge.get_article(runtime.engine, "example-article")["version"]
    root = _seed_dir(tmp_path, body=BODY.replace("a = 1", "a = 9"))
    report = kb_seeds.sync(runtime.engine, root=root)
    assert report["results"][0]["action"] == "conflict"
    assert report["results"][0]["parts"] == ["body_md: [alpha]"]
    assert "a = 7" in _body(runtime)
    assert knowledge.get_article(runtime.engine, "example-article")["version"] == version
    # The owner may take the seed: a new version, the own text stays in the history.
    report = kb_seeds.sync(runtime.engine, root=root, take=["example-article"])
    assert report["results"][0]["action"] == "taken"
    assert "a = 9" in _body(runtime)


def test_a_never_synced_article_that_differs_waits_for_the_owner(runtime, tmp_path: Path) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="example-article",
        author="athlete",
        title="Voorbeeld",
        topic="example",
        body_md=BODY.replace("a = 1", "a = 4"),
    )
    root = _seed_dir(tmp_path)
    report = kb_seeds.sync(runtime.engine, root=root)
    assert report["results"][0]["action"] == "diverged"
    assert "body_md: [alpha]" in report["results"][0]["parts"]
    assert "a = 4" in _body(runtime)
    # Adopt: the own text stays and later seeds merge against this one.
    assert (
        kb_seeds.sync(runtime.engine, root=root, adopt=["example-article"])["results"][0]["action"]
        == "adopted"
    )
    report = kb_seeds.sync(
        runtime.engine, root=_seed_dir(tmp_path, body=BODY.replace("b = 2", "b = 6"))
    )
    assert report["results"][0]["action"] == "merged"
    assert "a = 4" in _body(runtime) and "b = 6" in _body(runtime)


def test_a_dry_run_writes_nothing(runtime, tmp_path: Path) -> None:
    report = kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path), apply=False)
    assert report["results"][0]["action"] == "created"
    with pytest.raises(LookupError):
        knowledge.get_article(runtime.engine, "example-article")


def test_repeated_headings_merge_by_content_not_position() -> None:
    base = "Intro\n## Ex\none\n## Ex\ntwo\n## Ex\nthree"
    install = "Intro\n## Ex\none\n## Ex\ntwo"  # deleted the third
    seed = "Intro\n## Ex\ntwo\n## Ex\nthree"  # deleted the first
    assert kb_seeds.merge_text(base, install, seed) == ("Intro\n## Ex\ntwo", [])
    # Both sides changed the group and one edited a part: a named conflict.
    edited = "Intro\n## Ex\none\n## Ex\nTWO\n## Ex\nthree"
    assert kb_seeds.merge_text(base, edited, seed) == (None, ["## Ex"])
    # Only one side changed: that side wins.
    assert kb_seeds.merge_text(base, base, seed) == (seed, [])
    assert kb_seeds.merge_text(base, edited, base) == (edited, [])


def test_merge_text_by_parts() -> None:
    base = "intro\n## A\none\n## B\ntwo"
    merged, conflicts = kb_seeds.merge_text(base, base.replace("one", "uno"), base + "\nthree")
    assert conflicts == [] and merged == "intro\n## A\nuno\n## B\ntwo\nthree"
    merged, conflicts = kb_seeds.merge_text(
        base, base.replace("one", "uno"), base.replace("one", "een")
    )
    assert merged is None and conflicts == ["## A"]
    # A part the seed drops and the install did not touch goes; an edited one conflicts.
    dropped = "intro\n## B\ntwo"
    assert kb_seeds.merge_text(base, base, dropped) == (dropped, [])
    assert kb_seeds.merge_text(base, base.replace("one", "uno"), dropped)[1] == ["## A"]


# --- the private layer -----------------------------------------------------------------------


def _private(runtime, **extra) -> dict:
    values = {
        "slug": "my-swim-notes",
        "author": "athlete",
        "title": "Eigen zwemnotities",
        "topic": "athlete",
        "body_md": "Verzonnen aanvulling.",
        "layer": "private",
        "supplements": "evidence-example",
        **extra,
    }
    return knowledge.upsert_article(runtime.engine, **values)


def _product(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="evidence-example",
        author="user",
        title="Voorbeeldbewijs",
        body_md="Rustige weken helpen.",
        topic="example",
        rules=[{"id": "EX-1", "text": "Na drie weken een rustige week.", "grade": "B"}],
    )


def test_a_private_article_supplements_a_product_article(runtime) -> None:
    _product(runtime)
    saved = _private(runtime, rules=[{"id": "MINE-1", "text": "Verzonnen eigen afspraak."}])
    assert saved["layer"] == "private" and saved["supplements"] == "evidence-example"
    product = knowledge.get_article(runtime.engine, "evidence-example")
    assert product["layer"] == "product" and product["supplemented_by"] == ["my-swim-notes"]
    # The plan's rules print it after the product rules, as the athlete's own.
    found = plan_rules.private_supplements(runtime.engine, TODAY)
    assert found == [
        {
            "id": "MINE-1",
            "text": "Verzonnen eigen afspraak.",
            "article": "my-swim-notes",
            "supplements": "evidence-example",
        }
    ]
    # Archived product article: its supplements are out of use with it.
    knowledge.upsert_article(
        runtime.engine, slug="evidence-example", author="user", status="archived"
    )
    assert plan_rules.private_supplements(runtime.engine, TODAY) == []


def test_a_private_article_never_replaces_a_product_article(runtime) -> None:
    _product(runtime)
    with pytest.raises(knowledge.KnowledgeError, match="never replaces"):
        _private(runtime, slug="evidence-mine")
    with pytest.raises(knowledge.KnowledgeError, match="never replaces"):
        _private(runtime, slug="season-method")
    # Standing on its own (a custom article) is fine; naming a non-product article is not.
    standalone = _private(runtime, slug="my-standalone", supplements=None)
    assert standalone["layer"] == "private" and standalone["supplements"] is None
    with pytest.raises(knowledge.KnowledgeError, match="supplements"):
        _private(runtime, supplements="no-such-article")
    _private(runtime)
    with pytest.raises(knowledge.KnowledgeError, match="supplements"):
        _private(runtime, slug="my-other-notes", supplements="my-swim-notes")
    # A product rule never moves into a private article.
    with pytest.raises(knowledge.KnowledgeError, match="product rule"):
        _private(runtime, rules=[{"id": "HRV-4", "text": "Verzonnen."}])
    # A product article is never given a supplement target.
    with pytest.raises(knowledge.KnowledgeError, match="only a private article"):
        knowledge.upsert_article(
            runtime.engine, slug="evidence-example", author="u", supplements="evidence-example"
        )


def test_the_sync_never_writes_a_private_article(runtime, tmp_path: Path) -> None:
    """A private article holding a (future) seed slug is a named conflict."""
    root = _seed_dir(tmp_path)
    _product(runtime)
    _private(runtime, slug="example-article")
    result = kb_seeds.sync(runtime.engine, root=root)["results"][0]
    assert result["action"] == "conflict"
    assert result["parts"] == ["slug: example-article is a private article of this install"]
    assert _body(runtime) == "Verzonnen aanvulling."


def test_a_seed_never_takes_a_rule_another_article_holds(runtime, tmp_path: Path) -> None:
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path))
    _private(
        runtime,
        supplements="example-article",
        rules=[{"id": "MYX-1", "text": "Verzonnen eigen afspraak."}],
    )
    rules = '[[article.rules]]\nid = "MYX-1"\ntext = "Verzonnen productregel."\n'
    for take in ((), ("example-article",)):
        report = kb_seeds.sync(
            runtime.engine,
            root=_seed_dir(tmp_path, body=BODY.replace("a = 1", "a = 4"), rules=rules),
            take=take,
        )
        result = report["results"][0]
        assert result["action"] == "conflict"
        assert "rules: MYX-1 belongs to my-swim-notes" in result["parts"]
    rule = knowledge.get_rule(runtime.engine, "MYX-1")["rule"]
    assert rule["text"] == "Verzonnen eigen afspraak."
    assert "a = 1" in _body(runtime)


def test_a_new_source_needs_take(runtime, tmp_path: Path) -> None:
    """A source has no undo, so an automatic update never adds one; ``take`` does."""
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path))
    rules = (
        '[[article.rules]]\nid = "EXA-1"\ntext = "Na drie weken een rustige week."\n'
        'grade = "B"\n\n[[article.sources]]\nid = "exa-source"\n'
        'citation = "Voorbeeld et al. 2020"\n\n[[article.sources]]\nid = "exa-new"\n'
        'citation = "Nieuw et al. 2024"\n'
    )
    root = _seed_dir(tmp_path, rules=rules)
    result = kb_seeds.sync(runtime.engine, root=root)["results"][0]
    assert result["action"] == "conflict"
    assert result["parts"][0].startswith("sources: exa-new is new")
    taken = kb_seeds.sync(runtime.engine, root=root, take=["example-article"])["results"][0]
    assert taken["action"] == "taken"
    sources = knowledge.get_article(runtime.engine, "example-article")["sources"]
    assert {s["id"] for s in sources} == {"exa-source", "exa-new"}


def test_undo_of_a_sync_write_brings_the_seed_base_back(runtime, tmp_path: Path) -> None:
    kb_seeds.sync(runtime.engine, root=_seed_dir(tmp_path))
    first = _seed_base(runtime)
    rules = (
        '[[article.rules]]\nid = "EXA-1"\ntext = "Na twee weken een rustige week."\n'
        'grade = "B"\n\n[[article.sources]]\nid = "exa-source"\n'
        'citation = "Voorbeeld et al. 2020"\n'
    )
    root = _seed_dir(tmp_path, rules=rules)
    assert kb_seeds.sync(runtime.engine, root=root)["results"][0]["action"] == "updated"
    assert _seed_base(runtime) != first
    with runtime.engine.connect() as conn:
        change = conn.execute(select(kb_change.c.id)).scalar_one()
    entry = knowledge.kb_change_entry(runtime.engine, change)
    assert "base_before" not in entry["cause"]["seed"]
    knowledge.revert_change(runtime.engine, change, author="athlete")
    assert _seed_base(runtime) == first
    # The next sync sees the difference again.
    report = kb_seeds.sync(runtime.engine, root=root, apply=False)
    assert report["results"][0]["action"] == "updated"


def _seed_base(runtime) -> dict:
    with runtime.engine.connect() as conn:
        return conn.execute(
            select(kb_article.c.seed_base).where(kb_article.c.slug == "example-article")
        ).scalar_one()


def test_one_failing_article_does_not_stop_the_others(runtime, monkeypatch) -> None:
    drop_workout_method(runtime)
    original = kb_seeds._sync_one

    def broken(conn, seed, **kwargs):
        if seed.slug == "season-method":
            raise RuntimeError("made-up failure")
        return original(conn, seed, **kwargs)

    monkeypatch.setattr(kb_seeds, "_sync_one", broken)
    report = kb_seeds.sync(runtime.engine)
    failed = [r for r in report["results"] if r["action"] == "failed"]
    assert failed == [
        {
            "slug": "season-method",
            "file": failed[0]["file"],
            "action": "failed",
            "reason": "RuntimeError: made-up failure",
        }
    ]
    assert report["counts"]["created"] == len(kb_seeds.load()) - 1
    # The search index was rebuilt for what was written.
    assert knowledge.search(runtime.engine, "taper")


def test_a_private_plan_article_is_not_a_legacy_plan(runtime) -> None:
    _product(runtime)
    _private(
        runtime,
        slug="my-old-plan",
        rules=[{"id": "MINE-2", "text": "Verzonnen eigen afspraak."}],
    )
    assert knowledge.legacy_plan(runtime.engine) is None
    found = knowledge.lint(runtime.engine)
    assert not [w for w in found if w["check"] == "legacy_plan"]
    ids = [r["id"] for r in plan_rules.rules(runtime.engine, TODAY)["rules"]]
    assert ids.count("MINE-2") == 1


def test_personal_markers_are_checked_in_product_text_only(runtime) -> None:
    _product(runtime)
    _private(runtime, body_md="Zwemt met de Zebrapadgroep.")
    found = knowledge.lint(runtime.engine, markers=("Zebrapadgroep",))
    assert not [w for w in found if w["check"] == "private_marker"]
    knowledge.upsert_article(
        runtime.engine, slug="evidence-example", author="u", body_md="De Zebrapadgroep."
    )
    found = knowledge.lint(runtime.engine, markers=("Zebrapadgroep",))
    assert [w["ref"] for w in found if w["check"] == "private_marker"] == ["evidence-example"]


def test_migration_0087_adds_the_layer_and_goes_back(runtime) -> None:
    _product(runtime)
    cfg = db._alembic_config()
    with runtime.engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0086")
    with runtime.engine.connect() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(kb_article)"))}
    assert "layer" not in columns and "seed_base" not in columns
    with runtime.engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    with runtime.engine.connect() as conn:
        layer = conn.execute(
            select(kb_article.c.layer).where(kb_article.c.slug == "evidence-example")
        ).scalar()
    assert layer == "product"
