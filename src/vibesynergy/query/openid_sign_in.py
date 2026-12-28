"""Log in with your own sign-in service (#1139, docs/design/own-sign-in-service.md).

An extra way in, off until ``vibesynergy sign-in-service set`` names a service. This module
keeps the state around the protocol (``core.openid_client``):

- The service (address, client id, secret) and the renewal tokens of open sessions are in the
  encrypted secret store.
- A sign-in on its way is random, used once, short-lived, and bound to the browser by a cookie
  (stored only as a SHA-256 hash); to connect an account also to the logged-in session.
- Issuer, client and subject together say who it is. Never a name or an e-mail address, and
  signing in never connects or makes an account.
- A session that came through the service counts for at most an hour on one answer. Then the
  service is asked again (``renew_if_due``): a no ends it, no answer keeps it closed.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from vibesynergy.core.openid_client import LEEWAY, Ended, Proven, Provider, ServiceError
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import auth_openid, auth_openid_request, auth_session

log = logging.getLogger(__name__)

SERVICE_DOC = "openid_service"  # in the encrypted secret store, both
SESSIONS_DOC = "openid_sessions"
CALLBACK_PATH = "/auth/openid/callback"
LOGOUT_PATH = "/auth/openid/logout"
REQUEST_TTL = timedelta(minutes=10)
MAX_REQUESTS = 200  # on their way at most: a flood cannot fill the table
LONGEST = timedelta(hours=1)  # how long one answer of the service counts at most
RENEW_BEFORE = timedelta(minutes=10)
RETRY = 15.0  # seconds before a renewal that got no answer is tried again


class SignInError(ValueError):
    """Refused; ``kind`` is the fixed word the page and the audit log get: expired, refused,
    unavailable, not_allowed, not_connected, taken, off."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class Service:
    issuer: str
    client_id: str
    name: str
    callback: str | None  # None: the portal has no address of its own to come back to
    provider: Provider


@dataclass(frozen=True)
class Grant:
    """What a session keeps of the sign-in it came from."""

    id: str
    sid: str | None
    until: datetime


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _store(settings: Any):
    from vibesynergy.core.secrets import SecretStore

    return SecretStore(settings.secrets_dir, "portal")


# --- the service ------------------------------------------------------------------------------

_providers: dict[tuple[str, str, str, tuple[str, ...]], Provider] = {}


def addresses(settings: Any) -> tuple[str, str] | None:
    """The return address and the sign-out address to register at the service, on the
    canonical address; None without one."""
    from vibesynergy.portal.hosts import canonical_url

    base = canonical_url(settings)
    return (base + CALLBACK_PATH, base + LOGOUT_PATH) if base else None


def service(settings: Any) -> Service | None:
    """The service that is set, or None: then this way in does not exist."""
    doc = _store(settings).get(SERVICE_DOC)
    if not doc:
        return None
    key = (doc["issuer"], doc["client_id"], doc["secret"], tuple(doc.get("strong") or ()))
    provider = _providers.get(key)
    if provider is None:
        _providers.clear()
        provider = _providers[key] = Provider(*key)
    found = addresses(settings)
    return Service(key[0], key[1], doc["name"], found[0] if found else None, provider)


def configure(
    engine: Engine,
    settings: Any,
    issuer: str,
    client_id: str,
    secret: str,
    name: str,
    strong: tuple[str, ...] = (),
) -> None:
    """Set the service. ``strong``: the ``acr`` values after which the second step here is not
    asked; without any it always is, when it is on. Another issuer or client knows people by
    other subjects, so then what was connected goes."""
    from vibesynergy.core.openid_client import clean_issuer

    issuer, client_id, secret = clean_issuer(issuer), client_id.strip(), secret.strip()
    name = " ".join(name.split())[:40]
    if not client_id or not secret or not name:
        raise ValueError("Give the client ID, the secret and a name for the button.")
    before = _store(settings).get(SERVICE_DOC) or {}
    if (before.get("issuer"), before.get("client_id")) != (issuer, client_id):
        forget(engine, settings)
    _store(settings).set(
        SERVICE_DOC,
        {
            "issuer": issuer,
            "client_id": client_id,
            "secret": secret,
            "name": name,
            "strong": sorted({v.strip() for v in strong if v.strip()}),
        },
    )


def switch_off(engine: Engine, settings: Any) -> None:
    _store(settings).delete(SERVICE_DOC)
    forget(engine, settings)


def on_own_address(found: Service, host: str | None) -> bool:
    """Is the page open on the address the service sends the browser back to? Only there does
    the browser have the cookie that finishes the sign-in."""
    return bool(found.callback) and (urlsplit(found.callback or "").netloc.lower()) == (
        (host or "").strip().lower()
    )


# --- a sign-in on its way ---------------------------------------------------------------------


def safe_next(value: str | None) -> str:
    """A page on this portal to open after signing in; anything else is the start page."""
    path = value or "/"
    if (
        len(path) > 500
        or not path.startswith("/")
        or path.startswith("//")
        or "\\" in path
        or any(ord(c) < 33 or ord(c) == 127 for c in path)
    ):
        return "/"
    return path


def begin(
    engine: Engine,
    found: Service,
    purpose: str,
    *,
    next_page: str = "/",
    session_id: str | None = None,
) -> tuple[str, str]:
    """The cookie value that binds this sign-in to the browser, and where the browser goes."""
    if not found.callback:
        raise SignInError("off")
    cookie, state, nonce = (secrets.token_urlsafe(32) for _ in range(3))
    verifier = secrets.token_urlsafe(48)
    try:
        url = found.provider.leave(
            found.callback, state, nonce, verifier, again=purpose == "connect"
        )
    except ServiceError as exc:
        raise SignInError("unavailable") from exc
    now, table = utc_now(), auth_openid_request
    with engine.begin() as conn:
        conn.execute(delete(table).where(table.c.expires_at <= now))
        if session_id:  # one at a time for a session
            conn.execute(delete(table).where(table.c.session_id == session_id))
        live = conn.execute(select(func.count()).select_from(table)).scalar_one()
        if live >= MAX_REQUESTS:
            oldest = select(table.c.id).order_by(table.c.created_at).limit(live - MAX_REQUESTS + 1)
            conn.execute(delete(table).where(table.c.id.in_(oldest)))
        conn.execute(
            insert(table).values(
                id=_hash(cookie),
                purpose=purpose,
                issuer=found.issuer,
                client_id=found.client_id,
                state=state,
                nonce=nonce,
                verifier=verifier,
                next=safe_next(next_page),
                session_id=session_id,
                created_at=now,
                expires_at=now + REQUEST_TTL,
            )
        )
    return cookie, url


def take(engine: Engine, found: Service, cookie: str | None) -> dict[str, Any]:
    """The sign-in this browser started, spent: a second use, an expired one, one for another
    service or from another browser is refused."""
    table = auth_openid_request
    with engine.begin() as conn:
        row = (
            conn.execute(select(table).where(table.c.id == _hash(cookie or ""))).mappings().first()
        )
        if row is None or row["purpose"] not in ("signin", "connect"):
            raise SignInError("expired")
        spent = conn.execute(delete(table).where(table.c.id == row["id"])).rowcount
    if (
        not spent
        or row["expires_at"] <= utc_now()
        or (row["issuer"], row["client_id"]) != (found.issuer, found.client_id)
    ):
        raise SignInError("expired")
    return dict(row)


def answer(found: Service, row: dict[str, Any], params: dict[str, str]) -> Proven:
    """What the service says, checked: the browser came back with ``params``."""
    if not hmac.compare_digest(params.get("state", "").encode(), row["state"].encode()):
        raise SignInError("refused")
    if params.get("iss", found.issuer) != found.issuer:  # RFC 9207
        raise SignInError("refused")
    if error := params.get("error"):
        raise SignInError("not_allowed" if error == "access_denied" else "refused")
    if not params.get("code") or not found.callback:
        raise SignInError("refused")
    try:
        return found.provider.exchange(
            params["code"], found.callback, row["verifier"], row["nonce"]
        )
    except ServiceError as exc:
        log.warning("A sign-in through the service failed: %s", exc)
        kind = "unavailable" if exc.kind == "unavailable" else "refused"
        raise SignInError(kind) from exc


# --- signing in -------------------------------------------------------------------------------


def connected(engine: Engine, account_id: int, found: Service) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(auth_openid).where(
                    auth_openid.c.account_id == account_id,
                    auth_openid.c.issuer == found.issuer,
                    auth_openid.c.client_id == found.client_id,
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def account_of(engine: Engine, found: Service, subject: str) -> int:
    with engine.connect() as conn:
        account_id = conn.execute(
            select(auth_openid.c.account_id).where(
                auth_openid.c.issuer == found.issuer,
                auth_openid.c.client_id == found.client_id,
                auth_openid.c.subject == subject,
            )
        ).scalar()
    if account_id is None:
        raise SignInError("not_connected")
    return int(account_id)


def _until(proven: Proven) -> datetime:
    return min(datetime.fromtimestamp(proven.expires_at, UTC), utc_now() + LONGEST)


def new_grant(settings: Any, proven: Proven) -> Grant:
    """Keep what renews the session, encrypted, under a key only the session's row names."""
    grant = Grant(secrets.token_urlsafe(24), proven.sid, _until(proven))
    if proven.refresh_token:
        store = _store(settings)
        with store.lock(SESSIONS_DOC):
            store.set(
                SESSIONS_DOC, {**(store.get(SESSIONS_DOC) or {}), grant.id: proven.refresh_token}
            )
    return grant


def prune(engine: Engine, settings: Any) -> None:
    """Renewal tokens of sessions that are gone go too."""
    store = _store(settings)
    if not store.get(SESSIONS_DOC):
        return
    with store.lock(SESSIONS_DOC):
        kept = dict(store.get(SESSIONS_DOC) or {})
        with engine.connect() as conn:
            live = set(
                conn.execute(
                    select(auth_session.c.openid_grant).where(
                        auth_session.c.openid_grant.is_not(None),
                        auth_session.c.expires_at > utc_now(),
                    )
                ).scalars()
            )
        if left := {k: v for k, v in kept.items() if k in live}:
            if left != kept:
                store.set(SESSIONS_DOC, left)
        else:
            store.delete(SESSIONS_DOC)


# --- keeping a session ------------------------------------------------------------------------

_no_answer: dict[str, float] = {}  # session -> when its last renewal got no answer
_renewing = threading.Lock()


def _due(engine: Engine, session_id: str) -> tuple[dict[str, Any], bool] | None:
    """The session when its last answer (nearly) ran out, and whether it still counts."""
    from vibesynergy.query.auth import SESSION_IDLE

    with engine.connect() as conn:
        row = (
            conn.execute(select(auth_session).where(auth_session.c.id == session_id))
            .mappings()
            .first()
        )
    now = utc_now()
    if (
        row is None
        or row["openid_until"] is None
        or not row["mfa_ok"]
        or row["expires_at"] <= now
        or row["last_seen"] + SESSION_IDLE <= now
        or row["openid_until"] - RENEW_BEFORE > now
    ):
        return None
    return dict(row), row["openid_until"] > now


def _just_tried(session_id: str) -> bool:
    return time.monotonic() - _no_answer.get(session_id, float("-inf")) < RETRY


def renew_if_due(engine: Engine, settings: Any, token: str | None) -> None:
    """Ask the service whether the session behind this cookie may go on, when its last answer
    is about to run out or did. One at a time: a renewal token works once."""
    if not token:
        return
    session_id = _hash(token)
    found = _due(engine, session_id)
    if found is None:
        return
    _, counts = found
    if _just_tried(session_id):
        return
    # A session that still counts does not wait for a renewal another request is doing.
    if not _renewing.acquire(blocking=not counts):
        return
    try:
        store = _store(settings)
        with store.lock(SESSIONS_DOC):  # also across processes
            again = _due(engine, session_id)
            # Whoever waited here does not ask a silent service once more, one after another.
            if again is not None and not _just_tried(session_id):
                _renew(engine, settings, store, again[0])
    finally:
        _renewing.release()


def _renew(engine: Engine, settings: Any, store: Any, row: dict[str, Any]) -> None:
    """Call with the lock on ``SESSIONS_DOC`` held."""
    session_id, grant = row["id"], row["openid_grant"]
    tokens = dict(store.get(SESSIONS_DOC) or {})
    current = service(settings)
    link = connected(engine, row["account_id"], current) if current else None
    refresh = tokens.get(grant)
    if current is None or link is None or not refresh:
        return  # nothing to ask with: the session stops when its last answer runs out
    ends = False
    try:
        proven = current.provider.renew(refresh)
        if proven.subject != link["subject"]:
            raise ServiceError("refused", "sub")
    except ServiceError as exc:
        if exc.kind == "unavailable":
            if len(_no_answer) > 1000:
                _no_answer.clear()
            _no_answer[session_id] = time.monotonic()
            return
        log.info("A session through the sign-in service is over: %s", exc)
        ends, proven = True, None
    _no_answer.pop(session_id, None)
    if ends or proven is None:
        tokens.pop(grant, None)
        # Expired, not deleted: a missing row means "revoked" and drops the browser's drafts.
        values: dict[str, Any] = {"expires_at": utc_now()}
    else:
        tokens[grant] = proven.refresh_token or refresh
        values = {"openid_until": _until(proven), "openid_sid": proven.sid or row["openid_sid"]}
    # The new token first: when the process stops in between, the old one would end the sign-in.
    store.set(SESSIONS_DOC, tokens)
    with engine.begin() as conn:
        conn.execute(update(auth_session).where(auth_session.c.id == session_id).values(**values))


def _end_sessions(conn: Any, *where: Any) -> int:
    return conn.execute(
        delete(auth_session).where(auth_session.c.openid_until.is_not(None), *where)
    ).rowcount


def signed_out(engine: Engine, settings: Any, found: Service, ended: Ended) -> int:
    """The service says a sign-in ended: the sessions from it end, or without a session id
    all that came through the service for that person. Other sessions go on."""
    with engine.begin() as conn:
        if ended.sid is not None:
            gone = _end_sessions(conn, auth_session.c.openid_sid == ended.sid)
        else:
            account = select(auth_openid.c.account_id).where(
                auth_openid.c.issuer == found.issuer,
                auth_openid.c.client_id == found.client_id,
                auth_openid.c.subject == ended.subject,
            )
            gone = _end_sessions(conn, auth_session.c.account_id.in_(account))
    if gone:
        prune(engine, settings)
    return gone


# --- connecting -------------------------------------------------------------------------------


def hold(
    engine: Engine, cookie: str, row: dict[str, Any], session_id: str | None, proven: Proven
) -> None:
    """The service answered a request to connect: keep who it is until the person says yes."""
    if not session_id or row["session_id"] != session_id:
        raise SignInError("expired")
    # Signed in for this request, not somebody who still was on a shared computer.
    started = row["created_at"].timestamp()
    if proven.signed_in_at is None or proven.signed_in_at < started - LEEWAY:
        raise SignInError("refused")
    values = {
        **row,
        "purpose": "confirm",
        "subject": proven.subject,
        "name": proven.name,
        "expires_at": utc_now() + REQUEST_TTL,
    }
    with engine.begin() as conn:
        conn.execute(insert(auth_openid_request).values(**{**values, "id": _hash(cookie)}))


def held(engine: Engine, found: Service, session_id: str) -> dict[str, Any] | None:
    table = auth_openid_request
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(table).where(
                    table.c.session_id == session_id,
                    table.c.purpose == "confirm",
                    table.c.issuer == found.issuer,
                    table.c.client_id == found.client_id,
                    table.c.expires_at > utc_now(),
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def drop_held(engine: Engine, session_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            delete(auth_openid_request).where(auth_openid_request.c.session_id == session_id)
        )


def connect(
    engine: Engine, found: Service, cookie: str | None, session_id: str, account_id: int
) -> str:
    """The yes: the account and the person at the service belong together. Returns the name."""
    row = held(engine, found, session_id)
    if row is None or not cookie or row["id"] != _hash(cookie):
        raise SignInError("expired")
    try:
        with engine.begin() as conn:
            table = auth_openid_request
            if not conn.execute(delete(table).where(table.c.id == row["id"])).rowcount:
                raise SignInError("expired")
            conn.execute(
                insert(auth_openid).values(
                    account_id=account_id,
                    issuer=row["issuer"],
                    client_id=row["client_id"],
                    subject=row["subject"],
                    name=row["name"] or "",
                    connected_at=utc_now(),
                )
            )
    except IntegrityError:
        raise SignInError("taken") from None
    return row["name"] or ""


def disconnect(engine: Engine, settings: Any, account_id: int) -> bool:
    """Forget the connection; the sessions that came through it end."""
    with engine.begin() as conn:
        gone = conn.execute(
            delete(auth_openid).where(auth_openid.c.account_id == account_id)
        ).rowcount
        _end_sessions(conn, auth_session.c.account_id == account_id)
    prune(engine, settings)
    return bool(gone)


def forget(engine: Engine, settings: Any) -> int:
    """Every connection, open sign-in and session of the service goes (command line)."""
    with engine.begin() as conn:
        conn.execute(delete(auth_openid_request))
        gone = conn.execute(delete(auth_openid)).rowcount
        _end_sessions(conn)
    prune(engine, settings)
    return gone
