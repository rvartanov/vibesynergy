"""The alert and coach mail as HTML: sections, colour codes and symbols.

The plain-text body stays as the first part of every mail; this is the alternative part a
mail app shows when it can. Colours and symbols are those of the portal's chips:
green keep/done, amber adjust, grey skip, red missed or stop, blue proposal or note. All
styles are inline (mail apps drop style sheets) and every colour has a symbol and a word,
so nothing depends on colour alone.
"""

from __future__ import annotations

import html
import re
from datetime import date
from itertools import pairwise
from typing import Any

from vibesynergy import i18n
from vibesynergy.core import localisation
from vibesynergy.core.user_datetime import format_user_short_day

# decision -> (symbol, label, text colour, background)
DECISIONS = {
    "keep": ("✓", "Keep", "#1b6b33", "#e3f4e8"),
    "done": ("✓", "Done", "#1b6b33", "#e3f4e8"),
    "adjust": ("~", "Adjust", "#7a4d00", "#fff1d6"),
    "skip": ("\u2013", "Skip", "#4a4f57", "#eceef1"),
    "missed": ("!", "Missed", "#a3221b", "#fde6e4"),
    "proposal": ("?", "Proposal", "#1d4f91", "#e3edfb"),
}
# alert level -> (symbol, label, colour, background)
LEVELS = {
    "stop": ("!", "STOP", "#a3221b", "#fde6e4"),
    "warn": ("▲", "Attention", "#7a4d00", "#fff1d6"),
    "info": ("i", "Note", "#1d4f91", "#e3edfb"),
}
# "Label: text" lines in the coach's details become their own rows (Besluit, Onderbouwing,
# Morgen, Dag 9, Horizon ...); the label is kept as the coach wrote it.
_LABELLED = re.compile(r"^([A-ZÀ-Ý][^:\n]{1,40}?(?:\([^)]*\))?):\s+(.+)$")


# The week progress (the portal's "plan against done" bars) as mail-safe HTML. The sport
# colours are the portal's sport edge colours (``--sport-*-border`` in css/semantic.css,
# light mode; ``tests/test_mail_html.py`` keeps them equal), the ink and track those of the
# light tokens. A plan family maps to the portal's sport key as ``ds_icons.js`` does.
SPORT_KEY = {"ride": "bike", "core": "strength"}
SPORT_EDGE = {
    "swim": "#1b93bc",
    "bike": "#d7691f",
    "run": "#e64e7b",
    "strength": "#908c15",
    "mobility": "#c84fe6",
    "brick": "#6a7bea",
    "walk": "#289d16",
    "other": "#778b99",
}
SECONDARY = "#48606a"  # --secondary: the total row, which has no sport
TRACK = "#e9f0ee"  # --subtle
LINE = "#748b96"  # --line
INK = "#172b35"  # --ink
SPORT_STATE = {
    "ahead": "ahead of schedule",
    "on_track": "on schedule",
    "behind": "behind schedule",
}


def sport_key(family: str | None) -> str:
    key = SPORT_KEY.get(family or "", family or "other")
    return key if key in SPORT_EDGE else "other"


def _hours(seconds: Any, tr: Any) -> str:
    return tr("{n} h", n=localisation.number((seconds or 0) / 3600, 1))


def _hours_minutes(seconds: Any, tr: Any) -> str:
    total = round((seconds or 0) / 60)
    hours, minutes = divmod(total, 60)
    return tr("{h} h {m} min", h=hours, m=f"{minutes:02d}") if hours else tr("{m} min", m=minutes)


def _sports(progress: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in progress.get("sports") or [] if (s.get("goal_s") or 0) > 0]


def progress_conclusion(progress: dict[str, Any], tr: Any) -> tuple[str, str]:
    """The conclusion first, in two parts (the portal's ``conclusionParts``): the status in a
    few words, then the figures. Empty without a plan."""
    sports = _sports(progress)
    if not progress.get("has_plan") or not sports:
        return "", ""
    totals = progress.get("totals") or {}
    behind = [s for s in sports if s.get("state") == "behind"]
    lag = ", ".join(
        tr(
            "{sport} is {time} behind",
            sport=sport_label(s.get("family"), tr),
            time=_hours_minutes(s.get("behind_s"), tr),
        )
        for s in behind
    )
    if not totals.get("expected_s"):
        return tr(
            "The week starts: {planned} planned.", planned=_hours(totals.get("goal_s"), tr)
        ), ""
    so_far = tr(
        "You did {done} of the {expected} planned so far.",
        done=_hours(totals.get("done_s"), tr),
        expected=_hours(totals.get("expected_s"), tr),
    )
    if totals.get("state") == "behind":
        return tr("Behind schedule."), f"{so_far} {tr('{list}.', list=lag)}" if lag else so_far
    if behind:
        return tr("Almost on schedule."), f"{so_far} {tr('Only {list}.', list=lag)}"
    return tr("On schedule."), so_far


def sport_label(family: str | None, tr: Any) -> str:
    return i18n.design_label(f"sport.{sport_key(family)}", tr.lang)


def _rows(progress: dict[str, Any], tr: Any) -> list[dict[str, Any]]:
    """The total, then a row per sport with a plan: the figures the bars and the text show."""
    totals = progress.get("totals") or {}
    rows = [{"total": True, "name": tr("Total"), "key": "other", **_figures(totals)}]
    for sport in _sports(progress):
        rows.append(
            {
                "total": False,
                "name": sport_label(sport.get("family"), tr),
                "key": sport_key(sport.get("family")),
                **_figures(sport),
            }
        )
    return rows


def _figures(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "goal": item.get("goal_s") or 0,
        "done": item.get("done_s") or 0,
        "expected": item.get("expected_s") or 0,
        "state": item.get("state"),
    }


def _row_sentence(row: dict[str, Any], tr: Any) -> str:
    return ", ".join(
        part
        for part in (
            tr(
                "{sport}: {done} of {total} {unit} done, {expected} {unit} expected by now",
                sport=row["name"],
                done=localisation.number(row["done"] / 3600, 1),
                total=localisation.number(row["goal"] / 3600, 1),
                expected=localisation.number(row["expected"] / 3600, 1),
                unit="h",
            ),
            tr(SPORT_STATE[row["state"]]) if row["state"] in SPORT_STATE else "",
        )
        if part
    )


def _amount(row: dict[str, Any], tr: Any) -> str:
    return tr(
        "{done} / {total} {unit}",
        done=localisation.number(row["done"] / 3600, 1),
        total=localisation.number(row["goal"] / 3600, 1),
        unit="h",
    )


def progress_lines(progress: dict[str, Any] | None, tr: Any) -> list[str]:
    """The plain-text part of the week progress: the conclusion, then a line per row."""
    if not progress:
        return []
    headline, detail = progress_conclusion(progress, tr)
    if not headline:
        return []
    lines = [" ".join(part for part in (headline, detail) if part)]
    for row in _rows(progress, tr):
        mark = {"behind": "▲ ", "ahead": "✓ ", "on_track": "✓ "}.get(row["state"] or "", "")
        lines.append(f"- {row['name']}: {_amount(row, tr)} {mark}".rstrip())
    return lines


def _bar(row: dict[str, Any], tr: Any) -> str:
    """One bar as a table of cells: the fill is what was done, a dark 2 px cell is where the
    plan says you should be by now. Behind: an outlined, lighter fill and a triangle by the
    figures (a mail has no hatching); colour is never the only channel."""
    scale = max(row["goal"], row["done"], 1)
    done = min(100.0, row["done"] / scale * 100)
    tick = min(100.0, row["expected"] / scale * 100)
    edge = SECONDARY if row["total"] else SPORT_EDGE[row["key"]]
    behind = row["state"] == "behind"
    height = 14 if row["total"] else 10
    cuts = sorted({0.0, done, tick, 100.0})
    cells = []
    for start, end in pairwise(cuts):
        width = end - start
        filled = end <= done + 1e-9
        style = (
            f"background:{edge if not behind else '#ffffff'};"
            + (f"border:1px solid {edge};" if behind and filled else "")
            if filled
            else f"background:{TRACK};"
        )
        cells.append(
            f'<td width="{width:.1f}%" style="width:{width:.1f}%;height:{height}px;{style}'
            f'font-size:0;line-height:0">&nbsp;</td>'
        )
        if abs(end - tick) < 1e-9 and row["expected"]:
            cells.append(
                f'<td width="2" style="width:2px;background:{INK};font-size:0">&nbsp;</td>'
            )
    label = html.escape(_row_sentence(row, tr), quote=True)
    return (
        f'<table role="img" aria-label="{label}" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border-collapse:collapse;width:100%;border:1px solid {LINE};'
        f'border-radius:5px"><tr>{"".join(cells)}</tr></table>'
    )


def _progress_html(progress: dict[str, Any], tr: Any) -> str:
    headline, detail = progress_conclusion(progress, tr)
    if not headline:
        return ""
    rows = []
    for row in _rows(progress, tr):
        weight = "700" if row["total"] or row["state"] == "behind" else "400"
        mark = {"behind": "▲ ", "ahead": "✓ ", "on_track": "✓ "}.get(row["state"] or "", "")
        rows.append(
            f'<tr><td style="padding:5px 10px 5px 0;white-space:nowrap;color:{INK};'
            f'font-weight:{700 if row["total"] else 400}">{html.escape(row["name"])}</td>'
            f'<td style="padding:5px 10px;width:100%">{_bar(row, tr)}</td>'
            f'<td style="padding:5px 0;white-space:nowrap;text-align:right;color:{INK};'
            f'font-weight:{weight}">{mark}{html.escape(_amount(row, tr))}</td></tr>'
        )
    key = (
        f'<p style="margin:6px 0 0;color:#48606a;font-size:12px">'
        f"{html.escape(tr('done'))} \u25ac &nbsp; | {html.escape(tr('where you would be now'))}"
        f" &nbsp; \u25ad {html.escape(tr('outlined: behind'))}</p>"
    )
    return (
        f'<p style="margin:0 0 8px;color:{INK}"><b>{html.escape(headline)}</b>'
        f"{' ' + html.escape(detail) if detail else ''}</p>"
        f'<table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;'
        f'font-size:14px">{"".join(rows)}</table>{key}'
    )


def _period_title(period: dict[str, Any], tr: Any) -> tuple[str, str]:
    """The sessions block's title and, for a week, its date range ("ma 02-11-2026 to zo
    08-11-2026"). "Today" only without a period (the daily note)."""
    which = period.get("which")
    if which == "sessions":
        return tr("Sessions"), ""
    title = tr("This week") if which == "this" else tr("Next week")
    try:
        start = date.fromisoformat(str(period.get("start")))
        end = date.fromisoformat(str(period.get("end")))
    except ValueError:
        return title, ""
    return (
        title,
        f"{format_user_short_day(start, tr.lang)} \u2013 {format_user_short_day(end, tr.lang)}",
    )


def _by_day(sessions: list[dict[str, Any]]) -> list[tuple[date | None, list[dict[str, Any]]]]:
    """The sessions per day, in date order; those without a date come first, together."""
    groups: dict[date | None, list[dict[str, Any]]] = {}
    for item in sessions:
        try:
            day = date.fromisoformat(str(item.get("date")))
        except ValueError:
            day = None
        groups.setdefault(day, []).append(item)
    return sorted(groups.items(), key=lambda kv: (kv[0] is not None, kv[0] or date.min))


def day_lines(sessions: list[dict[str, Any]], tr: Any, line: Any) -> list[str]:
    """The plain-text sessions of a week, per day with weekday and date; ``line`` makes the
    text of one session."""
    out: list[str] = []
    for day, items in _by_day(sessions):
        if day is not None:
            out.append(format_user_short_day(day, tr.lang))
        out.extend(line(item) for item in items)
    return out


def _chip(symbol: str, label: str, ink: str, wash: str) -> str:
    return (
        f'<span style="display:inline-block;padding:2px 10px;border-radius:999px;'
        f'background:{wash};color:{ink};font-weight:600;font-size:13px;white-space:nowrap">'
        f"{html.escape(symbol)} {html.escape(label)}</span>"
    )


def _section(title: str, body: str) -> str:
    return (
        f'<h3 style="margin:20px 0 6px;font-size:15px;color:#111">{html.escape(title)}</h3>{body}'
    )


def _details(text: str, tr: Any) -> str:
    rows, loose = [], []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        match = _LABELLED.match(line)
        if match:
            rows.append(
                f'<tr><td style="padding:3px 12px 3px 0;vertical-align:top;color:#444;'
                f'white-space:nowrap">{html.escape(match.group(1))}</td>'
                f'<td style="padding:3px 0;color:#222">{html.escape(match.group(2))}</td></tr>'
            )
        else:
            loose.append(f'<p style="margin:4px 0;color:#222">{html.escape(line)}</p>')
    table = f'<table style="border-collapse:collapse;font-size:14px">{"".join(rows)}</table>'
    return _section(tr("Details"), (table if rows else "") + "".join(loose))


def _lead(text: str) -> str:
    """The report's text, line by line (8-11: the lines ran together in one paragraph). The
    first line is the advice, a little larger; "Herstel: …" lines get their heading in bold."""
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines:
        return ""
    out = [
        f'<p style="margin:0 0 10px;font-size:16px;line-height:1.5;color:#111">'
        f"{html.escape(lines[0])}</p>"
    ]
    for line in lines[1:]:
        match = re.match(r"^([^:]{2,24}):\s+(.+)$", line)
        if match:
            out.append(
                f'<p style="margin:4px 0;color:#222"><b>{html.escape(match.group(1))}:</b> '
                f"{html.escape(match.group(2))}</p>"
            )
        else:
            out.append(f'<p style="margin:4px 0;color:#222">{html.escape(line)}</p>')
    return "".join(out)


# The day's colour on a daily advice mail (#89): the same as the dashboard's.
VERDICT_COLOURS = {
    "green": ("●", "Green", "#1b5e20", "#e6f4ea"),
    "amber": ("●", "Amber", "#7a4b00", "#fff3dc"),
    "red": ("●", "Red", "#8b1a1a", "#fde8e8"),
}


def _session_table(sessions: list[dict[str, Any]], tr: Any) -> str:
    rows = []
    for s in sessions:
        symbol, label, ink, wash = DECISIONS.get(
            s.get("decision") or "", ("•", s.get("decision") or "", "#4a4f57", "#eceef1")
        )
        note = s.get("note") or ""
        rows.append(
            f'<tr><td style="padding:6px 12px 6px 0;vertical-align:top">'
            f"{_chip(symbol, tr(label), ink, wash)}</td>"
            f'<td style="padding:6px 0;color:#111"><b>{html.escape(s.get("title") or "")}</b>'
            f"{f'<br><span style="color:#444">{html.escape(note)}</span>' if note else ''}"
            f"</td></tr>"
        )
    return f'<table style="border-collapse:collapse">{"".join(rows)}</table>'


def _coach(record: dict[str, Any], tr: Any) -> str:
    rich = record.get("rich") or {}
    parts = []
    verdict = rich.get("verdict") or {}
    if verdict.get("state") == "done":
        # The day's sessions are done (#147): no colour to act on, the recovery in a line.
        parts.append(
            '<p style="margin:0 0 8px">'
            + _chip("✓", verdict.get("headline") or "", "#1b6b33", "#e3f4e8")
            + (
                f'<br><span style="color:#444;font-size:13px">'
                f"{html.escape(verdict.get('recovery') or '')}</span>"
                if verdict.get("recovery")
                else ""
            )
            + "</p>"
        )
    elif verdict.get("level") in VERDICT_COLOURS:
        symbol, label, ink, wash = VERDICT_COLOURS[verdict["level"]]
        parts.append(
            f'<p style="margin:0 0 8px">{_chip(symbol, tr(label), ink, wash)} '
            f'<b style="color:#111">{html.escape(verdict.get("headline") or "")}</b></p>'
        )
    if verdict.get("stamp"):
        # When and why this version came (#147): "Bijgewerkt 13:48, na je training".
        parts.append(
            f'<p style="margin:0 0 8px;color:#444;font-size:13px">'
            f"{html.escape(verdict['stamp'])}</p>"
        )
    parts.append(_lead(rich.get("text") or ""))
    period = rich.get("period")
    progress = rich.get("progress")
    chart = _progress_html(progress, tr) if progress else ""
    if chart:
        _, span = _period_title({"which": "this", **progress}, tr)
        caption = (
            f'<p style="margin:0 0 6px;color:#444;font-size:13px">{html.escape(span)}</p>'
            if span
            else ""
        )
        parts.append(_section(tr("This week"), caption + chart))
    sessions = rich.get("sessions") or []
    if sessions:
        title, span = _period_title(period, tr) if period else (tr("Today"), "")
        body = (
            f'<p style="margin:0 0 4px;color:#444;font-size:13px">{html.escape(span)}</p>'
            if span
            else ""
        )
        for day, items in _by_day(sessions) if period else [(None, sessions)]:
            if day is not None:
                body += (
                    f'<p style="margin:10px 0 2px;font-weight:600;color:#111">'
                    f"{html.escape(format_user_short_day(day, tr.lang))}</p>"
                )
            body += _session_table(items, tr)
        parts.append(_section(title, body))
    if rich.get("details"):
        parts.append(_details(rich["details"], tr))
    return "".join(parts)


def _alert(record: dict[str, Any], tr: Any) -> str:
    symbol, label, ink, wash = LEVELS.get(record.get("level") or "info", LEVELS["info"])
    detail = str(record.get("detail") or "").strip()
    return (
        f'<p style="margin:8px 0">{_chip(symbol, tr(label), ink, wash)} '
        f'<span style="color:#111">{html.escape(record.get("text") or "")}</span></p>'
        + (
            f'<p style="margin:2px 0 8px;color:#444;font-size:13px">{html.escape(detail)}</p>'
            if detail
            else ""
        )
    )


def render(records: list[dict[str, Any]], tr: Any, *, title: str, link: str | None) -> str:
    """One mail: each coach note in full, then the other alerts, then a link to the portal."""
    coach = [r for r in records if r.get("kind") == "daily_coach" and r.get("rich")]
    others = [r for r in records if r not in coach]
    body = []
    for record in coach:
        body.append(_coach(record, tr))
    if others:
        if coach:
            body.append(_section(tr("Also"), ""))
        seen: set[str] = set()
        for record in others:
            key = " ".join(str(record.get("text") or "").split()).casefold()
            if key in seen:
                continue
            seen.add(key)
            body.append(_alert(record, tr))
    button = (
        f'<p style="margin:24px 0 0"><a href="{html.escape(link)}" style="display:inline-block;'
        f"padding:8px 16px;border-radius:8px;background:#175bc4;color:#fff;text-decoration:none;"
        f'font-weight:600">{html.escape(tr("Open in VibeSynergy"))}</a></p>'
        if link
        else ""
    )
    return (
        '<!doctype html><html><body style="margin:0;background:#f4f5f7">'
        '<div style="max-width:600px;margin:0 auto;padding:20px;font:15px/1.5 '
        '-apple-system,Segoe UI,Roboto,sans-serif;background:#fff">'
        f'<h2 style="margin:0 0 12px;font-size:18px;color:#111">{html.escape(title)}</h2>'
        + "".join(body)
        + button
        + '<p style="margin:24px 0 0;color:#666;font-size:12px">VibeSynergy</p></div></body></html>'
    )
