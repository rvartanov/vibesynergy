"""CLI: map tiles and the credential store (split from cli/main.py).
Registered when cli/main.py imports it."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from rich.markup import escape

from vibesynergy.cli.main import (
    ConfigOpt,
    _fail,
    _runtime,
    check_app,
    console,
    secrets_app,
    support_app,
    tiles_app,
)
from vibesynergy.core.config import (
    ConfigError,
    default_config_path,
    load_settings,
)
from vibesynergy.core.timeutil import today_in


@tiles_app.command("status")
def tiles_status(config: ConfigOpt = None) -> None:
    """Where the map tile cache is and how much it holds."""
    from vibesynergy.portal.api import tile_cache, tile_cache_enabled

    rt = _runtime(config)
    cache = tile_cache(rt.settings)
    stats = cache.stats()
    state = "on" if tile_cache_enabled(rt.settings) else "off ([portal] tile_cache = false)"
    console.print(f"cache    {state}")
    print(f"folder   {cache.root}/{{z}}/{{x}}/{{y}}.png")  # unwrapped: it gets copied
    console.print(f"upstream {cache.upstream}")
    console.print(f"tiles    {stats.tiles:,} ({stats.bytes / 1e6:,.1f} MB)")


@tiles_app.command("prefetch")
def tiles_prefetch(
    period: Annotated[str, typer.Option(help="Activities in this period, e.g. last_90d.")] = (
        "last_28d"
    ),
    limit: Annotated[int, typer.Option(help="Download at most this many new tiles.")] = 2000,
    config: ConfigOpt = None,
) -> None:
    """Cache the map tiles of recent activities' routes, so their maps work offline.

    Only the tiles an activity page opens with, plus the tiles along the route two zoom
    levels closer; tiles already cached are skipped. Downloads are one at a time with a
    pause, as OpenStreetMap's tile policy asks (no bulk downloading): keep periods modest.
    """
    from vibesynergy.portal.api import tile_cache
    from vibesynergy.portal.tiles import prefetch, route_tiles
    from vibesynergy.query import periods as qperiods
    from vibesynergy.query import views

    rt = _runtime(config)
    try:
        span = qperiods.resolve(period, today=today_in(rt.settings.timezone))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    cache = tile_cache(rt.settings)
    wanted: set[tuple[int, int, int]] = set()
    routes, offset = 0, 0
    while offset is not None:
        page = views.activities(rt.engine, span, limit=200, offset=offset)
        for a in page["activities"]:
            try:
                streams = views.activity_streams(
                    rt.engine, rt.parquet, a["group_id"], channels=["lat", "lon"], max_points=2000
                )
            except ValueError:
                continue  # no stream data
            cols = streams["columns"]
            if "lat" in cols and "lon" in cols:
                tiles = route_tiles(cols["lat"], cols["lon"])
                routes += bool(tiles)
                wanted |= tiles
        offset = page["next_offset"]
    console.print(f"{routes} routes in {span}: {len(wanted):,} tiles needed")
    downloaded, cached, failed = prefetch(cache, wanted, limit=limit)
    console.print(f"downloaded {downloaded:,}, already cached {cached:,}, failed {failed:,}")
    left = len(wanted) - downloaded - cached - failed
    if left > 0:
        console.print(f"{left:,} tiles left: run again to continue (limit {limit:,} per run).")


@secrets_app.command("encrypt")
def secrets_encrypt(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Only list what would change; write nothing.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Encrypt plaintext credential documents left by older versions (safe to repeat).

    Stores also encrypt a plaintext document on its first read; this does all of them at
    once. Prints document names only, never their contents.
    """
    from vibesynergy.core.secrets import SecretError, encrypt_all

    try:
        settings = load_settings(config)
    except ConfigError as exc:
        raise typer.BadParameter(str(exc)) from exc
    try:
        done = encrypt_all(settings.secrets_dir, dry_run=dry_run)
    except SecretError as exc:
        _fail(str(exc))
    verb = {
        "encrypted": "would encrypt" if dry_run else "encrypted",
        "stale-plaintext-removed": (
            "would remove stale plaintext copy of" if dry_run else "removed stale plaintext copy of"
        ),
    }
    for item in done:
        console.print(f"{verb[item.action]} {item.source}/{item.name}", highlight=False)
    if not done:
        console.print("Nothing to do: every stored secret is encrypted.")
    elif dry_run:
        console.print(f"{len(done)} document(s) to change; run without --dry-run to apply.")
    else:
        console.print(f"{len(done)} document(s) changed.")


@check_app.command("urls")
def check_urls(
    dns: Annotated[bool, typer.Option(help="Also check that the public name resolves.")] = True,
    remote: Annotated[
        bool,
        typer.Option(help="Also ask Strava and Withings where they notify (read-only)."),
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Print every public address this install gives out and warn when they disagree.

    Run it after changing [server] public_url (see INSTALL.md, "Moving to a new public
    address"). Exit code 1 when there is a warning."""
    from vibesynergy.core import public_address
    from vibesynergy.portal.hosts import reachability_warning

    settings = _runtime(config).settings
    for label, url in public_address.published_urls(settings):
        print(f"{label:28} {url}")
    warnings = public_address.problems(settings)
    if dns:
        warning = reachability_warning(settings.public_url)
        if warning:
            warnings.append(warning)
    if remote:
        rt = _runtime(config)
        warnings += public_address.stale_callbacks(settings, _remote_callbacks(rt))
    for line in warnings:
        console.print(f"[yellow]warning:[/] {escape(line)}")
    if warnings:
        raise typer.Exit(1)
    console.print(escape("All public addresses follow [server] public_url."), style="green")


def _remote_callbacks(rt: Any) -> dict[str, list[str]]:
    """Callback URLs Strava and Withings hold for this app; a provider that is not set up or
    does not answer is reported on screen and skipped."""
    found: dict[str, list[str]] = {}
    for name in ("strava", "withings"):
        try:
            src = rt.registry.get(name, require_enabled=False)
            if name == "strava":
                from vibesynergy.sources.strava import webhooks as strava_hooks

                subs = strava_hooks.listing(src.client, src.ctx.secrets)
                found["Strava webhook"] = [str(s.get("callback_url") or "") for s in subs]
            else:
                from vibesynergy.sources.withings import webhooks as withings_hooks

                profiles = withings_hooks.listing(src.client)
                found["Withings notifications"] = [
                    str(p.get("callbackurl") or "") for p in profiles
                ]
        except Exception as exc:
            console.print(escape(f"{name}: not checked ({_safe_reason(exc)})"))
    return found


def _safe_reason(exc: Exception) -> str:
    """Why a provider was not checked, without anything secret: only our own error types
    carry a message; a transport error can quote the request URL, which for Strava holds the
    app's client secret, so it is named by its type alone."""
    from vibesynergy.sources import oauth
    from vibesynergy.sources.strava.client import StravaError
    from vibesynergy.sources.withings.client import WithingsError

    if isinstance(exc, (oauth.AuthError, StravaError, WithingsError)):
        return f"{type(exc).__name__}: {exc}"
    return type(exc).__name__


@secrets_app.command("key-source")
def secrets_key_source(
    config: ConfigOpt = None,
    verify: Annotated[
        bool, typer.Option(help="Authenticate one existing encrypted document.")
    ] = False,
) -> None:
    """Show the secrets key source for the calling process's environment."""
    from vibesynergy.core.secrets import SecretError, key_source

    try:
        settings = load_settings(config)
    except ConfigError as exc:
        raise typer.BadParameter(str(exc)) from exc
    try:
        source = key_source(settings.secrets_dir, verify=verify)
    except (SecretError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(source)


@support_app.command("bundle")
def support_bundle(
    output: Annotated[
        Path | None, typer.Option(help="The zip to write (default: in this folder).")
    ] = None,
    log: Annotated[
        Path | None, typer.Option(help="A saved service log to use instead of the journal.")
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Collect version, settings, health and recent errors in one zip for a bug report.

    No secrets, personal data or free text go in, and nothing is sent anywhere."""
    from vibesynergy import support

    if log is not None and not log.is_file():
        raise typer.BadParameter(f"{log} is not a file")
    target = output or Path(support.default_name())
    try:
        support.write(target, support.build(config or default_config_path(), log))
    except FileExistsError:
        _fail(f"{escape(str(target))} exists already; give another --output.")
    except OSError as exc:
        _fail(f"Could not write the bundle: {escape(exc.strerror or type(exc).__name__)}")
    console.print(f"Support bundle written to {escape(str(target))}", soft_wrap=True)
    console.print("Look through it before you share it.")


@support_app.command("issue-token")
def support_issue_token(
    remove: Annotated[bool, typer.Option("--remove", help="Forget the stored token.")] = False,
    config: ConfigOpt = None,
) -> None:
    """Let an AI app file bug reports on GitHub by itself (off without this).

    Asks for a GitHub token and checks it with GitHub. Your own repository: a fine-grained
    token for it with only the Issues permission. Otherwise: a classic token with only the
    scope public_repo, of a separate bot account. Reports are public and stand under the name
    of that account. An app also needs the permission issues.file.
    """
    import getpass

    from vibesynergy import bugs
    from vibesynergy.query import issue_filing

    rt = _runtime(config)
    if remove:
        issue_filing.remove_token(rt.settings)
        console.print("Token forgotten. Withdraw it on GitHub too. Apps make drafts again.")
        return
    try:
        repo = bugs.repo(rt.settings)
        issue_filing.save_token(rt.settings, repo, getpass.getpass("GitHub token: ").strip())
    except ValueError as exc:
        _fail(str(exc))
    console.print(
        f"Token kept, encrypted. At most {issue_filing.ISSUES_A_DAY} issues and "
        f"{issue_filing.COMMENTS_A_DAY} comments a day, all apps together."
    )
