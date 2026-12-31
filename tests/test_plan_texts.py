"""The plan builder's warnings follow the athlete's language (#273); Dutch stays as stored."""

from __future__ import annotations

from typing import Any

import pytest

from vibesynergy.query import plan_builder, plan_changes, plan_preferences, plan_texts

WEEKS = ["2026-03-02", "2026-03-09"]


def _flags() -> list[dict[str, Any]]:
    below = {"run": [("2026-03-02", 300.0), ("2026-03-09", 240.0)]}
    weeks = [
        {
            "start": "2026-03-02",
            "checks": [{"kind": "dropped", "sport": "run", "role": "key1", "why": "hard_days"}],
        }
    ]
    mob = {"per_week": 2, "minutes": 15, "placement": "after_easy"}
    return [
        *plan_builder.completeness_notes(weeks, 3, below),
        plan_texts.with_text(
            {"kind": "mobility", **mob, "from_method": list(plan_builder.MOBILITY_KEYS)}
        ),
        plan_texts.with_text({"kind": "core", **mob, "from_method": ["minutes"]}),
        {
            "kind": "setting",
            "setting": "taper_weeks",
            "chosen": 3,
            "used": 1,
            "race": "Test Marathon",
        },
        {
            "kind": "setting",
            "setting": "core.per_week",
            "from_method": 2,
            "placement": "after_easy",
            "days": None,
            "used": 1,
            "weeks": 2,
            "text": "Core en stabiliteit 2 keer per week, zoals je methode zegt (na een rustige "
            "training), paste in 2 weken niet: daar minder, minstens 1 keer.",
        },
    ]


def test_dutch_is_the_stored_text():
    flags = _flags()
    dutch = plan_changes._warnings(flags, "nl")  # pyright: ignore[reportPrivateUsage]
    assert dutch == plan_changes._warnings(flags)  # pyright: ignore[reportPrivateUsage]
    assert [w["text"] for w in dutch if w["kind"] != "setting"] == [
        f["text"] for f in flags if f["kind"] != "setting"
    ]
    assert "Je gekozen afbouw van 3 weken paste niet vóór Test Marathon" in dutch[-2]["text"]


def test_english_warnings_have_no_dutch_and_no_kb_keys():
    english = plan_changes._warnings(_flags(), "en")  # pyright: ignore[reportPrivateUsage]
    kinds = [w["kind"] for w in english]
    assert kinds == ["relocated", "incomplete", "limits", "mobility", "core", "setting", "setting"]
    texts = [w["text"] for w in english]
    assert texts[0].startswith("3 sessions could not go on their day")
    assert "key session running did not fit anywhere (the hard-day rule)" in texts[1]
    assert "Weeks of 02-03-2026." in texts[1]
    assert texts[2].startswith("Your hours target is higher than the sessions can hold in 2 weeks")
    assert "running up to 5.0 h under the target (02-03-2026, 09-03-2026)" in texts[2]
    assert texts[3] == (
        "Mobility: 2 per week, 15 minutes, after an easy session. "
        "This is the training method's default."
    )
    assert "From the training method: length." in texts[4]
    assert (
        texts[5] == "Your chosen taper of 3 weeks did not fit before Test Marathon: 1 week instead."
    )
    assert texts[6].startswith("Core and stability 2 per week, as your method says (after an easy")
    for text in texts:
        for dutch in (" je ", "Je ", " de ", "sessie ", "uur", " weken ", "[", "kennisbank"):
            assert dutch not in text.replace("knowledge base", ""), (dutch, text)


def test_one_session_is_singular_in_english():
    text = plan_texts.text({"kind": "relocated", "count": 1, "text": "x"}, "en")
    assert text.startswith("1 session could not go on its day")
    assert "and is on another free day" in text


def test_a_flag_without_its_values_keeps_the_stored_text():
    old = {"kind": "incomplete", "problem": "dropped", "text": "Oude tekst."}
    assert plan_texts.text(old, "en") == "Oude tekst."
    assert plan_texts.text({"kind": "limits", "text": "Oud."}, "en") == "Oud."


def test_plan_language_follows_the_portal_choice(tmp_path):
    from vibesynergy.portal import prefs

    assert plan_changes.plan_language(tmp_path) == "nl"
    prefs.save(tmp_path, {"language": "en"})
    assert plan_changes.plan_language(tmp_path) == "en"
    prefs.save(tmp_path, {"language": "auto"})
    assert plan_changes.plan_language(tmp_path) == "nl"


# --- rules, blocks, floors and the entry text (#273, second slice) -------------------------

DUTCH_WORDS = (" je ", "Je ", " de ", "De ", "sessie ", " weken ", "kennisbank", "wedstrijd")


def _no_dutch(text: str) -> None:
    for dutch in DUTCH_WORDS:
        assert dutch not in text.replace("knowledge base", ""), (dutch, text)


def _rule_flags() -> list[dict[str, Any]]:
    rules = [f"races.A.{k}" for k in plan_texts.RACE_RULE if k != "minutes_per_km"]
    rules.append("race_length.minutes_per_km")
    flags = [plan_builder.race_rule_note(rule) for rule in rules]
    rules = [
        *plan_texts.TEST_RULE,
        "mobility",
        "mobility.rotation.run",
        "core",
        "core.rotation.ride",
        "limits",
        "limits.run.key1",
        "limits.run.easy",
        "limits.run.long.grow.step",
        "race_sim.long_share",
    ]
    flags += [plan_texts.with_text({"kind": "kb_rule_missing", "rule": r}) for r in rules]
    return flags


def test_missing_rules_follow_the_language_and_dutch_is_stored():
    flags = _rule_flags()
    dutch = plan_changes._warnings(flags, "nl")  # pyright: ignore[reportPrivateUsage]
    assert [w["text"] for w in dutch] == [f["text"] for f in flags]
    english = plan_changes._warnings(flags, "en")  # pyright: ignore[reportPrivateUsage]
    assert len(english) == len(flags)
    for flag, warning in zip(flags, english, strict=True):
        assert warning["text"] != flag["text"], flag["rule"]
        _no_dutch(warning["text"])
        assert "{" not in warning["text"]
    by_rule = {f["rule"]: w["text"] for f, w in zip(flags, english, strict=True)}
    assert by_rule["races.A.long_share"].startswith(
        "The knowledge base does not say how much of the long session stays in the week of a A race"
    )
    assert "no mobility sessions" in by_rule["mobility.rotation.run"]
    assert "no core sessions" in by_rule["core"]
    assert "key sessions together, limits.run.key" in by_rule["limits.run.key1"]
    assert (
        "long running session (limits.run.long.grow.step)" in by_rule["limits.run.long.grow.step"]
    )


def test_a_rule_without_text_or_unknown_keeps_what_is_stored():
    assert plan_texts.text({"kind": "kb_rule_missing", "rule": "blocks"}, "en") is None
    old = {"kind": "kb_rule_missing", "rule": "unknown.rule", "text": "Oud."}
    assert plan_texts.text(old, "en") == "Oud."


def test_blocks_methods_and_floors_in_english():
    race = {"title": "Test Marathon", "priority": "B", "sport": "run"}
    flags = [
        {"kind": "block", "reason": "sport", "race": {**race, "sport": "triathlon"}, "text": "x"},
        {"kind": "block", "reason": "distance", "race": race, "text": "x"},
        {"kind": "block", "reason": "accepted", "race": race, "text": "x"},
        {
            "kind": "block",
            "reason": "weeks",
            "reasons": ["weeks", "hours"],
            "race": race,
            "choices": [{"choice": "accept"}],
            "text": "x",
        },
        {"kind": "method", "rule": "method", "missing": ["b", "a"], "name": "Test", "text": "x"},
    ]
    texts = [w["text"] for w in plan_changes._warnings(flags, "en")]  # pyright: ignore
    assert texts[0].startswith("Test Marathon (B) is a triathlon: the plan makes no block")
    assert texts[1].startswith("Test Marathon has no distance")
    assert "you accept that risk" in texts[2]
    assert texts[3].startswith(
        "Test Marathon (B): the weeks until the race and your hours per week are too tight"
    )
    assert texts[4] == (
        "The method Test lacks in the knowledge base: a, b; those sessions are not in the plan."
    )
    assert plan_changes._warnings(flags, "nl")[3]["choices"] == [  # pyright: ignore
        {"choice": "accept"}
    ]
    floor = {"kind": "recent_floor", "sports": ["run", "swim"], "text": "x"}
    assert plan_texts.text(floor, "en").startswith("The first weeks keep running, swimming")


def test_the_builder_blocks_have_english_for_every_reason():
    from vibesynergy.query import race_blocks

    race = {"title": "Test Race", "priority": "B", "sport": "run"}
    block = {
        "race": race,
        "goal": "finish",
        "fits": True,
        "short_weeks": [1],
        "needed_ratio": 1.4,
        "eased_specific": True,
        "specific_per_week": 2,
        "has_finish": True,
        "key": "k",
    }
    (flag,) = race_blocks.finish_notes([block], {"hours_max": 8, "hours_min": 6})
    english = plan_texts.text(flag, "en")
    assert english and "too tight for the whole block" in english
    _no_dutch(english)


def test_the_entry_text_and_unused_preferences_follow_the_language():
    from vibesynergy.query import plan_revision

    flags = [
        {"kind": "no_clear_cause"},
        {"kind": "large_beyond_horizon"},
        {"kind": "setting", "setting": "hours_min", "chosen": 6, "used": 4.5},
        {"kind": "setting", "setting": "x.y", "chosen": 1, "used": 2},
        {"kind": "interrupted"},
        {"kind": "kb_rule_missing", "rule": "blocks"},
        {"kind": "kb_rule_missing", "rule": "tests.retest_weeks", "text": "Nederlands."},
    ]
    dutch = plan_revision._entry_text("Reden", flags)  # pyright: ignore[reportPrivateUsage]
    assert dutch == plan_revision._entry_text("Reden", flags, "nl")  # pyright: ignore
    assert "Zonder duidelijke aanleiding." in dutch and "Nederlands." in dutch
    english = plan_revision._entry_text("Reden", flags, "en")  # pyright: ignore
    lines = english.split("\n")
    assert lines[1:3] == ["No clear cause.", "Large change beyond the horizon."]
    assert lines[3].startswith("Your chosen minimum of 6 h")
    assert lines[4] == "Your chosen setting x.y (1) did not fit: 2 instead."
    assert lines[5].startswith("Interrupted: a newer change came first")
    assert lines[6] == "Rule missing in the season method: blocks."
    assert lines[7].startswith("The knowledge base does not say after how many weeks")
    before = {"doubles": True, "mobility": {"on": True, "per_week": 2}}
    dutch_w = plan_changes._unused_preferences(before, {})  # pyright: ignore
    english_w = plan_changes._unused_preferences(before, {}, "en")  # pyright: ignore
    assert dutch_w[0]["text"].startswith("Niet meer gebruikt in de schemabouwer: twee sessies")
    assert english_w[0]["text"] == (
        "No longer used in the plan builder: two sessions on one day, "
        "mobility: how often and when; this change removes them."
    )
    assert set(plan_preferences.UNUSED_LABEL) == set(plan_preferences.UNUSED_LABEL_EN)


# --- preferences, long sessions, blocks, hours and the starting point (#273, third slice) ---


def _third_flags() -> list[dict[str, Any]]:
    from vibesynergy.query import race_blocks, recent_start

    prefs = {"long_run_days": [5, 6], "swim_days": [1]}
    tally = plan_preferences.Tally()
    tally.week(
        "2026-03-02",
        [
            {"date": "2026-03-07", "pref": {"key": "long_run_days", "days": [5, 6]}},
            {"date": "2026-03-04", "pref": {"key": "swim_days", "days": [1]}, "pref_why": "rest"},
        ],
        prefs,
    )
    flags = tally.notes(prefs)
    flags += plan_preferences.conflict_notes(prefs, ("run", "swim"), [1, 5])
    flags += [
        {
            "kind": "long_start",
            "sport": "run",
            "weeks": ["2026-03-02"],
            "now": 95.2,
            "planned": 80,
            "limit": 85.0,
            "hours": True,
            "text": "Nederlands.",
        },
        {
            "kind": "grow",
            "sport": "ride",
            "weeks": ["2026-03-02", "2026-03-09"],
            "minutes": 100,
            "target": 115.0,
            "why": "step",
            "text": "Nederlands.",
        },
        *plan_builder._simulation_notes(  # pyright: ignore[reportPrivateUsage]
            [("2026-03-02", "2026-03-06")], {"long_share": 0.8}
        ),
    ]
    race = {"title": "Test Marathon", "priority": "B"}
    block = {
        "sport": "run",
        "from_week": 18,
        "sessions_before": 2,
        "sessions_sharpen": 3,
        "long_to_minutes": 105,
        "taper_weeks": 1,
        "borrowed_hours": 1.5,
    }
    flags.append(
        {
            "kind": "block_plan",
            "race": race,
            "block": {k: block.get(k) for k in race_blocks.SUMMARY_KEYS},
            "text": "Nederlands.",
        }
    )
    info = {
        "weeks": 4,
        "average": 8.5,
        "sports": {"run": 3.0, "ride": 5.5},
        "first": {"monday": "2026-03-02", "week": 6, "hours": 9.0},
        "next_recovery": {"monday": "2026-03-23", "week": None},
        "race_recovery_weeks": 2,
        "calm": True,
        "held": True,
        "missed": 1,
        "missed_counted": False,
        "longest": {"run": 95},
    }
    flags.append(
        {"kind": "recent", "info": {k: info.get(k) for k in recent_start.LINE_KEYS}, "text": "x"}
    )
    flags.append({"kind": "recent", "reason": "no_history", "text": "Nederlands."})
    caps = {"max": 8.0, "covers": "endurance", "weeks": ["2026-03-02"], "over": ["2026-03-02"]}
    flags.append({"kind": "hours_cap", "why": "minima", **caps, "text": "Nederlands."})
    flags.append({"kind": "hours_cap", "why": "agreed", **caps, "text": "Nederlands."})
    return flags


def test_third_slice_dutch_is_what_is_stored():
    flags = _third_flags()
    for flag in flags:
        assert plan_texts.text(flag, "nl") == flag["text"]
        assert plan_texts.text(flag, "auto") == flag["text"]
    assert flags[0]["text"].startswith("Je voorkeuren in het schema: zwemmen op di: 0 van 1 weken")


def test_third_slice_in_english():
    flags = _third_flags()
    texts = [plan_texts.text(f, "en") for f in flags]
    for flag, text in zip(flags, texts, strict=True):
        assert text and text != flag["text"], flag["kind"]
        _no_dutch(text)
    assert texts[0] == (
        "Your preferences in the plan: swimming on Tue: 0 of 1 weeks; "
        "long run on Sat or Sun: all 1 weeks."
    )
    assert texts[1] == (
        "Preference not met: swimming on Tue (a rest day); those weeks on Wed. Weeks of 02-03-2026."
    )
    assert texts[2] == (
        "Your day choices contradict each other: running: a day before the long session is a "
        "rest day (Sat); the rest day comes first; swimming: a swim day is a rest day (Tue); "
        "the rest day comes first."
    )
    assert texts[3] == (
        "Your long running session was about 95 minutes in recent weeks. The plan starts at 80 "
        "minutes: the method keeps it to at most 85 minutes in this phase and your hours for "
        "running do not allow more that week."
    )
    assert texts[4] == (
        "The long cycling session stays below the knowledge base's build in 2 weeks (for "
        "example 100 where 115 minutes is set): it does not grow faster per week than the "
        "step in the knowledge base. Weeks of 02-03-2026, 09-03-2026."
    )
    assert texts[5] == (
        "After a race simulation the long session soon after is 80% of its length "
        "(knowledge base): 06-03-2026."
    )
    assert texts[6] == (
        "Test Marathon (B): running block from week 18, 2→3 sessions, long session up to "
        "1h45, 1 week taper, borrows up to 1.5 h per week"
    )
    assert texts[7] == (
        "Starting point: Last 4 weeks averaged 8.5 h (running 3 · cycling 5.5); starts week 6 at "
        "9 h, "
        "the recovery week in the week of 23-03-2026 follows your rhythm; first 2 recovery "
        "weeks after your race; the first weeks do not build up faster, as you chose; "
        "you are tired, so the first week does not build; 1 missed week does not count in the "
        "average; your longest session now: running 95 min."
    )
    assert texts[8] == "No recent training found to build on: the plan starts at your chosen hours."
    assert texts[9].startswith("Your maximum of 8 hours per week (endurance only) does not fit")
    assert texts[10].startswith("Your maximum of 8 hours per week (endurance only) was not")


def test_third_slice_old_flags_keep_the_stored_text():
    for kind in (
        "preferences",
        "preference",
        "preference_conflict",
        "long_start",
        "grow",
        "race_sim",
        "block_plan",
        "hours_cap",
        "recent",
    ):
        assert plan_texts.text({"kind": kind, "text": "Oud."}, "en") == "Oud."


def test_the_fine_tuning_lines_and_the_interrupted_mark_follow_the_language(tmp_path):
    from vibesynergy.query import plan_revision

    assert plan_revision._coach_label("en") == "AI coach"  # pyright: ignore[reportPrivateUsage]
    assert plan_revision._coach_label("nl") == "AI-coach"  # pyright: ignore[reportPrivateUsage]
    flags = [{"kind": "interrupted"}, {"kind": "block_plan", "text": "x", "race": {}}]
    assert (
        plan_revision._entry_text("Reden", flags, "en")
        .split("\n")[1]
        .startswith(  # pyright: ignore
            "Interrupted: a newer change came first"
        )
    )


def test_the_swims_left_out_without_a_pool_are_told_in_both_languages() -> None:
    flag = {"kind": "equipment", "swims": 2, "text": "2 zwemtrainingen vervallen."}
    assert plan_texts.text(flag, "en") == "2 swims left out: you have no pool then."
    assert plan_texts.text(flag, "nl") == flag["text"]


def test_english_numbers_follow_the_chosen_region(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from vibesynergy.core import localisation
    from vibesynergy.portal import prefs

    settings = SimpleNamespace(data_dir=tmp_path, units="metric", temperature="c", wind="kmh")
    monkeypatch.setattr(localisation, "_active", settings)
    monkeypatch.setattr(localisation, "_cache", None)
    race = {"title": "Test Marathon", "priority": "B"}
    block = {
        "sport": "run",
        "from_week": 18,
        "sessions_before": 2,
        "sessions_sharpen": 0,
        "taper_weeks": 0,
        "borrowed_hours": 1.5,
    }
    week = ["2026-03-02"]
    caps = {"max": 7.5, "covers": "endurance", "weeks": week, "over": week}
    start = {"weeks": 4, "average": 8.5, "sports": {"run": 3.25}, "first": {"week": 6, "hours": 9}}
    start["first"]["monday"] = week[0]
    flags = [
        ({"kind": "setting", "setting": "hours_min", "chosen": 6.5, "used": 4.25}, "6.5 h", "4.25"),
        ({"kind": "limits", "sports": {"run": 5.0}, "weeks": week}, "up to 5.0 h"),
        ({"kind": "minima", "added": 1.2, "weeks": week}, "up to 1.2 h"),
        ({"kind": "block_plan", "race": race, "block": block}, "up to 1.5 h"),
        ({"kind": "hours_cap", "why": "minima", **caps}, "of 7.5 hours"),
        ({"kind": "hours_cap", "why": "agreed", **caps}, "of 7.5 hours"),
        ({"kind": "recent", "info": start}, "averaged 8.5 h", "at 9 h"),
    ]

    def check(swap: dict[int, str]) -> None:
        for flag, *parts in flags:
            for part in parts:
                assert part.translate(swap) in (plan_texts.text(flag, "en") or ""), part

    check({})  # no region chosen: as the English text reads
    prefs.save(tmp_path, {"localisation": {"region": "nl"}})
    monkeypatch.setattr(localisation, "_cache", None)
    check(str.maketrans(".", ","))
    prefs.save(tmp_path, {"localisation": {"region": "nl", "custom": {"decimal": "point"}}})
    monkeypatch.setattr(localisation, "_cache", None)
    check({})


# --- one catalogue for both languages (#972) -----------------------------------------------


def test_every_word_of_a_sentence_is_in_the_catalogue():
    from vibesynergy import i18n

    tables = [v for k, v in vars(plan_texts).items() if k.isupper() and isinstance(v, dict)]
    words = {w for table in tables for w in table.values() if isinstance(w, str)}
    words |= {*plan_texts.DAYS, *plan_texts.DAY_SHORT, "session"}
    assert len(words) > 60
    assert not sorted(words - set(i18n.dutch_catalogue()))


@pytest.mark.parametrize("flags", [_flags, _rule_flags, _third_flags])
def test_the_dutch_sentences_are_whole(flags):
    for flag in flags():
        built = plan_texts.build(flag, "nl")
        assert built and "{" not in built, flag["kind"]
        words = {w.strip(".,;:()").casefold() for w in built.split()}
        assert not words & {"the", "your", "with", "and", "not", "session", "weeks"}, built


def test_dutch_sentences_word_for_word():
    """What the builder stores, with Dutch numbers, plurals and the interface's words."""
    texts = {str(f["kind"]): plan_texts.build(f, "nl") for f in [*_flags(), *_third_flags()]}
    assert texts["relocated"] == (
        "3 sessies konden niet op hun dag (vast moment, rustdag of de regel voor harde dagen) "
        "en staan op een andere vrije dag van die week."
    )
    assert texts["incomplete"] == (
        "De kernsessie hardlopen paste nergens (de regel voor harde dagen) en staat er niet in. "
        "Weken van 02-03-2026."
    )
    assert "in 2 weken hoger" in texts["limits"]
    assert "hardlopen tot 5,0 u onder het doel (02-03-2026, 09-03-2026)" in texts["limits"]
    assert texts["mobility"] == (
        "Mobiliteit: 2 keer per week, 15 minuten, na een rustige training. "
        "Dit is de standaard van de trainingsmethode."
    )
    assert texts["preferences"] == (
        "Je voorkeuren in het schema: zwemmen op di: 0 van 1 weken; "
        "lange duurloop op za of zo: alle 1 weken."
    )
    assert texts["block_plan"] == (
        "Test Marathon (B): loopblok vanaf week 18, 2→3 sessies, lange sessie tot 1u45, "
        "1 week taper, leent tot 1,5 u per week"
    )
    assert plan_texts.build({"kind": "relocated", "count": 1}, "nl").startswith("1 sessie kon ")
    recent = next(f for f in _third_flags() if f["kind"] == "recent" and f.get("info"))
    assert plan_texts.build(recent, "nl").startswith(
        "Startpunt: Laatste 4 weken gemiddeld 8,5 u (hardlopen 3 · fietsen 5,5); start week 6 op "
        "9 u, de herstelweek in de week van 23-03-2026 volgt je ritme; eerst 2 herstelweken na je "
        "wedstrijd; "
    )


def test_a_warning_without_its_values_does_not_stop_the_plan(caplog):
    flag = plan_texts.with_text({"kind": "incomplete", "problem": "unknown"})
    assert flag["text"] == "" and "no sentence" in caplog.text


def test_every_reason_of_a_plan_template_has_words_in_both_languages():
    """A code of ``template_season`` or an outlook never reaches the athlete as a code."""
    from vibesynergy.query import template_season

    unsaid = {
        template_season.NOT_CHOSEN,
        template_season.NO_RACE,
        template_season.TOO_CLOSE,
        template_season.HOURS,
        template_season.RUNNING_PLAN,
    }  # these never keep a plan as it is
    for code in set(template_season.REASONS) - unsaid:
        flag = {"kind": "template_stays", "reasons": [code], "outlook": None}
        english, dutch = plan_texts.build(flag, "en"), plan_texts.build(flag, "nl")
        assert english and dutch and english != dutch
        assert f": {code}." not in english
    both = {"reached": 1.5, "wanted": 2}
    reasons = [
        *(
            {"code": c, **both}
            for c in ("long", "run", "ride", "minutes", "weeks", "bricks", "continuous")
        ),
        {"code": "swim_sessions", **both},
        {"code": "missed", "sport": "run", "weeks": 2},
        {"code": "race_day"},
        {"code": "no_key"},
    ]
    for reason in reasons:
        flag = {"kind": "template_outlook", "state": "tight", "reasons": [reason]}
        dutch = plan_texts.build(flag, "nl")
        assert dutch and "doel: ." not in dutch and "{" not in dutch, reason
