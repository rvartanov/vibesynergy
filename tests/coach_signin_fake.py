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
ISSUED = "oaiapp_madeup123"


def jwt(claims: dict[str, Any]) -> str:
    import base64

    def part(value: dict[str, Any]) -> str:
        raw = json.dumps(value).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def signin_config() -> dict[str, Any]:
    """``[coach_runner.signin.openai]`` pointing at this fake."""
    return {
        "authorize_url": f"{AUTH}/authorize",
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
        self.app = Starlette(
            routes=[
                Route("/authorize", self.authorize),
                Route("/token", self.token, methods=["POST"]),
                Route("/revoke", self.revoke, methods=["POST"]),
                Route("/v1/models", self.models),
                Route("/v1/responses", self.responses, methods=["POST"]),
            ]
        )

    def client(self) -> httpx2.Client:
        return TestClient(self.app, base_url=AUTH, follow_redirects=False)

    # -- OAuth ------------------------------------------------------------------------------

    async def authorize(self, request: Request) -> Response:
        q = request.query_params
        assert q["code_challenge_method"] == "S256" and q["response_type"] == "code"
        code = secrets.token_urlsafe(12)
        client_id = ISSUED if q["client_id"] == "dynamic_agent_client" else q["client_id"]
        self.codes[code] = {
            "client_id": client_id,
            "challenge": q["code_challenge"],
            "redirect_uri": q["redirect_uri"],
            "nonce": q.get("nonce", ""),
        }
        back = {"code": code, "state": q["state"], "scope": self.grant_scope}
        if q["client_id"] == "dynamic_agent_client":
            back["client_id"] = client_id
        return RedirectResponse(f"{q['redirect_uri']}?{urlencode(back)}", status_code=302)

    def _tokens(self, client_id: str, nonce: str = "") -> dict[str, Any]:
        access, refresh = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
        self.access_tokens = {access}
        self.refresh_tokens = {refresh}
        claims = {"iss": AUTH, "aud": client_id, "exp": time.time() + 3600, "sub": "user-1"}
        if nonce:
            claims["nonce"] = nonce
        return {
            "access_token": access,
            "refresh_token": refresh,
            "id_token": jwt(claims),
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": self.grant_scope,
        }

    async def token(self, request: Request) -> Response:
        import base64
        import hashlib

        form = dict(await request.form())
        self.token_forms.append(form)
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
            return JSONResponse(self._tokens(found["client_id"], found["nonce"]))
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

    def __call__(self, url, json=None, headers=None, timeout=None, stream=False):
        reply = self.client.post(url, json=json, headers=headers)
        return _Reply(reply)


class _Reply:
    def __init__(self, reply) -> None:
        self.status_code = reply.status_code
        self._reply = reply

    def json(self):
        return self._reply.json()

    def iter_lines(self, decode_unicode=True):
        yield from self._reply.text.splitlines()

    def close(self) -> None:
        pass
