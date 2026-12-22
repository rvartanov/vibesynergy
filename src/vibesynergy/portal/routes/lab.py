"""Portal API routes: lab results (#219). Health data for the owner only: no share link
lists these routes (``portal/share.py``), and nothing here is published or sent elsewhere."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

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
        return envelope(
            lab_results.add(
                engine,
                day=_date(request.date),
                test=request.test,
                value=request.value,
                unit=request.unit,
                ref_low=request.ref_low,
                ref_high=request.ref_high,
                note=request.note,
                author=AUTHOR,
                today=today(),
            )
        )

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
