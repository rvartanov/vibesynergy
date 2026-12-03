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
from test_long_sessions import LIMITS, SPLIT
from test_plan_methods import DOCS, _additions
from test_race_blocks import BLOCKS, SEASON
from test_recent_start import RECENT

from vibesynergy.query import plan_audit, plan_invariants, plan_methods, workout_method

SEASON_METHOD = SPLIT + LIMITS + SEASON + BLOCKS + RECENT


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
    Known("8020", "hard.before_race", 7, "bb248f4232", "F10 hard day before a test or race"),
    Known("8020", "hard.race_counts", 9, "0fb1aacdbc", "F9 tests in recovery weeks"),
    Known("8020", "input.named", 3, "7e1839d469", "F2 hours/taper outside the method, not named"),
    Known("8020", "intensity.split", 31, "a5bf73617f", "F11 top intensity outside the tolerance"),
    Known(
        "8020", "long.reaches_distance", 2, "e40b214828", "F6 long sessions short of the KB target"
    ),
    Known("8020", "season.phase_weeks", 6, "65f3200a39", "F7 phase weeks outside the method"),
    Known("8020", "season.ramp", 4, "f76adba697", "F8 ramp above [recent] max_ramp"),
    Known("8020", "season.recovery", 7, "43fec37d40", "F1 the rhythm restarts at each phase"),
    Known("8020", "week.complete", 3, "44709cdd6f", "F3 pattern sessions dropped"),
    Known("8020", "week.hours", 27, "be86141247", "F3 week hours off the target"),
    Known("8020", "workout.progression", 1, "9bf45ff69c", "F13 no progression over the phase"),
    Known("8020", "workout.variety", 29, "a18bd5f4a3", "F13 identical key sessions"),
    # block
    Known("block", "hard.before_race", 4, "c05a5a6a8d", "F10 hard day before a test or race"),
    Known("block", "hard.race_counts", 19, "7953aec46f", "F9 tests in recovery weeks"),
    Known("block", "input.named", 3, "f381b0b91a", "F2 hours/taper outside the method, not named"),
    Known("block", "intensity.split", 22, "6d97ec4c86", "F11 top intensity outside the tolerance"),
    Known("block", "prefs.honoured", 2, "c8c0a66ad8", "F12 day/time preference not kept"),
    Known("block", "season.phase_weeks", 5, "cafd3adfb0", "F7 phase weeks outside the method"),
    Known("block", "season.ramp", 22, "ee551aaca8", "F8 ramp above [recent] max_ramp"),
    Known("block", "week.complete", 4, "ebff7e469e", "F3 pattern sessions dropped"),
    Known("block", "week.hours", 24, "197f0f3204", "F3 week hours off the target"),
    Known("block", "workout.parses", 1, "721e84fe53", "F5 short ride renders a negative step"),
    Known("block", "workout.progression", 4, "e1726ae3fc", "F13 no progression over the phase"),
    # coggan
    Known("coggan", "hard.before_race", 2, "170acca17c", "F10 hard day before a test or race"),
    Known("coggan", "hard.race_counts", 18, "9924768542", "F9 tests in recovery weeks"),
    Known("coggan", "input.named", 3, "7a1ea737c7", "F2 hours/taper outside the method, not named"),
    Known("coggan", "intensity.split", 21, "55f07463af", "F11 top intensity outside the tolerance"),
    Known(
        "coggan",
        "long.reaches_distance",
        2,
        "080d60ad38",
        "F6 long sessions short of the KB target",
    ),
    Known("coggan", "prefs.honoured", 3, "b393222e50", "F12 day/time preference not kept"),
    Known("coggan", "season.phase_weeks", 6, "53c1cb9b82", "F7 phase weeks outside the method"),
    Known("coggan", "season.ramp", 2, "0c8f73131a", "F8 ramp above [recent] max_ramp"),
    Known("coggan", "season.recovery", 20, "2e4c9a5c03", "F1 the rhythm restarts at each phase"),
    Known("coggan", "week.complete", 8, "7ea15ebce0", "F3 pattern sessions dropped"),
    Known("coggan", "week.hours", 21, "457d5bd4e2", "F3 week hours off the target"),
    Known("coggan", "workout.progression", 1, "78f97b55c9", "F13 no progression over the phase"),
    Known("coggan", "workout.variety", 20, "9981bf413b", "F13 identical key sessions"),
    # css
    Known("css", "hard.race_counts", 16, "c0f807aae5", "F9 tests in recovery weeks"),
    Known("css", "input.named", 3, "f83f768077", "F2 hours/taper outside the method, not named"),
    Known("css", "intensity.split", 23, "2752c54477", "F11 top intensity outside the tolerance"),
    Known(
        "css", "long.reaches_distance", 3, "ba5f83dcf9", "F6 long sessions short of the KB target"
    ),
    Known("css", "prefs.honoured", 1, "1dafc3202c", "F12 day/time preference not kept"),
    Known("css", "season.phase_weeks", 6, "4444799b25", "F7 phase weeks outside the method"),
    Known("css", "season.ramp", 3, "1f11de7753", "F8 ramp above [recent] max_ramp"),
    Known("css", "season.recovery", 21, "a21aa5c250", "F1 the rhythm restarts at each phase"),
    Known("css", "week.hours", 25, "b921c5c055", "F3 week hours off the target"),
    Known("css", "workout.progression", 1, "9e344858b8", "F13 no progression over the phase"),
    Known("css", "workout.variety", 18, "47cb9c486f", "F13 identical key sessions"),
    # daniels
    Known("daniels", "hard.before_race", 18, "ef6bc88fc3", "F10 hard day before a test or race"),
    Known("daniels", "hard.race_counts", 1, "a62d25b611", "F9 tests in recovery weeks"),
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
    Known("daniels", "season.phase_weeks", 6, "a8817812ad", "F7 phase weeks outside the method"),
    Known("daniels", "season.ramp", 2, "b1012939f5", "F8 ramp above [recent] max_ramp"),
    Known("daniels", "season.recovery", 25, "1f2b4b6a28", "F1 the rhythm restarts at each phase"),
    Known(
        "daniels",
        "session.limits",
        12,
        "5824944bf6",
        "F4 key roles without a limit take the minutes",
    ),
    Known("daniels", "week.complete", 2, "c7f3630e29", "F3 pattern sessions dropped"),
    Known("daniels", "week.hours", 25, "11d6c2e05d", "F3 week hours off the target"),
    Known(
        "daniels", "workout.adds_up", 20, "dfa2fec85a", "F14 name states the effort, not the length"
    ),
    Known("daniels", "workout.parses", 1, "5e3f1b2349", "F5 short ride renders a negative step"),
    Known("daniels", "workout.progression", 1, "c74662816b", "F13 no progression over the phase"),
    Known("daniels", "workout.variety", 5, "789d032960", "F13 identical key sessions"),
    # friel
    Known("friel", "hard.before_race", 6, "20b397230c", "F10 hard day before a test or race"),
    Known("friel", "hard.race_counts", 27, "512175781c", "F9 tests in recovery weeks"),
    Known("friel", "input.named", 3, "b2b71aee68", "F2 hours/taper outside the method, not named"),
    Known("friel", "intensity.split", 9, "f747c819d7", "F11 top intensity outside the tolerance"),
    Known("friel", "prefs.honoured", 2, "a458e1abcf", "F12 day/time preference not kept"),
    Known("friel", "season.phase_weeks", 6, "d5fa1c7f9f", "F7 phase weeks outside the method"),
    Known("friel", "season.ramp", 2, "9a22fb15f1", "F8 ramp above [recent] max_ramp"),
    Known("friel", "season.recovery", 30, "440b40a624", "F1 the rhythm restarts at each phase"),
    Known("friel", "week.hours", 32, "3db2b5a965", "F3 week hours off the target"),
    Known("friel", "workout.variety", 29, "faa01a5d75", "F13 identical key sessions"),
    # hansons
    Known(
        "hansons", "input.named", 3, "93eacb06b9", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "hansons",
        "long.reaches_distance",
        3,
        "9b62b7ac37",
        "F6 long sessions short of the KB target",
    ),
    Known("hansons", "prefs.honoured", 2, "b41392c37b", "F12 day/time preference not kept"),
    Known("hansons", "season.phase_weeks", 7, "52d3f14b51", "F7 phase weeks outside the method"),
    Known("hansons", "season.recovery", 2, "b41392c37b", "F1 the rhythm restarts at each phase"),
    Known(
        "hansons",
        "session.limits",
        2,
        "2103b54b01",
        "F4 key roles without a limit take the minutes",
    ),
    Known("hansons", "week.complete", 4, "59dc45bf30", "F3 pattern sessions dropped"),
    Known("hansons", "week.hours", 15, "4b36fe465e", "F3 week hours off the target"),
    Known("hansons", "workout.parses", 4, "275c380f06", "F5 short ride renders a negative step"),
    Known("hansons", "workout.progression", 3, "9b62b7ac37", "F13 no progression over the phase"),
    Known("hansons", "workout.variety", 1, "5286896471", "F13 identical key sessions"),
    # lydiard
    Known("lydiard", "hard.before_race", 18, "90d394a8e1", "F10 hard day before a test or race"),
    Known("lydiard", "hard.race_counts", 20, "32f062783a", "F9 tests in recovery weeks"),
    Known(
        "lydiard", "input.named", 3, "6de240aa62", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "lydiard", "intensity.split", 21, "4e8d5e6bab", "F11 top intensity outside the tolerance"
    ),
    Known(
        "lydiard",
        "long.reaches_distance",
        2,
        "18eeed63b2",
        "F6 long sessions short of the KB target",
    ),
    Known("lydiard", "prefs.honoured", 4, "7b26c82201", "F12 day/time preference not kept"),
    Known("lydiard", "season.phase_weeks", 24, "5b120883f7", "F7 phase weeks outside the method"),
    Known("lydiard", "season.ramp", 1, "f9672e4211", "F8 ramp above [recent] max_ramp"),
    Known("lydiard", "season.recovery", 2, "bc635fbb23", "F1 the rhythm restarts at each phase"),
    Known("lydiard", "week.complete", 3, "f225ff6bb3", "F3 pattern sessions dropped"),
    Known("lydiard", "week.hours", 25, "8308f2d772", "F3 week hours off the target"),
    Known(
        "lydiard", "workout.adds_up", 23, "43fa08916d", "F14 name states the effort, not the length"
    ),
    Known("lydiard", "workout.variety", 4, "25b66178f4", "F13 identical key sessions"),
    # maf
    Known("maf", "hard.before_race", 2, "43286c2c2f", "F10 hard day before a test or race"),
    Known("maf", "hard.race_counts", 23, "f6c35ad0cc", "F9 tests in recovery weeks"),
    Known("maf", "input.named", 3, "3e04e9ccce", "F2 hours/taper outside the method, not named"),
    Known(
        "maf", "long.reaches_distance", 3, "c83f15ec84", "F6 long sessions short of the KB target"
    ),
    Known("maf", "prefs.honoured", 2, "94a454e554", "F12 day/time preference not kept"),
    Known("maf", "season.phase_weeks", 4, "2f85420f67", "F7 phase weeks outside the method"),
    Known("maf", "season.ramp", 5, "5cae29fd9b", "F8 ramp above [recent] max_ramp"),
    Known("maf", "season.recovery", 23, "8eb1f92ae3", "F1 the rhythm restarts at each phase"),
    Known(
        "maf", "session.limits", 2, "e6574310b7", "F4 key roles without a limit take the minutes"
    ),
    Known("maf", "test.not_with_long", 4, "5f03283d56", "F17 test on a long-session day"),
    Known("maf", "week.complete", 1, "561ce2a814", "F3 pattern sessions dropped"),
    Known("maf", "week.hours", 26, "742fd6974e", "F3 week hours off the target"),
    Known("maf", "workout.progression", 2, "3e2fd38be5", "F13 no progression over the phase"),
    Known("maf", "workout.variety", 6, "90707787ea", "F13 identical key sessions"),
    # norwegian
    Known("norwegian", "hard.before_race", 15, "6e788ba294", "F10 hard day before a test or race"),
    Known("norwegian", "hard.race_counts", 16, "31cfe11ab7", "F9 tests in recovery weeks"),
    Known(
        "norwegian", "input.named", 3, "6155a88d98", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "norwegian", "intensity.split", 26, "d94b881dc2", "F11 top intensity outside the tolerance"
    ),
    Known(
        "norwegian",
        "long.reaches_distance",
        3,
        "8d0dfad585",
        "F6 long sessions short of the KB target",
    ),
    Known("norwegian", "prefs.honoured", 3, "eca702e38d", "F12 day/time preference not kept"),
    Known("norwegian", "season.phase_weeks", 5, "8b02c7e974", "F7 phase weeks outside the method"),
    Known("norwegian", "season.ramp", 2, "21ba6d9fc3", "F8 ramp above [recent] max_ramp"),
    Known("norwegian", "season.recovery", 24, "8ed31be28e", "F1 the rhythm restarts at each phase"),
    Known("norwegian", "week.complete", 3, "8f08122800", "F3 pattern sessions dropped"),
    Known("norwegian", "week.hours", 26, "d94b881dc2", "F3 week hours off the target"),
    Known("norwegian", "workout.progression", 1, "9610634a39", "F13 no progression over the phase"),
    Known("norwegian", "workout.variety", 24, "34fc200a9a", "F13 identical key sessions"),
    # pfitzinger
    Known("pfitzinger", "hard.race_counts", 1, "be719587be", "F9 tests in recovery weeks"),
    Known(
        "pfitzinger", "input.named", 3, "9bc2863406", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pfitzinger", "intensity.split", 13, "d59737f62f", "F11 top intensity outside the tolerance"
    ),
    Known("pfitzinger", "prefs.honoured", 2, "e70c0d28d5", "F12 day/time preference not kept"),
    Known("pfitzinger", "revise.local", 1, "c46ec76439", "F15 an event changes other weeks"),
    Known(
        "pfitzinger", "season.phase_weeks", 11, "ed79ee2907", "F7 phase weeks outside the method"
    ),
    Known(
        "pfitzinger", "season.recovery", 12, "28632d894e", "F1 the rhythm restarts at each phase"
    ),
    Known(
        "pfitzinger",
        "session.limits",
        3,
        "f9a539ad3b",
        "F4 key roles without a limit take the minutes",
    ),
    Known("pfitzinger", "week.complete", 2, "4e209d6435", "F3 pattern sessions dropped"),
    Known("pfitzinger", "week.hours", 16, "30d9e8afa7", "F3 week hours off the target"),
    Known(
        "pfitzinger",
        "workout.adds_up",
        1,
        "00eac42c71",
        "F14 name states the effort, not the length",
    ),
    Known(
        "pfitzinger", "workout.progression", 2, "6fb62387ba", "F13 no progression over the phase"
    ),
    Known("pfitzinger", "workout.variety", 9, "335cc6f598", "F13 identical key sessions"),
    # polarised
    Known("polarised", "hard.before_race", 8, "fd91852464", "F10 hard day before a test or race"),
    Known("polarised", "hard.race_counts", 29, "bd3c539da3", "F9 tests in recovery weeks"),
    Known(
        "polarised", "input.named", 3, "8f857bd672", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "polarised", "intensity.split", 31, "f9eb39e76d", "F11 top intensity outside the tolerance"
    ),
    Known(
        "polarised",
        "long.reaches_distance",
        3,
        "aa760e180a",
        "F6 long sessions short of the KB target",
    ),
    Known("polarised", "prefs.honoured", 4, "f181eddcb2", "F12 day/time preference not kept"),
    Known("polarised", "season.phase_weeks", 4, "99bb2008e0", "F7 phase weeks outside the method"),
    Known("polarised", "season.ramp", 4, "5892e9e5ec", "F8 ramp above [recent] max_ramp"),
    Known("polarised", "season.recovery", 28, "d68a07afc3", "F1 the rhythm restarts at each phase"),
    Known("polarised", "season.taper", 1, "e7748b23e6", "F16 taper volume off the method share"),
    Known(
        "polarised",
        "session.limits",
        12,
        "7a99703847",
        "F4 key roles without a limit take the minutes",
    ),
    Known("polarised", "week.complete", 6, "4458eeee9e", "F3 pattern sessions dropped"),
    Known("polarised", "week.hours", 31, "96df6f34ff", "F3 week hours off the target"),
    Known("polarised", "workout.progression", 5, "f7e8a5901d", "F13 no progression over the phase"),
    Known("polarised", "workout.variety", 28, "3e9fef9d15", "F13 identical key sessions"),
    # pyramidal
    Known("pyramidal", "hard.before_race", 6, "63d442552d", "F10 hard day before a test or race"),
    Known("pyramidal", "hard.race_counts", 28, "d9b18e0b3a", "F9 tests in recovery weeks"),
    Known(
        "pyramidal", "input.named", 3, "0589b8dba0", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pyramidal", "intensity.split", 33, "f8fae66b7f", "F11 top intensity outside the tolerance"
    ),
    Known(
        "pyramidal",
        "long.reaches_distance",
        4,
        "618e80b269",
        "F6 long sessions short of the KB target",
    ),
    Known("pyramidal", "prefs.honoured", 4, "c6fedb84d9", "F12 day/time preference not kept"),
    Known("pyramidal", "season.phase_weeks", 6, "eed9deb8a1", "F7 phase weeks outside the method"),
    Known("pyramidal", "season.ramp", 3, "e601c3355b", "F8 ramp above [recent] max_ramp"),
    Known("pyramidal", "season.recovery", 28, "0c25aaff82", "F1 the rhythm restarts at each phase"),
    Known(
        "pyramidal",
        "session.limits",
        1,
        "52205f6ad4",
        "F4 key roles without a limit take the minutes",
    ),
    Known("pyramidal", "week.complete", 2, "5979b3f31c", "F3 pattern sessions dropped"),
    Known("pyramidal", "week.hours", 34, "e465f4f5f3", "F3 week hours off the target"),
    Known("pyramidal", "workout.variety", 30, "1b2d5ac9ed", "F13 identical key sessions"),
    # reverse
    Known("reverse", "hard.before_race", 5, "e4f2136709", "F10 hard day before a test or race"),
    Known("reverse", "hard.race_counts", 15, "0bd198495f", "F9 tests in recovery weeks"),
    Known(
        "reverse", "input.named", 3, "2817f14b46", "F2 hours/taper outside the method, not named"
    ),
    Known("reverse", "intensity.split", 4, "8bdc6fed8a", "F11 top intensity outside the tolerance"),
    Known(
        "reverse",
        "long.reaches_distance",
        6,
        "39b8e6bd34",
        "F6 long sessions short of the KB target",
    ),
    Known("reverse", "prefs.honoured", 1, "abbcdc4d09", "F12 day/time preference not kept"),
    Known("reverse", "season.phase_weeks", 4, "0e0683e085", "F7 phase weeks outside the method"),
    Known("reverse", "season.ramp", 3, "aeed756c4c", "F8 ramp above [recent] max_ramp"),
    Known("reverse", "season.recovery", 4, "9381b96034", "F1 the rhythm restarts at each phase"),
    Known(
        "reverse",
        "session.limits",
        1,
        "310e2e6c53",
        "F4 key roles without a limit take the minutes",
    ),
    Known("reverse", "week.complete", 4, "0e0683e085", "F3 pattern sessions dropped"),
    Known("reverse", "week.hours", 19, "1f6497a74b", "F3 week hours off the target"),
    Known("reverse", "workout.variety", 17, "589d3a8733", "F13 identical key sessions"),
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
# that holds something, a workout that leans on another one or has a target the watch cannot take.
# (workout.parses is not here yet: a short ride renders a negative step, see KNOWN_FAILURES.)
ALWAYS = (
    "season.builds",
    "season.deterministic",
    "days.rest",
    "race.day_free",
    "fixed.optional_empty",
    "workout.self_contained",
    "workout.targets",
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
