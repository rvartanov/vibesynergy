"""What the owner granted each MCP app (#303).

``oauth_client.granted_scopes`` holds the permissions the owner granted at the app's
latest approval. Until now only the tokens held that set; the registration's ``scope`` is
what the app asked for, which can be more than the owner granted.

For an app that exists already the granted set comes from its own grants, never from its
registration: the union of the scopes of its live (unused, unexpired) codes, access and
refresh tokens. An app without a live grant takes the scopes of its newest grant. An app
without any grant keeps ``NULL``: nothing is known, and its next approval sets it.

Revision ID: 0078
Revises: 0077
"""

import json
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None

# The scope catalogue as of this migration, in catalogue order. Kept here so later changes
# to the catalogue do not change what this migration did.
SCOPES = (
    "read",
    "read.expert",
    "diary.write",
    "coach.write",
    "plan.propose",
    "plan.write",
    "sync",
    "publish",
    "sql",
)
LEGACY_SCOPE = "vibesynergy"
LEGACY_EXPANSION = tuple(s for s in SCOPES if s not in {"publish", "plan.write"})


def _expand(names) -> set[str]:
    found: set[str] = set()
    for name in names or ():
        if name == LEGACY_SCOPE:
            found.update(LEGACY_EXPANSION)
        elif name in SCOPES:
            found.add(name)
    return found


def _data(value) -> dict:
    if isinstance(value, str):
        value = json.loads(value)
    return value if isinstance(value, dict) else {}


def granted_from_grants(rows, now: datetime) -> list[str] | None:
    """The granted set from an app's grant rows ``(data, expires_at, created_at, used_at)``."""
    live: set[str] = set()
    newest: tuple[str, set[str]] | None = None
    for data, expires_at, created_at, used_at in rows:
        scopes = _expand(_data(data).get("scopes"))
        if used_at is None and expires_at and datetime.fromisoformat(expires_at) > now:
            live |= scopes
        if newest is None or (created_at or "") > newest[0]:
            newest = (created_at or "", scopes)
    chosen = live or (newest[1] if newest else set())
    if not chosen:
        return None
    return [scope for scope in SCOPES if scope in chosen]


def upgrade() -> None:
    op.add_column("oauth_client", sa.Column("granted_scopes", sa.JSON(), nullable=True))
    conn = op.get_bind()
    now = datetime.now(UTC)
    clients = [row[0] for row in conn.execute(sa.text("SELECT client_id FROM oauth_client"))]
    for client_id in clients:
        rows = conn.execute(
            sa.text(
                "SELECT data, expires_at, created_at, used_at FROM oauth_grant "
                "WHERE client_id = :client_id"
            ),
            {"client_id": client_id},
        ).all()
        granted = granted_from_grants(rows, now)
        if granted is None:
            continue
        conn.execute(
            sa.text("UPDATE oauth_client SET granted_scopes = :granted WHERE client_id = :id"),
            {"granted": json.dumps(granted), "id": client_id},
        )


def downgrade() -> None:
    with op.batch_alter_table("oauth_client", schema=None) as batch_op:
        batch_op.drop_column("granted_scopes")
