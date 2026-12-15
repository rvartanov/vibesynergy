"""What the activities list shows of each activity beyond its numbers: a few photos and a
small route (Training → Activities as a feed of cards with key figures, a map and photos).

Both are light on purpose: the photos are counted and named in one query for a whole page of
the list, and the route is a few hundred points read only when a card comes into view."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, func, select

from vibesynergy.query.workout_media import SHARE_VISIBILITIES
from vibesynergy.store.schema import activity_link, activity_unified, media_item

# Photos per card; the card says how many more there are.
PER_CARD = 3


def photos_for(
    engine: Engine, group_ids: list[str], *, per: int = PER_CARD, shared: bool = False
) -> dict[str, dict[str, Any]]:
    """Per group id: ``{"count": n, "photos": [{id, width, height}]}`` (the first ``per``
    photos, oldest first). Videos count, and show by their poster; removed media do not. On a
    share link (``shared``) private items do not either, and an item is named by its opaque
    ``med_`` alias."""
    groups = [g for g in dict.fromkeys(group_ids) if g]
    if not groups:
        return {}
    owner: dict[str, str] = {g: g for g in groups}
    with engine.connect() as conn:
        for group, source, source_id in conn.execute(
            select(
                activity_link.c.group_id, activity_link.c.source, activity_link.c.source_id
            ).where(activity_link.c.group_id.in_(groups))
        ):
            owner.setdefault(f"{source}:{source_id}", group)
        order = func.coalesce(media_item.c.taken_at, media_item.c.added_at)
        rows = conn.execute(
            select(
                media_item.c.id,
                media_item.c.group_id,
                media_item.c.width,
                media_item.c.height,
                media_item.c.public_id,
                media_item.c.visibility,
            )
            .where(media_item.c.group_id.in_(list(owner)), media_item.c.removed_at.is_(None))
            .order_by(order, media_item.c.added_at, media_item.c.id)
        ).all()
    out: dict[str, dict[str, Any]] = {}
    for media_id, key, width, height, public_id, visibility in rows:
        if shared and visibility not in SHARE_VISIBILITIES:
            continue
        if shared and public_id:
            media_id = public_id
        entry = out.setdefault(owner[key], {"count": 0, "photos": []})
        entry["count"] += 1
        if len(entry["photos"]) < per:
            entry["photos"].append({"id": media_id, "width": width, "height": height})
    return out


def route(engine: Engine, parquet, group_id: str, *, points: int = 200) -> list[list[float]]:
    """The route as at most ``points`` ``[lat, lon]`` pairs (every n-th sample with a
    position), or ``[]`` when the activity has no positions."""
    with engine.connect() as conn:
        key = conn.scalar(
            select(activity_unified.c.stream_key).where(activity_unified.c.group_id == group_id)
        )
    if not key or not parquet.stream_path(key).exists():
        return []
    table = parquet.read_stream(key)
    if "lat" not in table.column_names or "lon" not in table.column_names:
        return []
    pairs = [
        (lat, lon)
        for lat, lon in zip(
            table.column("lat").to_pylist(), table.column("lon").to_pylist(), strict=True
        )
        if lat is not None and lon is not None and (lat != 0 or lon != 0)
    ]
    if len(pairs) < 2:
        return []
    step = max(1, -(-len(pairs) // points))
    kept = pairs[::step]
    if kept[-1] != pairs[-1]:
        kept.append(pairs[-1])
    return [[round(lat, 5), round(lon, 5)] for lat, lon in kept]
