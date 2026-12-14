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
from typing import Any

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


def _lead(text: str, tr: Any = None) -> str:
    """The report's text, line by line (8-11: the lines ran together in one paragraph). The
    first line is the advice, a little larger; "Herstel: …" lines get their heading in bold.
    The coach writes light Markdown in a longer report such as the week review: "## Week:"
    becomes a heading, "- …" lines a list and "! …" lines an attention line with its word
    and colour, so no Markdown mark shows in the mail."""
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines:
        return ""
    out = [
        f'<p style="margin:0 0 10px;font-size:16px;line-height:1.5;color:#111">'
        f"{html.escape(_plain(lines[0]))}</p>"
    ]
    items: list[str] = []

    def flush() -> None:
        if items:
            out.append(
                f'<ul style="margin:4px 0 8px;padding-left:20px;color:#222">{"".join(items)}</ul>'
            )
            items.clear()

    for line in lines[1:]:
        heading = _HEADING.match(line)
        if heading:
            flush()
            out.append(_section(heading.group(1).rstrip(": ").strip(), ""))
            continue
        if line.startswith(("- ", "* ", "• ")):
            items.append(f'<li style="margin:2px 0">{html.escape(_plain(line[2:].strip()))}</li>')
            continue
        flush()
        if line.startswith("!"):
            symbol, label, ink, wash = LEVELS["warn"]
            out.append(
                f'<p style="margin:6px 0">{_chip(symbol, tr(label) if tr else label, ink, wash)} '
                f'<span style="color:#111">{html.escape(_plain(line.lstrip("! ")))}</span></p>'
            )
            continue
        match = re.match(r"^([^:]{2,24}):\s+(.+)$", line)
        if match:
            out.append(
                f'<p style="margin:4px 0;color:#222"><b>{html.escape(_plain(match.group(1)))}:</b> '
                f"{html.escape(_plain(match.group(2)))}</p>"
            )
        else:
            out.append(f'<p style="margin:4px 0;color:#222">{html.escape(_plain(line))}</p>')
    flush()
    return "".join(out)


_HEADING = re.compile(r"^#{1,6}\s+(.+)$")
_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")


def _plain(text: str) -> str:
    """The text without Markdown emphasis marks (the mail shows no raw ``**``)."""
    return _EMPHASIS.sub(r"\2", text)


# Plan against done per sport, as in the week view's bars (plan_bars.js): a track whose fill
# is what was done, the hours as text and the state as a word, so colour is never the only
# channel. Tables with widths only: mail apps drop SVG and style sheets.
SPORT_NAMES = {
    "swim": "Swimming",
    "ride": "Cycling",
    "run": "Running",
    "strength": "Strength",
    "mobility": "Mobility",
    "core": "Core",
    "walk": "Walking",
}
PROGRESS_STATES = {
    "ahead": ("ahead of schedule", "#1b6b33"),
    "on_track": ("on schedule", "#1b6b33"),
    "behind": ("behind schedule", "#7a4d00"),
}


def _hours(seconds: Any) -> str:
    from vibesynergy.core import localisation

    return localisation.number((seconds or 0) / 3600, 1)


def _bar_row(name: str, sport: dict[str, Any], tr: Any, *, total: bool = False) -> str:
    goal, done = sport.get("goal_s") or 0, sport.get("done_s") or 0
    scale = max(goal, done, 1)
    fill = max(0, min(100, round(done / scale * 100)))
    state = PROGRESS_STATES.get(sport.get("state") or "")
    track = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="border-collapse:collapse;background:#e6e9ee;border-radius:4px"><tr>'
        + (
            f'<td width="{fill}%" style="height:10px;background:#175bc4;border-radius:4px;'
            'font-size:0;line-height:0">&nbsp;</td>'
            if fill
            else ""
        )
        + (
            f'<td width="{100 - fill}%" style="height:10px;font-size:0;line-height:0">&nbsp;</td>'
            if fill < 100
            else ""
        )
        + "</tr></table>"
    )
    figures = tr("{done} / {total} {unit}", done=_hours(done), total=_hours(goal), unit="h")
    word = (
        f'<br><span style="color:{state[1]};font-size:12px">{html.escape(tr(state[0]))}</span>'
        if state
        else ""
    )
    weight = "font-weight:600;" if total else ""
    return (
        f'<tr><td style="padding:4px 10px 4px 0;white-space:nowrap;{weight}color:#111">'
        f"{html.escape(name)}</td>"
        f'<td style="padding:4px 10px 4px 0;width:60%">{track}</td>'
        f'<td style="padding:4px 0;white-space:nowrap;color:#222;font-size:13px">'
        f"{html.escape(figures)}{word}</td></tr>"
    )


def _progress(progress: dict[str, Any], tr: Any, title: str) -> str:
    """The week's bars: the total first, then each sport the plan has time for."""
    sports = [s for s in progress.get("sports") or [] if (s.get("goal_s") or 0) > 0]
    if not progress.get("has_plan") or not sports:
        return ""
    rows = [_bar_row(tr("Total"), progress.get("totals") or {}, tr, total=True)]
    rows += [_bar_row(tr(SPORT_NAMES.get(s.get("family") or "", "Other")), s, tr) for s in sports]
    table = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border-collapse:collapse;font-size:14px">{"".join(rows)}</table>'
    )
    return _section(title, table)


# The day's colour on a daily advice mail (#89): the same as the dashboard's.
VERDICT_COLOURS = {
    "green": ("●", "Green", "#1b5e20", "#e6f4ea"),
    "amber": ("●", "Amber", "#7a4b00", "#fff3dc"),
    "red": ("●", "Red", "#8b1a1a", "#fde8e8"),
}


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
    parts.append(_lead(rich.get("text") or "", tr))
    if rich.get("progress"):
        parts.append(_progress(rich["progress"], tr, rich.get("progress_title") or tr("This week")))
    sessions = rich.get("sessions") or []
    if sessions:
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
        parts.append(
            _section(
                rich.get("sessions_title") or tr("Today"),
                f'<table style="border-collapse:collapse">{"".join(rows)}</table>',
            )
        )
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
