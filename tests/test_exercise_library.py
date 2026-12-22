"""The exercise library (#300, part 1): every exercise a workout can name is explained once in
the knowledge base (nl + en), found by id, name or Garmin code, and read by the AI coach and
the portal. Synthetic data only."""

from __future__ import annotations

import json

import anyio
import pytest
from mcp import Client
from tests_helpers import as_seed

from vibesynergy.query import exercise_library, kb_seeds, knowledge, plan_methods, workout_method


def _seed_library() -> exercise_library.Library:
    return exercise_library.load(None)


def _template_exercises() -> list[tuple[str, str, str]]:
    """(template, code, label) of every exercise the workout method and the training methods'
    own templates name."""
    found: list[tuple[str, str, str]] = []

    def collect(templates: dict) -> None:
        for tid, values in templates.items():
            if not isinstance(values, dict):
                continue
            for ex in values.get("exercises") or []:
                if isinstance(ex, dict):
                    for lang in workout_method.LANGS:  # the label in each language (#273)
                        label = workout_method.word(ex.get("label"), lang)
                        found.append((tid, str(ex.get("code", "")), label))

    data, _errors = workout_method.parse(workout_method.seed_body())
    collect(data or {})
    for seed in kb_seeds.load():
        if seed.slug.startswith(plan_methods.PREFIX):
            defn = plan_methods.definition({"slug": seed.slug, "body_md": seed.body_md})
            collect(plan_methods.method_templates(defn))
    return found


# --- the seeds -------------------------------------------------------------------------------


def test_every_exercise_a_template_names_has_an_entry() -> None:
    """The guard of the library: a template that names an exercise without an entry fails."""
    library = _seed_library()
    named = _template_exercises()
    assert len(named) > 100
    missing = [
        f"{tid}: {code} {label!r}"
        for tid, code, label in named
        if exercise_library.resolve(library, code, label) is None
    ]
    assert not missing, "add these to an exercises-* article in docs/kb:\n" + "\n".join(missing)


def test_the_seeds_read_without_problems_and_cover_every_category() -> None:
    library = _seed_library()
    assert library.problems == []
    assert set(library.articles) == set(exercise_library.SLUGS)
    assert all(a["source"] == "seed" for a in library.articles.values())
    categories = {e["category"] for e in library.entries.values()}
    assert categories == set(exercise_library.CATEGORIES)
    assert len(library.entries) >= 60
    for slug in exercise_library.SLUGS:
        seed = next(s for s in kb_seeds.load() if s.slug == slug)
        assert len(seed.body_md) < knowledge.BODY_MAX, slug


def test_every_entry_has_both_languages_and_the_full_explanation() -> None:
    for entry_id, entry in _seed_library().entries.items():
        for key in ("name", "summary", "cue", "lighter", "harder", "careful", "area"):
            assert entry[key]["nl"] and entry[key]["en"], f"{entry_id}.{key}"
        assert 3 <= len(entry["steps"]["nl"]) == len(entry["steps"]["en"]) <= 5, entry_id
        assert 1 <= len(entry["mistakes"]["nl"]) == len(entry["mistakes"]["en"]) <= 3, entry_id
        assert "image" not in entry  # pictures come from a picture set (#300 part 2)


def test_the_rules_an_entry_cites_exist() -> None:
    rules = kb_seeds.product_rule_ids()
    slugs = kb_seeds.product_slugs()
    for entry_id, entry in _seed_library().entries.items():
        for ref in entry.get("kb") or []:
            assert ref in rules or ref in slugs, f"{entry_id}: {ref}"


# --- finding an entry ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("romanian_deadlift", "romanian_deadlift"),
        ("Roemeense deadlift", "romanian_deadlift"),
        ("Romanian deadlift", "romanian_deadlift"),
        ("rdl", "romanian_deadlift"),
        ("DEADLIFT/ROMANIAN_DEADLIFT", "romanian_deadlift"),
        ("squat/goblet_squat", "goblet_squat"),
        ("Op één been staan", "single_leg_balance"),
        ("op een been staan", "single_leg_balance"),
        ("Pallof hold", "pallof_hold"),
        ("Lat", "lat_stretch"),
        ("Lat pulldown", "lat_pulldown"),
    ],
)
def test_an_entry_is_found_by_id_name_or_code(query: str, expected: str) -> None:
    assert exercise_library.find(_seed_library(), query) == expected


def test_a_line_resolves_by_code_then_by_the_start_of_its_label() -> None:
    library = _seed_library()
    assert exercise_library.resolve(library, "PLANK/SIDE_PLANK", "anything") == "side_plank"
    # No Garmin exercise: the label's start names it, at a word boundary.
    assert (
        exercise_library.resolve(library, "timed", "Foamroller kuit: langzaam rollen")
        == "foam_roll_calf"
    )
    assert exercise_library.resolve(library, "timed", "Nekwervels draaien") is None
    assert exercise_library.resolve(library, "timed", "Nek: schouder laag") == "neck_stretch"
    assert exercise_library.resolve(library, "warmup", "5' rustig fietsen") is None
    assert exercise_library.resolve(library, None, None) is None


def test_a_lookup_without_a_match_names_the_closest() -> None:
    with pytest.raises(LookupError, match="did you mean"):
        exercise_library.lookup(None, "superplank")
    with pytest.raises(LookupError, match="no exercise"):
        exercise_library.lookup(None, "zzz")


# --- the form --------------------------------------------------------------------------------


def _entry(**changes) -> dict:
    entry = dict(_seed_library().entries["plank"])
    entry.pop("id")
    entry.pop("article")
    entry.update(changes)
    return entry


def test_check_entry_names_what_is_wrong() -> None:
    assert exercise_library.check_entry("plank", _entry()) == []
    assert exercise_library.check_entry("Plank!", _entry()) != []
    wrong = exercise_library.check_entry(
        "plank",
        _entry(
            category="yoga",
            cue={"nl": "Recht"},
            steps={"nl": ["een"], "en": ["one"]},
            garmin=["plank"],
            image={"file": "plank.svg"},
            colour="red",
        ),
    )
    joined = "\n".join(wrong)
    # Pictures come from a picture set (#300 part 2), not from the article.
    for part in ("category", "cue", "steps", "garmin", "image", "colour"):
        assert f"plank.{part}" in joined, part


# --- the install's own article ---------------------------------------------------------------


def _article(slug: str) -> str:
    return next(s.body_md for s in kb_seeds.load() if s.slug == slug)


def test_the_installs_article_wins_and_a_broken_one_falls_back_to_the_seed(runtime) -> None:
    body = _article("exercises-core").replace(
        'cue.en = "Line from head to heels, push the floor away with your forearms."',
        'cue.en = "Long line, slow breath."',
    )
    knowledge.upsert_article(
        as_seed(runtime.engine, "exercises-core"),
        slug="exercises-core", author="test", title="Core", topic="exercises",
        body_md=body, evidence_grade="C", status="active",
    )  # fmt: skip
    library = exercise_library.load(runtime.engine)
    assert library.entries["plank"]["cue"]["en"] == "Long line, slow breath."
    assert library.articles["exercises-core"]["source"] == "knowledge_base"
    assert library.articles["exercises-strength"]["source"] in {"seed", "knowledge_base"}

    knowledge.upsert_article(
        as_seed(runtime.engine, "exercises-core"),
        slug="exercises-core", author="test", body_md="No block here.",
    )  # fmt: skip
    library = exercise_library.load(runtime.engine)
    assert library.articles["exercises-core"]["source"] == "seed"
    assert "plank" in library.entries
    assert any("exercises-core" in p for p in library.problems)


# --- the readers -----------------------------------------------------------------------------


def test_the_portal_gets_one_language_and_the_names_longest_first(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    data = client.get("/api/exercises/library", params={"lang": "nl"}).json()["data"]
    assert data["entries"]["plank"]["name"] == "Plank op de onderarmen"
    assert data["entries"]["plank"]["steps"][0].startswith("Lig op je buik")
    assert data["codes"]["PLANK/PLANK"] == "plank"
    lengths = [len(name) for name, _id in data["names"]]
    assert lengths == sorted(lengths, reverse=True)
    assert "timed" in data["no_code"]
    english = client.get("/api/exercises/library").json()["data"]
    assert english["entries"]["plank"]["name"] == "Forearm plank"


def test_a_share_link_may_read_the_library() -> None:
    from vibesynergy.portal.share import Share

    share = Share(id="s", title="Example", pages=("schedule",), can_write=False)
    assert share.allows("GET", "/exercises/library")
    assert not share.allows("POST", "/exercises/library")


def _tool(rt, args: dict) -> tuple[bool, dict | str]:
    from vibesynergy.mcp.server import build_server

    async def go():
        async with Client(build_server(rt)) as client:
            return await client.call_tool("vibesynergy_exercises", args)

    result = anyio.run(go)
    text = result.content[0].text if result.content else ""
    if result.is_error:
        return True, text
    found = result.structured_content or json.loads(text)
    return False, found.get("data", found)


def test_the_ai_coach_reads_an_entry_in_both_languages(runtime) -> None:
    error, out = _tool(runtime, {"exercise": "Bulgaarse split squat"})
    assert not error, out
    assert isinstance(out, dict)
    entry = out["entry"]
    assert entry["id"] == "bulgarian_split_squat"
    assert entry["name"] == {"nl": "Bulgaarse split squat", "en": "Bulgarian split squat"}
    assert isinstance(entry["pictures"], list) and entry["category"] == "strength"
    assert out["article"]["slug"] == "exercises-strength"

    error, text = _tool(runtime, {"exercise": "no such thing"})
    assert error and "no exercise" in str(text)

    error, listing = _tool(runtime, {})
    assert not error and isinstance(listing, dict)
    assert any(item["id"] == "plank" for item in listing["library"])
    assert listing["exercises"] == []
