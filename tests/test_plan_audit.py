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
    Known("8020", "input.named", 3, "7e1839d469", "F2 hours/taper outside the method, not named"),
    Known("8020", "intensity.split", 31, "5db3c5058d", "F11 top intensity outside the tolerance"),
    Known(
        "8020", "long.reaches_distance", 2, "e40b214828", "F6 long sessions short of the KB target"
    ),
    Known("8020", "season.phase_weeks", 6, "a9a4f167d9", "F7 phase weeks outside the method"),
    Known("8020", "season.ramp", 4, "7d1ab15ca1", "F8 ramp above [recent] max_ramp"),
    Known("8020", "season.recovery", 7, "43cf423076", "F1 the rhythm restarts at each phase"),
    Known("8020", "week.complete", 3, "44709cdd6f", "F3 pattern sessions dropped"),
    Known("8020", "week.hours", 32, "9b790034dd", "F3 week hours off the target"),
    Known("8020", "workout.progression", 1, "9bf45ff69c", "F13 no progression over the phase"),
    Known("8020", "workout.variety", 29, "af8fc219a2", "F13 identical key sessions"),
    # block
    Known("block", "input.named", 3, "f381b0b91a", "F2 hours/taper outside the method, not named"),
    Known("block", "intensity.split", 22, "53562ad953", "F11 top intensity outside the tolerance"),
    Known("block", "prefs.honoured", 2, "8383f4f1e5", "F12 day/time preference not kept"),
    Known("block", "season.phase_weeks", 5, "629310a406", "F7 phase weeks outside the method"),
    Known("block", "season.ramp", 22, "d6a30f8519", "F8 ramp above [recent] max_ramp"),
    Known("block", "week.complete", 4, "ebff7e469e", "F3 pattern sessions dropped"),
    Known("block", "week.hours", 24, "a08858deab", "F3 week hours off the target"),
    Known("block", "workout.progression", 4, "e1726ae3fc", "F13 no progression over the phase"),
    # coggan
    Known("coggan", "input.named", 3, "7a1ea737c7", "F2 hours/taper outside the method, not named"),
    Known("coggan", "intensity.split", 21, "7c320a6e28", "F11 top intensity outside the tolerance"),
    Known(
        "coggan",
        "long.reaches_distance",
        2,
        "080d60ad38",
        "F6 long sessions short of the KB target",
    ),
    Known("coggan", "prefs.honoured", 2, "d0a7265327", "F12 day/time preference not kept"),
    Known("coggan", "season.phase_weeks", 6, "2e5b5e162b", "F7 phase weeks outside the method"),
    Known("coggan", "season.ramp", 2, "0c8f73131a", "F8 ramp above [recent] max_ramp"),
    Known("coggan", "season.recovery", 20, "57ea2e7ef1", "F1 the rhythm restarts at each phase"),
    Known("coggan", "week.complete", 8, "7ea15ebce0", "F3 pattern sessions dropped"),
    Known("coggan", "week.hours", 21, "9d7281152c", "F3 week hours off the target"),
    Known("coggan", "workout.progression", 1, "78f97b55c9", "F13 no progression over the phase"),
    Known("coggan", "workout.variety", 20, "90845d65e6", "F13 identical key sessions"),
    # css
    Known("css", "input.named", 3, "f83f768077", "F2 hours/taper outside the method, not named"),
    Known("css", "intensity.split", 23, "9d8ec44e07", "F11 top intensity outside the tolerance"),
    Known(
        "css", "long.reaches_distance", 3, "ba5f83dcf9", "F6 long sessions short of the KB target"
    ),
    Known("css", "prefs.honoured", 1, "1dafc3202c", "F12 day/time preference not kept"),
    Known("css", "season.phase_weeks", 6, "458e4f253e", "F7 phase weeks outside the method"),
    Known("css", "season.ramp", 3, "1f11de7753", "F8 ramp above [recent] max_ramp"),
    Known("css", "season.recovery", 21, "174d0d16c3", "F1 the rhythm restarts at each phase"),
    Known("css", "week.hours", 25, "922ed1db06", "F3 week hours off the target"),
    Known("css", "workout.progression", 1, "9e344858b8", "F13 no progression over the phase"),
    Known("css", "workout.variety", 18, "99ed5335eb", "F13 identical key sessions"),
    # daniels
    Known(
        "daniels", "input.named", 3, "84ddac95a0", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "daniels",
        "long.reaches_distance",
        2,
        "cfdebe3550",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "daniels",
        "prefs.honoured",
        1,
        "683e3665bc",
        "F33 a third key run when the key days hold one each; named",
    ),
    Known("daniels", "season.phase_weeks", 6, "f28a5d6419", "F7 phase weeks outside the method"),
    Known("daniels", "season.ramp", 2, "da370af4c2", "F8 ramp above [recent] max_ramp"),
    Known("daniels", "season.recovery", 25, "7387050872", "F1 the rhythm restarts at each phase"),
    Known(
        "daniels",
        "session.limits",
        2,
        "c7f3630e29",
        "F3 a session under its minimum at low hours (named)",
    ),
    Known(
        "daniels",
        "week.complete",
        17,
        "191bddca89",
        "F3 pattern sessions dropped; F9 a test takes its hard day",
    ),
    Known("daniels", "week.hours", 25, "7d4cd35aff", "F3 week hours off the target"),
    Known(
        "daniels", "workout.adds_up", 19, "26683293b5", "F14 name states the effort, not the length"
    ),
    Known("daniels", "workout.progression", 1, "c74662816b", "F13 no progression over the phase"),
    Known("daniels", "workout.variety", 5, "789d032960", "F13 identical key sessions"),
    # friel
    Known("friel", "input.named", 3, "b2b71aee68", "F2 hours/taper outside the method, not named"),
    Known("friel", "intensity.split", 9, "8939730eef", "F11 top intensity outside the tolerance"),
    Known("friel", "prefs.honoured", 2, "a458e1abcf", "F12 day/time preference not kept"),
    Known("friel", "season.phase_weeks", 6, "0c12dadad4", "F7 phase weeks outside the method"),
    Known("friel", "season.ramp", 2, "e47b2b353c", "F8 ramp above [recent] max_ramp"),
    Known("friel", "season.recovery", 30, "5041cee8df", "F1 the rhythm restarts at each phase"),
    Known("friel", "week.hours", 32, "038632ed0e", "F3 week hours off the target"),
    Known("friel", "workout.variety", 29, "a0a0957f6e", "F13 identical key sessions"),
    # hansons
    Known(
        "hansons", "input.named", 3, "93eacb06b9", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "hansons",
        "long.reaches_distance",
        3,
        "260d082129",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "hansons",
        "prefs.honoured",
        4,
        "af43460f98",
        "F12 day/time preference not kept; F23 one endurance a day",
    ),
    Known("hansons", "season.phase_weeks", 7, "671b28e228", "F7 phase weeks outside the method"),
    Known("hansons", "season.recovery", 2, "74304eab39", "F1 the rhythm restarts at each phase"),
    Known(
        "hansons",
        "session.limits",
        1,
        "e1fd5afa70",
        "F3 a session under its minimum at low hours (named)",
    ),
    Known(
        "hansons",
        "week.complete",
        5,
        "bdc05c095e",
        "F3 pattern sessions dropped; F9 a test takes its hard day",
    ),
    Known("hansons", "week.hours", 15, "2096f7140f", "F3 week hours off the target"),
    Known("hansons", "workout.progression", 2, "49135fd288", "F13 no progression over the phase"),
    Known("hansons", "workout.variety", 1, "f73a6e36df", "F13 identical key sessions"),
    # lydiard
    Known(
        "lydiard", "input.named", 3, "6de240aa62", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "lydiard", "intensity.split", 15, "6c4f7ac1a1", "F11 top intensity outside the tolerance"
    ),
    Known(
        "lydiard",
        "long.reaches_distance",
        2,
        "18eeed63b2",
        "F6 long sessions short of the KB target",
    ),
    Known("lydiard", "prefs.honoured", 4, "1f93b4fec7", "F12 day/time preference not kept"),
    Known("lydiard", "season.phase_weeks", 24, "74c5dd6519", "F7 phase weeks outside the method"),
    Known("lydiard", "season.ramp", 1, "f9672e4211", "F8 ramp above [recent] max_ramp"),
    Known("lydiard", "season.recovery", 2, "e0ffb083de", "F1 the rhythm restarts at each phase"),
    Known(
        "lydiard",
        "week.complete",
        21,
        "5ad3390054",
        "F3 pattern sessions dropped; F9 a test takes its hard day",
    ),
    Known("lydiard", "week.hours", 25, "69002dbb6e", "F3 week hours off the target"),
    Known(
        "lydiard", "workout.adds_up", 22, "593f26601d", "F14 name states the effort, not the length"
    ),
    Known("lydiard", "workout.variety", 4, "74bf9a4ff1", "F13 identical key sessions"),
    # maf
    Known("maf", "input.named", 3, "3e04e9ccce", "F2 hours/taper outside the method, not named"),
    Known(
        "maf", "long.reaches_distance", 3, "c83f15ec84", "F6 long sessions short of the KB target"
    ),
    Known(
        "maf",
        "prefs.honoured",
        1,
        "558e7454ef",
        "F12 day/time preference not kept; F23 one endurance a day",
    ),
    Known("maf", "season.phase_weeks", 4, "08c36ada51", "F7 phase weeks outside the method"),
    Known("maf", "season.ramp", 5, "a804b5d09f", "F8 ramp above [recent] max_ramp"),
    Known("maf", "season.recovery", 23, "22c86076fa", "F1 the rhythm restarts at each phase"),
    Known(
        "maf",
        "session.limits",
        2,
        "e6574310b7",
        "F3 a session under its minimum at low hours (named)",
    ),
    Known("maf", "week.complete", 1, "561ce2a814", "F3 pattern sessions dropped"),
    Known("maf", "week.hours", 26, "53b147736e", "F3 week hours off the target"),
    Known("maf", "workout.variety", 6, "90707787ea", "F13 identical key sessions"),
    # norwegian
    Known(
        "norwegian", "input.named", 3, "6155a88d98", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "norwegian", "intensity.split", 26, "9784d6db43", "F11 top intensity outside the tolerance"
    ),
    Known(
        "norwegian",
        "long.reaches_distance",
        3,
        "0c70c4be65",
        "F6 long sessions short of the KB target",
    ),
    Known("norwegian", "prefs.honoured", 3, "8813316b3c", "F12 day/time preference not kept"),
    Known("norwegian", "season.phase_weeks", 5, "30b3404b07", "F7 phase weeks outside the method"),
    Known("norwegian", "season.ramp", 2, "205decba93", "F8 ramp above [recent] max_ramp"),
    Known("norwegian", "season.recovery", 24, "0a88edcc92", "F1 the rhythm restarts at each phase"),
    Known(
        "norwegian",
        "week.complete",
        16,
        "3260e58190",
        "F3 pattern sessions dropped; F9 a test takes its hard day",
    ),
    Known("norwegian", "week.hours", 26, "9784d6db43", "F3 week hours off the target"),
    Known("norwegian", "workout.variety", 24, "a1c47eb083", "F13 identical key sessions"),
    # pfitzinger
    Known(
        "pfitzinger", "input.named", 3, "9bc2863406", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pfitzinger", "intensity.split", 13, "19b5da04f2", "F11 top intensity outside the tolerance"
    ),
    Known(
        "pfitzinger",
        "prefs.honoured",
        3,
        "a4a523a385",
        "F12 day/time preference not kept; F23 one endurance a day",
    ),
    Known("pfitzinger", "revise.local", 1, "c46ec76439", "F15 an event changes other weeks"),
    Known(
        "pfitzinger", "season.phase_weeks", 11, "e3a228d3ea", "F7 phase weeks outside the method"
    ),
    Known(
        "pfitzinger", "season.recovery", 12, "7be57714e4", "F1 the rhythm restarts at each phase"
    ),
    Known("pfitzinger", "week.complete", 2, "4e209d6435", "F3 pattern sessions dropped"),
    Known("pfitzinger", "week.hours", 16, "f1b2cce0ba", "F3 week hours off the target"),
    Known(
        "pfitzinger",
        "workout.adds_up",
        1,
        "00eac42c71",
        "F14 name states the effort, not the length",
    ),
    Known(
        "pfitzinger", "workout.progression", 1, "84581a9aec", "F13 no progression over the phase"
    ),
    Known("pfitzinger", "workout.variety", 9, "51895a5b26", "F13 identical key sessions"),
    # polarised
    Known(
        "polarised", "input.named", 3, "8f857bd672", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "polarised", "intensity.split", 31, "6d4f00be82", "F11 top intensity outside the tolerance"
    ),
    Known(
        "polarised",
        "long.reaches_distance",
        3,
        "aa760e180a",
        "F6 long sessions short of the KB target",
    ),
    Known("polarised", "prefs.honoured", 4, "297b4f7156", "F12 day/time preference not kept"),
    Known("polarised", "season.phase_weeks", 4, "9d31b635d3", "F7 phase weeks outside the method"),
    Known("polarised", "season.ramp", 4, "53f2f06074", "F8 ramp above [recent] max_ramp"),
    Known("polarised", "season.recovery", 28, "422c1097fa", "F1 the rhythm restarts at each phase"),
    Known("polarised", "season.taper", 1, "059aba8eee", "F16 taper volume off the method share"),
    Known(
        "polarised",
        "week.complete",
        8,
        "a1575ddd09",
        "F3 pattern sessions dropped; F32 recovery after a race leaves fewer days for keys (named)",
    ),
    Known("polarised", "week.hours", 31, "45b6a9c885", "F3 week hours off the target"),
    Known("polarised", "workout.progression", 3, "39bb3008c8", "F13 no progression over the phase"),
    Known("polarised", "workout.variety", 28, "3e9fef9d15", "F13 identical key sessions"),
    # pyramidal
    Known(
        "pyramidal", "input.named", 3, "0589b8dba0", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pyramidal", "intensity.split", 33, "80c65cee14", "F11 top intensity outside the tolerance"
    ),
    Known(
        "pyramidal",
        "long.reaches_distance",
        4,
        "a1d4179d80",
        "F6 long sessions short of the KB target",
    ),
    Known("pyramidal", "prefs.honoured", 4, "b5c9d13c9b", "F12 day/time preference not kept"),
    Known("pyramidal", "season.phase_weeks", 6, "7560e76449", "F7 phase weeks outside the method"),
    Known("pyramidal", "season.ramp", 3, "a2afe5b6d0", "F8 ramp above [recent] max_ramp"),
    Known("pyramidal", "season.recovery", 28, "5d99343f89", "F1 the rhythm restarts at each phase"),
    Known(
        "pyramidal",
        "session.limits",
        1,
        "52205f6ad4",
        "F3 a session under its minimum at low hours (named)",
    ),
    Known("pyramidal", "week.complete", 2, "5979b3f31c", "F3 pattern sessions dropped"),
    Known("pyramidal", "week.hours", 34, "d46735d33b", "F3 week hours off the target"),
    Known("pyramidal", "workout.variety", 30, "4a8efa3b34", "F13 identical key sessions"),
    # reverse
    Known(
        "reverse", "input.named", 3, "2817f14b46", "F2 hours/taper outside the method, not named"
    ),
    Known("reverse", "intensity.split", 4, "f9642c36ef", "F11 top intensity outside the tolerance"),
    Known(
        "reverse",
        "long.reaches_distance",
        6,
        "a1bf7c37f6",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "reverse",
        "prefs.honoured",
        1,
        "4fa334ba40",
        "F12 day/time preference not kept; F23 one endurance a day",
    ),
    Known("reverse", "season.phase_weeks", 4, "0e0683e085", "F7 phase weeks outside the method"),
    Known("reverse", "season.ramp", 3, "aeed756c4c", "F8 ramp above [recent] max_ramp"),
    Known("reverse", "season.recovery", 4, "9381b96034", "F1 the rhythm restarts at each phase"),
    Known(
        "reverse",
        "session.limits",
        1,
        "310e2e6c53",
        "F3 a session under its minimum at low hours (named)",
    ),
    Known("reverse", "week.complete", 4, "0e0683e085", "F3 pattern sessions dropped"),
    Known("reverse", "week.hours", 20, "0bc224c533", "F3 week hours off the target"),
    Known("reverse", "workout.variety", 17, "7b4090f3d0", "F13 identical key sessions"),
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
