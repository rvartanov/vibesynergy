"""Full AI mode (#844), step 2: a message the AI coach starts itself in the main chat.

Only the holder of full AI mode may do this, and the server checks it on every call, so
switching the mode off stops it at once. The message is stored in the main chat; the push is
only the doorbell: a fixed line without details that opens the chat at that message.

* **Daily maximum:** ``messages_per_day`` of the setting, counted per local day.
* **No repeat:** each message names what it is ``about``. While the athlete has not written
  since, a second message about the same thing is refused.
* **Contact window (#119):** outside it the message is stored and its push waits.
* **Changes (step 4):** a message about plan changes the AI coach made by itself carries
  them with their Undo. The athlete must be able to see every change, so it is stored even
  past the maximum; its push then stays away. Each change is told once.
* **Urgent:** one message a day may skip the maximum and the window, and only when today's
  advice meets the window's own urgent exception (``contact.urgent``). The server decides
  that from the stored advice; the AI coach only asks for it.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from vibesynergy import alerts, i18n
from vibesynergy.coach_runner import contact, report
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import chat

log = logging.getLogger(__name__)

LOCK = "chat_start"  # one start at a time, so two can never both be the last of the day
HELD_KEY = "chat-start"  # one push waits, however many messages were written at night
_ABOUT = re.compile(r"^[a-z0-9][a-z0-9:_.-]{0,79}$")
SUBJECT = "Your AI coach"
# What a lock screen may show: that there is something, never what it is about.
PUSH = {
    "message": "Your AI coach has a message for you.",
    "question": "Your AI coach has a question for you.",
    "change": "Your AI coach changed your training.",
}


def refused(rt, client: str) -> str | None:
    """Why this connection may not start a message now; None when it may."""
    spec = runner_settings.load(rt).full_ai
    if not spec["active"]:
        return "Full AI mode is off: answer the athlete's messages, but do not start one."
    if spec["holder"] != client:
        return "Another AI coach has full AI mode; only that one starts messages."
    return None


def _urgent_now(rt, now: datetime) -> bool:
    from vibesynergy.query import daily_advice

    day = now.astimezone(contact.zone(rt)).date()
    entry = daily_advice.newest_version(rt, day)
    return entry is not None and contact.urgent(rt, entry, day, now)


def link(message_id: int) -> str:
    """The main chat, opened at one message."""
    return f"/#/coach/chats/main?message={int(message_id)}"


def change_items(
    engine, author: str, changes: list[int] | None, revision: int | None = None
) -> list[dict[str, Any]]:
    """The AI coach's own changes a message tells about, as the chat keeps a tool call."""
    from vibesynergy.query import chat_approval, chat_changes, full_ai_changes, plan_revision

    told = chat.told_changes(engine)
    out: list[dict[str, Any]] = []
    if revision is not None:
        found = plan_revision.get(engine, int(revision))
        if found is not None and found["status"] != plan_revision.APPLIED:
            raise chat.ChatError(f"Revision {revision} was undone.", "changes")
        if (
            found is None
            or not (found["cause"] or {}).get(full_ai_changes.KIND)
            or found["author"] != author
        ):
            raise chat.ChatError(f"{revision} is not a revision you made by yourself.", "changes")
        link = plan_revision.revision_link(int(revision))
        if link in chat.told_links(engine):
            raise chat.ChatError(f"You told about revision {revision} already.", "changes")
        out.append(
            {
                "tool": "vibesynergy_plan_concept_submit",
                "ok": True,
                "write": True,
                "undo": {"link": link},
                "link": link,
            }
        )
    for ident in dict.fromkeys(changes or []):
        row = chat_approval.get(engine, int(ident))
        if row is None or row["kind"] != full_ai_changes.KIND or row["author"] != author:
            raise chat.ChatError(f"{ident} is not a change you made by yourself.", "changes")
        if row["status"] != chat_approval.APPLIED:
            raise chat.ChatError(f"Change {ident} was undone.", "changes")
        if row["id"] in told:
            raise chat.ChatError(f"You told about change {ident} already.", "changes")
        out.append(
            {
                "tool": row["tool"],
                "ok": True,
                "write": True,
                "undo": {"plan_chat_change": row["id"]},
                "link": row["link"],
                "what": chat_changes.describe(
                    engine, row["tool"], row["arguments"], {"change_id": row["id"]}
                ),
            }
        )
    return out


def proposal_item(engine, author: str, proposal: int) -> dict[str, Any]:
    """The open proposal a question is about: the message shows it as waiting, so a yes to
    that message can only mean this change (``full_ai_changes.chat_yes``)."""
    from vibesynergy.query import chat_changes, plan_proposals

    row = plan_proposals.get(engine, int(proposal))
    if row is None or row["author"] != author or row["status"] != plan_proposals.OPEN:
        raise chat.ChatError(f"{proposal} is not an open proposal of yours.", "proposal")
    found = chat_changes.describe(engine, row["tool"], row["arguments"], {})
    return {
        "tool": row["tool"],
        "ok": True,
        "write": True,
        "waiting": True,
        "proposal": row["id"],
        "link": plan_proposals.proposal_link(row["id"]),
        **({"what": found} if found else {}),
    }


def start(
    rt,
    client: str,
    author: str,
    text: Any,
    *,
    kind: str,
    about: str,
    key: str,
    urgent: bool = False,
    changes: list[int] | None = None,
    revision: int | None = None,
    proposal: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Store the message and ring the doorbell. Raises ``chat.ChatError`` when it may not."""
    now = now or utc_now()
    if kind not in PUSH:
        raise chat.ChatError(f"kind is one of {', '.join(PUSH)}.")
    about = str(about or "").strip().lower()
    if not _ABOUT.match(about):
        raise chat.ChatError(
            'about is a short stable id of the subject, e.g. "session:2026-01-31" or "sleep".'
        )
    with runner_settings.store(rt).lock(LOCK):
        if problem := refused(rt, client):
            raise chat.ChatError(problem, "full_ai")
        day = now.astimezone(contact.zone(rt)).date()
        told = (
            []
            if chat.started(rt.engine, key)
            else change_items(rt.engine, author, changes, revision)
        )
        shown = (
            [proposal_item(rt.engine, author, proposal)]
            if proposal is not None and not chat.started(rt.engine, key)
            else []
        )
        found = chat.coach_started(
            rt.engine,
            text,
            key=key,
            about=about,
            author=author,
            day=day,
            limit=runner_settings.load(rt).full_ai["messages_per_day"],
            urgent=urgent and _urgent_now(rt, now),
            tools=told,
            shown=shown,
            now=now,
        )
    if found["replayed"]:
        return {**found, "delivery": "sent before"}
    if found["quiet"]:
        return {**found, "delivery": "in the chat only"}
    return {**found, "delivery": _ring(rt, found["message"]["id"], kind, found["urgent"], now)}


def _ring(rt, message_id: int, kind: str, urgent: bool, now: datetime) -> str:
    """The push (or mail), on the channels chosen for messages from the AI coach. The stored
    message stands whatever happens here."""
    try:
        tr = i18n.translator(report.language(rt.settings, rt.engine))
        chosen = alerts.routes(rt.settings).get("daily_coach", [])
        subject, line, url = tr(SUBJECT), tr(PUSH[kind]), link(message_id)
        address = alerts.portal_url(rt, url.removeprefix("/"))
        # A mail needs the link in its text; a push opens it by itself.
        bodies = {"push": line, "email": f"{line}\n\n{address}".strip()}
        bodies = {channel: body for channel, body in bodies.items() if channel in chosen}
        if bodies and not contact.allowed(rt, urgent=urgent, now=now):
            for channel, body in bodies.items():
                key = f"{HELD_KEY}:{channel}"
                contact.hold_message(
                    rt, key=key, subject=subject, body=body, only=[channel], url=url
                )
            return "waits for the contact window"
        used = [
            channel
            for channel, body in bodies.items()
            if alerts.deliver(rt, subject, body, only=[channel], url=url)
        ]
        return "sent" if used else "in the chat only"
    except Exception:
        log.exception("the push for a message the AI coach started failed")
        return "in the chat only"
