"""RunSynergy: group trainings, results and messages from the running-group app.

Two ways in, both set up in Settings → Sources → RunSynergy, both read only:

* the **calendar link** (ICS, contract 1): pasted once; every event of the groups the
  athlete runs in or coaches, with the parts of the training;
* the **MCP link** (#166): "Connect with RunSynergy" signs in with OAuth (the user's own
  login and two-factor step). It reads the runner tools: schedule and today, results, and
  messages with the group coach.

``trainings`` merges both into one snapshot, so the same training never shows twice: the
calendar link wins (it carries the role and the parts), the MCP adds what the link does not
have. Each event with contract-1 data becomes a ``group_training`` planned item. Those are
never counted as planned training themselves; ``query.group_training`` turns the ones the
athlete coaches into a workout proposal for the plan's "Training geven" session that day.

``results`` (Cooper tests, races) and ``messages`` come only through the MCP and become
``runsynergy_item`` rows; they sync less often (``min_age_minutes``). The role per running
group is read again on every sync: what RunSynergy no longer gives (a role that ended) is
gone with the next snapshot.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from vibesynergy.core.timeutil import Window, today_in
from vibesynergy.model import CalendarSpan, PlannedItem, RunSynergyItem
from vibesynergy.sources.base import DatasetKind, DatasetSpec, FetchedItem, Source
from vibesynergy.sources.runsynergy import feed, mcp_link

ITEM_KEY = "calendar-link"
MCP_KEY = "mcp"
PAST_DAYS = 14
AHEAD_DAYS = 366
MCP_WEEKS = 3  # this week and the next two: the runner's schedule read through the MCP
MCP_PAST_WEEKS = 2  # and the two before, so the snapshot covers PAST_DAYS like the link
RESULTS_MINUTES = 6 * 60
MESSAGES_MINUTES = 60
MESSAGE_DAYS = 60  # older messages are not kept
RUNNER = "loper"


class CalendarLinkError(ValueError):
    """The calendar link failed while the MCP link still gave the runner's schedule: the sync
    keeps what the MCP gave and still reports this, so the Sources card shows it."""


class RunSynergySource(Source):
    id = "runsynergy"
    name = "RunSynergy"
    live_config = True  # the link is pasted in the portal, which switches the source on

    def datasets(self):
        return [
            DatasetSpec(
                "trainings",
                DatasetKind.SNAPSHOT,
                "Group trainings from your RunSynergy calendar link and MCP link",
            ),
            DatasetSpec(
                "results",
                DatasetKind.SNAPSHOT,
                "Your Cooper tests and race results from RunSynergy (MCP link)",
                min_age_minutes=RESULTS_MINUTES,
            ),
            DatasetSpec(
                "messages",
                DatasetKind.SNAPSHOT,
                "Your messages with the group coach from RunSynergy (MCP link)",
                min_age_minutes=MESSAGES_MINUTES,
            ),
        ]

    def _store(self):
        return mcp_link.store_for(self.ctx.settings.secrets_dir)

    def configured(self) -> bool:
        return feed.link(self.ctx.settings.secrets_dir) is not None or mcp_link.linked(
            self._store()
        )

    def _previous(self, dataset: str = "trainings", key: str = ITEM_KEY) -> dict:
        if not self.ctx.raw:
            return {}
        raw_id = self.ctx.raw.current_id(self.id, dataset, key)
        if not raw_id:
            return {}
        try:
            return self.ctx.raw.load(raw_id).json() or {}
        except (OSError, ValueError):
            return {}

    def _span(self) -> Window:
        today = today_in(self.ctx.settings.timezone)
        return Window(today - timedelta(days=PAST_DAYS), today + timedelta(days=AHEAD_DAYS))

    def fetch(self, dataset, window):
        if dataset.name == "trainings":
            yield from self._fetch_trainings()
        elif mcp_link.linked(self._store()):
            yield from self._fetch_mcp_snapshot(dataset.name)

    def _fetch_ics(self, previous: dict) -> tuple[str, str | None] | None:
        """The calendar text and its ETag; None when RunSynergy says it is unchanged."""
        import requests

        from vibesynergy.sources.http_timeout import http_timeout_seconds, requests_timeout_pair

        url = feed.link(self.ctx.settings.secrets_dir)
        if not url:
            raise ValueError("Paste your RunSynergy calendar link under Settings → Sources")
        headers = {"Accept": "text/calendar", "User-Agent": "VibeSynergy"}
        if previous.get("etag"):
            headers["If-None-Match"] = previous["etag"]
        timeout = requests_timeout_pair(http_timeout_seconds(self.ctx.settings, self.id))
        reply = requests.get(url, headers=headers, timeout=timeout)
        if reply.status_code == 304:
            return None  # unchanged since the archived copy
        if reply.status_code == 404:
            raise ValueError(
                "RunSynergy does not know this calendar link (stopped or renewed): "
                "paste the current one under Settings → Sources"
            )
        reply.raise_for_status()
        text = reply.content.decode("utf-8", errors="replace")
        feed.parse(text, self.ctx.settings.timezone)  # refuse anything that is not a calendar
        return text, reply.headers.get("ETag")

    def _fetch_trainings(self):
        previous = self._previous()
        has_link = feed.link(self.ctx.settings.secrets_dir) is not None
        has_mcp = mcp_link.linked(self._store())
        if not has_mcp:  # the calendar link alone, as before #166
            found = self._fetch_ics(previous)
            if found is None:
                return
            text, etag = found
            yield self._trainings_item({"ics": text, "etag": etag})
            return
        snapshot: dict[str, Any] = {}
        problems: list[Exception] = []
        calendar_problem: Exception | None = None
        if has_link:
            try:
                found = self._fetch_ics(previous)
                if found is None:
                    snapshot.update(ics=previous.get("ics"), etag=previous.get("etag"))
                else:
                    snapshot.update(ics=found[0], etag=found[1])
            except Exception as exc:  # the MCP still gives the runner's schedule
                problems.append(exc)
                calendar_problem = exc
                snapshot.update(ics=previous.get("ics"), etag=previous.get("etag"))
                self._warn("calendar link", exc)
        try:
            snapshot["mcp"] = schedule(self._store(), today_in(self.ctx.settings.timezone))
        except Exception as exc:  # fall back on the calendar link
            problems.append(exc)
            if not snapshot.get("ics"):
                raise
            self._warn("MCP", exc)
            if previous.get("mcp"):
                snapshot["mcp"] = previous["mcp"]
        if not snapshot.get("ics") and not snapshot.get("mcp") and problems:
            raise problems[0]
        yield self._trainings_item(snapshot)
        if calendar_problem is not None:
            # What the MCP gave is in; the dead or failing link must still show (sync status,
            # Sources card), or it would quietly serve its last copy forever.
            raise CalendarLinkError(
                f"Calendar link not read (the MCP link still works): {calendar_problem}"
            ) from calendar_problem

    def _warn(self, what: str, exc: Exception) -> None:
        if self.ctx.log:
            self.ctx.log.warning("RunSynergy %s not read: %s", what, exc)

    def _trainings_item(self, snapshot: dict[str, Any]) -> FetchedItem:
        span = self._span()
        return FetchedItem(
            ITEM_KEY,
            {
                **snapshot,
                "timezone": self.ctx.settings.timezone,
                "window": f"{span.start}..{span.end}",
            },
            window=span,
        )

    def _fetch_mcp_snapshot(self, name: str):
        tool = {"results": "mijn_resultaten", "messages": "mijn_berichten"}[name]
        data = per_runner_club(self._store(), tool)
        yield FetchedItem(MCP_KEY, {**data, "timezone": self.ctx.settings.timezone})

    def mappers(self):
        return {"trainings": map_trainings, "results": map_results, "messages": map_messages}

    def authenticate(self):
        raise ValueError(
            "RunSynergy is set up in the portal: Settings → Sources → RunSynergy "
            "(Connect with RunSynergy, or paste your calendar link)."
        )


def forget_mcp_data(sync, *, trainings: bool) -> None:
    """Unlinking the MCP takes its rows along: results and messages at once (an empty
    snapshot replaces them). ``trainings``: the trainings snapshot too, when no calendar link
    is left to sync it again without the MCP part."""
    for name in ("results", "messages"):
        sync.tombstone(RunSynergySource.id, name, MCP_KEY)
    if trainings:
        sync.tombstone(RunSynergySource.id, "trainings", ITEM_KEY)


# -- reading the MCP ------------------------------------------------------------------------


def _clubs(store) -> list[dict[str, Any]]:
    from vibesynergy.sources.runsynergy import mcp_client

    (found,) = mcp_client.call(store, [("mijn_loopgroepen", {})])
    if isinstance(found, Exception):
        raise found
    clubs = [c for c in found.get("loopgroepen") or [] if isinstance(c, dict) and c.get("slug")]
    mcp_link.remember_account(store, clubs)  # the role per group, read again on every sync
    return clubs


def _runner_clubs(clubs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in clubs if RUNNER in (c.get("rollen") or [])]


def coach_calls(clubs: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Calls for the groups he coaches. Empty until RunSynergy step 2 offers coach tools to
    this link (``mcp_client.COACH_TOOLS``); the calendar link covers them until then."""
    from vibesynergy.sources.runsynergy import mcp_client

    if not mcp_client.COACH_TOOLS:
        return []
    return []  # pragma: no cover - filled in when step 2 is there


def schedule(store, today: date) -> dict[str, Any]:
    """The runner's schedule per group: :data:`MCP_PAST_WEEKS` weeks back, this week and the
    weeks up to :data:`MCP_WEEKS`, and today. The weeks back keep last week's trainings in
    the snapshot after Monday (the snapshot replaces all rows of the one before)."""
    from vibesynergy.sources.runsynergy import mcp_client

    clubs = _clubs(store)
    monday = today - timedelta(days=today.weekday())
    calls: list[tuple[str, dict[str, Any]]] = []
    for club in _runner_clubs(clubs):
        calls.append(("mijn_vandaag", {"slug": club["slug"]}))
        for n in range(-MCP_PAST_WEEKS, MCP_WEEKS):
            week = (monday + timedelta(weeks=n)).isoformat()
            calls.append(("mijn_schema", {"slug": club["slug"], "week": week}))
    answers = mcp_client.call(store, calls + coach_calls(clubs)) if calls else []
    weeks: dict[str, list[dict[str, Any]]] = {}
    today_of: dict[str, dict[str, Any]] = {}
    for (name, args), answer in zip(calls, answers, strict=False):
        if isinstance(answer, Exception):
            continue  # a group he no longer runs in: nothing from it
        if name == "mijn_vandaag":
            today_of[args["slug"]] = answer
        else:
            weeks.setdefault(args["slug"], []).append(answer)
    return {
        "clubs": [
            {"slug": c["slug"], "naam": c.get("naam"), "rollen": list(c.get("rollen") or [])}
            for c in clubs
        ],
        "weeks": weeks,
        "today": today_of,
    }


def per_runner_club(store, tool: str) -> dict[str, Any]:
    """One runner tool for every group he runs in, with the group names."""
    from vibesynergy.sources.runsynergy import mcp_client

    clubs = _runner_clubs(_clubs(store))
    answers = mcp_client.call(store, [(tool, {"slug": c["slug"]}) for c in clubs]) if clubs else []
    return {
        "clubs": [{"slug": c["slug"], "naam": c.get("naam")} for c in clubs],
        "answers": {
            c["slug"]: a for c, a in zip(clubs, answers, strict=False) if isinstance(a, dict)
        },
    }


KEEP = (
    "club",
    "club_id",
    "groep",
    "rol",
    "soort",
    "titel",
    "type",
    "onderdelen",
    "kern_stappen",
    "url",
)


def _uid_key(uid: str) -> str | None:
    """The training number in a calendar UID (``rs-<club>-<day>-<number>@<host>``)."""
    head = uid.split("@", 1)[0]
    parts = head.split("-")
    return parts[-1] if len(parts) >= 3 and parts[0] == "rs" and parts[-1].isdigit() else None


def _title_key(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _calendar_keys(group: str, day: date, item: feed.Training) -> set[tuple[str, date, str]]:
    """What a calendar event can be recognised by in the MCP's schedule: its number, its kind,
    its start time and its title (the number and the kind do not always match the MCP's)."""
    keys = {(group, day, f"kind:{item.kind or 'groep'}")}
    if number := _uid_key(item.uid):
        keys.add((group, day, f"id:{number}"))
    if item.start:
        keys.add((group, day, f"start:{item.start}"))
    for title in (item.summary, item.data.get("titel")):
        if _title_key(title):
            keys.add((group, day, f"title:{_title_key(title)}"))
    return keys


def _mcp_keys(group: str, day: date, item: dict[str, Any], start: str | None) -> set:
    keys = {
        (group, day, f"kind:{item.get('soort') or 'groep'}"),
        (group, day, f"id:{item.get('id') or ''}"),
    }
    if start:
        keys.add((group, day, f"start:{str(start)[:5]}"))
    for title in (item.get("titel"), item.get("naam")):
        if _title_key(title):
            keys.add((group, day, f"title:{_title_key(title)}"))
    return keys


def _mcp_trainings(
    mcp: dict[str, Any], span: Window, seen: set[tuple[str, date, str]]
) -> list[PlannedItem]:
    """The runner's trainings from the MCP that the calendar link did not already give.
    ``seen``: the keys of every calendar event (:func:`_calendar_keys`); one match is enough."""
    names = {c["slug"]: str(c.get("naam") or c["slug"]) for c in mcp.get("clubs") or []}
    out: dict[str, PlannedItem] = {}
    for slug, weeks in (mcp.get("weeks") or {}).items():
        club = names.get(slug, slug)
        today = (mcp.get("today") or {}).get(slug) or {}
        group_today = today.get("groepstraining") or {}
        for week in weeks:
            for item in week.get("trainingen") or []:
                try:
                    day = date.fromisoformat(str(item.get("datum"))[:10])
                except ValueError:
                    continue  # an own training without a day yet
                if not span.start <= day <= span.end:
                    continue
                soort = str(item.get("soort") or "groep")
                number = str(item.get("id") or "")
                group = club.casefold()
                start = None
                if soort == "groep" and today.get("datum") == day.isoformat():
                    start = group_today.get("starttijd")
                if _mcp_keys(group, day, item, start) & seen:
                    continue  # the calendar link has it, with more detail
                key = f"mcp:{slug}:{number}:{day.isoformat()}"
                out[key] = PlannedItem(
                    source_id=key,
                    date=day,
                    kind="group_training",
                    title=item.get("titel") or item.get("naam"),
                    sport="running",
                    extra={
                        "club": club,
                        "rol": RUNNER,
                        "soort": soort,
                        "titel": item.get("titel") or item.get("naam"),
                        "kern": item.get("kern"),
                        "stappen": list(item.get("stappen") or []),
                        "optioneel": bool(item.get("optioneel")),
                        "gedaan": bool(item.get("gedaan")),
                        "start": start,
                        "sequence": 0,
                        "cancelled": bool(item.get("afgelast"))
                        or (start is not None and bool(group_today.get("afgelast"))),
                        "via": "mcp",
                    },
                )
    return list(out.values())


def map_trainings(raw):
    snapshot = raw.json()
    if snapshot.get("deleted"):  # the link was ended here (forget_mcp_data)
        return
    span = Window.parse(snapshot["window"])
    seen: set[tuple[str, date, str]] = set()
    for item in feed.parse(snapshot["ics"], snapshot["timezone"]) if snapshot.get("ics") else []:
        if not span.start <= item.day <= span.end:
            continue
        seen |= _calendar_keys(item.club.casefold(), item.day, item)
        yield PlannedItem(
            source_id=item.uid,
            date=item.day,
            kind="group_training",
            title=item.summary or item.data.get("titel"),
            sport="running",
            extra={
                **{key: item.data[key] for key in KEEP if key in item.data},
                "start": item.start,
                "minutes": item.minutes,
                "sequence": item.sequence,
                "cancelled": item.cancelled,
            },
        )
    if snapshot.get("mcp"):
        yield from _mcp_trainings(snapshot["mcp"], span, seen)
    yield CalendarSpan(span.start, span.end)


def _local_day(value: Any, zone: ZoneInfo) -> date | None:
    text = str(value or "")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(zone)
    return moment.date()


def _text(value: Any) -> str:
    """Free text of a person: RunSynergy wraps it as ``{tekst_van_persoon, let_op}``."""
    if isinstance(value, dict):
        return str(value.get("tekst_van_persoon") or "")
    return str(value or "")


def map_results(raw):
    """Own Cooper tests and race results, per running group he runs in."""
    snapshot = raw.json()
    names = {c["slug"]: str(c.get("naam") or c["slug"]) for c in snapshot.get("clubs") or []}
    for slug, answer in (snapshot.get("answers") or {}).items():
        for result in answer.get("resultaten") or []:
            try:
                day = date.fromisoformat(str(result.get("datum"))[:10])
            except ValueError:
                continue
            yield RunSynergyItem(
                source_id=f"result:{slug}:{result.get('id')}",
                kind="result",
                date=day,
                club=names.get(slug, slug),
                title=result.get("naam"),
                extra={
                    "soort": result.get("soort"),
                    "meters": result.get("meters"),
                    "tijd": result.get("tijd"),
                },
            )


def map_messages(raw):
    """Group messages and his own talks with the group coach, from the last
    :data:`MESSAGE_DAYS` days. Private: shown to him only, never in a public text."""
    snapshot = raw.json()
    zone = ZoneInfo(snapshot.get("timezone") or "UTC")
    names = {c["slug"]: str(c.get("naam") or c["slug"]) for c in snapshot.get("clubs") or []}
    fetched = raw.fetched_at if isinstance(getattr(raw, "fetched_at", None), datetime) else None
    newest: list[date] = []
    rows: list[RunSynergyItem] = []
    for slug, answer in (snapshot.get("answers") or {}).items():
        club = names.get(slug, slug)
        for m in answer.get("groepsberichten") or []:
            day = _local_day(m.get("datum"), zone)
            if day is None:
                continue
            newest.append(day)
            rows.append(
                RunSynergyItem(
                    source_id=f"message:{slug}:group:{m.get('id')}",
                    kind="message",
                    date=day,
                    club=club,
                    title=m.get("aan"),
                    extra={
                        "thread": "group",
                        "from": m.get("van"),
                        "mine": False,
                        "at": m.get("datum"),
                        "text": _text(m.get("tekst")),
                    },
                )
            )
        for talk in answer.get("gesprekken") or []:
            for n, m in enumerate(talk.get("berichten") or []):
                day = _local_day(m.get("datum"), zone)
                if day is None:
                    continue
                newest.append(day)
                rows.append(
                    RunSynergyItem(
                        source_id=f"message:{slug}:talk:{talk.get('coach_id')}:{m.get('datum')}:{n}",
                        kind="message",
                        date=day,
                        club=club,
                        title=talk.get("coach"),
                        extra={
                            "thread": "coach",
                            "from": m.get("van"),
                            "mine": bool(m.get("van_jou")),
                            "at": m.get("datum"),
                            "text": _text(m.get("tekst")),
                        },
                    )
                )
    anchor = fetched.astimezone(zone).date() if fetched else max(newest, default=None)
    if anchor is None:
        return
    oldest = anchor - timedelta(days=MESSAGE_DAYS)
    yield from (r for r in rows if r.date >= oldest)
