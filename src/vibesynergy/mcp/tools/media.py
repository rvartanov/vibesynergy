"""MCP tools: photos and videos of an activity (#624).

Behind the ``media.read``, ``media.write`` and ``media.delete`` scopes, which no token has
unless its owner added them (Settings, Sharing). Bytes never
pass through MCP: ``vibesynergy_media_download_link`` returns a one-time address on the
public host (``query.media_access``).
"""

from __future__ import annotations

from typing import Any

from vibesynergy.mcp.identity import current_connection
from vibesynergy.mcp.server import DESTRUCTIVE, READ, WRITE, ToolKit
from vibesynergy.query import media_access, media_upload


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

    @tool(WRITE, "media.write")
    def vibesynergy_media_upload_start(
        activity_id: str,
        kind: str,
        size: int,
        sha256: str,
        mime: str,
        caption: str | None = None,
        strip_location: bool = True,
    ) -> dict[str, Any]:
        """Start adding a photo or video to an activity. No bytes pass through MCP: this
        returns a one-time HTTPS upload address (url) on this host. Send the file there with
        PUT in chunks, each with 'Content-Range: bytes first-last/size' (start at offset; HEAD
        or GET on the url says how far the server is, so a broken upload resumes), then call
        vibesynergy_media_upload_finish. Declare everything up front: kind (photo or video),
        size in bytes, sha256 (hex of the whole file), mime (image/jpeg, image/png,
        image/webp, image/gif, video/mp4 or video/quicktime). The item always lands as private
        (only the athlete and apps with media.read); the athlete changes who sees it in the
        portal. strip_location (default true) removes the camera's position from the original
        that is kept; the copies shown are always without it. A file the activity already has
        gives state duplicate and no address. Starting the same upload again while it is open
        resumes it, but only with the same caption, mime and strip_location. Limits: photos
        30 MB, videos 500 MB, 60 items per activity, 10 open uploads per connection, and a
        daily upload quota per connection (1024 MB by default)."""
        public_url = getattr(settings, "public_url", None)
        if not public_url:
            raise ValueError(
                "upload addresses need this install's public address (public_url in the settings)"
            )
        return envelope(
            media_upload.start(
                engine,
                kit.rt.raw.blobs,
                settings.secrets_dir,
                public_url,
                activity_id,
                kind=kind,
                size=size,
                sha256=sha256,
                mime=mime,
                caption=caption,
                strip=strip_location,
                client=current_connection().client,
                quota=media_upload.quota_bytes(settings),
            )
        )

    @tool(WRITE, "media.write")
    def vibesynergy_media_upload_finish(upload_id: str) -> dict[str, Any]:
        """Finish an upload once every byte is sent (offset equals size): the size and SHA-256
        are checked, the type is judged by the file's content, the position is stripped when
        asked, the file is stored with the activity's photos and videos and read back. The
        result is the stored item (same fields as vibesynergy_media_show). A file the activity
        already had is not stored twice: state duplicate returns the existing item. If a check
        fails the upload is closed with the reason; start a new one. upload_id: from
        vibesynergy_media_upload_start. Asking again after success returns the same item."""
        conn = current_connection()
        return envelope(
            media_upload.finish(
                engine,
                kit.rt.raw.blobs,
                upload_id,
                client=conn.client,
                author=conn.author,
            )
        )

    @tool(WRITE, "media.write")
    def vibesynergy_media_update(
        media_id: str, caption: str | None = None, visibility: str | None = None
    ) -> dict[str, Any]:
        """Change the caption and/or visibility of one photo or video, then read it back.
        caption: new text (an empty string clears it; omit to leave it). visibility: private
        (only the athlete and apps with media.read), share (may appear on share links) or
        public_candidate (may be offered for publishing later; nothing is published by this).
        The old values are kept in the item's history, so the athlete can undo the change in
        the portal. state is updated or unchanged. media_id: from vibesynergy_media_list."""
        return envelope(
            media_access.update(
                engine,
                media_id,
                caption=caption,
                visibility=visibility,
                author=current_connection().author,
            )
        )

    @tool(WRITE, "media.write")
    def vibesynergy_media_restore(media_id: str) -> dict[str, Any]:
        """Show a hidden photo or video again (one that vibesynergy_media_delete or the portal
        hid). Needs its id from an earlier list or from the athlete. state is restored or
        already_visible. A full activity (60 items) refuses."""
        return envelope(media_access.restore(engine, media_id, author=current_connection().author))

    @tool(DESTRUCTIVE, "media.delete")
    def vibesynergy_media_delete(media_id: str) -> dict[str, Any]:
        """Hide one photo or video in VibeSynergy. Nothing is erased: the file and its history
        stay, the copy on Strava or Garmin is not touched, and the athlete (or an app with
        media.write, via vibesynergy_media_restore) can show it again. Call it only for the
        one item the athlete asked to remove; nothing else hides media as a side effect.
        state is hidden or already_hidden."""
        return envelope(media_access.hide(engine, media_id, author=current_connection().author))
