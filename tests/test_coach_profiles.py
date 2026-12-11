"""AI coach profiles (#468): seeds, choice, own version, and the prompt block."""

from __future__ import annotations

from vibesynergy.coach_runner import context
from vibesynergy.query import coach_profiles, kb_seeds, knowledge

SLUG = "coach-profile-calm-mentor"


def _seed(engine) -> None:
    for seed in kb_seeds.load():
        if seed.topic == coach_profiles.TOPIC:
            knowledge.upsert_article(
                engine,
                slug=seed.slug,
                title=seed.title,
                body_md=seed.body_md,
                topic=seed.topic,
                author="seed:docs/kb",
            )


def test_four_seeded_profiles_in_both_languages(runtime) -> None:
    _seed(runtime.engine)
    for lang in ("nl", "en"):
        found = coach_profiles.listing(runtime.engine, lang)["profiles"]
        assert len(found) == 4
        assert all(p["name"] and p["line"] and len(p["text"]) > 200 for p in found)
    assert coach_profiles.listing(runtime.engine, "en")["chosen"] == ""


def test_no_profile_no_text_then_choice_reaches_the_block(runtime) -> None:
    _seed(runtime.engine)
    assert coach_profiles.block(runtime.engine, "nl") == ""
    coach_profiles.choose(runtime.engine, {"profile": SLUG, "humour": "none"})
    text = coach_profiles.block(runtime.engine, "en")
    assert "Calm mentor" in text and "humor: geen" in text
    # Safety is stated above the profile in the block, and the fixed prompt comes first.
    assert text.index("Veiligheid") < text.index("Profiel:")


def test_own_text_wins_and_reset_returns_the_ready_made_one(runtime) -> None:
    _seed(runtime.engine)
    coach_profiles.choose(runtime.engine, {"profile": SLUG})
    coach_profiles.save_custom(runtime.engine, SLUG, "Altijd kort en vriendelijk.")
    assert "Altijd kort en vriendelijk." in coach_profiles.block(runtime.engine, "nl")
    own = [p for p in coach_profiles.listing(runtime.engine)["profiles"] if p["slug"] == SLUG]
    assert own[0]["custom"] and own[0]["custom_text"] == "Altijd kort en vriendelijk."
    coach_profiles.reset_custom(runtime.engine, SLUG)
    assert "Altijd kort" not in coach_profiles.block(runtime.engine, "nl")


def test_unknown_profile_is_refused(runtime) -> None:
    _seed(runtime.engine)
    try:
        coach_profiles.choose(runtime.engine, {"profile": "nope"})
    except LookupError:
        return
    raise AssertionError("expected LookupError")


def test_the_block_is_in_the_cached_prefix(runtime) -> None:
    assert "coach_profile" in context.PREFIX_BLOCKS
    assert "coach_profile" in context.BLOCKS


def test_the_portal_routes_choose_customise_and_reset(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    _seed(runtime.engine)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    data = client.get("/api/coach/profiles?lang=en", headers=headers).json()["data"]
    assert len(data["profiles"]) == 4 and data["chosen"] == ""
    assert (
        client.post("/api/coach/policy", json={"profile": "nope"}, headers=headers).status_code
        == 404
    )
    assert client.post("/api/coach/policy", json={"tone": "x"}, headers=headers).status_code == 400
    ok = client.post(
        "/api/coach/policy", json={"profile": SLUG, "humour": "often"}, headers=headers
    )
    assert ok.status_code == 200
    put = client.put(
        "/api/coach/profile/custom",
        json={"profile": SLUG, "text": "Mijn eigen tekst."},
        headers=headers,
    )
    assert put.status_code == 200
    data = client.get("/api/coach/profiles?lang=nl", headers=headers).json()["data"]
    assert data["chosen"] == SLUG and data["humour"] == "often"
    assert any(p["custom_text"] == "Mijn eigen tekst." for p in data["profiles"])
    reset = client.put(
        "/api/coach/profile/custom", json={"profile": SLUG, "reset": True}, headers=headers
    )
    assert reset.status_code == 200
    assert not any(
        p["custom"]
        for p in client.get("/api/coach/profiles", headers=headers).json()["data"]["profiles"]
    )
