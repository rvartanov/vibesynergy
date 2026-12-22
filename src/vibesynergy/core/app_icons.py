"""The app's icon files, announced to AI apps (MCP ``serverInfo.icons``) and served without
login by the service (#299).

The files live with the portal's brand images. Their public address is built from the
configured public base URL (``[server] public_url``); with none configured nothing is
announced.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from mcp.types import Icon

ICON_DIR = Path(__file__).resolve().parent.parent / "portal" / "static"
# Served name -> (file under the portal's static folder, media type, sizes).
ICONS: dict[str, tuple[str, str, str]] = {
    "icon-48.png": ("brand/icon-48.png", "image/png", "48x48"),
    "icon-192.png": ("brand/icon-192.png", "image/png", "192x192"),
    "icon.svg": ("icon.svg", "image/svg+xml", "any"),
    "favicon-32.png": ("brand/favicon-32.png", "image/png", "32x32"),
}
FAVICON_ICO = "brand/favicon.ico"
CACHE_CONTROL = "public, max-age=2592000"  # 30 days


def icon_path(name: str) -> tuple[Path, str] | None:
    """The file and media type behind a served icon name, or None for an unknown name."""
    entry = ICONS.get(name)
    return (ICON_DIR / entry[0], entry[1]) if entry else None


def favicon_link() -> str:
    """A ``<link rel="icon">`` with the mark inline, for the small pages the server builds
    itself: it needs no address, whatever path the page is served under. Their content
    security policy must allow ``img-src data:``."""
    svg = (ICON_DIR / ICONS["icon.svg"][0]).read_text().strip()
    return f'<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,{quote(svg, safe="")}">'


def icon_entries(public_url: str | None) -> list[Icon]:
    """``serverInfo.icons`` with absolute https addresses; empty without a public URL."""
    if not public_url or not public_url.startswith("https://"):
        return []
    base = public_url.rstrip("/")
    return [
        Icon(src=f"{base}/vibesynergy/icons/{name}", mime_type=mime, sizes=[sizes])
        for name, (_file, mime, sizes) in ICONS.items()
        if name != "favicon-32.png"
    ]
