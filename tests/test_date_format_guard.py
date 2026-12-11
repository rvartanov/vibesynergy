"""Dates on screen, in mail and in push texts come from ONE formatter per side (#373).

The portal formats dates only in ``static/js/format.js``; the server only in
``core/user_datetime.py``. This test fails when user-facing code formats a date by itself
again, so a later change to the house style is made in one place. Machine formats (ISO in
APIs, files, logs, iCal) are not dates for people and stay allowed.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).parents[1] / "src" / "vibesynergy"
JS = ROOT / "portal" / "static" / "js"

# Ways to format a date for people without the shared formatter.
JS_FORBIDDEN = {
    "toLocaleDateString / toLocaleTimeString": re.compile(r"toLocale(Date|Time)String\("),
    "Intl.DateTimeFormat": re.compile(r"Intl\.DateTimeFormat\("),
    "a date cut out of an ISO text": re.compile(r"\.slice\((5, 7|5, 10|8, 10|11, 16|11, 19)\)"),
    "the old day-and-month name helper": re.compile(r"\bdayMonth\("),
}

# Each entry says why it is no date for people.
JS_ALLOWED = {
    "format.js": "the shared formatter itself",
    "refresh_policy.js": "computes today's ISO day in a time zone, shows nothing",
    "sleep_detail.js": "computes minutes from noon for the chart axis, shows nothing",
}

PY_FORBIDDEN = {
    # %d-%m, %d %b, weekday or month names: dates for people. %Y%m%d (iCal) and %Y-%m stay.
    "strftime with a day or a name": re.compile(
        r"strftime\([^)]*((?<!%m)%-?d[-/ .]|%[aAbBe])|\{[^}]*:%-?d[-/ ]"
    ),
    "a day-month date built by hand": re.compile(r"\.day\}-\{[^}]*\.month\}"),
}

PY_ALLOWED = {
    "core/user_datetime.py": "the shared formatter itself",
}


def _hits(files: list[Path], base: Path, forbidden: dict, allowed: dict) -> list[str]:
    out = []
    for path in files:
        name = path.relative_to(base).as_posix()
        if name in allowed:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            out += [f"{name}:{number}: {why}" for why, rx in forbidden.items() if rx.search(line)]
    return out


def test_portal_pages_format_dates_only_in_format_js() -> None:
    hits = _hits(sorted(JS.rglob("*.js")), JS, JS_FORBIDDEN, JS_ALLOWED)
    assert not hits, "format dates with js/format.js (#373):\n" + "\n".join(hits)


def test_server_texts_format_dates_only_in_user_datetime() -> None:
    hits = _hits(sorted(ROOT.rglob("*.py")), ROOT, PY_FORBIDDEN, PY_ALLOWED)
    assert not hits, "format dates with core/user_datetime.py (#373):\n" + "\n".join(hits)


def test_the_allowlists_name_real_files() -> None:
    for name in JS_ALLOWED:
        assert (JS / name).is_file(), name
    for name in PY_ALLOWED:
        assert (ROOT / name).is_file(), name


def test_the_guard_catches_ad_hoc_formatting() -> None:
    """The patterns still bite: a guard that matches nothing guards nothing."""
    js = {
        'd.toLocaleDateString("nl-NL")',
        'new Intl.DateTimeFormat("nl", {})',
        "iso.slice(8, 10)",
        "dayMonth(x)",
    }
    for line in js:
        assert any(rx.search(line) for rx in JS_FORBIDDEN.values()), line
    py = {
        'day.strftime("%d-%m")',
        'day.strftime("%A %d %B")',
        'f"{day:%d-%m}"',
        'f"{day.day}-{day.month}-{day.year}"',
    }
    for line in py:
        assert any(rx.search(line) for rx in PY_FORBIDDEN.values()), line
    machine_formats = (
        'moment.strftime("%Y%m%dT%H%M%SZ")',
        'month.strftime("%Y-%m")',
        'now.strftime("%Y%m%d-%H%M%S")',
    )
    for machine in machine_formats:
        assert not any(rx.search(machine) for rx in PY_FORBIDDEN.values()), machine
