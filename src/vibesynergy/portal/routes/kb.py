"""Portal API routes: the Knowledge base section (#331). Read routes for the six tabs, the
search and one article, and the writes of the wiki: notes on any article and the athlete's
custom articles (a shipped article is read-only)."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from vibesynergy.portal.api import PortalKit
from vibesynergy.query import kb_language, kb_notes, kb_wiki, knowledge


class NoteRequest(BaseModel):
    slug: str
    text: str = Field(max_length=kb_notes.NOTE_MAX * 2)


class NoteEdit(BaseModel):
    id: str
    text: str = Field(max_length=kb_notes.NOTE_MAX * 2)


class NoteRemove(BaseModel):
    id: str


class SourceInput(BaseModel):
    citation: str = ""
    url: str | None = None


class CustomCreate(BaseModel):
    section: str
    title: str
    body_md: str
    sources: list[SourceInput] = []


class CustomEdit(BaseModel):
    slug: str
    expected_version: int
    title: str
    body_md: str
    sources: list[SourceInput] = []
    status: str | None = None


def register(kit: PortalKit) -> None:
    router = kit.router
    rt = kit.rt
    engine = kit.engine
    envelope = kit.envelope
    shown = kit.shown

    @router.get("/kb/list")
    def kb_list(tab: str, request: Request, archived: bool = False) -> Any:
        """The articles of one tab (methods, workouts, articles); archived ones only on
        request, read-only."""
        try:
            found = kb_wiki.listing(
                engine,
                tab,
                archived=archived,
                language=kb_language.for_request(request, rt.settings),
            )
            return envelope(shown(request, found))
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/kb/rules")
    def kb_rules(request: Request) -> dict[str, Any]:
        return envelope(shown(request, kb_wiki.rules_listing(engine)))

    @router.get("/kb/sources")
    def kb_sources(request: Request) -> dict[str, Any]:
        return envelope(shown(request, kb_wiki.sources_listing(engine)))

    @router.get("/kb/changes")
    def kb_changes(request: Request) -> dict[str, Any]:
        found = kb_wiki.changes(engine, markers=knowledge.private_markers(rt.settings))
        return envelope(shown(request, found))

    @router.get("/kb/search")
    def kb_search(q: str, request: Request) -> Any:
        try:
            return envelope(shown(request, kb_wiki.search(engine, q)))
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/kb/article")
    def kb_article(slug: str, request: Request) -> Any:
        try:
            found = kb_wiki.article(
                engine, slug, language=kb_language.for_request(request, rt.settings)
            )
            return envelope(shown(request, found, one=True))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    def _write(call) -> Any:
        try:
            return envelope(call())
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except knowledge.KnowledgeError as exc:
            return JSONResponse(status_code=409, content={"error": exc.code})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/kb/note")
    def kb_note_add(request: NoteRequest) -> Any:
        """Add a note to any article. Applied at once and logged with an undo."""
        return _write(lambda: kb_notes.add_note(engine, request.slug, request.text, author="user"))

    @router.post("/kb/note/edit")
    def kb_note_edit(request: NoteEdit) -> Any:
        return _write(lambda: kb_notes.edit_note(engine, request.id, request.text, author="user"))

    @router.post("/kb/note/remove")
    def kb_note_remove(request: NoteRemove) -> Any:
        return _write(lambda: kb_notes.remove_note(engine, request.id, author="user"))

    @router.post("/kb/custom")
    def kb_custom_create(request: CustomCreate) -> Any:
        """A custom article of your own in one section."""
        return _write(
            lambda: kb_wiki.create_custom(
                engine,
                request.section,
                request.title,
                request.body_md,
                sources=[s.model_dump() for s in request.sources],
                author="user",
            )
        )

    @router.post("/kb/custom/edit")
    def kb_custom_edit(request: CustomEdit) -> Any:
        """Save a custom article (a shipped one is refused), archive it or bring it back."""
        return _write(
            lambda: kb_wiki.edit_custom(
                engine,
                request.slug,
                title=request.title,
                body_md=request.body_md,
                sources=[s.model_dump() for s in request.sources],
                expected_version=request.expected_version,
                status=request.status,
                author="user",
            )
        )
