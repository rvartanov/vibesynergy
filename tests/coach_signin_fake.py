"""A fake AI provider for the sign-in tests (#399): sign-in, tokens, revocation, the model
list and a streamed Responses endpoint. Made-up ids and tokens only; nothing reaches a real
provider."""

from __future__ import annotations

import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx2
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

AUTH = "https://auth.example.test"
API = "https://api.example.test/v1"
ISSUED = "oaiapp_madeup123"  # the registration of the first made-up account


def _part(value: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


class Signer:
    """A made-up RSA key that signs ID tokens (RS256) and publishes itself as a JWKS."""

    def __init__(self) -> None:
        from cryptography.hazmat.primitives.asymmetric import rsa

        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = secrets.token_hex(6)

    def jwks(self) -> dict[str, Any]:
        numbers = self.key.public_key().public_numbers()

        def b64int(value: int) -> str:
            return _part(value.to_bytes((value.bit_length() + 7) // 8, "big"))

        return {
            "keys": [
                {
                    "kty": "RSA",
                    "kid": self.kid,
                    "alg": "RS256",
                    "use": "sig",
                    "n": b64int(numbers.n),
                    "e": b64int(numbers.e),
                }
            ]
        }

    def sign(self, claims: dict[str, Any], *, alg: str = "RS256") -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        head = _part(json.dumps({"alg": alg, "kid": self.kid, "typ": "JWT"}).encode())
        body = _part(json.dumps(claims).encode())
        signature = self.key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{head}.{body}.{_part(signature)}"


def signin_config() -> dict[str, Any]:
    """``[coach_runner.signin.openai]`` pointing at this fake."""
    return {
        "usercode_url": f"{AUTH}/usercode",
        "poll_url": f"{AUTH}/devicepoll",
        "device_url": f"{AUTH}/device",
        "token_url": f"{AUTH}/token",
        "revocation_url": f"{AUTH}/revoke",
        "issuer": AUTH,
        "base_url": API,
    }


class FakeProvider:
    def __init__(self) -> None:
        self.codes: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: set[str] = set()
        self.access_tokens: set[str] = set()
        self.revoked: list[str] = []
        self.token_forms: list[dict[str, str]] = []
        self.requests: list[dict[str, Any]] = []
        self.grant_scope = (
            "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
        )
        self.replies: list[Any] = []  # what /responses streams, one per call
        self.signer = Signer()
        self.account = "user-1"  # who signs in at the fake's sign-in page
        self.registrations: dict[str, str] = {"user-1": ISSUED}  # account -> issued client id
        self.id_token_claims: dict[str, Any] = {}  # extra or changed claims, for the tests
        self.token_error: tuple[str, int] | None = None  # (error, status) for every token call
        self.token_as_json: list[bool] = []  # per token call: sent as JSON (else as a form)
        self.device: dict[str, dict[str, Any]] = {}  # device_auth_id -> its state
        self.device_grants: dict[str, dict[str, str]] = {}  # authorization code -> account
        self.headers: list[dict[str, str]] = []  # the headers of each /responses call
        self.model_calls: list[dict[str, Any]] = []  # headers and query of each model list call
        self.app = Starlette(
            routes=[
                Route("/.well-known/openid-configuration", self.discovery),
                Route("/jwks", self.jwks),
                Route("/authorize", self.authorize),
                Route("/usercode", self.usercode, methods=["POST"]),
                Route("/devicepoll", self.devicepoll, methods=["POST"]),
                Route("/token", self.token, methods=["POST"]),
                Route("/revoke", self.revoke, methods=["POST"]),
                Route("/v1/models", self.models),
                Route("/v1/responses", self.responses, methods=["POST"]),
            ]
        )

    def client(self) -> httpx2.Client:
        return TestClient(self.app, base_url=AUTH, follow_redirects=False)

    # -- OAuth ------------------------------------------------------------------------------

    async def discovery(self, request: Request) -> Response:
        return JSONResponse({"issuer": AUTH, "jwks_uri": f"{AUTH}/jwks"})

    async def jwks(self, request: Request) -> Response:
        return JSONResponse(self.signer.jwks())

    # -- the device code --------------------------------------------------------------------

    async def usercode(self, request: Request) -> Response:
        from vibesynergy.coach_runner import signin

        body = await request.json()
        if body.get("client_id") != signin.OPENAI_DEVICE_CLIENT_ID:
            return JSONResponse({"error": "unknown_client"}, status_code=400)
        device_id, code = f"dev-{secrets.token_hex(6)}", f"MADE-{secrets.token_hex(2).upper()}"
        self.device[device_id] = {"user_code": code, "state": "waiting"}
        return JSONResponse({"device_auth_id": device_id, "user_code": code, "interval": "5"})

    def decide(self, code: str, state: str = "approved") -> None:
        """The person types the code at the provider's page and agrees (or refuses)."""
        for found in self.device.values():
            if found["user_code"] == code:
                found["state"] = state

    async def devicepoll(self, request: Request) -> Response:
        body = await request.json()
        found = self.device.get(body.get("device_auth_id"))
        if not found or found["user_code"] != body.get("user_code"):
            return JSONResponse({"error": "unknown"}, status_code=404)
        if found["state"] == "waiting":
            return JSONResponse({"error": "pending"}, status_code=403)
        if found["state"] == "denied":
            return JSONResponse({"error": "access_denied"}, status_code=400)
        grant = secrets.token_urlsafe(12)
        self.device_grants[grant] = {"account": self.account}
        self.device.pop(body["device_auth_id"])
        return JSONResponse({"authorization_code": grant, "code_verifier": "made-up-verifier"})

    async def authorize(self, request: Request) -> Response:
        q = request.query_params
        assert q["code_challenge_method"] == "S256" and q["response_type"] == "code"
        code = secrets.token_urlsafe(12)
        dynamic = q["client_id"] == "dynamic_agent_client"
        if dynamic:  # each account gets its own registration of the app
            self.registrations[self.account] = f"oaiapp_{secrets.token_hex(4)}"
            if self.account == "user-1":
                self.registrations["user-1"] = ISSUED
        own = self.registrations.get(self.account)
        # A registration of another account comes back as this account's own (or a new one).
        other = q["client_id"] in self.registrations.values() and q["client_id"] != own
        if other and not own:
            own = self.registrations[self.account] = f"oaiapp_{secrets.token_hex(4)}"
        client_id = own if dynamic or other else q["client_id"]
        self.codes[code] = {
            "account": self.account,
            "client_id": client_id,
            "challenge": q["code_challenge"],
            "redirect_uri": q["redirect_uri"],
            "nonce": q.get("nonce", ""),
        }
        back = {"code": code, "state": q["state"], "scope": self.grant_scope}
        if dynamic or other:
            back["client_id"] = client_id
        return RedirectResponse(f"{q['redirect_uri']}?{urlencode(back)}", status_code=302)

    def _tokens(self, client_id: str, nonce: str = "", account: str = "user-1") -> dict[str, Any]:
        access, refresh = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
        self.access_tokens = {access}
        self.refresh_tokens = {refresh}
        claims = {
            "iss": AUTH,
            "aud": client_id,
            "exp": time.time() + 3600,
            "sub": account,
            "https://api.openai.com/auth": {"chatgpt_account_id": f"acct-{account}"},
        }
        if nonce:
            claims["nonce"] = nonce
        claims.update(self.id_token_claims)
        claims = {k: v for k, v in claims.items() if v is not None}
        return {
            "access_token": access,
            "refresh_token": refresh,
            "id_token": self.signer.sign(claims),
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": self.grant_scope,
        }

    async def token(self, request: Request) -> Response:
        import base64
        import hashlib

        sent_json = "json" in request.headers.get("content-type", "")
        form = dict(await request.json() if sent_json else await request.form())
        self.token_forms.append(form)
        self.token_as_json.append(sent_json)
        if self.token_error:
            return JSONResponse({"error": self.token_error[0]}, status_code=self.token_error[1])
        if form["grant_type"] == "authorization_code" and form["code"] in self.device_grants:
            from vibesynergy.coach_runner import signin

            who = self.device_grants.pop(form["code"])
            if (
                form["client_id"] != signin.OPENAI_DEVICE_CLIENT_ID
                or form["code_verifier"] != "made-up-verifier"
                or not form["redirect_uri"].endswith("/deviceauth/callback")
            ):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            return JSONResponse(self._tokens(form["client_id"], "", who["account"]))
        if form["grant_type"] == "authorization_code":
            found = self.codes.pop(form["code"], None)
            digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if (
                found is None
                or found["challenge"] != challenge
                or found["redirect_uri"] != form["redirect_uri"]
                or found["client_id"] != form["client_id"]
            ):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            return JSONResponse(self._tokens(found["client_id"], found["nonce"], found["account"]))
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] not in self.refresh_tokens:
                return JSONResponse({"error": "refresh_token_reused"}, status_code=400)
            body = self._tokens(form["client_id"])
            body.pop("id_token")
            return JSONResponse(body)
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    async def revoke(self, request: Request) -> Response:
        form = dict(await request.form())
        self.revoked.append(form["token"])
        self.refresh_tokens.discard(form["token"])
        return Response(status_code=200)

    # -- API --------------------------------------------------------------------------------

    def _authorised(self, request: Request) -> bool:
        header = request.headers.get("authorization", "")
        return header.removeprefix("Bearer ") in self.access_tokens

    async def models(self, request: Request) -> Response:
        self.model_calls.append(
            {"headers": dict(request.headers), "query": dict(request.query_params)}
        )
        if not self._authorised(request):
            return JSONResponse({"error": {"code": "invalid_token"}}, status_code=401)
        return JSONResponse(
            {
                "models": [
                    {"slug": "model-made-up-1", "display_name": "Made-up 1", "visibility": "list"},
                    {"slug": "model-hidden", "display_name": "Hidden", "visibility": "hide"},
                ]
            }
        )

    async def responses(self, request: Request) -> Response:
        if not self._authorised(request):
            return JSONResponse({"error": {"code": "invalid_token"}}, status_code=401)
        body = await request.json()
        self.requests.append(body)
        self.headers.append(dict(request.headers))
        reply = self.replies.pop(0) if self.replies else completed("Done.")
        if isinstance(reply, Response):
            return reply
        text = "".join(f"data: {json.dumps(event)}\n\n" for event in reply)
        return Response(text, media_type="text/event-stream")


def completed(text: str = "", calls: list[dict[str, Any]] | None = None, **usage) -> list:
    """The events of an answer: text deltas, then ``response.completed``."""
    output: list[dict[str, Any]] = []
    if text:
        output.append({"type": "message", "content": [{"type": "output_text", "text": text}]})
    output += [{"type": "function_call", **call} for call in calls or []]
    events: list[dict[str, Any]] = (
        [{"type": "response.output_text.delta", "delta": text}] if text else []
    )
    events.append(
        {
            "type": "response.completed",
            "response": {
                "status": "completed",
                "output": output,
                "usage": {
                    "input_tokens": usage.get("inp", 100),
                    "input_tokens_details": {"cached_tokens": usage.get("cached", 40)},
                    "output_tokens": usage.get("out", 20),
                },
            },
        }
    )
    return events


class RequestsAdapter:
    """``requests.post`` for ``ResponsesClient``, answered by the fake through TestClient."""

    def __init__(self, fake: FakeProvider) -> None:
        self.client = TestClient(fake.app, base_url=API)
        self.calls: list[dict[str, Any]] = []
        self.replies: list[_Reply] = []

    def __call__(self, url, json=None, headers=None, **kwargs):
        self.calls.append(kwargs)
        reply = _Reply(self.client.post(url, json=json, headers=headers))
        self.replies.append(reply)
        return reply


class _Reply:
    def __init__(self, reply) -> None:
        self.status_code = reply.status_code
        self._reply = reply
        self.closed = False

    def json(self):
        return self._reply.json()

    def iter_content(self, chunk_size=1):
        body = self._reply.content
        for at in range(0, len(body), chunk_size):
            yield body[at : at + chunk_size]

    def close(self) -> None:
        self.closed = True
