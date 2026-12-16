"""Moving ``[server] public_url`` (#530): every generated public address follows it, the
check lists them, and the portal tells the owner once what to redo."""

from __future__ import annotations

import json
from dataclasses import replace

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vibesynergy.api import oauth
from vibesynergy.api.app import mcp_allowed_hosts
from vibesynergy.cli.main import app
from vibesynergy.core import public_address
from vibesynergy.core.secrets import SecretStore
from vibesynergy.portal import hosts
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import ical_feed, passkey
from vibesynergy.sources import oauth as source_oauth
from vibesynergy.sources.strava import webhooks as strava
from vibesynergy.sources.withings import webhooks as withings

OLD = "https://old.example.test"
NEW = "https://new.example.test"
WRITE = {"x-vibesynergy": "portal", "origin": "http://localhost"}


def _with(settings, **server):
    return replace(settings, server=server)


def test_every_generated_address_follows_public_url(settings, tmp_path) -> None:
    for base in (OLD, NEW):
        s = _with(settings, public_url=base)
        store = SecretStore(tmp_path / "secrets", "w")
        server_meta, resource_meta = oauth.metadata_documents(f"{base}/vibesynergy", f"{base}/mcp")
        found = [
            json.dumps(server_meta),
            json.dumps(resource_meta),
            strava.callback_url(s, "tok"),
            withings.callback_url(s, store),
            source_oauth.redirect_uri(s, "strava"),
            hosts.share_base(s),
            hosts.canonical_url(s),
            *[url for _, url in public_address.published_urls(s)],
        ]
        for text in found:
            assert base.removeprefix("https://") in text
            other = (NEW if base == OLD else OLD).removeprefix("https://")
            assert other not in text
        assert base.removeprefix("https://") in mcp_allowed_hosts(s)


def test_calendar_feed_and_passkeys_follow_the_new_address(settings) -> None:
    s = replace(settings, server={"public_url": NEW}, calendar={"feed_token": "t" * 20})
    feed = ical_feed.address(s)
    assert feed is None or feed.startswith(f"{NEW}/vibesynergy/calendar/")
    exact, rp_id = passkey.relying_party(s, f"{NEW}")
    assert (exact, rp_id) == (NEW, "new.example.test")
    # A name that is not in the config is refused, so the old host is no passkey origin.
    try:
        passkey.relying_party(s, OLD)
    except passkey.PasskeyError:
        pass
    else:
        raise AssertionError("old host accepted")


def test_check_urls_lists_the_addresses_and_warns_on_mismatch(env) -> None:
    runner = CliRunner()
    env.write_text(
        env.read_text()
        + f'\n[server]\npublic_url = "{NEW}"\ncanonical_url = "{OLD}"\n'
        + '\n[portal]\npasskey_rp_id = "other.example.test"\n'
    )
    assert runner.invoke(app, ["init"]).exit_code == 0
    result = runner.invoke(app, ["check", "urls", "--no-dns"])
    assert f"{NEW}/mcp" in result.output
    assert f"{NEW}/vibesynergy/strava/webhook/" in result.output
    assert result.exit_code == 1
    assert "Links in mail and the portal use" in result.output
    assert "Passkeys" in result.output


def test_check_urls_is_quiet_when_all_agree(env) -> None:
    runner = CliRunner()
    env.write_text(env.read_text() + f'\n[server]\npublic_url = "{NEW}"\n')
    assert runner.invoke(app, ["init"]).exit_code == 0
    result = runner.invoke(app, ["check", "urls", "--no-dns"])
    assert result.exit_code == 0, result.output
    assert "follow [server] public_url" in result.output


def test_notice_opens_once_when_public_url_changes(settings) -> None:
    first = _with(settings, public_url=OLD)
    assert public_address.notice(first) is None  # first run only records the address
    moved = _with(settings, public_url=NEW)
    notice = public_address.notice(moved)
    assert notice == {"from": OLD, "mcp_url": f"{NEW}/mcp", "to": NEW}
    assert public_address.notice(moved) == notice  # stays until dismissed
    public_address.dismiss(moved)
    assert public_address.notice(moved) is None
    assert public_address.notice(_with(settings, public_url=NEW)) is None


def test_settings_api_shows_and_dismisses_the_notice(runtime) -> None:
    runtime.settings.config_path.write_text(
        runtime.settings.config_path.read_text() + f'\n[server]\npublic_url = "{OLD}"\n'
    )
    client = TestClient(create_portal_app(runtime), base_url="http://localhost", headers=WRITE)
    assert client.get("/api/settings").json()["data"]["address_notice"] is None
    path = runtime.settings.config_path
    path.write_text(path.read_text().replace(OLD, NEW))
    notice = client.get("/api/settings").json()["data"]["address_notice"]
    assert notice["mcp_url"] == f"{NEW}/mcp"
    reply = client.post("/api/settings/address_notice/dismiss").json()
    assert reply["data"]["address_notice"] is None


def test_stale_callbacks_flag_registrations_on_another_host(settings) -> None:
    s = _with(settings, public_url=NEW)
    found = {
        "Strava webhook": [f"{OLD}/vibesynergy/strava/webhook/tok"],
        "Withings notifications": [
            f"{NEW}/vibesynergy/withings/notify/tok",
            f"{OLD}/vibesynergy/withings/notify/tok",
        ],
    }
    warnings = public_address.stale_callbacks(s, found)
    assert len(warnings) == 2
    assert all("old.example.test" in w and "new.example.test" in w for w in warnings)
    assert public_address.stale_callbacks(s, {"Strava webhook": [], "Withings": [""]}) == []


def test_check_urls_remote_reports_stale_registrations(env, monkeypatch) -> None:
    from vibesynergy.cli import ops_cmds

    env.write_text(env.read_text() + f'\n[server]\npublic_url = "{NEW}"\n')
    assert CliRunner().invoke(app, ["init"]).exit_code == 0
    monkeypatch.setattr(
        ops_cmds,
        "_remote_callbacks",
        lambda rt: {"Strava webhook": [f"{OLD}/vibesynergy/strava/webhook/tok"]},
    )
    result = CliRunner().invoke(app, ["check", "urls", "--no-dns", "--remote"])
    assert result.exit_code == 1
    assert "Strava webhook still calls old.example.test" in result.output


def test_check_urls_remote_prints_no_secret(env, monkeypatch) -> None:
    """The callback token never reaches the screen, and a transport error that quotes the
    request URL (with the app secret in its query) is named by type only."""
    from vibesynergy.cli import ops_cmds
    from vibesynergy.sources import oauth
    from vibesynergy.sources.strava import webhooks as strava_hooks
    from vibesynergy.sources.withings import webhooks as withings_hooks

    env.write_text(env.read_text() + f'\n[server]\npublic_url = "{NEW}"\n')
    assert CliRunner().invoke(app, ["init"]).exit_code == 0

    def strava_fails(client, store):
        raise OSError("no route for url: /push_subscriptions?client_secret=made-up-secret")

    monkeypatch.setattr(strava_hooks, "listing", strava_fails)
    monkeypatch.setattr(
        withings_hooks,
        "listing",
        lambda client: [{"callbackurl": f"{OLD}/vibesynergy/withings/notify/made-up-token"}],
    )
    result = CliRunner().invoke(app, ["check", "urls", "--no-dns", "--remote"])
    assert result.exit_code == 1
    assert "strava: not checked (OSError)" in result.output
    assert "Withings notifications still calls old.example.test" in result.output
    assert "made-up-secret" not in result.output and "made-up-token" not in result.output
    assert "no strava app" in ops_cmds._safe_reason(oauth.AuthError("no strava app configured"))
