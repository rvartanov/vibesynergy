"""#382 step one: the plan invariants on any plan, as findings that inform.

Stored plans are built from made-up seasons of the audit matrix (``plan_audit.fast``, on the
seed knowledge base of ``test_plan_audit``) and applied as one plan revision; the adapter
reads them back. Hand-written sessions, settings and dates are made up too. Nothing here
blocks: the tests check what is found, where, in which words, and what was not checked."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from test_plan_audit import FAST, SYNTHETIC

from vibesynergy import i18n
from vibesynergy.query import (
    plan_audit,
    plan_builder,
    plan_checks,
    plan_invariants,
    plan_model,
    plan_revision,
    plan_week_hours,
)


def _pick(method: str | None = None, **levels: str) -> plan_audit.Case:
    """The first fast case of the method (any when None) with these option levels."""
    for case in FAST:
        if case.expect or (method and case.method != method):
            continue
        found = dict(case.levels)
        if all(found.get(k) == v for k, v in levels.items()):
            return case
    raise LookupError((method, levels))


CASES = {
    "polarised": _pick("polarised"),
    "triathlon": _pick("8020", spot="last"),
    "races": _pick(races="both"),
    "fixed_prefs": _pick(fixed="hard", prefs="shape"),
    "rest": _pick(rest="one", fixed="none"),
}
# Methods whose stored weeks lack what some checks need: block has its own week kinds,
# daniels several phases on one stored phase.
PARTIAL = {"block": _pick("block"), "daniels": _pick("daniels")}


@pytest.fixture(scope="module")
def kb(tmp_path_factory) -> Iterator[Any]:
    with plan_audit.fresh_install(tmp_path_factory.mktemp("checks"), missing=SYNTHETIC) as rt:
        yield rt


@contextmanager
def applied(rt: Any, case: plan_audit.Case) -> Iterator[tuple[Any, dict[str, Any]]]:
    """The case's season stored as a plan (one revision) in a copy of the scratch database,
    with its races in the calendar; yields the copy and the builder's draft."""
    season, refused, error = plan_audit.build(rt, case)
    assert season is not None, refused or error
    with plan_audit.copy_of(rt) as other:
        plan_model.create_plan(
            other.engine,
            name="Season",
            start=case.start,
            end=case.race_date,
            reason="made-up season",
            author="athlete",
        )
        with plan_audit.with_races(other.engine, case), plan_builder.pending(case.settings()):
            plan_builder.apply(
                other.engine,
                other.settings.data_dir,
                plan_audit.TODAY,
                reason="build",
                author="athlete",
                horizon_end=case.race_date + timedelta(days=7),
                judge=False,
            )
            yield other, season


def _read(rt: Any, case: plan_audit.Case) -> plan_checks.StoredPlan:
    return plan_checks.stored(rt.engine, rt.settings.data_dir, chosen=case.settings())


# --- the adapter ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(CASES))
def test_a_stored_plan_reads_back_as_the_draft_it_was_built_from(kb, name: str) -> None:
    """Weeks and sessions come back as the builder drafted them; what the adapter derives
    (the method's phase, a session's role and load) equals the draft wherever it derives
    it. A session the builder eased keeps its easier template only, so its role is not
    compared."""
    case = CASES[name]
    with applied(kb, case) as (rt, season):
        found = _read(rt, case)
    assert not found.missing, found.missing
    drafted = {w["start"]: w for w in season["weeks"]}
    assert [w["start"] for w in found.season["weeks"]] == sorted(drafted)
    derived = 0
    for week in found.season["weeks"]:
        draft = drafted[week["start"]]
        assert (week["kind"], week["phase"]) == (draft["kind"], draft["phase"])
        assert week["method_phase"] == draft["method_phase"]
        assert abs(week["hours"] - draft["hours"]) < 0.02
        by_key = {(s["date"], s["name"]): s for s in draft["sessions"]}
        assert sorted(by_key) == sorted((s["date"], s["name"]) for s in week["sessions"])
        for s in week["sessions"]:
            d = by_key[(s["date"], s["name"])]
            assert bool(s.get("fixed")) == bool(d.get("fixed"))
            if d.get("fixed") or d.get("eased_for"):
                continue
            assert s["template"] == d["template"]
            assert s["load"] == d["load"]
            if s.get("role") and d.get("role"):
                assert s["role"] == d["role"], (s["date"], s["name"])
                derived += 1
    assert derived  # the roles were read, not left out


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_findings_equal_the_audit_on_the_same_draft(kb, name: str) -> None:
    """Where both can run, the stored plan's findings are the audit's on the draft it was
    built from: the same invariants. A stored plan never finds more than the draft; it finds
    less only where a role it could not read is named under not_checked."""
    case = CASES[name]
    with applied(kb, case) as (rt, season):
        ctx = plan_invariants.Context.load(rt.engine)
        audit = {f.invariant for f in plan_invariants.check(ctx, case, season, None)}
        found = plan_checks.plan_findings(_read(rt, case), ctx)
    checked = set(found["checked"])
    stored = {f["id"] for f in found["findings"]}
    expected = audit & checked
    assert stored <= expected, sorted(stored - expected)
    unread = {
        i for item in found["not_checked"] if item.get("missing") == ["role"] for i in item["ids"]
    }
    assert expected - stored <= unread, sorted(expected - stored - unread)


def _by_races() -> dict[str, plan_audit.Case]:
    """For every level of the races option and every method that has one, the first fast
    case: races in the season's sport, in another sport, both, and none (#408)."""
    out: dict[str, plan_audit.Case] = {}
    for case in FAST:
        if case.expect:
            continue
        level = dict(case.levels).get("races")
        out.setdefault(f"{case.method}-{level}", case)
    return out


MATRIX = _by_races()


@pytest.mark.parametrize("name", sorted(MATRIX))
def test_a_saved_plan_and_its_draft_agree_on_what_they_find(kb, name: str) -> None:
    """The session-limits check on a saved plan finds no more than on its draft, finding by
    finding (#408): a B race in another sport adds a race block's sessions, which the saved
    plan reads as the draft does."""
    case = MATRIX[name]
    with applied(kb, case) as (rt, season):
        ctx = plan_invariants.Context.load(rt.engine)
        audit = plan_invariants.check(ctx, case, season, None)
        found = plan_checks.plan_findings(_read(rt, case), ctx)
    # The session limits, finding by finding: the same sessions, the same lengths and limits.
    drafted = {f.seen.removesuffix(" (named)") for f in audit if f.invariant == "session.limits"}
    stored = {f["seen"] for f in found["findings"] if f["id"] == "session.limits"}
    assert stored <= drafted, sorted(stored - drafted)


def test_a_race_block_session_keeps_its_mark_in_the_saved_plan(kb) -> None:
    """A B race in another sport: its block's sessions are stored with the block they belong
    to and get no pattern role, as in the draft, even where their template is an easy one."""
    case = next(c for c in MATRIX.values() if dict(c.levels).get("races") == "b_other")
    with applied(kb, case) as (rt, season):
        found = _read(rt, case)
    drafted = {s["date"] for w in season["weeks"] for s in w["sessions"] if s.get("block")}
    stored = {s["date"] for w in found.season["weeks"] for s in w["sessions"] if s.get("block")}
    assert drafted
    assert stored == drafted
    assert all(
        s.get("role") is None
        for w in found.season["weeks"]
        for s in w["sessions"]
        if s.get("block")
    )


def test_every_invariant_is_checked_or_named_with_why(kb) -> None:
    """Every invariant: each runs on a stored plan or is named as not for one, with why."""
    assert set(plan_checks.NEEDS) | set(plan_checks.NOT_FOR_STORED) == set(
        plan_invariants.INVARIANTS
    )
    assert not set(plan_checks.NEEDS) & set(plan_checks.NOT_FOR_STORED)
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.plan_findings(_read(rt, case))
    named = {i for item in found["not_checked"] for i in item["ids"]}
    assert set(found["checked"]) | named == set(plan_invariants.INVARIANTS)
    assert set(found["checked"]) == set(plan_checks.NEEDS)
    for item in found["not_checked"]:
        assert item["why"]["en"] and item["why"]["nl"] and item["why"]["nl"] != item["why"]["en"]


# --- what is not checked ----------------------------------------------------------------------


@pytest.mark.parametrize(("name", "lacking"), [("block", "week_kind"), ("daniels", "method_phase")])
def test_a_check_without_what_it_needs_is_named_not_guessed(kb, name: str, lacking: str) -> None:
    case = PARTIAL[name]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.plan_findings(_read(rt, case))
    assert "hard.per_week" not in found["checked"]
    assert "hard.per_week" not in {f["id"] for f in found["findings"]}
    item = next(i for i in found["not_checked"] if i["ids"] == ["hard.per_week"])
    assert lacking in item["missing"]
    # The checks that need neither still run.
    assert {"days.rest", "race.day_free", "workout.parses"} <= set(found["checked"])


def test_without_builder_settings_only_the_checks_that_need_none_run(kb) -> None:
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.plan_findings(
            plan_checks.stored(rt.engine, rt.settings.data_dir, chosen={})
        )
    missing = {i: item.get("missing") for item in found["not_checked"] for i in item["ids"]}
    assert missing["days.rest"] == ["settings"] and missing["hard.per_week"] == ["method"]
    assert missing["week.hours_cap"] == ["hours"]
    assert {"workout.parses", "workout.watch", "race.day_free", "week.hours"} <= set(
        found["checked"]
    )


# --- a hand-written session -------------------------------------------------------------------

OWN_RUN = "Own pace, by feel.\n\nMain set\n- 40m Z2 HR"


def test_a_hand_written_session_on_a_rest_day_is_found_and_its_role_named(kb) -> None:
    """A session written by hand (no template) on one of the athlete's rest days: the rest
    day is found, at that session, in both languages; its role and load are not guessed
    but named, with the session."""
    case = CASES["rest"]
    assert case.rest_days == (0,)
    with applied(kb, case) as (rt, _season):
        monday = case.start + timedelta(weeks=2)
        written = plan_model.set_session(
            rt.engine,
            session_id=None,
            day=monday,
            name="Own run 40'",
            sport="Run",
            description=OWN_RUN,
            reason="made-up hand edit",
            author="athlete",
            slot="own",
        )
        found = plan_checks.plan_findings(_read(rt, case))
    rest = [f for f in found["findings"] if f["id"] == "days.rest"]
    assert len(rest) == 1
    finding = rest[0]
    assert finding["where"]["session_id"] == written["session_id"]
    assert finding["where"]["date"] == monday.isoformat() and finding["where"]["week"] == 3
    assert finding["severity"] == plan_checks.LIKELY
    assert finding["found"]["en"].startswith('"Own run 40\'" is planned on Monday')
    assert "rest days in the athlete's settings" in finding["found"]["en"]
    assert "rustdagen" in finding["found"]["nl"] and "maandag" in finding["found"]["nl"]
    assert finding["rests_on"] == {
        "setting": "training_days",
        "value": case.settings()["training_days"],
        "source": "athlete",
    }
    unread = [i for i in found["not_checked"] if i.get("missing") in (["role"], ["load"])]
    assert {tuple(i["missing"]) for i in unread} == {("role",), ("load",)}
    for item in unread:
        assert written["session_id"] in {s["session_id"] for s in item["sessions"]}
        assert item["partly"] is True


def test_a_finding_reads_as_information_with_the_rule_it_rests_on(kb) -> None:
    """Severity is information only; the words state what was found and the method's rule,
    never an order; a finding of the method names its article and rule."""
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.plan_findings(_read(rt, case))
    assert found["findings"]
    assert "no finding blocks" in found["note"]
    commands = re.compile(r"\b(must|never|not allowed|forbidden|do not|don't)\b", re.I)
    for f in found["findings"]:
        assert f["severity"] in plan_checks.SEVERITIES
        for lang in ("en", "nl"):
            assert not f["found"][lang].startswith(("Found at", "Gevonden bij")), f
            assert "{" not in f["found"][lang]
        assert not commands.search(f["found"]["en"]), f["found"]["en"]
        assert f["found"]["nl"] != f["found"]["en"]
    split = next(f for f in found["findings"] if f["id"] == "intensity.split")
    assert split["rests_on"]["article"] == "method-polarised"
    assert split["rests_on"]["rule"] == "[intensity]"
    assert split["where"]["phase"] and split["where"]["weeks"]


def test_every_finding_text_has_a_dutch_one_with_the_same_placeholders() -> None:
    nl = i18n.dutch_catalogue()
    texts = [t for rows in plan_checks.TEXTS.values() for _p, t in rows]
    texts += [plan_checks.FALLBACK, "week {n} (from {date})", "a session"]
    texts += list(plan_checks.ROLE_LABEL.values()) + list(plan_checks.COUNT_LABEL.values())
    texts += list(plan_checks.NOT_FOR_STORED.values()) + list(plan_checks.NEED_TEXT.values())
    texts += list(plan_checks.SESSION_TEXT.values())
    texts += [plan_checks.ADDS_UP_NOTE, plan_checks.NO_HOURS_TEXT, plan_checks.NO_KIND_TEXT]
    texts += [plan_checks.CLOSED_TEXT, plan_checks.SPAN_TEXT, plan_checks.STATEMENT]
    placeholder = re.compile(r"\{(\w+)\}")
    for text in texts:
        assert text in nl, text
        assert set(placeholder.findall(nl[text])) == set(placeholder.findall(text)), text
    for invariant in plan_checks.TEXTS:
        assert invariant in plan_invariants.INVARIANTS


def test_the_weeks_range_keeps_only_findings_in_it(kb) -> None:
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        stored = _read(rt, case)
        found = plan_checks.plan_findings(stored, weeks=(3, 4))
    for f in found["findings"]:
        where = f["where"]
        if where.get("week"):
            assert 3 <= where["week"] <= 4
        elif where.get("weeks"):
            assert any(3 <= n <= 4 for n in where["weeks"])
    assert found["weeks"] == [3, 4]


# --- the tool and the writes ------------------------------------------------------------------

# A fixed Wednesday: tests never read the real date (a write on day + 1 or + 2 stays in its
# week).
FROZEN_NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
TODAY = FROZEN_NOW.date()


@pytest.fixture
def frozen(monkeypatch) -> None:
    """Today is ``TODAY`` wherever the plan tools read it."""
    from vibesynergy.core import timeutil
    from vibesynergy.mcp import server
    from vibesynergy.query import plan_proposals

    for module in (timeutil, server):
        monkeypatch.setattr(module, "today_in", lambda _zone=None: TODAY)
    for module in (timeutil, plan_proposals, plan_revision, plan_model):
        monkeypatch.setattr(module, "utc_now", lambda: FROZEN_NOW)


def _mcp(runtime: Any, client: str = "oa-own") -> Any:
    import anyio
    from mcp import Client

    from vibesynergy.mcp import roles
    from vibesynergy.mcp.identity import reset_connection, set_connection
    from vibesynergy.mcp.server import build_server

    roles.set_role(runtime.engine, client, roles.OWN)
    scopes = frozenset({"read", "coach.write", "plan.write"})

    def call(tool: str, **arguments: Any) -> dict[str, Any]:
        async def go():
            tokens = set_connection(client, scopes=scopes, label="Own app")
            try:
                async with Client(build_server(runtime)) as session:
                    return await session.call_tool(tool, arguments)
            finally:
                reset_connection(tokens)

        result = anyio.run(go)
        assert not result.is_error, result.content
        return result.structured_content["data"]

    return call


def _hand_plan(runtime: Any) -> tuple[str, date]:
    """A plan with no builder settings and one hand-written session whose name says more
    minutes than its steps take, three weeks on."""
    today = TODAY
    pid = plan_model.create_plan(
        runtime.engine,
        name="Own plan",
        start=today,
        end=today + timedelta(weeks=8),
        reason="made-up plan",
        author="athlete",
    )["plan_id"]
    day = today + timedelta(weeks=3)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name="Easy run 60'",
        sport="Run",
        description="Easy.\n\nMain set\n- 30m Z2 HR",
        reason="made-up",
        author="athlete",
    )
    return pid, day


def test_the_plan_check_tool_on_the_whole_plan_a_range_and_a_revision(runtime, frozen) -> None:
    call = _mcp(runtime)
    _pid, day = _hand_plan(runtime)
    found = call("vibesynergy_plan_check")
    adds = [f for f in found["findings"] if f["id"] == "workout.adds_up"]
    assert adds and adds[0]["where"]["date"] == day.isoformat()
    assert adds[0]["severity"] == plan_checks.WORTH
    assert "says 60 min; its steps take 30 min" in adds[0]["found"]["en"]
    missing = {i: item.get("missing") for item in found["not_checked"] for i in item["ids"]}
    assert missing["hard.per_week"] == ["method"] and missing["days.rest"] == ["settings"]
    week = adds[0]["where"]["week"]
    assert call("vibesynergy_plan_check", from_week=week + 1)["findings"] == []
    assert call("vibesynergy_plan_check", from_week=week, to_week=week)["findings"]
    # A revision: only the weeks it touched.
    other = day + timedelta(weeks=2)
    revision = plan_revision.apply(
        runtime.engine,
        reason="made-up revision",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=TODAY + timedelta(days=8),
        weeks=[],
        targets=[],
        sessions=[
            {
                "date": other,
                "name": "Long run 90'",
                "sport": "Run",
                "description": "Steady.\n\nMain set\n- 45m Z2 HR",
                "slot": "run",
            }
        ],
    )["revision"]
    by_revision = call("vibesynergy_plan_check", revision_id=revision)
    assert by_revision["revision"] == {"id": revision, "status": "applied"}
    assert [f["where"]["date"] for f in by_revision["findings"]] == [other.isoformat()]


def test_a_plan_write_returns_the_findings_of_its_week_and_refuses_nothing(runtime, frozen) -> None:
    call = _mcp(runtime)
    _pid, day = _hand_plan(runtime)
    other = day + timedelta(days=1)
    written = call(
        "vibesynergy_plan_session_set",
        reason="made-up change",
        date=other.isoformat(),
        name="Tempo 50'",
        sport="Run",
        description="Steady.\n\nMain set\n- 20m Z3 HR",
    )
    assert written.get("session_id")  # written, with findings beside it
    findings = written["findings"]
    assert "no finding blocks" in findings["note"]
    dates = {f["where"].get("date") for f in findings["findings"]}
    assert {day.isoformat(), other.isoformat()} <= dates
    assert "hard.per_week" in findings["not_checked"]
    week = call("vibesynergy_plan_week_set", reason="made-up", week=4, note="A made-up week.")
    assert "findings" in week["findings"]
    moved = call(
        "vibesynergy_plan_session_move",
        reason="made-up",
        session_id=written["session_id"],
        date=(other + timedelta(days=1)).isoformat(),
    )
    assert any(
        f["where"].get("date") == (other + timedelta(days=1)).isoformat()
        for f in moved["findings"]["findings"]
    )


def test_the_tune_of_a_replan_run_returns_its_findings(runtime, frozen) -> None:
    from vibesynergy.coach_runner import contract

    call = _mcp(runtime)
    _pid, day = _hand_plan(runtime)
    token = contract.set_run({"task": "replan", "cause": {"kind": "replan"}})
    try:
        out = call(
            "vibesynergy_revision_tune",
            reason="made-up tune",
            sessions=[
                {
                    "date": (day + timedelta(days=2)).isoformat(),
                    "name": "Short run 45'",
                    "sport": "Run",
                    "description": "Easy.\n\nMain set\n- 25m Z2 HR",
                }
            ],
        )
    finally:
        contract.reset_run(token)
    assert out["revision"]
    names = {f["where"].get("name") for f in out["findings"]["findings"]}
    assert {"Short run 45'", "Easy run 60'"} <= names


def test_findings_never_stand_in_the_way_of_a_write(runtime, frozen, monkeypatch) -> None:
    call = _mcp(runtime)
    _pid, day = _hand_plan(runtime)

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("made-up failure")

    monkeypatch.setattr(plan_checks, "stored", broken)
    written = call(
        "vibesynergy_plan_session_set",
        reason="made-up change",
        date=(day + timedelta(days=1)).isoformat(),
        name="Easy run 30'",
        sport="Run",
        description="Easy.\n\nMain set\n- 30m Z2 HR",
    )
    assert written.get("session_id")
    assert written["findings"]["findings"] == []
    assert "did not run" in written["findings"]["error"]


def _session_on(runtime: Any, day: date) -> str:
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session

    with runtime.engine.connect() as conn:
        return conn.execute(
            select(plan_session.c.id).where(plan_session.c.date == day)
        ).scalar_one()


def test_a_tune_that_removes_a_session_checks_the_week_it_leaves(runtime, frozen) -> None:
    from vibesynergy.coach_runner import contract

    call = _mcp(runtime)
    _pid, day = _hand_plan(runtime)
    week = next(
        f["where"]["week"]
        for f in call("vibesynergy_plan_check")["findings"]
        if f["where"].get("date") == day.isoformat()
    )
    plan_model.set_session(  # the week keeps a session after the removal
        runtime.engine,
        session_id=None,
        day=day + timedelta(days=1),
        name="Easy run 30'",
        sport="Run",
        description="Easy.\n\nMain set\n- 30m Z2 HR",
        reason="made-up",
        author="athlete",
    )
    token = contract.set_run({"task": "replan", "cause": {"kind": "replan"}})
    try:
        out = call(
            "vibesynergy_revision_tune",
            reason="made-up tune",
            sessions=[{"session_id": _session_on(runtime, day), "remove": True}],
        )
    finally:
        contract.reset_run(token)
    assert out["findings"]["weeks"] == [week, week]
    assert all(f["where"].get("date") != day.isoformat() for f in out["findings"]["findings"])


def test_a_check_that_raises_is_named_in_not_checked(runtime, frozen, monkeypatch) -> None:
    call = _mcp(runtime)
    _pid, day = _hand_plan(runtime)

    def _broken(*_args: Any) -> list[Any]:
        raise RuntimeError("made-up failure")

    monkeypatch.setattr(plan_invariants, "SEASON_CHECKS", (_broken,))
    monkeypatch.setattr(plan_invariants, "workout_failures", _broken)
    found = call("vibesynergy_plan_check")
    errors = [item for item in found["not_checked"] if "error" in item]
    assert {tuple(item["ids"]) for item in errors} == {("broken",), ("workout",)}
    for item in errors:
        assert item["error"] == "RuntimeError"
        assert set(item["why"]) == {"en", "nl"} and item["why"]["en"] != item["why"]["nl"]
        assert "made-up failure" not in json.dumps(item)
    workout = next(item for item in errors if item["ids"] == ["workout"])
    assert workout["sessions"][0]["date"] == day.isoformat()
    assert found["findings"] == []


def test_a_proposed_race_priority_and_stale_notes() -> None:
    case = plan_checks.StoredCase(
        id="p", method=None, sport="run", distance="", hours=(0.0, 5.0), rhythm=None,
        taper=None, rest_days=(), fixed=(), chosen={}, season_races=(), start=TODAY,
        race_date=None,
    )  # fmt: skip
    week = {"start": "2026-12-07", "sessions": [{"id": "s1", "date": "2026-12-09"}]}
    race = {"title": "Made-up 10K", "date": date(2026, 12, 13), "priority": "B"}
    stored = plan_checks.StoredPlan(
        plan_id="p",
        season={"weeks": [week]},
        case=case,
        plan=None,
        races=[{**race, "proposed": True}, {**race, "title": "Set 5K", "proposed": False}],
    )
    (item,) = plan_checks._proposed(stored, {"race.day_free", "workout.adds_up"})
    assert item["ids"] == ["race.day_free"]
    assert [r["title"] for r in item["races"]] == ["Made-up 10K"]
    assert plan_checks._proposed(stored, {"workout.adds_up"}) == []
    notes = [
        {"kind": "limits", "weeks": ["2026-11-30", "2026-12-07"]},
        {"kind": "limits", "weeks": ["2026-11-30"]},
        {"kind": "preference", "date": "2026-12-10"},
        {"kind": "preference", "session_id": "gone"},
        {"kind": "method", "text": "made-up"},
    ]
    assert plan_checks._current(notes, [week]) == [
        {"kind": "limits", "weeks": ["2026-12-07"]},
        {"kind": "method", "text": "made-up"},
    ]


# --- a week's hours as separate fields (#679 P04) ------------------------------------------------


def test_weeks_carry_their_hours_fields_in_the_draft_the_view_and_the_diff(kb) -> None:
    case = CASES["triathlon"]
    with applied(kb, case) as (rt, season):
        keys = set(plan_week_hours.KEYS)
        assert all(set(w["hours_detail"]) == keys for w in season["weeks"])
        # The draft's fields are what the sessions give (the audit's own check).
        for w in season["weeks"]:
            counted = sum(s["minutes"] for s in w["sessions"] if plan_week_hours.counts(s))
            assert w["hours_detail"]["counted_min"] == counted
            if not w["sports"]:  # the hours of a week without targets count what counts (#789)
                assert abs(w["hours"] * 60 - counted) <= 0.6
        # The view derives the same fields from the stored plan.
        first = date.fromisoformat(season["weeks"][0]["start"])
        last = date.fromisoformat(season["weeks"][-1]["start"])
        found = plan_model.view(rt.engine, first, last, data_dir=rt.settings.data_dir)
        assert found["weeks"] and all(
            set(w["hours_detail"]) == keys for w in found["weeks"] if w["hours_detail"]
        )
        assert any(w["hours_detail"] for w in found["weeks"])
        assert plan_model.view(rt.engine, first, last)["weeks"][0]["hours_detail"] is None
        # The revision's diff carries them, before and after.
        revision = plan_revision.latest(rt.engine)[0]
        shown = [w for w in revision["weeks"] if w["hours_detail"]]
        assert shown and set(shown[0]["hours_detail"]["after"]) == keys
        assert shown[0]["hours_detail"]["before"] is None


# --- #740: two hard sessions a day, contradicting pacing, race practice, race distance --------


def _session(day: int, sport: str, load: str, role: str, steps: str = "") -> dict[str, Any]:
    return {
        "id": f"s{day}{sport}{load}",
        "date": date(2027, 3, 1 + day).isoformat(),
        "sport": sport,
        "load": load,
        "role": role,
        "name": f"{sport} {load}",
        "description": steps,
        "minutes": 60,
    }


def test_two_hard_sessions_on_one_day_are_found_whatever_their_sport() -> None:
    week = {
        "start": "2027-03-01",
        "kind": "load",
        "phase": "build",
        "races": [],
        "sessions": [
            _session(1, "swim", "hard", "key1"),
            _session(1, "run", "hard", "key2"),
            _session(2, "run", "hard", "key1"),
            _session(2, "strength", "hard", "strength"),
            _session(3, "ride", "easy", "easy"),
        ],
    }
    found = plan_invariants._one_hard(
        None, SimpleNamespace(id="made-up"), {"weeks": [week]}, None, None
    )
    assert [(f.invariant, f.where, f.seen) for f in found] == [
        ("day.one_hard", "2027-03-02", "2 hard sessions")
    ]


def test_an_easy_and_a_hard_session_at_one_target_range_are_found() -> None:
    def run(day: int, load: str, low: int, high: int) -> dict[str, Any]:
        s = _session(day, "run", load, "easy" if load == "easy" else "key1")
        s["description"] = f"- 30m {low}-{high}% LTHR"
        return s

    case = SimpleNamespace(id="made-up")
    steps = {
        "easy": {"kind": "work", "target": {"type": "pct_lthr", "low": 85, "high": 97}},
        "hard": {"kind": "work", "target": {"type": "pct_lthr", "low": 95, "high": 100}},
    }
    week = {"sessions": [run(0, "easy", 85, 97), run(2, "hard", 95, 100)]}
    original = plan_invariants._steps
    try:
        plan_invariants._steps = lambda s: SimpleNamespace(steps=[steps[s["load"]]])
        found = plan_invariants._pacing_consistent(None, case, {"weeks": [week]}, None, None)
        assert [f.invariant for f in found] == ["pacing.consistent"]
        steps["hard"]["target"].update(low=98, high=104)
        assert not plan_invariants._pacing_consistent(None, case, {"weeks": [week]}, None, None)
    finally:
        plan_invariants._steps = original


def test_a_long_run_season_without_the_race_pace_long_run_is_named() -> None:
    template = {
        "structure": "two_part",
        "steps": {"part_b": {"race_pace": ["marathon"]}},
        "phases": ["build", "peak"],
    }
    ctx = SimpleNamespace(workout=SimpleNamespace(templates={"run_mp": template}))
    case = SimpleNamespace(id="made-up", sport="run", distance="marathon")

    def week(template_id: str) -> dict[str, Any]:
        long = _session(5, "run", "moderate", "long")
        long["template"] = template_id
        return {"kind": "load", "phase": "build", "sessions": [long]}

    found = plan_invariants._race_practice(ctx, case, {"weeks": [week("run_long")]}, None, None)
    assert [(f.invariant, f.where) for f in found] == [("long.race_practice", "run long")]
    assert not plan_invariants._race_practice(ctx, case, {"weeks": [week("run_mp")]}, None, None)
    short = SimpleNamespace(id="made-up", sport="run", distance="10k")
    assert not plan_invariants._race_practice(ctx, short, {"weeks": [week("run_long")]}, None, None)


def test_the_race_distance_follows_the_kilometres_before_title_words() -> None:
    assert plan_builder.race_distance("triathlon", 226.0, "Half or nothing XXL") == "full"
    assert plan_builder.race_distance("triathlon", 113.0, "Ironman 70.3 Test") == "middle"
    assert plan_builder.race_distance("triathlon", None, "Half Test") == "middle"
    assert plan_builder.race_distance("triathlon", None, "Test Ironman") == "full"
    assert plan_builder.race_distance("triathlon", 51.5, "Test Olympic") == "olympic"
    # A distance the athlete chose counts, whatever the race is called.
    assert plan_builder.race_distance("triathlon", 51.5, "Half Test") == "olympic"
    assert plan_builder.race_distance("triathlon", 25.75, "Ironman 70.3 Test") == "sprint"


# --- what runs on a stored plan, and what the answer says about the rest (#808) -------------

STRENGTH = _pick("coggan", strength="method", races="none")  # strength in every load week


def test_the_rules_a_stored_plan_can_judge_run_on_it(kb) -> None:
    """The hours fields, the strength rules, the CSS set and the race-pace long run are no
    longer left out: they are checked, and nothing says they were skipped."""
    case = CASES["triathlon"]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.plan_findings(_read(rt, case))
    ran = {
        "week.hours_fields",
        "strength.dose",
        "strength.stop",
        "strength.after_key",
        "swim.css_set",
        "long.race_practice",
    }
    assert ran <= set(found["checked"])
    named = {i for item in found["not_checked"] if not item.get("partly") for i in item["ids"]}
    assert not ran & named


def test_a_stored_plan_finds_what_its_draft_finds_for_the_strength_dose(kb) -> None:
    """A strength session removed from a future load week is found as it would be in a draft."""
    case = STRENGTH
    with applied(kb, case) as (rt, _season):
        before = plan_checks.plan_findings(_read(rt, case))
        week = next(
            w
            for w in _read(rt, case).season["weeks"]
            if w["kind"] == "load" and any(s["sport"] == "strength" for s in w["sessions"])
        )
        victim = next(s for s in week["sessions"] if s["sport"] == "strength")
        from sqlalchemy import delete

        from vibesynergy.store.schema import plan_session

        with rt.engine.begin() as conn:
            conn.execute(delete(plan_session).where(plan_session.c.id == victim["id"]))
        after = plan_checks.plan_findings(_read(rt, case))
    dose = lambda f: {x["where"].get("monday") for x in f["findings"] if x["id"] == "strength.dose"}  # noqa: E731
    assert week["start"] in dose(after) - dose(before)


def test_a_week_with_a_done_session_is_not_judged_on_its_count(kb) -> None:
    """The stored plan keeps the planned sessions only: a week that holds a done one would
    look short, so it is named under not_checked, not reported as a finding."""
    case = STRENGTH
    with applied(kb, case) as (rt, _season):
        stored = _read(rt, case)
        week = next(
            w
            for w in stored.season["weeks"]
            if w["kind"] == "load" and any(s["sport"] == "strength" for s in w["sessions"])
        )
        victim = next(s for s in week["sessions"] if s["sport"] == "strength")
        from sqlalchemy import update

        from vibesynergy.store.schema import plan_session

        with rt.engine.begin() as conn:
            conn.execute(
                update(plan_session).where(plan_session.c.id == victim["id"]).values(status="done")
            )
        found = plan_checks.plan_findings(_read(rt, case))
    assert week["start"] not in {
        f["where"].get("monday") for f in found["findings"] if f["id"] == "strength.dose"
    }
    item = next(i for i in found["not_checked"] if "strength.dose" in i["ids"])
    assert item["partly"] and week["n"] in item["weeks"]
    assert item["why"]["nl"] != item["why"]["en"]


def test_the_answer_counts_the_rules_that_were_not_checked(kb) -> None:
    """Zero findings is never shown as approval: the answer says how many rules ran, ran in
    part, were not checked or do not apply, in both languages."""
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.plan_findings(
            plan_checks.stored(rt.engine, rt.settings.data_dir, chosen={})
        )
    cover = found["coverage"]
    assert cover["rules"] == len(plan_invariants.INVARIANTS)
    assert cover["not_checked"] > 0 and cover["not_applicable"] > 0
    assert cover["checked"] + cover["not_checked"] + cover["not_applicable"] == cover["rules"]
    for lang in ("en", "nl"):
        assert str(cover["not_checked"]) in cover["statement"][lang]
        assert "{" not in cover["statement"][lang]
    assert cover["statement"]["nl"] != cover["statement"]["en"]


# --- the hours of a stored week (#973) ------------------------------------------------------

RACE_RULES = {
    "races": {
        "B": {"week_hours_share": 0.8, "race_load_share": 1.0, "race_load_max_share": 0.8},
        "C": {"race_load_share": 1.0, "race_load_max_share": 0.5},
    },
    "race_length": {"minutes_per_km": {"run": 6.0}},
}


def test_hours_worked_back_from_a_race_week_stay_within_their_margin() -> None:
    def quarter(x: float) -> float:
        return round(x * 4) / 4

    for priority, cut in (("B", 0.8), ("C", 1.0)):
        for km in (None, 5, 10, 30, 100):
            race = {"sport": "run", "distance_m": km and km * 1000, "priority": priority}
            for quarters in range(8, 80):
                planned = quarters / 4
                total = quarter(planned * cut)
                own, _ = plan_builder.race_own_hours([race], RACE_RULES, total, set())
                kept = max(quarter(total - own), 0.0)
                back, slack, _ = plan_checks._before_races(kept, [race], RACE_RULES, cut)
                assert abs(back - planned) <= slack, (priority, km, planned, back, slack)


def test_two_b_race_weeks_give_no_false_recovery_warning() -> None:
    """A 6.5 h load week and its 4.25 h recovery week (share 0.65), each with a B race that
    keeps 80 %: stored as 5.25 h and 3.5 h."""
    race = {"sport": "run", "distance_m": None, "priority": "B"}

    def week(start: str, kind: str, hours: float) -> dict[str, Any]:
        planned, slack, _ = plan_checks._before_races(hours, [race], RACE_RULES, 0.8)
        return {"start": start, "kind": kind, "method_phase": "base", "hours": hours,
                "planned_hours": planned, "planned_slack": slack}  # fmt: skip

    plan = SimpleNamespace(
        rhythm_for=lambda chosen: "3:1", rhythm={"recovery_share": 0.65, "recovery_in": ["base"]}
    )
    case = SimpleNamespace(id="made-up", rhythm="3:1")

    def found(recovery: float) -> list[Any]:
        weeks = [week("2027-01-04", "load", 5.25), week("2027-01-11", "recovery", recovery)]
        return plan_invariants._recovery(None, case, {"weeks": weeks}, plan, None)

    assert found(3.5) == []
    assert [f.invariant for f in found(5.25)] == ["season.recovery"]  # no recovery at all


def test_a_race_week_that_kept_all_its_hours_is_found_in_a_stored_plan(kb) -> None:
    from sqlalchemy import update

    from vibesynergy.store.schema import plan_week

    case = CASES["races"]
    with applied(kb, case) as (rt, _season):
        plan = _read(rt, case)
        week = next(
            w for w in plan.season["weeks"] if w["race_hours"] > 0 and sum(w["sports"].values())
        )
        before = plan_checks.plan_findings(plan)
        assert "week.race_load" not in {f["id"] for f in before["findings"]}
        partly = [n for n in before["not_checked"] if n["ids"] == ["week.race_load"]]
        assert partly and week["n"] in partly[0]["weeks"]
        with rt.engine.begin() as conn:  # the week holds the athlete's maximum next to the race
            conn.execute(
                update(plan_week)
                .where(plan_week.c.n == week["n"])
                .values(hours={"run": case.hours[1]})
            )
        after = plan_checks.plan_findings(_read(rt, case))
    found = [f["where"]["week"] for f in after["findings"] if f["id"] == "week.race_load"]
    assert found == [week["n"]]


def test_a_race_in_an_ordinary_last_week_counts_in_its_hours(kb) -> None:
    """Only a race week is the race's own; a plan without a race can end on any week."""
    from sqlalchemy import update

    from vibesynergy.store.schema import plan_week

    case = replace(
        CASES["races"], races=(plan_audit.Race("Late run", "run", 10.0, "C", CASES["races"].weeks),)
    )
    chosen = {**case.settings(), "goal": {"none": True}}
    with applied(kb, case) as (rt, _season):
        plan_id = plan_model.current_plan_id(rt.engine)

        def last_week() -> dict[str, Any]:
            read = plan_checks.stored(
                rt.engine, rt.settings.data_dir, plan_id=plan_id, chosen=chosen
            )
            return read.season["weeks"][-1]

        assert last_week()["kind"] == "race" and last_week()["races"]
        assert last_week()["race_load"] == []
        with rt.engine.begin() as conn:
            n = last_week()["n"]
            conn.execute(update(plan_week).where(plan_week.c.n == n).values(kind="load"))
        assert [r["priority"] for r in last_week()["race_load"]] == ["C"]


def test_a_stored_week_without_hours_has_no_target_in_its_hours_fields(kb) -> None:
    from sqlalchemy import update

    from vibesynergy.store.schema import plan_week

    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        with rt.engine.begin() as conn:
            conn.execute(update(plan_week).where(plan_week.c.n == 2).values(hours=None))
        plan = _read(rt, case)
        findings = plan_checks.plan_findings(plan)["findings"]
    week = next(w for w in plan.season["weeks"] if w["n"] == 2)
    assert week["hours"] > 0  # what its sessions add up to, for the other checks
    assert week["hours_detail"]["target_min"] is None and week["hours_detail"]["reason"] is None
    assert week["hours_detail"]["counted_min"] > 0
    other = next(w for w in plan.season["weeks"] if w["n"] == 3)
    assert other["hours_detail"]["target_min"] == round(other["hours"] * 60, 1)
    assert not [f for f in findings if f["id"].startswith("week.hours") and f["where"]["week"] == 2]
