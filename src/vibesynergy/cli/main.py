"""``vibesynergy`` command line."""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy.exc import IntegrityError

from vibesynergy import __version__
from vibesynergy.core.config import (
    ConfigError,
    default_config_path,
    detect_timezone,
    load_settings,
    write_default_config,
)
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import Window, today_in
from vibesynergy.runtime import Runtime
from vibesynergy.sources.registry import SourceError
from vibesynergy.store import db
from vibesynergy.sync.engine import DatasetResult

app = typer.Typer(help="VibeSynergy: Personal Health & Fitness Store.", no_args_is_help=True)
db_app = typer.Typer(help="Database maintenance.", no_args_is_help=True)
app.add_typer(db_app, name="db")
gear_app = typer.Typer(help="Bikes, shoes and their maintenance.", no_args_is_help=True)
app.add_typer(gear_app, name="gear")
import_app = typer.Typer(help="Import files: account exports, old FIT files.", no_args_is_help=True)
app.add_typer(import_app, name="import")
webhooks_app = typer.Typer(help="Instant updates from Withings and Strava.", no_args_is_help=True)
app.add_typer(webhooks_app, name="webhooks")
check_app = typer.Typer(help="Checks of this install's setup.", no_args_is_help=True)
app.add_typer(check_app, name="check")
mcp_app = typer.Typer(help="MCP server for AI apps: run, connector address, access.")
app.add_typer(mcp_app, name="mcp")
mcp_token_app = typer.Typer(help="Personal access tokens for MCP (scripts and agents).")
mcp_app.add_typer(mcp_token_app, name="token")
tiles_app = typer.Typer(help="Map tiles cached for the portal.", no_args_is_help=True)
app.add_typer(tiles_app, name="tiles")
coaching_app = typer.Typer(help="Coaching activity classification.", no_args_is_help=True)
app.add_typer(coaching_app, name="coaching")
coach_app = typer.Typer(help="The AI coach in VibeSynergy (Coach via API).", no_args_is_help=True)
app.add_typer(coach_app, name="coach")
coach_redo_app = typer.Typer(help="Make a coach output again.", no_args_is_help=True)
coach_app.add_typer(coach_redo_app, name="redo")
kb_app = typer.Typer(help="Coach knowledge base.", no_args_is_help=True)
app.add_typer(kb_app, name="kb")
plan_app = typer.Typer(help="The training plan as VibeSynergy's own model.", no_args_is_help=True)
app.add_typer(plan_app, name="plan")
load_app = typer.Typer(help="VibeSynergy's own training load.", no_args_is_help=True)
app.add_typer(load_app, name="load")
limits_app = typer.Typer(
    help="Limits: what the athlete trains around (#332).", no_args_is_help=True
)
app.add_typer(limits_app, name="limits")
jobs_app = typer.Typer(
    help="The job queue: recent jobs, releasing a stuck one, and pruning old ones."
)
app.add_typer(jobs_app, name="jobs")
secrets_app = typer.Typer(help="The credential store.", no_args_is_help=True)
app.add_typer(secrets_app, name="secrets")
service_app = typer.Typer(
    help="Your own sign-in service (OpenID Connect) as an extra way to log in.",
    no_args_is_help=True,
)
app.add_typer(service_app, name="sign-in-service")
support_app = typer.Typer(help="Help with a problem in this install.", no_args_is_help=True)
app.add_typer(support_app, name="support")
console = Console()

ConfigOpt = Annotated[
    Path | None, typer.Option("--config", "-c", help="Config file (default: VIBESYNERGY_CONFIG).")
]


def _runtime(config: Path | None, *, require_schema: bool = True) -> Runtime:
    try:
        settings = load_settings(config)
    except ConfigError as exc:
        raise typer.BadParameter(str(exc)) from exc
    rt = Runtime.open(settings)
    if require_schema and not rt.schema_is_current():
        console.print("[red]Database schema is not current.[/] Run [bold]vibesynergy init[/].")
        raise typer.Exit(1)
    return rt


def _score_open_predictions(rt: Runtime) -> None:
    """Score forecasts whose target day is already stored. A miss does not stop startup."""
    try:
        rt.score_predictions()
    except Exception:
        logging.getLogger(__name__).exception("scoring coach predictions failed")


def _backfill_media_aliases(rt: Runtime) -> None:
    """Rows an older version inserted during a rollout get their media alias. A miss does not
    stop startup."""
    try:
        from vibesynergy.query import workout_media

        if count := workout_media.backfill_public_ids(rt.engine):
            console.print(f"Gave {count} photo(s) or video(s) their public id")
    except Exception:
        logging.getLogger(__name__).exception("media alias backfill failed")


def _fail(message: str) -> None:
    console.print(f"[red]{message}[/]")
    raise typer.Exit(1)


def _print_version(value: bool) -> None:
    if value:
        console.print(__version__)
        raise typer.Exit()


@app.callback()
def main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Debug logging.")] = False,
    show_version: Annotated[
        bool,
        typer.Option("--version", callback=_print_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@app.command()
def version(
    details: Annotated[
        bool, typer.Option("--details", help="Also show the commit and the dependency set.")
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Machine-readable, with details.")
    ] = False,
) -> None:
    """Show the installed version (with --details: the commit and a fingerprint of the
    installed dependency set, the release evidence of this install)."""
    if not (details or as_json):
        console.print(__version__)
        return
    from vibesynergy import updater

    evidence = {**updater.release_evidence(), "package_version": __version__}
    if as_json:
        typer.echo(json.dumps(evidence))
        return
    console.print(__version__)
    console.print(f"commit {str(evidence['commit'] or 'unknown')[:12]}")
    console.print(f"packages {evidence['packages']} ({evidence['packages_digest']})")


UPDATE_WAIT_MINUTES = 15  # how long `vibesynergy update` waits for a running AI coach turn


@app.command()
def update(
    check: Annotated[
        bool, typer.Option("--check", help="Only say whether an update is waiting.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask first.")] = False,
    restart: Annotated[
        bool, typer.Option(help="Restart the user service afterwards (when it runs).")
    ] = True,
    force: Annotated[
        bool, typer.Option(help="Update even while a job or an AI coach turn runs.")
    ] = False,
    no_wait: Annotated[
        bool,
        typer.Option(
            "--no-wait", help="Don't wait for a running AI coach turn; stop with a message."
        ),
    ] = False,
    rev: Annotated[
        str | None,
        typer.Option(
            "--rev",
            help="Install this commit or tag (default: the newest commit on main).",
        ),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Update a server install: install a revision, backup, migrations, restart.

    Only reinstalls the tool at the revision and upgrades the database; it never pushes,
    tags or releases anything (`vibesynergy release` does, for the maintainer)."""
    from vibesynergy import updater

    kind = updater.installed()["kind"]
    news = None
    if rev is not None:
        try:
            updater.check_rev(rev)
        except ValueError as exc:
            console.print(str(exc))
            raise typer.Exit(2) from exc
        if kind != "tool":
            console.print(updater.how(kind) or "This install can't update itself.")
            raise typer.Exit(1)
        console.print(f"Installing {rev}.")
    else:
        news = updater.check()
    if rev is None and news is None:
        console.print(updater.how(kind) or "Can't reach GitHub to check for updates.")
        raise typer.Exit(1 if kind in ("tool", "container") else 0)
    if news is not None:
        if not news["behind"]:
            console.print(f"Up to date ({news['latest'][:7]}).")
            return
        count = f"{news['behind']} update(s)" if news["count_known"] else "An update"
        console.print(f"{count} waiting (newest {news['latest'][:7]}).")
        for title in news["titles"]:
            console.print(f"  - {title}")
    if check:
        return
    if kind != "tool":
        console.print(updater.how(kind) or "This install can't update itself.")
        raise typer.Exit(1)
    rt = _runtime(config)
    from vibesynergy.core.user_datetime import format_user_datetime
    from vibesynergy.sync.worker import blocking_job

    # A job whose worker is gone is released first; only a live one blocks the update.
    blocker = blocking_job(rt.jobs)
    if blocker and not force:
        since = (
            f", running since {format_user_datetime(blocker['started_at'], rt.settings.timezone)}"
            if blocker["started_at"]
            else ""
        )
        from vibesynergy.sync.worker import owner_is_remote

        if owner_is_remote(blocker["locked_by"]):
            console.print(
                f"A job is running (#{blocker['id']}, {blocker['kind']}{since}) that belongs to "
                "a worker on another machine, so it cannot be checked from here. If that "
                f"worker is gone, release it with `vibesynergy jobs release {blocker['id']}` "
                "(or use --force)."
            )
        else:
            console.print(
                f"A job is running (#{blocker['id']}, {blocker['kind']}{since}); "
                "try again when it has finished (or use --force)."
            )
        raise typer.Exit(1)
    from vibesynergy.coach_runner import restart as coach_restart

    # A running AI coach turn (chat, chat function, scheduled run) would be cut off by the
    # restart (#422); one whose process is gone does not count.
    turns = [] if force else coach_restart.busy(rt.engine)
    working = coach_restart.describe(turns[0], rt.settings.timezone) if turns else ""
    if turns and no_wait:
        console.print(
            f"The AI coach is working ({working}); try again when it has finished (or use --force)."
        )
        raise typer.Exit(1)
    if not yes and not typer.confirm("Back up the database and update now?", default=True):
        raise typer.Exit(0)
    if turns:
        console.print(
            f"The AI coach is working ({working}); waiting up to "
            f"{UPDATE_WAIT_MINUTES} minutes for it to finish.",
            soft_wrap=True,
        )
        if not coach_restart.wait_idle(rt.engine, UPDATE_WAIT_MINUTES * 60):
            console.print(
                "The AI coach is still working; try again when it has finished (or use --force)."
            )
            raise typer.Exit(1)
    try:
        record = updater.run(rt.settings, restart=restart, say=console.print, rev=rev)
    except ValueError as exc:
        console.print(str(exc))
        raise typer.Exit(1) from exc
    raise typer.Exit(0 if record["result"] == "ok" else 1)


@app.command()
def release(
    url: Annotated[
        str | None, typer.Option("--url", help="Repository URL (default: installed repository).")
    ] = None,
    urgent: Annotated[
        bool,
        typer.Option("--urgent", help="Make a new version even when today has one."),
    ] = False,
) -> None:
    """Maintainer only: make the release for `main` (commit, tag and push to GitHub, #140).

    Needs push rights to the repository. A server update never does this."""
    from vibesynergy import cut_release, updater
    from vibesynergy.core.timeutil import today_in

    def say(message: str) -> None:
        console.print(message, markup=False)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a") as stream:
                stream.write(message + "\n\n")

    made = cut_release.cut(
        url or updater.installed()["url"],
        today=today_in(detect_timezone()),
        say=say,
        urgent=urgent,
    )
    if made is None:
        raise typer.Exit(1)
    if not made["new"]:
        say("No new release made; main already has a release or today has one.")
    say(f"{made['from']} → {made['to']}")
    for item in made["items"]:
        say(f"- {item}")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a") as stream:
            stream.write(f"new={str(made['new']).lower()}\nversion={made['to']}\n")


@app.command()
def init(
    email: Annotated[
        str | None,
        typer.Option(help="Your email address: the account, and where its first login link goes."),
    ] = None,
    demo: Annotated[
        bool, typer.Option("--demo", help="Turn on the demo source (synthetic data, no account).")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Create the config file (if missing), data directories, database schema and account."""
    path = config or default_config_path()
    if not path.exists():
        write_default_config(path, detect_timezone())
        console.print(f"Created config {path}")
    if demo:
        from vibesynergy.core import config_edit

        config_edit.apply_changes(path, {"sources": {"demo": {"enabled": True}}})
        console.print("Demo source on: `vibesynergy sync demo` fills in synthetic data.")
    rt = _runtime(path, require_schema=False)
    for directory in (rt.settings.data_dir, rt.settings.blob_dir, rt.settings.db_path.parent):
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)
    rt.migrate()
    _count_gear_once(rt, upgraded=False)
    console.print(f"Data directory {rt.settings.data_dir}")
    console.print(f"Database schema at revision {db.current_revision(rt.engine)}")
    from vibesynergy.query import kb_seeds

    # The product knowledge base (#331): a new install gets every seed article. On an
    # existing one this only adds what is missing; `vibesynergy kb sync` does the rest.
    report = kb_seeds.sync(rt.engine, create_only=True)
    counts = report["counts"]
    console.print(
        "Knowledge base (only missing articles are written here; `db upgrade` also "
        "updates unedited ones, `vibesynergy kb sync` the rest): "
        + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    )
    _warn_kb_not_updated(kb_seeds.problems(report))
    from vibesynergy.query import auth

    if email and auth.account(rt.engine) is None:
        acc = auth.create_account(rt.engine, email)
        _first_link(rt, acc, "Account created for")
    elif auth.account(rt.engine) is None:
        console.print("No account yet: run `vibesynergy init --email you@example.com`.")


def _portal_base(rt) -> str:
    """Where the portal is opened: the canonical address when one is set (``[server]
    canonical_url`` or a ``[portal] hosts`` domain), else this machine. Not the tailnet
    name: the command runs on the server, where this machine always works."""
    from vibesynergy.portal.app import portal_port
    from vibesynergy.portal.hosts import LOCAL_HOSTS, canonical_url

    settings = rt.settings
    own = settings.server.get("canonical_url") or any(
        str(h).strip().lower() not in {*LOCAL_HOSTS, ""} for h in settings.portal.get("hosts", [])
    )
    base = canonical_url(settings) if own else None
    return base or f"http://127.0.0.1:{portal_port(settings)}"


def _first_link(rt, acc: dict, what: str) -> None:
    """A login link (24 hours) on the screen, and by mail when mail is set up."""
    from vibesynergy import mailer
    from vibesynergy.query import auth

    token = auth.issue_token(rt.engine, acc["id"], "setup", auth.SETUP_TTL)
    url = f"{_portal_base(rt)}/login#link={token}"
    console.print(f"{what} {acc['email']}. Open this link once, within 24 hours, to log in:")
    console.print(url, soft_wrap=True)
    if mailer.configured(rt.settings):
        try:
            mailer.send(
                rt.settings,
                acc["email"],
                "Log in to VibeSynergy",
                f"Open this link once, within 24 hours, to log in and choose a password:\n\n{url}",
            )
            console.print("The link was also mailed.")
        except mailer.MailError as exc:
            console.print(f"Mailing the link failed: {exc}")


@app.command("login-link")
def login_link(config: ConfigOpt = None) -> None:
    """A new one-time login link for the account (when you cannot log in)."""
    from vibesynergy.query import auth

    rt = _runtime(config)
    acc = auth.account(rt.engine)
    if acc is None:
        console.print("No account yet: run `vibesynergy init --email you@example.com`.")
        raise typer.Exit(1)
    _first_link(rt, acc, "Login link for")


@app.command("password-reset")
def password_reset(
    show: Annotated[
        bool, typer.Option("--show", help="Print the link here as well as mailing it.")
    ] = False,
    reset_mfa: Annotated[
        bool,
        typer.Option(
            "--reset-mfa",
            help="Also turn the second step off, remove every passkey, disconnect your own "
            "sign-in service and log out every device "
            "at once (lost phone and backup codes); set them up again after logging in. "
            "Without it the second step is still asked after the new password, and passkeys "
            "keep working.",
        ),
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """A one-time link (15 minutes) to choose a new password without the old one.

    Also clears the login lockout. Shell access on this machine is the proof that you own the
    account: this is not reachable from the portal or from an AI app.
    """
    from vibesynergy import mailer
    from vibesynergy.query import auth, openid_sign_in, passkey

    rt = _runtime(config)
    acc = auth.account(rt.engine)
    if acc is None:
        console.print("No account yet: run `vibesynergy init --email you@example.com`.")
        raise typer.Exit(1)
    auth.clear_lockout(rt.engine, acc["email"])
    if reset_mfa and auth.methods(acc):
        auth.reset_mfa(rt.engine, rt.settings, acc["id"])  # off, secret and codes gone
        auth.audit(rt.engine, "auth.mfa.off", "cli", actor="cli")
        console.print("The second step is off: set it up again in Settings → Account.")
    keys = len(passkey.passkeys(rt.engine, acc["id"]))
    if reset_mfa:
        # Now, not when the link is used: a thief with an open session must not be able to
        # add a passkey in between. A passkey is a full way in, so they all go too.
        ended = auth.end_all_sessions(rt.engine, acc["id"])
        passkey.end_ceremonies(rt.engine)
        auth.audit(rt.engine, "auth.logout_all", "cli", actor="cli")
        console.print(f"Every device is logged out ({ended} sessions).")
        if keys:
            passkey.remove_all(rt.engine, acc["id"])
            auth.audit(rt.engine, "auth.passkey.remove", "cli", actor="cli")
            console.print(
                f"Every passkey is removed ({keys}): add them again in Settings → Account."
            )
        if openid_sign_in.forget(rt.engine, rt.settings):
            auth.audit(rt.engine, "auth.service.remove", "cli", actor="cli")
            console.print(
                "Your sign-in service is disconnected: connect it again in Settings → Account."
            )
    token = auth.issue_token(rt.engine, acc["id"], "reset", auth.LINK_TTL)
    url = f"{_portal_base(rt)}/login#reset={token}"
    auth.audit(rt.engine, "auth.reset.cli", "cli", actor="cli")
    console.print("The login lockout is cleared.")
    mailed = False
    if mailer.configured(rt.settings):
        try:
            mailer.send(
                rt.settings,
                acc["email"],
                "New password for VibeSynergy",
                f"Choose a new password with this link (15 minutes, once):\n\n{url}",
            )
            mailed = True
            console.print(f"The reset link was mailed to {acc['email']}.")
        except mailer.MailError as exc:
            console.print(f"Mailing the link failed: {exc}")
    if show or not mailed:
        console.print("Open this link once, within 15 minutes, to choose a new password:")
        console.print(url, soft_wrap=True)
    if auth.methods(acc) and not reset_mfa:
        console.print("The second step stays on: you will be asked for it after the new password.")
    if keys and not reset_mfa:
        console.print(
            f"Your {keys} passkey(s) keep working and still log in without the password. Lost a "
            "device or think someone else has one? Run again with --reset-mfa to remove them all."
        )


@service_app.command("set")
def sign_in_service_set(
    issuer: Annotated[str, typer.Option(help="Address of the service, https://<name>.")],
    client_id: Annotated[str, typer.Option(help="The client ID the service gave this app.")],
    name: Annotated[str, typer.Option(help='The name on the button: "Log in with <name>".')],
    secret_file: Annotated[
        Path | None,
        typer.Option(help="A file with the client secret; without it you are asked for it."),
    ] = None,
    strong: Annotated[
        list[str] | None,
        typer.Option(
            help="An `acr` value that means a strong sign-in there (a passkey or a second step): "
            "it replaces the second step here. Repeat for more; without it the second step is "
            "always asked when it is on."
        ),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Offer your own sign-in service (OpenID Connect) as an extra way to log in.

    The other ways keep working. Afterwards connect your account in Settings → Account.
    """
    from vibesynergy.query import auth, openid_sign_in

    rt = _runtime(config)
    secret = (
        secret_file.read_text() if secret_file else typer.prompt("Client secret", hide_input=True)
    )
    try:
        openid_sign_in.configure(
            rt.engine, rt.settings, issuer, client_id, secret, name, tuple(strong or ())
        )
    except ValueError as exc:
        console.print(str(exc))
        raise typer.Exit(1) from None
    auth.audit(rt.engine, "auth.service.set", "cli", actor="cli")
    sign_in_service_status(config)


@service_app.command("status")
def sign_in_service_status(config: ConfigOpt = None) -> None:
    """Which service is set, and the addresses to register there (never the secret)."""
    from vibesynergy.query import openid_sign_in

    rt = _runtime(config)
    found = openid_sign_in.service(rt.settings)
    if found is None:
        console.print("No sign-in service is set: this way to log in is off.")
    else:
        console.print(f"{found.name}: {found.issuer} (client {found.client_id})", soft_wrap=True)
    if known := openid_sign_in.addresses(rt.settings):
        console.print(f"Return address:   {known[0]}", soft_wrap=True)
        console.print(f"Sign-out address: {known[1]}", soft_wrap=True)
    else:
        console.print("The portal has no address of its own yet ([server] canonical_url).")


@service_app.command("off")
def sign_in_service_off(config: ConfigOpt = None) -> None:
    """Stop offering the service. Sessions that came through it end; the other ways stay."""
    from vibesynergy.query import auth, openid_sign_in

    rt = _runtime(config)
    openid_sign_in.switch_off(rt.engine, rt.settings)
    auth.audit(rt.engine, "auth.service.off", "cli", actor="cli")
    console.print("The sign-in service is off. Log in with your password, a link or a passkey.")


def _seconds(value: float | None) -> str:
    return f"{value:.0f}s" if value is not None else "—"


@app.command()
def latency(config: ConfigOpt = None, limit: int = 20) -> None:
    """List recent workouts and passive finish-to-dashboard delivery times."""
    from vibesynergy.query import latency as latency_q

    rt = _runtime(config)
    table = Table(
        "source",
        "id",
        "finished",
        "notice",
        "fetched",
        "processed",
        "dashboard",
        "vibesynergy",
        "total",
    )
    for item in latency_q.recent(rt.engine, limit):
        delays = item["delays_s"]
        table.add_row(
            item["source"],
            item["source_id"],
            item["finished_at"] or "—",
            item["received_at"] or "—",
            item["fetched_at"] or "—",
            item["processed_at"] or "—",
            item["dashboard_at"] or "—",
            _seconds(delays.get("vibesynergy_s")),
            _seconds(delays.get("total_s")),
        )
    console.print(table)
    console.print(
        "vibesynergy: webhook receipt → activity available. "
        "total: workout finish → first dashboard query. "
        "Provider upload before the webhook is outside VibeSynergy. — means not observed."
    )
    rt.close()


@app.command()
def status(config: ConfigOpt = None) -> None:
    """Show configuration, sources, sync state, archive size and jobs."""
    rt = _runtime(config)
    s = rt.settings
    console.print(f"[bold]VibeSynergy {__version__}[/]")
    console.print(f"config   {s.config_path}")
    console.print(f"data     {s.data_dir}")
    console.print(f"schema   {db.current_revision(rt.engine)}")
    console.print(f"timezone {s.timezone}, units {s.units}")

    sources = Table("source", "enabled", "datasets", title="Sources", title_justify="left")
    for sid, cls in rt.registry.available().items():
        enabled = sid in rt.registry.enabled_ids()
        specs = rt.registry.get(sid, require_enabled=False).datasets()
        names = ", ".join(d.name for d in specs) if len(specs) <= 4 else f"{len(specs)} datasets"
        sources.add_row(f"{sid} ({cls.name})", "yes" if enabled else "no", names)
    console.print(sources)

    states = Table(
        "dataset", "synced", "last success", "error", title="Sync state", title_justify="left"
    )
    for st in rt.sync.states():
        synced = f"{st['synced_from']}..{st['synced_until']}" if st["synced_until"] else "-"
        states.add_row(
            f"{st['source']}.{st['dataset']}",
            synced,
            _fmt_time(st["last_success_at"]),
            (st["last_error"] or "")[:60],
        )
    console.print(states)

    raw = Table(
        "dataset",
        "items",
        "versions",
        "size",
        "map errors",
        title="Raw archive",
        title_justify="left",
    )
    for r in rt.raw.stats():
        raw.add_row(
            f"{r['source']}.{r['dataset']}",
            str(r["items"]),
            str(r["versions"]),
            _fmt_bytes(r["bytes"] or 0),
            str(r["errors"]),
        )
    console.print(raw)

    from vibesynergy import history

    runs = history.fills(rt)
    if runs:
        fills = Table("#", "source", "period", "status", "progress", title="History fills")
        for f in runs[:10]:
            period = f"{f['start']}..{f['end']}" if f["method"] == "api" else f["file"] or ""
            progress = f"{f['done']}/{f['total']} months" if f["total"] else ""
            fills.add_row(str(f["id"]), f["name"], period[-40:], f["status"], progress)
        console.print(fills)

    counts = rt.jobs.counts()
    console.print(
        "jobs     " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none")
    )


@app.command()
def sources(config: ConfigOpt = None) -> None:
    """List available source plugins and their datasets."""
    rt = _runtime(config, require_schema=False)
    table = Table("source", "dataset", "kind", "description")
    for sid in rt.registry.available():
        for spec in rt.registry.get(sid, require_enabled=False).datasets():
            table.add_row(sid, spec.name, spec.kind.value, spec.description)
    console.print(table)


@app.command()
def sync(
    source: Annotated[str | None, typer.Argument(help="Source id; default: all enabled.")] = None,
    dataset: Annotated[list[str] | None, typer.Option("--dataset", "-d")] = None,
    start: Annotated[str | None, typer.Option(help="First date (YYYY-MM-DD).")] = None,
    end: Annotated[str | None, typer.Option(help="Last date (default today).")] = None,
    days: Annotated[int | None, typer.Option(help="Last N days, instead of start/end.")] = None,
    queue: Annotated[
        bool, typer.Option(help="Enqueue for the worker instead of running now.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Collect data. Without a date range: incremental since the last sync."""
    rt = _runtime(config)
    window = _window(rt, start, end, days)
    if window:
        from vibesynergy import history as _history

        for sid in [source] if source else rt.registry.enabled_ids():
            if reason := _history.api_history_refused(
                sid, window.start, today_in(rt.settings.timezone)
            ):
                _fail(reason)
    source_ids = [source] if source else rt.registry.enabled_ids()
    if not source_ids:
        _fail("No sources enabled. Enable one under [sources.<id>] in the config file.")
    if dataset and len(source_ids) != 1:
        _fail("--dataset needs a single source.")

    if queue:
        for sid in source_ids:
            for ds in dataset or [None]:
                payload = {"source": sid, "dataset": ds, "window": str(window) if window else None}
                job_id = rt.jobs.enqueue("sync", payload, dedupe_key=f"sync:{sid}:{ds}:{window}")
                console.print(
                    f"queued {sid}.{ds or '*'}: "
                    + (f"job {job_id}" if job_id else "already queued")
                )
        return

    failed = False
    results: list[DatasetResult] = []
    for sid in source_ids:
        try:
            results.extend(rt.sync.sync(sid, dataset, window))
        except (SourceError, KeyError) as exc:
            _fail(str(exc))
    failed = _print_results(results)
    if failed:
        raise typer.Exit(1)


@app.command()
def backfill(
    source: Annotated[str, typer.Argument(help="Source id.")],
    start: Annotated[str, typer.Option(help="First date (YYYY-MM-DD).")],
    end: Annotated[str | None, typer.Option(help="Last date (default today).")] = None,
    dataset: Annotated[list[str] | None, typer.Option("--dataset", "-d")] = None,
    background: Annotated[
        bool,
        typer.Option(
            help="Let the service fill it (resumes after restarts, waits out rate limits; "
            "progress on Settings → Sources → Status) instead of running here."
        ),
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Collect history month by month, oldest first, so progress is kept if it stops.

    Re-running is cheap: unchanged items create no new versions and original files are
    not downloaded again. Stops when every dataset of a month fails (login or rate limit).
    """
    rt = _runtime(config)
    window = _window(rt, start, end, None)
    assert window is not None
    from vibesynergy import history as _history

    if reason := _history.api_history_refused(source, window.start, today_in(rt.settings.timezone)):
        _fail(reason)
    if background:
        from vibesynergy import history

        try:
            fill = history.start_api(
                rt,
                source,
                window.start,
                window.end,
                today=today_in(rt.settings.timezone),
                datasets=dataset or None,
            )
        except (ValueError, SourceError) as exc:
            _fail(str(exc))
        console.print(
            f"Filling {source} from {fill['start']} to {fill['end']} ({fill['total']} months) "
            "in the background; follow it on Settings → Sources → Status or with "
            "`vibesynergy status`."
        )
        return
    try:
        specs = (
            [rt.registry.get(source).dataset(d) for d in dataset]
            if dataset
            else rt.registry.get(source).sync_datasets()
        )
    except (SourceError, KeyError) as exc:
        _fail(str(exc))
    history = [s for s in specs if s.kind.value != "snapshot"]
    for month in window.months():
        chunk = Window(max(month.start, window.start), min(month.end, window.end))
        results = rt.sync.sync(source, [s.name for s in history], chunk)
        errors = sum(r.error is not None for r in results)
        new = sum(r.new_versions for r in results)
        console.print(f"{chunk}: {len(results) - errors} ok, {errors} failed, {new} new items")
        if results and errors == len(results):
            _print_results(results)
            _fail("Every dataset failed; stopping. Fix the error and re-run the same command.")


@app.command()
def auth(source: str, config: ConfigOpt = None) -> None:
    """Log in to a source; only tokens are stored (under the config directory)."""
    if source == "caldav":
        # Integration setup goes through the portal, never the shell: nothing is prompted.
        _fail("iCal / CalDAV calendars are set up in the portal: Settings → Sources → Calendar.")
    rt = _runtime(config, require_schema=False)
    try:
        rt.registry.get(source, require_enabled=False).authenticate()
    except SourceError as exc:
        _fail(str(exc))
    console.print(f"Logged in to {source}.")
    _offer_history(rt, source)


def _say(text: str, *_counts: int | None) -> None:
    """A progress line (imports also pass done and total, which are for pages)."""
    console.print(text)


def _offer_history(rt: Runtime, source: str) -> None:
    """After a first login: offer to fill the source's history in the background."""
    from vibesynergy import history

    if not sys.stdin.isatty() or not rt.schema_is_current() or source in history.API_HISTORY_OFF:
        return
    try:
        if source not in rt.registry.enabled_ids() or any(
            f["source"] == source for f in history.fills(rt)
        ):
            return
        today = today_in(rt.settings.timezone)
        offer = history.suggest(rt, source, today)
    except Exception:  # an offer only; the login itself worked
        return
    if offer is None:
        return
    question = (
        f"Fill {source}'s history from {offer['start']} to {offer['end']} "
        f"({offer['months']} months) in the background?"
    )
    if typer.confirm(question, default=True):
        fill = history.start_api(
            rt,
            source,
            date.fromisoformat(offer["start"]),
            date.fromisoformat(offer["end"]),
            today=today,
        )
        console.print(
            f"Started (run {fill['id']}); the service fetches it month by month. "
            "Follow it on Settings → Sources → Status, or change the period there."
        )


@import_app.command("garmin-export")
def import_garmin_export(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Export zip.")],
    config: ConfigOpt = None,
) -> None:
    """Import the Garmin account data export zip (all files; FIT files by content)."""
    from vibesynergy import imports

    rt = _runtime(config)
    results = imports.import_garmin_export(rt, path, progress=_say)
    if _print_results(results):
        raise typer.Exit(1)


@import_app.command("strava-export")
def import_strava_export(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Archive zip.")],
    config: ConfigOpt = None,
) -> None:
    """Import the Strava account archive zip (activities.csv and the original files)."""
    from vibesynergy import imports

    rt = _runtime(config)
    try:
        results = imports.import_strava_export(rt, path, progress=_say)
    except ValueError as exc:
        _fail(str(exc))
    if _print_results(results):
        raise typer.Exit(1)


@import_app.command("files")
def import_files(
    path: Annotated[
        Path, typer.Argument(exists=True, help="A FIT, GPX or TCX file, a zip or a directory.")
    ],
    config: ConfigOpt = None,
) -> None:
    """Import FIT, GPX and TCX files (e.g. from old head units or another app); files
    already archived are skipped."""
    from vibesynergy import imports

    rt = _runtime(config)
    if _print_results(imports.import_files(rt, path, progress=_say)):
        raise typer.Exit(1)


def _move_icu_key_from_env(rt) -> None:
    """One-time step: the intervals.icu key moves from the environment to the store."""
    from vibesynergy.sources.intervals_icu import credentials

    try:
        if credentials.migrate_from_env(rt.settings.secrets_dir):
            console.print(
                "intervals.icu: the API key from the environment is now stored encrypted; "
                "remove it from the service environment"
            )
    except Exception as exc:  # never stop the service over this
        console.print(f"intervals.icu: could not move the API key from the environment: {exc}")


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Address to listen on.")] = "127.0.0.1",
    port: Annotated[
        int | None,
        typer.Option(help="Port of the service (default: [server] port in the config)."),
    ] = None,
    worker: Annotated[bool, typer.Option(help="Run queued jobs in this process.")] = True,
    schedule: Annotated[bool, typer.Option(help="Queue periodic syncs ([schedule]).")] = True,
    portal: Annotated[
        bool, typer.Option(help="Serve the web portal on its own local port ([portal]).")
    ] = True,
    portal_host: Annotated[
        str,
        typer.Option(
            help="Address the portal listens on. 0.0.0.0 only inside a container, whose "
            "published port you bind to the host's 127.0.0.1."
        ),
    ] = "127.0.0.1",
    config: ConfigOpt = None,
) -> None:
    """Run the service: webhook receivers, the job worker, the scheduler and the portal.

    The portal listens on its own port on 127.0.0.1 (default 8447), separate from the service
    port, so only this machine (or a reverse proxy on it) reaches it.
    """
    import logging
    import os
    import threading

    import uvicorn

    from vibesynergy.api.access_log import log_config
    from vibesynergy.api.app import create_app
    from vibesynergy.cli.server import ServiceServer, keep_pages_responsive
    from vibesynergy.portal.app import create_portal_app, portal_enabled, portal_port
    from vibesynergy.sync.scheduler import Scheduler

    keep_pages_responsive()
    rt = _runtime(config)
    if port is None:
        port = rt.settings.service_port
    _score_open_predictions(rt)
    _backfill_media_aliases(rt)
    # A service the version before this one stored while `db upgrade` ran (#1227).
    _count_gear_once(rt, upgraded=False)
    _move_icu_key_from_env(rt)
    from vibesynergy.coach_runner import restart as coach_restart

    pending: list = []
    try:
        # Before the portal opens: answers the last stop cut off get their note (#422).
        pending = coach_restart.close_cut_off(rt)
    except Exception:
        logging.getLogger(__name__).exception("serve: handling cut-off AI coach turns failed")
    stop = threading.Event()
    threads = []
    portal_server = None
    if worker:
        from vibesynergy import history
        from vibesynergy.sync.worker import recover_stale_jobs

        if recovered := recover_stale_jobs(rt.jobs, startup=True):
            console.print(f"Re-queued {recovered} job(s) a previous run left running")

        if stopped := history.cancel_api_history(rt):
            console.print(f"Cancelled {stopped} Strava API history run(s); nothing is deleted")
        if resumed := history.resume_archives(rt):
            console.print(f"Continuing {resumed} archive import(s) a restart cut off")
        # Same durable queue and scheduler. Assessment, archive import and Strava
        # webhook fetches each have a lane, so none of those waits on the others.
        # A source sync that has already started still runs to completion.
        from vibesynergy.sync import lanes

        for lane in ("sync", "webhook", "archive", "coach"):
            thread = threading.Thread(
                target=rt.worker(lane=lane).run, kwargs={"stop": stop}, name=f"vibesynergy-{lane}"
            )
            lanes.register(lane, thread)
            threads.append(thread)
    if schedule:
        from vibesynergy.coach_runner import contact as coach_contact
        from vibesynergy.coach_runner import schedule as coach_schedule
        from vibesynergy.query import (
            agent_events,
            calendar_mirror,
            chat_files,
            equipment_plan,
            garmin_backup,
            garmin_rides,
            garmin_strength,
            intervals_uploads,
            kb_editorial,
            media_pull,
            media_upload,
            publication_auto,
            quote_sources,
            strava_uploads,
            text_sync,
        )

        scheduler = Scheduler(
            rt.settings,
            rt.registry,
            rt.jobs,
            # Expired and abandoned media uploads: their part files and rows (#624).
            # The sessions that came near follow what the athlete can use (#256).
            housekeeping=(
                lambda: media_upload.cleanup(rt.engine, rt.raw.blobs),
                lambda: equipment_plan.keep(rt),
                # Files of the chat that no message holds any more (#1014).
                lambda: chat_files.tidy(rt.engine, chat_files.folder(rt.settings.data_dir)),
            ),
            services={
                # New workouts to Strava and/or Garmin, when Settings → Publishing and sync
                # has "New workouts: public".
                publication_auto.JOB: lambda: publication_auto.due(rt),
                # Names, public texts and gear VS <-> Strava <-> Garmin; off until switched on.
                # The only path that writes them to Garmin and reads Strava back (#175).
                text_sync.JOB: lambda: text_sync.due(rt),
                # Photos of workouts from Strava and Garmin: read only, never written (#114).
                media_pull.JOB: lambda: media_pull.due(rt),
                # Garmin → CalDAV mirror. Off until Settings → Publishing and sync turns it on.
                calendar_mirror.JOB: lambda: calendar_mirror.due(rt),
                # Strength and pilates with exercise steps to Garmin.
                garmin_strength.JOB: lambda: garmin_strength.due(rt),
                # The athlete's own Garmin key: takes over when the normal connection fails (#907).
                garmin_backup.JOB: lambda: garmin_backup.due(rt),
                # New indoor rides from intervals.icu to Garmin, once each; off until switched on.
                garmin_rides.JOB: lambda: garmin_rides.due(rt),
                # New activities that Strava is missing, once each; off until switched on (#559).
                strava_uploads.JOB: lambda: strava_uploads.due(rt),
                # The same for intervals.icu (#559).
                intervals_uploads.JOB: lambda: intervals_uploads.due(rt),
                # Quotes from Wikiquote, Quotable and ZenQuotes when a theme runs low.
                quote_sources.JOB: lambda: quote_sources.due_service(rt),
                # Agent events: debounced activity.ready, activity.published and missed runs.
                agent_events.JOB: lambda: agent_events.due(rt),
                # API coach runner: morning, evening, weekly. Off until Coach → Settings.
                coach_schedule.SCHEDULE_JOB: lambda: coach_schedule.due(rt),
                # AI coach deliveries held outside the contact window (#119).
                coach_contact.JOB: lambda: coach_contact.due(rt),
                # Editorial fixes of the knowledge-base texts, once a day (#137).
                kb_editorial.JOB: lambda: kb_editorial.due(rt),
            },
        )
        rt.scheduler = scheduler
        scheduler_thread = threading.Thread(target=scheduler.run, args=(stop,), name="scheduler")
        from vibesynergy.sync import lanes as _lanes

        _lanes.register("scheduler", scheduler_thread)
        threads.append(scheduler_thread)
    if portal and portal_enabled(rt.settings):
        if portal_port(rt.settings) == port:
            _fail("[portal] port must differ from the service port (the Funnel forwards that).")
        portal_server = uvicorn.Server(
            uvicorn.Config(
                create_portal_app(rt),
                host=portal_host,
                port=portal_port(rt.settings),
                log_level="info",
                log_config=log_config(),
                timeout_graceful_shutdown=3,
            )
        )
        # Not the main thread, so uvicorn leaves signal handling to the main server; the
        # thread is a daemon and ends with the process.
        # On /health too: when the port is taken uvicorn ends this thread only, and the
        # service would otherwise look healthy without a portal.
        portal_thread = threading.Thread(target=portal_server.run, name="portal")
        from vibesynergy.sync import lanes as _lanes

        _lanes.register("portal", portal_thread)
        threads.append(portal_thread)
        if rt.portal_warm_up is not None:
            # The first dashboard request of a process is the slow one (#594): make it here,
            # in the background, so a visit right after a start is not.
            threads.append(threading.Thread(target=rt.portal_warm_up, name="portal-warm-up"))
        console.print(f"Portal on http://127.0.0.1:{portal_port(rt.settings)}")
    for thread in threads:
        thread.daemon = True
        thread.start()
    server = ServiceServer(
        uvicorn.Config(
            create_app(rt),
            host=host,
            port=port,
            log_level="info",
            log_config=log_config(),
            timeout_graceful_shutdown=3,
        ),
        stop,
    )
    server.portal_server = portal_server
    try:
        # A safe function turn goes on once, inside the try: a stop waits for it (#422).
        coach_restart.go_on(rt, pending)
        server.run()
    finally:
        stop.set()
        if portal_server is not None:
            portal_server.should_exit = True
        for thread in threads:
            thread.join(timeout=0.5)
        # A running AI coach turn stops at a safe point and stores what it made (#422).
        coach_restart.wait_for_turns()
        rt.close()
        if server._exit_watchdog_started and any(
            thread.is_alive() and not thread.daemon and thread is not threading.current_thread()
            for thread in threading.enumerate()
        ):
            # Python's normal interpreter exit joins AnyIO's synchronous workers.
            # The database is closed and logging is flushed before bypassing that join.
            logging.shutdown()
            os._exit(0)


@mcp_app.callback(invoke_without_command=True)
def mcp(
    ctx: typer.Context,
    url: Annotated[bool, typer.Option(help="Print the connector address instead.")] = False,
    config: ConfigOpt = None,
) -> None:
    """Run the MCP server over stdio (for local clients), or print the connector address.

    The address (--url) is safe to share: apps must be approved by logging in with your
    portal account (or with the passphrase, while there is no account).
    """
    if ctx.invoked_subcommand:
        return
    rt = _runtime(config)
    base = rt.settings.public_url or f"http://127.0.0.1:{rt.settings.service_port}"
    if url:
        if not rt.settings.public_url:
            _fail("Set [server] public_url first; OAuth needs the public address.")
        print(f"{base}/mcp")
        from vibesynergy.query import auth

        if auth.account(rt.engine) is None and not SecretStore(rt.settings.secrets_dir, "mcp").get(
            "passphrase"
        ):
            console.print(
                "[yellow]No portal account yet, so apps cannot be approved. Create it with "
                "`vibesynergy init --email …`, or set a passphrase in Settings → Sharing → "
                "Coach apps.[/]"
            )
        return
    from vibesynergy.mcp.identity import reset_connection, set_connection
    from vibesynergy.mcp.server import build_server

    _score_open_predictions(rt)
    tokens = set_connection("stdio", "user")
    try:
        build_server(rt).run("stdio")
    finally:
        reset_connection(tokens)


def _has_portal_account(rt) -> bool:
    from vibesynergy.query import auth

    try:
        return auth.account(rt.engine) is not None
    except Exception:  # no schema yet (require_schema=False): no account either
        return False


@mcp_app.command("set-passphrase")
def mcp_set_passphrase(config: ConfigOpt = None) -> None:
    """Set (or change) the passphrase that approves apps without a portal account.

    With a portal account you approve apps by logging in with it, and the passphrase is not
    used. Existing approvals stay valid either way.
    """
    import getpass

    from vibesynergy.api import oauth

    rt = _runtime(config, require_schema=False)
    if _has_portal_account(rt):
        console.print(
            "[yellow]There is a portal account: apps are approved by logging in with it, "
            "and this passphrase is not used for that.[/]"
        )
    first = getpass.getpass(f"New passphrase (at least {oauth.MIN_PASSPHRASE} characters): ")
    if getpass.getpass("Again: ") != first:
        _fail("The two entries differ; nothing changed.")
    try:
        oauth.set_passphrase(SecretStore(rt.settings.secrets_dir, "mcp"), first)
    except ValueError as exc:
        _fail(str(exc))
    console.print("Passphrase set.")


@mcp_app.command("clients")
def mcp_clients(config: ConfigOpt = None) -> None:
    """List the apps that registered, and whether they were approved or revoked."""
    from vibesynergy.api import oauth

    rt = _runtime(config)
    table = Table("client id", "name", "returns to", "registered", "approved", "revoked")
    for c in oauth.list_clients(rt.engine):
        table.add_row(
            c["client_id"],
            c["name"] or "-",
            c["redirect"],
            _fmt_time(c["created"]),
            _fmt_time(c["approved"]),
            _fmt_time(c["revoked"]),
        )
    console.print(table)


@mcp_app.command("revoke")
def mcp_revoke(client_id: str, config: ConfigOpt = None) -> None:
    """Withdraw an app's access immediately (its tokens stop working)."""
    from vibesynergy.api import oauth

    rt = _runtime(config)
    if not oauth.revoke_client(rt.engine, client_id):
        _fail(f"No active app with id {client_id}; see `vibesynergy mcp clients`.")
    console.print(f"Revoked {client_id}.")


@mcp_app.command("scopes")
def mcp_scopes(
    client_id: str,
    add: Annotated[
        list[str] | None,
        typer.Option("--add", help="Permission to add. Repeat to add more."),
    ] = None,
    remove: Annotated[
        list[str] | None,
        typer.Option("--remove", help="Permission to remove. Repeat to remove more."),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Change an approved app's permissions.

    --remove takes a permission away at once, also from its live tokens. --add only lets the
    app ask for it: you grant it when you approve the app again.
    """
    from vibesynergy.api import oauth

    rt = _runtime(config)
    try:
        result = oauth.update_oauth_client_scopes(rt.engine, client_id, add=add, remove=remove)
    except ValueError as exc:
        _fail(str(exc))
    console.print(" ".join(result["granted"]))
    asking = [scope for scope in result["offered"] if scope not in result["granted"]]
    if asking:
        console.print(
            f"It may ask for {' '.join(asking)} at its next approval. "
            "Existing tokens keep their permissions until you approve it again."
        )


@mcp_token_app.command("create")
def mcp_token_create(
    name: str,
    days: Annotated[int, typer.Option(help="30, 90 or 365 days. There is no never.")] = 90,
    scope: Annotated[
        list[str] | None,
        typer.Option("--scope", help="Permission to grant. Repeat for more than one."),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Create a personal access token. Prefer Settings → Sharing → Coach apps. Printed once."""
    from vibesynergy.api import oauth

    rt = _runtime(config)
    try:
        token = oauth.create_personal_access_token(rt.engine, name, scopes=scope, days=days)
    except ValueError as exc:
        _fail(str(exc))
    except IntegrityError:
        _fail("name already used")
    console.print(
        "Connect an AI app in the portal: Settings → Sharing → Coach apps. "
        f"This token expires in {days} days. It is shown once:"
    )
    print(token)


@mcp_token_app.command("list")
def mcp_token_list(config: ConfigOpt = None) -> None:
    """List personal access tokens (prefix only, never the full secret)."""
    from vibesynergy.api import oauth

    rt = _runtime(config)
    table = Table("name", "id", "prefix", "created", "expires", "last used", "revoked")
    for row in oauth.list_personal_access_tokens(rt.engine):
        table.add_row(
            row["display_name"] or row["name"],
            row["id"],
            row["prefix"],
            _fmt_time(row["created"]),
            _fmt_time(row["expires_at"]),
            _fmt_time(row["last_used"]),
            _fmt_time(row["revoked"]),
        )
    console.print(table)


@mcp_token_app.command("scopes")
def mcp_token_scopes(
    name: str,
    add: Annotated[
        list[str] | None,
        typer.Option("--add", help="Permission to add. Repeat to add more."),
    ] = None,
    remove: Annotated[
        list[str] | None,
        typer.Option("--remove", help="Permission to remove. Repeat to remove more."),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Change a token's permissions. The token itself stays the same."""
    from vibesynergy.api import oauth

    rt = _runtime(config)
    try:
        scopes = oauth.update_personal_access_token_scopes(rt.engine, name, add=add, remove=remove)
    except ValueError as exc:
        _fail(str(exc))
    console.print(" ".join(scopes))


@mcp_token_app.command("revoke")
def mcp_token_revoke(name_or_id: str, config: ConfigOpt = None) -> None:
    """Revoke a personal access token by name or id."""
    from vibesynergy.api import oauth

    rt = _runtime(config)
    if not oauth.revoke_personal_access_token(rt.engine, name_or_id):
        _fail(f"No active token named or id {name_or_id}; see `vibesynergy mcp token list`.")
    console.print(f"Revoked token {name_or_id}.")


def _print_results(results: list[DatasetResult]) -> bool:
    """Print a results table; returns whether anything failed."""
    table = Table("dataset", "window", "fetched", "skipped", "new", "records", "result")
    failed = False
    for r in results:
        failed |= r.error is not None
        outcome = r.error or (f"{r.normalise_errors} map errors" if r.normalise_errors else "ok")
        table.add_row(
            f"{r.source}.{r.dataset}",
            str(r.window or "-"),
            str(r.fetched),
            str(r.skipped),
            str(r.new_versions),
            str(r.records),
            outcome,
        )
    console.print(table)
    return failed


@app.command()
def normalise(
    source: str,
    dataset: Annotated[str | None, typer.Option("--dataset", "-d")] = None,
    config: ConfigOpt = None,
) -> None:
    """Rebuild canonical records from the raw archive (after a mapper change)."""
    rt = _runtime(config)
    items, errors = rt.normaliser.rebuild(source, dataset)
    console.print(f"normalised {items} raw items, {errors} errors")
    if errors:
        raise typer.Exit(1)


@app.command()
def drop(
    source: str,
    dataset: Annotated[list[str], typer.Option("--dataset", "-d")],
    config: ConfigOpt = None,
) -> None:
    """Remove a dataset's records, streams and intraday files from the database (e.g. data
    you don't want from this source). The raw archive is kept: `vibesynergy normalise` brings
    them back. Also limit `[sources.<id>] datasets` so they aren't synced again."""
    from vibesynergy.query import best_source

    rt = _runtime(config)
    known = {d.name for d in rt.registry.get(source, require_enabled=False).datasets()}
    unknown = [d for d in dataset if d not in known]
    if unknown:
        _fail(f"{source} has no dataset {', '.join(unknown)}")
    for name in dataset:
        items, rows, files = rt.normaliser.drop(source, name)
        console.print(f"{source}.{name}: {rows} records and {files} files from {items} raw items")
    stats = best_source.rebuild(rt.engine, rt.settings)
    _score_open_predictions(rt)
    console.print(f"{stats.groups} unified activities; {stats.daily_values} daily values")


@app.command()
def derive(config: ConfigOpt = None) -> None:
    """Rebuild unified activities and daily values (runs automatically after syncs)."""
    from vibesynergy.query import best_source

    rt = _runtime(config)
    stats = best_source.rebuild(rt.engine, rt.settings)
    _score_open_predictions(rt)
    from vibesynergy.query import journal

    notes = journal.import_activity_notes(rt.engine)
    console.print(
        f"{stats.activities} activities in {stats.groups} unified activities; "
        f"{stats.daily_values} daily values; {notes} activity notes updated"
    )


@app.command("data-quality")
def data_quality_cmd(
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
    limit: Annotated[int, typer.Option(help="Max rows per issue list.")] = 200,
    config: ConfigOpt = None,
) -> None:
    """Read-only audit of Strava/Garmin activity linking."""
    from vibesynergy.query import data_quality

    rt = _runtime(config)
    report = data_quality.activity_quality(rt.engine, limit=limit)
    if as_json:
        console.print_json(json.dumps(report, ensure_ascii=False, default=str))
        return
    console.print(
        f"{report['activities']} activities, {report['unified']} unified; "
        f"{report['groups_with_strava']} groups with Strava, "
        f"{report['groups_with_garmin']} with Garmin"
    )
    table = Table("issue", "count")
    table.add_row("same-source groups", str(len(report["same_source_groups"])))
    table.add_row("unlinked candidates", str(len(report["unlinked_candidates"])))
    table.add_row("suspect double counts", str(len(report["suspect_double_counts"])))
    console.print(table)
    if report["unlinked_candidates"]:
        detail = Table("a", "b", "start_gap_s", "sport")
        for row in report["unlinked_candidates"][:20]:
            detail.add_row(row["a"], row["b"], f"{row['start_gap_s']:.0f}", row["sport"])
        console.print(detail)


@app.command()
def worker(
    once: Annotated[bool, typer.Option(help="Run due jobs, then exit.")] = False,
    poll: Annotated[float, typer.Option(help="Seconds between queue checks.")] = 5.0,
    config: ConfigOpt = None,
) -> None:
    """Run queued jobs."""
    rt = _runtime(config)
    _score_open_predictions(rt)
    w = rt.worker()
    if once:
        ran = 0
        while w.run_once():
            ran += 1
        console.print(f"ran {ran} jobs")
    else:
        w.run(poll_seconds=poll)


@jobs_app.callback(invoke_without_command=True)
def jobs(
    ctx: typer.Context,
    status_filter: Annotated[str | None, typer.Option("--status")] = None,
    limit: int = 20,
    config: ConfigOpt = None,
) -> None:
    """Show recent jobs (or `vibesynergy jobs release`, `vibesynergy jobs prune`)."""
    if ctx.invoked_subcommand is not None:
        return
    rt = _runtime(config)
    table = Table("id", "kind", "status", "attempts", "payload", "error")
    for j in rt.jobs.recent(status_filter, limit):
        table.add_row(
            str(j["id"]),
            j["kind"],
            j["status"],
            f"{j['attempts']}/{j['max_attempts']}",
            str(j["payload"]),
            (j["last_error"] or "")[:60],
        )
    console.print(table)


@jobs_app.command("release")
def jobs_release(
    job_id: Annotated[int, typer.Argument(help="The id of the running job (see `jobs`).")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask to confirm.")] = False,
    force: Annotated[
        bool, typer.Option(help="Also release a job whose worker is alive on this machine.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Queue a job again that is still `running` for a worker that is gone (for example after
    the database moved to another machine). Shell access is the proof; the attempt is not used."""
    from vibesynergy.core.user_datetime import format_user_datetime
    from vibesynergy.sync.worker import _owner_alive

    rt = _runtime(config)
    found = next((j for j in rt.jobs.running() if j["id"] == job_id), None)
    if found is None:
        console.print(f"Job #{job_id} is not running, so there is nothing to release.")
        raise typer.Exit(1)
    owner = found["locked_by"]
    since = (
        format_user_datetime(found["started_at"], rt.settings.timezone)
        if found["started_at"]
        else "unknown"
    )
    console.print(f"Job #{found['id']}: {found['kind']}, owner {owner or 'none'}, since {since}")
    if _owner_alive(owner) is True and not force:
        console.print(
            "Its worker is alive on this machine; it will finish or be recovered by itself "
            "(or use --force)."
        )
        raise typer.Exit(1)
    if not yes and not typer.confirm("Is that worker gone? Queue the job again?", default=False):
        raise typer.Exit(0)
    if not rt.jobs.release_running(job_id, owner):
        console.print(f"Job #{job_id} changed in the meantime; nothing was released.")
        raise typer.Exit(1)
    console.print(f"Job #{job_id} is queued again.")


@db_app.command("upgrade")
def db_upgrade(
    backup: Annotated[
        bool, typer.Option(help="Back up the database first when a migration is pending.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Apply pending schema migrations."""
    from vibesynergy import updater

    rt = _runtime(config, require_schema=False)
    current = db.current_revision(rt.engine)
    saved = None
    if backup and current is not None and current != db.head_revision():
        saved = updater.backup_database(rt.settings.db_path, rt.settings.data_dir / "backups")
        console.print(f"Database backed up to {saved}")
    try:
        rt.migrate()
    except Exception as exc:
        # With a backup from a moment ago, go back to it: a half-applied migration cannot
        # be run again, and every retry would otherwise back up the broken state.
        rt.engine.dispose()
        try:
            if updater.restore_after_failed_migration(saved, rt.settings.db_path):
                console.print("The database is back as it was before the migration.")
        except updater.RestoreRefused as refused:
            console.print(f"[yellow]{refused}[/] The backup is {saved}.")
        console.print(f"[red]Migration failed:[/] {type(exc).__name__}: {exc}")
        raise typer.Exit(1) from exc
    console.print(f"schema at {db.current_revision(rt.engine)}")
    _count_gear_once(rt, upgraded=current is not None and current < "0120")
    _sync_unedited_seeds(rt)


def _sync_unedited_seeds(rt) -> None:
    """After an upgrade the shipped KB articles the install did not edit follow the new
    seed (#451); an edited article is left alone (``vibesynergy kb sync`` merges or names
    the conflict). A failure is said out loud but keeps exit code 0 (#1004): the database is
    fine, and an updater that sees another code puts the previous version back."""
    from vibesynergy.query import kb_seeds

    try:
        report = kb_seeds.sync(rt.engine, unedited_only=True)
    except Exception as exc:  # the schema is what matters; the KB follows on the next sync
        _warn_kb_not_updated([kb_seeds.brief_error(exc)])
        return
    counts = report["counts"]
    changed = {k: v for k, v in counts.items() if k in ("created", "updated")}
    if changed:
        console.print(
            "Knowledge base: " + ", ".join(f"{k} {v}" for k, v in sorted(changed.items()))
        )
    if counts.get("skipped_edited"):
        console.print(
            f"Knowledge base: {counts['skipped_edited']} edited article(s) kept; "
            "`vibesynergy kb sync` shows what differs."
        )
    waiting = counts.get("conflict", 0) + counts.get("diverged", 0)
    if waiting:
        console.print(
            f"Knowledge base: {waiting} article(s) not updated, they wait for your choice; "
            "`vibesynergy kb sync` shows why."
        )
    if report["index"] == "rebuilt":
        console.print("Knowledge base: search index rebuilt")
    _warn_kb_not_updated(kb_seeds.problems(report))


def _warn_kb_not_updated(problems: list[str]) -> None:
    from vibesynergy.query import kb_seeds

    if not problems:
        return
    lines = [
        f"WARNING: {kb_seeds.NOT_UPDATED}. The database itself is upgraded.",
        *(f"  {line}" for line in problems[:5]),
    ]
    if len(problems) > 5:
        lines.append(f"  and {len(problems) - 5} more")
    lines.append("Solve the cause and run `vibesynergy db upgrade` again; that repairs it.")
    # As plain text on whole lines: an error may hold brackets, and scripts look for the first.
    for line in lines:
        console.print(line, style="bold red", markup=False, highlight=False, soft_wrap=True)


def _count_gear_once(rt, *, upgraded: bool) -> None:
    """After an upgrade: the distance at a gear's last service follows the totals that count a
    session once (#1227). A failure keeps exit code 0 and is tried again on the next run."""
    from vibesynergy.query import gear_sessions

    try:
        if upgraded or gear_sessions.waiting(rt.engine):
            _gear_end(gear_sessions.correct(rt.engine, rt.raw, say=_gear_line))
    except Exception as exc:  # the schema is what matters
        _gear_line(
            f"WARNING: the distance at the last service is not corrected ({type(exc).__name__}). "
            "Run `vibesynergy gear correct`."
        )


def _gear_end(found: dict[str, Any]) -> None:
    """How many maintenance items changed, and how many were left alone for which reason."""
    left = found["left"]
    if found["services"]:
        _gear_line(
            f"{found['services']} maintenance item(s) checked, {found['changed']} with a new "
            f"distance, {sum(left.values())} left alone."
        )
    for reason, count in sorted(left.items(), key=lambda entry: (-entry[1], entry[0])):
        _gear_line(f"left alone, {count}: {reason}")


def _gear_line(text: str) -> None:
    console.print(f"Gear: {text}", markup=False, highlight=False, soft_wrap=True)


@gear_app.command("correct")
def gear_correct(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would change; write nothing.")
    ] = False,
    undo: Annotated[
        bool, typer.Option("--undo", help="Put the old distances at the last service back.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Count a session that was recorded twice once in the distance at each last service.

    ``db upgrade`` does this by itself. Safe to run again: an item is corrected once. After
    --undo only this command corrects again. A distance that is not surely
    the total of that moment is left alone, and named. With --dry-run also before the upgrade."""
    from vibesynergy.query import gear_sessions

    if dry_run and undo:
        _fail("Choose --dry-run or --undo.")
    rt = _runtime(config, require_schema=not dry_run)
    if undo:
        count = gear_sessions.undo(rt.engine, say=_gear_line)
        _gear_line(
            f"{count} put back. They stay so until you run `vibesynergy gear correct`. Until then "
            "the kilometres since a service can be too low or negative, because the totals "
            "count each session once."
        )
        return
    if not dry_run and not gear_sessions.waiting(rt.engine, by_hand=True):
        _gear_line("nothing left to correct.")
        return
    found = gear_sessions.correct(rt.engine, rt.raw, dry_run=dry_run, by_hand=True, say=_gear_line)
    if dry_run:
        _gear_line("nothing written (dry run).")
    _gear_end(found)


@db_app.command("backup")
def db_backup(config: ConfigOpt = None) -> None:
    """An online copy of the database (safe while the service runs) in backups/."""
    from vibesynergy import updater

    rt = _runtime(config, require_schema=False)
    saved = updater.backup_database(
        rt.settings.db_path, rt.settings.data_dir / "backups", prefix="backup"
    )
    console.print(f"Database backed up to {saved}")


@db_app.command("restore-drill")
def db_restore_drill(config: ConfigOpt = None) -> None:
    """Restore the newest usable backup into a scratch folder and check it. Prints how long
    the restore took and how old the backup is, never any content; exit 1 when it fails."""
    import tempfile

    from vibesynergy import updater

    rt = _runtime(config, require_schema=False)
    folder = rt.settings.data_dir / "backups"
    usable = [*updater.backups(folder, "backup"), *updater.backups(folder)]
    if not usable:
        console.print("[red]No usable backup found.[/] Make one with `vibesynergy db backup`.")
        raise typer.Exit(1)
    newest = max(usable, key=lambda path: path.stat().st_mtime)
    with tempfile.TemporaryDirectory(prefix="vibesynergy-drill-") as scratch:
        result = updater.restore_drill(newest, Path(scratch))
    console.print(
        f"Restore drill {'passed' if result['ok'] else '[red]failed[/]'}: "
        f"restored in {result['restore_seconds']} s, backup is "
        f"{result['backup_age_seconds'] // 60} min old, {len(result['rows'])} tables."
    )
    raise typer.Exit(0 if result["ok"] else 1)


@db_app.command("revision")
def db_revision(
    message: Annotated[str, typer.Option("--message", "-m")], config: ConfigOpt = None
) -> None:
    """Autogenerate a migration from schema changes (development)."""
    db.new_revision(_runtime(config).engine, message)


def _window(rt: Runtime, start: str | None, end: str | None, days: int | None) -> Window | None:
    today = today_in(rt.settings.timezone)
    try:
        if days:
            return Window(today - timedelta(days=days - 1), today)
        if start:
            return Window(date.fromisoformat(start), date.fromisoformat(end) if end else today)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if end:
        raise typer.BadParameter("--end needs --start")
    return None


def _fmt_time(value) -> str:
    from vibesynergy.core.user_datetime import format_user_datetime

    return format_user_datetime(value) if value else "-"


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# Command groups in their own modules; importing them registers the commands.
from vibesynergy.cli import ops_cmds, plan_cmds, webhook_cmds  # noqa: E402, F401
