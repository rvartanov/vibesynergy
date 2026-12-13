"""Portal API routes: the Knowledge base section (#331). Read routes for the six tabs, the
search and one article; the notes and custom-article writes come with the notes UI."""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse

from vibesynergy.portal.api import PortalKit
from vibesynergy.query import kb_wiki, knowledge


def register(kit: PortalKit) -> None:
    router = kit.router
    rt = kit.rt
    engine = kit.engine
    envelope = kit.envelope

    @router.get("/kb/list")
    def kb_list(tab: str, archived: bool = False) -> Any:
        """The articles of one tab (methods, workouts, articles); archived ones only on
        request, read-only."""
        try:
            return envelope(kb_wiki.listing(engine, tab, archived=archived))
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/kb/rules")
    def kb_rules() -> dict[str, Any]:
        return envelope(kb_wiki.rules_listing(engine))

    @router.get("/kb/sources")
    def kb_sources() -> dict[str, Any]:
        return envelope(kb_wiki.sources_listing(engine))

    @router.get("/kb/changes")
    def kb_changes() -> dict[str, Any]:
        return envelope(kb_wiki.changes(engine, markers=knowledge.private_markers(rt.settings)))

    @router.get("/kb/search")
    def kb_search(q: str) -> Any:
        try:
            return envelope(kb_wiki.search(engine, q))
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/kb/article")
    def kb_article(slug: str) -> Any:
        try:
            return envelope(kb_wiki.article(engine, slug))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
