"""Composition root: builds the object graph shared by the CLI, worker, API and MCP."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine

from vibesynergy.core.config import Settings
from vibesynergy.normalize.normaliser import Normaliser
from vibesynergy.sources.base import Source
from vibesynergy.sources.registry import SourceRegistry
from vibesynergy.store import db
from vibesynergy.store.blobs import BlobStore
from vibesynergy.store.parquet import ParquetStore
from vibesynergy.store.raw import RawStore
from vibesynergy.sync.engine import SyncEngine
from vibesynergy.sync.jobs import JobQueue
from vibesynergy.sync.worker import Worker, default_handlers


@dataclass
class Runtime:
    settings: Settings
    engine: Engine
    raw: RawStore
    registry: SourceRegistry
    parquet: ParquetStore
    normaliser: Normaliser
    sync: SyncEngine
    jobs: JobQueue
    scheduler: Any = None
    # The share-link gate (#231): one for the public and the portal app, so a link's tile
    # limit counts on both addresses together. Made by portal.app.share_gate.
    share_gate: Any = None
    # Asks the portal's first pages once after a start (#594). Made by portal.app.
    portal_warm_up: Any = None

    @classmethod
    def open(
        cls, settings: Settings, *, source_classes: Mapping[str, type[Source]] | None = None
    ) -> Runtime:
        from vibesynergy.core import localisation

        # Dates and units in mail, push and texts follow this install's choice (#436).
        localisation.activate(settings)
        engine = db.create_db_engine(settings.db_path)
        raw = RawStore(engine, BlobStore(settings.blob_dir))
        registry = SourceRegistry(settings, source_classes, raw=raw)
        parquet = ParquetStore(settings.parquet_dir)
        normaliser = Normaliser(engine, raw, registry, parquet)
        rt = cls(
            settings=settings,
            engine=engine,
            raw=raw,
            registry=registry,
            parquet=parquet,
            normaliser=normaliser,
            sync=SyncEngine(settings, engine, raw, registry, normaliser),
            jobs=JobQueue(engine),
        )
        rt.sync.on_change = rt.derive
        rt.sync.on_score = rt.score_predictions
        return rt

    def score_predictions(self) -> int:
        """Fill prediction outcomes from daily values. Safe to run more than once."""
        from vibesynergy.query.predictions import score_due

        return score_due(self.engine)

    def derive(self) -> None:
        """Rebuild the unified activity and daily tables (dedup, best-source rules)."""
        from vibesynergy.query import best_source

        best_source.rebuild(self.engine, self.settings)
        from vibesynergy.query import latency

        latency.processed(self.engine)
        from vibesynergy.query import journal

        journal.import_activity_notes(self.engine)
        from vibesynergy.query import plan_model

        plan_model.shadow_refresh(self.engine, self.settings)
        from vibesynergy.query import auto_names

        # The cutoff for the AI coach's names of new workouts (#114, #188).
        auto_names.after_derive(self)
        from vibesynergy.query import strength_fill

        # The coming strength sessions carry their weights, from the newest history (#963).
        strength_fill.after_derive(self)
        from vibesynergy.query import race_test_marks

        # A workout on the day of a planned test or race is marked, and its thresholds
        # computed as proposals (#84).
        race_test_marks.after_derive(self)
        from vibesynergy.query import plan_next_block

        # A block without a race that nears its end: one proposal for what comes next (#1226).
        plan_next_block.after_derive(self)
        from vibesynergy.query import agent_events

        agent_events.after_derive(self)
        from vibesynergy.query import training_ready

        # The figures of the Form page, so its first visit after new data does not wait.
        training_ready.after_derive(self)

    def worker(self, *, lane: str = "all") -> Worker:
        from vibesynergy import alerts, dropfolder, history
        from vibesynergy.coach_runner import schedule as coach_schedule
        from vibesynergy.query import (
            agent_events,
            calendar_mirror,
            garmin_course,
            garmin_strength,
            publication_auto,
        )

        handlers = default_handlers(self.sync, self.normaliser)
        handlers[agent_events.JOB] = lambda _job: agent_events.run(self)
        handlers["alerts"] = lambda _job: alerts.check(self)
        handlers[publication_auto.JOB] = lambda _job: publication_auto.run(self)
        from vibesynergy.query import text_sync

        handlers[text_sync.JOB] = lambda _job: text_sync.run(self)
        from vibesynergy.query import media_pull

        handlers[media_pull.JOB] = lambda _job: media_pull.run(self)
        handlers[calendar_mirror.JOB] = lambda _job: calendar_mirror.run(self)

        def garmin_workouts(job: Any) -> None:
            garmin_strength.run(self, (job.payload or {}).get("session_id"))
            garmin_course.follow_plan(self)

        handlers[garmin_strength.JOB] = garmin_workouts

        def garmin_route(job: Any) -> None:
            garmin_course.run(self, job.payload["session_id"], job.id)

        handlers[garmin_course.JOB] = garmin_route
        from vibesynergy.query import garmin_rides

        handlers[garmin_rides.JOB] = lambda _job: garmin_rides.run(self)
        from vibesynergy.query import garmin_backup

        def garmin_key(_job: Any) -> None:
            garmin_backup.run(self)

        handlers[garmin_backup.JOB] = garmin_key
        from vibesynergy.query import strava_uploads

        handlers[strava_uploads.JOB] = lambda _job: strava_uploads.run(self)
        from vibesynergy.query import intervals_uploads

        handlers[intervals_uploads.JOB] = lambda _job: intervals_uploads.run(self)
        from vibesynergy.query import quote_sources

        handlers[quote_sources.JOB] = lambda _job: quote_sources.run(self)
        from vibesynergy.query import kb_editorial

        handlers[kb_editorial.JOB] = lambda _job: kb_editorial.run(self)
        from vibesynergy.query import training_ready

        handlers[training_ready.JOB] = lambda job: training_ready.run(self, job.payload)
        handlers["dropfolder"] = lambda _job: dropfolder.scan(self)
        from vibesynergy.query import plan_model

        handlers[plan_model.MIRROR_JOB] = lambda _job: plan_model.run_mirror(
            self.engine, self.settings
        )
        handlers[coach_schedule.SCHEDULE_JOB] = lambda _job: coach_schedule.enqueue_due(self)
        from vibesynergy.coach_runner import contact as coach_contact

        handlers[coach_contact.JOB] = lambda _job: coach_contact.release(self)
        handlers[coach_schedule.JOB] = lambda job: coach_schedule.handle(self, job)
        handlers[history.JOB] = lambda job: history.run_step(self, job.payload["fill"])
        handlers[history.ARCHIVE_JOB] = lambda job: history.import_archive(
            self, job.payload["fill"], attempt=job.attempts, max_attempts=job.max_attempts
        )
        if lane not in {"all", "sync", "webhook", "archive", "coach"}:
            raise ValueError("Unknown worker lane")
        # Strava notifications are fetch_one/tombstone. Their own lane claims them while a
        # source sync is already running; the sync lane can still claim them when it is free.
        # A route for the watch (#988) goes there too: it should not wait for a long sync.
        # Coach runs take minutes, so they have a lane of their own and the sync lane skips them.
        webhook_kinds = ("fetch_one", "tombstone", garmin_course.JOB)
        kinds = {
            "archive": (history.ARCHIVE_JOB,),
            "webhook": webhook_kinds,
            "coach": coach_schedule.LANE_KINDS,
        }.get(lane)
        return Worker(
            self.jobs,
            handlers,
            kinds=kinds,
            exclude_kinds=(history.ARCHIVE_JOB, *coach_schedule.LANE_KINDS)
            if lane == "sync"
            else (),
        )

    def migrate(self) -> None:
        from vibesynergy import ai_view

        db.upgrade(self.engine)
        ai_view.fill(self)

    def schema_is_current(self) -> bool:
        return db.current_revision(self.engine) == db.head_revision()

    def close(self) -> None:
        from vibesynergy import ai_view

        ai_view.dispose(self.engine)
        self.engine.dispose()
