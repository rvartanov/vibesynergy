"""MCP tools: photos and videos of an activity, read-only (#624, media PR 1).

Behind the ``media.read`` scope, which no token has unless its owner added it. Bytes never
pass through MCP: ``vibesynergy_media_download_link`` returns a one-time address on the
public host (``query.media_access``).
"""

from __future__ import annotations

from typing import Any

from vibesynergy.mcp.identity import current_connection
from vibesynergy.mcp.server import READ, ToolKit
from vibesynergy.query import media_access


def register(kit: ToolKit) -> None:
    engine = kit.engine
    settings = kit.settings
    tool = kit.tool
    envelope = kit.envelope

    @tool(READ, "media.read")
    def vibesynergy_media_list(activity_id: str) -> dict[str, Any]:
        """The photos and videos of one activity, oldest first, with what is stored: id,
        kind (photo or video), caption, width and height, duration_s (video), mime, size_bytes
        and checksum_sha256 of the original, origin (where it came from first, and where else),
        created and taken_at. Items the athlete hid are left out. No bytes: get a file with
        vibesynergy_media_download_link. activity_id: e.g. 'garmin:123' or 'strava:456'."""
        return envelope(media_access.listing(engine, activity_id))

    @tool(READ, "media.read")
    def vibesynergy_media_show(media_id: str) -> dict[str, Any]:
        """The metadata of one photo or video (the same fields as vibesynergy_media_list), and
        which sizes a download offers. media_id: from vibesynergy_media_list."""
        return envelope(media_access.show(engine, media_id))

    @tool(READ, "media.read")
    def vibesynergy_media_download_link(media_id: str, size: str | None = None) -> dict[str, Any]:
        """A one-time download address for one photo or video, valid for a few minutes. Fetch
        it once with a plain HTTPS GET (no token needed; the address is the proof) and keep
        the file; a second use is refused, so ask again for a new one. It serves the same
        copy a share link shows: a JPEG (size display or thumb; the default is display) or, for
        a video, the playable MP4 (size video, the default; display and thumb give its poster
        frame). Camera metadata, including the place, is removed; the original file is never
        served. The result has the file's sha256 to check what you downloaded."""
        public_url = getattr(settings, "public_url", None)
        if not public_url:
            raise ValueError(
                "download links need this install's public address (public_url in the settings)"
            )
        link = media_access.issue_link(
            engine,
            settings.secrets_dir,
            public_url,
            media_id,
            size,
            client=current_connection().client,
        )
        return envelope(link)
