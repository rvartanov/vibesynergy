"""CLI: plan, load, knowledge base, jobs and coaching (split from cli/main.py).
Registered when cli/main.py imports it."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from vibesynergy.cli.main import (
    ConfigOpt,
    _fail,
    _runtime,
    coach_redo_app,
    coaching_app,
    console,
    jobs_app,
    kb_app,
    limits_app,
    load_app,
    plan_app,
)
from vibesynergy.sync.jobs import PRUNE_DAYS


@coaching_app.command("backfill")
def coaching_backfill(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Count changes without writing.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Recompute which activities are trainings you give, from their session purpose."""
    from vibesynergy.query import coaching

    result = coaching.backfill(_runtime(config).engine, dry_run=dry_run)
    console.print(
        f"Scanned {result['scanned']}; changed {result['changed']}; coaching {result['coaching']}"
        + (" (dry run)" if dry_run else "")
    )


@coach_redo_app.command("insight")
def coach_redo_insight(
    activity_id: Annotated[str, typer.Argument(help="e.g. garmin:123 or strava:456")],
    config: ConfigOpt = None,
) -> None:
    """Write one activity's public insight again. A new entry with its own idempotency key
    (the newest wins; the earlier one stays in the coach log); automatic publication then
    updates the block. Runs in the service's job queue and costs like any run."""
    from vibesynergy.query import coach_runner

    try:
        found = coach_runner.redo_insight(_runtime(config), activity_id)
    except coach_runner.TestRunError as exc:
        _fail(str(exc))
        return
    replaces = f", replaces entry {found['replaces']}" if found["replaces"] else ""
    console.print(
        f"Queued insight redo for {found['activity_id']} (job {found['job_id']}, "
        f"key {found['idempotency_key']}{replaces})"
    )


@jobs_app.command("prune")
def jobs_prune(
    days: Annotated[
        int, typer.Option(min=1, help="keep jobs finished in the last N days")
    ] = PRUNE_DAYS,
    dead: Annotated[bool, typer.Option("--dead", help="also failed (dead) jobs")] = False,
    apply: Annotated[bool, typer.Option("--apply", help="delete; without it only count")] = False,
    config: ConfigOpt = None,
) -> None:
    """Remove old finished jobs from the queue. Counts only, unless --apply."""
    from datetime import timedelta

    from vibesynergy.sync.jobs import PRUNE_STATUSES

    statuses = (*PRUNE_STATUSES, "dead") if dead else PRUNE_STATUSES
    found = _runtime(config).jobs.prune(
        older_than=timedelta(days=days), statuses=statuses, apply=apply
    )
    total = sum(found.values())
    for kind, n in sorted(found.items(), key=lambda kv: -kv[1]):
        console.print(f"  {kind:<24} {n}")
    console.print(
        f"{'Removed' if apply else 'Would remove'} {total} jobs older than {days} days"
        + ("" if apply or not total else " (run again with --apply)")
    )


@plan_app.command("import")
def plan_import(
    prefix: Annotated[
        str | None, typer.Option(help="external_id prefix of the plan (default: the current plan)")
    ] = None,
    name: Annotated[str | None, typer.Option(help="plan name (first import)")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="report only")] = False,
    config: ConfigOpt = None,
) -> None:
    """Copy a plan from intervals.icu into VibeSynergy, once. VibeSynergy leads it from then
    on and intervals.icu only gets a copy; a plan VibeSynergy leads already is left alone."""
    import json as _json

    from vibesynergy.query import plan_model

    engine = _runtime(config).engine
    prefix = prefix or plan_model.current_plan_id(engine)
    if not prefix:
        raise typer.BadParameter("no plan yet: name its external_id prefix", param_hint="--prefix")
    report = plan_model.import_from_intervals(engine, prefix=prefix, name=name, dry_run=dry_run)
    typer.echo(_json.dumps(report, indent=2, ensure_ascii=False))


@plan_app.command("create")
def plan_create(
    name: Annotated[str, typer.Argument(help="plan name, such as 'Spring race 2027'")],
    start: Annotated[str, typer.Option(help="first day (YYYY-MM-DD)")],
    end: Annotated[str, typer.Option(help="last day (YYYY-MM-DD)")],
    method: Annotated[str | None, typer.Option(help="training method, such as friel")] = None,
    plan_id: Annotated[
        str | None, typer.Option("--id", help="short id (default: from the name)")
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Start a new, empty plan in VibeSynergy. Weeks and sessions are added by the coach."""
    import json as _json
    from datetime import date

    from vibesynergy.query import plan_model

    try:
        out = plan_model.create_plan(
            _runtime(config).engine,
            name=name,
            start=date.fromisoformat(start),
            end=date.fromisoformat(end),
            method=method,
            plan_id=plan_id,
            reason="plan created",
            author="cli",
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(_json.dumps(out, indent=2, ensure_ascii=False))


@plan_app.command("export")
def plan_export(
    out: Annotated[
        Path | None, typer.Option("--out", help="file to write (default: stdout)")
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """The plan as CSV: every week note and planned session, readable without VibeSynergy."""
    from vibesynergy.query import plan_model

    text = plan_model.export_csv(_runtime(config).engine)
    if out is None:
        typer.echo(text, nl=False)
    else:
        out.write_text(text, encoding="utf-8")
        console.print(f"wrote {out}")


@plan_app.command("booklet")
def plan_booklet(
    out: Annotated[Path | None, typer.Option("--out", help="HTML file (default: stdout)")] = None,
    lang: Annotated[str, typer.Option(help="nl or en")] = "nl",
    config: ConfigOpt = None,
) -> None:
    """The coach booklet: races, phases, weeks, thresholds and the method's rules on paper."""
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import booklet

    rt = _runtime(config)
    day = today_in(rt.settings.timezone)
    page = booklet.render(booklet.data(rt.engine, day, rt.settings.data_dir, lang), lang)
    if out is None:
        typer.echo(page)
    else:
        out.write_text(page, encoding="utf-8")
        console.print(f"wrote {out}")


@plan_app.command("import-races")
def plan_import_races(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="report only")] = False,
    config: ConfigOpt = None,
) -> None:
    """Copy races from Garmin events and intervals.icu RACE_A/B/C into VibeSynergy, once.

    Only races VibeSynergy has not got yet are added; it never changes or removes one. After
    that VibeSynergy owns them: a change in Garmin or intervals.icu changes nothing."""
    import json as _json

    from vibesynergy.query import races

    out = races.adopt(_runtime(config).engine, dry_run=dry_run)
    typer.echo(_json.dumps(out, indent=2, ensure_ascii=False))


@plan_app.command("mirror")
def plan_mirror(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="report only")] = False,
    config: ConfigOpt = None,
) -> None:
    """Write the model's sessions that differ to intervals.icu (VibeSynergy leads)."""
    import json as _json

    from vibesynergy.query import plan_model
    from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient

    rt = _runtime(config)
    with plan_model.mirror_lock(rt.engine):  # not at the same time as the service's run
        if not plan_model.copy_enabled(rt.settings.data_dir):
            typer.echo("The copy to intervals.icu is off (Settings → Sources → intervals.icu).")
            raise typer.Exit(1)
        client = None if dry_run else IntervalsIcuClient.from_env()
        out = plan_model.mirror(rt.engine, client, dry_run=dry_run)
    typer.echo(_json.dumps(out, indent=2, ensure_ascii=False))


@plan_app.command("rerender")
def plan_rerender(
    from_date: Annotated[str, typer.Option("--from", help="first day (YYYY-MM-DD)")],
    apply: Annotated[bool, typer.Option("--apply", help="write; without it only list")] = False,
    config: ConfigOpt = None,
) -> None:
    """Build planned sessions again with the current workout method (#142). Only sessions
    still planned, dated after today, that a template built; done sessions never change.
    Lists the changes, unless --apply. The mirror takes them to intervals.icu."""
    from datetime import date

    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import plan_model, plan_proposals, workout_rerender

    rt = _runtime(config)
    try:
        found = workout_rerender.changes(
            rt.engine,
            date.fromisoformat(from_date),
            today_in(rt.settings.timezone),
            data_dir=rt.settings.data_dir,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    for change in found["changes"]:
        console.print(f"{change['date']} {change['name']} ({change['session_id']})")
    console.print(
        f"{len(found['changes'])} to change, {found['unchanged']} unchanged, "
        f"{found['not_from_a_template']} not from a template "
        f"(method v{found['method']['version']})"
    )
    if not apply or not found["changes"]:
        return
    reason = f"rebuilt with workout method v{found['method']['version']}"
    for change in found["changes"]:
        plan_proposals.execute(
            rt.engine,
            "vibesynergy_plan_session_set",
            {k: change[k] for k in ("date", "name", "description", "sport", "session_id")}
            | {"template": change["template"]},
            author="cli",
            reason=reason,
        )
    plan_model.mirror_soon(rt.jobs)
    console.print(f"Written: {len(found['changes'])}")


@plan_app.command("garmin-compare")
def plan_garmin_compare(
    days: Annotated[
        int | None, typer.Option(help="days ahead, from today (default: the plan horizon)")
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Per planned session: is intervals.icu's copy on the Garmin, and VibeSynergy's."""
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.portal import prefs
    from vibesynergy.query import horizon

    rt = _runtime(config)
    days = days or prefs.horizon_days(rt.settings.data_dir)
    table = Table("date", "sport", "session", "intervals.icu", "VibeSynergy", "also on Garmin")
    for row in horizon.compare(rt.engine, today_in(rt.settings.timezone), days):
        table.add_row(
            row["date"],
            row["sport"] or "",
            row["title"][:40],
            "yes" if row["intervals"] else "-",
            "yes" if row["vibesynergy"] else "-",
            ", ".join(o[:30] for o in row["other"]),
        )
    console.print(table)


@plan_app.command("garmin")
def plan_garmin(
    sports: Annotated[list[str] | None, typer.Argument(help="swim run ride, or 'off'")] = None,
    config: ConfigOpt = None,
) -> None:
    """Which sports VibeSynergy delivers to Garmin itself. Without arguments: show."""
    from vibesynergy.portal import prefs

    rt = _runtime(config)
    if sports:
        chosen = [] if sports == ["off"] else sports
        prefs.save(rt.settings.data_dir, {"garmin_delivery": chosen or None})
    typer.echo(", ".join(prefs.load(rt.settings.data_dir).get("garmin_delivery") or []) or "off")


@load_app.command("show")
def load_show(
    days: Annotated[int, typer.Option(help="how many days back")] = 14,
    config: ConfigOpt = None,
) -> None:
    """VibeSynergy's load per activity and how it was counted (power, pace or heart rate)."""
    import datetime as _dt

    from vibesynergy.core.timeutil import Window, today_in
    from vibesynergy.query import training

    rt = _runtime(config)
    # The user's calendar day, not the server's: a UTC host just after local midnight is
    # still on the other date (#686 U04).
    end = today_in(rt.settings.timezone)
    window = Window(end - _dt.timedelta(days=days - 1), end)
    items = training.activity_loads(rt.engine, window, rt.settings.athlete, parquet=rt.parquet)
    for item in sorted(items, key=lambda x: (x["date"], x["id"])):
        typer.echo(f"{item['date']} {item['family']:6} {item['load']:6.1f} {item['method']}")


@kb_app.command("seed-prompts")
def kb_seed_prompts(
    directory: Annotated[
        Path | None, typer.Option("--dir", help="Folder with morning.md, evening.md, …")
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Copy the routine prompts (docs/coach-prompts) into the knowledge base. Safe to repeat:
    a prompt edited since is kept, because the knowledge base is the live source."""
    from vibesynergy.query import coach_prompts

    rt = _runtime(config)
    for row in coach_prompts.seed(
        rt.engine, directory, overlay=coach_prompts.overlay_dir(rt.settings)
    ):
        version = f" v{row['version']}" if row["version"] else ""
        console.print(f"{row['job']}: {row['action']} ({row['slug']}{version})")


@kb_app.command("sync")
def kb_sync(
    apply: Annotated[
        bool, typer.Option("--apply", help="Write; without it, only say what would happen.")
    ] = False,
    take: Annotated[
        list[str] | None,
        typer.Option("--take", help="Slug that gets the seed over the install's own edits."),
    ] = None,
    adopt: Annotated[
        list[str] | None,
        typer.Option("--adopt", help="Slug whose own text is kept; the seed becomes its base."),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Bring the product knowledge base (docs/kb/seeds.toml) to this install (#331). A
    three-way merge: the install's own edits are kept and a conflict is named, never
    overwritten. Every write is a version with undo in the change log."""
    from vibesynergy.query import kb_seeds

    rt = _runtime(config)
    try:
        report = kb_seeds.sync(rt.engine, apply=apply, take=take or (), adopt=adopt or ())
    except kb_seeds.SeedError as exc:
        raise typer.BadParameter(str(exc)) from exc
    for row in report["results"]:
        parts = "; ".join(row.get("parts") or ([row["reason"]] if row.get("reason") else []))
        console.print(f"{row['slug']}: {row['action']}" + (f" ({parts})" if parts else ""))
    counts = ", ".join(f"{k} {v}" for k, v in sorted(report["counts"].items()))
    console.print(("Applied: " if apply else "Dry run (use --apply to write): ") + counts)
    if report["index"] == "stale":
        console.print("Search index: out of date; --apply rebuilds it")
    elif report["index"] == "rebuilt":
        console.print("Search index: rebuilt")
    problems = kb_seeds.problems(report)
    if problems:
        console.print(
            "\n".join([f"{kb_seeds.NOT_UPDATED}:", *problems]), style="bold red", markup=False
        )
        raise typer.Exit(1)


@kb_app.command("check-seeds")
def kb_check_seeds(config: ConfigOpt = None) -> None:
    """The privacy lint of the product seeds: this install's personal markers
    ([knowledge] private_markers) and generic checks. Exits 1 on a finding."""
    from vibesynergy.query import kb_seeds, knowledge

    rt = _runtime(config, require_schema=False)
    found = kb_seeds.privacy_findings(knowledge.private_markers(rt.settings))
    for item in found:
        console.print(f"{item['slug']} [{item['where']}] {item['check']}: {item['found']}")
    if found:
        raise typer.Exit(1)
    console.print("The product seeds hold nothing personal.")


@plan_app.command("mobility")
def plan_mobility(
    state: Annotated[str, typer.Argument(help="on or off")],
    config: ConfigOpt = None,
) -> None:
    """Mobility on or off in the plan builder's settings (#126), keeping every other choice.
    Values not chosen in the builder (sessions per week, minutes, placement) follow the
    workout method in the knowledge base, and each revision names them. The plan changes
    at the next revision, not here."""
    from vibesynergy.query import plan_builder, workout_method

    if state not in ("on", "off"):
        raise typer.BadParameter("on or off")
    rt = _runtime(config)
    stored = plan_builder.switch_mobility(rt.settings.data_dir, state == "on")
    defaults = plan_builder.mobility_defaults(workout_method.load(rt.engine))
    used = {k: stored.get(k, (defaults or {}).get(k)) for k in plan_builder.MOBILITY_KEYS}
    console.print(f"Mobility {state}: {used}")
    if stored.get("on") and defaults is None:
        console.print(
            "The workout method has no [mobility] rules yet: the builder makes no mobility "
            "sessions until the knowledge base has them."
        )


@plan_app.command("core")
def plan_core(
    state: Annotated[str, typer.Argument(help="on or off")],
    config: ConfigOpt = None,
) -> None:
    """Core and stability on or off in the plan builder's settings (#250), keeping every
    other choice. Values not chosen in the builder follow the workout method's [core]
    defaults, and each revision names them. The plan changes at the next revision."""
    from vibesynergy.query import plan_builder, workout_method

    if state not in ("on", "off"):
        raise typer.BadParameter("on or off")
    rt = _runtime(config)
    stored = plan_builder.switch_core(rt.settings.data_dir, state == "on")
    defaults = plan_builder.core_defaults(workout_method.load(rt.engine))
    used = {k: stored.get(k, (defaults or {}).get(k)) for k in plan_builder.CORE_KEYS}
    console.print(f"Core and stability {state}: {used}")
    if stored.get("on") and defaults is None:
        console.print(
            "The workout method has no [core] rules yet: the builder makes no core sessions "
            "until the knowledge base has them."
        )


@plan_app.command("audit")
def plan_audit_cmd(
    full: Annotated[
        bool, typer.Option("--full", help="the larger seeded sample, not only the fast set")
    ] = False,
    method: Annotated[
        str | None, typer.Option("--method", help="only this method (its id, e.g. polarised)")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="the report as JSON")] = False,
    sample: Annotated[int, typer.Option(min=1, help="cases in the --full sample")] = 400,
    revisions: Annotated[
        bool, typer.Option("--revisions/--no-revisions", help="also the revision checks")
    ] = True,
    against: Annotated[
        Path | None,
        typer.Option(
            "--against",
            help="an earlier --json report: add what it resolved, made worse or newly failed",
        ),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Audit the plan builder (#290): build seasons for an option matrix of made-up athletes
    with the installed knowledge base and check every invariant. The installed database is
    only read (SQLite read-only); the seasons are built in a scratch copy of the KB under
    the user cache folder, removed afterwards. Nothing is written to your plan."""
    import sys

    from vibesynergy.core.config import ConfigError, load_settings
    from vibesynergy.query import plan_audit, plan_methods

    try:
        settings = load_settings(config)
    except ConfigError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if not settings.db_path.exists():
        _fail(f"No database at {settings.db_path}.")
    earlier = None
    if against is not None:
        import json

        try:
            earlier = json.loads(against.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise typer.BadParameter(f"{against} is not a plan audit --json report") from exc
        if not plan_audit.comparable(earlier):
            raise typer.BadParameter(
                f"{against} has no results per case to compare with: it is not a plan audit "
                "--json report, or an older version made it. Make it again with this version "
                "(vibesynergy plan audit --json)."
            )
    articles = plan_audit.installed_articles(settings.db_path)
    with plan_audit.scratch(articles) as rt:
        defs = plan_methods.definitions(rt.engine)
        cases = plan_audit.full(defs, sample=sample) if full else plan_audit.fast(defs)
        if method:
            cases = [c for c in cases if c.method == method]
            if not cases:
                _fail(f"No cases for method {method!r}.")

        def progress(i: int, n: int, case: plan_audit.Case) -> None:
            if not as_json:
                sys.stderr.write(f"\r{i + 1}/{n} {case.id[:60]:<60}")
                sys.stderr.flush()

        outcomes = plan_audit.run(rt, cases, revisions=revisions, progress=progress)
        kb = plan_audit.kb_findings(rt)
    if not as_json:
        sys.stderr.write("\n")
    console.print(
        plan_audit.report_json(outcomes, kb, earlier)
        if as_json
        else plan_audit.report_text(outcomes, kb, earlier),
        markup=False,
        highlight=False,
        soft_wrap=True,
    )


@limits_app.command("list")
def limits_list(
    ended: Annotated[bool, typer.Option("--ended", help="ended limits too")] = False,
    config: ConfigOpt = None,
) -> None:
    """The athlete's limits: id, status, the text and how it was understood."""
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import limits

    rt = _runtime(config)
    for item in limits.listing(rt.engine, today_in(rt.settings.timezone), include_ended=ended):
        console.print(f"{item['id']} [{item['status']}] {item['text']}")
        console.print(f"    understood as: {item['understood']}")


@limits_app.command("from-memory")
def limits_from_memory(
    item_id: Annotated[str, typer.Argument(help="the coach-memory item's id")],
    apply: Annotated[
        bool, typer.Option("--apply", help="carry it out; without it only show")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Move one coach-memory item into Limits (#332), its text word for word, and retire it
    in memory (its undo stays in Coach → Memory). Without --apply it only shows what it
    would do. The plan follows like any new limit: one revision with undo."""
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import limits

    rt = _runtime(config)
    today = today_in(rt.settings.timezone)
    try:
        moved = limits.from_memory(rt.engine, item_id, author="cli", today=today, apply=apply)
    except ValueError as exc:
        _fail(str(exc))
        return
    console.print(f"memory item {item_id}: {moved['item']['text']}")
    console.print(f"understood as: {limits.understood(moved['reading'])}")
    if not moved.get("applied"):
        console.print("Nothing written. Add --apply to move it.")
        return
    followed = limits.follow(rt, moved, author="cli", today=today) or {}
    console.print(
        f"Moved to limit {moved['limit']['id']}; plan revision: {followed.get('revision')}"
        + (f" ({followed['error']})" if followed.get("error") else "")
    )
