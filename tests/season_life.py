"""A made-up athlete who lives through a season with the app: a plan, training day by day, the
nightly work, changes, and what the app then shows. Everything goes the way the portal goes, with
the clock at the day of the athlete. All names, dates and data are synthetic."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from test_template_season import MONDAY, TODAY

from vibesynergy import alerts
from vibesynergy.coach_runner import replan
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core import timeutil
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    best_source,
    garmin_endurance,
    garmin_strength,
    ical_feed,
    kb_seeds,
    plan_model,
    thresholds,
)
from vibesynergy.store.schema import activity, daily_metric, plan_session, raw_item

SPORTS = {"Run": "running", "Ride": "cycling", "VirtualRide": "cycling", "Swim": "swimming"}
# What decides whether the plan is the same: what the athlete sees of a session.
FIELDS = ("id", "date", "sport", "name", "description", "duration_s", "status")
# Not the audit log: which of the "would run" lines of the AI coach's replan it holds differs
# between two installs in one process, with the switch off in both.
TABLES = ("plan_session", "plan_week", "plan_revision", "plan_proposal", "athlete_limit")
WATCH = ("run", "ride", "swim")
SPEED = {"running": 3.0, "cycling": 8.0, "swimming": 0.8}  # m/s, for a made-up distance

# Ids that differ per install.
IDS = re.compile(
    r"\b(?:[a-z]+_)?(?:[0-9A-HJKMNP-TV-Z]{26}|[0-9a-f]{12,64})\b|(?<=\"audit_id\": )\d+"
)


def set_clock(monkeypatch: Any, day: date, hour: int = 12) -> None:
    now = datetime.combine(day, time(hour), UTC)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(timeutil, "datetime", Frozen)


class Life:
    def __init__(self, rt: Any, monkeypatch: Any) -> None:
        self.rt, self.patch = rt, monkeypatch
        self.day = TODAY
        self.done: set[str] = set()
        self.acts = 0
        self.said: list[tuple[str, str, int, Any]] = []  # day, what was asked, status, answer
        kb_seeds.sync(rt.engine, create_only=True)
        self.at(TODAY)
        self.client = TestClient(create_portal_app(rt), base_url="http://localhost")

    # --- the clock and the requests ---

    def at(self, day: date) -> None:
        self.day = day
        set_clock(self.patch, day)

    def get(self, path: str, **query: Any) -> Any:
        reply = self.client.get(f"/api/{path}", params=query)
        assert reply.status_code == 200, (self.day, path, reply.text[:400])
        kind = reply.headers["content-type"]
        return reply.json()["data"] if kind.startswith("application/json") else reply.content

    def ask(self, path: str, body: dict[str, Any]) -> Any:
        """A change; what the app answers is kept, also when it refuses."""
        reply = self.client.post(f"/api/{path}", json=body, headers={"x-vibesynergy": "portal"})
        assert reply.status_code < 500, (self.day, path, body, reply.text[:400])
        found = reply.json()
        self.said.append((str(self.day), path, reply.status_code, found))
        return found.get("data", found)

    # --- the athlete ---

    def race(self, day: date, sport: str, km: float) -> str:
        body = {"name": "Made-up Race", "date": str(day), "sport": sport, "priority": "A"}
        return str(self.ask("races", body | {"distance_km": km})["race"]["id"])

    def races(self) -> list[dict[str, Any]]:
        from vibesynergy.query import races

        return [
            {"id": r["source_id"], "date": str(r["date"])}
            for r in races.rows(self.rt.engine, self.day, since=self.day)
        ]

    def settings(self, **settings: Any) -> Any:
        return self.ask("plan/changes", {"edits": [{"subject": "settings", "settings": settings}]})

    def limit(self, words: str) -> str:
        """A limit in the athlete's words, and the tap that confirms the pause it reads."""
        ident = str(self.ask("diary/limit", {"text": words})["id"])
        self.ask(f"diary/limit/{ident}", {"action": "confirm"})
        return ident

    def trained(self, weeks: int = 4, **minutes: tuple[tuple[int, float], ...]) -> None:
        for week in range(1, weeks + 1):
            for sport, days in minutes.items():
                for day, length in days:
                    when = MONDAY - timedelta(weeks=week, days=-day)
                    if when < TODAY:
                        self.act(when, sport, length)
        self._read(MONDAY - timedelta(weeks=weeks), TODAY)

    def act(self, day: date, sport: str, minutes: float, hour: int = 8) -> None:
        """A recording as the watch's service gives it. The nightly work makes the days and
        workouts of the app from such rows; a row in the result itself would not outlive it."""
        self.acts += 1
        began = datetime.combine(day, time(hour), UTC)
        with self.rt.engine.begin() as conn:
            conn.execute(
                activity.insert().values(
                    source="garmin",
                    source_id=str(self.acts),
                    subject_id=1,
                    start_utc=began,
                    tz_offset_s=0,
                    local_date=day,
                    sport=sport,
                    name="Training",
                    elapsed_s=minutes * 60,
                    moving_s=minutes * 60,
                    distance_m=minutes * 60 * SPEED[sport],
                    extra={},
                    raw_item_id=self._raw(conn),
                    updated_at=timeutil.utc_now(),
                )
            )

    def _raw(self, conn: Any) -> str:
        """The one made-up download that every row says it came from."""
        found = conn.scalar(select(raw_item.c.id).where(raw_item.c.id == "raw-made-up"))
        if found is None:
            now = timeutil.utc_now()
            conn.execute(
                raw_item.insert().values(
                    id="raw-made-up",
                    source="garmin",
                    dataset="made-up",
                    item_key="made-up",
                    sha256="0" * 64,
                    content_type="application/json",
                    size=0,
                    request={},
                    fetched_at=now,
                    last_seen_at=now,
                    is_current=True,
                )
            )
        return "raw-made-up"

    def _read(self, first: date, until: date) -> None:
        """The watch was read every day, so a day without training is known; then the app
        makes its own days and workouts of it."""
        with self.rt.engine.begin() as conn:
            raw = self._raw(conn)
            for n in range((until - first).days):
                conn.execute(
                    daily_metric.insert().values(
                        subject_id=1,
                        date=first + timedelta(days=n),
                        metric="steps",
                        source="garmin",
                        value=4000.0,
                        unit="count",
                        raw_item_id=raw,
                        updated_at=timeutil.utc_now(),
                    )
                )
        best_source.rebuild(self.rt.engine, self.rt.settings)

    def live(self, until: date, share: Callable[[dict[str, Any]], float]) -> None:
        """From today to the day before ``until``: the training as far as the athlete does it,
        with a watch that is read every day."""
        first = self.day
        for n, row in enumerate(self.sessions(first, until - timedelta(days=1))):
            sport, part = SPORTS.get(row["sport"]), share(row)
            if sport and part and row["id"] not in self.done:
                self.done.add(row["id"])
                self.act(row["date"], sport, part * row["duration_s"] / 60, 7 + n % 10)
        self.at(until)
        self._read(first, until)

    # --- the app by itself ---

    def night(self) -> None:
        """What the app does without being asked: after a sync, on the tick, and the checks."""
        alerts.check(self.rt)
        replan.due(self.rt, runner_settings.load(self.rt))
        self.rt.derive()

    # --- what there is ---

    def sessions(self, first: date, last: date) -> list[dict[str, Any]]:
        with self.rt.engine.connect() as conn:
            rows = conn.execute(
                select(plan_session)
                .where(plan_session.c.date.between(first, last))
                .where(plan_session.c.status == "planned")
                .order_by(plan_session.c.date, plan_session.c.id)
            ).mappings()
            return [dict(r) for r in rows]

    def plan(self) -> list[dict[str, Any]]:
        with self.rt.engine.connect() as conn:
            rows = conn.execute(select(plan_session).order_by(plan_session.c.id)).mappings()
            return [{k: str(r[k]) for k in FIELDS} for r in rows]

    def state(self) -> str:
        """Everything that is stored about the plan, without what differs per install."""
        out: dict[str, Any] = {
            "settings": prefs.load(self.rt.settings.data_dir).get("plan_builder")
        }
        with self.rt.engine.connect() as conn:
            for name in TABLES:
                out[name] = [
                    list(r) for r in conn.execute(text(f"select * from {name} order by rowid"))
                ]
        out["notices"] = [self.get("inbox", lang=lang) for lang in ("nl", "en")]
        found = json.dumps(out, default=str, sort_keys=True, ensure_ascii=False)
        return IDS.sub("<id>", found)

    def pages(self) -> dict[str, Any]:
        """The pages and downloads that show the plan; each has to answer."""
        monday = self.day - timedelta(days=self.day.weekday())
        found = {
            "today": self.get("today"),
            "season": self.get("plan/season"),
            "planning": self.get("planning", week=str(monday)),
            "chart": self.get("season-chart"),
            "builder": self.get("plan/builder"),
            "revisions": self.get("plan/revisions"),
            "inbox": self.get("inbox"),
        }
        for lang in ("nl", "en"):
            assert self.get("plan/export.xlsx", lang=lang)[:2] == b"PK"
            assert self.get("plan/export.pdf", lang=lang)[:4] == b"%PDF"
            found[f"booklet_{lang}"] = self.get("plan/booklet", lang=lang).decode()
        found["csv"] = self.get("plan/export.csv").decode()
        found["feed"] = self.feed("nl")
        return found

    def feed(self, lang: str) -> str:
        from vibesynergy.i18n import translator

        end = self.day + timedelta(days=14)
        body = ical_feed.render(self.rt.engine, self.day, end, tr=translator(lang))
        return body.decode().replace("\r\n ", "")

    def watch(self, days: int = 14) -> dict[str, dict[str, Any]]:
        """What would go to the watch; nothing is sent."""
        engine, day = self.rt.engine, self.day
        found = garmin_strength.desired(engine, day, days)
        found.update(garmin_endurance.desired(engine, day, WATCH, days))
        return found

    def thresholds(self, *measures: str) -> None:
        values = {
            "pace": [("run", "threshold_pace", 300), ("swim", "css", 115)],
            "heart_rate": [("run", "lthr", 165), ("bike", "lthr", 158)],
            "power": [("run", "threshold_power", 280), ("bike", "ftp", 240)],
        }
        for measure in measures:
            for sport, metric, value in values[measure]:
                thresholds.set_value(
                    self.rt.engine, sport=sport, metric=metric, value=value, today=self.day
                )

    def plan_id(self) -> str | None:
        return plan_model.current_plan_id(self.rt.engine)
