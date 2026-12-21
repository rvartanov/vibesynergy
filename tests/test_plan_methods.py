"""#253, #252: training methods from the knowledge base drive the whole chain.

One reader (``plan_methods``) for every ``method-<id>`` article. The tests load the seed
texts in ``docs/plan-methods`` into a fresh knowledge base (synthetic settings only) and check
that Friel with today's values builds the same season as the builder of before, that every
method builds a season that follows its phases, pattern and hard days, that a method that is
not complete is not offered, and that the builder, the workout library, the daily advice and
the replan run read the same definition."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from vibesynergy.portal import prefs
from vibesynergy.query import (
    knowledge,
    plan_builder,
    plan_methods,
    season_method,
    workout_library,
    workout_method,
    workout_model,
)

DOCS = Path(__file__).resolve().parents[1] / "docs" / "plan-methods"
TODAY = date(2026, 11, 9)  # a Monday
RACE = date(2027, 5, 23)  # a Sunday, about 28 weeks on
METHODS = sorted(p.stem[len("method-") :] for p in DOCS.glob("method-*.md"))


SEASON_SEED = (DOCS.parent / "kb" / "season-method.md").read_text(encoding="utf-8")


def _workout_kb(rt) -> None:
    """The workout method from its seed, which holds the shared templates of the methods
    (#253, #331)."""
    knowledge.upsert_article(
        rt.engine,
        slug="workout-method",
        title="Trainingsmethode",
        topic="workout-method",
        body_md=workout_method.seed_body() or "",
        author="athlete",
        status="active",
    )


def _method_kb(rt, *ids: str) -> None:
    for ident in ids or METHODS:
        body = (DOCS / f"method-{ident}.md").read_text(encoding="utf-8")
        knowledge.upsert_article(
            rt.engine,
            slug=f"method-{ident}",
            title=body.splitlines()[0].lstrip("# "),
            topic=plan_methods.TOPIC,
            body_md=body,
            author="athlete",
            status="active",
        )


def _help_kb(rt) -> None:
    knowledge.upsert_article(
        rt.engine,
        slug=plan_methods.HELP_SLUG,
        title="Uitleg bij de planbouwer",
        topic=plan_methods.TOPIC,
        body_md=(DOCS / "plan-builder-help.md").read_text(encoding="utf-8"),
        author="athlete",
        status="active",
    )


def _settings(rt, **extra: Any) -> None:
    if "sport" in extra and "type" not in extra:
        extra["type"] = plan_builder.SPORTS[extra["sport"]]["types"][0]
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown race", "date": RACE.isoformat()}},
                "sport": "triathlon",
                "distance": "olympic",
                "type": "road",
                "method": "friel",
                "hours_min": 6,
                "hours_max": 10,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": True,
                "tests": True,
                "doubles": True,
                "recent": False,
                **extra,
            }
        },
    )


def _draft(rt) -> dict[str, Any]:
    return plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)


def _shape(season: dict[str, Any]) -> list[Any]:
    """What the athlete sees of a season: per week phase, kind, hours and sessions."""
    return [
        (
            w["start"],
            w["phase"],
            w["kind"],
            w["hours"],
            [
                (s["date"], s["sport"], s["template"], s["minutes"], s["description"])
                for s in w["sessions"]
            ],
        )
        for w in season["weeks"]
    ]


def _stacked_hard(week: dict[str, Any]) -> bool:
    """Whether a week has a day with two hard day's sessions (#761)."""
    days = Counter(
        s["date"]
        for s in week["sessions"]
        if plan_builder._day_hard(s)  # pyright: ignore[reportPrivateUsage]
    )
    return any(n > 1 for n in days.values())


def _without_strength_days(season: dict[str, Any]) -> list[Any]:
    out = []
    for week in _shape(season):
        *head, sessions = week
        kept = [s for s in sessions if s[1] != "strength"]
        strength = [s[2:] for s in sessions if s[1] == "strength"]
        # The CSS set (a hard swim, #738) sits on another day in Friel's week than in the
        # builder's own: compared without its day.
        kept = [s[1:] if s[2] == "swim_css" else s for s in kept]
        out.append((*head, kept, strength))
    return out


# The builder's own swim pattern (#738) in role names, as Friel's article can say it.
SWIM_LEGACY = {
    "base": 'base = [[0, "easy", 0.35], [2, "long", 0.65]]',
    "build": 'build = [[0, "easy", 0.25], [1, "long", 0.45], [2, "key1", 0.3]]',
    "peak": 'peak = [[0, "easy", 0.25], [1, "long", 0.45], [2, "key1", 0.3]]',
    "taper": 'taper = [[0, "easy", 0.4], [2, "steady", 0.6]]',
}


def _friel_with_fixed_swims(rt) -> None:
    """The Friel article with the swim pattern of before #285: every swim its template's own
    length (no shares) and no long-course swim or ride pattern (#268), as the builder's own
    pattern has it; and without ``race_counts`` (#290 F9: a test as a hard day), which the
    builder of before does not know."""
    out: list[str] = []
    table = ""
    for line in (DOCS / "method-friel.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            table = line.strip()
        if table in ("[variants.long_course.pattern.swim]", "[variants.long_course.pattern.ride]"):
            continue
        if table == "[roles.swim]" and line.startswith("key1"):
            # The builder's own swim pattern since #738 names these templates directly.
            line = 'steady = "swim_steady"\nkey1 = "swim_css"'
        if table == "[pattern.swim]" and "=" in line:
            line = SWIM_LEGACY.get(line.split("=")[0].strip(), line)
        if line.startswith("race_counts"):
            continue
        out.append(line)
    knowledge.upsert_article(
        rt.engine,
        slug="method-friel",
        title="Methode: Friel",
        topic=plan_methods.TOPIC,
        body_md="\n".join(out),
        author="athlete",
        status="active",
    )


def _legacy_strength(rt) -> None:
    """The builder of before #253 has no strength of its own since #737: the season
    method's [strength] gives it (the same as Friel's, so the two builds stay equal)."""
    if season_method.article(rt.engine) is None:
        block = re.search(r"^\[strength\]\n.*?(?=\n\[)", SEASON_SEED, re.DOTALL | re.MULTILINE)
        assert block
        knowledge.upsert_article(
            rt.engine,
            slug="season-method",
            title="Seizoensmethode",
            topic="season-method",
            # No open-water swim here (#738): Friel's article has no continuous swim.
            body_md="```toml\n" + block.group(0) + "\n[open_water]\napplies = {}\n```\n",
            author="athlete",
            status="active",
        )


@pytest.mark.parametrize(
    ("sport", "distance", "rhythm"),
    [("triathlon", "olympic", "3:1"), ("triathlon", "full", "2:1"), ("run", "marathon", "3:1")],
)
def test_friel_with_todays_values_builds_the_same_season_as_before(
    runtime, sport, distance, rhythm
) -> None:
    """The engine reads the article as the builder's own pattern: with the swims of a set
    length (the article sizes them from the swim hours since #285) the season is the same."""
    _workout_kb(runtime)
    _legacy_strength(runtime)
    _settings(runtime, sport=sport, distance=distance, rhythm=rhythm)
    before = _draft(runtime)
    assert before["method"]["plan_method"] is None  # the builder of before #253
    _friel_with_fixed_swims(runtime)
    after = _draft(runtime)
    assert after["method"]["plan_method"]["id"] == "friel"
    # Same weeks, hours and sessions; strength has the same templates but not always the same
    # days: the legacy week calls ride_force a key session (strength after it), Friel's base
    # week has no key session of its own, so STR-2 puts strength after the easy sessions
    # (#737). That is by design, so strength is compared without its day.
    # Not the weeks where the builder of before stacks two hard sessions on one day: the
    # method's hard days hold one a day (#761), so Friel's week moves one of them.
    stacked = {w["start"] for w in before["weeks"] if _stacked_hard(w)}
    # Nor the weeks where a phase moved: the legacy builder splits base and build by their
    # shares only, Friel's article also keeps each phase to its own weeks band (#811).
    was = {w["start"]: w["phase"] for w in before["weeks"]}
    stacked |= {w["start"] for w in after["weeks"] if was.get(w["start"]) != w["phase"]}
    assert not [w for w in after["weeks"] if _stacked_hard(w)]
    assert [r for r in _without_strength_days(after) if r[0] not in stacked] == [
        r for r in _without_strength_days(before) if r[0] not in stacked
    ]
    assert not [n for n in after["notes"] if n.get("kind") == "method"]


def _per_week(defn: plan_methods.Definition, week: dict[str, Any]) -> int | None:
    plan = plan_methods.SeasonPlan(defn, defn.data, {}, None)
    return plan.per_week(
        week.get("method_phase") or week["phase"],
        week["phase"],
        week["kind"],
        week.get("week_kind"),
    )


def _offered_for(rt, ident: str) -> tuple[str, str]:
    defn = plan_methods.get(rt.engine, ident)
    assert defn is not None
    sport = next(s for s in defn.method["sports"] if s in plan_builder.SPORTS)
    distances = (defn.method.get("distances") or {}).get(sport) or plan_builder.SPORTS[sport][
        "distances"
    ]
    return sport, distances[0]


@pytest.mark.parametrize("ident", METHODS)
def test_every_method_builds_a_season_that_follows_its_definition(runtime, ident) -> None:
    _workout_kb(runtime)
    _method_kb(runtime)
    sport, distance = _offered_for(runtime, ident)
    defn = plan_methods.get(runtime.engine, ident)
    assert defn is not None
    data = plan_methods.resolved(defn, sport, distance)
    rhythm = data["season"]["rhythm"]["default"]
    _settings(runtime, sport=sport, distance=distance, method=ident, rhythm=rhythm)
    offered = {m["id"]: m for m in plan_methods.offered(runtime.engine, sport, distance)}
    assert offered[ident]["offered"], offered[ident]
    season = _draft(runtime)
    assert season["method"]["plan_method"]["id"] == ident
    assert not [n for n in season["notes"] if n.get("rule") == "method"], season["notes"]
    phases = {p["id"]: p["maps_to"] for p in data["season"]["phases"]}
    used = {w["method_phase"] for w in season["weeks"]}
    # The weeks follow the method's own phases, in its order, and end with the race.
    assert used - {"recovery"} <= set(phases)
    order = [p["id"] for p in data["season"]["phases"]]
    seen = [w["method_phase"] for w in season["weeks"] if w["method_phase"] in phases]
    assert seen == sorted(seen, key=order.index)
    assert season["weeks"][-1]["kind"] == "race"
    # No week has more hard days than the method allows.
    for w in season["weeks"]:
        limit = _per_week(plan_methods.Definition(ident, 1, data, []), w)
        if limit is None:
            continue
        hard = {
            s["date"]
            for s in w["sessions"]
            if s.get("load") == "hard"
            and s["sport"] not in ("strength", "mobility", "core")
            and "test" not in s["template"]
            and "trial" not in s["template"]
            and "maf_test" not in s["template"]
            and s["template"] != "nor_lactate_step"
        }
        assert len(hard) <= limit, (w["start"], w["method_phase"], sorted(hard))
    # The intensity split the method aims for is on the week.
    assert any(w.get("intensity") for w in season["weeks"])
    # Every session is a whole workout from a template the method resolved.
    templates = {s["template"] for w in season["weeks"] for s in w["sessions"]}
    assert templates
    own = set(data.get("templates") or {})
    if own:
        assert templates & own, (ident, sorted(templates))


def test_a_method_without_a_complete_definition_is_not_offered_and_named(runtime) -> None:
    _workout_kb(runtime)
    body = (DOCS / "method-polarised.md").read_text(encoding="utf-8")
    broken = re.sub(r"^\[hard_days\]\n(.*?\n)\n", "", body, count=1, flags=re.M | re.S)
    knowledge.upsert_article(
        runtime.engine,
        slug="method-polarised",
        title="Gepolariseerd",
        topic=plan_methods.TOPIC,
        body_md=broken,
        author="athlete",
        status="active",
    )
    found = {m["id"]: m for m in plan_methods.offered(runtime.engine, "run", "marathon")}
    assert not found["polarised"]["offered"]
    assert "hard_days" in found["polarised"]["missing"]
    assert found["friel"]["offered"] and found["friel"]["builtin"]
    _settings(runtime, sport="run", distance="marathon", method="polarised")
    info = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)["choices"]
    assert "polarised" in info["methods"]  # the chosen one stays visible
    assert any(u["id"] == "polarised" for u in info["unavailable"])
    season = _draft(runtime)
    assert season["method"]["plan_method"] is None
    note = next(n for n in season["notes"] if n.get("rule") == "method")
    assert "hard_days" in note["missing"] and "niet compleet" in note["text"]


def test_the_builder_offers_only_methods_that_fit_the_sport_and_distance(runtime) -> None:
    _workout_kb(runtime)
    _method_kb(runtime)
    swim = {m["id"] for m in plan_methods.offered(runtime.engine, "swim", "1500m") if m["offered"]}
    assert "css" in swim and "daniels" not in swim
    ride = {
        m["id"] for m in plan_methods.offered(runtime.engine, "ride", "gran_fondo") if m["offered"]
    }
    assert "coggan" in ride and "hansons" not in ride
    marathon = {
        m["id"] for m in plan_methods.offered(runtime.engine, "run", "marathon") if m["offered"]
    }
    assert {"daniels", "pfitzinger", "hansons", "friel"} <= marathon
    five = {m["id"] for m in plan_methods.offered(runtime.engine, "run", "5k") if m["offered"]}
    assert "hansons" not in five


def test_the_builder_shows_cards_add_ons_defaults_and_help_from_the_kb(runtime) -> None:
    _workout_kb(runtime)
    _method_kb(runtime)
    _help_kb(runtime)
    _settings(runtime, sport="run", distance="marathon", method="maf")
    choices = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)["choices"]
    maf = choices["method_info"]["maf"]
    titles = [s["title"] for s in maf["card"]]
    assert titles[0].startswith("Kernprincipes") and "Bronnen" in titles
    assert maf["card_complete"]
    assert maf["addons"]["low_hr_cap"]["mode"] == "includes"
    assert maf["defaults"] and maf["rhythms"]
    assert choices["help"]["options"]["taper_weeks"].startswith("Taperweken")
    assert choices["help"]["modes"]["excludes"]
    # An excluded add-on has its reason.
    excluded = [
        (ident, name, addon)
        for ident, info in choices["method_info"].items()
        for name, addon in (info.get("addons") or {}).items()
        if addon["mode"] == "excludes"
    ]
    assert excluded and all(addon["reason"] for _, _, addon in excluded)


def test_choices_against_the_method_are_named_in_the_preview_notes(runtime) -> None:
    _workout_kb(runtime)
    _method_kb(runtime)
    defn = plan_methods.get(runtime.engine, "friel")
    assert defn is not None
    found = plan_methods.conflicts(
        defn, {"sport": "triathlon", "distance": "olympic", "strength": False, "rhythm": "none"}
    )
    texts = " ".join(n["text"] for n in found)
    assert "Kracht hoort bij" in texts and "Ritme none" in texts
    _settings(runtime, strength=False)
    season = _draft(runtime)
    assert any(n.get("addon") == "strength" for n in season["notes"])


def test_method_templates_render_with_the_methods_own_words_and_relative_targets(runtime) -> None:
    _workout_kb(runtime)
    _method_kb(runtime)
    method = workout_method.load(runtime.engine)
    done = workout_library.render("daniels_t", "nl", method)
    assert "T-tempo" in done["text"] and "% LTHR" in done["text"]
    work = workout_model.parse_intervals(done["text"])
    assert not work.unparsed
    maf = workout_library.render("maf_run", "nl", method)
    assert "MAF-hartslag" in maf["text"] and "Z1-Z2 HR" in maf["text"]
    swim = workout_library.render("swim_css", "nl", method)
    assert "CSS-tempo" in swim["text"]
    assert all(" m/s" not in line for line in swim["text"].splitlines())
    strides = workout_library.render("run_strides", "en", method)
    assert "RPE 8-9" in strides["text"]
    catalogue = {t["id"] for t in workout_library.catalogue("nl", method)}
    assert {"daniels_t", "run_tempo", "swim_css"} <= catalogue


def test_threshold_pace_percent_reads_and_writes_as_on_intervals_icu() -> None:
    step = workout_model.parse_step("- 10m 95-100% Pace", "work")
    assert step and step["target"] == {"type": "pct_pace", "low": 95, "high": 100}
    text = workout_model.to_intervals(workout_model.Workout(steps=[step]))
    assert "95-100% Pace" in text


def test_the_daily_advice_and_replan_read_the_methods_adjust_rules(runtime) -> None:
    _workout_kb(runtime)
    _method_kb(runtime)
    found = plan_methods.context(runtime.engine, {"method": "polarised", "sport": "run"})
    assert found and found["article"] == "method-polarised"
    assert {r["when"] for r in found["adjust"]["rules"]} >= {"readiness_low", "pain"}
    assert found["hard_days"]["per_week"]
    assert plan_methods.context(runtime.engine, {"method": "nothing"}) is None


def test_a_block_season_has_hit_weeks_with_more_hard_days(runtime) -> None:
    _workout_kb(runtime)
    _method_kb(runtime)
    _settings(runtime, sport="ride", distance="gran_fondo", method="block", rhythm="block")
    season = _draft(runtime)
    hit = [w for w in season["weeks"] if w.get("week_kind") == "hit_week"]
    assert hit
    hard = {s["date"] for s in hit[0]["sessions"] if s.get("load") == "hard"}
    assert len(hard) >= 3
    after = season["weeks"][season["weeks"].index(hit[0]) + 1]
    assert after["kind"] == "recovery"


def test_ride_and_swim_are_builder_sports() -> None:
    assert plan_builder.validate({"sport": "ride", "distance": "gran_fondo", "type": "gravel"})
    assert plan_builder.validate({"sport": "swim", "distance": "1500m", "type": "open_water"})
    assert plan_builder.validate({"method": "coggan", "sport_methods": {"swim": "css"}})


def test_the_card_reads_bold_sections_and_bullets() -> None:
    text = "**Kernprincipes**\n- **Een**: twee\n  drie\n\n**Doel:** iets *mooi*\n"
    assert plan_methods.card(text) == [
        {"title": "Kernprincipes", "text": "", "items": ["Een: twee drie"]},
        {"title": "Doel", "text": "iets mooi", "items": []},
    ]


def test_seed_articles_are_complete_and_say_what_is_interpretation() -> None:
    for ident in METHODS:
        body = (DOCS / f"method-{ident}.md").read_text(encoding="utf-8")
        text, data, error = plan_methods.split(body)
        assert error is None, ident
        missing, problems = plan_methods.check(data, ident)
        assert not missing and not problems, (ident, missing, problems)
        sections = [s["title"] for s in plan_methods.card(text)]
        assert all(any(t.startswith(n) for t in sections) for n in plan_methods.CARD), ident
        assert "interpretatie" in body.lower(), ident


def test_an_article_is_read_once_per_text_and_each_caller_gets_its_own_copy(runtime) -> None:
    """A page asks for the methods several times; the parse is kept per article text, and a
    caller that changes what it got does not change what the next caller gets."""
    _method_kb(runtime, "polarised")
    first = plan_methods.get(runtime.engine, "polarised")
    assert first is not None
    first.data["injected"] = True
    first.problems.append("injected")
    second = plan_methods.get(runtime.engine, "polarised")
    assert second is not None
    assert "injected" not in second.data
    assert "injected" not in second.problems
    assert plan_methods.get(runtime.engine, "no such method") is None
    assert plan_methods.get(runtime.engine, None) is None
    assert plan_methods.get(None, "polarised") is None
    before = plan_methods._parsed.cache_info().misses
    plan_methods.definitions(runtime.engine)
    plan_methods.definitions(runtime.engine)
    assert plan_methods._parsed.cache_info().misses == before  # same texts: no new parse
    # An edited text is parsed again: the kept parse is per exact text.
    body = (DOCS / "method-polarised.md").read_text(encoding="utf-8")
    broken = re.sub(r"^\[hard_days\]\n(.*?\n)\n", "", body, count=1, flags=re.M | re.S)
    assert broken != body
    edited = plan_methods.definition({"slug": "method-polarised", "body_md": broken})
    assert edited.missing or edited.problems
    assert not plan_methods.definition({"slug": "method-polarised", "body_md": body}).missing
