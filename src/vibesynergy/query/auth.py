"""Portal login: one account per installation, safe to put on the internet.

- The account is made at install time with an email address only (``vibesynergy init
  --email``). Its first login is a link; on that first visit the athlete sets a password.
- Passwords are hashed with scrypt (``hashlib.scrypt``, random salt, constant-time compare).
- Login links, password-reset links and mailed 2FA codes are one-time tokens: random,
  stored only as a SHA-256 hash, short-lived, and spent on first use.
- Second factor, optional: a code by mail and an authenticator app (TOTP, RFC 6238) with
  one-time backup codes, each on or off by itself (a passkey is its own way in, see
  ``passkey``). The TOTP secret, and a setup still waiting for its first code, are kept in
  the encrypted secret store.
- Sessions: a random cookie value, stored only hashed, with an idle and an absolute
  lifetime. A new session at every login; "log out everywhere" ends them all.
- Failed attempts are counted per client address, for IPv6 per /64 network (past the limit,
  that address or network is refused for a while) and per email (past the limit, each further
  attempt from an address that never logged in waits a little longer, up to a minute; it never
  locks the right password out for long). Answers never say whether an address exists.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Connection, Engine

from vibesynergy.core.client_ip import count_key
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import auth_account, auth_attempt, auth_session, auth_token

# Tokens and their lifetimes.
LINK_TTL = timedelta(minutes=15)  # login link and password-reset link
CODE_TTL = timedelta(minutes=10)  # 2FA code by mail
SETUP_TTL = timedelta(hours=24)  # the first login link from the installer
SESSION_IDLE = timedelta(days=14)
SESSION_MAX = timedelta(days=60)
PENDING_TTL = timedelta(minutes=10)  # a session waiting for its second factor
SESSION_KEPT = timedelta(days=30)  # how long clean() keeps the row of an expired session

# Brute-force brake: failures in WINDOW before LOCK applies to a client address. For the
# email, past MAX_FAILURES_EMAIL each attempt waits EMAIL_DELAY, doubling per failure, up to
# EMAIL_DELAY_MAX after the last one: a stranger guessing cannot keep the owner out.
WINDOW = timedelta(minutes=15)
MAX_FAILURES_EMAIL = 5
MAX_FAILURES_CLIENT = 20
LOCK = timedelta(minutes=15)
EMAIL_DELAY = timedelta(seconds=2)
EMAIL_DELAY_MAX = timedelta(minutes=1)
# An address that logged in before is known this long (its successful attempts are kept).
KNOWN_CLIENT = timedelta(days=60)

MIN_PASSWORD = 12
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "dklen": 32}
BACKUP_CODES = 10
SECRET_DOC = "auth_totp"  # in the encrypted secret store
TOTP_STEP = 30
TOTP_DIGITS = 6
SETUP_PENDING_TTL = timedelta(minutes=30)  # an authenticator setup waiting for its first code

# The most common passwords and keyboard runs; a long, unusual one is what counts.
COMMON = frozenset(
    {
        "123456789012",
        "password1234",
        "passwordpassword",
        "qwertyuiopas",
        "wachtwoord12",
        "welkom123456",
        "iloveyou1234",
        "111111111111",
        "abcdefghijkl",
        "letmein12345",
        "administrator",
        "000000000000",
    }
)


class AuthError(ValueError):
    """Refused; the message is plain English for the page to translate."""


@dataclass(frozen=True)
class Session:
    id: str  # the stored hash
    account_id: int
    mfa_ok: bool
    # Through your own sign-in service: until when its last answer counts (openid_sign_in).
    openid_until: datetime | None = None


# --- helpers ---------------------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _norm(email: str) -> str:
    return (email or "").strip().lower()


def _token() -> str:
    return secrets.token_urlsafe(32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, maxmem=64 * 1024 * 1024, **SCRYPT)
    params = f"{SCRYPT['n']}:{SCRYPT['r']}:{SCRYPT['p']}"
    return f"scrypt${params}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        # Burn the same time as a real check, so timing says nothing.
        hashlib.scrypt(b"x", salt=b"0" * 16, maxmem=64 * 1024 * 1024, **SCRYPT)
        return False
    _, params, salt, digest = stored.split("$")
    n, r, p = (int(x) for x in params.split(":"))
    want = base64.b64decode(digest)
    got = hashlib.scrypt(
        password.encode(),
        salt=base64.b64decode(salt),
        n=n,
        r=r,
        p=p,
        dklen=len(want),
        maxmem=64 * 1024 * 1024,
    )
    return hmac.compare_digest(got, want)


def check_password(password: str, email: str) -> None:
    """A new password: long enough, not a common one, not the email address."""
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AuthError("Use at least 12 characters.")
    if len(password) > 256:
        raise AuthError("Use at most 256 characters.")
    low = password.lower()
    if (
        low in COMMON
        or len(set(low)) < 4
        or low == _norm(email)
        or _norm(email).split("@")[0] == low
    ):
        raise AuthError("This password is too easy to guess. Choose a longer, less common one.")


# --- TOTP (RFC 6238) ------------------------------------------------------------------------


def _totp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**TOTP_DIGITS).zfill(TOTP_DIGITS)


def totp_check(
    secret: str, code: str, *, last: int | None = None, now: float | None = None
) -> int | None:
    """The counter the code belongs to (now ±1 step), or None. A code is never used twice."""
    code = (code or "").strip().replace(" ", "")
    if not code.isdigit() or len(code) != TOTP_DIGITS:
        return None
    current = int((now if now is not None else time.time()) // TOTP_STEP)
    for counter in (current - 1, current, current + 1):
        if last is not None and counter <= last:
            continue
        if hmac.compare_digest(_totp(secret, counter), code):
            return counter
    return None


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def otpauth_uri(secret: str, email: str) -> str:
    from urllib.parse import quote

    label = quote(f"VibeSynergy:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer=VibeSynergy&digits=6&period=30"


# --- the account -----------------------------------------------------------------------------


def account(engine: Engine) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = conn.execute(select(auth_account).limit(1)).mappings().first()
    return dict(row) if row else None


def create_account(engine: Engine, email: str) -> dict[str, Any]:
    """The installation's one account, by email only; the password follows at first login."""
    email = _norm(email)
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 254:
        raise AuthError("Give a valid email address.")
    if account(engine) is not None:
        raise AuthError("This installation already has an account.")
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            insert(auth_account).values(
                email=email,
                password_hash=None,
                mfa_totp=False,
                mfa_mail=False,
                created_at=now,
                updated_at=now,
            )
        )
    found = account(engine)
    assert found is not None
    return found


def set_password(
    engine: Engine,
    account_id: int,
    password: str | None,
    *,
    keep: str | None = None,
    password_hash: str | None = None,
) -> None:
    """A new password ends every other session (``keep`` is the session that set it) and
    every link and code sent before it (#310). ``password_hash``: a password already checked
    and hashed (a reset waiting for its second factor)."""
    acc = account(engine)
    if acc is None or acc["id"] != account_id:
        raise AuthError("No account.")
    if password_hash is None:
        check_password(password or "", acc["email"])
        password_hash = hash_password(password or "")
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            update(auth_account)
            .where(auth_account.c.id == account_id)
            .values(password_hash=password_hash, password_set_at=now, updated_at=now)
        )
        stmt = delete(auth_session).where(auth_session.c.account_id == account_id)
        if keep:
            stmt = stmt.where(auth_session.c.id != keep)
        conn.execute(stmt)
        _end_links(conn, account_id)


def _end_links(conn: Any, account_id: int) -> None:
    """Every unused sign-in link, reset link and mailed code of the account stops working."""
    conn.execute(delete(auth_token).where(auth_token.c.account_id == account_id))


# A reset while the second factor is on (#310): the new password is stored only after that
# factor passed, for the session that waits for it.
RESET_DOC = "auth_reset_pending"


def hold_reset(settings: Any, pending_token: str, password_hash: str) -> None:
    _store(settings).set(
        RESET_DOC,
        {
            "session": _hash(pending_token),
            "password_hash": password_hash,
            "until": (utc_now() + PENDING_TTL).isoformat(),
        },
    )


def finish_reset(engine: Engine, settings: Any, pending_token: str) -> None:
    """The second factor passed: store a new password held for this session, if any. The
    session itself stays (it becomes the full one); every other one ends."""
    store = _store(settings)
    doc = dict(store.get(RESET_DOC) or {})
    if not doc or doc.get("session") != _hash(pending_token):
        return
    store.set(RESET_DOC, {})
    if datetime.fromisoformat(doc["until"]) < utc_now():
        return
    current = session(engine, pending_token, touch=False)
    if current is None:
        return
    set_password(
        engine,
        current.account_id,
        None,
        keep=_hash(pending_token),
        password_hash=doc["password_hash"],
    )


# --- one-time tokens -------------------------------------------------------------------------


def mfa_mail_purpose(session_id: str) -> str:
    """Keep resends and consumption within one pending sign-in attempt."""
    return f"mfa_mail:{_hash(session_id)}"


def _token_hash(token: str, purpose: str) -> str:
    # Six-digit codes can coincide across sessions; they must still be separate rows.
    return _hash(f"{purpose}:{token}" if purpose.startswith("mfa_mail:") else token)


def issue_token(engine: Engine, account_id: int, purpose: str, ttl: timedelta) -> str:
    """A new link or code. An earlier unused code or setup link stops working; earlier login
    and reset links stay good until they expire, so a stranger asking for a link cannot
    cancel the one the owner is about to click (how many are sent is bounded, see
    ``mail_allowed``)."""
    token = (
        "".join(secrets.choice("0123456789") for _ in range(6))
        if purpose == "mfa_mail" or purpose.startswith("mfa_mail:")
        else _token()
    )
    now = utc_now()
    with engine.begin() as conn:
        stale = [auth_token.c.account_id == account_id, auth_token.c.purpose == purpose]
        if purpose in ("login", "reset"):
            stale.append(auth_token.c.expires_at <= now)
        else:
            stale.append(auth_token.c.used_at.is_(None))
        conn.execute(delete(auth_token).where(*stale))
        conn.execute(
            insert(auth_token).values(
                hash=_token_hash(token, purpose),
                account_id=account_id,
                purpose=purpose,
                created_at=now,
                expires_at=now + ttl,
            )
        )
    return token


def use_token(engine: Engine, token: str, purpose: str) -> int | None:
    """The account the token belongs to, spending it; None when unknown, used or expired."""
    now = utc_now()
    with engine.begin() as conn:
        row = (
            conn.execute(
                select(auth_token).where(
                    auth_token.c.hash == _token_hash(token or "", purpose),
                    auth_token.c.purpose == purpose,
                )
            )
            .mappings()
            .first()
        )
        if row is None or row["used_at"] is not None or row["expires_at"] <= now:
            return None
        spent = conn.execute(
            update(auth_token)
            .where(auth_token.c.hash == row["hash"], auth_token.c.used_at.is_(None))
            .values(used_at=now)
        ).rowcount
        return row["account_id"] if spent else None


# --- brute-force brake ----------------------------------------------------------------------


def _client_key(client: str) -> str:
    return f"client:{count_key(client)}"


def _record(engine: Engine, key: str, ok: bool) -> None:
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(insert(auth_attempt).values(key=key, at=now, ok=ok))
        # Two days of history; a client's successful logins longer, so it stays known.
        conn.execute(
            delete(auth_attempt).where(
                auth_attempt.c.at < now - timedelta(days=2),
                ~(
                    auth_attempt.c.ok.is_(True)
                    & auth_attempt.c.key.like("client:%")
                    & (auth_attempt.c.at >= now - KNOWN_CLIENT)
                ),
            )
        )


def known_client(engine: Engine, client: str) -> bool:
    """This address logged in successfully before (within ``KNOWN_CLIENT``)."""
    if not client:
        return False
    with engine.connect() as conn:
        return (
            conn.execute(
                select(auth_attempt.c.id)
                .where(
                    auth_attempt.c.key == _client_key(client),
                    auth_attempt.c.ok.is_(True),
                    auth_attempt.c.at >= utc_now() - KNOWN_CLIENT,
                )
                .limit(1)
            ).first()
            is not None
        )


def email_wait(engine: Engine, email: str, *, now: datetime | None = None) -> timedelta:
    """How long the next attempt for this email must still wait: nothing for the first
    ``MAX_FAILURES_EMAIL`` failures in ``WINDOW``, then ``EMAIL_DELAY`` doubling per failure
    (at most ``EMAIL_DELAY_MAX``), counted from the last failure."""
    now = now or utc_now()
    with engine.connect() as conn:
        times = (
            conn.execute(
                select(auth_attempt.c.at).where(
                    auth_attempt.c.key == f"email:{_norm(email)}",
                    auth_attempt.c.ok.is_(False),
                    auth_attempt.c.at >= now - WINDOW,
                )
            )
            .scalars()
            .all()
        )
    extra = len(times) - MAX_FAILURES_EMAIL
    if extra < 0:
        return timedelta(0)
    delay = min(EMAIL_DELAY_MAX, EMAIL_DELAY * 2 ** min(extra, 16))
    return max(timedelta(0), max(times) + delay - now)


def lock_reason(engine: Engine, email: str, client: str) -> str | None:
    """``"client"``: too many recent failures from this address (a hard lock, ``LOCK``).
    ``"email"``: this email's growing delay has not passed yet (not for an address that
    logged in before). None: the attempt may go ahead."""
    since = utc_now() - max(WINDOW, LOCK)
    with engine.connect() as conn:
        client_failures = conn.execute(
            select(func.count())
            .select_from(auth_attempt)
            .where(
                auth_attempt.c.key == _client_key(client),
                auth_attempt.c.ok.is_(False),
                auth_attempt.c.at >= since,
            )
        ).scalar_one()
    if client_failures >= MAX_FAILURES_CLIENT:
        return "client"
    if email_wait(engine, email) > timedelta(0) and not known_client(engine, client):
        return "email"
    return None


def locked(engine: Engine, email: str, client: str) -> bool:
    return lock_reason(engine, email, client) is not None


def clear_lockout(engine: Engine, email: str) -> int:
    """Forget the failed logins that lock this address and every client (the mail counters
    stay). For the command line, where shell access already proves ownership."""
    with engine.begin() as conn:
        gone = conn.execute(
            delete(auth_attempt).where(
                auth_attempt.c.ok.is_(False),
                (auth_attempt.c.key == f"email:{_norm(email)}")
                | auth_attempt.c.key.like("client:%"),
            )
        )
    return gone.rowcount


MAX_MAILS_CLIENT = 3
MAX_MAILS_ALL = 6


def mail_allowed(engine: Engine, purpose: str, client: str) -> bool:
    """May a login or reset link be mailed now? Counts the mail when it may.

    A few per quarter of an hour, per visitor and in total, so nobody can fill the mailbox.
    Deliberately apart from the wrong-password brake: someone guessing passwords must not
    be able to close the one way back in. For the same reason an address that logged in
    before is held to its own count only: strangers using up the total cannot stop it.
    """
    since = utc_now() - WINDOW
    keys = {
        f"mail:{purpose}:{count_key(client)}": MAX_MAILS_CLIENT,
        f"mail:{purpose}": MAX_MAILS_ALL,
    }
    limits = dict(keys)
    if known_client(engine, client):
        del limits[f"mail:{purpose}"]
    with engine.connect() as conn:
        for key, most in limits.items():
            sent = conn.execute(
                select(func.count())
                .select_from(auth_attempt)
                .where(auth_attempt.c.key == key, auth_attempt.c.at >= since)
            ).scalar_one()
            if sent >= most:
                return False
    for key in keys:
        _record(engine, key, True)
    return True


MAX_CEREMONIES_CLIENT = 30


def ceremony_allowed(engine: Engine, client: str, way: str = "passkey") -> bool:
    """May this visitor start another sign-in of this kind now? Counts it when it may: a few
    dozen per quarter of an hour, so nobody can flood out other people's ceremonies (#405)."""
    key, now = f"{way}:{count_key(client)}", utc_now()
    with engine.begin() as conn:  # count and record in one transaction
        started = conn.execute(
            select(func.count())
            .select_from(auth_attempt)
            .where(auth_attempt.c.key == key, auth_attempt.c.at >= now - WINDOW)
        ).scalar_one()
        if started >= MAX_CEREMONIES_CLIENT:
            return False
        conn.execute(insert(auth_attempt).values(key=key, at=now, ok=True))
    return True


def note_client_attempt(engine: Engine, client: str, ok: bool) -> None:
    """A passkey attempt: it names no address, so it counts against the visitor only. Junk
    answers from a stranger must not build up the owner's email delay (#405)."""
    _record(engine, _client_key(client), ok)


def note_attempt(engine: Engine, email: str, client: str, ok: bool) -> None:
    _record(engine, f"email:{_norm(email)}", ok)
    _record(engine, _client_key(client), ok)


# --- sessions -------------------------------------------------------------------------------


def new_session(
    engine: Engine,
    account_id: int,
    *,
    mfa_ok: bool,
    client: str = "",
    agent: str = "",
    openid: dict[str, Any] | None = None,
    still: Callable[[Connection], None] | None = None,
) -> str:
    """A fresh session; the cookie gets the returned value, the database only its hash.
    ``openid``: the columns of a session that came through your own sign-in service. ``still``
    raises when the session may not come any more; it looks inside the same transaction, so
    nothing can end a sign-in between that look and the session."""
    token = _token()
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            insert(auth_session).values(
                id=_hash(token),
                account_id=account_id,
                created_at=now,
                last_seen=now,
                expires_at=now + (SESSION_MAX if mfa_ok else PENDING_TTL),
                mfa_ok=mfa_ok,
                client=client[:64],
                agent=agent[:200],
                **(openid or {}),
            )
        )
        if still:
            still(conn)
    return token


def session(engine: Engine, token: str | None, *, touch: bool = True) -> Session | None:
    """The live session for a cookie value, or None. Each use moves the idle limit."""
    if not token:
        return None
    now = utc_now()
    with engine.connect() as conn:
        row = (
            conn.execute(select(auth_session).where(auth_session.c.id == _hash(token)))
            .mappings()
            .first()
        )
    if row is None or row["expires_at"] <= now or row["last_seen"] + SESSION_IDLE <= now:
        return None
    if row["openid_until"] is not None and row["openid_until"] <= now:
        return None  # the sign-in service must say yes again first (openid_sign_in)
    if touch and now - row["last_seen"] > timedelta(minutes=5):
        with engine.begin() as conn:
            conn.execute(
                update(auth_session).where(auth_session.c.id == row["id"]).values(last_seen=now)
            )
    return Session(row["id"], row["account_id"], bool(row["mfa_ok"]), row["openid_until"])


def session_revoked(engine: Engine, token: str | None) -> bool:
    """A cookie whose session is gone: logged out or revoked (an expired session keeps its
    row, so it is not "revoked": the same athlete signing in again keeps their drafts)."""
    if not token:
        return False
    with engine.connect() as conn:
        return (
            conn.execute(select(auth_session.c.id).where(auth_session.c.id == _hash(token))).first()
            is None
        )


def complete_mfa(engine: Engine, token: str, *, client: str = "", agent: str = "") -> str:
    """The second factor passed: the waiting session is replaced by a full one. In one step:
    a session that was ended meanwhile does not come back, and none is used twice."""
    now, fresh = utc_now(), _token()
    with engine.begin() as conn:
        row = (
            conn.execute(
                delete(auth_session)
                .where(auth_session.c.id == _hash(token), auth_session.c.mfa_ok.is_(False))
                .returning(*auth_session.c)
            )
            .mappings()
            .first()
        )
        if (
            row is None
            or row["expires_at"] <= now
            or (row["openid_until"] is not None and row["openid_until"] <= now)
        ):
            raise AuthError("The login has expired. Start again.")
        conn.execute(
            insert(auth_session).values(
                {
                    **row,
                    "id": _hash(fresh),
                    "created_at": now,
                    "last_seen": now,
                    "expires_at": now + SESSION_MAX,
                    "mfa_ok": True,
                    "client": client[:64],
                    "agent": agent[:200],
                }
            )
        )
    return fresh


def end_session(engine: Engine, token: str | None) -> None:
    if token:
        with engine.begin() as conn:
            conn.execute(delete(auth_session).where(auth_session.c.id == _hash(token)))


def end_all_sessions(engine: Engine, account_id: int, *, keep: str | None = None) -> int:
    """Log out everywhere: every other session, and every unused link and code (#310)."""
    with engine.begin() as conn:
        stmt = delete(auth_session).where(auth_session.c.account_id == account_id)
        if keep:
            stmt = stmt.where(auth_session.c.id != _hash(keep))
        ended = conn.execute(stmt).rowcount
        _end_links(conn, account_id)
        return ended


def sessions(engine: Engine, account_id: int, current: str | None = None) -> list[dict[str, Any]]:
    now = utc_now()
    with engine.connect() as conn:
        rows = conn.execute(
            select(auth_session)
            .where(auth_session.c.account_id == account_id, auth_session.c.mfa_ok.is_(True))
            .order_by(auth_session.c.last_seen.desc())
        ).mappings()
        return [
            {
                "id": r["id"][:12],
                "created_at": r["created_at"].isoformat(),
                "last_seen": r["last_seen"].isoformat(),
                "client": r["client"],
                "agent": r["agent"],
                "current": bool(current) and r["id"] == _hash(current or ""),
            }
            for r in rows
            if r["expires_at"] > now
        ]


def end_session_by_prefix(engine: Engine, account_id: int, prefix: str) -> bool:
    if len(prefix) < 12:
        return False
    with engine.begin() as conn:
        return bool(
            conn.execute(
                delete(auth_session).where(
                    auth_session.c.account_id == account_id, auth_session.c.id.like(f"{prefix}%")
                )
            ).rowcount
        )


# --- second factor --------------------------------------------------------------------------


def _store(settings: Any):
    from vibesynergy.core.secrets import SecretStore

    return SecretStore(settings.secrets_dir, "portal")


def totp_secret(settings: Any) -> dict[str, Any]:
    return dict(_store(settings).get(SECRET_DOC) or {})


def methods(acc: dict[str, Any] | None) -> list[str]:
    """The second-step methods that are on, in the order sign-in offers them."""
    if not acc:
        return []
    return [m for m, on in (("totp", acc["mfa_totp"]), ("mail", acc["mfa_mail"])) if on]


def default_method(acc: dict[str, Any] | None) -> str:
    """The method sign-in asks for first: the app when it is on, else the mail code."""
    on = methods(acc)
    return on[0] if on else "none"


def pending_totp(settings: Any, session_id: str, now: float | None = None) -> dict[str, Any] | None:
    """The authenticator setup this session started and has not finished, while it is fresh:
    ``{"secret", "expires_in"}``. Another session never sees it."""
    doc = totp_secret(settings)
    started = doc.get("pending_at")
    if not doc.get("pending") or started is None or doc.get("pending_session") != session_id:
        return None
    left = SETUP_PENDING_TTL.total_seconds() - ((now if now is not None else time.time()) - started)
    if left <= 0:
        return None
    return {"secret": doc["pending"], "expires_in": int(left)}


def start_totp(settings: Any, session_id: str, now: float | None = None) -> str:
    """A new secret, kept as pending (encrypted, for ``SETUP_PENDING_TTL``, tied to this
    session) until the first code from the app confirms it. Starting again while one is
    pending hands back the same secret, so a reload never leaves two apps out of step."""
    store = _store(settings)
    with store.lock(SECRET_DOC):
        doc = dict(store.get(SECRET_DOC) or {})
        if doc.get("secret"):
            raise AuthError("The authenticator app is already on.")
        if found := pending_totp(settings, session_id, now):
            return found["secret"]
        doc["pending"] = new_totp_secret()
        doc["pending_at"] = now if now is not None else time.time()
        doc["pending_session"] = session_id
        store.set(SECRET_DOC, doc)
        return doc["pending"]


def cancel_totp(settings: Any, session_id: str) -> None:
    """Drop only this session's pending setup (an active one is left alone)."""
    store = _store(settings)
    with store.lock(SECRET_DOC):
        doc = dict(store.get(SECRET_DOC) or {})
        if doc.get("pending_session") != session_id:
            return
        for key in ("pending", "pending_at", "pending_session"):
            doc.pop(key, None)
        store.set(SECRET_DOC, doc)


def confirm_totp(
    engine: Engine,
    settings: Any,
    account_id: int,
    code: str,
    session_id: str,
    now: float | None = None,
) -> list[str]:
    """The app works: TOTP is on. Returns fresh backup codes (shown once)."""
    store = _store(settings)
    with store.lock(SECRET_DOC):
        found = pending_totp(settings, session_id, now)
        if not found:
            raise AuthError("Start setting up the app first.")
        pending = found["secret"]
        counter = totp_check(pending, code, now=now)
        if counter is None:
            raise AuthError("That code is not right. Check the time on your phone and try again.")
        codes = [secrets.token_hex(4) + "-" + secrets.token_hex(4) for _ in range(BACKUP_CODES)]
        store.set(
            SECRET_DOC,
            {"secret": pending, "last": counter, "backup": [_hash(c) for c in codes]},
        )
        _set_mfa(engine, account_id, totp=True)
        return codes


def disable_totp(engine: Engine, settings: Any, account_id: int) -> None:
    """The authenticator app off: its secret and backup codes are gone."""
    store = _store(settings)
    with store.lock(SECRET_DOC):
        store.set(SECRET_DOC, {})
        _set_mfa(engine, account_id, totp=False)


def set_mail_mfa(engine: Engine, settings: Any, account_id: int, on: bool) -> None:
    """The code by mail on or off, apart from the authenticator app."""
    if on:
        from vibesynergy import mailer

        if not mailer.configured(settings):
            raise AuthError("Set up mail first (Settings → Alerts), so the code can reach you.")
    _set_mfa(engine, account_id, mail=on)


def reset_mfa(engine: Engine, settings: Any, account_id: int) -> None:
    """Every second-step method off (the command line's lost-device reset)."""
    store = _store(settings)
    with store.lock(SECRET_DOC):
        store.set(SECRET_DOC, {})
        _set_mfa(engine, account_id, totp=False, mail=False)


def _set_mfa(
    engine: Engine, account_id: int, *, totp: bool | None = None, mail: bool | None = None
) -> None:
    values: dict[str, Any] = {"updated_at": utc_now()}
    if totp is not None:
        values["mfa_totp"] = totp
    if mail is not None:
        values["mfa_mail"] = mail
    with engine.begin() as conn:
        conn.execute(update(auth_account).where(auth_account.c.id == account_id).values(**values))


def check_second_factor(
    engine: Engine, settings: Any, account_id: int, code: str, session_id: str | None = None
) -> bool:
    """A TOTP code, a backup code (spent), or the code that was mailed: any method that is on."""
    acc = account(engine)
    if acc is None or acc["id"] != account_id:
        return False
    if not methods(acc):
        return True
    if acc["mfa_totp"] and _check_totp(settings, code):
        return True
    return bool(
        acc["mfa_mail"]
        and session_id
        and use_token(engine, (code or "").strip(), mfa_mail_purpose(session_id)) == account_id
    )


def _check_totp(settings: Any, code: str) -> bool:
    store = _store(settings)
    # Read, check and write under the store lock (#306): two requests at once cannot both
    # spend the same backup code or TOTP step, nor write back a code just spent.
    with store.lock(SECRET_DOC):
        doc = dict(store.get(SECRET_DOC) or {})
        counter = totp_check(doc.get("secret", ""), code, last=doc.get("last"))
        if counter is not None:
            store.set(SECRET_DOC, {**doc, "last": counter})
            return True
        backup = _hash((code or "").strip().lower())
        if backup in (doc.get("backup") or []):
            store.set(SECRET_DOC, {**doc, "backup": [b for b in doc["backup"] if b != backup]})
            return True
    return False


def backup_codes_left(settings: Any) -> int:
    return len(totp_secret(settings).get("backup") or [])


def confirm_method(engine: Engine, login_on: bool) -> str:
    """How the portal confirms a step that lets an app in (a new access token, an update
    without a login): ``password`` (the account's, again), ``none`` (being logged in is the
    check), or ``passphrase`` (the coach passphrase, only while there is no account; #298)."""
    acc = account(engine)
    if acc is None:
        return "passphrase"
    if acc["password_hash"]:
        return "password"
    return "none" if login_on else "passphrase"


def clean(engine: Engine, now: datetime | None = None) -> None:
    """Spent and expired tokens and sessions out (called now and then). An expired session
    keeps its row for ``SESSION_KEPT``: a missing row means "revoked" to the browser
    (``session_revoked``), which drops its drafts; one that only expired must not (#677)."""
    now = now or utc_now()
    with engine.begin() as conn:
        conn.execute(delete(auth_token).where(auth_token.c.expires_at < now - timedelta(days=1)))
        conn.execute(delete(auth_session).where(auth_session.c.expires_at < now - SESSION_KEPT))


def audit(
    engine: Engine, action: str, client: str, outcome: str = "ok", *, actor: str = "portal"
) -> None:
    """Every login, refusal, link and change in the audit log (no secrets, no email)."""
    from vibesynergy.store.schema import audit_log

    with engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor=actor,
                action=action,
                detail={"client": client},
                outcome=outcome,
            )
        )
