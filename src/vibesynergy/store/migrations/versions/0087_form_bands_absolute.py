"""The absolute form bands in the knowledge base (#281).

The safety rules, the form chart and the label on the load ("fresh", "neutral", "optimal
training", "overreaching risk") used absolute form (TSB) bands that were fixed in code. They
now come from the article ``form-zones``, from an ``[absolute]`` table next to ``[zones]``
(``fitness_model.bands`` is the one reader). This adds that table, with exactly the numbers
the code held, so nothing changes.

It only touches an article that still is the one migration 0077 seeded: version 1, author
``seed:migration-0077``. An article the knowledge base changed since is left alone; it is
the athlete's text now, and until it has an ``[absolute]`` table the reader uses its named,
logged fallback (the same numbers). The new text is version 2, so version 1 stays readable.
The downgrade restores version 1 when version 2 is still this seed's.

Revision ID: 0087
Revises: 0086
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None

SLUG = "form-zones"
SEED_AUTHOR = "seed:migration-0077"
AUTHOR = "seed:migration-0087"

SECTION = """
## Absolute grenzen
Naast de zones hierboven kent VibeSynergy vier banden op vorm in punten (TSB, niet in
procenten): Fris, Neutraal, Optimale training en Risico op overbelasting. Het label op de
belasting, de veiligheidsregels (zware vermoeidheid), de melding en de lijn in de vormgrafiek
lezen deze ene tabel, dus ze tonen altijd dezelfde grenzen. Elke waarde is de ondergrens van
die band in punten (in het blok hierboven, tabel `[absolute]`); onder Optimale training
begint Risico op overbelasting.
"""


def _toml_end(body: str) -> int:
    return body.rindex("```")


def upgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT id, topic, title, body_md, evidence_grade, status, version, author "
            "FROM kb_article WHERE slug = :s"
        ),
        {"s": SLUG},
    ).first()
    if row is None or row.author != SEED_AUTHOR or row.version != 1:
        return  # no article, or the knowledge base changed it: the reader's fallback stands
    # The [absolute] table goes in the same fenced block as [zones], so there is one block.
    body = row.body_md
    end = _toml_end(body)
    body = (
        body[:end].rstrip("\n")
        + "\n\n[absolute]\nfresh = 5\nneutral = -10\noptimal_training = -30\n"
        + body[end:]
    )
    body = body.replace(
        "## Waarden\n",
        "## Waarden\nDe tabel `[zones]` geldt voor de vijf zones (in % van fitheid), de tabel "
        "`[absolute]` voor de absolute banden (in punten, zie hieronder).\n",
    )
    body = body.rstrip("\n") + "\n" + SECTION
    now = datetime.now(UTC).isoformat(timespec="microseconds")
    values = {
        "id": row.id,
        "slug": SLUG,
        "topic": row.topic,
        "title": row.title,
        "body": body.strip(),
        "grade": row.evidence_grade,
        "status": row.status,
        "author": AUTHOR,
        "now": now,
    }
    conn.execute(
        sa.text(
            "UPDATE kb_article SET body_md = :body, version = 2, updated_at = :now, "
            "author = :author WHERE id = :id"
        ),
        values,
    )
    conn.execute(
        sa.text(
            "INSERT INTO kb_article_revision (article_id, version, slug, topic, title, body_md, "
            "evidence_grade, status, author, created_at) VALUES (:id, 2, :slug, :topic, :title, "
            ":body, :grade, :status, :author, :now)"
        ),
        values,
    )
    if sa.inspect(conn).has_table("kb_fts"):
        conn.execute(sa.text("DELETE FROM kb_fts"))


def downgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text("SELECT id FROM kb_article WHERE slug = :s AND author = :a AND version = 2"),
        {"s": SLUG, "a": AUTHOR},
    ).first()
    if row is None:
        return  # changed since: the knowledge base keeps it
    first = conn.execute(
        sa.text(
            "SELECT body_md, author FROM kb_article_revision WHERE article_id = :i AND version = 1"
        ),
        {"i": row.id},
    ).first()
    if first is None:
        return
    conn.execute(
        sa.text("DELETE FROM kb_article_revision WHERE article_id = :i AND version = 2"),
        {"i": row.id},
    )
    conn.execute(
        sa.text("UPDATE kb_article SET body_md = :b, version = 1, author = :a WHERE id = :i"),
        {"b": first.body_md, "a": first.author, "i": row.id},
    )
    if sa.inspect(conn).has_table("kb_fts"):
        conn.execute(sa.text("DELETE FROM kb_fts"))
