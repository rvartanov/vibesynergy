"""The form zones in the knowledge base (#247).

Form (TSB) is named by one of five zones everywhere in the portal and for the coach:
Overgang, Fris, Grijze zone, Optimaal and Hoog risico (Friel). Their bounds are a coaching
fact, so they move from the code into the article ``form-zones``. This adds that article
once, version 1, with exactly the bounds the code held, so no zone changes.

Nothing happens when an article ``form-zones`` already exists. From here on the article
changes only through the knowledge base.

Revision ID: 0077
Revises: 0076
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

from vibesynergy.core.ids import new_id

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

SLUG = "form-zones"
TOPIC = "training-load"
TITLE = "Vorm: de vijf zones van vorm"
AUTHOR = "seed:migration-0077"

BODY = """# Vorm: de vijf zones van vorm

## Wat dit is
Vorm is fitheid min vermoeidheid (TSB). VibeSynergy noemt vorm overal met een van vijf
zones, op vorm als percentage van fitheid (Joe Friel). Het portaal (Vandaag, Training →
Vorm, de wedstrijden) en de AI-coach lezen de grenzen hieronder; de code kent alleen de
namen.

| Zone | Vorm als % van fitheid | Betekenis |
|---|---|---|
| Overgang | boven +20 % | erg uitgerust; de fitheid zakt weg |
| Fris | +5 tot +20 % | klaar om te racen |
| Grijze zone | -10 tot +5 % | fitheid houden, niet opbouwen |
| Optimaal | -30 tot -10 % | fitheid opbouwen; wat moeheid hoort erbij |
| Hoog risico | onder -30 % | erg moe; plan snel rust |

## Wijzigen
Een AI-coach stelt een wijziging voor met `vibesynergy_kb_propose_change` (kind `article`,
target `form-zones`, de hele nieuwe tekst in `body_md`). Een nieuwe versie geldt meteen,
zonder code of update. Ontbreekt een grens, of lopen ze niet af van Overgang naar Optimaal,
dan noemt VibeSynergy geen zone.

## Waarden
Elke waarde is de ondergrens van die zone in % van fitheid. Hoog risico heeft geen
ondergrens: alles onder Optimaal.

```toml
[zones]
transition = 20
fresh = 5
grey = -10
optimal = -30
```
"""


def upgrade() -> None:
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM kb_article WHERE slug = :s"), {"s": SLUG}).first():
        return
    now = datetime.now(UTC).isoformat(timespec="microseconds")
    values = {
        "id": new_id("kbart"),
        "slug": SLUG,
        "topic": TOPIC,
        "title": TITLE,
        "body": BODY.strip(),
        "grade": "B",
        "status": "active",
        "author": AUTHOR,
        "now": now,
    }
    conn.execute(
        sa.text(
            "INSERT INTO kb_article (id, slug, topic, title, body_md, evidence_grade, status, "
            "version, created_at, updated_at, author) VALUES (:id, :slug, :topic, :title, "
            ":body, :grade, :status, 1, :now, :now, :author)"
        ),
        values,
    )
    conn.execute(
        sa.text(
            "INSERT INTO kb_article_revision (article_id, version, slug, topic, title, body_md, "
            "evidence_grade, status, author, created_at) VALUES (:id, 1, :slug, :topic, :title, "
            ":body, :grade, :status, :author, :now)"
        ),
        values,
    )
    # The search index is derived; emptied here, it is rebuilt on the next search.
    if sa.inspect(conn).has_table("kb_fts"):
        conn.execute(sa.text("DELETE FROM kb_fts"))


def downgrade() -> None:
    conn = op.get_bind()
    article = conn.execute(
        sa.text("SELECT id FROM kb_article WHERE slug = :s AND author = :a AND version = 1"),
        {"s": SLUG, "a": AUTHOR},
    ).scalar()
    if article is None:
        return  # changed since: the knowledge base keeps it
    conn.execute(sa.text("DELETE FROM kb_article_revision WHERE article_id = :i"), {"i": article})
    conn.execute(sa.text("DELETE FROM kb_article WHERE id = :i"), {"i": article})
    if sa.inspect(conn).has_table("kb_fts"):
        conn.execute(sa.text("DELETE FROM kb_fts"))
