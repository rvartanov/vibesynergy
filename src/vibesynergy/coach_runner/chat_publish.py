"""Publishing a done activity from the chat, on the athlete's yes, each time again.

Sending to Strava or Garmin is public and leaves VibeSynergy, so the model's word that the
athlete agreed is not enough. The chat's guard checks it in what is stored (``refusal``):

1. In one answer the AI coach read the preview (``offer`` keeps its version on the message).
   The app itself puts the question under that answer, naming every place the text goes to
   (``question``, ``settle``), so a yes is never one to a question the model made up.
   The page shows the exact text, read by the server and not retold by the model
   (``publish_card.js``).
2. The athlete's next message is a plain yes and nothing else (``plain_yes``), sent from a page
   that showed that answer as its last one (``last_answer``).
3. The call is for exactly that preview. ``publication.publish`` refuses a text that changed
   since. The places, and with the text sync his own name and text that go along, are looked
   up again, so what he said yes to is what is sent.

A yes counts for the turn it starts. Taking a published text away again, and sending a planned
workout to the watch by hand, stay on the page.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy import i18n
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import kb_language, publication, text_sync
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
_WORD = re.compile(r"[^\W\d_]+")
ASK = (
    "To publish: the page shows him the exact text under this answer, so do not repeat it. The "
    "app itself asks him under your answer whether it may be published on {places}. Ask no "
    "question yourself in this answer. Call vibesynergy_activity_publish with this "
    "preview_version only after his next message is a plain yes."
)
HOW = (
    "Not published: publishing needs the athlete's own yes, each time. Read "
    "vibesynergy_activity_publication_preview in this answer and ask no question yourself: the "
    "app then shows him the text and asks him. Publish in the next "
    "turn, when his message is a plain yes, with the same id, destination, language and "
    "preview_version."
)
NOT_NOW = (
    "This cannot be published from the chat now: what goes along with the text sync could not "
    "be read. Tell him he can publish it on the activity's own page, or try again later."
)
SPOKEN = (
    "Not published: this yes was spoken in a live conversation and can be misheard. Tell him to "
    "read the text on the screen and to type his yes in the message field. Read "
    "vibesynergy_activity_publication_preview again in this answer, so the app asks him again."
)


def _language(args: dict[str, Any]) -> str:
    return str(args.get("language") or "en")


def _places(rt: Any, destination: str) -> list[str]:
    targets = publication.targets(rt)
    # The same section, or with the text sync the name and public text, then also goes to the
    # other places he publishes to.
    more = destination in targets or text_sync.enabled(rt)
    return list(dict.fromkeys([destination, *(targets if more else [])]))


def question(rt: Any, places: list[str], *, publish: bool = True) -> str:
    """The one question a yes answers, in the app's language."""
    t = i18n.translator(kb_language.resolve_language(rt.settings, None))
    named = t(" and ").join(NAMES.get(p) or p for p in places)
    if publish:
        return t("May I publish this on {places}?", places=named)
    if named:
        return t("Shall I carry this out as shown, on {places}?", places=named)
    return t("Shall I carry this out as shown?")


def offer(rt: Any, args: Any, data: dict[str, Any]) -> dict[str, Any] | None:
    """What a preview offers to publish, kept on the answer; None when there is nothing to.
    Raises when what goes along with the text sync cannot be read."""
    if not isinstance(args, dict) or data.get("state") != "ready":
        return None
    if data.get("already_published") or not data.get("preview_version"):
        return None
    destination = str(args.get("destination"))
    places = _places(rt, destination)
    along = text_sync.going_along(rt, str(args.get("id")))
    return {
        "id": str(args.get("id")),
        "destination": destination,
        "language": _language(args),
        "preview_version": str(data["preview_version"]),
        "places": places,
        "along": along["version"] if along else None,
    }


def ask(found: dict[str, Any]) -> str:
    """What the model is told with a preview it can offer."""
    return ASK.format(places=" and ".join(NAMES.get(p) or p for p in found["places"]))


def _last(offers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per place the last preview: the one the question is about."""
    return {o["destination"]: o for o in offers}


def settle(rt: Any, text: str, tools: list[dict[str, Any]], *, done: bool) -> str:
    """The answer's text with the app's own question under it, for what it offers.

    When a yes would be unclear (the answer is not finished, asks something itself, or offers
    different things) nothing is asked and the offers are dropped, so the page shows none."""
    publishes = [t["publish"] for t in tools if t.get("publish")]
    asks = [t["ask"] for t in tools if t.get("ask")]
    if not publishes and not asks:
        return text
    one = (
        all(a == asks[0] for a in asks)
        if not publishes
        else not asks and len({o["id"] for o in publishes}) == 1
    )
    if not done or not one or "?" in text:
        for item in tools:
            item.pop("publish", None)
            item.pop("ask", None)
        return text
    if publishes:
        places = sorted({p for o in _last(publishes).values() for p in o["places"]})
        words = question(rt, places)
        for found in publishes:
            found["question"] = words
    else:
        words = asks[0]["question"]
    return f"{text}\n\n{words}".strip()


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


def asked(text: Any, wanted: Any) -> bool:
    """Whether an answer ends with exactly this question, and asks nothing else."""
    found = str(text or "")
    return bool(wanted) and found.count("?") == 1 and found.split("\n")[-1] == wanted


def last_answer(rt: Any, session_id: int, user: dict[str, Any]) -> dict[str, Any] | None:
    """The answer his message replies to: the last one, finished, not long ago, and the one
    his page showed. A yes from a page that ran behind is about something else."""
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
    # Only a finished answer: the page shows nothing to say yes to under a broken one.
    if row is None or row["role"] != "assistant" or row["status"] != "done":
        return None
    if row["updated_at"] < utc_now() - timedelta(hours=HOURS):
        return None
    if (user.get("page") or {}).get("seen") != str(row["id"]):
        return None
    return dict(row)


def refusal(rt: Any, session_id: int, user: dict[str, Any], args: Any) -> str | None:
    """Why this call may not publish now, or None when the athlete said yes to exactly it."""
    if (user.get("page") or {}).get("spoken"):
        return SPOKEN
    row = last_answer(rt, session_id, user)
    if row is None or not isinstance(args, dict):
        return HOW
    tools = row["tools"] or []
    offers = [t["publish"] for t in tools if t.get("publish")]
    if len({o["id"] for o in offers}) != 1 or any(t.get("ask") for t in tools):
        return HOW  # nothing offered, or a yes that could be about something else
    given = {
        "id": str(args.get("id")),
        "destination": str(args.get("destination")),
        "language": _language(args),
        "preview_version": str(args.get("preview_version")),
    }
    # The last preview of a place is the one he was asked about.
    last = _last(offers)
    found = last.get(given["destination"])
    if found is None or any(found[k] != v for k, v in given.items()):
        return HOW
    if not asked(row["text"], found.get("question")):
        return HOW
    if not plain_yes(user.get("text"), sorted({p for o in last.values() for p in o["places"]})):
        return HOW
    # His settings or his own text may have changed between the question and the yes.
    if set(_places(rt, given["destination"])) != set(found["places"]):
        return HOW
    try:
        along = text_sync.going_along(rt, given["id"])
    except Exception:  # what cannot be read cannot be what he said yes to
        return NOT_NOW
    if (along["version"] if along else None) != found.get("along"):
        return HOW
    return None
