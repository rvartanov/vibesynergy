"""#609: the planned sessions that are key workouts, read once from the plan's method and
given to every screen as ``key``. Made-up seasons of the audit matrix (as ``test_plan_checks``)."""

from __future__ import annotations

from datetime import timedelta

from test_plan_checks import CASES, applied, kb  # noqa: F401  (the fixture)

from vibesynergy.query import calendar_items, key_sessions, plan_checks, plan_preferences, schedule


def test_key_sessions_are_the_ones_whose_role_is_key(kb) -> None:  # noqa: F811
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.stored(rt.engine, rt.settings.data_dir, chosen=case.settings())
        wanted = {
            str(s["id"])
            for w in found.season["weeks"]
            for s in w["sessions"]
            if plan_preferences.is_key(s)
        }
        assert wanted  # a plan of the method has key sessions
        # The same ids through the shared reader, for the stored settings of the install.
        from vibesynergy.query import plan_builder

        with plan_builder.pending(case.settings()):
            got = key_sessions.ids(rt.engine, rt.settings.data_dir)
        assert got == wanted
        rows = [{"session_id": next(iter(wanted))}, {"session_id": "x"}, {"title": "no id"}]
        with plan_builder.pending(case.settings()):
            key_sessions.mark(rt.engine, rt.settings.data_dir, rows)
        assert [r.get("key") for r in rows] == [True, False, None]


def test_calendar_items_and_schedule_carry_key(kb) -> None:  # noqa: F811
    from vibesynergy.query import plan_builder

    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        first = case.start
        last = first + timedelta(days=27)
        with plan_builder.pending(case.settings()):
            items = calendar_items.items(rt.engine, first, last, first, rt.settings.data_dir)
            days = schedule.calendar(rt.engine, first, last, first, None, rt.settings.data_dir)
            plain = calendar_items.items(rt.engine, first, last, first)
        marked = [i for i in items if i["workout"] and i["workout"].get("key")]
        assert marked
        assert any(p["key"] for d in days["days"] for p in d["planned"])
        assert not any(i["workout"] and i["workout"].get("key") for i in plain)
