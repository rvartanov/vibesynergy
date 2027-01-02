"""MCP tools: races and events (#91), and the plan builder settings (#245).

VibeSynergy's own races and the other events that matter to the plan. Every write needs a
reason, goes through one validation and dedupe (``query.race_events``) and the plan gate
(``query.plan_proposals``): the athlete's own agent writes at once, and so does the primary
AI coach when the athlete asked for the change (``requested_by_athlete`` with
``request_ref``, #245); an AI coach's own race change becomes a proposal unless it carries
the athlete's approval_id. A race or event that is written never changes the plan (#424):
the AI coach revises only the weeks around it when the athlete asks. A change of the builder
settings reshapes the season plan at once, with a notice that quotes the athlete's request
(``plan_changes.follow``); no preview, no draft.
intervals.icu gets a copy within minutes; Garmin is never written.

``vibesynergy_plan_preview`` shows what a change of the builder settings or races would do
to the season plan, without writing anything (the portal's preview, for AI apps).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from vibesynergy.core.timeutil import Window
from vibesynergy.mcp.identity import current_author, current_label, current_scopes
from vibesynergy.mcp.server import READ, WRITE, ToolKit, _date

# The sport of an item or race (#424, ``item_sports.SPORTS``); triathlon and duathlon are
# still understood (a multisport race with that format).
Sport = Literal[
    "run",
    "trail",
    "ride",
    "swim",
    "strength",
    "multisport",
    "treadmill",
    "mtb",
    "gravel",
    "virtual_ride",
    "open_water",
    "walk",
    "hike",
    "yoga",
    "rowing",
    "nordic_ski",
    "other",
    "triathlon",
    "duathlon",
]
Format = Literal["triathlon", "duathlon", "aquathlon", "swimrun", "other"]
EventKind = Literal[
    "workout", "camp", "tocht", "group_training", "coaching_session", "unavailable", "other"
]
Scope = Literal["one", "following", "all"]


def register(kit: ToolKit) -> None:
    rt = kit.rt
    engine = kit.engine
    tool = kit.tool
    today = kit.today
    envelope = kit.envelope

    def _request(requested_by_athlete: bool, request_ref: str | None) -> str | None:
        from mcp.server.mcpserver.exceptions import ToolError

        from vibesynergy.query import plan_changes

        try:
            return plan_changes.request_text(engine, requested_by_athlete, request_ref)
        except plan_changes.ChangeError as exc:
            raise ToolError(str(exc)) from exc

    def _write(
        name: str,
        arguments: dict[str, Any],
        reason: str,
        approval_id: str | None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
    ) -> dict[str, Any]:
        """Through the plan gate, as the plan tools: written when approved for this
        connection's role (or asked for by the athlete), else stored as a proposal the
        athlete approves. Written, the plan stays as it is (#424): the AI coach revises
        only the weeks around it when the athlete asks."""
        from mcp.server.mcpserver.exceptions import ToolError

        from vibesynergy.mcp.scopes import scope_denied
        from vibesynergy.query import horizon, plan_changes, plan_model, plan_proposals

        request = _request(requested_by_athlete, request_ref)
        author = current_author() or "mcp"
        held = plan_proposals.gate(
            engine,
            name,
            arguments,
            reason=reason,
            approval_id=approval_id,
            author=author,
            author_name=current_label(),
            horizon=horizon.window(rt.settings.data_dir, today()),
            requested=request is not None,
        )
        if held is not None:
            return envelope(held)
        if "plan.write" not in current_scopes():
            raise ToolError(scope_denied("plan.write"))
        ident = str(arguments.get("race_id") or "")
        before = plan_changes.race_state(engine, ident) if ident else None
        out = plan_proposals.execute(
            engine, name, arguments, author=author, reason=reason, data_dir=rt.settings.data_dir
        )
        plan_model.mirror_soon(rt.jobs)
        ident = ident or str((out.get("race") or {}).get("id") or "")
        followed = (
            plan_changes.follow(
                rt, races=[(ident, before)], author=author, today=today(), request=request
            )
            if ident
            else {}
        )
        return envelope({**out, **_followed(followed), "written": True})

    def _followed(found: dict[str, Any]) -> dict[str, Any]:
        """What the season plan did after the change: the revision and the queued replan."""
        if not found:
            return {}
        return {
            "revision": found.get("revision"),
            "revision_counts": found.get("counts"),
            "flags": found.get("flags"),
            "queued": found.get("queued"),
            "plan_note": found.get("error"),
            **_fitted(found.get("equipment")),
            **_behind(found),
        }

    def _fitted(found: dict[str, Any] | None) -> dict[str, Any]:
        """The sessions of the coming days that followed the equipment (#256)."""
        if found is None:
            return {}
        out: dict[str, Any] = {
            "equipment": {
                "sessions_changed": found["changed"],
                "swims_left_out": found["dropped"],
                "swims_put_back": found["back"],
                "still_ask": found["by_hand"],
            }
        }
        if found["by_hand"]:
            out["equipment"]["note"] = (
                "still_ask: planned sessions with their own text, or set or moved by the "
                "athlete, that ask for something the athlete cannot use. They were not "
                "changed; look at them and adjust them with the athlete."
            )
        return out

    def _behind(found: dict[str, Any]) -> dict[str, Any]:
        """A change that waits for the running plan revision (#267): saved, and the plan
        follows it when that revision ends."""
        from vibesynergy.coach_runner import replan

        if not found.get("behind"):
            return {}
        return {
            "queued_behind_revision": True,
            "revision_progress": found["behind"],
            "summary": replan.summary(found["behind"]),
        }

    @tool(READ, "read")
    def vibesynergy_plan_preview(
        settings: dict[str, Any] | None = None,
        races: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """What a change of the plan builder settings or of races and events would do to the
        season plan, before anyone makes it: a dry run of the same engine that the change
        then runs (nothing is written). settings: the builder settings to change, e.g.
        {"training_days": [1, 2, 3, 5, 6], "mobility": {"on": true}, "core": {"on": true}}
        (keys as in vibesynergy_plan_settings_set; a key given replaces the stored one).
        races: edits such as {"action": "add", "values": {"kind": "race", "name", "date", "sport",
        "priority", "distance_km"}}, {"action": "change", "race_id", "values": {...}} or
        {"action": "delete", "race_id"}. Returns per week phase, kind and hours before and
        after, the sessions added, moved, changed or taken out (listed for the first
        weeks), the taper and recovery around each race before and after, the warnings (a
        large change beyond the horizon, a chosen setting that no longer fits and what is
        used instead, a missing KB rule), the first week that changes, the starting point
        (start_point: recent weekly hours per sport, the first week and its hours, the next
        recovery week, or why the build starts from the settings alone), the race blocks
        (blocks: a B or C race in another sport than the season's gets a block of that
        sport from the KB season method's [blocks], #254, with what it borrows; a block
        that does not fit is a warning of kind block with its choices and the edit for
        each), new_sports (a sport a block adds that the athlete has not answered for: ask
        him whether to add it and with which sport method, then set block_sports and
        sport_methods) and the builder settings as stored now. The AI coach fine-tunes a
        carried-out change afterwards."""
        from mcp.server.mcpserver.exceptions import ToolError

        from vibesynergy.query import plan_builder, plan_changes

        edits: list[dict[str, Any]] = []
        if settings:
            edits.append({"subject": "settings", "settings": settings})
        for item in races or []:
            if not isinstance(item, dict):
                raise ToolError("each race edit is an object with its action")
            edits.append(
                {
                    "subject": "race",
                    "action": item.get("action"),
                    "id": item.get("race_id") or item.get("id"),
                    "values": item.get("values") or {},
                }
            )
        try:
            # The settings tool carries a change out without the athlete confirming this.
            found = plan_changes.preview(
                engine, rt.settings.data_dir, today(), edits, previewed=False
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        found.update(_shown(plan_builder.chosen_settings(rt.settings.data_dir)))
        return envelope(found)

    @tool(WRITE, "plan.write")
    def vibesynergy_plan_settings_set(
        reason: str,
        training_days: list[int] | None = None,
        rest_days: list[int] | None = None,
        mobility: dict[str, Any] | None = None,
        core: dict[str, Any] | None = None,
        strength: bool | None = None,
        strength_place: dict[str, Any] | None = None,
        hours_min: float | None = None,
        hours_max: float | None = None,
        hours_covers: Literal["all", "endurance"] | None = None,
        rhythm: Literal["3:1", "2:1", "none", "block"] | None = None,
        taper_weeks: int | None = None,
        tests: bool | None = None,
        doubles: bool | None = None,
        recent: bool | None = None,
        calm_start: bool | None = None,
        method: str | None = None,
        sport_methods: dict[str, str] | None = None,
        block_sports: dict[str, bool] | None = None,
        race_blocks: dict[str, str] | None = None,
        preferences: dict[str, Any] | None = None,
        equipment: dict[str, Any] | None = None,
        agreements: dict[str, Any] | None = None,
        starting_point: dict[str, Any] | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Change the plan builder settings the season plan is built with: training_days
        (the weekdays he trains, 0 = Monday to 6, at least two; the other days are rest days;
        rest_days, the days he never trains, is still read and becomes training_days, #339),
        (fixed moments are repeating events since #424: add them with
        vibesynergy_event_add, kind group_training or coaching_session with a session),
        mobility
        ({"on": true|false}: how often, how long and when come from the workout method's
        [mobility], #339), core (core and stability, {"on"}, from its [core]; a fixed core or
        pilates moment, and when the method says so a strength session, counts as one of
        the week's core sessions), strength (on/off; the method places the sessions), hours_min
        and hours_max (hours per week), hours_covers ("all" training, the default, or
        "endurance": the hours cover swim, ride and run only, and strength, core, mobility and
        group classes come on top and are counted apart; the athlete's choice), rhythm,
        taper_weeks (1-4), tests, recent ("Bouw verder op je recente training", on by default:
        the build
        starts from the hours he trained the last weeks, his rhythm and phase, a recent A
        race, form and recent tests, by the season method's [recent]; off:
        from the settings alone), calm_start (default off: no rise in hours until the first
        recovery week; only when the athlete chooses it), method (a training method from the
        knowledge base: the id
        of an article method-<id>, topic plan-methods; vibesynergy_kb_search with that topic
        lists them; a method whose [method] sports and distances do not fit the plan's sport
        and distance is refused, and without a main race only one with no_race = true (#339);
        only a complete one drives the season, otherwise the preview names what is missing;
        rhythm "none" or "block" only where the method has it)
        sport_methods ({"run"|"ride"|"swim": method id}: which method fills that sport's
        sessions), block_sports ({"run"|"ride"|"swim": true|false}: whether a B or C race in
        that sport, when the season's own sport is another, gets a race block; default true;
        #254) and race_blocks ({race_id: "finish"|"accept"}: the athlete's choice when a
        race block does not fit his hours or weeks: the goal lowered to finishing, or the
        whole block with the risk accepted; the preview's block warning lists the choices,
        moving the race to C or raising the hours are a race change and hours_min/max),
        equipment (#256: what the athlete cannot use, {"off": [item], "away": [{"item",
        "from", "to"}], "weights": {"dumbbells": [kg], "plate": kg}, "pool_m": metres};
        pool_m: the length of his pool (10 to 100, null: 25), swims come out on whole lengths
        and the watch counts with it; weights: the dumbbells
        or kettlebells the athlete has and the smallest plate, which strength weights are
        rounded down to; items are those of the workout method's [swim_drills] equipment, such
        as fins, [strength_kit] equipment, such as barbell, and the kit of the mobility and
        core exercises, band and foam_roller, and [ride_power] equipment, power_meter
        (without it rides go by heart rate and no FTP test is planned), and [run_flat]
        equipment, hills (without it hill sessions go on the flat), and [swim_pool]
        equipment, pool (without it the swims on those days are left out of the whole plan,
        and come back when the pool does); a list you pass
        replaces that list. A drill
        that needs one of them takes the method's cue without it and an exercise the method's
        substitute, on the dates it applies; when only the equipment changes, the season
        stays and the sessions of the coming 14 days follow, later ones when they come
        near),
        agreements (his standing agreements about exercises, one change at a time: {"set":
        {"replace", "with": Garmin code or library name, "workouts": [template ids] or left
        out for all, "weeks": "all" | "other", "from": day, and "sets", "reps" or "time",
        "side": "both", "rest_s" where they differ; "id" to change that one}}, {"stop": id} or
        {"vary": {"strength" | "core" | "mobility": true | false}}: exercises of one group of
        the workout method's [variation] take turns. They hold for this and every later plan;
        only the exercises change, limits and equipment go first),
        preferences (#270, #335: the athlete's day preferences, all optional and soft: the
        builder follows them when the method's spacing and hard-day rules, rest days, races
        and fixed moments allow, else it takes the nearest day that fits and the preview and
        revision entry say so; a fixed moment wins. swim_days, long_run_days and
        long_ride_days, each a list of weekdays 0-6, [] = no preference (the brick follows
        the long ride). The method places everything else, two sessions on one day included
        (only where it allows them and no other day has room): to move one session use
        vibesynergy_plan_session_move. Choices no longer used (run_days, ride_days, key and
        brick days, test_days, open_water_days, easy_days, hard_days, every *_time and
        max_per_day) are ignored: echoed back unchanged they stay stored, [] or null
        removes one, a new value is refused. Keys you pass replace those keys; the others
        stay). The same for the settings no longer used since #339: doubles, strength_place
        and mobility's and core's per_week, minutes, placement and days (echoed unchanged:
        ignored; a new value: refused). starting_point (only while plan templates are switched
        on, else refused: the athlete's own answers about where they are, for a plan from a
        template: {"run"|"ride"|"swim": {"week": minutes in a usual week, "longest": minutes of
        the longest session of the last month, "faster": "never" | "sometimes" | "weekly",
        "sessions": how many a usual week has}}. A field left out is read from the recordings,
        null is "I don't know" and means a careful start. The answers replace the earlier ones
        and count for a month. On a plan that is under way they are only kept, and answers_only
        in the reply says so; "again": a Monday starts that plan again from there with them, only
        when the athlete asks for it).
        preferences_unused in the reply lists every stored choice no longer used
        (mobility.per_week and so on). Only what you pass changes. These are the athlete's
        choices: change them only when he asks. With requested_by_athlete and request_ref (his
        words, or comment:<id> of his comment on a revision) the athlete's own agent and the
        primary AI coach change it at once: the season plan is rebuilt from the first affected
        week as one revision, with a notice that quotes his request, and the replan task
        fine-tunes it. An advisory AI coach's change, or one without the athlete's request or
        approval_id, is stored as a proposal (written: false). vibesynergy_plan_preview shows
        the effect first. A reason is required."""
        from mcp.server.mcpserver.exceptions import ToolError

        from vibesynergy.mcp.scopes import scope_denied
        from vibesynergy.query import (
            horizon,
            plan_builder,
            plan_changes,
            plan_proposals,
            template_season,
        )

        if not (reason or "").strip():
            raise ToolError("a reason is required")
        given: dict[str, Any] = {
            k: v
            for k, v in {
                "training_days": training_days,
                "rest_days": rest_days,
                "strength": strength,
                "strength_place": strength_place,
                "hours_min": hours_min,
                "hours_max": hours_max,
                "hours_covers": hours_covers,
                "rhythm": rhythm,
                "method": method,
                "sport_methods": sport_methods,
                "block_sports": block_sports,
                "race_blocks": race_blocks,
                "taper_weeks": taper_weeks,
                "tests": tests,
                "doubles": doubles,
                "recent": recent,
                "calm_start": calm_start,
            }.items()
            if v is not None
        }
        if preferences:
            preferences = _without_echoed(
                preferences, plan_builder.chosen_settings(rt.settings.data_dir)
            )
        from vibesynergy.query import equipment as equipment_query
        from vibesynergy.query import standing_agreements

        for key, value in (
            ("mobility", mobility),
            ("core", core),
            ("equipment", equipment),
            ("preferences", preferences),
        ):
            if value is not None:
                stored = plan_builder.chosen_settings(rt.settings.data_dir).get(key) or {}
                merged = equipment_query.merge if key == "equipment" else dict.__or__
                given[key] = merged(stored, value)
        agreements_before = standing_agreements.chosen(rt.settings.data_dir)
        if agreements is not None:
            try:
                given["agreements"] = standing_agreements.changed(
                    engine, agreements_before, agreements, today()
                )
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
        if starting_point is not None:
            given["starting_point"] = _starting_point(engine, starting_point, today())
        given = _without_echoed_settings(given, plan_builder.chosen_settings(rt.settings.data_dir))
        if not given:
            raise ToolError("give at least one setting to change")
        try:
            checked = plan_builder.validate(given)
        except (TypeError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        stored = plan_builder.chosen_settings(rt.settings.data_dir)
        try:
            # Main race, sport and method fit each other (#339), as the builder form checks.
            plan_builder.check_choices(
                engine,
                {**plan_builder.defaults(engine, today()), **stored, **checked},
                plan_builder.goal_races(engine, today()),
                checked,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        lo = checked.get("hours_min", stored.get("hours_min"))
        hi = checked.get("hours_max", stored.get("hours_max"))
        if lo is not None and hi is not None and float(lo) > float(hi):
            raise ToolError("hours_min is more than hours_max")
        try:
            plan_changes.refuse_half(
                engine,
                rt.settings.data_dir,
                today(),
                [{"subject": plan_changes.SETTINGS, "settings": checked}],
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        request = _request(requested_by_athlete, request_ref)
        author = current_author() or "mcp"
        arguments = {"settings": checked}
        if agreements is not None:
            arguments["agreement"] = agreements
        held = plan_proposals.gate(
            engine,
            plan_proposals.SETTINGS_TOOL,
            arguments,
            reason=reason,
            approval_id=approval_id,
            author=author,
            author_name=current_label(),
            horizon=horizon.window(rt.settings.data_dir, today()),
            requested=request is not None,
        )
        if held is not None:
            return envelope(held)
        if "plan.write" not in current_scopes():
            raise ToolError(scope_denied("plan.write"))
        kit_before = stored.get("equipment") or {}
        saved, before, wrote = plan_changes.store_settings(rt.settings.data_dir, checked)
        only = template_season.answers_only(engine, today(), before, wrote)
        build = not only and bool({*saved["changed"]} - {"equipment", "agreements"})
        followed = plan_changes.follow(
            rt,
            settings=[] if only else saved["changed"],
            # The undo of a plan made from new answers puts the settings back too (#1189).
            choice=template_season.choice(before, wrote) if build else None,
            author=author,
            today=today(),
            request=request,
            equipment_before=kit_before if "equipment" in saved["changed"] else None,
            agreements_before=agreements_before if "agreements" in saved["changed"] else None,
            agreements_after=wrote.get("agreements") if "agreements" in saved["changed"] else None,
        )
        try:
            plan_changes.take_back(rt.settings.data_dir, before, wrote, followed)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        shown = _shown({**plan_builder.chosen_settings(rt.settings.data_dir)})
        out = {**saved, "settings": _shown(saved["settings"])["settings"], **_followed(followed)}
        if only:
            out["answers_only"] = True  # kept; the plan that is there does not follow from them
        if shown["preferences_unused"]:
            out["preferences_unused"] = shown["preferences_unused"]
        return envelope(out)

    @tool(READ, "read")
    def vibesynergy_races(
        start: str | None = None,
        end: str | None = None,
        kind: Literal["race", "event"] | None = None,
    ) -> dict[str, Any]:
        """VibeSynergy's races and events (kinds in vibesynergy_event_add) with
        every field and their id (for vibesynergy_race_update and _delete), the
        copies in Garmin or intervals.icu they are linked to, and the latest changes with
        the audit_id that vibesynergy_race_revert undoes. Default: today and on (start and
        end as 2027-04-11). kind narrows to races or events. A repeating event is one item
        with its rule (repeat, rrule) and occurrences: its dates in the period (a year
        ahead without end), each with its own id (series@date) to change or delete that
        date with a scope. Each event has effect (blocks_day, counts_as_load, load,
        hard_day, day_after, duration_min; from the KB article event-kinds) and, with a
        workout, session (sport, duration_min, state empty or filled with its session_id).
        A multisport race has format, legs and standard (the KB race-formats distance its
        legs are, None when custom)."""
        first = _date(start) if start else today()
        last = _date(end) if end else None
        from vibesynergy.query import race_events

        return envelope(
            {
                "items": race_events.listing(
                    engine, since=first, until=last, kind=kind, today=today()
                ),
                "changes": race_events.history(engine),
            },
            span=Window(first, last or first + timedelta(days=365)),
        )

    @tool(READ, "read")
    def vibesynergy_calendar_items(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        """Every calendar item in a period (default next_14d, at most a year) in one
        shape, the way the portal's calendar shows them: races, events (one row per date of
        a repeating one) and the plan's workouts. Each item has id, kind, origin (plan, own,
        runsynergy or coach), title, date, end_date, start_time, duration_min, sport, can
        (move, skip, delete: what may change) and workout (null, or state empty or filled;
        a filled one has session_id, name, duration_s, distance_m and description). A
        planned session that an item links shows once, as that item's workout; one no item
        links is an item of its own with origin plan, id plan:<session id> and plan_week.
        Read only: change a plan item with vibesynergy_plan_session_move or _skip, any other
        item with vibesynergy_race_update. For one item's full form fields use
        vibesynergy_races. empty_days: each day without a planned
        session with what was taken off it, when, by whom and why, and whether it is a chosen
        rest day (#964). Answer "why is there no training" from it, never with a guess."""
        from mcp.server.mcpserver.exceptions import ToolError

        from vibesynergy.query import calendar_items, empty_days

        span = kit.window(period, start, end, "next_14d")
        try:
            found = calendar_items.items(
                engine, span.start, span.end, today(), rt.settings.data_dir
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        empty = empty_days.explain(engine, span.start, span.end, rt.settings.data_dir)
        return envelope({**({"empty_days": empty} if empty else {}), "items": found}, span=span)

    @tool(WRITE, "plan.write")
    def vibesynergy_race_add(
        reason: str,
        name: str,
        date: str,
        sport: Sport,
        distance_m: float | None = None,
        priority: Literal["A", "B", "C"] | None = None,
        start_time: str | None = None,
        location: str | None = None,
        url: str | None = None,
        goal_time: str | None = None,
        notes: str | None = None,
        end_date: str | None = None,
        format: Format | None = None,
        legs: list[dict[str, Any]] | None = None,
        elevation_m: float | None = None,
        water: Literal["pool", "open_water"] | None = None,
        approval_id: str | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
    ) -> dict[str, Any]:
        """Add a race to VibeSynergy, the only source of races. date as 2027-04-11, distance
        in metres, start_time 09:30, goal_time 3:30:00 (H:MM:SS), url https://...; end_date
        only for a race over more days. sport multisport: format and legs in order, each
        {"sport": swim|ride|run|rowing|transition|other, "distance_m", "goal_time"} (a
        transition has no distance; the distance is their sum; the standard legs of each
        format are in the KB article race-formats). elevation_m: the climb of a trail or
        ride race; water: pool or open_water for a swim race. A race already there on that
        date with that name and sport is refused (change that one); a Garmin or
        intervals.icu event that is the same race becomes its linked copy, never a second
        race. The next A race is the
        primary race. intervals.icu gets a copy within minutes (RACE_A/B/C, NOTE without a
        priority); Garmin is never written. A reason is required. approval_id: the athlete's
        approval (vibesynergy_coach_handbook, connection); without it an AI coach's own race
        change is stored as a proposal (written: false). requested_by_athlete with
        request_ref (the athlete's words, or comment:<id>): he asked for it, so the primary
        AI coach writes it at once. A written race never rebuilds the plan (#424): revise
        only its weeks (the taper before it and the recovery after it, from the KB season
        method) through a plan concept with a preview when the athlete asks."""
        return _write(
            "vibesynergy_race_add",
            {
                "name": name,
                "date": date,
                "sport": sport,
                "distance_m": distance_m,
                "priority": priority,
                "start_time": start_time,
                "location": location,
                "url": url,
                "goal_time": goal_time,
                "notes": notes,
                "end_date": end_date,
                "format": format,
                "legs": legs,
                "elevation_m": elevation_m,
                "water": water,
            },
            reason,
            approval_id,
            requested_by_athlete,
            request_ref,
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_event_add(
        reason: str,
        kind: EventKind,
        name: str,
        date: str,
        end_date: str | None = None,
        sport: Sport | None = None,
        start_time: str | None = None,
        location: str | None = None,
        url: str | None = None,
        notes: str | None = None,
        duration_min: int | None = None,
        repeat: dict[str, Any] | None = None,
        session: dict[str, Any] | None = None,
        legs: list[dict[str, Any]] | None = None,
        load: Literal["easy", "moderate", "hard"] | None = None,
        approval_id: str | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
    ) -> dict[str, Any]:
        """Add an event that is no race. kind: workout (his own training at a set time; its
        load is its workout's), camp, tocht (a challenge: no race, but a real
        effort), group_training (he trains in a group), coaching_session (he gives the
        training), unavailable (not planned on its days; the name says why) or other. What
        each kind does to the load is in the KB article event-kinds. Saving never changes
        the plan; to fit the weeks around it, revise only those weeks in a plan concept.
        date and end_date (its last day, for more days) as 2027-04-11; start_time 18:30;
        duration_min how long it takes. Only workout, group_training and coaching_session
        have a sport (the others none); without one it is the workout's. The workout's
        sport is always the event's: another is refused (sport_mismatch). legs: the legs of
        a multisport brick, as for vibesynergy_race_add. Something that comes back every
        week is ONE event with repeat, never a row per date: {"byday": ["TU"]} (weekdays MO
        to SU), "interval": 2 for every other week, "until": "2027-06-30" or none for no
        end, "exdates": dates to skip; date is the first date. session: the workout that goes
        with it, {"sport": "run", "duration_min": 60}; it starts empty and is made later as
        a plan session on that day (vibesynergy_plan_session_set with description), and an
        empty one is never sent to the watch. Same checks, dedupe, copy to intervals.icu (as
        a NOTE; a repeating one for the coming weeks) and approval as vibesynergy_race_add.
        load: the athlete's own estimate of the event's load (easy, moderate or hard) for a
        group_training, coaching_session or tocht, for example a pilates class lighter than a
        running group; without it the kind's load from event-kinds is the estimate. It is the
        start only: the coming dates of a repeating event learn from the measured load of
        its done dates (effect.load_source). Change or delete it with
        vibesynergy_race_update / _delete. A reason is required."""
        return _write(
            "vibesynergy_event_add",
            {
                "kind": kind,
                "name": name,
                "date": date,
                "end_date": end_date,
                "sport": sport,
                "start_time": start_time,
                "location": location,
                "url": url,
                "notes": notes,
                "duration_min": duration_min,
                "repeat": repeat,
                "session": session,
                "legs": legs,
                "load": load,
            },
            reason,
            approval_id,
            requested_by_athlete,
            request_ref,
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_race_update(
        reason: str,
        race_id: str,
        name: str | None = None,
        date: str | None = None,
        sport: Sport | None = None,
        distance_m: float | None = None,
        priority: Literal["A", "B", "C", ""] | None = None,
        start_time: str | None = None,
        location: str | None = None,
        url: str | None = None,
        goal_time: str | None = None,
        notes: str | None = None,
        end_date: str | None = None,
        kind: Literal[
            "race",
            "workout",
            "camp",
            "tocht",
            "group_training",
            "coaching_session",
            "unavailable",
            "other",
        ]
        | None = None,
        duration_min: int | None = None,
        repeat: dict[str, Any] | None = None,
        session: dict[str, Any] | None = None,
        format: Format | None = None,
        legs: list[dict[str, Any]] | None = None,
        elevation_m: float | None = None,
        water: Literal["pool", "open_water", ""] | None = None,
        load: Literal["easy", "moderate", "hard", ""] | None = None,
        scope: Scope | None = None,
        approval_id: str | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
    ) -> dict[str, Any]:
        """Change one race or event by its id (vibesynergy_races, vibesynergy_coach_state).
        Only what you pass changes; an empty string clears a text field or the priority, {}
        clears repeat or session. session with counts_toward_hours (true or false) says whether
        the event's workout counts toward the athlete's weekly hours or comes on top (races
        show what holds now); the plan follows at its next rebuild. A repeat with
        some parts (until, interval) changes only those parts of the rule; a single event starts
        to repeat only when repeat names its days (byday). For one date of a repeating event (its
        id series@date) scope is required: one (only this date), following (this date and later:
        the series ends the day before and a new one starts with the change) or all (the series; to
        move every date change repeat's days). Same checks, dedupe and approval as
        vibesynergy_race_add; the intervals.icu copy follows within minutes. A new sport with a
        workout of another sport is refused (sport_mismatch): pass the new session with it, or {}
        to remove the workout; a sport other than multisport drops the legs. A change made in
        intervals.icu or Garmin never changes it. A reason is required; vibesynergy_race_revert
        undoes it."""
        return _write(
            "vibesynergy_race_update",
            {
                "race_id": race_id,
                "name": name,
                "date": date,
                "sport": sport,
                "distance_m": distance_m,
                "priority": priority,
                "start_time": start_time,
                "location": location,
                "url": url,
                "goal_time": goal_time,
                "notes": notes,
                "end_date": end_date,
                "kind": kind,
                "duration_min": duration_min,
                "repeat": repeat,
                "session": session,
                "format": format,
                "legs": legs,
                "elevation_m": elevation_m,
                "water": water,
                "load": load,
                "scope": scope,
            },
            reason,
            approval_id,
            requested_by_athlete,
            request_ref,
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_event_workout(
        reason: str,
        race_id: str,
        description: str | None = None,
        name: str | None = None,
        template_id: str | None = None,
        minutes: int | None = None,
        sport: Sport | None = None,
        session_id: str | None = None,
        lang: Literal["nl", "en"] = "nl",
        approval_id: str | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
    ) -> dict[str, Any]:
        """Give an event (or one date of a repeating one, id series@date) its workout, or
        replace the one it has: description is intervals.icu step text (or with minutes one
        line on what it is, one timed step), or template_id from
        vibesynergy_workout_library (own:<slug> for an own workout; lang: the language of its
        text); or session_id attaches a
        planned session of that day that no other item has. The workout is a planned session
        of its own linked to the event (shown and edited from the event), delivered to
        intervals.icu and the watch like every planned session; two events of one sport on
        one day each get their own. A sport or minutes other than the event's change its
        workout first (that date only). Approval as for vibesynergy_race_update. A reason is
        required."""
        from mcp.server.mcpserver.exceptions import ToolError

        from vibesynergy.query import public_health

        try:
            if not session_id:  # a session that is there keeps its own name
                public_health.check_event_workout_name(engine, name, race_id, template_id)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return _write(
            "vibesynergy_event_workout",
            {
                "race_id": race_id,
                "description": description,
                "name": name,
                "template_id": template_id,
                "minutes": minutes,
                "sport": sport,
                "session_id": session_id,
                "lang": lang,
            },
            reason,
            approval_id,
            requested_by_athlete,
            request_ref,
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_race_delete(
        reason: str,
        race_id: str,
        scope: Scope | None = None,
        approval_id: str | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
    ) -> dict[str, Any]:
        """Delete one race or event by its id. A reason is required. It stays in the history:
        vibesynergy_race_revert with the audit_id brings it back. Its intervals.icu copy is
        removed within minutes; Garmin is never touched. For one date of a repeating event
        (series@date) scope is required: one skips that date, following ends the series the
        day before, all deletes the series. approval_id as for vibesynergy_race_add, and so
        are requested_by_athlete and request_ref."""
        return _write(
            "vibesynergy_race_delete",
            {"race_id": race_id, "scope": scope},
            reason,
            approval_id,
            requested_by_athlete,
            request_ref,
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_race_revert(
        reason: str, audit_id: int, approval_id: str | None = None
    ) -> dict[str, Any]:
        """Undo one race or event change by its audit_id (vibesynergy_races changes, or the
        audit_id a write returned): an add is deleted, a delete comes back, a change gets
        its earlier values. Refused when the race changed after it (undo that one first). A
        reason is required; approval_id as for vibesynergy_race_add."""
        return _write("vibesynergy_race_revert", {"audit_id": audit_id}, reason, approval_id)


def _shown(settings: dict[str, Any]) -> dict[str, Any]:
    """Builder settings as an AI client sees them (#335, #339): only the choices still in
    use, and the stored ones no longer used in ``preferences_unused`` (ignored by the
    builder; a day preference passed as [] is removed, the next save of the builder form
    removes the others)."""
    from vibesynergy.query import plan_blocks, plan_builder, plan_preferences

    out = dict(plan_blocks.told(settings, settings))  # no distance or taper without a race
    unused = plan_builder.unused(out)
    found = out.get("preferences")
    if isinstance(found, dict):
        out["preferences"] = plan_preferences.active(found)
    for key in plan_builder.UNUSED_SETTINGS:
        out.pop(key, None)
    for light in ("mobility", "core"):
        if isinstance(out.get(light), dict):
            out[light] = {k: v for k, v in out[light].items() if k not in plan_builder.UNUSED_LIGHT}
    return {"settings": out, "preferences_unused": unused}


def _starting_point(engine: Any, given: dict[str, Any], today: Any) -> dict[str, Any]:
    """The athlete's answers as the setting holds them: said today, and how often they train
    faster in minutes of hard work, by the knowledge base."""
    from mcp.server.mcpserver.exceptions import ToolError

    from vibesynergy.query import plan_templates, start_answers

    out: dict[str, Any] = {"day": today.isoformat(), **given}
    kb = plan_templates.load(engine)
    for sport in ("run", "ride", "swim"):
        said = out.get(sport)
        if not isinstance(said, dict) or "faster" not in said:
            continue
        levels = start_answers.faster_levels(kb, sport)
        often = said["faster"]
        if often is not None and often not in levels:
            raise ToolError(f"starting_point.{sport}.faster: one of {', '.join(levels)}")
        rest = {k: v for k, v in said.items() if k != "faster"}
        out[sport] = {**rest, "quality": None if often is None else levels[often]}
    return out


def _without_echoed_settings(given: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    """The settings an AI client passes without the ones no longer used since #339 that it
    only echoes back as stored (``doubles``, ``strength_place``, and mobility's and core's
    how often and when): those are left out, the stored value stays (ignored). A new value
    for one is refused: the method decides it now."""
    from mcp.server.mcpserver.exceptions import ToolError

    from vibesynergy.query import plan_builder

    out = dict(given)
    changed: list[str] = []
    for key in plan_builder.UNUSED_SETTINGS:
        if key in out:
            if out[key] != stored.get(key):
                changed.append(key)
            del out[key]
    for light in ("mobility", "core"):
        value = out.get(light)
        if not isinstance(value, dict):
            continue
        before = stored.get(light) or {}
        kept = dict(value)
        for key in plan_builder.UNUSED_LIGHT:
            if key in kept:
                if kept[key] != before.get(key):
                    changed.append(f"{light}.{key}")
                del kept[key]
        # What was stored stays stored (and ignored) until the builder form's next save.
        out[light] = {**{k: before[k] for k in plan_builder.UNUSED_LIGHT if k in before}, **kept}
    if changed:
        raise ToolError(
            "settings no longer used (#339): "
            + ", ".join(changed)
            + "; the training method decides these (two sessions a day, where strength goes, "
            "how often and when mobility and core go)"
        )
    return out


def _without_echoed(preferences: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    """The preferences an AI client passes, without the choices no longer used (#335) that
    it only echoes back as stored: those stay as they are. [] or null removes one; a new
    value for one is refused."""
    from mcp.server.mcpserver.exceptions import ToolError

    from vibesynergy.query import plan_preferences

    before = stored.get("preferences") or {}
    out = dict(preferences)
    changed = []
    for key in plan_preferences.UNUSED:
        value = out.get(key)
        if value in (None, [], ""):
            continue
        try:
            same = plan_preferences.validate({key: value}).get(key) == before.get(key)
        except ValueError:
            same = False
        if same:
            del out[key]
        else:
            changed.append(key)
    if changed:
        raise ToolError(
            "preferences no longer used (#335): "
            + ", ".join(changed)
            + "; the method places these sessions (vibesynergy_plan_session_move moves one)"
        )
    return out
