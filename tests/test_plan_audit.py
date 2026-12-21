"""#290 phase A: the plan builder audit on the seed knowledge base.

The fast set of the option matrix (``plan_audit.fast``) runs per method against the
knowledge base a fresh install gets (``plan_audit.fresh_install``, #290 phase C): the
product seeds with their rules once the repository has them (#331), before that the seed
texts in ``docs/plan-methods`` and the workout method's seed. While there is no seed for
the season method, it is put together from the synthetic season-method snippets the other
builder tests already use (limits, split, races, blocks and recent); no coaching value is
typed here.

Every failure the audit finds today is listed in ``KNOWN_FAILURES``: per method and
invariant the number of failing cases and a digest of their ids. The test is strict both
ways: a new failure fails it, and so does a known one that starts passing (phase B fixes
the builder or the KB, then removes its line). On a mismatch the test prints the lines to
paste. All athletes, races and moments are made up."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_long_sessions import KEY_LIMITS, LIMITS, SPLIT
from test_plan_methods import DOCS
from test_race_blocks import BLOCKS, SEASON
from test_recent_start import RECENT

from vibesynergy.query import plan_audit, plan_invariants, plan_methods

FLOOR = "test_fresh_weeks = 6\nsport_floor = 0.8\nsport_floor_weeks = 4"  # #732
SEASON_METHOD = (
    SPLIT + LIMITS + KEY_LIMITS + SEASON + BLOCKS + RECENT.replace("test_fresh_weeks = 6", FLOOR)
)


# Added only while the KB a fresh install gets has no season method of its own.
SYNTHETIC = [
    {
        "slug": "season-method",
        "title": "Seizoensmethode",
        "topic": "season-method",
        "body_md": f"# Seizoensmethode\n\n```toml\n{SEASON_METHOD}\n```\n",
    }
]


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
    """Hash of case ids; an entry may be ``id:severity`` so a warning that becomes an error
    (or the other way round) changes the digest although the same cases fail."""
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:10]


def _worst(failures: list[Any]) -> dict[str, str]:
    """Per invariant the highest severity among one case's failures."""
    worst: dict[str, str] = {}
    for f in failures:
        if worst.get(f.invariant) != "error":
            worst[f.invariant] = f.severity
    return worst


def _found(outcomes: list[Any]) -> dict[str, list[str]]:
    """Per invariant the failing cases as ``case id:severity``."""
    found: dict[str, list[str]] = defaultdict(list)
    for o in outcomes:
        for inv, severity in sorted(_worst(o.failures).items()):
            found[inv].append(f"{o.case.id}:{severity}")
    return found


# KNOWN_FAILURES: the failures of phase A, to be fixed in phase B (#290). One line per method
# and invariant; the note starts with the cause (F1, F2, ...) as the phase A findings group
# them. Remove or update a line when a fix lands.
KNOWN_FAILURES: list[Known] = [
    Known("8020", "input.named", 3, "47793848eb", "F2 hours/taper outside the method, not named"),
    Known("8020", "intensity.split", 29, "1ffd4404f4", "F11 top intensity outside the tolerance"),
    Known(
        "8020",
        "long.race_practice",
        1,
        "0241aff18f",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "8020", "long.reaches_distance", 4, "aa61802c67", "F6 long sessions short of the KB target"
    ),
    Known(
        "8020",
        "long.reaches_max",
        3,
        "746272f83a",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("8020", "prefs.honoured", 2, "89b2e6f5b0", "F12 day/time preference not kept"),
    Known(
        "8020",
        "revise.local",
        1,
        "985404fd37",
        "#735: a race's test buffer moves later tests, outside the local window",
    ),
    Known("8020", "season.phase_weeks", 3, "c94387c343", "F7 phase weeks outside the method"),
    Known(
        "8020",
        "test.retest_due",
        1,
        "8998d99d38",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("8020", "week.complete", 8, "7e7f51d669", "F3 pattern sessions dropped"),
    Known("8020", "week.hours", 4, "9600469e4e", "F3 week hours off the target"),
    Known(
        "8020",
        "week.hours_cap",
        1,
        "8998d99d38",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "8020",
        "week.hours_fields",
        2,
        "2510cba928",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("8020", "workout.variety", 28, "f735c5f6f5", "F13 identical key sessions"),
    Known("block", "input.named", 3, "50849d1bb6", "F2 hours/taper outside the method, not named"),
    Known("block", "intensity.split", 20, "d39cc92f28", "F11 top intensity outside the tolerance"),
    Known(
        "block", "long.reaches_distance", 1, "67e41a7eb1", "F6 long sessions short of the KB target"
    ),
    Known(
        "block",
        "long.reaches_max",
        1,
        "67e41a7eb1",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("block", "prefs.honoured", 3, "aa892759c8", "F12 day/time preference not kept"),
    Known(
        "block",
        "rest.streak",
        4,
        "a5becac4de",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known("block", "season.phase_weeks", 5, "2d846cca73", "F7 phase weeks outside the method"),
    Known(
        "block",
        "session.limits",
        1,
        "6d8ca0e6c9",
        "#734: a session below its minimum in a week where a race's own time came off (named)",
    ),
    Known(
        "block",
        "strength.dose",
        1,
        "38d5343e7e",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "block",
        "test.retest_due",
        1,
        "69914e4b9e",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("block", "week.complete", 7, "f9b077f87d", "F3 pattern sessions dropped"),
    Known("block", "week.hours", 7, "1e86bdf8a5", "F3 week hours off the target"),
    Known(
        "block",
        "week.hours_cap",
        1,
        "69914e4b9e",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "block",
        "week.hours_fields",
        6,
        "2cc75a3587",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("block", "workout.progression", 3, "12f8a93440", "F13 no progression over the phase"),
    Known(
        "coggan",
        "hard.before_race",
        5,
        "0450493997",
        "#735: a retest the day before a test or hard session",
    ),
    Known("coggan", "input.named", 3, "4eaf63ec0d", "F2 hours/taper outside the method, not named"),
    Known("coggan", "intensity.split", 18, "8feef9456b", "F11 top intensity outside the tolerance"),
    Known(
        "coggan",
        "long.race_practice",
        1,
        "d29cc17622",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "coggan",
        "long.reaches_distance",
        2,
        "25a0b21e71",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "coggan",
        "long.reaches_max",
        2,
        "25a0b21e71",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("coggan", "prefs.honoured", 2, "5c012ce051", "F12 day/time preference not kept"),
    Known(
        "coggan",
        "rest.streak",
        3,
        "b0f2f0847d",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known("coggan", "season.phase_weeks", 4, "969208cdee", "F7 phase weeks outside the method"),
    Known("coggan", "session.limits", 1, "bf98d8341d", "F12 day preference not kept"),
    Known(
        "coggan",
        "strength.dose",
        10,
        "47477f8c4e",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "coggan",
        "swim.css_set",
        9,
        "dcae1b636c",
        "#761: fewer key sessions fit once a hard day holds one hard session",
    ),
    Known(
        "coggan",
        "test.retest_due",
        2,
        "e7c5b4a7d8",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("coggan", "week.complete", 9, "1c9e11b182", "F3 pattern sessions dropped"),
    Known("coggan", "week.hours", 9, "bdd5d3d731", "F3 week hours off the target"),
    Known(
        "coggan",
        "week.hours_cap",
        3,
        "11aa2be363",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "coggan",
        "week.hours_fields",
        5,
        "1b6ad96405",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("coggan", "workout.variety", 18, "454488e03e", "F13 identical key sessions"),
    Known("css", "input.named", 3, "e03d3f972b", "F2 hours/taper outside the method, not named"),
    Known("css", "intensity.split", 21, "47712b13ec", "F11 top intensity outside the tolerance"),
    Known(
        "css", "long.reaches_distance", 4, "b759ac928b", "F6 long sessions short of the KB target"
    ),
    Known(
        "css",
        "long.reaches_max",
        3,
        "10392ebe4a",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("css", "prefs.honoured", 1, "faa2498f23", "F12 day/time preference not kept"),
    Known(
        "css",
        "revise.local",
        1,
        "d74e26c7aa",
        "#735: a race's test buffer moves later tests, outside the local window",
    ),
    Known("css", "season.phase_weeks", 3, "ff1717bc4f", "F7 phase weeks outside the method"),
    Known(
        "css",
        "swim.continuous",
        1,
        "ef43afc555",
        "#738: the method's own long swim is not continuous before an open-water race",
    ),
    Known(
        "css",
        "swim.css_set",
        2,
        "841a6b5887",
        "#783/#784: new case after the race-recovery and hard-day changes (named)",
    ),
    Known("css", "week.complete", 3, "22caf24e0a", "F3 pattern sessions dropped"),
    Known("css", "week.hours", 7, "fac93dba5b", "F3 week hours off the target"),
    Known(
        "css",
        "week.hours_fields",
        7,
        "8409826ff4",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("css", "workout.progression", 1, "3f97ea3bae", "F13 no progression over the phase"),
    Known("css", "workout.variety", 18, "5cf3816c8f", "F13 identical key sessions"),
    Known(
        "daniels", "input.named", 3, "6e6df1035f", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "daniels",
        "long.race_practice",
        1,
        "3d4d17c957",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "daniels",
        "long.reaches_distance",
        3,
        "9d6780ba3a",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "daniels",
        "long.reaches_max",
        3,
        "9d6780ba3a",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("daniels", "season.phase_weeks", 2, "634f9c0dec", "F7 phase weeks outside the method"),
    Known("daniels", "session.limits", 1, "63771c438a", "F12 day preference not kept"),
    Known(
        "daniels",
        "strength.dose",
        1,
        "63f4505af5",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "daniels",
        "test.retest_due",
        2,
        "01c4d3294d",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("daniels", "week.complete", 4, "855fd99704", "F3 pattern sessions dropped"),
    Known("daniels", "week.hours", 11, "442f156f26", "F3 week hours off the target"),
    Known(
        "daniels",
        "week.hours_cap",
        1,
        "ee0c2f3e36",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "daniels",
        "week.hours_fields",
        10,
        "6b286c8b63",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known(
        "daniels", "workout.adds_up", 19, "ff2798f224", "F14 name states the effort, not the length"
    ),
    Known("daniels", "workout.variety", 1, "03416bf8d5", "F13 identical key sessions"),
    Known("friel", "input.named", 3, "4f3b736d4b", "F2 hours/taper outside the method, not named"),
    Known("friel", "intensity.split", 11, "dd22c95424", "F11 top intensity outside the tolerance"),
    Known(
        "friel",
        "long.race_practice",
        1,
        "a634600ac7",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "friel", "long.reaches_distance", 3, "41b9ebd311", "F6 long sessions short of the KB target"
    ),
    Known(
        "friel",
        "long.reaches_max",
        1,
        "44fe01a1ee",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known(
        "friel",
        "race.week_load",
        1,
        "7d99fb72d2",
        "F36 B race eve heavier than a normal day (fails on main too; #339 matrix)",
    ),
    Known("friel", "season.phase_weeks", 5, "5d8db3f61e", "F7 phase weeks outside the method"),
    Known(
        "friel",
        "strength.dose",
        1,
        "a34a05805d",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "friel",
        "swim.continuous",
        1,
        "44fe01a1ee",
        "#738: the method's own long swim is not continuous before an open-water race",
    ),
    Known(
        "friel",
        "swim.css_set",
        15,
        "66c623a40d",
        "#738: the method's own swim pattern has no CSS- pace set in build or peak",
    ),
    Known(
        "friel",
        "test.retest_due",
        2,
        "c1aa31132c",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("friel", "week.complete", 1, "44fe01a1ee", "F3 pattern sessions dropped"),
    Known("friel", "week.hours", 5, "154ddb274b", "F3 week hours off the target"),
    Known(
        "friel",
        "week.hours_fields",
        5,
        "154ddb274b",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known(
        "friel",
        "workout.progression",
        1,
        "7ef1e96080",
        "#738: the new swim pattern changes the failing cases",
    ),
    Known("friel", "workout.variety", 28, "4854c890b9", "F13 identical key sessions"),
    Known(
        "hansons", "input.named", 3, "11f29075e2", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "hansons",
        "long.race_practice",
        4,
        "85cf5de1af",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "hansons",
        "long.reaches_distance",
        5,
        "8f444fe82a",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "hansons",
        "long.reaches_max",
        4,
        "625bd5028f",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("hansons", "prefs.honoured", 1, "4f127b0691", "F12 day/time preference not kept"),
    Known(
        "hansons",
        "rest.streak",
        1,
        "2e7200d5e9",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known("hansons", "season.phase_weeks", 5, "e2401868cb", "F7 phase weeks outside the method"),
    Known("hansons", "session.limits", 2, "6ecf4555fb", "F12 day preference not kept"),
    Known(
        "hansons",
        "strength.dose",
        1,
        "09e9a04548",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known("hansons", "week.complete", 6, "54c4e41480", "F3 pattern sessions dropped"),
    Known("hansons", "week.hours", 3, "6086fa90e9", "F3 week hours off the target"),
    Known(
        "hansons",
        "week.hours_cap",
        1,
        "38a089a220",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "hansons",
        "week.hours_fields",
        2,
        "c8a0b58419",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("hansons", "workout.variety", 2, "a80d9e5dd0", "F13 identical key sessions"),
    Known(
        "lydiard", "input.named", 3, "eb6a5e2ce9", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "lydiard", "intensity.split", 15, "d11c3831dd", "F11 top intensity outside the tolerance"
    ),
    Known(
        "lydiard",
        "long.race_practice",
        1,
        "c099ee9e81",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "lydiard",
        "long.reaches_distance",
        3,
        "bc850062ea",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "lydiard",
        "long.reaches_max",
        3,
        "bc850062ea",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("lydiard", "prefs.honoured", 3, "2e531b4a96", "F12 day/time preference not kept"),
    Known("lydiard", "season.phase_weeks", 23, "384dea2b24", "F7 phase weeks outside the method"),
    Known(
        "lydiard",
        "strength.dose",
        2,
        "3ec49ba902",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "lydiard",
        "test.retest_due",
        1,
        "c4250da50a",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("lydiard", "week.complete", 21, "d628d4b7cf", "F3 pattern sessions dropped"),
    Known("lydiard", "week.hours", 12, "280121291f", "F3 week hours off the target"),
    Known(
        "lydiard",
        "week.hours_cap",
        1,
        "c4250da50a",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "lydiard",
        "week.hours_fields",
        11,
        "ecf60ebf82",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known(
        "lydiard", "workout.adds_up", 20, "f22634deef", "F14 name states the effort, not the length"
    ),
    Known("lydiard", "workout.variety", 4, "a94d97ee86", "F13 identical key sessions"),
    Known("maf", "input.named", 3, "6f8ea5d29a", "F2 hours/taper outside the method, not named"),
    Known(
        "maf",
        "long.race_practice",
        1,
        "45d3fa6f92",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "maf", "long.reaches_distance", 6, "78166c640f", "F6 long sessions short of the KB target"
    ),
    Known(
        "maf",
        "long.reaches_max",
        6,
        "78166c640f",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known(
        "maf",
        "rest.streak",
        2,
        "87da83d43b",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known("maf", "season.phase_weeks", 5, "331ca04569", "F7 phase weeks outside the method"),
    Known("maf", "session.limits", 1, "a3ae9b3201", "F12 day preference not kept"),
    Known(
        "maf",
        "swim.css_set",
        5,
        "2378e0fd9d",
        "#761: fewer key sessions fit once a hard day holds one hard session",
    ),
    Known(
        "maf",
        "test.retest_due",
        1,
        "a23ecc40a5",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known(
        "maf",
        "week.complete",
        6,
        "3985f4015d",
        "#761: fewer key sessions fit once a hard day holds one hard session",
    ),
    Known("maf", "week.hours", 6, "710fa5b8a2", "F3 week hours off the target"),
    Known(
        "maf",
        "week.hours_cap",
        1,
        "a23ecc40a5",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "maf",
        "week.hours_fields",
        5,
        "9f1bd98f3d",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("maf", "workout.variety", 5, "911d9c3966", "F13 identical key sessions"),
    Known(
        "norwegian", "input.named", 3, "ec44ea04e4", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "norwegian", "intensity.split", 24, "bf2869f4d8", "F11 top intensity outside the tolerance"
    ),
    Known(
        "norwegian",
        "long.race_practice",
        1,
        "584cece4ac",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "norwegian",
        "long.reaches_distance",
        3,
        "c0de05bdcf",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "norwegian",
        "long.reaches_max",
        2,
        "a0ffd6aa4e",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("norwegian", "prefs.honoured", 2, "654e55a48b", "F12 day/time preference not kept"),
    Known(
        "norwegian",
        "rest.streak",
        4,
        "739a977586",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known(
        "norwegian",
        "revise.local",
        1,
        "5b73e17517",
        "#735: a race's test buffer moves later tests, outside the local window",
    ),
    Known("norwegian", "season.phase_weeks", 4, "b96627dc3c", "F7 phase weeks outside the method"),
    Known(
        "norwegian",
        "swim.css_set",
        3,
        "39791e9d7b",
        "#761: fewer key sessions fit once a hard day holds one hard session",
    ),
    Known(
        "norwegian",
        "test.retest_due",
        1,
        "994520e86a",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("norwegian", "week.complete", 19, "504b1ef654", "F3 pattern sessions dropped"),
    Known("norwegian", "week.hours", 4, "01a3900bba", "F3 week hours off the target"),
    Known(
        "norwegian",
        "week.hours_cap",
        1,
        "994520e86a",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "norwegian",
        "week.hours_fields",
        3,
        "39791e9d7b",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("norwegian", "workout.variety", 24, "16b5f66811", "F13 identical key sessions"),
    Known(
        "pfitzinger", "input.named", 3, "bd77eb4a2a", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pfitzinger", "intensity.split", 12, "8b29f62cb8", "F11 top intensity outside the tolerance"
    ),
    Known(
        "pfitzinger",
        "long.reaches_distance",
        2,
        "9aaa5f925e",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "pfitzinger",
        "long.reaches_max",
        2,
        "9aaa5f925e",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known(
        "pfitzinger",
        "prefs.honoured",
        1,
        "e7f7e3986d",
        "F12 day/time preference not kept (#730: the recovery week after a long B race keeps "
        "the method's test, which takes the preferred long-run day; named)",
    ),
    Known(
        "pfitzinger", "season.phase_weeks", 12, "d706f317a2", "F7 phase weeks outside the method"
    ),
    Known("pfitzinger", "session.limits", 1, "9bc3aa1946", "F12 day preference not kept"),
    Known(
        "pfitzinger",
        "strength.dose",
        1,
        "bc0789e14b",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "pfitzinger",
        "test.retest_due",
        2,
        "fb210db747",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("pfitzinger", "week.complete", 5, "f905202c84", "F3 pattern sessions dropped"),
    Known("pfitzinger", "week.hours", 6, "3882110044", "F3 week hours off the target"),
    Known(
        "pfitzinger",
        "week.hours_cap",
        1,
        "0278f19cf3",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "pfitzinger",
        "week.hours_fields",
        5,
        "a52e9a35b9",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known(
        "pfitzinger",
        "workout.adds_up",
        2,
        "4003ec2de8",
        "F14 name states the effort, not the length",
    ),
    Known(
        "pfitzinger", "workout.progression", 1, "9bc3aa1946", "F13 no progression over the phase"
    ),
    Known("pfitzinger", "workout.variety", 3, "d90bb641fa", "F13 identical key sessions"),
    Known(
        "polarised", "input.named", 3, "6427e06dea", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "polarised", "intensity.split", 30, "55061d4d7f", "F11 top intensity outside the tolerance"
    ),
    Known(
        "polarised",
        "long.race_practice",
        1,
        "27119430df",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "polarised",
        "long.reaches_distance",
        4,
        "97da189abd",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "polarised",
        "long.reaches_max",
        3,
        "60bafce930",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("polarised", "prefs.honoured", 4, "eab828551f", "F12 day/time preference not kept"),
    Known(
        "polarised",
        "revise.local",
        1,
        "5da94e06fd",
        "#735: a race's test buffer moves later tests, outside the local window",
    ),
    Known("polarised", "season.phase_weeks", 5, "1609f702d6", "F7 phase weeks outside the method"),
    Known("polarised", "session.limits", 1, "8f5c43ec1f", "F12 day preference not kept"),
    Known(
        "polarised",
        "strength.dose",
        4,
        "01f4f47b28",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "polarised",
        "swim.continuous",
        2,
        "7132552515",
        "#738: the method's own long swim is not continuous before an open-water race",
    ),
    Known(
        "polarised",
        "swim.css_set",
        1,
        "8f5c43ec1f",
        "#761: fewer key sessions fit once a hard day holds one hard session",
    ),
    Known(
        "polarised",
        "test.retest_due",
        1,
        "97b5923287",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("polarised", "week.complete", 9, "578a6feac3", "F3 pattern sessions dropped"),
    Known("polarised", "week.hours", 9, "2987f40107", "F3 week hours off the target"),
    Known(
        "polarised",
        "week.hours_fields",
        8,
        "549553e9e4",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("polarised", "workout.progression", 4, "89816e6f6b", "F13 no progression over the phase"),
    Known("polarised", "workout.variety", 27, "797e28b40b", "F13 identical key sessions"),
    Known(
        "pyramidal", "input.named", 3, "65c906d94c", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pyramidal", "intensity.split", 25, "3f6838e711", "F11 top intensity outside the tolerance"
    ),
    Known(
        "pyramidal",
        "long.race_practice",
        1,
        "3e46296e05",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "pyramidal",
        "long.reaches_distance",
        4,
        "563a5de79e",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "pyramidal",
        "long.reaches_max",
        3,
        "055f9b4d65",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("pyramidal", "prefs.honoured", 1, "7516ca19dd", "F12 day/time preference not kept"),
    Known(
        "pyramidal",
        "revise.local",
        1,
        "b9c070b428",
        "#735: a race's test buffer moves later tests, outside the local window",
    ),
    Known("pyramidal", "season.phase_weeks", 5, "279f83f9ae", "F7 phase weeks outside the method"),
    Known(
        "pyramidal",
        "strength.after_key",
        2,
        "6c30573f03",
        "F38 strength not on a key day in a custom-race week (#737)",
    ),
    Known(
        "pyramidal",
        "strength.dose",
        1,
        "1cee7c7534",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "pyramidal",
        "test.retest_due",
        1,
        "c1a328fcf1",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("pyramidal", "week.complete", 9, "68979682fb", "F3 pattern sessions dropped"),
    Known("pyramidal", "week.hours", 10, "46381a1c85", "F3 week hours off the target"),
    Known(
        "pyramidal",
        "week.hours_cap",
        1,
        "c1a328fcf1",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "pyramidal",
        "week.hours_fields",
        9,
        "0262701dbd",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("pyramidal", "workout.progression", 3, "22b8347e1c", "F13 no progression over the phase"),
    Known("pyramidal", "workout.variety", 28, "213dc9ef8e", "F13 identical key sessions"),
    Known(
        "reverse", "input.named", 3, "1ccdee082d", "F2 hours/taper outside the method, not named"
    ),
    Known("reverse", "intensity.split", 8, "1c050d61ff", "F11 top intensity outside the tolerance"),
    Known(
        "reverse",
        "long.reaches_distance",
        6,
        "a33b4d8210",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "reverse",
        "long.reaches_max",
        6,
        "a33b4d8210",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("reverse", "prefs.honoured", 1, "8dc7137a72", "F12 day/time preference not kept"),
    Known(
        "reverse",
        "rest.streak",
        1,
        "e602fff941",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known("reverse", "season.phase_weeks", 4, "46ec287c29", "F7 phase weeks outside the method"),
    Known("reverse", "session.limits", 1, "8dc7137a72", "F12 day preference not kept"),
    Known(
        "reverse",
        "strength.dose",
        5,
        "31f526a764",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "reverse",
        "swim.continuous",
        1,
        "c7632122f0",
        "#738: the method's own long swim is not continuous before an open-water race",
    ),
    Known(
        "reverse",
        "swim.css_set",
        2,
        "d6d2a28bc4",
        "#738: the method's own swim pattern has no CSS- pace set in build or peak",
    ),
    Known(
        "reverse",
        "test.retest_due",
        2,
        "ce67f5554a",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("reverse", "week.complete", 9, "01fd9c27bf", "F3 pattern sessions dropped"),
    Known("reverse", "week.hours", 8, "e6f0fac4c6", "F3 week hours off the target"),
    Known(
        "reverse",
        "week.hours_cap",
        2,
        "ce67f5554a",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "reverse",
        "week.hours_fields",
        6,
        "28fe241f97",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("reverse", "workout.variety", 15, "ef5c08c300", "F13 identical key sessions"),
    Known(
        "stayfit", "input.named", 3, "d429e35745", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "stayfit", "intensity.split", 12, "c699da6cd1", "F11 top intensity outside the tolerance"
    ),
    Known(
        "stayfit",
        "long.race_practice",
        1,
        "21094ab2d3",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "stayfit",
        "long.reaches_distance",
        6,
        "a4491a08ae",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "stayfit",
        "long.reaches_max",
        5,
        "b58f33ce96",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("stayfit", "prefs.honoured", 3, "83b2abc889", "F12 day/time preference not kept"),
    Known("stayfit", "season.phase_weeks", 5, "3fb5bb0dcc", "F7 phase weeks outside the method"),
    Known(
        "stayfit",
        "strength.dose",
        10,
        "bf38131516",
        "F37 strength dropped in a week (short hours), not named (#737)",
    ),
    Known(
        "stayfit",
        "swim.continuous",
        3,
        "567d10fb63",
        "#738: the method's own long swim is not continuous before an open-water race",
    ),
    Known(
        "stayfit",
        "test.retest_due",
        1,
        "2ec3aae4a5",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known(
        "stayfit",
        "week.complete",
        10,
        "3ab6ab90eb",
        "#735: a retest the builder had no room for, named",
    ),
    Known("stayfit", "week.hours", 11, "c54114d363", "F3 week hours off the target"),
    Known(
        "stayfit",
        "week.hours_cap",
        5,
        "69e419baad",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "stayfit",
        "week.hours_fields",
        4,
        "d2a6ad5423",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("stayfit", "workout.progression", 1, "46b6deb2f7", "F13 no progression over the phase"),
    Known("stayfit", "workout.variety", 23, "d11fffd26f", "F13 identical key sessions"),
]

# The knowledge base's own findings on the seed texts: (invariant, where). Evidence grades
# that differ between article and block, a triathlon method without a pattern for each of
# its sports, and method keys the builder does not read.
# Owner and end date of these exceptions (#811); the weekly full run fails once it has passed.
KNOWN_KB_OWNER = "knowledge base"
KNOWN_KB_ENDS = "2027-03-31"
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
    where = tmp_path_factory.mktemp("audit")
    with plan_audit.fresh_install(where, missing=SYNTHETIC) as rt:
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
    found = _found(outcomes)
    known = {k.invariant: k for k in KNOWN_FAILURES if k.method == method}
    problems = []
    for inv in sorted(set(found) | set(known)):
        ids = found.get(inv, [])
        k = known.get(inv)
        errors = sum(i.endswith(":error") for i in ids)
        if k is None:
            problems.append(f"new failure {inv} in {len(ids)} cases, e.g. {ids[0]}")
        elif not ids:
            problems.append(f"{inv} passes now: remove its line")
        elif (len(ids), _digest(ids)) != (k.cases, k.digest):
            problems.append(
                f"{inv}: {len(ids)} cases now ({errors} as error), {k.cases} known; "
                "the failing cases or their severity changed"
            )
    assert not problems, "\n".join(problems) + "\nKnown lines now:\n" + _paste(method, found)


def test_kb_findings_match_the_known_ones(audit) -> None:
    found = {(f.invariant, f.where) for f in plan_audit.kb_findings(audit)}
    assert found == KNOWN_KB, f"new: {sorted(found - KNOWN_KB)}; fixed: {sorted(KNOWN_KB - found)}"


def test_every_invariant_has_an_id_a_severity_and_a_text() -> None:
    for ident, inv in plan_invariants.INVARIANTS.items():
        assert inv.id == ident and inv.severity in ("error", "warning") and inv.text.strip()


def test_the_replan_tool_and_the_plan_checks_hold_on_a_stored_plan(audit) -> None:
    """#290 re-audit: a season applied, then the plan checks on it and the replan tool (preview,
    apply from a day, undo, apply again) keep the replan invariants."""
    case = next(c for c in FAST if c.revise and c.weeks >= 6)
    season, refused, error = plan_audit.build(audit, case)
    assert season is not None, refused or error
    with plan_audit.copy_of(audit) as other:
        found = plan_invariants.check_revisions(other, case, season)
    replan = {f.invariant for f in found if f.invariant.startswith(("replan.", "revise.checks"))}
    assert replan == set()
    for ident in ("revise.checks_run", "replan.runs", "replan.preview_dry", "replan.from_day"):
        assert ident in plan_invariants.INVARIANTS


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


def test_a_method_added_does_not_redraw_the_sample_of_the_others() -> None:
    """The full set draws per method: with one method more in the definitions, the other
    methods keep the cases they had (a new method must not make every known failure of the
    weekly full run obsolete)."""
    fewer = {m: d for m, d in DEFS.items() if m != METHODS[-1]}
    assert METHODS[-1] not in plan_audit.season_methods(fewer)
    others = [m for m in METHODS if m != METHODS[-1]]
    before = {c.id for c in plan_audit.full(fewer, sample=60)}
    fast = {c.id for c in plan_audit.fast(DEFS)}
    drawn = {c.id for c in plan_audit.full(DEFS, sample=60) if c.method in others} - fast
    assert drawn and drawn <= before


def test_a_case_reads_as_valid_builder_settings() -> None:
    from vibesynergy.query import plan_builder

    for case in FAST:
        if not case.expect or case.expect == ("short",):
            plan_builder.validate(case.settings())


# --- property-based: random, reproducible input; the invariants that must always hold ------

# ``plan_audit.ALWAYS``: the invariants no input may break, even before phase B.
ALWAYS = plan_audit.ALWAYS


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


def test_a_limit_with_an_empty_reading_reaches_every_light_and_swim_session(audit) -> None:
    """#736: with a limit that has no reading in force, `limit.reaches_sessions` holds on a
    triathlon case (strength, core and swim sessions all carry its words)."""
    from dataclasses import replace

    base = next(c for c in FAST if c.sport == "triathlon" and not c.expect)
    case = replace(base, limit="keep it calm while my sleep is poor", core={"on": True})
    (outcome,) = plan_audit.run(audit, [case])
    assert not [f for f in outcome.failures if f.invariant == "limit.reaches_sessions"]
    season, _, _ = plan_audit.build(audit, case)
    assert season is not None
    sports = {s["sport"] for w in season["weeks"] for s in w["sessions"]}
    assert {"core", "swim"} <= sports
    # Without the limit's words on a session the invariant fails.
    for w in season["weeks"]:
        for s in w["sessions"]:
            if s["sport"] == "swim":
                s["description"] = "plain"
    context = plan_invariants.Context.load(audit.engine)
    found = plan_invariants._limit_reaches(  # pyright: ignore[reportPrivateUsage]
        context, case, season, context.plan(case), {}
    )
    assert found and {f.invariant for f in found} == {"limit.reaches_sessions"}
