"""The coach's public insight in the VibeSynergy block; every provider is synthetic."""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select
from test_coach_predictions import _call
from test_evidence import START, put
from test_publication import DEFAULT_OPENER, garmin_activity
from test_publication_auto import NOW, switch_on
from test_publication_targets import FakeGarmin, FakeStrava

from vibesynergy.query import (
    coach_workouts,
    publication,
    publication_auto,
    publication_insight,
    publication_plugins,
)
from vibesynergy.store.schema import audit_log, publication_ledger

DAY = START.date()
PUBLIC = "Rustige duurrit precies volgens plan. Een goede start van het blok."
PRIVATE = "Knie deed weer pijn, slecht geslapen"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(publication_plugins, "_weather", lambda *_: None)
    monkeypatch.setattr(publication_plugins, "_quote", lambda *_: None)


@pytest.fixture
def fakes(runtime, monkeypatch):
    a = garmin_activity()
    put(runtime, "garmin", a)
    put(runtime, "strava", replace(a, source_id="2", name="Strava title"))
    strava, garmin = FakeStrava(), FakeGarmin()
    monkeypatch.setattr(
        publication, "provider", lambda _rt, dest: strava if dest == "strava" else garmin
    )
    return strava, garmin


def write(runtime, key, **kwargs):
    values = {
        "entry_type": "activity_assessment",
        "summary": "Private coach summary.",
        "details": PRIVATE,
        "idempotency_key": key,
        "for_date": DAY,
        "author": "client:synthetic",
    }
    return coach_workouts.coach_write(runtime.engine, **(values | kwargs))


def audits(runtime, action):
    with runtime.engine.connect() as conn:
        rows = conn.execute(
            select(audit_log).where(audit_log.c.action == action).order_by(audit_log.c.id)
        )
        return rows.mappings().all()


def test_no_insight_means_no_line(runtime, fakes):
    item = publication.preview(runtime, "garmin:1", "strava", language="nl")
    assert "AI inzicht" not in item["owned_block"]
    assert item["insight"] == {"state": "missing"}


def test_only_the_public_insight_is_published(runtime, fakes):
    entry = write(runtime, "a", activity_id="strava:2", public_insight=f"  {PUBLIC}\n")
    assert entry["meta"]["activity_id"] == "garmin:1"  # linked to the group, any id given
    assert entry["meta"]["public_insight"] == PUBLIC
    item = publication.preview(runtime, "garmin:1", "strava", language="nl")
    assert item["owned_block"].startswith(
        f"{DEFAULT_OPENER}\n-Persoonlijke AI inzicht: {PUBLIC}\n-Garmin stats:\n"
    )
    assert item["insight"] == {"state": "present", "entry_id": entry["id"]}
    for private in (PRIVATE, "Private coach summary"):
        assert private not in item["description"]


def test_insight_follows_the_activity_when_garmin_arrives_later(runtime, monkeypatch):
    """Written while only Strava had it; the group then becomes garmin:1 (1 Nov)."""
    monkeypatch.setattr(publication, "provider", lambda *_: FakeStrava())
    a = garmin_activity()
    put(runtime, "strava", replace(a, source_id="2", name="Strava title"))
    entry = write(runtime, "a", activity_id="strava:2", public_insight=PUBLIC)
    assert entry["meta"]["activity_id"] == "strava:2"
    put(runtime, "garmin", a)
    found = publication_insight.for_activity(runtime.engine, "garmin:1")
    assert found and found["entry_id"] == entry["id"]


def test_entry_without_public_insight_never_reaches_the_block(runtime, fakes):
    write(runtime, "a", evidence_refs=["garmin:1"])
    write(runtime, "b", activity_id="garmin:1")
    assert publication_insight.for_activity(runtime.engine, "garmin:1") is None


def test_newest_entry_wins_and_empty_withdraws(runtime, fakes):
    write(runtime, "a", activity_id="garmin:1", public_insight="Eerste versie.")
    second = write(runtime, "b", activity_id="garmin:1", public_insight=PUBLIC)
    assert publication_insight.for_activity(runtime.engine, "strava:2")["entry_id"] == second["id"]
    write(runtime, "c", activity_id="garmin:1", public_insight="")
    assert publication_insight.for_activity(runtime.engine, "garmin:1") is None


def test_marker_convention_uses_the_summary(runtime, fakes):
    """Entries written before the field existed: details start with public_insight."""
    entry = write(
        runtime,
        "a",
        summary=PUBLIC,
        details="public_insight (v2). HR 117/131; private numbers",
        evidence_refs=["garmin:1"],
    )
    found = publication_insight.for_activity(runtime.engine, "garmin:1")
    assert found["text"] == PUBLIC and found["entry_id"] == entry["id"]
    # Linked to more than one activity: ambiguous, so not used.
    put(runtime, "garmin", replace(garmin_activity(), source_id="9", start_utc=NOW))
    write(
        runtime,
        "b",
        summary="Brick.",
        details="public_insight.",
        evidence_refs=["garmin:1", "garmin:9"],
    )
    assert publication_insight.for_activity(runtime.engine, "garmin:1")["entry_id"] == entry["id"]
    # Not a marker: a word that only starts with it.
    write(
        runtime, "c", summary="Nope.", details="public_insights later", evidence_refs=["garmin:1"]
    )
    assert publication_insight.for_activity(runtime.engine, "garmin:1")["entry_id"] == entry["id"]


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"public_insight": PUBLIC}, "activity_id"),
        ({"activity_id": "garmin:1", "public_insight": "x" * 301}, "300"),
        ({"activity_id": "garmin:1", "public_insight": "[/*] trick"}, r"\[, \]"),
        ({"activity_id": "garmin:1", "public_insight": "end */"}, r"\*/"),
        ({"activity_id": "garmin:404", "public_insight": PUBLIC}, "no activity"),
        ({"entry_type": "evening", "activity_id": "garmin:1", "public_insight": PUBLIC}, "belong"),
    ],
)
def test_invalid_public_insight_is_refused(runtime, fakes, kwargs, match):
    with pytest.raises(ValueError, match=match):
        write(runtime, "bad", **kwargs)


def test_a_bad_marker_summary_is_left_out_not_shortened(runtime, fakes):
    write(runtime, "a", summary="y" * 400, details="public_insight", evidence_refs=["garmin:1"])
    assert publication_insight.for_activity(runtime.engine, "garmin:1") is None


def test_later_insight_updates_the_published_block_and_the_garmin_copy(runtime, fakes):
    strava, garmin = fakes
    switch_on(runtime, language="nl")
    assert publication_auto.run(runtime, now=NOW)["published"] == 1
    assert "AI inzicht" not in strava.text
    assert publication_auto.refresh_candidates(runtime, now=NOW) == []
    # The athlete adds own text above the block on Strava; the coach writes the insight.
    strava.text = "Eigen woorden van mij\n\n" + strava.text.split("\n\n", 1)[1]
    entry = write(runtime, "a", activity_id="garmin:1", public_insight=PUBLIC)
    later = NOW + timedelta(hours=3)
    assert publication_auto.due(runtime, now=later)
    summary = publication_auto.run(runtime, now=later)
    assert summary["insight_updated"] == 1 and summary["published"] == 0
    assert strava.text.startswith(
        f"Eigen woorden van mij\n\n{DEFAULT_OPENER}\n-Persoonlijke AI inzicht: {PUBLIC}\n"
    )
    assert garmin.text.endswith(strava.text.split("\n\n", 1)[1])
    # Garmin keeps its own text: the Strava text is the text sync's, which is off (#175).
    assert garmin.text.startswith("Garmin words\n\n")
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(publication_ledger)).mappings().all()
    assert {(r["source"], r["state"]) for r in rows} == {
        ("strava", "verified"),
        ("garmin", "verified"),
    }
    assert all(PUBLIC in r["owned_block"] for r in rows)
    [insight_audit] = audits(runtime, "publication.insight")
    assert insight_audit["outcome"] == "ok" and insight_audit["detail"]["entry_id"] == entry["id"]
    assert PUBLIC not in str(insight_audit["detail"])
    assert [r["target"] for r in audits(runtime, "publication.update")] == ["strava:2", "garmin:1"]
    # Idempotent: nothing more to do, nothing written again.
    writes = len(strava.writes)
    assert not publication_auto.due(runtime, now=later + timedelta(minutes=5))
    assert publication_auto.run(runtime, now=later + timedelta(minutes=5))["insight_updated"] == 0
    assert len(strava.writes) == writes
    # A redo (#158): a newer entry with its own key replaces the line on both.
    write(runtime, "a-redo", activity_id="garmin:1", public_insight="Rustige trail, in Z2.")
    assert publication_auto.run(runtime, now=later + timedelta(minutes=7))["insight_updated"] == 1
    assert "Rustige trail, in Z2." in strava.text and PUBLIC not in strava.text
    assert garmin.text.endswith(strava.text.split("\n\n", 1)[1])
    # Withdrawn: the line goes again.
    write(runtime, "b", activity_id="garmin:1", public_insight="")
    assert publication_auto.run(runtime, now=later + timedelta(minutes=10))["insight_updated"] == 1
    assert "AI inzicht" not in strava.text and "Eigen woorden van mij" in strava.text


def test_hand_edited_block_is_left_for_review(runtime, fakes):
    strava, garmin = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    strava.text = strava.text.replace("Training load", "Mijn eigen load")
    write(runtime, "a", activity_id="garmin:1", public_insight=PUBLIC)
    writes = len(strava.writes)
    summary = publication_auto.run(runtime, now=NOW + timedelta(hours=1))
    # Strava is left for review; Garmin, untouched there, still gets the insight (#228).
    assert summary["review"] == 1 and summary["insight_updated"] == 1
    assert len(strava.writes) == writes and "Mijn eigen load" in strava.text
    assert PUBLIC in garmin.text
    assert [a["outcome"] for a in audits(runtime, "publication.insight")] == ["needs_review", "ok"]
    # Not retried for the same insight.
    assert publication_auto.refresh_candidates(runtime, now=NOW + timedelta(days=1)) == []


def _blocks(text):
    return text.count(DEFAULT_OPENER)


def test_insight_written_between_the_preview_and_the_write_is_published(runtime, fakes):
    """#228: the coach writes the insight seconds after the run read the description. The
    publish then sees a newer preview: it previews again instead of leaving it for review."""
    strava, garmin = fakes
    switch_on(runtime, language="nl")
    read = strava.read

    def read_then_insight(source_id):
        found = read(source_id)
        if strava.reads == 2:  # after the run's own preview, inside the guarded write
            write(runtime, "a", activity_id="garmin:1", public_insight=PUBLIC)
        return found

    strava.read = read_then_insight
    summary = publication_auto.run(runtime, now=NOW)
    assert summary["published"] == 1 and summary["review"] == 0 and summary["failed"] == 0
    assert f"-Persoonlijke AI inzicht: {PUBLIC}" in strava.text and _blocks(strava.text) == 1
    assert PUBLIC in garmin.text and _blocks(garmin.text) == 1
    assert len(strava.writes) == 1  # one write, with the insight
    assert publication_auto.refresh_candidates(runtime, now=NOW) == []
    assert publication_auto.run(runtime, now=NOW + timedelta(minutes=5))["insight_updated"] == 0
    assert len(strava.writes) == 1


def test_a_stale_preview_is_retried_not_left_for_review(runtime, fakes, monkeypatch):
    """A preview that keeps changing fails this run and is tried again later (#228)."""
    switch_on(runtime)
    publish = publication.publish
    changing = [True]

    def stale(*args, **kwargs):
        if changing[0]:
            raise publication.Stale("The description changed; preview it again before publishing")
        return publish(*args, **kwargs)

    monkeypatch.setattr(publication, "publish", stale)
    summary = publication_auto.run(runtime, now=NOW)
    assert summary["failed"] == 1 and summary["review"] == 0
    assert publication_auto.attempts(runtime)["2"]["state"] == "failed"
    changing[0] = False
    later = NOW + publication_auto.RETRY + timedelta(minutes=1)
    assert publication_auto.run(runtime, now=later)["published"] == 1


def test_removed_section_is_shown_and_can_be_put_back(runtime, fakes):
    """#228: an app with the old text open saved over the section on Strava. The run never
    overwrites that, Garmin still gets the insight, the workout page says so, and the
    athlete can put the section back below the text that is there now."""
    from vibesynergy.query import workout_page

    strava, garmin = fakes
    switch_on(runtime, language="nl")
    assert publication_auto.run(runtime, now=NOW)["published"] == 1
    strava.text = "Strava words"  # the section is gone; nothing else is left of it
    write(runtime, "a", activity_id="garmin:1", public_insight=PUBLIC)
    writes = len(strava.writes)
    later = NOW + timedelta(minutes=10)
    summary = publication_auto.run(runtime, now=later)
    assert summary["review"] == 1 and summary["insight_updated"] == 1
    assert strava.text == "Strava words" and len(strava.writes) == writes  # no silent overwrite
    assert PUBLIC in garmin.text and _blocks(garmin.text) == 1
    state = workout_page.publish_state(runtime, "garmin:1")
    assert state["state"] == "published" and state["needs_review"] == ["strava"]
    # Not retried by itself.
    assert publication_auto.run(runtime, now=later + timedelta(hours=1))["review"] == 0
    assert len(strava.writes) == writes
    # The athlete wrote more in the meantime; putting the section back keeps all of it.
    strava.text = "Strava words\n\nNog een regel van mij"
    done = workout_page.restore_section(runtime, "garmin:1", "strava", language="nl")
    assert done["publish"]["needs_review"] == []
    assert strava.text.startswith(
        f"Strava words\n\nNog een regel van mij\n\n{DEFAULT_OPENER}\n"
        f"-Persoonlijke AI inzicht: {PUBLIC}\n"
    )
    assert _blocks(strava.text) == 1 and len(strava.writes) == writes + 1
    assert publication.human_text(strava.text) == "Strava words\n\nNog een regel van mij"
    # Idempotent: again, or the next run, writes nothing.
    workout_page.restore_section(runtime, "garmin:1", "strava", language="nl")
    assert publication_auto.run(runtime, now=later + timedelta(hours=2))["insight_updated"] == 0
    assert len(strava.writes) == writes + 1 and _blocks(strava.text) == 1
    # A later insight follows on Strava again.
    write(runtime, "b", activity_id="garmin:1", public_insight="Rustige trail, in Z2.")
    assert publication_auto.run(runtime, now=later + timedelta(hours=3))["insight_updated"] == 1
    assert "Rustige trail, in Z2." in strava.text and PUBLIC not in strava.text
    assert _blocks(strava.text) == 1 and "Nog een regel van mij" in strava.text


def test_an_edited_section_is_never_put_back_over_the_edit(runtime, fakes):
    from vibesynergy.query import workout_page

    strava, _ = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    strava.text = strava.text.replace("Training load", "Mijn eigen load")
    writes = len(strava.writes)
    with pytest.raises(workout_page.NotPublishable) as caught:
        workout_page.restore_section(runtime, "garmin:1", "strava")
    assert caught.value.code == "section_changed"
    assert len(strava.writes) == writes and "Mijn eigen load" in strava.text
    # Without the athlete's request a removed section is still a conflict, never re-added.
    strava.text = "Strava words"
    with pytest.raises(publication.Conflict, match="review"):
        publication.preview(runtime, "garmin:1", "strava")


def test_activity_list_shows_what_still_lacks_an_insight(runtime, fakes):
    listing = publication_insight.recent(runtime, days=2, today=DAY)
    assert listing["missing"] == ["garmin:1"]
    assert listing["activities"][0]["strava"] == "not_published"
    # Whether it is public on Strava plays no part (#146 follow-up).
    assert "strava_public" not in listing["activities"][0]
    write(runtime, "a", activity_id="garmin:1", public_insight=PUBLIC)
    listing = publication_insight.recent(runtime, days=2, today=DAY)
    assert listing["missing"] == [] and listing["activities"][0]["insight"] == "present"
    assert publication_insight.recent(runtime, days=2, today=DAY + timedelta(days=5)) == {
        "activities": [],
        "missing": [],
    }
    with pytest.raises(ValueError):
        publication_insight.recent(runtime, days=30)


def test_mcp_write_and_list(runtime, fakes):
    written = _call(
        runtime,
        None,
        "vibesynergy_coach_write",
        {
            "entry_type": "activity_assessment",
            "summary": "Private summary.",
            "idempotency_key": "mcp-insight-1",
            "for_date": DAY.isoformat(),
            "activity_id": "strava:2",
            "public_insight": PUBLIC,
        },
    )
    assert not written.is_error
    assert written.structured_content["data"]["meta"]["public_insight"] == PUBLIC
    refused = _call(
        runtime,
        None,
        "vibesynergy_coach_write",
        {
            "entry_type": "activity_assessment",
            "summary": "x",
            "idempotency_key": "mcp-insight-2",
            "for_date": DAY.isoformat(),
            "public_insight": PUBLIC,
        },
    )
    assert refused.is_error
    listed = _call(runtime, None, "vibesynergy_activity_insights", {"days": 14})
    assert not listed.is_error
    # The synthetic activity is weeks ago; the shape is what matters here.
    assert set(listed.structured_content["data"]) >= {"activities", "missing"}
    assert _call(runtime, None, "vibesynergy_activity_insights", {"days": 30}).is_error


def test_a_lab_result_never_reaches_the_public_line(runtime, fakes):
    """#219: the write refuses a line that names a lab test, and a line stored before the
    athlete's own test existed is no longer published. Made-up values."""
    from vibesynergy.query import lab_results

    with pytest.raises(ValueError, match="INS-2"):
        write(runtime, "lab-1", activity_id="garmin:1", public_insight="Sterk, ferritine 12.")
    line = "Strong ride, the made-up marker held."
    write(runtime, "lab-2", activity_id="garmin:1", public_insight=line)
    assert line in publication.preview(runtime, "garmin:1", "strava", language="nl")["owned_block"]
    lab_results.add(
        runtime.engine,
        day=DAY,
        test="Made-up marker",
        value=9,
        unit="U/L",
        ref_high=5,
        author="user",
        today=DAY,
    )
    block = publication.preview(runtime, "garmin:1", "strava", language="nl")["owned_block"]
    assert "marker" not in block and "U/L" not in block
    with pytest.raises(ValueError, match="INS-2"):
        write(runtime, "lab-3", activity_id="garmin:1", public_insight=line)
    with pytest.raises(ValueError, match="INS-2"):
        write(runtime, "lab-4", activity_id="garmin:1", workout_name="Made-up marker ride")
