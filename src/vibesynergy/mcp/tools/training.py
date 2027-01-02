"""MCP tools: training (split from mcp/server.py)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError

from vibesynergy.core.timeutil import Window
from vibesynergy.mcp.server import (
    OPEN,
    READ,
    WRITE,
    ToolKit,
    _date,
)
from vibesynergy.query import (
    activity_analysis,
    calendar_mirror,
    coach_brief,
    planning,
    standing_agreements,
    training,
    workouts,
)
from vibesynergy.query import plan as plan_q

log = logging.getLogger(__name__)


def register(kit: ToolKit) -> None:
    rt = kit.rt
    engine = kit.engine
    settings = kit.settings
    tool = kit.tool
    today = kit.today
    window = kit.window
    envelope = kit.envelope

    def _group_trainings(span: Window) -> list[dict[str, Any]]:
        """RunSynergy proposals in the plan view, with their day (#113)."""
        from vibesynergy.core.timeutil import local_now
        from vibesynergy.query import group_training, plan_changes

        found = group_training.proposals(
            engine,
            span.start,
            span.end,
            now=local_now(settings.timezone),
            language=plan_changes.plan_language(settings.data_dir),
        )
        return [
            {
                "session_id": p["session_id"],
                "date": p["date"],
                "start": p["start"],
                "when": group_training.when(p),
                "state": p["state"],
                "past": p["past"],
                "same_day": p["same_day"],
                "club": p["club"],
                "title": p["title"],
                "minutes": p["minutes"],
                "workout": p["workout"],
            }
            for p in sorted(found.values(), key=lambda p: (p["date"], p["start"] or ""))
        ]

    # Training ---------------------------------------------------------------------------

    @tool(READ, "read")
    def vibesynergy_training_load(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        sport: str | None = None,
        load: str = "vibesynergy",
        include_coaching: bool = True,
    ) -> dict[str, Any]:
        """Fitness, fatigue and form (CTL/ATL/TSB, the performance management chart) from
        daily training load, with the current form band and 7-day CTL ramp. load:
        vibesynergy (default, the one the portal and coach use: per activity power (TSS)
        for rides with power, pace against CSS for swims, else the heart-rate stream
        (TRIMP, an hour at LTHR is 100), with the thresholds valid that day; form =
        same-day CTL - ATL, form_zone on form % of fitness: transition, fresh, grey,
        optimal, high_risk, with the bounds from the knowledge-base article form-zones;
        form_zone is given for every load), trimp (Banister TRIMP from duration and average HR), tss
        (from power and FTP; only activities with power) or garmin (Garmin's per-activity
        load). Default last_90d."""
        span = window(period, start, end, "last_90d")
        data = training.training_load(
            engine,
            span,
            sport=sport,
            load=load,
            athlete=settings.athlete,
            include_coaching=include_coaching,
            raw=rt.raw,
            parquet=rt.parquet,
        )
        return envelope(data, span=span, method="CTL 42-day and ATL 7-day EWMA of daily load")

    @tool(READ, "read")
    def vibesynergy_volume(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        granularity: str = "week",
        by: str = "sport",
        include_coaching: bool = True,
    ) -> dict[str, Any]:
        """Training volume per week/month/year and sport: count, moving time (s),
        distance (m), ascent (m), load, with totals. by: sport or all. Default
        last_90d."""
        span = window(period, start, end, "last_90d")
        data = training.volume(
            engine, span, granularity=granularity, by=by, include_coaching=include_coaching
        )
        return envelope(data, span=span)

    @tool(READ, "read")
    def vibesynergy_intervals(id: str) -> dict[str, Any]:
        """The laps of one activity as work and recovery (split by power, else speed): per
        lap time, distance, source speed (m/s), sport_units, HR and power; the averages; and
        the fade from the first to the last work interval in percent. A session whose laps
        are all within 15% of each other is 'steady'. id: e.g. 'garmin:123'."""
        return envelope(workouts.intervals(engine, rt.parquet, id))

    @tool(READ, "read")
    def vibesynergy_activity_analyze(
        id: str,
        start: str | None = None,
        end: str | None = None,
        last_minutes: float | None = None,
    ) -> dict[str, Any]:
        """A window of one activity against the rest of it, from the per-second streams:
        duration, distance, source speed (m/s), sport_units, average and max heart rate and
        power, normalized power, cadence, climbing, efficiency factor, heart-rate drift,
        aerobic decoupling and time in heart-rate zones. The window: start and end as
        elapsed time (3600, '1:00:00', '45min') or distance ('10km'), or last_minutes;
        the whole activity without them. E.g. 'my HR drift in the last hour':
        last_minutes=60. id: e.g. 'garmin:123'."""
        data = activity_analysis.analyze(
            engine, rt.parquet, id, start=start, end=end, last_minutes=last_minutes
        )
        return envelope(data, method="per-second streams; NP = 30 s rolling, 4th-power mean")

    @tool(READ, "read")
    def vibesynergy_similar_activities(
        id: str,
        by: str = "profile",
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Other sessions like this one, best match first, each with a similarity score
        (0-1) and its differences from this one (vs_this). by: 'profile' (same kind of
        sport, similar duration, distance and heart rate), 'route' (the same course by GPS)
        or 'workout' (the same number and length of work intervals). Default period: all.
        Ideal for 'am I getting faster on this loop'. id: e.g. 'garmin:123'."""
        span = window(period, start, end, "all") if (period or start or end) else None
        data = activity_analysis.similar(engine, rt.parquet, id, by=by, window=span, limit=limit)
        return envelope(data, span=span) if span else envelope(data)

    @tool(READ, "read")
    def vibesynergy_activity_annotation_preview(id: str, language: str = "en") -> dict[str, Any]:
        """Preview an additional numeric activity-description block from a current saved
        assessment. Language en/nl. Never publishes, runs AI, or changes existing text.
        Live target, scope, ownership and human-edit verification remain required."""
        from vibesynergy.query import annotations

        return envelope(annotations.preview(rt, id, language=language))

    @tool(READ, "read")
    def vibesynergy_activity_publication_preview(
        id: str, destination: str, language: str = "en"
    ) -> dict[str, Any]:
        """Read a Garmin or Strava description and preview the exact proposed text. For Strava
        the text that is there now is not shown (``not_shown``): only the VibeSynergy section."""
        from vibesynergy.query import publication

        return envelope(
            publication.for_agent(publication.preview(rt, id, destination, language=language))
        )

    @tool(OPEN, "publish")
    def vibesynergy_activity_publish(
        id: str, destination: str, preview_version: str, language: str = "en"
    ) -> dict[str, Any]:
        """Publish one previewed description, then verify it from the provider. The same
        section then goes to the other places the athlete publishes to (``others``)."""
        from vibesynergy.query import publication

        return envelope(
            publication.for_agent(
                publication.publish(rt, id, destination, preview_version, language=language)
            )
        )

    @tool(OPEN, "publish")
    def vibesynergy_activity_unpublish(
        id: str, destination: str, preview_version: str, language: str = "en"
    ) -> dict[str, Any]:
        """Remove an unchanged VibeSynergy section and verify the provider text; it is
        removed from the other platform too (``others``)."""
        from vibesynergy.query import publication

        return envelope(
            publication.for_agent(
                publication.unpublish(rt, id, destination, preview_version, language=language)
            )
        )

    @tool(READ, "read")
    def vibesynergy_compare_activities(ids: list[str]) -> dict[str, Any]:
        """2 to 5 activities side by side (date, distance, time, speed, HR, power, load,
        calories) with each one's difference from the first listed."""
        return envelope(workouts.compare(engine, rt.parquet, ids))

    @tool(READ, "read")
    def vibesynergy_gear() -> dict[str, Any]:
        """The athlete's gear in VibeSynergy. Bikes and shoes that come from Strava, with
        their distance, are not here: Strava does not allow an AI to read them.
        'other_sources' reports Garmin's own gear collection
        (not yet merged in; see 'note'). 'references' cites the raw gear snapshots.
        'activity_gear' lists Garmin gear ids used on activities, without distance or model.
        Gear the athlete added in VibeSynergy (swim gear, a wetsuit) has source 'vs' and no
        km total; 'activities_seen' counts the workouts it was linked to."""
        return envelope(workouts.gear(engine, rt.raw, today()))

    @tool(READ, "read")
    def vibesynergy_workout_library(
        template_id: str | None = None,
        lang: Literal["nl", "en"] = "nl",
        params: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """The workout library: ready workouts for run, ride, swim and strength
        (AA, MT-A, MT-B, MS, SM as a [garmin] block without weights: add weight= and src=
        per loaded exercise from vibesynergy_strength_loads), relative targets only (% FTP,
        % LTHR, zones; what the athlete cannot use today (#256) is swapped, and a session
        written with template_id follows its own date),
        and mobility (mobility_hips, _ankle, _thoracic, _general; type Yoga, a [garmin]
        block on Garmin's mobility type, load easy) and core and stability (core_anti_rotation,
        _hip_stability, _runner, _swimmer; type WeightTraining, a [garmin] block starting
        "sport core" on Garmin's strength type, load easy or moderate) when the workout
        method has them.
        Without template_id: the catalogue (id, sport, purpose, phases, load
        easy/moderate/hard, params with defaults, the easier alternative), 'own' (the athlete's
        own workouts, id ``own:<slug>``: private knowledge-base articles of topic
        ``custom-workout``, listed with sport, name, purpose and seconds) and 'profiles' (per
        sport the step fields it has: time, distance, reps, lap, pace, heart_rate, power,
        cadence, stroke, rest, exercise, weight; a check for you, not a gate). With template_id
        (and params to change the defaults): the workout's name, intervals.icu type and
        text and planned seconds. Fill the horizon from here rather than typing steps: pass the
        same template_id and params to vibesynergy_plan_session_set.

        An own workout is written with vibesynergy_kb_upsert (layer private, topic
        custom-workout): a one-line purpose, then a fenced toml block with sport, purpose and
        text (the steps in the intervals.icu text form; a [garmin] block for strength, core and
        mobility). It is the athlete's: it shows in Training → Workouts with the "own" mark, is
        never overwritten by an update, and its change has an undo. Pass its id (own:<slug>) as
        template_id to read it.

        Every value (cadence band, cues, % FTP, zones, warm-up and cool-down minutes,
        exercises, names) comes from the knowledge-base article workout-method; method says
        which version built it. To change a value, propose the new article text with
        vibesynergy_kb_propose_change (target workout-method); the athlete approves it,
        and no code change is needed.
        """
        from vibesynergy.query import (
            own_workouts,
            workout_library,
            workout_method,
            workout_profiles,
        )

        method = standing_agreements.athlete(engine, workout_method.load(engine), settings.data_dir)
        if own_workouts.is_own(template_id):
            try:
                return envelope(own_workouts.render(engine, str(template_id), lang))
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
        if template_id is None:
            return envelope(
                {
                    "templates": workout_library.catalogue(lang, method),
                    "own": own_workouts.listing(engine),
                    "profiles": workout_profiles.profiles(method),
                    "method": {
                        "slug": workout_method.SLUG,
                        "version": method.version,
                        "source": method.source,
                    },
                }
            )
        try:
            return envelope(workout_library.render(template_id, lang, method, **(params or {})))
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    @tool(READ, "read")
    def vibesynergy_exercises(exercise: str | None = None) -> dict[str, Any]:
        """The exercise library and the exercises your Garmin sessions used.

        With exercise (an id such as romanian_deadlift, a name or other name in Dutch or
        English, or a Garmin code such as SQUAT/GOBLET_SQUAT): that exercise's library entry
        (#300) in Dutch and English: category, area, equipment, a one-line summary, how to
        do it in steps, the main cue, common mistakes, a lighter and a harder variant, when
        to be careful (a coaching signal, not a ban), the knowledge-base rules behind it and
        pictures (portal paths below api/ with alt text and credit, from the active picture
        set named in picture_set; empty when the set has none). The library is
        knowledge-base content
        (articles exercises-strength, -core, -mobility, -activation); 'article' says which
        one and whether the install's own version or the seed was read. Point the athlete to
        the entry instead of rewriting it; change it with vibesynergy_kb_propose_change.

        Without exercise: 'library' (id, category, name of every entry) and the strength
        exercises (category + specific variant) your synced Garmin sessions used, matched
        against Garmin's own workout-editor catalog, with how many sessions, the first/last
        date seen and 'library' (the entry's id, or null). 'known' is false for an identity
        Garmin's catalog does not name. 'freshness' is the Garmin activities collection.
        'catalog.fingerprint' identifies the unique catalog rows."""
        if exercise:
            from vibesynergy.query import exercise_library

            try:
                return envelope(exercise_library.lookup(engine, exercise, settings.data_dir))
            except LookupError as exc:
                raise ToolError(str(exc)) from exc
        return envelope(workouts.exercises(engine))

    @tool(READ, "read")
    def vibesynergy_strength_loads(
        exercise: str | None = None,
        reps: int | None = None,
        rir: float | None = None,
        block: str | None = None,
        date: str | None = None,
        lang: str = "en",
        test: bool = False,
    ) -> dict[str, Any]:
        """The weight to write per strength exercise, with where it comes from (#448). A
        weight is a decision from the knowledge-base article strength-load-method, never a
        guess; this tool follows its order and stops at the first step with data: (1) the
        same exercise recently (source recent, or baseline/test when the athlete gave it),
        its heaviest set converted to reps with rir in reserve; (2) longer ago (older,
        reduced per period); (3) a related exercise from the library's reference and factor
        (related, estimate true, on the low side); (4) nothing usable: weight null, source
        basic, ask baseline_or_test, with basic (the basic level) and test (the initial
        test and its tokens). Write the returned tokens (weight=… src=…) on the exercise
        line of the [garmin] block; for step 4 ask the athlete for a working weight he
        knows (vibesynergy_strength_baseline_set) or plan the test, never invent one.
        The plan fills in missing weights itself when it stores a session of the coming weeks
        and keeps them current (#963): leave weight= out unless you or the athlete choose it.
        exercise: an id, name or Garmin code, with reps (default: the planned session's, else
        the method's) and rir. For a question about a planned session pass its text as
        block: one load per loaded exercise line, at that line's reps; without_load names the
        exercise lines that take no weight. Neither: every loaded library exercise and every
        exercise with history. date: the session's day (default today); history counts before
        it. Each load has from (the lift it is based on; reps_known false: only its weight is
        known), why, limits (the athlete's own words of each limit on that exercise: weigh them) and
        hold (true: not above the last weight, for a limit or a recovery, taper or race week).
        Every loaded exercise has a max (1RM) its weights follow from (#457): one the
        athlete gave (source max), the initial test (test; ramping sets of 8 up to 2 reps
        in reserve, converted with the %1RM table) or your estimate (estimate; from recent
        sets, a related exercise or the basic level). Where a loaded exercise is in the
        coming plan or was done lately and has no value, store an estimate yourself with
        vibesynergy_strength_baseline_set (basis estimate, note one line why); the plan uses
        it at once and the athlete confirms or corrects it under Zones & thresholds.
        test=true: the initial test as a session (the exercises come from the knowledge
        base) with its [garmin] block, to plan with vibesynergy_plan_session_set."""
        from vibesynergy.query import strength_load

        on = _date(date) if date else today()
        try:
            data = strength_load.loads(
                engine, on, exercise=exercise, reps=reps, rir=rir, block=block, lang=lang, test=test
            )
        except strength_load.LoadError as exc:
            raise ToolError(str(exc)) from exc
        return envelope(data)

    @tool(WRITE, "diary.write")
    def vibesynergy_strength_baseline_set(
        exercise: str,
        reps: int,
        weight_kg: float | None = None,
        rpe: float | None = None,
        rir: float | None = None,
        date: str | None = None,
        basis: str = "baseline",
        note: str | None = None,
    ) -> dict[str, Any]:
        """Store a working weight the athlete told you for one exercise (basis baseline),
        his max (basis max: weight_kg is the 1RM; reps and rpe do not apply), his initial
        test result (basis test) or your own estimate (basis estimate, #457: note is one
        line why, the weight is on the low side; it counts in the plan at once, never
        replaces real history, and the athlete confirms or corrects it), so the next load
        starts from it (#448). For baseline, max and test only his own numbers: exercise
        (id, name or Garmin code), weight_kg (null for bodyweight), reps (1 for a max), and
        how hard it felt as rpe 1-10 or rir (reps in reserve; one
        of them, else the method's assumption), date (the day he lifted it, default
        today). Returns stored and the suggestion it now gives at those reps. Older
        entries stay as the record; the newest counts."""
        from vibesynergy.mcp.identity import note_source
        from vibesynergy.query import strength_load

        try:
            saved = strength_load.set_baseline(
                engine,
                exercise,
                weight_kg=weight_kg,
                reps=reps,
                rpe=rpe,
                rir=rir,
                lifted_on=_date(date) if date else today(),
                basis=basis,
                note=note,
                author=note_source(),
                today=today(),
            )
        except strength_load.LoadError as exc:
            raise ToolError(str(exc)) from exc
        return kit.diary_changed(saved)

    @tool(READ, "read")
    def vibesynergy_today(date: str | None = None) -> dict[str, Any]:
        """One day for the AI coach: check-in, safety, today's session, the race, and the same
        advice the dashboard shows. Default today. Prefer this over several smaller reads.
        advice (and its short form verdict) is the day's current advice: the AI coach's
        valid advice (source ai) or the fixed rules' (source rules, with fallback.reason).
        safety is the rules' own outcome, which the AI coach's safety is checked against.
        advice.versions is the day thread (#115), newest first, the same list and order as
        the start page and the Coach page: each version with its number (version, of),
        status (current, replaced or invalid), when it was written and changed_because.
        A daily advice you write for a day that has a current version replaces it: pass
        changed_because to vibesynergy_coach_write. continuity lists gaps between the
        thread and what was sent (a notice without its entry, a replaced version in a
        notice, a later version without its reason); empty when all is in line.
        advice.label names the day the advice is for ("Advice for today - Fri 20-11-2026",
        #138); advice.view is the one view every place shows (#147): stamp (when and why
        this version came), state (colour, or done once the day's sessions are done and
        your version says so), verdict, recovery, notice and push. advice_tomorrow is
        tomorrow's advice once your evening run wrote it (date, level, headline, advice,
        entry_id, label, stamp, view), the same as the start page's Tomorrow card and the
        notice; null until then. done_recent holds the activities of today and the two days
        before; one that followed a structured workout on the watch also has laps, each
        with its step, type (WARMUP, ACTIVE, REST, …), duration, distance, heart rate,
        power and speed (SI)."""
        from vibesynergy.query import coach_consistency

        when = _date(date) if date else today()
        data = coach_brief.today_brief(rt, when)
        try:
            data["continuity"] = coach_consistency.check(rt, when)["findings"]
        except Exception:  # the day must still answer
            data["continuity"] = None
        return envelope(data, span=Window(when, when), warnings=data["warnings"])

    @tool(READ, "read")
    def vibesynergy_week(week: str | None = None) -> dict[str, Any]:
        """Monday to Sunday, planned against what was done, including Saturday and Sunday.
        ``week`` is this_week (default) or an ISO week such as 2026-W42. Each session is
        done, changed, missed, today or upcoming. Also the week's plan note, its time
        targets per sport with time done, and Garmin workouts that are not in the plan.
        empty_days: each day without a planned
        session with what was taken off it, when, by whom and why, and whether it is a chosen
        rest day (#964). Answer "why is there no training" from it, never with a guess."""
        from vibesynergy.query import empty_days

        day = today()
        name = (week or "this_week").strip()
        if not name or name.lower() in {"this_week", "week"}:
            span = plan_q.calendar_week_window(day)
        else:
            span = window(name, None, None, "this_week")
        found = coach_brief.week_brief(rt, span.start, span.end, day)
        empty = empty_days.explain(engine, span.start, span.end, rt.settings.data_dir)
        return envelope({**({"empty_days": empty} if empty else {}), **found}, span=span)

    @tool(READ, "read")
    def vibesynergy_plan_vs_done(
        start: str | None = None, end: str | None = None, weeks: int = 12
    ) -> dict[str, Any]:
        """Plan against done per Monday-to-Sunday week and per training phase, the
        same numbers as the Planning & progress page. Per week: goal_s per sport
        (the plan's weekly target time, else the planned workouts; basis says which),
        done_s, done_pct, planned_load (as the projection counts it) and
        done_load (as in the fitness), counts of done / changed /
        missed / extra workouts, sessions_done_pct (done of the planned workouts
        whose day passed) and compliance_avg (time done against time planned, of the
        planned workouts that were done). All from VibeSynergy's plan, never
        intervals.icu's copy. start/end are dates (their Mondays count); default the ``weeks`` weeks
        ending with this one (at most 52). Per-workout detail of one week: vibesynergy_week."""
        first = _date(start) if start else None
        last = _date(end) if end else None
        data = planning.plan_vs_done(
            engine,
            rt.raw,
            today(),
            first=first,
            last=last,
            weeks=max(1, min(weeks, 52)),
            athlete=rt.settings.athlete,
            parquet=rt.parquet,
        )
        span = Window(_date(data["start"]), _date(data["end"]))
        return envelope(data, span=span)

    @tool(READ, "read")
    def vibesynergy_race_predictions() -> dict[str, Any]:
        """Predicted race times for 5 km, 10 km, 10 miles, half marathon, marathon and 50 km
        (seconds, pace in s/km), each with ``certainty`` (high/medium/low: how far it
        extrapolates and how old its evidence is), ``from`` (the evidence: one hour at the
        confirmed threshold pace, or a recent effort from the run streams), ``change_s``
        against six weeks ago (same kind of evidence only) and Garmin's own prediction where
        it has one. Riegel's formula, 1.06 up to the half marathon and 1.08 beyond; the
        fastest prediction counts. Training efforts are slower than races: say so when the
        evidence is an effort."""
        from vibesynergy.query import race_predictions

        return envelope(race_predictions.race_predictions(engine, rt.parquet, today()))

    @tool(READ, "read")
    def vibesynergy_projection() -> dict[str, Any]:
        """A projection, not a measurement: fitness, fatigue and form (CTL/ATL/TSB and the
        form zone) per day from today to the last upcoming race if the plan is done as
        written, through VibeSynergy's model from today's values, and the projected values
        on each race day. Planned load per session: from its steps and their intensity; a
        session without steps gets its planned time at the athlete's own recent load per
        hour for that kind of session; a week with only a weekly target gets that target
        spread over its remaining days. ``basis`` counts each kind and ``assumptions`` names
        them; say so when you quote it. Changes as soon as the plan changes."""
        data = planning.projection(
            engine, rt.raw, today(), athlete=settings.athlete, parquet=rt.parquet
        )
        return envelope(data, span=Window(_date(data["start"]), _date(data["end"])))

    @tool(READ, "read")
    def vibesynergy_plan(
        period: str | None = None, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        """The training calendar. The plan is VibeSynergy's own and only that
        (plan_source vibesynergy; items carry session_id): intervals.icu holds a one-way
        copy and is never read as the plan. A Garmin workout that is a copy of a plan
        session is folded into it as garmin_copies; any other Garmin workout or event
        (Garmin Coach sessions, ones added by hand in Garmin) is not VibeSynergy's and is
        not shown: it is in no list here and never counted. Before
        plan_start, or without a plan, the Garmin calendar is used. Each planned workout
        says whether it was done (matched to an activity of the same sport that day),
        changed, or missed; also today's session, adherence, weeks (the week's note and time
        targets per sport, with time done), and upcoming races with days to go. Races are
        VibeSynergy's own (source vibesynergy, race_id) with their A/B/C priority
        (priority_origin saved or unset); the primary race is the next A race; extra.garmin
        names a Garmin copy and intervals_id the intervals.icu copy. group_trainings: the
        RunSynergy group trainings matched to a "Training geven" session, each with its
        date, start (local HH:MM or null), when (e.g. "Thu 20-11-2026 19:30"), state
        (proposed: a workout waiting for the athlete's yes in the portal; adopted;
        cancelled), past (its moment has gone by), same_day (the plan's other sessions that
        day) and the workout text. runsynergy_trainings: every RunSynergy training in the
        span (calendar link and MCP link, without duplicates) with role coach (he gives it)
        or runner (he joins it), club, kind, start, cancelled and via. goal_outlook: only with a
        plan that is tight for its goal because of a holiday, with what it reaches of what the
        goal asks; never say that such a plan reaches the goal. this_week and week are
        Monday to Sunday. Default: the last 7 days and the next 28."""
        named = (period or "").strip().lower()
        if named in {"this_week", "week"} and not start and not end:
            span = plan_q.calendar_week_window(today())
        elif period or start or end:
            span = window(period, start, end, "last_7d")
        else:
            now = today()
            span = Window(now - timedelta(days=7), now + timedelta(days=28))
        data = plan_q.plan(engine, span, today())
        data["group_trainings"] = _group_trainings(span)
        from vibesynergy.query import plan_changes, runsynergy, template_season

        language = plan_changes.plan_language(rt.settings.data_dir)
        data |= template_season.goal_outlook(engine, today(), language)
        data["runsynergy_trainings"] = runsynergy.group_trainings(engine, span.start, span.end)
        data["calendar_mirror"] = {
            **data["calendar_mirror"],
            "enabled": calendar_mirror.mirror_active(rt.settings),
        }
        return envelope(data, span=span)

    @tool(READ, "read")
    def vibesynergy_fitness(
        period: str | None = None, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        """Fitness markers over time as change points: VO2max run/ride, fitness age, race
        predictions (s), and lactate threshold HR / FTP per sport from the zone history.
        Default last_365d."""
        span = window(period, start, end, "last_365d")
        return envelope(training.fitness(engine, span), span=span)

    @tool(READ, "read")
    def vibesynergy_bests(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        sport: str | None = None,
        kind: str = "power",
    ) -> dict[str, Any]:
        """Best efforts, each with the activity and date it came from. kind=power: best
        average power for 5 s to 60 min (activities with power). kind=pace: fastest running
        time for 400 m, 1 km, mile, 5 km, 10 km and half marathon from the distance stream
        (stretches faster than running, e.g. a bike or car mid-activity, are left out).
        kind=overview: every sport (sport all, run, bike, swim or other): longest session,
        fastest run times, best power, fastest swim session over 1000 m, and for all sports
        together the most hours in a week and the biggest day load. Default period all
        (pace and overview: last_365d)."""
        if kind == "pace":
            span = window(period, start, end, "last_365d")
            data = training.pace_curve(engine, rt.parquet, span, sport=sport or "run")
            return envelope(data, span=span)
        if kind == "overview":
            from vibesynergy.query import bests

            span = window(period, start, end, "last_365d")
            try:
                data = bests.overview(engine, rt.parquet, span, sport=sport or "all")
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
            return envelope(data, span=span)
        if kind != "power":
            raise ValueError("kind must be power, pace or overview")
        span = window(period, start, end, "all")
        return envelope(training.power_curve(engine, rt.parquet, span, sport=sport), span=span)

    @tool(READ, "read")
    def vibesynergy_intraday(
        date: str | None = None, metrics: list[str] | None = None, resample_min: int = 5
    ) -> dict[str, Any]:
        """All-day samples of one day (heart rate, stress, steps, SpO2, respiration, sleep
        HR) averaged per resample_min minutes, in local time. Default today."""
        when = _date(date) if date else today()
        data = training.intraday(
            rt.parquet, when, settings.timezone, metrics=metrics, resample_min=max(1, resample_min)
        )
        warnings = [] if data["rows"] else ["no intraday samples for this day"]
        return envelope(data, span=Window(when, when), warnings=warnings)
