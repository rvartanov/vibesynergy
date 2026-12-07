"""Settings → System → Addresses (#231): the public and the own address, which one share
links use, a reachability warning, and share links served on the portal app too."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from vibesynergy.core.config import ConfigError, load_settings
from vibesynergy.portal import hosts, share
from vibesynergy.portal.app import create_portal_app, share_gate
from vibesynergy.runtime import Runtime

PUBLIC = "https://server.example.ts.net"
OWN = "https://app.example.org"
WRITE = {"x-vibesynergy": "portal", "origin": "http://localhost"}


def _settings(runtime, **server):
    return replace(runtime.settings, server=server)


def test_share_links_use_the_public_address_unless_the_own_one_is_chosen(runtime) -> None:
    assert hosts.share_base(_settings(runtime)) is None
    assert hosts.share_base(_settings(runtime, public_url=PUBLIC)) == PUBLIC
    both = {"public_url": PUBLIC, "canonical_url": OWN}
    assert hosts.share_base(_settings(runtime, **both)) == PUBLIC  # default unchanged
    assert hosts.share_base(_settings(runtime, **both, share_links="public")) == PUBLIC
    assert hosts.share_base(_settings(runtime, **both, share_links="own")) == OWN
    # Own address, no public one: a single-domain install without Tailscale.
    assert hosts.share_base(_settings(runtime, canonical_url=OWN, share_links="own")) == OWN


@pytest.mark.parametrize(
    "value",
    ["http://app.example.org", "https://app.example.org/vs", "https://u:p@app.example.org", "x"],
)
def test_addresses_must_be_https_without_a_path(value) -> None:
    with pytest.raises(ValueError, match="https://name"):
        hosts.normalize_address(value)


def test_address_is_tidied_and_empty_means_default() -> None:
    assert hosts.normalize_address(" https://app.example.org/ ") == OWN
    assert hosts.normalize_address("https://app.example.org:8443") == f"{OWN}:8443"
    assert hosts.normalize_address("") is None and hosts.normalize_address(None) is None


def test_config_refuses_an_unknown_share_choice(env) -> None:
    env.write_text(env.read_text() + '\n[server]\nshare_links = "both"\n')
    with pytest.raises(ConfigError, match="share_links"):
        load_settings(env)


@pytest.mark.parametrize(
    ("found", "warning"),
    [
        (["100.101.102.103"], hosts.PRIVATE_ADDRESS_WARNING),  # a tailnet (CGNAT) address
        (["10.0.0.5", "192.168.1.5"], hosts.PRIVATE_ADDRESS_WARNING),
        (["fd7a:115c:a1e0::1"], hosts.PRIVATE_ADDRESS_WARNING),
        (["192.168.1.5", "203.0.113.7"], hosts.PRIVATE_ADDRESS_WARNING),  # doc range: not global
        (["93.184.216.34"], None),
        (["10.0.0.5", "93.184.216.34"], None),  # one address on the internet is enough
        ([], hosts.UNKNOWN_ADDRESS_WARNING),
    ],
)
def test_reachability_warning(found, warning) -> None:
    assert hosts.reachability_warning(OWN, resolve=lambda host: found) == warning


def test_reachability_warning_when_the_name_is_unknown() -> None:
    def fails(host):
        raise OSError("no such name")

    assert hosts.reachability_warning(OWN, resolve=fails) == hosts.UNKNOWN_ADDRESS_WARNING
    assert hosts.reachability_warning(None) is None


@pytest.fixture
def owner(env, monkeypatch):
    env.write_text(env.read_text() + f'\n[server]\npublic_url = "{PUBLIC}"  # keep me\n')
    rt = Runtime.open(load_settings(env))
    rt.migrate()
    yield env, rt, TestClient(create_portal_app(rt), base_url="http://localhost")
    rt.close()


def test_settings_save_the_addresses_and_the_choice(owner) -> None:
    path, _, client = owner
    data = client.get("/api/settings").json()["data"]
    assert data["addresses"] == {
        "public_url": PUBLIC,
        "canonical_url": None,
        "share_links": "public",
    }
    assert data["read_only"]["share_base"] == PUBLIC
    change = {"server": {"public_url": PUBLIC, "canonical_url": f"{OWN}/", "share_links": "own"}}
    reply = client.post("/api/settings", json={"changes": change}, headers=WRITE)
    assert reply.status_code == 200, reply.text
    data = reply.json()["data"]
    assert data["addresses"] == {"public_url": PUBLIC, "canonical_url": OWN, "share_links": "own"}
    assert data["read_only"]["share_base"] == OWN
    assert "system" in data["restart_tabs"]
    assert "# keep me" in path.read_text()  # written the way other settings are
    # Back to the defaults: the choice and the own address leave the file.
    back = {"server": {"canonical_url": "", "share_links": "public"}}
    client.post("/api/settings", json={"changes": back}, headers=WRITE)
    server = load_settings(path).server
    assert "share_links" not in server and "canonical_url" not in server
    assert server["public_url"] == PUBLIC


@pytest.mark.parametrize(
    "change",
    [
        {"public_url": "http://server.example.ts.net"},
        {"canonical_url": "https://app.example.org/portal"},
        {"share_links": "everywhere"},
        {"aliases": ["other.example.org"]},  # still only in the config file
    ],
)
def test_settings_refuse_a_bad_address(owner, change) -> None:
    path, _, client = owner
    before = path.read_text()
    reply = client.post("/api/settings", json={"changes": {"server": change}}, headers=WRITE)
    assert reply.status_code == 400
    assert path.read_text() == before


def test_check_warns_before_saving_and_writes_nothing(owner, monkeypatch) -> None:
    path, _, client = owner
    before = path.read_text()
    monkeypatch.setattr(hosts, "_resolve", lambda host: ["100.64.0.9"])
    reply = client.post(
        "/api/settings/addresses/check",
        json={"canonical_url": OWN, "share_links": "own"},
        headers=WRITE,
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["data"] == {"share_base": OWN, "warning": hosts.PRIVATE_ADDRESS_WARNING}
    monkeypatch.setattr(hosts, "_resolve", lambda host: ["93.184.216.34"])
    reply = client.post("/api/settings/addresses/check", json={}, headers=WRITE)
    assert reply.json()["data"] == {"share_base": PUBLIC, "warning": None}
    assert path.read_text() == before


def test_new_links_start_with_the_chosen_address(runtime) -> None:
    both = {"public_url": PUBLIC, "canonical_url": OWN}
    for choice, base in (("public", PUBLIC), ("own", OWN)):
        rt = Runtime.open(_settings(runtime, **both, share_links=choice))
        client = TestClient(create_portal_app(rt), base_url="http://localhost")
        assert client.get("/api/share_links").json()["data"]["base"] == base
        made = client.post(
            "/api/share_links", json={"title": "Coach", "pages": ["training"]}, headers=WRITE
        )
        assert made.json()["data"]["url"].startswith(f"{base}/vibesynergy/share/")
        rt.close()


@pytest.mark.auth
def test_share_links_open_on_the_portal_without_a_login(runtime) -> None:
    rt = Runtime.open(_settings(runtime, canonical_url=OWN, share_links="own"))
    client = TestClient(create_portal_app(rt), base_url=OWN)
    assert client.get("/api/dashboard").status_code == 401  # the portal itself: login
    code, row = share.create(rt.engine, "Coach Anna", ["training"])
    base = f"/vibesynergy/share/{code}"
    first = client.get(base, follow_redirects=False)
    assert first.status_code == 307 and first.headers["location"] == f"{code}/"
    page = client.get(f"{base}/")
    assert page.status_code == 200 and "noindex" in page.headers["x-robots-tag"]
    assert client.get(f"{base}/static/js/app.js").status_code == 200
    meta = client.get(f"{base}/api/meta").json()["data"]
    assert meta["share"]["title"] == "Coach Anna"
    assert client.get(f"{base}/api/training").status_code == 200
    for blocked in ("/api/body", "/api/settings", "/api/share_links"):
        assert client.get(f"{base}{blocked}").status_code == 403
    assert client.get("/vibesynergy/share/nope/").status_code == 404
    shared = client.get("/vibesynergy/shared", follow_redirects=False)
    assert shared.status_code == 303  # not the share mount: the login gate's redirect
    other = TestClient(create_portal_app(rt), base_url="https://evil.example.net")
    assert other.get(f"{base}/api/meta").status_code == 421  # the host check still holds
    share.revoke(rt.engine, row["id"])
    assert client.get(f"{base}/api/meta").status_code == 404
    rt.close()


def test_both_apps_share_one_gate(runtime) -> None:
    from vibesynergy.api.app import create_app

    rt = Runtime.open(_settings(runtime, public_url=PUBLIC))
    gate = share_gate(rt)
    create_app(rt, with_mcp=False)
    create_portal_app(rt)
    assert share_gate(rt) is gate  # one tile limit per link, on both addresses
    code, _ = share.create(rt.engine, "Coach", ["training"])
    public = TestClient(create_app(rt, with_mcp=False), base_url=PUBLIC)
    own = TestClient(create_portal_app(rt), base_url="http://localhost")
    for client in (public, own):
        assert client.get(f"/vibesynergy/share/{code}/api/meta").status_code == 200
    rt.close()
