"""Lab results, typed in or taken from a file (#219): store, change, delete, undo and read.

Health data. It lives only in ``lab_result``: it is no daily metric, so nothing that
publishes, shares or pushes to another service sees it, and the SQL tool cannot read it.
The public insight line refuses a text that names a test (``publication_insight.private``).
Over MCP it needs the ``lab.read`` or ``lab.write`` right.

A reference range belongs to the entry, because labs differ. ``outside`` marks a value
against that range; what it means is for the AI coach and a professional, never a rule here.
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

from sqlalchemy import Engine, insert, select, update

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import utc_now
from vibesynergy.i18n import ENGLISH, Refusal
from vibesynergy.store.schema import lab_result, lab_result_change

SUBJECT = 1
CUSTOM = "custom"
# key: (name, usual unit). The unit is a suggestion; the entry keeps what the lab reported.
TESTS: dict[str, tuple[str, str]] = {
    "hemoglobin": ("Haemoglobin", "mmol/L"),
    "hematocrit": ("Haematocrit", "L/L"),
    "leukocytes": ("White blood cells", "10^9/L"),
    "ferritin": ("Ferritin", "µg/L"),
    "vitamin_d": ("Vitamin D", "nmol/L"),
    "vitamin_b12": ("Vitamin B12", "pmol/L"),
    "folate": ("Folate", "nmol/L"),
    "glucose_fasting": ("Fasting glucose", "mmol/L"),
    "hba1c": ("HbA1c", "mmol/mol"),
    "cholesterol_total": ("Total cholesterol", "mmol/L"),
    "cholesterol_hdl": ("HDL cholesterol", "mmol/L"),
    "cholesterol_ldl": ("LDL cholesterol", "mmol/L"),
    "triglycerides": ("Triglycerides", "mmol/L"),
    "creatinine": ("Creatinine", "µmol/L"),
    "egfr": ("eGFR", "mL/min/1.73m²"),
    "sodium": ("Sodium", "mmol/L"),
    "potassium": ("Potassium", "mmol/L"),
    "magnesium": ("Magnesium", "mmol/L"),
    "alat": ("ALT", "U/L"),
    "creatine_kinase": ("Creatine kinase", "U/L"),
    "crp": ("CRP", "mg/L"),
    "tsh": ("TSH", "mIU/L"),
    "testosterone": ("Testosterone", "nmol/L"),
}
NAME_LIMIT = 80
UNIT_LIMIT = 30
NOTE_LIMIT = 2000
CLEARABLE = ("ref_low", "ref_high", "note")
_FIELDS = (
    "date",
    "test_key",
    "custom_name",
    "value",
    "unit",
    "ref_low",
    "ref_high",
    "note",
)


def find_test(test: str) -> tuple[str, str | None]:
    """``(test_key, custom_name)`` for a key or name of the list, or a name of its own."""
    text = " ".join(str(test or "").split())
    if not text:
        raise ValueError("name the test")
    wanted = text.casefold()
    for key, (name, _unit) in TESTS.items():
        if wanted in (key, name.casefold()):
            return key, None
    if len(text) > NAME_LIMIT:
        raise Refusal("the test name is at most {n} characters", n=NAME_LIMIT)
    return CUSTOM, text


def _number(value: Any, name: str) -> float:
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise Refusal("{name}: give a number.", name=ENGLISH(name)) from exc
    if not math.isfinite(number):
        raise Refusal("{name}: give a number.", name=ENGLISH(name))
    return number


def _checked(entry: dict[str, Any], today: date) -> dict[str, Any]:
    """The stored columns of one entry, checked as a whole."""
    out = dict(entry)
    if out["date"] > today:
        raise ValueError("a result cannot be in the future")
    out["value"] = _number(out["value"], "Value")
    for key, name in (("ref_low", "Reference from"), ("ref_high", "Reference to")):
        out[key] = None if out.get(key) is None else _number(out[key], name)
    low, high = out["ref_low"], out["ref_high"]
    if low is not None and high is not None and low > high:
        raise ValueError("The lower end of the reference range is above the upper end.")
    unit = " ".join(str(out.get("unit") or "").split())
    if not unit:
        raise ValueError("give the unit the lab used")
    if len(unit) > UNIT_LIMIT:
        raise Refusal("the unit is at most {n} characters", n=UNIT_LIMIT)
    out["unit"] = unit
    note = str(out.get("note") or "").strip()
    if len(note) > NOTE_LIMIT:
        raise Refusal("the note is at most {n} characters", n=NOTE_LIMIT)
    out["note"] = note or None
    return out


def outside(row: Any) -> str | None:
    """``low`` or ``high`` against the entry's own range, ``None`` inside it or without one."""
    if row["ref_low"] is not None and row["value"] < row["ref_low"]:
        return "low"
    if row["ref_high"] is not None and row["value"] > row["ref_high"]:
        return "high"
    return None


def view(row: Any) -> dict[str, Any]:
    key = row["test_key"]
    name = TESTS[key][0] if key in TESTS else row["custom_name"]
    return {
        "id": row["id"],
        "date": row["date"].isoformat(),
        "test": key,
        "name": name,
        "value": row["value"],
        "unit": row["unit"],
        "ref_low": row["ref_low"],
        "ref_high": row["ref_high"],
        "outside": outside(row),
        "note": row["note"],
    }


def _snapshot(row: Any) -> dict[str, Any]:
    return {k: row[k].isoformat() if k == "date" else row[k] for k in _FIELDS}


def _row(conn: Any, result_id: str) -> dict[str, Any]:
    found = conn.execute(select(lab_result).where(lab_result.c.id == result_id)).mappings().first()
    if found is None:
        raise ValueError(f"no lab result {result_id!r}")
    return dict(found)


def _live(conn: Any, result_id: str) -> dict[str, Any]:
    row = _row(conn, result_id)
    if row["removed_at"] is not None:
        raise ValueError(f"lab result {result_id!r} is deleted; undo brings it back")
    return row


def _log(conn: Any, result_id: str, action: str, before: Any, after: Any, author: str) -> None:
    conn.execute(
        insert(lab_result_change).values(
            result_id=result_id,
            action=action,
            before=before,
            after=after,
            author=author,
            at=utc_now(),
        )
    )


def add(engine: Engine, *, author: str, today: date, **entry: Any) -> dict[str, Any]:
    """Store one result (the fields of :func:`_add`)."""
    with engine.begin() as conn:
        return _add(conn, author=author, today=today, **entry)


def add_many(
    engine: Engine, entries: list[dict[str, Any]], *, author: str, today: date
) -> list[dict[str, Any]]:
    """Store the results the athlete checked from a file: all of them or, when one is
    refused, none. One that is there already comes back with ``already_stored``."""
    with engine.begin() as conn:
        return [_add(conn, author=author, today=today, **entry) for entry in entries]


def _unit_key(unit: str) -> str:
    """A unit for comparing only: one sign for micro (also typed as u) and for litre."""
    text = re.sub(r"^u(?=(?:g|mol)\b)", "µ", unit.replace("\u03bc", "µ"))
    return re.sub(r"(^|/)l(?=/|$)", r"\1L", text)


def _add(
    conn: Any,
    *,
    day: date,
    test: str,
    value: Any,
    unit: str | None = None,
    ref_low: Any = None,
    ref_high: Any = None,
    note: str | None = None,
    author: str,
    today: date,
) -> dict[str, Any]:
    """Store one result. Without a unit a listed test takes its usual one. The same result
    again (day, test, value, unit) returns the one that is there."""
    key, custom = find_test(test)
    entry = _checked(
        {
            "date": day,
            "test_key": key,
            "custom_name": custom,
            "value": value,
            "unit": unit or (TESTS[key][1] if key in TESTS else None),
            "ref_low": ref_low,
            "ref_high": ref_high,
            "note": note,
        },
        today,
    )
    same = conn.execute(
        select(lab_result).where(
            lab_result.c.date == day,
            lab_result.c.test_key == key,
            lab_result.c.value == entry["value"],
            lab_result.c.removed_at.is_(None),
        )
    ).mappings()
    for row in same:
        named = (row["custom_name"] or "").casefold() == (custom or "").casefold()
        if named and _unit_key(row["unit"]) == _unit_key(entry["unit"]):
            return {**view(row), "already_stored": True}
    result_id = new_id("lab")
    now = utc_now()
    conn.execute(
        insert(lab_result).values(
            id=result_id, subject_id=SUBJECT, created_at=now, updated_at=now, **entry
        )
    )
    row = _row(conn, result_id)
    _log(conn, result_id, "add", None, _snapshot(row), author)
    return view(row)


def change(
    engine: Engine,
    result_id: str,
    *,
    day: date | None = None,
    test: str | None = None,
    value: Any = None,
    unit: str | None = None,
    ref_low: Any = None,
    ref_high: Any = None,
    note: str | None = None,
    clear: tuple[str, ...] = (),
    author: str,
    today: date,
) -> dict[str, Any]:
    """Change the given fields; ``clear`` empties a range bound or the note."""
    unknown = set(clear) - set(CLEARABLE)
    if unknown:
        raise ValueError(f"clear takes {', '.join(CLEARABLE)}")
    with engine.begin() as conn:
        row = _live(conn, result_id)
        entry = {k: row[k] for k in _FIELDS}
        given = {
            "date": day,
            "value": value,
            "unit": unit,
            "ref_low": ref_low,
            "ref_high": ref_high,
            "note": note,
        }
        entry.update({k: v for k, v in given.items() if v is not None})
        if test is not None:
            entry["test_key"], entry["custom_name"] = find_test(test)
        entry.update({k: None for k in clear})
        entry = _checked(entry, today)
        if entry == {k: row[k] for k in _FIELDS}:
            return view(row)
        conn.execute(
            update(lab_result)
            .where(lab_result.c.id == result_id)
            .values(updated_at=utc_now(), **entry)
        )
        after = _row(conn, result_id)
        _log(conn, result_id, "change", _snapshot(row), _snapshot(after), author)
    return view(after)


def delete(engine: Engine, result_id: str, *, author: str) -> dict[str, Any]:
    with engine.begin() as conn:
        row = _live(conn, result_id)
        now = utc_now()
        conn.execute(
            update(lab_result)
            .where(lab_result.c.id == result_id)
            .values(removed_at=now, updated_at=now)
        )
        _log(conn, result_id, "delete", _snapshot(row), None, author)
    return {"id": result_id, "deleted": True}


def take_back(engine: Engine, result_ids: list[str], *, author: str) -> list[str]:
    """Undo one import: delete the results it added. One that was changed or deleted since
    stays as it is. Returns the ids that were taken back."""
    taken = []
    with engine.begin() as conn:
        for result_id in dict.fromkeys(result_ids):
            row = _live(conn, result_id) if _only_added(conn, result_id) else None
            if row is None:
                continue
            now = utc_now()
            conn.execute(
                update(lab_result)
                .where(lab_result.c.id == result_id)
                .values(removed_at=now, updated_at=now)
            )
            _log(conn, result_id, "delete", _snapshot(row), None, author)
            taken.append(result_id)
    return taken


def _only_added(conn: Any, result_id: str) -> bool:
    actions = conn.execute(
        select(lab_result_change.c.action).where(lab_result_change.c.result_id == result_id)
    ).scalars()
    return list(actions) == ["add"]


def undo(engine: Engine, result_id: str, *, author: str) -> dict[str, Any]:
    """Take back the last change of one result: an added one is deleted, a deleted one comes
    back, a changed one gets its old values. Undoing twice puts the change back."""
    with engine.begin() as conn:
        row = _row(conn, result_id)
        last = (
            conn.execute(
                select(lab_result_change)
                .where(lab_result_change.c.result_id == result_id)
                .order_by(lab_result_change.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        if last is None:
            raise ValueError("nothing to undo")
        current = None if row["removed_at"] is not None else _snapshot(row)
        before = last["before"]
        now = utc_now()
        if before is None:
            values: dict[str, Any] = {"removed_at": now}
        else:
            values = {**before, "date": date.fromisoformat(before["date"]), "removed_at": None}
        conn.execute(
            update(lab_result).where(lab_result.c.id == result_id).values(updated_at=now, **values)
        )
        _log(conn, result_id, "undo", current, before, author)
        after = _row(conn, result_id)
    if after["removed_at"] is not None:
        return {"id": result_id, "deleted": True}
    return view(after)


def results(
    engine: Engine,
    *,
    test: str | None = None,
    start: date | None = None,
    end: date | None = None,
) -> list[dict[str, Any]]:
    """The stored results, oldest first; ``test`` narrows to one test (key or name)."""
    query = select(lab_result).where(lab_result.c.removed_at.is_(None))
    if start is not None:
        query = query.where(lab_result.c.date >= start)
    if end is not None:
        query = query.where(lab_result.c.date <= end)
    key = custom = None
    if test is not None:
        key, custom = find_test(test)
        query = query.where(lab_result.c.test_key == key)
    with engine.connect() as conn:
        rows = conn.execute(
            query.order_by(lab_result.c.date, lab_result.c.created_at, lab_result.c.id)
        ).mappings()
        found = [dict(r) for r in rows]
    if custom is not None:
        found = [r for r in found if r["custom_name"].casefold() == custom.casefold()]
    return [view(r) for r in found]


def named_in(engine: Engine, text: str) -> bool:
    """Whether ``text`` names a test of the athlete's own (deleted ones too): the check
    that keeps it out of a public line. The listed tests are fixed words there."""
    flat = " ".join(str(text or "").split()).casefold()
    if not flat:
        return False
    with engine.connect() as conn:
        names = conn.execute(
            select(lab_result.c.custom_name).where(lab_result.c.custom_name.is_not(None)).distinct()
        ).scalars()
        found = [" ".join(str(n).split()).casefold() for n in names]
    return any(
        re.search(rf"(?<!\w){re.escape(name)}(?!\w)", flat) for name in found if len(name) > 1
    )


def outside_range(engine: Engine, day: date) -> list[dict[str, Any]]:
    """Per test the latest result up to ``day``, for those outside their range: the signal
    the AI coach inside VibeSynergy weighs."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for item in results(engine, end=day):
        latest[(item["test"], str(item["name"]).casefold())] = item
    keys = ("date", "name", "value", "unit", "ref_low", "ref_high", "outside", "note")
    return [{k: v[k] for k in keys} for v in latest.values() if v["outside"]]
