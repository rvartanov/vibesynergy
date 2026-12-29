"""The other side of an OpenID Connect sign-in: asks a sign-in service and checks its answers.

Only the protocol: who may come in, and for how long, is ``query/openid_sign_in.py``. PyJWT
checks the signature, issuer, audience and times of every token; this module adds what the
standard asks besides (nonce, kind of token, the logout event). Nothing here logs a token, a
code or the client secret.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import os
import re
import socket
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import jwt
import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, HTTPError, NewConnectionError
from urllib3.util.connection import allowed_gai_family

log = logging.getLogger(__name__)

ALGORITHMS = ["EdDSA", "ES256", "RS256"]  # public-key signatures only
FRESH = 3600.0  # how long the service's addresses and keys are believed
KEY_AGAIN = 60.0  # an unknown key is looked up at most this often
PAUSE = 5.0  # after a failure, no new attempt to read them for this long
TIMEOUT = (4, 6)  # seconds to connect, and between two parts of the answer
LONGEST = 10.0  # seconds for a whole answer
MOST_ASKING = 8  # questions to a service at the same time
MOST = 256 * 1024
MOST_TOKEN = 16 * 1024
LONGEST_NOTICE = 30 * 86400  # seconds a message that a sign-in ended may be good for
LEEWAY = 60  # two machines, two clocks
LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"
LOCAL = frozenset({"localhost", "127.0.0.1", "::1"})
# An address as it is written, so that no two readers can disagree about its host.
ADDRESS = re.compile(
    r"(https?://(?:[A-Za-z0-9.-]+|\[::1\])(?::\d{1,5})?)((?:/[A-Za-z0-9._~!$&'()*+,;=:%/?-]*)?)"
)

# An OAuth refusal of the question itself, with the status that goes with it (RFC 6749, 5.2):
# the token in it was not taken.
NOT_TAKEN = {
    400: ("invalid_request", "unauthorized_client", "unsupported_grant_type"),
    401: ("invalid_client",),
}

_asking = threading.BoundedSemaphore(MOST_ASKING)


class ServiceError(Exception):
    """``kind``: ``unavailable`` (the service did not take the question), ``unknown`` (it may
    have, but no usable answer came: what was sent may be spent), ``refused`` (an answer that
    does not pass the checks) or ``ended`` (the service says this sign-in is over)."""

    def __init__(self, kind: str, reason: str) -> None:
        super().__init__(reason)  # a fixed word for the log, never anything from a token
        self.kind = kind


@dataclass(frozen=True)
class Proven:
    """What a checked ID token says, and the token that renews it."""

    subject: str
    name: str
    sid: str | None
    signed_in_at: int | None
    strong: bool
    expires_at: int
    refresh_token: str | None = field(repr=False)


@dataclass(frozen=True)
class Ended:
    """A checked message that a sign-in ended: this one, or without ``sid`` all of the subject."""

    subject: str | None
    sid: str | None
    id: str  # the message's own: the same one again is no new sign-out
    expires_at: int


_looking: dict[tuple[str, int], Future[list[Any]]] = {}  # name lookups on their way
_looking_guard = threading.Lock()


def _addresses(host: str, port: int, until: float) -> list[Any]:
    """The addresses behind a name, before ``until``. A lookup cannot be stopped, so there is
    one at a time for a name, on a thread of its own, and who asks waits no longer than that."""
    key = (host, port)

    def look(job: Future[list[Any]]) -> None:
        try:
            found = socket.getaddrinfo(host, port, allowed_gai_family(), socket.SOCK_STREAM)
        except (OSError, UnicodeError) as exc:
            result, error = None, OSError(type(exc).__name__)
        else:
            result, error = found, None
        with _looking_guard:
            _looking.pop(key, None)
        if error is not None:
            job.set_exception(error)
        else:
            job.set_result(result or [])

    with _looking_guard:
        job = _looking.get(key)
        if job is None:
            job = Future()
            thread = threading.Thread(target=look, args=(job,), name="name-lookup", daemon=True)
            try:
                thread.start()
            except RuntimeError:
                raise OSError("busy") from None
            _looking[key] = job
    return job.result(max(0.0, until - time.monotonic()))


class _Line(HTTPAdapter):
    """The connection of one question, to hang up from outside: the time limits of a
    connection count per part, so a service that drips would keep its thread for ever. Finding
    and reaching the service counts within the same time."""

    def __init__(self) -> None:
        self.until = time.monotonic() + LONGEST
        self._sockets: list[socket.socket] = []
        self._over = self._ready = False
        self._lock = threading.Lock()
        super().__init__()

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        super().init_poolmanager(*args, **kwargs)
        self._listen(self.poolmanager)

    def _listen(self, manager: Any) -> None:
        line = self

        class Plain(HTTPConnection):
            def _new_conn(self) -> socket.socket:
                return line._reach(self)

            def connect(self) -> None:
                super().connect()
                line._connected()

        class Secure(HTTPSConnection):
            def _new_conn(self) -> socket.socket:
                return line._reach(self)

            def connect(self) -> None:
                super().connect()
                line._connected()

        class PlainPool(HTTPConnectionPool):
            ConnectionCls = Plain  # pyright: ignore[reportAssignmentType]

        class SecurePool(HTTPSConnectionPool):
            ConnectionCls = Secure  # pyright: ignore[reportAssignmentType]

        manager.pool_classes_by_scheme = {"http": PlainPool, "https": SecurePool}

    def _reach(self, conn: HTTPConnection) -> socket.socket:
        """What urllib3 does itself, but with one end to all of it."""
        why: OSError = OSError("no address")
        try:
            found = _addresses(conn._dns_host.strip("[]"), int(conn.port or 0), self.until)
            for family, kind, proto, _name, address in found:
                left = min(TIMEOUT[0], self.until - time.monotonic())
                if left <= 0:
                    raise TimeoutError
                sock = None
                try:
                    sock = socket.socket(family, kind, proto)
                    for option in conn.socket_options or ():
                        sock.setsockopt(*option)
                    sock.settimeout(left)
                    sock.connect(address)
                    self._opened(sock)
                    return sock
                except OSError as exc:  # this computer may not speak this kind of address
                    if sock is not None:
                        sock.close()
                    why = exc
        except OSError as exc:
            why = exc
        if isinstance(why, TimeoutError):
            raise ConnectTimeoutError(conn, "too slow") from None
        raise NewConnectionError(conn, type(why).__name__) from None

    def _opened(self, sock: socket.socket) -> None:
        with self._lock:
            if self._over:
                raise TimeoutError
            # A copy reaches the connection also once encryption took the socket over.
            self._sockets.append(sock.dup())

    def _connected(self) -> None:
        """Encryption and certificate included: only from here on can a question be sent."""
        with self._lock:
            if self._over:
                raise TimeoutError
            self._ready = True

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._ready

    def hang_up(self) -> bool:
        """Cut it, now or as soon as it would be there. False: nothing was ever sent."""
        with self._lock:
            self._over = True
            for sock in self._sockets:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
            return self._ready

    def close(self) -> None:
        super().close()
        with self._lock:
            while self._sockets:
                self._sockets.pop().close()


def clean_issuer(value: str) -> str:
    """The issuer as the service writes it: https, or http on this computer only."""
    issuer = str(value or "").strip().rstrip("/")
    parts = urlsplit(issuer)
    try:
        host, _ = (parts.hostname or "").lower(), parts.port
    except ValueError:
        host = ""
    if (
        not ADDRESS.fullmatch(issuer)
        or not host
        or parts.scheme not in ("https", "http")
        or (parts.scheme == "http" and host not in LOCAL)
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("The address of the service must be https://<name>.")
    return issuer


def challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def same_origin(url: object, issuer: str) -> bool:
    """Is this address on the issuer's own origin, letter for letter?"""
    asked = ADDRESS.fullmatch(url) if isinstance(url, str) else None
    own = ADDRESS.fullmatch(issuer)
    return bool(asked and own and asked[2] and asked[1].lower() == own[1].lower())


def _text(claims: dict[str, Any], name: str) -> str | None:
    value = claims.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or not 0 < len(value) <= 256:
        raise ServiceError("refused", name)
    return value


class Provider:
    """One sign-in service, with what it said about itself kept for a while."""

    def __init__(
        self, issuer: str, client_id: str, secret: str, strong: tuple[str, ...] = ()
    ) -> None:
        self.issuer, self.client_id, self._secret = issuer, client_id, secret
        self._strong = strong  # the ``acr`` values that stand for a strong sign-in there
        self._facts: tuple[float, dict[str, Any]] | None = None
        self._keys: tuple[float, dict[str, Any]] | None = None
        self._failed = float("-inf")
        self._lock = threading.Lock()

    # --- asking -------------------------------------------------------------------------------

    def _ask(self, url: str, form: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
        """``_send`` within ``LONGEST``, whatever the service does; then the line is cut, so
        its thread is free again too. A few at a time, on threads of their own."""
        if not _asking.acquire(blocking=False):
            raise ServiceError("unavailable", "busy")
        box: list[tuple[int, dict[str, Any]] | ServiceError] = []
        line = _Line()

        def run() -> None:
            try:
                box.append(self._send(url, form, line))
            except ServiceError as exc:
                box.append(exc)
            finally:
                _asking.release()

        thread = threading.Thread(target=run, name="sign-in-service", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            _asking.release()
            raise ServiceError("unavailable", "busy") from None
        thread.join(LONGEST)
        sent = bool(box) or line.hang_up()
        # An answer that came in the meantime counts.
        result = box[0] if box else ServiceError("unknown" if sent else "unavailable", "slow")
        if isinstance(result, ServiceError):
            raise result
        return result

    def _send(
        self, url: str, form: dict[str, str] | None, line: _Line
    ) -> tuple[int, dict[str, Any]]:
        # Form-encoded first, as RFC 6749 (2.3.1) asks.
        login = (quote(self.client_id, safe=""), quote(self._secret, safe=""))
        until = time.monotonic() + LONGEST
        try:
            with requests.Session() as http:
                # Straight to the service: no proxy from the environment gets to see the secret.
                http.trust_env = False
                own_ca = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE")
                http.verify = own_ca or True
                http.mount("https://", line)
                http.mount("http://", line)
                with http.request(
                    "GET" if form is None else "POST",
                    url,
                    data=form,
                    headers={"accept": "application/json"},
                    auth=None if form is None else login,
                    timeout=TIMEOUT,
                    allow_redirects=False,
                    stream=True,
                ) as answer:
                    raw = b""
                    while part := answer.raw.read1(16 * 1024, decode_content=True):
                        raw += part
                        if len(raw) > MOST or time.monotonic() > until:
                            raise ValueError("too much or too slow")
                    value = json.loads(raw)
                    status = answer.status_code
            if not isinstance(value, dict):
                raise ValueError("not an object")
        except (requests.RequestException, HTTPError, OSError, ValueError, RecursionError) as exc:
            log.warning("The sign-in service gives no usable answer: %s", type(exc).__name__)
            # Without a connection the service cannot have acted on the question.
            raise ServiceError("unknown" if line.ready else "unavailable", "answer") from None
        return status, value

    def _read(self, url: str) -> dict[str, Any]:
        # Anybody can make the portal ask, so after a failure it does that only now and then.
        if time.monotonic() - self._failed < PAUSE:
            raise ServiceError("unavailable", "pause")
        try:
            status, value = self._ask(url)
            if status != 200:
                raise ServiceError("unavailable", f"status {status}")
        except ServiceError as exc:
            self._failed = time.monotonic()
            raise ServiceError("unavailable", str(exc)) from None  # reading spends nothing
        return value

    def _address(self, name: str) -> str:
        """An address of the service itself and nowhere else: the client secret goes there.
        Call with the lock held."""
        now = time.monotonic()
        if self._facts is None or now - self._facts[0] >= FRESH:
            value = self._read(f"{self.issuer}/.well-known/openid-configuration")
            if str(value.get("issuer")) != self.issuer:
                self._failed = now
                log.warning("The sign-in service gives another issuer than the one that is set")
                raise ServiceError("unavailable", "issuer")
            self._facts = (now, value)
        address = self._facts[1].get(name)
        if not same_origin(address, self.issuer):
            log.warning("The sign-in service gives no usable %s", name)
            raise ServiceError("unavailable", name)
        return str(address)

    def address(self, name: str) -> str:
        with self._lock:
            return self._address(name)

    @staticmethod
    def _listed(keys: dict[str, Any], kid: object) -> jwt.PyJWK | None:
        listed = keys.get("keys")
        for key in listed if isinstance(listed, list) else []:
            if isinstance(key, dict) and key.get("kid") == kid and key.get("use", "sig") == "sig":
                try:
                    return jwt.PyJWK.from_dict(key)
                except (jwt.PyJWTError, ValueError, TypeError):
                    return None
        return None

    def _key(
        self, kid: object, at_once: bool, wrong: jwt.PyJWK | None = None
    ) -> tuple[jwt.PyJWK, bool]:
        """The key, and whether it was looked up just now. ``at_once``: look an unknown key up
        now. Only for a token the service itself just gave; anybody can send one that names any
        key, so for those it waits its turn. ``wrong``: the known key that did not fit; a
        service may give a new one the same name."""
        with self._lock:
            now = time.monotonic()
            age = now - self._keys[0] if self._keys else float("inf")
            known = self._keys and age < FRESH and wrong is None
            found = self._listed(self._keys[1], kid) if self._keys and known else None
            look = found is None and (at_once or age >= KEY_AGAIN)
            if look:
                self._keys = (now, self._read(self._address("jwks_uri")))
                found = self._listed(self._keys[1], kid)
        if found is None:
            raise ServiceError("refused" if look else "unavailable", "key")
        return found, look

    # --- checking -----------------------------------------------------------------------------

    def _decode(self, token: str, key: jwt.PyJWK) -> dict[str, Any]:
        return jwt.decode(
            token,
            key,
            algorithms=ALGORITHMS,
            audience=self.client_id,
            issuer=self.issuer,
            leeway=LEEWAY,
            options={"require": ["exp", "iat", "iss", "aud"]},
        )

    def _open(
        self, token: object, kinds: tuple[str | None, ...], *, at_once: bool = False
    ) -> dict[str, Any]:
        if not isinstance(token, str) or len(token) > MOST_TOKEN:
            raise ServiceError("refused", "form")
        try:
            header = jwt.get_unverified_header(token)
            typ = header.get("typ")
            # The kind keeps a token for one purpose from being used for the other.
            if (typ.lower() if isinstance(typ, str) else typ) not in kinds:
                raise ServiceError("refused", "typ")
            key, looked = self._key(header.get("kid"), at_once)
            try:
                claims = self._decode(token, key)
            except (jwt.InvalidSignatureError, jwt.InvalidAlgorithmError):
                # A new key may be of another kind, but never one that is not allowed.
                if looked or header.get("alg") not in ALGORITHMS:
                    raise
                key, _ = self._key(header.get("kid"), at_once, wrong=key)
                claims = self._decode(token, key)
        except (jwt.PyJWTError, ValueError, TypeError, RecursionError) as exc:
            raise ServiceError("refused", type(exc).__name__) from None
        # For this app alone, not one of several.
        if claims["aud"] not in (self.client_id, [self.client_id]):
            raise ServiceError("refused", "aud")
        if claims.get("azp", self.client_id) != self.client_id:
            raise ServiceError("refused", "azp")
        return claims

    def _proven(self, given: dict[str, Any], nonce: str | None) -> Proven:
        claims = self._open(given.get("id_token"), (None, "jwt"), at_once=True)
        # At the sign-in itself the nonce must be ours; a renewed token may leave it out.
        if nonce is not None and claims.get("nonce") != nonce:
            raise ServiceError("refused", "nonce")
        subject = _text(claims, "sub")
        if subject is None:
            raise ServiceError("refused", "sub")
        at = claims.get("auth_time")
        if at is not None and (
            type(at) is not int or at > min(time.time(), int(claims["iat"])) + LEEWAY
        ):
            raise ServiceError("refused", "auth_time")
        refresh = given.get("refresh_token")
        name = claims.get("name")
        return Proven(
            subject=subject,
            name=" ".join(name.split())[:100] if isinstance(name, str) else "",
            sid=_text(claims, "sid"),
            signed_in_at=at,
            strong=isinstance(claims.get("acr"), str) and claims["acr"] in self._strong,
            expires_at=int(claims["exp"]),
            refresh_token=refresh if isinstance(refresh, str) and refresh else None,
        )

    # --- the steps ----------------------------------------------------------------------------

    def leave(
        self, callback: str, state: str, nonce: str, verifier: str, *, again: bool = False
    ) -> str:
        """Where the browser goes to sign in. ``again``: also when already signed in there."""
        asked = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": callback,
            "scope": "openid profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
        }
        if again:
            asked |= {"prompt": "login", "max_age": "0"}
        url = self.address("authorization_endpoint")
        return f"{url}{'&' if '?' in url else '?'}{urlencode(asked)}"

    def _token(self, form: dict[str, str]) -> dict[str, Any]:
        status, given = self._ask(self.address("token_endpoint"), form)
        if status == 200:
            return given
        if status == 400 and given.get("error") == "invalid_grant":
            raise ServiceError("ended", "invalid_grant")
        # Anything else is about this app (a wrong secret) or the service, not the person. Only
        # after the protocol's own refusal is it sure that the token was not taken: any other
        # status may come from a machine in front of a service that did take it.
        log.warning("The sign-in service answers with status %d", status)
        sure = given.get("error") in NOT_TAKEN.get(status, ())
        raise ServiceError("unavailable" if sure else "unknown", f"status {status}")

    def exchange(self, code: str, callback: str, verifier: str, nonce: str) -> Proven:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": callback,
            "code_verifier": verifier,
        }
        return self._proven(self._token(form), nonce)

    def renew(self, refresh_token: str) -> Proven:
        """Asks with a token that works once: after ``unknown`` it must not be sent again."""
        given = self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})
        try:
            return self._proven(given, None)
        except ServiceError as exc:
            kind = "unknown" if exc.kind == "unavailable" else exc.kind  # it is spent by now
            raise ServiceError(kind, str(exc)) from None

    def ended(self, logout_token: str) -> Ended:
        claims = self._open(logout_token, ("logout+jwt",))
        events = claims.get("events")
        if not isinstance(events, dict) or not isinstance(events.get(LOGOUT_EVENT), dict):
            raise ServiceError("refused", "events")
        subject, sid = _text(claims, "sub"), _text(claims, "sid")
        message = _text(claims, "jti")
        if "nonce" in claims or not message or (subject is None and sid is None):
            raise ServiceError("refused", "logout")
        if int(claims["exp"]) > time.time() + LONGEST_NOTICE:
            raise ServiceError("refused", "exp")
        return Ended(subject, sid, message, int(claims["exp"]))
