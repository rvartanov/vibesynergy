"""The knowledge base in the athlete's language (#273).

- every shipped article has Dutch and English text, or says why it has one language;
- the reading rule: the athlete's language, else the Dutch source text with a marker;
- the method cards, the builder help and the add-on reasons come in both languages;
- the MCP and portal readers return the chosen language.
"""

from __future__ import annotations

import json
import re
from typing import Any

import anyio
import pytest
from conftest import drop_workout_method
from mcp import Client

from vibesynergy.mcp.server import build_server
from vibesynergy.query import kb_language, kb_seeds, kb_wiki, knowledge, plan_methods

SEEDS = kb_seeds.load()
# Articles whose English text is still to come (#273). The list is empty; a new one is added
# with its ``en_pending`` in docs/kb/seeds.toml only for a translation that follows at once.
PENDING = {s.slug for s in SEEDS if s.en_pending}
ROUTINE_PROMPTS = {s.slug for s in SEEDS if s.slug.startswith("coach-prompt-")}
_INLINE = re.compile(r"^## (Nederlands|English)\s*$", re.MULTILINE)


def _inline_bilingual(body: str) -> bool:
    """A coach profile keeps its two languages as ``## Nederlands`` and ``## English``."""
    return {m.group(1) for m in _INLINE.finditer(body)} == {"Nederlands", "English"}


# --- the seeds -------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", SEEDS, ids=lambda s: s.slug)
def test_every_article_has_both_languages_or_says_why_not(seed: kb_seeds.Seed) -> None:
    states = {
        "en": "en" in kb_language.languages(seed.body_md),
        "inline": _inline_bilingual(seed.body_md),
        "single": bool(seed.single_language),
        "pending": seed.en_pending,
    }
    assert any(states.values()), f"{seed.slug}: no English text, no reason, not pending"
    if seed.single_language:
        assert len(seed.single_language) >= 30, f"{seed.slug}: say why it is one language"
        assert not states["en"], f"{seed.slug}: has English text, drop single_language"
    if seed.en_pending:
        assert not states["en"], f"{seed.slug}: has English text, drop en_pending"


def test_the_untranslated_list_only_shrinks() -> None:
    # Shipped in this change: the 15 methods, the builder help and three short articles.
    translated = {s.slug for s in SEEDS if s.file_en}
    assert {"plan-builder-help", "form-zones", "week-on-track", "swim-data-quality"} <= translated
    assert {s.slug for s in SEEDS if s.slug.startswith("method-")} <= translated
    assert not PENDING, f"still without English text: {sorted(PENDING)}"


def test_only_the_routine_prompts_and_working_texts_are_single_language() -> None:
    single = {s.slug for s in SEEDS if s.single_language}
    assert single >= ROUTINE_PROMPTS
    assert single - ROUTINE_PROMPTS <= {
        "ai-coach-loop",
        "coach-writing-style",
        "activity-insight-rules",
    }


@pytest.mark.parametrize("seed", [s for s in SEEDS if s.file_en], ids=lambda s: s.slug)
def test_an_english_text_is_prose_with_a_title_and_no_second_block(seed: kb_seeds.Seed) -> None:
    english = kb_language.split(seed.body_md)["en"]
    assert english.startswith("# "), f"{seed.slug}: the English text starts with its title"
    # The structured values stay in the Dutch source's one block (one reader, one block).
    assert "```toml" not in english, f"{seed.slug}: the block stays in the Dutch source"
    # The Dutch source text is untouched by the section.
    assert kb_language.marker("en") not in kb_language.split(seed.body_md)["nl"]


def test_the_english_texts_keep_their_sources_and_rule_references() -> None:
    """A translation keeps every source and rule reference of the Dutch text."""
    cite = re.compile(r"\b(?:[A-Z]{2,6}-\d+|evidence-[a-z-]+|doi:\S+)")
    for seed in SEEDS:
        if not seed.file_en:
            continue
        parts = kb_language.split(seed.body_md)
        nl_prose = re.sub(r"```.*?```", "", parts["nl"], flags=re.DOTALL)
        missing = set(cite.findall(nl_prose)) - set(cite.findall(parts["en"]))
        assert not missing, f"{seed.slug}: the English text lost {sorted(missing)}"


# --- method cards, help and reasons ------------------------------------------------------------


def _method_rows() -> list[dict[str, Any]]:
    return [
        {"slug": s.slug, "version": 1, "body_md": s.body_md}
        for s in SEEDS
        if s.slug.startswith(plan_methods.PREFIX)
    ]


@pytest.mark.parametrize("row", _method_rows(), ids=lambda r: r["slug"])
def test_a_method_card_is_complete_in_both_languages(row: dict[str, Any]) -> None:
    defn = plan_methods.definition(row)
    assert not defn.problems, defn.problems
    for lang in ("nl", "en"):
        sections, used = defn.card_for(lang)
        assert used == lang
        titles = [s["title"].lower() for s in sections]
        for name in plan_methods.CARD_NAMES[lang][:5]:
            assert any(t.startswith(name.lower()) for t in titles), (row["slug"], lang, name)


def _walk(node: Any, path: str = ""):
    if isinstance(node, dict):
        if "nl" in node and isinstance(node["nl"], str):
            yield path, node
        for key, value in node.items():
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, f"{path}[{index}]")


@pytest.mark.parametrize(
    "seed",
    [s for s in SEEDS if s.slug.startswith("method-") or s.slug == "plan-builder-help"],
    ids=lambda s: s.slug,
)
def test_every_dutch_text_in_a_method_block_has_an_english_one(seed: kb_seeds.Seed) -> None:
    _text, data, error = plan_methods.split(kb_language.split(seed.body_md)["nl"])
    assert error is None
    lacking = [path for path, node in _walk(data) if not node.get("en")]
    assert not lacking, f"{seed.slug}: no English text at {lacking}"


def test_the_builder_help_follows_the_language(runtime) -> None:
    drop_workout_method(runtime)
    kb_seeds.sync(runtime.engine)
    nl = plan_methods.help_texts(runtime.engine, "nl")
    en = plan_methods.help_texts(runtime.engine, "en")
    assert set(nl["options"]) == set(en["options"])
    assert nl["options"]["strength"].startswith("Kracht")
    assert en["options"]["strength"].startswith("Strength")
    assert en["modes"]["excludes"] == "Does not fit this method."


def test_the_method_card_info_follows_the_language(runtime) -> None:
    drop_workout_method(runtime)
    kb_seeds.sync(runtime.engine)
    defn = plan_methods.get(runtime.engine, "polarised")
    assert defn is not None
    nl = plan_methods.card_info(defn, "run", "marathon", "nl")
    en = plan_methods.card_info(defn, "run", "marathon", "en")
    assert nl["card_language"] == "nl" and en["card_language"] == "en"
    assert nl["name"] == "Gepolariseerd (Seiler)" and en["name"] == "Polarised (Seiler)"
    assert en["card"][0]["title"].startswith("Core principles")
    assert nl["card"][0]["title"].startswith("Kernprincipes")
    assert nl["card_complete"] and en["card_complete"]
    reasons = {a["reason"] for a in en["addons"].values() if a["reason"]}
    assert reasons and not any(r.startswith("Gepolariseerd") for r in reasons)


# --- the reading rule ------------------------------------------------------------------------


BODY = "# Titel\n\nNederlandse tekst.\n\n<!-- lang: en -->\n\n# Title\n\nEnglish text.\n"


def test_the_reading_rule() -> None:
    assert kb_language.pick(BODY, "en") == ("# Title\n\nEnglish text.", "en", False)
    assert kb_language.pick(BODY, "nl") == ("# Titel\n\nNederlandse tekst.", "nl", False)
    # A language the article has no text in: the Dutch source, marked as a fallback.
    assert kb_language.pick("Alleen Nederlands.", "en") == ("Alleen Nederlands.", "nl", True)
    # A custom article is one text, in whatever language its author wrote.
    assert kb_language.pick("Just English.", "nl") == ("Just English.", "nl", False)
    assert kb_language.title(BODY, "en", "Titel") == "Title"
    assert kb_language.title(BODY, "nl", "Titel") == "Titel"
    assert kb_language.title("Alleen.", "en", "Titel") == "Titel"
    assert kb_language.languages(BODY) == ["nl", "en"]
    assert kb_language.split(kb_language.join("Bron", {"en": "Text"})) == {
        "nl": "Bron",
        "en": "Text",
    }


# --- the readers -----------------------------------------------------------------------------


def test_get_article_and_the_wiki_return_the_chosen_language(runtime) -> None:
    drop_workout_method(runtime)
    kb_seeds.sync(runtime.engine)
    engine = runtime.engine
    en = knowledge.get_article(engine, "form-zones", language="en")
    nl = knowledge.get_article(engine, "form-zones", language="nl")
    assert en["language"] == "en" and not en["fallback"] and en["languages"] == ["nl", "en"]
    assert en["title"] == "Form: the five zones of form"
    assert en["body_md"].startswith("# Form: the five zones of form")
    assert "Overgang" in nl["body_md"] and "Overgang" not in en["body_md"]
    # The stored body keeps both languages (history, sync and editing see the whole).
    assert "<!-- lang: en -->" in knowledge.get_article(engine, "form-zones")["body_md"]
    # An article with no English text yet: the Dutch source with the fallback flag.
    knowledge.upsert_article(
        engine,
        slug="only-dutch-yet",
        author="seed",
        title="Alleen Nederlands",
        body_md="# Alleen Nederlands\n\nTekst.",
        topic="custom-article",
        evidence_grade="D",
        layer=kb_seeds.PRODUCT,
    )
    pending = knowledge.get_article(engine, "only-dutch-yet", language="en")
    assert pending["fallback"] and pending["language"] == "nl"
    assert pending["languages"] == ["nl"]
    # The portal's article and list follow it too.
    assert kb_wiki.article(engine, "form-zones", language="en")["title"].startswith("Form:")
    listing = kb_wiki.listing(engine, "methods", language="en")
    titles = {a["slug"]: a["title"] for a in listing["articles"]}
    assert titles["method-polarised"].startswith("Method: Polarised")
    nl_titles = {
        a["slug"]: a["title"] for a in kb_wiki.listing(engine, "methods", language="nl")["articles"]
    }
    assert nl_titles["method-polarised"].startswith("Methode: Gepolariseerd")


def test_the_mcp_kb_get_returns_the_athletes_language(runtime) -> None:
    from vibesynergy.portal import prefs

    drop_workout_method(runtime)
    kb_seeds.sync(runtime.engine)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    assert kb_language.athlete_language(runtime.settings) == "en"
    result = _call(runtime, "vibesynergy_kb_get", {"slug": "form-zones"})
    assert result["language"] == "en" and "Transition" in result["body_md"]
    explicit = _call(runtime, "vibesynergy_kb_get", {"slug": "form-zones", "language": "nl"})
    assert explicit["language"] == "nl" and "Overgang" in explicit["body_md"]
    prefs.save(runtime.settings.data_dir, {"language": "auto"})
    assert kb_language.athlete_language(runtime.settings) == "nl"
    assert kb_language.chosen_language(runtime.settings) is None


def _call(runtime, name: str, args: dict[str, Any]) -> dict[str, Any]:
    async def go():
        async with Client(build_server(runtime)) as client:
            return await client.call_tool(name, args)

    result = anyio.run(go)
    assert not result.is_error, result.content
    found = result.structured_content or json.loads(result.content[0].text)
    return found.get("data", found)


def test_a_portal_request_follows_cookie_then_saved_choice_then_browser(runtime) -> None:
    from types import SimpleNamespace

    from vibesynergy.portal import prefs

    def request(cookie: str | None, accept: str) -> Any:
        return SimpleNamespace(
            cookies={"vibesynergy-language": cookie} if cookie else {},
            headers={"accept-language": accept},
        )

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    assert kb_language.for_request(request(None, "en-US"), runtime.settings) == "nl"
    assert kb_language.for_request(request("en", "nl"), runtime.settings) == "en"
    prefs.save(runtime.settings.data_dir, {"language": "auto"})
    assert kb_language.for_request(request(None, "en-US"), runtime.settings) == "en"


def test_the_english_view_keeps_the_structured_block(runtime) -> None:
    drop_workout_method(runtime)
    kb_seeds.sync(runtime.engine)
    en = knowledge.get_article(runtime.engine, "method-maf", language="en")
    nl = knowledge.get_article(runtime.engine, "method-maf", language="nl")
    assert en["body_md"].startswith("# Method: MAF") and en["body_md"].count("```toml") == 1
    assert 'id = "maf"' in en["body_md"] and "Kernprincipes" not in en["body_md"]
    assert nl["body_md"].count("```toml") == 1 and "Core principles" not in nl["body_md"]


def test_an_own_article_is_never_marked_only_in_dutch(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="my-own-notes",
        author="user",
        title="My own notes",
        body_md="Written in English by its author.",
        topic="custom-article",
        evidence_grade="D",
        layer=kb_seeds.PRIVATE,
    )
    shown = knowledge.get_article(runtime.engine, "my-own-notes", language="en")
    assert shown["body_md"] == "Written in English by its author." and not shown["fallback"]


def test_the_coach_gets_a_language_line_only_for_another_language(runtime) -> None:
    from vibesynergy.coach_runner import context
    from vibesynergy.portal import prefs

    plain = (
        "Advies eerst, gewone coachtaal, hoogstens één kanttekening, cijfers vertaald naar "
        "betekenis, kort. Bronnen en herkomst alleen intern."
    )
    for choice in ("nl", "auto"):
        prefs.save(runtime.settings.data_dir, {"language": choice})
        assert context._communication(runtime, None, {}) == plain
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    told = context._communication(runtime, None, {})
    assert told.startswith("Taal van alles wat je schrijft: English") and told.endswith(plain)
