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
from datetime import date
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
    Known("8020", "intensity.split", 30, "b92a9ca7ba", "F11 top intensity outside the tolerance"),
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
        "strength.dose",
        1,
        "f90439fa7c",
        "#969: the method now gets strength sessions; low hours leave out some, named",
    ),
    Known(
        "8020",
        "test.retest_due",
        1,
        "8998d99d38",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("8020", "week.complete", 8, "8059def4aa", "F3 pattern sessions dropped"),
    Known(
        "8020",
        "week.hours_cap",
        1,
        "8998d99d38",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "8020",
        "workout.variety",
        7,
        "6b3e30513b",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
    Known("block", "input.named", 3, "50849d1bb6", "F2 hours/taper outside the method, not named"),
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
    Known(
        "block",
        "strength.dose",
        1,
        "69914e4b9e",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
    ),
    Known(
        "block",
        "test.before_long",
        4,
        "4e932d2e19",
        "the week has no other day for the test: the rest is hard, taken or a rest day (named)",
    ),
    Known(
        "block",
        "test.retest_due",
        1,
        "69914e4b9e",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("block", "week.complete", 7, "9af6f28c0b", "F3 pattern sessions dropped"),
    Known(
        "block",
        "week.hours_cap",
        1,
        "69914e4b9e",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "coggan",
        "brick.grows",
        1,
        "233f93a835",
        "#829: no valid pair where the long ride cannot reach it in the KB's step; named",
    ),
    Known(
        "coggan",
        "hard.before_race",
        5,
        "0450493997",
        "#735: a retest the day before a test or hard session",
    ),
    Known("coggan", "input.named", 3, "4eaf63ec0d", "F2 hours/taper outside the method, not named"),
    Known("coggan", "intensity.split", 14, "985098bfc6", "F11 top intensity outside the tolerance"),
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
        2,
        "25a0b21e71",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known("coggan", "session.limits", 1, "bf98d8341d", "F12 day preference not kept"),
    Known(
        "coggan",
        "strength.dose",
        4,
        "f6b6ef2e17",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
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
    Known("coggan", "week.complete", 9, "dcae1b636c", "F3 pattern sessions dropped"),
    Known(
        "coggan",
        "week.hours_cap",
        3,
        "11aa2be363",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "coggan",
        "workout.variety",
        6,
        "2cabf8f20e",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
    Known("css", "input.named", 3, "e03d3f972b", "F2 hours/taper outside the method, not named"),
    Known("css", "intensity.split", 2, "4c93ad5e62", "F11 top intensity outside the tolerance"),
    Known(
        "css", "long.reaches_distance", 1, "60e7b6724a", "F6 long sessions short of the KB target"
    ),
    Known("css", "prefs.honoured", 2, "4c93ad5e62", "F12 day/time preference not kept"),
    Known(
        "css",
        "strength.dose",
        1,
        "9482f0dd16",
        "#969: the method now gets strength sessions; low hours leave out some, named",
    ),
    Known(
        "css",
        "swim.css_set",
        1,
        "ecbe42eb2c",
        "#783/#784: new case after the race-recovery and hard-day changes (named)",
    ),
    Known("css", "week.complete", 2, "648a1417fa", "F3 pattern sessions dropped"),
    Known(
        "css",
        "week.hours_cap",
        1,
        "ecbe42eb2c",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known("css", "workout.progression", 2, "84452fb923", "F13 no progression over the phase"),
    Known(
        "css",
        "workout.variety",
        1,
        "d0844c554a",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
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
    Known("daniels", "session.limits", 1, "f5e16b573e", "F12 day preference not kept"),
    Known(
        "daniels",
        "strength.dose",
        1,
        "ee0c2f3e36",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
    ),
    Known(
        "daniels",
        "test.retest_due",
        2,
        "2959987c19",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("daniels", "week.complete", 4, "235d12fb28", "F3 pattern sessions dropped"),
    Known("daniels", "week.hours", 1, "b86fbe1168", "F3 week hours off the target"),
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
        1,
        "b86fbe1168",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known("daniels", "workout.progression", 1, "f5e16b573e", "F13 no progression over the phase"),
    Known(
        "daniels",
        "workout.variety",
        1,
        "f5e16b573e",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
    Known(
        "friel",
        "brick.grows",
        1,
        "44fe01a1ee",
        "#829: no valid pair where the long ride cannot reach it in the KB's step; named",
    ),
    Known("friel", "input.named", 3, "4f3b736d4b", "F2 hours/taper outside the method, not named"),
    Known("friel", "intensity.split", 12, "7d4768f87b", "F11 top intensity outside the tolerance"),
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
        "strength.dose",
        1,
        "6f31efdae4",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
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
    Known(
        "friel",
        "workout.progression",
        1,
        "7ef1e96080",
        "#738: the new swim pattern changes the failing cases",
    ),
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
        4,
        "625bd5028f",
        "F6 long sessions short of the KB target",
    ),
    Known(
        "hansons",
        "long.reaches_max",
        4,
        "625bd5028f",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known(
        "hansons",
        "rest.streak",
        2,
        "a80d9e5dd0",
        "#785: a run of days with endurance training holds only key, long or test sessions, named",
    ),
    Known("hansons", "session.limits", 1, "bb17f34f33", "F12 day preference not kept"),
    Known(
        "hansons",
        "strength.dose",
        1,
        "bb17f34f33",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
    ),
    Known("hansons", "week.complete", 5, "8a3787ed0a", "F3 pattern sessions dropped"),
    Known(
        "hansons",
        "week.hours_cap",
        1,
        "38a089a220",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "lydiard", "input.named", 3, "eb6a5e2ce9", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "lydiard", "intensity.split", 16, "5ed30a463e", "F11 top intensity outside the tolerance"
    ),
    Known(
        "lydiard",
        "long.race_practice",
        3,
        "8db4b90a9e",
        "#740: no race-pace long session among the long sessions of build and peak",
    ),
    Known(
        "lydiard",
        "long.reaches_distance",
        1,
        "7714d86921",
        "F6 long sessions short of the KB target",
    ),
    Known("lydiard", "prefs.honoured", 3, "9e34e5c473", "F12 day/time preference not kept"),
    Known(
        "lydiard",
        "session.limits",
        1,
        "7714d86921",
        "#734: a session below its minimum in a week where a race's own time came off (named)",
    ),
    Known(
        "lydiard",
        "strength.dose",
        1,
        "822cb58bf1",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
    ),
    Known(
        "lydiard",
        "test.retest_due",
        1,
        "c4250da50a",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("lydiard", "week.complete", 15, "0d55cb7149", "F3 pattern sessions dropped"),
    Known("lydiard", "week.hours", 1, "822cb58bf1", "F3 week hours off the target"),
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
        1,
        "822cb58bf1",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known(
        "lydiard",
        "workout.variety",
        1,
        "7714d86921",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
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
        "test.before_long",
        5,
        "aa6f51ebce",
        "no better day for the test: the rest is hard, taken or the week's only light day",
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
        5,
        "2378e0fd9d",
        "#761: fewer key sessions fit once a hard day holds one hard session",
    ),
    Known(
        "maf",
        "week.hours_cap",
        1,
        "a23ecc40a5",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "maf",
        "workout.variety",
        3,
        "c186a04bf2",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
    Known(
        "norwegian", "input.named", 3, "ec44ea04e4", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "norwegian", "intensity.split", 1, "10d6440940", "F11 top intensity outside the tolerance"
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
        "strength.dose",
        1,
        "30bb4b1b10",
        "#969: the method now gets strength sessions; low hours leave out some, named",
    ),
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
    Known("norwegian", "week.complete", 16, "d4263e8930", "F3 pattern sessions dropped"),
    Known(
        "norwegian",
        "week.hours_cap",
        1,
        "994520e86a",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known(
        "pfitzinger", "input.named", 3, "bd77eb4a2a", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pfitzinger", "intensity.split", 10, "220fad9797", "F11 top intensity outside the tolerance"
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
    Known("pfitzinger", "session.limits", 1, "9bc3aa1946", "F12 day preference not kept"),
    Known(
        "pfitzinger",
        "strength.dose",
        1,
        "0278f19cf3",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
    ),
    Known(
        "pfitzinger",
        "test.before_long",
        1,
        "8a1261fec1",
        "the week has no other day for the test: the rest is hard, taken or a rest day (named)",
    ),
    Known(
        "pfitzinger",
        "test.retest_due",
        2,
        "fb210db747",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("pfitzinger", "week.complete", 4, "b4c5925ae7", "F3 pattern sessions dropped"),
    Known("pfitzinger", "week.hours", 2, "fb210db747", "F3 week hours off the target"),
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
        2,
        "fb210db747",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known(
        "pfitzinger", "workout.progression", 1, "9bc3aa1946", "F13 no progression over the phase"
    ),
    Known(
        "pfitzinger",
        "workout.variety",
        2,
        "62a48030e6",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
    Known(
        "polarised", "input.named", 3, "6427e06dea", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "polarised", "intensity.split", 12, "896d1e77c5", "F11 top intensity outside the tolerance"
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
        2,
        "7132552515",
        "F6 long session short of the KB's reach share (#732)",
    ),
    Known("polarised", "prefs.honoured", 2, "3e38434049", "F12 day/time preference not kept"),
    Known("polarised", "session.limits", 1, "8f5c43ec1f", "F12 day preference not kept"),
    Known(
        "polarised",
        "strength.dose",
        2,
        "ebcc6100ac",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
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
    Known("polarised", "week.complete", 9, "f9a7f7cada", "F3 pattern sessions dropped"),
    Known("polarised", "workout.progression", 3, "1b2ea9062d", "F13 no progression over the phase"),
    Known(
        "pyramidal", "input.named", 3, "65c906d94c", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pyramidal", "intensity.split", 20, "a6729fcf23", "F11 top intensity outside the tolerance"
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
        "strength.dose",
        1,
        "c1a328fcf1",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
    ),
    Known(
        "pyramidal",
        "test.retest_due",
        1,
        "c1a328fcf1",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("pyramidal", "week.complete", 8, "9b09240d49", "F3 pattern sessions dropped"),
    Known(
        "pyramidal",
        "week.hours_cap",
        1,
        "c1a328fcf1",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known("pyramidal", "workout.progression", 2, "506bb8d1a8", "F13 no progression over the phase"),
    Known(
        "pyramidal",
        "workout.variety",
        3,
        "055f9b4d65",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
    Known(
        "reverse", "input.named", 3, "1ccdee082d", "F2 hours/taper outside the method, not named"
    ),
    Known("reverse", "intensity.split", 9, "43b3b4fa5f", "F11 top intensity outside the tolerance"),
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
    Known(
        "reverse",
        "session.limits",
        1,
        "8dc7137a72",
        "#969: new case after the season layout changes (named)",
    ),
    Known(
        "reverse",
        "strength.dose",
        3,
        "996a10c4cd",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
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
        "test.before_long",
        4,
        "43be17fdc4",
        "the week has no other day for the test: the rest is hard, taken or a rest day (named)",
    ),
    Known(
        "reverse",
        "test.retest_due",
        2,
        "ce67f5554a",
        "#735: a retest the builder had no room for (hours, hard days, a race), named",
    ),
    Known("reverse", "week.complete", 9, "d680abc3b0", "F3 pattern sessions dropped"),
    Known("reverse", "week.hours", 1, "e602fff941", "F3 week hours off the target"),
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
        1,
        "e602fff941",
        "P04 counted minutes off the target without a reason (#679)",
    ),
    Known(
        "reverse",
        "workout.variety",
        4,
        "43be17fdc4",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
    Known(
        "stayfit",
        "brick.grows",
        3,
        "567d10fb63",
        "#829: no valid pair where the long ride cannot reach it in the KB's step; named",
    ),
    Known(
        "stayfit", "input.named", 3, "d429e35745", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "stayfit", "intensity.split", 11, "1fe8bef720", "F11 top intensity outside the tolerance"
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
    Known("stayfit", "prefs.honoured", 1, "2ec3aae4a5", "F12 day/time preference not kept"),
    Known(
        "stayfit",
        "strength.dose",
        3,
        "9c71815bcd",
        "F37 strength dropped: the week holds no more, even at the maximum (named, #810)",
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
    Known(
        "stayfit",
        "week.hours_cap",
        5,
        "69e419baad",
        "#731: above the maximum, named in the revision (hours_cap flag)",
    ),
    Known("stayfit", "workout.progression", 1, "46b6deb2f7", "F13 no progression over the phase"),
    Known(
        "stayfit",
        "workout.variety",
        8,
        "5f831a5855",
        "#789 swim sets at their smallest count, long runs at their limit",
    ),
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


def test_a_key_swim_keeps_its_set_when_only_the_rounding_of_the_week_changes(audit) -> None:
    """Two peak weeks of the same hours, of which the brick of the second is one minute longer:
    the swim went from 11 to 9 times 100 metres."""
    case = next(c for c in FAST if c.id == "polarised:triathlon-custom:cb121c0a")
    season, refused, error = plan_audit.build(audit, case)
    assert season is not None, refused or error
    weeks = [w for w in season["weeks"] if w["kind"] == "load" and w["phase"] == "peak"]
    sets = [s["params"] for w in weeks for s in w["sessions"] if s["template"] == "swim_css"]
    assert len(sets) == 2 and len({w["hours"] for w in weeks}) == 1
    assert sets[0] == sets[1]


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


def test_a_template_plan_may_only_wait_for_a_key_session_it_lost() -> None:
    """``revise.local`` on a plan from a template: days away that take a key session make the
    next key sessions wait, on the same days. Nothing else after that week may change."""

    def state(day: int, role: str, name: str, **more) -> dict:
        stamp = {"template": {"measured": {"role": role}}}
        date_ = f"2027-02-{day:02d}"
        return {"date": date_, "sport": "Run", "name": name, "workout": stamp} | {
            "status": "planned",
            **more,
        }

    def waited(*pairs) -> bool:
        rows = [{"before": a, "after": b} for a, b in pairs]
        return plan_invariants._waited({"changes": {"sessions": rows}}, date(2027, 2, 1))

    lost = (state(2, "key", "Tempo"), state(2, "key", "Tempo", status="skipped"))
    later = (state(9, "key", "Tempo 3x"), state(9, "key", "Tempo 2x"))
    assert waited(lost, later)
    assert waited(lost, later, (state(11, "easy", "Easy 25"), state(11, "easy", "Easy 30")))
    easy = (state(2, "easy", "Easy"), state(2, "easy", "Easy", status="skipped"))
    assert not waited(easy, later)  # no key session was lost
    assert not waited(lost, (state(9, "key", "Tempo"), state(10, "key", "Tempo")))  # moved
    assert not waited(lost, (None, state(9, "key", "Tempo")))  # one more
    assert not waited(lost, (state(9, "easy", "Easy"), None))  # one less


def test_a_marathon_template_with_a_holiday_says_when_it_is_tight(audit, monkeypatch) -> None:
    """#1237: the audit has each outcome, and sees a plan under its line that does not say so."""
    from vibesynergy.query import template_season

    monkeypatch.setenv(template_season.ENV, "1")
    monkeypatch.setenv(plan_audit.TEMPLATES, "1")
    cases = [c for c in plan_audit.holiday_cases() if c.method == "pyramidal"]
    assert {c.id for c in cases} <= {c.id for c in plan_audit.full(DEFS, sample=0)}
    found = {c.id: plan_audit.build(audit, c) for c in cases}
    assert not [error for _, _, error in found.values() if error]
    seasons = [season for season, _, _ in found.values()]
    tight = [s for s in seasons if s and s["outlook"].get("because") == "holiday"]
    assert tight and None in seasons and len(tight) < len([s for s in seasons if s])
    outcomes = plan_audit.run(audit, cases, revisions=False)
    assert not [f for o in outcomes for f in o.failures if f.invariant == "goal.tight_named"]
    context = plan_invariants.Context.load(audit.engine)
    case = next(c for c in cases if found[c.id][0] is tight[0])
    for wrong in (
        {k: v for k, v in tight[0]["outlook"].items() if k != "because"},
        {**tight[0]["outlook"], "state": "on_course"},
    ):
        season = {**tight[0], "outlook": wrong}
        failures = plan_invariants.check(context, case, season, None)
        assert "goal.tight_named" in {f.invariant for f in failures}


def test_the_matrix_is_reproducible_and_covers_every_declared_option() -> None:
    """The fast set is the same on every run; every method has each sport and distance it
    declares, its edge cases, and every pair of option levels appears in some case."""
    assert [c.id for c in plan_audit.fast(DEFS)] == [c.id for c in FAST]
    assert len({c.id for c in FAST}) == len(FAST)
    for method in METHODS:
        mine = {(c.sport, c.distance) for c in FAST if c.method == method and not c.expect}
        assert set(plan_audit.declared(DEFS[method], DEFS)) <= mine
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
    # The case's limit is the same one in both builds, so the season is too.
    assert not [f for f in outcome.failures if f.invariant == "season.deterministic"]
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


def test_a_block_that_does_not_fit_is_named_at_its_real_length() -> None:
    from vibesynergy.query import plan_lint, workout_library

    out = workout_library.render("run_mp", minutes=45, block_minutes=40)
    assert out["params"]["minutes"] == plan_lint.name_minutes(out["name"]) == out["seconds"] / 60


def test_a_time_trial_name_states_the_effort_and_a_swim_name_its_metres() -> None:
    from types import SimpleNamespace

    from vibesynergy.query import plan_invariants, plan_lint

    assert plan_lint.name_minutes("Tijdrit 20'") is None
    assert plan_lint.name_minutes("Tijdrit-tempo 60'") == 60
    steps = [{"kind": "warmup", "distance_m": 300}, {"kind": "work", "distance_m": 1800}]
    for name, found in (("Zwemmen doorlopend 1800 m", 0), ("Zwemmen 2000 m", 1)):
        out = plan_invariants._name_metres(SimpleNamespace(id="x"), {"name": name}, steps, "")
        assert len(out) == found if out else not found
