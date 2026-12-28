"""Publishing a done activity from the chat, on the athlete's yes, each time again.

Sending to Strava or Garmin is public and leaves VibeSynergy, so the model's word that the
athlete agreed is not enough. The chat's guard checks it in what is stored (``refusal``):

1. In one answer the AI coach read the preview (``offer`` keeps its version on the message) and
   asked one question that names every place the text goes to. The page shows the exact text
   under that answer, read by the server and not retold by the model (``publish_card.js``).
2. The athlete's next message is a plain yes and nothing else (``plain_yes``).
3. The call is for exactly that preview. ``publication.publish`` refuses a text that changed
   since, so what he said yes to is what is sent.

A yes counts for the turn it starts. Taking a published text away again, and sending a planned
workout to the watch by hand, stay on the page.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import publication, text_sync
from vibesynergy.store.schema import chat_message

PREVIEW = "vibesynergy_activity_publication_preview"
PUBLISH = "vibesynergy_activity_publish"
HOURS = 12  # a yes to a question of longer ago may be about something else
NAMES = {"strava": "Strava", "garmin": "Garmin"}
# A yes may hold only these words: "Ja, zet maar op Strava", "yes please".
_YES = frozenset(
    [
        "ja",
        "yes",
        "yep",
        "ok",
        "oke",
        "oké",
        "okay",
        "akkoord",
        "prima",
        "goed",
        "publiceer",
        "publish",
    ]
)
_FILLER = frozenset(
    [
        "doe",
        "maar",
        "zet",
        "plaats",
        "het",
        "hem",
        "dat",
        "dit",
        "is",
        "er",
        "op",
        "en",
        "graag",
        "hoor",
        "top",
        "please",
        "go",
        "ahead",
        "do",
        "it",
        "post",
        "on",
        "to",
        "and",
        "strava",
        "garmin",
        "allebei",
        "both",
    ]
)
_NOT = {"niet", "níet", "geen", "not", "don", "nooit", "never"}
_WORD = re.compile(r"[^\W\d_]+")
ASK = (
    "To publish: the page shows him the exact text under this answer, so do not repeat it. Ask "
    "exactly one question in this answer, whether you may publish it, "
    "naming {places}. Call vibesynergy_activity_publish with this preview_version only after "
    "his next message is a plain yes."
)
HOW = (
    "Not published: publishing needs the athlete's own yes, each time. Read "
    "vibesynergy_activity_publication_preview in this answer (the page then shows him the text) "
    "and ask exactly one question that names the place (Strava, Garmin). Publish in the next "
    "turn, when his message is a plain yes, with the same id, destination, language and "
    "preview_version."
)


SPOKEN = (
    "Not published: this yes was spoken in a live conversation and can be misheard. Tell him to "
    "read the text on the screen and to type his yes in the message field. Ask the one question "
    "again in this answer, after reading vibesynergy_activity_publication_preview."
)


def _language(args: dict[str, Any]) -> str:
    return str(args.get("language") or "en")


def offer(rt: Any, args: Any, data: dict[str, Any]) -> dict[str, Any] | None:
    """What a preview offers to publish, kept on the answer; None when there is nothing to."""
    if not isinstance(args, dict) or data.get("state") != "ready":
        return None
    if data.get("already_published") or not data.get("preview_version"):
        return None
    destination = str(args.get("destination"))
    targets = publication.targets(rt)
    # The same section, or with the text sync the name and public text, then also goes to the
    # other places he publishes to.
    more = destination in targets or text_sync.enabled(rt)
    places = [destination, *(targets if more else [])]
    return {
        "id": str(args.get("id")),
        "destination": destination,
        "language": _language(args),
        "preview_version": str(data["preview_version"]),
        "places": list(dict.fromkeys(places)),
    }


def ask(found: dict[str, Any]) -> str:
    """What the model is told with a preview it can offer."""
    return ASK.format(places=" and ".join(NAMES.get(p) or p for p in found["places"]))


def note(found: dict[str, Any]) -> str:
    """The offer as a later turn reads it: the call to make after a yes."""
    call = {k: found[k] for k in ("id", "destination", "language", "preview_version")}
    return f"[Voorbeeld om te publiceren, alleen na zijn ja: {json.dumps(call)}]"


def plain_yes(text: Any, places: list[str]) -> bool:
    """Whether a message is a yes and nothing else, and names no other place."""
    if "?" in str(text or "") or re.search(r"\d", str(text or "")):
        return False  # "ok 2" picks something
    words = [w.casefold() for w in _WORD.findall(str(text or ""))]
    if not set(words) & _YES or set(words) - _YES - _FILLER:
        return False
    named = {place for place in NAMES if place in words}
    return not named or named == set(places)


def asked(text: Any, places: list[str]) -> bool:
    """Whether an answer asks one question, and that question names every place."""
    found = str(text or "")
    if found.count("?") != 1:
        return False
    question = re.split(r"[.!\n]", found[: found.index("?")])[-1].casefold()
    if set(_WORD.findall(question)) & _NOT:
        return False  # "Shall I not ...": a yes would mean the opposite
    return all(place in question for place in places)


def refusal(rt: Any, session_id: int, user: dict[str, Any], args: Any) -> str | None:
    """Why this call may not publish now, or None when the athlete said yes to exactly it."""
    if (user.get("page") or {}).get("spoken"):
        return SPOKEN
    with rt.engine.connect() as conn:
        row = (
            conn.execute(
                select(chat_message)
                .where(chat_message.c.session_id == session_id, chat_message.c.seq < user["seq"])
                .order_by(chat_message.c.seq.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
    # Only a finished answer: the page shows no text to publish under a broken one.
    if (
        row is None
        or row["role"] != "assistant"
        or row["status"] != "done"
        or not isinstance(args, dict)
    ):
        return HOW
    if row["updated_at"] < utc_now() - timedelta(hours=HOURS):
        return HOW
    offers = [t["publish"] for t in row["tools"] or [] if t.get("publish")]
    if len({o["id"] for o in offers}) != 1:
        return HOW  # nothing offered, or a yes that could be about either activity
    given = {
        "id": str(args.get("id")),
        "destination": str(args.get("destination")),
        "language": _language(args),
        "preview_version": str(args.get("preview_version")),
    }
    # The last preview of a place is the one he was asked about.
    last = {o["destination"]: o for o in offers}
    found = last.get(given["destination"])
    if found is None or any(found[k] != v for k, v in given.items()):
        return HOW
    places = sorted({p for o in last.values() for p in o["places"]})
    if not asked(row["text"], places) or not plain_yes(user.get("text"), places):
        return HOW
    return None
