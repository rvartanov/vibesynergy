"""A fake RunSynergy MCP server (#166): OAuth 2.1 with PKCE and the runner tools.

Shaped like RunSynergy's own server (discovery documents, dynamic client registration,
rotating refresh tokens where reuse revokes the link, ``POST /mcp`` with JSON-RPC answered
as JSON, ``GET /mcp`` 405) with made-up groups, people and texts. The sign-in page agrees at
once and sends the browser straight back with a code.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx2
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

BASE = "https://runsynergy.example.com"
RESOURCE_CHALLENGE = f'Bearer resource_metadata="{BASE}/.well-known/oauth-protected-resource"'
NOTE = "Geschreven door een persoon, niet door RunSynergy."


def envelope(text: str) -> dict[str, str]:
    return {"tekst_van_persoon": text, "let_op": NOTE}


def week_item(item_id: int, day: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": item_id,
        "naam": extra.pop("naam", "Groepstraining"),
        "soort": extra.pop("soort", "groep"),
        "datum": day,
        "titel": extra.pop("titel", "Duurloop met versnellingen"),
        "stappen": extra.pop("stappen", ["10 min inlopen", "6x 1 min DL3"]),
        "kern": extra.pop("kern", "6x 1 min DL3"),
        "optioneel": False,
        "eigen_training": False,
        "geen_dag_gekozen": False,
        "gedaan": False,
        "afgelast": extra.pop("afgelast", False),
        **extra,
    }


class FakeRunSynergy:
    """State of the fake server; ``app`` is the ASGI app."""

    def __init__(self, today: date | None = None) -> None:
        today = today or date.today()
        monday = today - timedelta(days=today.weekday())

        def day(n: int) -> str:
            return (monday + timedelta(days=n)).isoformat()

        def moment(n: int, hour: int) -> str:  # n days before or after today
            return f"{(today + timedelta(days=n)).isoformat()}T{hour:02d}:00:00+00:00"

        self.clients: dict[str, list[str]] = {}
        self.codes: dict[str, dict[str, Any]] = {}
        self.access: dict[str, int] = {}  # token -> grant
        self.refresh: dict[str, int] = {}  # live refresh token -> grant
        self.used_refresh: dict[str, int] = {}
        self.revoked: set[int] = set()
        self.grants = 0
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.token_requests: list[str] = []
        self.reject_next_access = False
        self.auth_extra: dict[str, Any] = {}  # overrides in the sign-in discovery document
        self.group_today: dict[str, Any] | None = None  # mijn_vandaag's group training
        # Made-up account: athlete in "Run group", coach in "Track group".
        self.clubs = [
            {"slug": "run-group", "naam": "Run group", "rollen": ["loper"], "groepen": ["Group A"]},
            {
                "slug": "track-group",
                "naam": "Track group",
                "rollen": ["coach"],
                "groepen": [],
                "hele_loopgroep": False,
                "begeleidt": ["Group B"],
            },
        ]
        self.today = today.isoformat()
        self.weeks: dict[str, list[dict[str, Any]]] = {
            day(0): [week_item(41, day(3))],
            day(7): [week_item(42, day(10), soort="test", titel="Coopertest")],
        }
        self.results = [
            {
                "id": 7,
                "datum": "2026-11-10",
                "soort": "cooper",
                "naam": "Coopertest",
                "meters": 2900,
                "tijd": None,
            },
            {
                "id": 8,
                "datum": "2026-10-04",
                "soort": "wedstrijd",
                "naam": "10 km",
                "meters": None,
                "tijd": "48:30",
            },
        ]
        self.messages = {
            "groepsberichten": [
                {
                    "id": 3,
                    "datum": moment(-2, 18),
                    "van": "Coach Example",
                    "aan": "Run group",
                    "tekst": envelope("Donderdag starten we bij de baan."),
                    "kan_reageren": True,
                },
            ],
            "nieuw_gesprek_met": [],
            "gesprekken": [
                {
                    "coach": "Coach Example",
                    "coach_id": 5,
                    "rol": None,
                    "kan_antwoorden": True,
                    "berichten": [
                        {
                            "datum": moment(-1, 9),
                            "van": "Runner Example",
                            "van_jou": True,
                            "tekst": envelope("Kan ik donderdag later komen?"),
                        },
                        {
                            "datum": moment(-1, 10),
                            "van": "Coach Example",
                            "van_jou": False,
                            "tekst": envelope("Prima, sluit aan na de warming-up."),
                        },
                    ],
                },
            ],
        }
        self.app = Starlette(
            routes=[
                Route("/.well-known/oauth-protected-resource", self.resource_meta),
                Route("/.well-known/oauth-authorization-server", self.auth_meta),
                Route("/oauth/register", self.register, methods=["POST"]),
                Route("/oauth/authorize", self.authorize),
                Route("/oauth/token", self.token, methods=["POST"]),
                Route("/oauth/revoke", self.revoke, methods=["POST"]),
                Route("/mcp", self.mcp, methods=["GET", "POST", "DELETE"]),
            ]
        )

    # -- clients for the code under test -----------------------------------------------------

    def sync_client(self) -> httpx2.Client:
        return TestClient(self.app, base_url=BASE, follow_redirects=False)

    def async_client_factory(self):
        def make(token: str, on_status) -> httpx2.AsyncClient:
            async def hook(response: httpx2.Response) -> None:
                on_status(response.status_code)

            return httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=self.app),
                base_url=BASE,
                headers={"Authorization": f"Bearer {token}"},
                event_hooks={"response": [hook]},
            )

        return make

    def install(self, monkeypatch) -> None:
        from vibesynergy.sources.runsynergy import mcp_client, mcp_link

        monkeypatch.setattr(mcp_link, "http_client", self.sync_client)
        monkeypatch.setattr(mcp_client, "async_client", self.async_client_factory())

    # -- OAuth ---------------------------------------------------------------------------------

    async def resource_meta(self, request: Request) -> Response:
        return JSONResponse(
            {
                "resource": f"{BASE}/mcp",
                "authorization_servers": [BASE],
                "scopes_supported": ["mcp"],
            }
        )

    async def auth_meta(self, request: Request) -> Response:
        return JSONResponse(
            {
                "issuer": BASE,
                "authorization_endpoint": f"{BASE}/oauth/authorize",
                "token_endpoint": f"{BASE}/oauth/token",
                "registration_endpoint": f"{BASE}/oauth/register",
                "revocation_endpoint": f"{BASE}/oauth/revoke",
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
                "scopes_supported": ["mcp"],
                **self.auth_extra,
            }
        )

    async def register(self, request: Request) -> Response:
        body = await request.json()
        if body.get("token_endpoint_auth_method") != "none" or not body.get("redirect_uris"):
            return JSONResponse({"error": "invalid_client_metadata"}, status_code=400)
        client_id = "client-" + secrets.token_hex(4)
        self.clients[client_id] = list(body["redirect_uris"])
        return JSONResponse({"client_id": client_id, "redirect_uris": body["redirect_uris"]}, 201)

    async def authorize(self, request: Request) -> Response:
        q = request.query_params
        if q.get("redirect_uri") not in self.clients.get(q.get("client_id", ""), []):
            return Response("unknown app", status_code=400)
        if q.get("code_challenge_method") != "S256" or q.get("resource") != f"{BASE}/mcp":
            return Response("bad request", status_code=400)
        code = secrets.token_urlsafe(16)
        self.codes[code] = {
            "client_id": q["client_id"],
            "redirect_uri": q["redirect_uri"],
            "challenge": q["code_challenge"],
        }
        back = urlencode({"code": code, "state": q.get("state", ""), "iss": BASE})
        return RedirectResponse(f"{q['redirect_uri']}?{back}", status_code=302)

    def _pair(self, grant: int) -> dict[str, Any]:
        access, refresh = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
        self.access[access] = grant
        self.refresh[refresh] = grant
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": 3600,
            "refresh_token": refresh,
            "scope": "mcp",
        }

    async def token(self, request: Request) -> Response:
        form = await request.form()
        grant_type = form.get("grant_type")
        self.token_requests.append(str(grant_type))
        if grant_type == "authorization_code":
            code = self.codes.pop(str(form.get("code")), None)
            verifier = str(form.get("code_verifier") or "")
            digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            if (
                not code
                or code["redirect_uri"] != form.get("redirect_uri")
                or code["challenge"] != digest.rstrip(b"=").decode()
            ):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            self.grants += 1
            return JSONResponse(self._pair(self.grants))
        if grant_type == "refresh_token":
            token = str(form.get("refresh_token"))
            if token in self.used_refresh:  # reuse: the whole link is revoked
                self.revoked.add(self.used_refresh[token])
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            grant = self.refresh.pop(token, None)
            if grant is None or grant in self.revoked:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            self.used_refresh[token] = grant
            return JSONResponse(self._pair(grant))
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    async def revoke(self, request: Request) -> Response:
        form = await request.form()
        grant = self.refresh.get(str(form.get("token")))
        if grant is not None:
            self.revoked.add(grant)
        return Response(status_code=200)

    # -- MCP -----------------------------------------------------------------------------------

    def _rpc(self, id_: Any, result: dict[str, Any]) -> Response:
        return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": result})

    async def mcp(self, request: Request) -> Response:
        if request.method != "POST":
            return JSONResponse({"error": "POST only"}, status_code=405, headers={"Allow": "POST"})
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ")
        grant = self.access.get(token)
        if self.reject_next_access:
            self.reject_next_access = False
            grant = None
        if grant is None or grant in self.revoked:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32001, "message": "Log opnieuw in."},
                },
                status_code=401,
                headers={"WWW-Authenticate": RESOURCE_CHALLENGE},
            )
        message = await request.json()
        method, id_ = message.get("method"), message.get("id")
        if id_ is None:
            return Response(status_code=202)
        if method == "initialize":
            return self._rpc(
                id_,
                {
                    "protocolVersion": message["params"].get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "runsynergy", "version": "0.0-test"},
                },
            )
        if method == "tools/list":
            schema = {"type": "object", "properties": {"slug": {"type": "string"}}}
            names = (
                "mijn_loopgroepen",
                "mijn_vandaag",
                "mijn_schema",
                "mijn_resultaten",
                "mijn_berichten",
            )
            tools = [{"name": n, "description": n, "inputSchema": schema} for n in names]
            return self._rpc(id_, {"tools": tools})
        if method == "tools/call":
            name = message["params"]["name"]
            args = message["params"].get("arguments") or {}
            self.calls.append((name, args))
            data, error = self.tool(name, args)
            content = [{"type": "text", "text": data if error else json.dumps(data)}]
            result: dict[str, Any] = {"content": content, "isError": error}
            if not error:
                result["structuredContent"] = data
            return self._rpc(id_, result)
        return JSONResponse(
            {"jsonrpc": "2.0", "id": id_, "error": {"code": -32601, "message": f"unknown {method}"}}
        )

    def _runner(self, args: dict[str, Any]) -> dict[str, Any] | None:
        return next(
            (c for c in self.clubs if c["slug"] == args.get("slug") and "loper" in c["rollen"]),
            None,
        )

    def tool(self, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
        if name == "mijn_loopgroepen":
            return {"loopgroepen": self.clubs}, False
        club = self._runner(args)
        if club is None:
            return "Die loopgroep hoort niet bij jouw loopgroepen als loper.", True
        slug = club["slug"]
        if name == "mijn_vandaag":
            return {
                "loopgroep": slug,
                "datum": self.today,
                "groepstraining": self.group_today,
                "trainingen": [],
            }, False
        if name == "mijn_schema":
            week = str(args.get("week") or min(self.weeks))
            return {
                "loopgroep": slug,
                "schema": "Najaar",
                "week": week,
                "weken": sorted(self.weeks),
                "trainingen": self.weeks.get(week, []),
            }, False
        if name == "mijn_resultaten":
            return {
                "loopgroep": slug,
                "resultaten": self.results,
                "tempos": None,
                "hartslag": None,
                "vo2max": None,
            }, False
        if name == "mijn_berichten":
            return {"loopgroep": slug, **self.messages}, False
        return f"Onbekende tool {name}", True
