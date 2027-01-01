"""#609: the planned sessions that are key workouts, read once from the plan's method and
given to every screen as ``key``. Made-up seasons of the audit matrix (as ``test_plan_checks``)."""

from __future__ import annotations

from datetime import timedelta

from test_plan_checks import CASES, applied, kb  # noqa: F401  (the fixture)

from vibesynergy.query import calendar_items, key_sessions, plan_checks, plan_preferences, schedule


def test_key_sessions_are_the_ones_whose_role_is_key_and_the_tests(kb) -> None:  # noqa: F811
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        found = plan_checks.stored(rt.engine, rt.settings.data_dir, chosen=case.settings())
        planned = [s for w in found.season["weeks"] for s in w["sessions"]]
        hard = {str(s["id"]) for s in planned if plan_preferences.is_key(s)}
        tests = {str(s["id"]) for s in planned if s.get("role") == "test"}
        assert hard and tests - hard  # a plan of the method has both
        wanted = hard | tests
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


def test_a_new_plan_version_reads_the_key_sessions_again(kb, monkeypatch) -> None:  # noqa: F811
    """A change to the plan is a new plan version: the remembered answer is not reused."""
    from sqlalchemy import update

    from vibesynergy.query import plan_builder
    from vibesynergy.store.schema import plan

    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season):
        calls: list[str] = []
        real = plan_checks.stored

        def counted(*args, **kwargs):
            calls.append("read")
            return real(*args, **kwargs)

        monkeypatch.setattr(plan_checks, "stored", counted)
        with plan_builder.pending(case.settings()):
            first = key_sessions.ids(rt.engine, rt.settings.data_dir)
            assert key_sessions.ids(rt.engine, rt.settings.data_dir) == first
            assert len(calls) == 1  # the same plan state is read once
            with rt.engine.begin() as conn:
                conn.execute(update(plan).values(current_version=plan.c.current_version + 1))
            assert key_sessions.ids(rt.engine, rt.settings.data_dir) == first
        assert len(calls) == 2


def test_a_session_without_its_stamp_is_recognised_and_stops_nothing(kb) -> None:  # noqa: F811
    """A session without a template stamp is recognised by its text: it reads as before, and
    the key sessions and the plan checks still see the whole plan."""
    from sqlalchemy import select, update

    from vibesynergy.query import plan_builder, strength_fill, workout_method, workout_rerender
    from vibesynergy.store.schema import plan_session

    case = CASES["polarised"]
    with applied(kb, case) as (rt, _season), plan_builder.pending(case.settings()):
        engine, data_dir = rt.engine, rt.settings.data_dir

        def read() -> dict[str, dict]:
            found = plan_checks.stored(engine, data_dir)
            return {str(s["id"]): s for w in found.season["weeks"] for s in w["sessions"]}

        before, keys = read(), key_sessions.ids(engine, data_dir)
        methods = [workout_method.load(engine)]
        with engine.connect() as conn:
            rows = [dict(r) for r in conn.execute(select(plan_session)).mappings()]
        row = next(
            r
            for r in rows
            if (r["workout"].get("template") or {}).get("id") != "fixed"
            and workout_rerender.recognise(r["name"], r["date"], strength_fill.unfilled(r), methods)
        )
        workout = {k: v for k, v in row["workout"].items() if k != "template"}
        with engine.begin() as conn:
            conn.execute(
                update(plan_session).where(plan_session.c.id == row["id"]).values(workout=workout)
            )
        key_sessions._CACHE.clear()  # pyright: ignore[reportPrivateUsage]
        assert "error" not in plan_checks.after_write(engine, data_dir, [row["date"]])
        assert read()[row["id"]]["template"] == before[row["id"]]["template"]
        assert key_sessions.ids(engine, data_dir) == keys
