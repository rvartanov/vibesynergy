"""A made-up sign-in service on this computer: enough OpenID Connect to sign in, renew and
sign out, with switches to answer wrongly. Synthetic data only."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import ECAlgorithm

CLIENT, SECRET = "client-a", "secret for client a"
STRONG = ("example:passkey",)


class FakeService:
    def __init__(self) -> None:
        self.key: Ed25519PrivateKey | EllipticCurvePrivateKey = Ed25519PrivateKey.generate()
        self.kid = "key-1"
        self.person = {"sub": "subject-a", "name": "Person A"}
        self.acr = "example:passkey"
        self.sid = "sid-1"
        self.claims: dict = {}  # laid over the next ID tokens
        self.error: str | None = None  # the authorize step answers with this
        self.token_error = "server_error"
        self.status: int | None = None  # the token step answers with this
        self.renewals = 0
        self.asked: list[dict] = []
        self.codes: dict[str, dict] = {}
        self.refresh: set[str] = set()
        self.issuer = ""

    def sign(self, claims: dict, typ: str = "JWT", key=None) -> str:
        key = key or self.key
        alg = "ES256" if isinstance(key, EllipticCurvePrivateKey) else "EdDSA"
        return jwt.encode(claims, key, algorithm=alg, headers={"kid": self.kid, "typ": typ})

    def id_token(self, nonce: str | None = None) -> str:
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": CLIENT,
            "azp": CLIENT,
            **self.person,
            "iat": now,
            "exp": now + 3600,
            "auth_time": now,
            "sid": self.sid,
            "acr": self.acr,
        }
        if nonce:
            claims["nonce"] = nonce
        return self.sign({k: v for k, v in {**claims, **self.claims}.items() if v is not None})

    def logout_token(self, typ: str = "logout+jwt", **changes) -> str:
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": CLIENT,
            "sub": self.person["sub"],
            "sid": self.sid,
            "iat": now,
            "exp": now + 120,
            "jti": secrets.token_hex(8),
            "events": {"http://schemas.openid.net/event/backchannel-logout": {}},
            **changes,
        }
        return self.sign({k: v for k, v in claims.items() if v is not None}, typ)

    def authorize(self, query: dict[str, str]) -> str:
        """The person signs in; where the browser goes next."""
        self.asked.append(query)
        back = {"state": query["state"], "iss": self.issuer}
        if self.error:
            back["error"] = self.error
        else:
            back["code"] = secrets.token_hex(8)
            self.codes[back["code"]] = query
        return f"{query['redirect_uri']}?{urlencode(back)}"

    def token(self, form: dict[str, str], authorization: str) -> tuple[int, dict]:
        if self.status:
            return self.status, {"error": self.token_error}
        user, _, password = base64.b64decode(authorization[6:]).decode().partition(":")
        if (user, password) != (CLIENT, SECRET.replace(" ", "%20")):
            return 401, {"error": "invalid_client"}
        nonce = None
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] not in self.refresh:
                return 400, {"error": "invalid_grant"}
            self.refresh.discard(form["refresh_token"])
            self.renewals += 1
        else:
            asked = self.codes.pop(form["code"], None)
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            sent = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if (
                not asked
                or asked["code_challenge"] != sent
                or asked["redirect_uri"] != form["redirect_uri"]
            ):
                return 400, {"error": "invalid_grant"}
            nonce = asked["nonce"]
        new = secrets.token_hex(8)
        self.refresh.add(new)
        return 200, {"id_token": self.id_token(nonce), "refresh_token": new}


@contextlib.contextmanager
def fake_service():
    service = FakeService()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, status: int, value: dict) -> None:
            raw = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/.well-known/openid-configuration":
                base = service.issuer
                self._json(
                    200,
                    {
                        "issuer": base,
                        "authorization_endpoint": f"{base}/authorize",
                        "token_endpoint": f"{base}/token",
                        "jwks_uri": f"{base}/jwks",
                    },
                )
            elif url.path == "/jwks":
                public = service.key.public_key()
                if isinstance(service.key, EllipticCurvePrivateKey):
                    key = {**ECAlgorithm.to_jwk(public, as_dict=True), "alg": "ES256"}
                else:
                    x = base64.urlsafe_b64encode(public.public_bytes_raw()).rstrip(b"=").decode()
                    key = {"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "x": x}
                self._json(200, {"keys": [{**key, "use": "sig", "kid": service.kid}]})
            elif url.path == "/authorize":
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                self.send_response(302)
                self.send_header("location", service.authorize(query))
                self.end_headers()
            else:
                self._json(404, {})

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["content-length"])).decode()
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            self._json(*service.token(form, self.headers.get("authorization", "")))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    service.issuer = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield service
    finally:
        server.shutdown()
        server.server_close()
