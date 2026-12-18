"""Passkeys for the portal login (#405): WebAuthn with Face ID, a fingerprint or the
device's PIN, next to the password.

- The WebAuthn checks (client data, challenge, origin, relying-party id hash, the user
  present and user verified flags, the signature) are done by ``fido2`` (Yubico's
  python-fido2); this module keeps the state around them.
- A passkey replaces the second step (maintainer's decision, 07-12-2026), so user verification
  is required: a passkey that only proves "someone touched the key" is refused.
- Passkeys are discoverable (resident keys): "Sign in with a passkey" needs no address.
- The relying-party id is the host name the portal was opened on, taken from the browser's
  ``Origin`` and accepted only when that name is one the config allows (``allowed_hosts``:
  localhost, the canonical address, the tailnet name, ``[portal] hosts``, ``[server]
  aliases``). ``[portal] passkey_rp_id`` may name a parent domain, so one passkey works on
  every name under it. The origin a ceremony started on is stored with its challenge and
  checked exactly when it finishes. Plain ``http://`` is accepted for ``localhost`` only, as
  in the browsers.
- Each challenge is random, used once, lives ``CHALLENGE_TTL`` and is bound to the browser by
  a cookie (stored only as a SHA-256 hash); to add a passkey also to the signed-in session.
- Policy: sign-in and registration work only in a top-level browsing context on the portal's
  own origin. An embedded or cross-origin ceremony (``crossOrigin`` or a ``topOrigin`` in the
  client data) is refused, whatever origin it names; this matches the portal's frame ban.
- The signature counter: when the authenticator keeps one, it must go up; a counter that
  does not is treated as a cloned passkey and refused. Passkeys that keep none (0) are fine.
- Only the public key is stored. Nothing here logs a challenge, key or credential id; the
  library's own INFO lines (which name credential ids) are turned down to warnings.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import secrets
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from fido2.server import Fido2Server, reject_cross_origin
from fido2.utils import websafe_decode, websafe_encode
from fido2.webauthn import (
    AttestationConveyancePreference,
    AttestedCredentialData,
    AuthenticationResponse,
    PublicKeyCredentialDescriptor,
    PublicKeyCredentialRpEntity,
    PublicKeyCredentialType,
    PublicKeyCredentialUserEntity,
    RegistrationResponse,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Engine

from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import auth_passkey, auth_passkey_challenge

# fido2 logs every registered and used credential id at INFO: not secret, but not needed.
logging.getLogger("fido2").setLevel(logging.WARNING)

CHALLENGE_TTL = timedelta(minutes=10)
TIMEOUT_MS = 5 * 60 * 1000  # what the browser waits for the person
MAX_CEREMONIES = 200  # challenges in progress at most: a flood cannot fill the table
MAX_PASSKEYS = 20
MAX_NAME = 60
RP_NAME = "VibeSynergy"
LOCAL = "localhost"

# Messages are plain English; the page translates them (static/i18n/nl.json).
EXPIRED = "This took too long or was started elsewhere. Try again."
NOT_KNOWN = "This passkey is not known here. Log in with your password."
REFUSED = "That passkey did not work. Try again or log in with your password."
NO_ADDRESS = "Passkeys only work on the portal's own address, over https."
ALREADY = "This passkey is already added."
TOO_MANY = "You have the most passkeys there can be. Remove one first."


class PasskeyError(ValueError):
    """Refused; ``kind`` goes to the audit log (expired, unknown, refused, clone, origin)."""

    def __init__(self, message: str, kind: str = "refused") -> None:
        super().__init__(message)
        self.kind = kind


# --- where: the relying party ----------------------------------------------------------------


def relying_party(settings: Any, origin: str | None) -> tuple[str, str]:
    """The exact origin and relying-party id for a ceremony started from ``origin``, or a
    refusal. Every name comes from the config; the ``Origin`` only chooses among them."""
    from vibesynergy.portal.hosts import allowed_hosts

    parts = urlsplit((origin or "").strip())
    try:
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        raise PasskeyError(NO_ADDRESS, "origin") from None
    if (
        parts.scheme not in ("https", "http")
        or parts.path
        or parts.query
        or parts.fragment
        or parts.username
        or parts.password
        or host not in allowed_hosts(settings)
        or (parts.scheme == "http" and host != LOCAL)
        or _is_ip(host)
    ):
        raise PasskeyError(NO_ADDRESS, "origin")
    exact = f"{parts.scheme}://{host}" + (f":{port}" if port is not None else "")
    return exact, rp_id_for(settings, host)


def rp_id_for(settings: Any, host: str) -> str:
    """``[portal] passkey_rp_id`` when ``host`` is that name or under it; else the host."""
    configured = str((settings.portal or {}).get("passkey_rp_id") or "").strip().lower()
    configured = configured.rstrip(".")
    if configured and (host == configured or host.endswith("." + configured)):
        return configured
    return host


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def _server(origin: str, rp_id: str) -> Fido2Server:
    # The exact origin the ceremony started on; fido2 checks the relying-party id hash.
    return Fido2Server(
        PublicKeyCredentialRpEntity(id=rp_id, name=RP_NAME),
        attestation=AttestationConveyancePreference.NONE,
        verify_origin=lambda found: found == origin,
        # Top-level, same origin only (#677): an embedded (cross-origin) ceremony fails
        # closed, whatever top origin it names.
        verify_top_origin=reject_cross_origin,
    )


def _state(challenge: str) -> dict[str, Any]:
    return {"challenge": challenge, "user_verification": UserVerificationRequirement.REQUIRED}


# --- the ceremony in progress -----------------------------------------------------------------


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _open(
    engine: Engine,
    purpose: str,
    challenge: bytes,
    origin: str,
    rp_id: str,
    session_id: str | None = None,
    user_handle: bytes | None = None,
) -> str:
    """Store a new ceremony; returns the cookie value that binds it to this browser."""
    cookie = secrets.token_urlsafe(32)
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            delete(auth_passkey_challenge).where(auth_passkey_challenge.c.expires_at <= now)
        )
        live = conn.execute(select(func.count()).select_from(auth_passkey_challenge)).scalar_one()
        if live >= MAX_CEREMONIES:
            oldest = (
                select(auth_passkey_challenge.c.id)
                .order_by(auth_passkey_challenge.c.created_at)
                .limit(live - MAX_CEREMONIES + 1)
            )
            conn.execute(
                delete(auth_passkey_challenge).where(auth_passkey_challenge.c.id.in_(oldest))
            )
        conn.execute(
            insert(auth_passkey_challenge).values(
                id=_hash(cookie),
                purpose=purpose,
                challenge=websafe_encode(challenge),
                origin=origin,
                rp_id=rp_id,
                session_id=session_id,
                user_handle=websafe_encode(user_handle) if user_handle else None,
                created_at=now,
                expires_at=now + CHALLENGE_TTL,
            )
        )
    return cookie


def _take(engine: Engine, cookie: str | None, purpose: str) -> dict[str, Any]:
    """The ceremony for this browser, spent: a second use, an expired one or one from
    another browser is refused."""
    if not cookie:
        raise PasskeyError(EXPIRED, "expired")
    now = utc_now()
    with engine.begin() as conn:
        row = (
            conn.execute(
                select(auth_passkey_challenge).where(auth_passkey_challenge.c.id == _hash(cookie))
            )
            .mappings()
            .first()
        )
        if row is None:
            raise PasskeyError(EXPIRED, "expired")
        spent = conn.execute(
            delete(auth_passkey_challenge).where(auth_passkey_challenge.c.id == row["id"])
        ).rowcount
    if not spent or row["purpose"] != purpose or row["expires_at"] <= now:
        raise PasskeyError(EXPIRED, "expired")
    return dict(row)


# --- signing in -------------------------------------------------------------------------------


def begin_signin(engine: Engine, settings: Any, origin: str | None) -> tuple[str, dict]:
    """Options for ``navigator.credentials.get`` (no list of passkeys: the device offers the
    ones it has for this site) and the cookie value for the ceremony."""
    exact, rp_id = relying_party(settings, origin)
    options, state = _server(exact, rp_id).authenticate_begin(
        user_verification=UserVerificationRequirement.REQUIRED
    )
    cookie = _open(engine, "signin", websafe_decode(state["challenge"]), exact, rp_id)
    return cookie, _with_timeout(dict(options))


def finish_signin(engine: Engine, cookie: str | None, response: dict[str, Any]) -> int:
    """The account a valid passkey belongs to; its counter and "last used" are updated."""
    row = _take(engine, cookie, "signin")
    # Any malformed answer (garbage, truncated authenticator data, a key that does not parse)
    # is a refusal like a wrong signature: counted and audited by the caller, never a 500.
    try:
        answer = AuthenticationResponse.from_dict(response)
        credential_id = websafe_encode(answer.raw_id)
    except Exception:
        raise PasskeyError(REFUSED) from None
    with engine.connect() as conn:
        stored = (
            conn.execute(
                select(auth_passkey).where(
                    auth_passkey.c.credential_id == credential_id,
                    auth_passkey.c.rp_id == row["rp_id"],
                )
            )
            .mappings()
            .first()
        )
    if stored is None:
        raise PasskeyError(NOT_KNOWN, "unknown")
    try:
        credential = AttestedCredentialData(websafe_decode(stored["credential"]))
        _server(row["origin"], row["rp_id"]).authenticate_complete(
            _state(row["challenge"]), [credential], answer
        )
        handle = answer.response.user_handle
        counter = answer.response.authenticator_data.counter
    except Exception:
        raise PasskeyError(REFUSED) from None
    # A discoverable passkey always names its account; one that does not, or names another,
    # is refused.
    if handle is None or websafe_encode(handle) != stored["user_handle"]:
        raise PasskeyError(REFUSED)
    now = utc_now()
    with engine.begin() as conn:
        stmt = update(auth_passkey).where(auth_passkey.c.id == stored["id"])
        if counter or stored["sign_count"]:
            # The counter must go up; checked in the same statement, so two uses of one
            # answer at the same moment cannot both pass.
            stmt = stmt.where(auth_passkey.c.sign_count < counter)
        else:
            stmt = stmt.where(auth_passkey.c.sign_count == 0)
        moved = conn.execute(stmt.values(sign_count=counter, last_used_at=now)).rowcount
    if not moved:
        raise PasskeyError(REFUSED, "clone")
    return int(stored["account_id"])


# --- adding and removing ----------------------------------------------------------------------


def _user_handle(engine: Engine, account_id: int) -> bytes:
    """The account's WebAuthn user id: random, the same for each of its passkeys, so a
    device that already has one for this account replaces it instead of adding a second."""
    with engine.connect() as conn:
        found = conn.execute(
            select(auth_passkey.c.user_handle)
            .where(auth_passkey.c.account_id == account_id)
            .limit(1)
        ).scalar()
    return websafe_decode(found) if found else secrets.token_bytes(32)


def begin_register(
    engine: Engine,
    settings: Any,
    origin: str | None,
    account: dict[str, Any],
    session_id: str,
) -> tuple[str, dict]:
    """Options for ``navigator.credentials.create``: a discoverable passkey with user
    verification, not one this account has on this device already."""
    exact, rp_id = relying_party(settings, origin)
    with engine.connect() as conn:
        mine = conn.execute(
            select(auth_passkey.c.credential_id).where(
                auth_passkey.c.account_id == account["id"], auth_passkey.c.rp_id == rp_id
            )
        ).scalars()
        exclude = [
            PublicKeyCredentialDescriptor(
                type=PublicKeyCredentialType.PUBLIC_KEY, id=websafe_decode(c)
            )
            for c in mine
        ]
    if len(passkeys(engine, account["id"])) >= MAX_PASSKEYS:
        raise PasskeyError(TOO_MANY)
    user = PublicKeyCredentialUserEntity(
        id=_user_handle(engine, account["id"]),
        name=account["email"],
        display_name=account["email"],
    )
    options, state = _server(exact, rp_id).register_begin(
        user,
        credentials=exclude,
        resident_key_requirement=ResidentKeyRequirement.REQUIRED,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    cookie = _open(
        engine,
        "register",
        websafe_decode(state["challenge"]),
        exact,
        rp_id,
        session_id,
        user.id,
    )
    return cookie, _with_timeout(dict(options))


def finish_register(
    engine: Engine,
    cookie: str | None,
    session_id: str,
    account_id: int,
    response: dict[str, Any],
    name: str,
) -> dict[str, Any]:
    """Check the new passkey and keep its public key, under the name the person gave."""
    row = _take(engine, cookie, "register")
    if row["session_id"] != session_id or not row["user_handle"]:
        raise PasskeyError(EXPIRED, "expired")
    try:
        answer = RegistrationResponse.from_dict(response)
        auth_data = _server(row["origin"], row["rp_id"]).register_complete(
            _state(row["challenge"]), answer
        )
        credential = auth_data.credential_data
        if credential is None:
            raise ValueError("no credential")
    except Exception:
        raise PasskeyError(REFUSED) from None
    now = utc_now()
    with engine.begin() as conn:
        taken = conn.execute(
            select(auth_passkey.c.id).where(
                auth_passkey.c.credential_id == websafe_encode(credential.credential_id)
            )
        ).first()
        if taken is not None:
            raise PasskeyError(ALREADY)
        new_id = conn.execute(
            insert(auth_passkey).values(
                account_id=account_id,
                credential_id=websafe_encode(credential.credential_id),
                credential=websafe_encode(bytes(credential)),
                user_handle=row["user_handle"],
                rp_id=row["rp_id"],
                name=clean_name(name),
                sign_count=auth_data.counter,
                created_at=now,
                last_used_at=None,
            )
        ).inserted_primary_key
    assert new_id is not None
    return {"id": int(new_id[0]), "name": clean_name(name)}


def clean_name(name: str | None) -> str:
    text = " ".join(str(name or "").split())[:MAX_NAME]
    return text or "Passkey"


def passkeys(engine: Engine, account_id: int) -> list[dict[str, Any]]:
    """The account's passkeys for Settings → Account: name, address, added, last used."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(auth_passkey)
            .where(auth_passkey.c.account_id == account_id)
            .order_by(auth_passkey.c.created_at)
        ).mappings()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "rp_id": r["rp_id"],
                "created_at": r["created_at"].isoformat(),
                "last_used_at": r["last_used_at"].isoformat() if r["last_used_at"] else None,
            }
            for r in rows
        ]


def remove_all(engine: Engine, account_id: int) -> int:
    """Forget every passkey of the account (recovery from the command line)."""
    with engine.begin() as conn:
        return conn.execute(
            delete(auth_passkey).where(auth_passkey.c.account_id == account_id)
        ).rowcount


def end_ceremonies(engine: Engine) -> int:
    """Every passkey ceremony in progress stops (recovery from the command line)."""
    with engine.begin() as conn:
        return conn.execute(delete(auth_passkey_challenge)).rowcount


def remove(engine: Engine, account_id: int, passkey_id: int) -> bool:
    """Forget a passkey. The password (and its second step) keep working."""
    with engine.begin() as conn:
        return bool(
            conn.execute(
                delete(auth_passkey).where(
                    auth_passkey.c.id == passkey_id, auth_passkey.c.account_id == account_id
                )
            ).rowcount
        )


def _with_timeout(options: dict[str, Any]) -> dict[str, Any]:
    options["publicKey"]["timeout"] = TIMEOUT_MS
    return options
