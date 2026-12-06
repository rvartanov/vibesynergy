"""#290 phase A: the plan builder audit on the seed knowledge base.

The fast set of the option matrix (``plan_audit.fast``) runs per method against the seed
texts in ``docs/plan-methods`` and the workout method's seed. There is no seed for the
season method, so it is put together from the synthetic season-method snippets the other
builder tests already use (limits, split, races, blocks and recent); no coaching value is
typed here.

Every failure the audit finds today is listed in ``KNOWN_FAILURES``: per method and
invariant the number of failing cases and a digest of their ids. The test is strict both
ways: a new failure fails it, and so does a known one that starts passing (phase B fixes
the builder or the KB, then removes its line). On a mismatch the test prints the lines to
paste. All athletes, races and moments are made up."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_long_sessions import KEY_LIMITS, LIMITS, SPLIT
from test_plan_methods import DOCS, _additions
from test_race_blocks import BLOCKS, SEASON
from test_recent_start import RECENT

from vibesynergy.query import plan_audit, plan_invariants, plan_methods, workout_method

SEASON_METHOD = SPLIT + LIMITS + KEY_LIMITS + SEASON + BLOCKS + RECENT


def articles() -> list[dict[str, Any]]:
    """The seed KB: the method articles, the workout method with the methods' shared
    templates, and the synthetic season method."""
    seed = workout_method.seed_body() or ""
    end = list(re.finditer(r"^```[ \t]*$", seed, re.M))[-1]
    out = [
        {
            "slug": "workout-method",
            "title": "Trainingsmethode",
            "topic": "workout-method",
            "body_md": seed[: end.start()] + _additions() + seed[end.start() :],
        },
        {
            "slug": "season-method",
            "title": "Seizoensmethode",
            "topic": "season-method",
            "body_md": f"# Seizoensmethode\n\n```toml\n{SEASON_METHOD}\n```\n",
        },
    ]
    for path in sorted(DOCS.glob("method-*.md")):
        body = path.read_text(encoding="utf-8")
        out.append(
            {
                "slug": path.stem,
                "title": body.splitlines()[0].lstrip("# "),
                "topic": plan_methods.TOPIC,
                "body_md": body,
            }
        )
    return out


def _seed_defs() -> dict[str, Any]:
    """The method definitions straight from the seed texts (for collecting the tests)."""
    return {
        d.id: d
        for d in (
            plan_methods.definition(
                {"slug": p.stem, "body_md": p.read_text(encoding="utf-8"), "version": 1}
            )
            for p in sorted(DOCS.glob("method-*.md"))
        )
    }


DEFS = _seed_defs()
FAST = plan_audit.fast(DEFS)
METHODS = plan_audit.season_methods(DEFS)


@dataclass(frozen=True)
class Known:
    """A failure the audit finds today: ``cases`` fast cases of ``method`` fail
    ``invariant``; ``digest`` names exactly which (``_digest``)."""

    method: str
    invariant: str
    cases: int
    digest: str
    note: str


def _digest(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:10]


# KNOWN_FAILURES: the failures of phase A, to be fixed in phase B (#290). One line per method
# and invariant; the note starts with the cause (F1, F2, ...) as the phase A findings group
# them. Remove or update a line when a fix lands.
KNOWN_FAILURES: list[Known] = [
    # 8020
    Known(
        "8020",
        "week.complete",
        6,
        "5b45777c24",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("8020", "input.named", 3, "d497edac05", "F2 hours/taper outside the method, not named"),
    Known("8020", "intensity.split", 29, "41390b506a", "F11 top intensity outside the tolerance"),
    Known(
        "8020", "long.reaches_distance", 2, "88e1df3d1c", "F6 long sessions short of the KB target"
    ),
    Known("8020", "prefs.honoured", 1, "5057ae6077", "F12 day/time preference not kept"),
    Known("8020", "season.phase_weeks", 4, "6e0d481f02", "F7 phase weeks outside the method"),
    Known("8020", "season.ramp", 2, "a7853ce9a2", "F8 ramp above [recent] max_ramp"),
    Known("8020", "season.recovery", 5, "c42da07aa9", "F1 the rhythm restarts at each phase"),
    Known("8020", "week.hours", 31, "111c11d002", "F3 week hours off the target"),
    Known("8020", "workout.progression", 1, "709936faa1", "F13 no progression over the phase"),
    Known("8020", "workout.variety", 28, "f023bf9c60", "F13 identical key sessions"),
    # block
    Known("block", "input.named", 3, "d3dc041bb9", "F2 hours/taper outside the method, not named"),
    Known("block", "intensity.split", 23, "2518ce7375", "F11 top intensity outside the tolerance"),
    Known("block", "prefs.honoured", 2, "b80815e70f", "F12 day/time preference not kept"),
    Known("block", "season.phase_weeks", 5, "421b099f74", "F7 phase weeks outside the method"),
    Known("block", "season.ramp", 20, "8ab0d5813a", "F8 ramp above [recent] max_ramp"),
    Known(
        "block",
        "week.complete",
        7,
        "4184e04858",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("block", "week.hours", 23, "2518ce7375", "F3 week hours off the target"),
    Known("block", "workout.progression", 1, "daf7268aca", "F13 no progression over the phase"),
    # coggan
    Known("coggan", "input.named", 3, "e341fb5595", "F2 hours/taper outside the method, not named"),
    Known("coggan", "intensity.split", 17, "f02daf799f", "F11 top intensity outside the tolerance"),
    Known("coggan", "long.reaches_distance", 2, "fb14c27ffd", "F12 day preference not kept"),
    Known("coggan", "prefs.honoured", 3, "41801e35b0", "F12 day/time preference not kept"),
    Known("coggan", "season.phase_weeks", 3, "24fc650b6b", "F7 phase weeks outside the method"),
    Known("coggan", "season.ramp", 2, "8e9746e8e2", "F8 ramp above [recent] max_ramp"),
    Known("coggan", "season.recovery", 16, "8a1f8bf740", "F1 the rhythm restarts at each phase"),
    Known("coggan", "session.limits", 1, "76ce46782e", "F12 day preference not kept"),
    Known(
        "coggan",
        "week.complete",
        9,
        "fa7a91cd93",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("coggan", "week.hours", 20, "3186bcc9cb", "F3 week hours off the target"),
    Known("coggan", "workout.progression", 1, "ba753e099a", "F13 no progression over the phase"),
    Known("coggan", "workout.variety", 19, "b25b5e1836", "F13 identical key sessions"),
    # css
    Known("css", "input.named", 3, "d349c4e315", "F2 hours/taper outside the method, not named"),
    Known("css", "intensity.split", 21, "7e50391e7b", "F11 top intensity outside the tolerance"),
    Known(
        "css", "long.reaches_distance", 3, "ea5b3e96c6", "F6 long sessions short of the KB target"
    ),
    Known("css", "prefs.honoured", 1, "8c0bff345c", "F12 day/time preference not kept"),
    Known(
        "css",
        "race.week_load",
        1,
        "4d1c272f81",
        "F36 B race eve heavier than a normal day (fails on main too; #339 matrix)",
    ),
    Known("css", "season.phase_weeks", 5, "ff58f25109", "F7 phase weeks outside the method"),
    Known("css", "season.ramp", 5, "aa9d917fd8", "F8 ramp above [recent] max_ramp"),
    Known("css", "season.recovery", 20, "b5a37bad9e", "F1 the rhythm restarts at each phase"),
    Known("css", "week.complete", 1, "8c0bff345c", "F3 pattern sessions dropped"),
    Known("css", "week.hours", 23, "80822b5562", "F3 week hours off the target"),
    Known("css", "workout.progression", 1, "8c0bff345c", "F13 no progression over the phase"),
    Known("css", "workout.variety", 19, "c412e42424", "F13 identical key sessions"),
    # daniels
    Known(
        "daniels", "input.named", 3, "7fba7a44ba", "F2 hours/taper outside the method, not named"
    ),
    Known("daniels", "long.reaches_distance", 2, "572fa92dfd", "F12 day preference not kept"),
    Known("daniels", "prefs.honoured", 1, "a17ceae4b1", "F12 day/time preference not kept"),
    Known("daniels", "season.phase_weeks", 5, "0897c37c67", "F7 phase weeks outside the method"),
    Known("daniels", "season.ramp", 2, "6a9c4fe972", "F8 ramp above [recent] max_ramp"),
    Known("daniels", "season.recovery", 23, "1a49ba3413", "F1 the rhythm restarts at each phase"),
    Known("daniels", "week.complete", 1, "428610f09c", "F12 day preference not kept"),
    Known("daniels", "week.hours", 24, "76df6dd438", "F3 week hours off the target"),
    Known(
        "daniels", "workout.adds_up", 17, "85f6dd3672", "F14 name states the effort, not the length"
    ),
    Known("daniels", "workout.variety", 2, "9300efb39a", "F13 identical key sessions"),
    # friel
    Known("friel", "input.named", 3, "3eafd1bbf4", "F2 hours/taper outside the method, not named"),
    Known("friel", "intensity.split", 9, "830916ce2a", "F11 top intensity outside the tolerance"),
    Known("friel", "long.reaches_distance", 1, "74efb17f4a", "F12 day preference not kept"),
    Known("friel", "prefs.honoured", 3, "711a6b505c", "F12 day/time preference not kept"),
    Known(
        "friel",
        "race.week_load",
        1,
        "6c61a18977",
        "F36 B race eve heavier than a normal day (fails on main too; #339 matrix)",
    ),
    Known("friel", "season.phase_weeks", 3, "cd57d9339d", "F7 phase weeks outside the method"),
    Known("friel", "season.ramp", 3, "9a5144192b", "F8 ramp above [recent] max_ramp"),
    Known("friel", "season.recovery", 29, "d98c032957", "F1 the rhythm restarts at each phase"),
    Known("friel", "week.complete", 1, "74efb17f4a", "F3 pattern sessions dropped"),
    Known("friel", "week.hours", 31, "b87ea1c30f", "F3 week hours off the target"),
    Known("friel", "workout.variety", 30, "9d420eadee", "F13 identical key sessions"),
    # hansons
    Known(
        "hansons", "input.named", 3, "a67822abd8", "F2 hours/taper outside the method, not named"
    ),
    Known("hansons", "long.reaches_distance", 2, "de2ce1d63c", "F12 day preference not kept"),
    Known("hansons", "prefs.honoured", 1, "285cf3015e", "F12 day preference not kept"),
    Known(
        "hansons",
        "race.week_load",
        1,
        "647e48e614",
        "F36 B race eve heavier than a normal day (fails on main too; #339 matrix)",
    ),
    Known("hansons", "season.phase_weeks", 5, "3a504bf1a4", "F7 phase weeks outside the method"),
    Known("hansons", "season.recovery", 2, "b97decc94b", "F1 the rhythm restarts at each phase"),
    Known("hansons", "session.limits", 1, "1d90cd5a6f", "F12 day preference not kept"),
    Known(
        "hansons",
        "week.complete",
        7,
        "2703628e12",
        "F12 day preference not kept; +1 named: a full day's easy run merged (#290 A)",
    ),
    Known("hansons", "week.hours", 13, "b9af8cca12", "F3 week hours off the target"),
    Known("hansons", "workout.progression", 1, "647e48e614", "F13 no progression over the phase"),
    Known("hansons", "workout.variety", 2, "b97decc94b", "F13 identical key sessions"),
    # lydiard
    Known(
        "lydiard", "input.named", 3, "65e17c2186", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "lydiard", "intensity.split", 15, "d6f7f09dc1", "F11 top intensity outside the tolerance"
    ),
    Known("lydiard", "long.reaches_distance", 2, "e2da261d0c", "F12 day preference not kept"),
    Known("lydiard", "prefs.honoured", 4, "6910cd61a2", "F12 day/time preference not kept"),
    Known("lydiard", "season.phase_weeks", 23, "b42a049b84", "F7 phase weeks outside the method"),
    Known("lydiard", "season.ramp", 1, "8a3e69361d", "F8 ramp above [recent] max_ramp"),
    Known("lydiard", "season.recovery", 1, "8a3e69361d", "F1 the rhythm restarts at each phase"),
    Known("lydiard", "week.complete", 20, "101ad970b5", "F12 day preference not kept"),
    Known("lydiard", "week.hours", 24, "b789b2a417", "F3 week hours off the target"),
    Known(
        "lydiard", "workout.adds_up", 21, "15d223f846", "F14 name states the effort, not the length"
    ),
    Known("lydiard", "workout.variety", 3, "ca36b50ff2", "F13 identical key sessions"),
    # maf
    Known("maf", "input.named", 3, "94ee62e350", "F2 hours/taper outside the method, not named"),
    Known(
        "maf", "long.reaches_distance", 5, "b8ff545708", "F6 long sessions short of the KB target"
    ),
    Known("maf", "prefs.honoured", 2, "34050ec6f2", "F12 day/time preference not kept"),
    Known("maf", "season.phase_weeks", 6, "19ce500347", "F7 phase weeks outside the method"),
    Known("maf", "season.ramp", 4, "6eac9ae693", "F8 ramp above [recent] max_ramp"),
    Known("maf", "season.recovery", 24, "7978053c7a", "F1 the rhythm restarts at each phase"),
    Known("maf", "session.limits", 1, "264c10d99a", "F12 day preference not kept"),
    Known(
        "maf",
        "test.not_with_long",
        1,
        "264c10d99a",
        "F37 a test on a long session's day (fails on main too; #339 matrix)",
    ),
    Known(
        "maf",
        "week.complete",
        7,
        "989b66fd73",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("maf", "week.hours", 26, "70b002d8f2", "F3 week hours off the target"),
    Known("maf", "workout.variety", 6, "6baa8ff967", "F13 identical key sessions"),
    # norwegian
    Known(
        "norwegian",
        "race.week_load",
        1,
        "4291c2dba7",
        "F36/R8 B race eve heavier than the (now lighter) normal day; for PR-D",
    ),
    Known(
        "norwegian", "input.named", 3, "521e8fe174", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "norwegian", "intensity.split", 26, "7dcb601885", "F11 top intensity outside the tolerance"
    ),
    Known("norwegian", "long.reaches_distance", 3, "e5cda702ac", "F12 day preference not kept"),
    Known("norwegian", "prefs.honoured", 3, "49c16cbfc0", "F12 day/time preference not kept"),
    Known("norwegian", "season.phase_weeks", 4, "de566d4f82", "F7 phase weeks outside the method"),
    Known("norwegian", "season.ramp", 1, "94d14ff1d6", "F8 ramp above [recent] max_ramp"),
    Known("norwegian", "season.recovery", 20, "4b3392521c", "F1 the rhythm restarts at each phase"),
    Known(
        "norwegian",
        "week.complete",
        17,
        "de4ece705d",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("norwegian", "week.hours", 26, "7dcb601885", "F3 week hours off the target"),
    Known("norwegian", "workout.variety", 23, "14decb15ee", "F13 identical key sessions"),
    # pfitzinger
    Known(
        "pfitzinger", "input.named", 3, "2e8201cc2d", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pfitzinger", "intensity.split", 12, "9e0bef148f", "F11 top intensity outside the tolerance"
    ),
    Known("pfitzinger", "prefs.honoured", 2, "1e2e8a781e", "F12 day preference not kept"),
    Known("pfitzinger", "revise.local", 1, "93b20c3600", "F15 an event changes other weeks"),
    Known(
        "pfitzinger", "season.phase_weeks", 13, "abfcf94735", "F7 phase weeks outside the method"
    ),
    Known("pfitzinger", "season.recovery", 9, "0109ceffc9", "F1 the rhythm restarts at each phase"),
    Known("pfitzinger", "session.limits", 1, "d3e05b6904", "F12 day preference not kept"),
    Known("pfitzinger", "week.complete", 1, "362ee8ca8f", "F3 pattern sessions dropped"),
    Known("pfitzinger", "week.hours", 15, "80cee02837", "F3 week hours off the target"),
    Known(
        "pfitzinger", "workout.progression", 1, "d3e05b6904", "F13 no progression over the phase"
    ),
    Known("pfitzinger", "workout.variety", 8, "de40ca7195", "F13 identical key sessions"),
    # polarised
    Known(
        "polarised", "input.named", 3, "4286233efc", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "polarised", "intensity.split", 30, "c9a1f9ebe3", "F11 top intensity outside the tolerance"
    ),
    Known("polarised", "long.reaches_distance", 3, "387fb1d337", "F12 day preference not kept"),
    Known("polarised", "prefs.honoured", 2, "9910931c2a", "F12 day/time preference not kept"),
    Known("polarised", "season.phase_weeks", 3, "376b08d059", "F7 phase weeks outside the method"),
    Known("polarised", "season.ramp", 1, "8de81d68d6", "F8 ramp above [recent] max_ramp"),
    Known("polarised", "season.recovery", 28, "9cabda7287", "F1 the rhythm restarts at each phase"),
    Known("polarised", "session.limits", 1, "7e8d3c4c78", "F12 day preference not kept"),
    Known(
        "polarised",
        "week.complete",
        9,
        "97aee5bdb3",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("polarised", "week.hours", 31, "4cb95d8126", "F3 week hours off the target"),
    Known("polarised", "workout.progression", 3, "437e87375e", "F13 no progression over the phase"),
    Known("polarised", "workout.variety", 29, "d3678975fa", "F13 identical key sessions"),
    # pyramidal
    Known(
        "pyramidal", "input.named", 3, "a3e7905ffb", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pyramidal", "intensity.split", 24, "e2dc940005", "F11 top intensity outside the tolerance"
    ),
    Known("pyramidal", "long.reaches_distance", 3, "b2f70416f0", "F12 day preference not kept"),
    Known("pyramidal", "prefs.honoured", 3, "90d6337482", "F12 day/time preference not kept"),
    Known("pyramidal", "season.phase_weeks", 5, "d36341a1d9", "F7 phase weeks outside the method"),
    Known("pyramidal", "season.ramp", 3, "00570298c3", "F8 ramp above [recent] max_ramp"),
    Known("pyramidal", "season.recovery", 28, "75fa818a4f", "F1 the rhythm restarts at each phase"),
    Known("pyramidal", "session.limits", 1, "c6e9d8188d", "F12 day preference not kept"),
    Known(
        "pyramidal",
        "week.complete",
        10,
        "c753730c4f",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("pyramidal", "week.hours", 32, "18f64ef09e", "F3 week hours off the target"),
    Known("pyramidal", "workout.progression", 1, "354b74d3d4", "F13 no progression over the phase"),
    Known("pyramidal", "workout.variety", 28, "f014e7e8b2", "F13 identical key sessions"),
    # reverse
    Known(
        "reverse", "input.named", 3, "c1cec6f43e", "F2 hours/taper outside the method, not named"
    ),
    Known("reverse", "intensity.split", 8, "7bdfc46c8c", "F11 top intensity outside the tolerance"),
    Known("reverse", "long.reaches_distance", 4, "fcddb652be", "F12 day preference not kept"),
    Known("reverse", "prefs.honoured", 2, "6c51376cf7", "F12 day preference not kept"),
    Known("reverse", "season.phase_weeks", 4, "4cba481ec2", "F7 phase weeks outside the method"),
    Known("reverse", "season.ramp", 1, "bc5cae3c85", "F8 ramp above [recent] max_ramp"),
    Known("reverse", "season.recovery", 2, "27173e7968", "F1 the rhythm restarts at each phase"),
    Known(
        "reverse",
        "week.complete",
        6,
        "05bf078f13",
        "R1/R2 a day's hard session or full day: eased/dropped, named (#290 A)",
    ),
    Known("reverse", "week.hours", 19, "1a3df24694", "F3 week hours off the target"),
    Known("reverse", "workout.variety", 15, "51d4a80dfc", "F13 identical key sessions"),
]

# The knowledge base's own findings on the seed texts: (invariant, where). Evidence grades
# that differ between article and block, a triathlon method without a pattern for each of
# its sports, and method keys the builder does not read.
KNOWN_KB: set[tuple[str, str]] = {
    ("kb.evidence_grade", "method-8020"),
    ("kb.evidence_grade", "method-block"),
    ("kb.evidence_grade", "method-hansons"),
    ("kb.evidence_grade", "method-lydiard"),
    ("kb.evidence_grade", "method-maf"),
    ("kb.evidence_grade", "method-pfitzinger"),
    ("kb.evidence_grade", "method-polarised"),
    ("kb.evidence_grade", "method-pyramidal"),
    ("kb.pattern_covers_sports", "method-css triathlon"),
    ("kb.pattern_covers_sports", "method-daniels triathlon"),
    ("kb.pattern_covers_sports", "method-lydiard triathlon"),
    ("kb.unread_keys", "method-8020"),
    ("kb.unread_keys", "method-block"),
    ("kb.unread_keys", "method-daniels"),
    ("kb.unread_keys", "method-lydiard"),
    ("kb.unread_keys", "method-maf"),
    ("kb.unread_keys", "method-norwegian"),
    ("kb.unread_keys", "method-pfitzinger"),
    ("kb.unread_keys", "method-polarised"),
    ("kb.unread_keys", "method-reverse"),
}


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.scratch(articles(), where=tmp_path_factory.mktemp("audit")) as rt:
        yield rt


def _paste(method: str, found: dict[str, list[str]]) -> str:
    return "\n".join(
        f'    Known("{method}", "{inv}", {len(ids)}, "{_digest(ids)}", "..."),'
        for inv, ids in sorted(found.items())
    )


@pytest.mark.parametrize("method", METHODS)
def test_fast_matrix_matches_the_known_failures(audit, method: str) -> None:
    """The fast set of one method: exactly the known failures, no new ones, none fixed."""
    cases = [c for c in FAST if c.method == method]
    assert cases, f"no fast cases for {method}"
    outcomes = plan_audit.run(audit, cases)
    found: dict[str, list[str]] = defaultdict(list)
    for o in outcomes:
        for inv in sorted({f.invariant for f in o.failures}):
            found[inv].append(o.case.id)
    known = {k.invariant: k for k in KNOWN_FAILURES if k.method == method}
    problems = []
    for inv in sorted(set(found) | set(known)):
        ids = found.get(inv, [])
        k = known.get(inv)
        if k is None:
            problems.append(f"new failure {inv} in {len(ids)} cases, e.g. {ids[0]}")
        elif not ids:
            problems.append(f"{inv} passes now: remove its line")
        elif (len(ids), _digest(ids)) != (k.cases, k.digest):
            problems.append(f"{inv}: {len(ids)} cases now, {k.cases} known")
    assert not problems, "\n".join(problems) + "\nKnown lines now:\n" + _paste(method, found)


def test_kb_findings_match_the_known_ones(audit) -> None:
    found = {(f.invariant, f.where) for f in plan_audit.kb_findings(audit)}
    assert found == KNOWN_KB, f"new: {sorted(found - KNOWN_KB)}; fixed: {sorted(KNOWN_KB - found)}"


def test_every_invariant_has_an_id_a_severity_and_a_text() -> None:
    for ident, inv in plan_invariants.INVARIANTS.items():
        assert inv.id == ident and inv.severity in ("error", "warning") and inv.text.strip()


def test_the_matrix_is_reproducible_and_covers_every_declared_option() -> None:
    """The fast set is the same on every run; every method has each sport and distance it
    declares, its edge cases, and every pair of option levels appears in some case."""
    assert [c.id for c in plan_audit.fast(DEFS)] == [c.id for c in FAST]
    assert len({c.id for c in FAST}) == len(FAST)
    for method in METHODS:
        mine = {(c.sport, c.distance) for c in FAST if c.method == method and not c.expect}
        assert set(plan_audit.declared(DEFS[method])) <= mine
    levels = [dict(c.levels) for c in FAST if c.levels and "edge" not in dict(c.levels)]
    names = sorted(plan_audit.LEVELS)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            for va in plan_audit.LEVELS[a]:
                for vb in plan_audit.LEVELS[b]:
                    assert any(r.get(a) == va and r.get(b) == vb for r in levels), (a, va, b, vb)
    full = plan_audit.full(DEFS, sample=50)
    assert len(full) > len(FAST) and [c.id for c in full] == [
        c.id for c in plan_audit.full(DEFS, sample=50)
    ]


def test_a_case_reads_as_valid_builder_settings() -> None:
    from vibesynergy.query import plan_builder

    for case in FAST:
        if not case.expect or case.expect == ("short",):
            plan_builder.validate(case.settings())


# --- property-based: random, reproducible input; the invariants that must always hold ------

# The invariants no input may break, even before phase B: a crash, a non-deterministic
# season, training on a rest or race day, a fixed moment off its day, a "sometimes" moment
# that holds something, a workout that leans on another one, does not read back, has a step
# without a length (#290 F5) or a target the watch cannot take, and a long session that
# jumps more than the KB's step or stays under the KB's build-up without a note (#290 F20).
ALWAYS = (
    "season.builds",
    "season.deterministic",
    "days.rest",
    "race.day_free",
    "fixed.optional_empty",
    "workout.self_contained",
    "workout.parses",
    "workout.step_length",
    "workout.targets",
    "long.step",
    "long.grow_start",
)


@st.composite
def _rows(draw) -> dict[str, str]:
    row = {name: draw(st.sampled_from(values)) for name, values in plan_audit.LEVELS.items()}
    row["method"] = draw(st.sampled_from(METHODS))
    return row


@settings(
    max_examples=12,
    derandomize=True,
    deadline=None,
    database=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(row=_rows())
def test_random_input_keeps_the_invariants_that_always_hold(audit, row) -> None:
    (case,) = plan_audit._rows_to_cases(DEFS, [dict(row)])  # pyright: ignore[reportPrivateUsage]
    (outcome,) = plan_audit.run(audit, [case], revisions=False)
    broken = [f for f in outcome.failures if f.invariant in ALWAYS]
    assert not broken, (case.described(), [f.as_dict() for f in broken])
