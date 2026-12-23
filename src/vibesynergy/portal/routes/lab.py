"""Portal API routes: lab results (#219). Health data for the owner only: no share link
lists these routes (``portal/share.py``), and nothing here is published. Only the picture of a
report goes to the AI service, when the athlete asks for it (``coach_runner.lab_reader``)."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from vibesynergy.portal.api import PortalKit, _date
from vibesynergy.query import lab_results

AUTHOR = "portal"


class LabResultRequest(BaseModel):
    """One result as the form holds it; an empty range bound or note is cleared."""

    date: str
    test: str
    value: float
    unit: str
    ref_low: float | None = None
    ref_high: float | None = None
    note: str | None = None


class LabImportRequest(BaseModel):
    """The results the athlete checked and saved from a file; the file itself is never stored."""

    results: list[LabResultRequest] = Field(min_length=1, max_length=5000)


class LabImportUndoRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)


def _entry(request: LabResultRequest) -> dict[str, Any]:
    return {
        "day": _date(request.date),
        "test": request.test,
        "value": request.value,
        "unit": request.unit,
        "ref_low": request.ref_low,
        "ref_high": request.ref_high,
        "note": request.note,
    }


def register(kit: PortalKit) -> None:
    router = kit.router
    engine = kit.engine
    today = kit.today
    envelope = kit.envelope

    @router.get("/lab-results")
    def lab_list() -> dict[str, Any]:
        return envelope(
            {
                "results": lab_results.results(engine),
                "tests": [
                    {"test": key, "name": name, "unit": unit}
                    for key, (name, unit) in lab_results.TESTS.items()
                ],
                "today": today().isoformat(),
            }
        )

    @router.post("/lab-results")
    def lab_add(request: LabResultRequest) -> dict[str, Any]:
        return envelope(lab_results.add(engine, **_entry(request), author=AUTHOR, today=today()))

    @router.post("/lab-results/import")
    def lab_import(request: LabImportRequest) -> dict[str, Any]:
        entries = [_entry(r) for r in request.results]
        return envelope(
            {"results": lab_results.add_many(engine, entries, author=AUTHOR, today=today())}
        )

    @router.post("/lab-results/import/undo")
    def lab_import_undo(request: LabImportUndoRequest) -> dict[str, Any]:
        return envelope({"deleted": lab_results.take_back(engine, request.ids, author=AUTHOR)})

    @router.get("/lab-results/reader")
    def lab_reader_state() -> dict[str, Any]:
        """Whether the AI coach's model can read the picture of a report now."""
        from vibesynergy.coach_runner import lab_reader

        return envelope({"state": lab_reader.state(kit.rt)})

    @router.post("/lab-results/reader")
    async def lab_read_page(request: Request) -> dict[str, Any]:
        """One page as a JPEG in the body, read by the AI; nothing of it is stored."""
        from vibesynergy.coach_runner import lab_reader

        image = bytearray()
        async for chunk in request.stream():
            image += chunk
            if len(image) > lab_reader.MAX_BYTES:
                raise ValueError("this image is too large")
        return envelope(await run_in_threadpool(lab_reader.read, kit.rt, bytes(image)))

    @router.post("/lab-results/{result_id}")
    def lab_change(result_id: str, request: LabResultRequest) -> dict[str, Any]:
        empty = tuple(k for k in lab_results.CLEARABLE if getattr(request, k) in (None, ""))
        return envelope(
            lab_results.change(
                engine,
                result_id,
                day=_date(request.date),
                test=request.test,
                value=request.value,
                unit=request.unit,
                ref_low=request.ref_low,
                ref_high=request.ref_high,
                note=request.note or None,
                clear=empty,
                author=AUTHOR,
                today=today(),
            )
        )

    @router.post("/lab-results/{result_id}/delete")
    def lab_delete(result_id: str) -> dict[str, Any]:
        return envelope(lab_results.delete(engine, result_id, author=AUTHOR))

    @router.post("/lab-results/{result_id}/undo")
    def lab_undo(result_id: str) -> dict[str, Any]:
        return envelope(lab_results.undo(engine, result_id, author=AUTHOR))
