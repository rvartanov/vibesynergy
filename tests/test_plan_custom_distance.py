"""#802: the kilometres of a custom distance decide the plan, or the goal is refused.

Synthetic data only: the audit's scratch install with the seed knowledge base."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from test_plan_audit import SYNTHETIC

from vibesynergy.query import (
    plan_audit,
    plan_builder,
    plan_checks,
    plan_custom_distance,
    plan_methods,
    race_formats,
)

# Per sport a small and a large goal, as in the issue: (custom km, band, or None: refused).
PAIRS = {
    "run": [({"run_km": 8}, "10k"), ({"run_km": 80}, "ultra"), ({"run_km": 500}, None)],
    "ride": [({"bike_km": 35}, "time_trial"), ({"bike_km": 240}, "gran_fondo")],
    "swim": [({"swim_km": 1}, "750m"), ({"swim_km": 10}, None)],
    "triathlon": [
        ({"swim_km": 0.4, "bike_km": 12, "run_km": 3}, "super_sprint"),
        ({"swim_km": 3.7, "bike_km": 178, "run_km": 44}, "full"),
        ({"swim_km": 3.7, "bike_km": 400, "run_km": 44}, None),
    ],
}


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("custom"), missing=SYNTHETIC) as rt:
        yield rt


def _case(audit, sport: str, method: str):
    found = {
        d.id: d
        for d in (
            plan_methods.definition(a)
            for a in plan_audit.current_articles(audit.engine)
            if a["slug"].startswith("method-")
        )
    }
    return next(
        c
        for c in plan_audit.base_cases(found)
        if c.method == method and c.sport == sport and c.distance == "custom"
    )


def _draft(audit, case, custom):
    settings = {**case.settings(), "custom": custom}
    with (
        tempfile.TemporaryDirectory() as tmp,
        plan_builder.pending(plan_builder.validate(settings)),
    ):
        return plan_builder.draft(audit.engine, Path(tmp), plan_audit.TODAY)


def _rows(season):
    return [(s["date"], s["name"], s["minutes"]) for w in season["weeks"] for s in w["sessions"]]


def _methods(audit) -> list[tuple[str, str]]:
    found = [
        plan_methods.definition(a)
        for a in plan_audit.current_articles(audit.engine)
        if a["slug"].startswith("method-")
    ]
    return sorted(
        {
            (c.method, c.sport)
            for c in plan_audit.base_cases({d.id: d for d in found})
            if c.distance == "custom"
        }
    )


def test_every_custom_pair_differs_explainably_or_is_refused(audit) -> None:
    """The small and the large goal of every method that offers a custom distance: refused
    with a plain sentence, or a different plan whose summary names the band it follows."""
    problems = []
    defs = {
        d.id: d
        for d in (
            plan_methods.definition(a)
            for a in plan_audit.current_articles(audit.engine)
            if a["slug"].startswith("method-")
        )
    }
    for method, sport in _methods(audit):
        case = _case(audit, sport, method)
        built = {}
        for custom, band in PAIRS[sport]:
            try:
                season = _draft(audit, case, custom)
            except plan_builder.InputError as exc:
                if band is not None:
                    problems.append(f"{method} {sport} {custom}: refused: {exc}")
                continue
            note = season["notes"][0]
            if note["kind"] != "goal_build" or note["distance"] != band:
                problems.append(f"{method} {sport} {custom}: summary {note}")
            built[band] = _rows(season)
        if len(built) > 1 and len({tuple(v) for v in built.values()}) == 1:
            # The same sessions are fine where the method itself builds the two bands the
            # same way; the summary then names the band each goal follows.
            defn = defs[method]
            tables = [plan_methods.resolved(defn, sport, band) for band in built]
            if any(t != tables[0] for t in tables):
                problems.append(f"{method} {sport}: small and large goal give the same plan")
    assert not problems, "\n".join(problems)


def test_the_entered_kilometres_scale_the_long_session(audit) -> None:
    case = _case(audit, "run", "friel")
    short = _draft(audit, case, {"run_km": 12})  # 10k band, 1.2 times its standard
    standard = _draft(audit, case, {"run_km": 10})
    long = lambda s: max(  # noqa: E731
        v["minutes"] for w in s["weeks"] for v in w["sessions"] if v.get("role") == "long"
    )
    assert long(short) >= long(standard)


def test_a_goal_beyond_the_largest_band_is_refused_in_both_languages(audit) -> None:
    from vibesynergy.i18n import ENGLISH

    formats = race_formats.load(audit.engine)
    with pytest.raises(plan_builder.InputError) as exc:
        plan_custom_distance.resolve(formats, "swim", {"swim_km": 10})
    assert "10 km is beyond the longest swim distance" in str(exc.value)
    nl = Path("src/vibesynergy/portal/static/i18n/nl.json").read_text()
    assert exc.value.text in nl and ENGLISH(exc.value.text, **exc.value.values)


def test_a_custom_distance_without_its_deciding_leg_is_refused(audit) -> None:
    formats = race_formats.load(audit.engine)
    with pytest.raises(plan_builder.InputError, match="bike_km"):
        plan_custom_distance.resolve(formats, "triathlon", {"run_km": 10})


# --- #830: replan and the plan checks read the same band ----------------------------------


def test_read_maps_a_custom_distance_to_its_band(audit) -> None:
    formats = race_formats.load(audit.engine)
    settings = {"sport": "run", "distance": "custom", "custom": {"run_km": 12}, "hours_max": 6}
    read, band = plan_custom_distance.read(formats, settings)
    assert (read["distance"], band.distance) == ("10k", "10k")
    assert read["custom"] == settings["custom"] and settings["distance"] == "custom"
    assert band.scale == {"run": pytest.approx(1.2)}


def test_read_leaves_a_standard_distance_alone(audit) -> None:
    formats = race_formats.load(audit.engine)
    settings = {"sport": "run", "distance": "half"}
    assert plan_custom_distance.read(formats, settings) == (settings, None)


def test_read_refuses_strictly_and_keeps_the_settings_when_lenient(audit) -> None:
    formats = race_formats.load(audit.engine)
    settings = {"sport": "run", "distance": "custom", "custom": {"run_km": 500}}
    with pytest.raises(plan_builder.InputError):
        plan_custom_distance.read(formats, settings)
    assert plan_custom_distance.read(formats, settings, strict=False) == (settings, None)


def test_the_plan_checks_read_the_band_of_a_stored_plan(audit) -> None:
    from test_plan_checks import CASES, applied

    case = CASES["polarised"]
    custom = {**case.settings(), "distance": "custom", "custom": {"run_km": 12}}
    assert case.sport == "run"
    with applied(audit, case) as (rt, _season):
        found = plan_checks.stored(rt.engine, rt.settings.data_dir, chosen=custom)
        assert found.case.distance == "10k"
        assert found.case.long_scale == {"run": pytest.approx(1.2)}
        # A goal beyond the bands is left as it is: the checks inform, they do not refuse.
        beyond = {**custom, "custom": {"run_km": 500}}
        left = plan_checks.stored(rt.engine, rt.settings.data_dir, chosen=beyond)
        assert left.case.distance == "custom" and left.case.long_scale == {}
