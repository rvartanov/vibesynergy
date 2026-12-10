"""A sport on every calendar item that has one, and multisport races (#424 sport addendum).

New columns on ``race``: ``format`` (a multisport race's format), ``legs`` (its legs, JSON),
``elevation_m`` (the climb of a trail or ride race) and ``water`` (pool or open water).

The data, as the maintainer decided (08-12-2026), without a question:

- a race of sport ``triathlon`` or ``duathlon`` becomes sport ``multisport`` with that
  format, and gets the standard legs when its distance is one of the standard distances
  (within 10 %);
- a workout, group training, training you give or race without a sport takes its
  workout's sport, else ``run``; an item whose workout has another sport takes the
  workout's (an item and its workout always have the same sport); a sport ``triathlon`` or
  ``duathlon`` of an event or a workout becomes ``multisport``.

The standard distances are the KB article ``race-formats`` as it was when this ran (a
migration does not read the knowledge base; ``tests/test_item_sport.py`` holds them equal).

Revision ID: 0102
Revises: 0101
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None

SPORT_KINDS = ("race", "workout", "group_training", "coaching_session")
OLD = ("triathlon", "duathlon")
STANDARDS = {
    "triathlon": (
        ("swim", "transition", "ride", "transition", "run"),
        {
            "sprint": (750, 0, 20000, 0, 5000),
            "olympic": (1500, 0, 40000, 0, 10000),
            "middle": (1900, 0, 90000, 0, 21097.5),
            "full": (3800, 0, 180000, 0, 42195),
        },
    ),
    "duathlon": (
        ("run", "transition", "ride", "transition", "run"),
        {"sprint": (5000, 0, 20000, 0, 2500), "standard": (10000, 0, 40000, 0, 5000)},
    ),
}


def standard_legs(fmt: str, distance_m: float | None) -> list[dict] | None:
    """The standard legs of ``fmt`` whose total is within 10 % of ``distance_m``."""
    if not distance_m or fmt not in STANDARDS:
        return None
    legs, standards = STANDARDS[fmt]
    for distances in standards.values():
        total = sum(distances)
        if abs(distance_m - total) <= total * 0.1:
            return [
                {"sport": leg, "distance_m": None if leg == "transition" else float(m)}
                for leg, m in zip(legs, distances, strict=True)
            ]
    return None


def upgrade() -> None:
    op.add_column("race", sa.Column("format", sa.String(), nullable=True))
    op.add_column("race", sa.Column("legs", sa.JSON(), nullable=True))
    op.add_column("race", sa.Column("elevation_m", sa.Float(), nullable=True))
    op.add_column("race", sa.Column("water", sa.String(), nullable=True))
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, kind, sport, distance_m, session FROM race")).all()
    for ident, kind, sport, distance_m, session in rows:
        kind = kind or "race"
        if isinstance(session, str):
            session = json.loads(session) if session else None
        changes: dict = {}
        if isinstance(session, dict) and session.get("sport") in OLD:
            session = {**session, "sport": "multisport"}
            changes["session"] = json.dumps(session)
        if kind == "race" and sport in OLD:
            changes["sport"] = "multisport"
            changes["format"] = sport
            legs = standard_legs(sport, distance_m)
            if legs:
                changes["legs"] = json.dumps(legs)
        elif kind in SPORT_KINDS and sport in OLD and not session:
            changes["sport"] = "multisport"
        elif kind in SPORT_KINDS:
            found = session.get("sport") if isinstance(session, dict) else None
            if found and found != sport:
                changes["sport"] = found  # the item's sport is its workout's
            elif not sport:
                changes["sport"] = "run"
        if changes:
            sets = ", ".join(f"{key} = :{key}" for key in changes)
            conn.execute(
                sa.text(f"UPDATE race SET {sets} WHERE id = :id"), {**changes, "id": ident}
            )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE race SET sport = format WHERE sport = 'multisport' "
            "AND format IN ('triathlon', 'duathlon')"
        )
    )
    with op.batch_alter_table("race") as batch:
        batch.drop_column("water")
        batch.drop_column("elevation_m")
        batch.drop_column("legs")
        batch.drop_column("format")
