"""The app icon in the MCP server information, and the public favicon (#299)."""

from __future__ import annotations

from dataclasses import replace

import anyio
from fastapi.testclient import TestClient
from mcp import Client

from vibesynergy.api.app import create_app
from vibesynergy.mcp.server import build_server

BASE = "https://example.test"


def _server_info(rt):
    async def go():
        async with Client(build_server(rt)) as client:
            return client.initialize_result.server_info

    return anyio.run(go)


def test_initialize_announces_icons_with_absolute_https_urls(runtime) -> None:
    rt = replace(runtime, settings=replace(runtime.settings, server={"public_url": BASE}))
    info = _server_info(rt)
    assert info.website_url == BASE
    icons = info.icons or []
    assert icons
    assert all(icon.src.startswith(f"{BASE}/vibesynergy/icons/") for icon in icons)
    pngs = {size for icon in icons if icon.mime_type == "image/png" for size in icon.sizes or []}
    assert {"48x48", "192x192"} <= pngs
    assert any(icon.mime_type == "image/svg+xml" and icon.sizes == ["any"] for icon in icons)


def test_initialize_has_no_icons_without_public_url(runtime) -> None:
    info = _server_info(runtime)
    assert not info.icons
    assert info.website_url is None


def test_icons_and_favicon_are_public_and_cached(runtime) -> None:
    client = TestClient(create_app(runtime, with_mcp=False))
    for path in ("/favicon.ico", "/vibesynergy/favicon.ico"):
        reply = client.get(path)
        assert reply.status_code == 200
        assert reply.headers["content-type"].startswith("image/")
        assert "max-age=" in reply.headers["cache-control"]
    for name, media in (("icon-48.png", "image/png"), ("icon.svg", "image/svg+xml")):
        reply = client.get(f"/vibesynergy/icons/{name}")
        assert reply.status_code == 200
        assert reply.headers["content-type"].startswith(media)
    assert client.get("/vibesynergy/icons/../../config.toml").status_code in (404, 422)
    assert client.get("/vibesynergy/icons/nothing.png").status_code == 404


def test_service_port_comes_from_one_setting(runtime) -> None:
    from vibesynergy.core.config import DEFAULT_SERVICE_PORT

    assert runtime.settings.service_port == DEFAULT_SERVICE_PORT
    custom = replace(runtime.settings, server={"port": 9123})
    assert custom.service_port == 9123
