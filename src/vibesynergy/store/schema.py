"""Database schema (SQLAlchemy Core). Changes go through Alembic migrations.

Bookkeeping tables (raw archive, sync state, jobs, audit) and the canonical tables. Every canonical
row carries ``source`` and the ``raw_item_id`` it was
mapped from. Per-second streams and intraday wellness samples live in Parquet, not here.
"""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)

from vibesynergy.store.types import UTCDateTime


def _provenance() -> list:
    return [
        Column("raw_item_id", String, ForeignKey("raw_item.id"), nullable=False, index=True),
        Column("updated_at", UTCDateTime, nullable=False),
    ]


metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

# One row per version of a logical item a source returned (a day of sleep, an activity,
# a profile snapshot). The payload itself lives in the blob store under ``sha256``.
raw_item = Table(
    "raw_item",
    metadata,
    Column("id", String, primary_key=True),
    Column("source", String, nullable=False),
    Column("dataset", String, nullable=False),
    Column("item_key", String, nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("content_type", String, nullable=False),
    Column("size", Integer, nullable=False),
    Column("request", JSON, nullable=False),
    Column("window_start", Date),
    Column("window_end", Date),
    Column("fetched_at", UTCDateTime, nullable=False),
    Column("last_seen_at", UTCDateTime, nullable=False),
    Column("supersedes", String, ForeignKey("raw_item.id")),
    Column("is_current", Boolean, nullable=False),
    Column("normalised_at", UTCDateTime),
    Column("normalise_error", Text),
    Index(
        "uq_raw_item_current",
        "source",
        "dataset",
        "item_key",
        unique=True,
        sqlite_where=text("is_current = 1"),
    ),
    Index("ix_raw_item_sha256", "sha256"),
    # Every version of one item, oldest first (#88, #100: the history of a night).
    Index("ix_raw_item_source_dataset_item_key", "source", "dataset", "item_key"),
)

# Sync bookkeeping per source dataset: what has been collected and what went wrong.
dataset_state = Table(
    "dataset_state",
    metadata,
    Column("source", String, nullable=False),
    Column("dataset", String, nullable=False),
    Column("last_attempt_at", UTCDateTime),
    Column("last_success_at", UTCDateTime),
    Column("last_error", Text),
    Column("synced_from", Date),
    Column("synced_until", Date),
    Column("cursor", JSON),
    PrimaryKeyConstraint("source", "dataset"),
)

job = Table(
    "job",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("kind", String, nullable=False),
    Column("payload", JSON, nullable=False),
    Column("status", String, nullable=False),  # queued | running | done | dead
    Column("priority", Integer, nullable=False),
    Column("run_after", UTCDateTime, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("max_attempts", Integer, nullable=False),
    Column("dedupe_key", String),
    Column("created_at", UTCDateTime, nullable=False),
    Column("started_at", UTCDateTime),
    Column("finished_at", UTCDateTime),
    Column("locked_by", String),
    Column("last_error", Text),
    Index("ix_job_status_run_after", "status", "run_after"),
    Index(
        "uq_job_active_dedupe_key",
        "dedupe_key",
        unique=True,
        sqlite_where=text("status IN ('queued', 'running')"),
    ),
)

# Canonical daily scalar metrics (steps, resting HR, sleep score, HRV, …), one value per
# day, metric and source. Metric IDs follow the catalogue in docs/MCP.md §2.1.
daily_metric = Table(
    "daily_metric",
    metadata,
    Column("subject_id", Integer, nullable=False),
    Column("date", Date, nullable=False),
    Column("metric", String, nullable=False),
    Column("source", String, nullable=False),
    Column("value", Float, nullable=False),
    Column("unit", String, nullable=False),
    Column("raw_item_id", String, ForeignKey("raw_item.id"), nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("subject_id", "date", "metric", "source"),
    Index("ix_daily_metric_metric_date", "metric", "date"),
    Index("ix_daily_metric_raw_item_id", "raw_item_id"),
)

activity = Table(
    "activity",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("subject_id", Integer, nullable=False),
    Column("start_utc", UTCDateTime, nullable=False),
    Column("tz_offset_s", Integer),
    Column("local_date", Date, nullable=False),
    Column("sport", String, nullable=False),
    Column("sub_sport", String),
    Column("name", String),
    Column("elapsed_s", Float),
    Column("moving_s", Float),
    Column("distance_m", Float),
    Column("ascent_m", Float),
    Column("avg_hr", Float),
    Column("max_hr", Float),
    Column("avg_power", Float),
    Column("norm_power", Float),
    Column("avg_speed", Float),
    Column("calories", Float),
    Column("training_load", Float),
    Column("aerobic_te", Float),
    Column("anaerobic_te", Float),
    Column("device", String),
    Column("fit_id", String, index=True),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "source_id"),
    Index("ix_activity_local_date", "local_date"),
    Index("ix_activity_start_utc", "start_utc"),
)

# First observed stages for a source activity. Rebuilds and later corrections retain them.
activity_latency = Table(
    "activity_latency",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("finished_at", UTCDateTime),
    Column("source_event_at", UTCDateTime),
    Column("received_at", UTCDateTime),
    Column("queued_at", UTCDateTime),
    Column("fetch_started_at", UTCDateTime),
    Column("fetched_at", UTCDateTime),
    Column("processed_at", UTCDateTime),
    Column("dashboard_at", UTCDateTime),
    PrimaryKeyConstraint("source", "source_id"),
    Index("ix_activity_latency_finished_at", "finished_at"),
)

activity_lap = Table(
    "activity_lap",
    metadata,
    Column("source", String, nullable=False),
    Column("activity_source_id", String, nullable=False),
    Column("lap_index", Integer, nullable=False),
    Column("start_utc", UTCDateTime),
    Column("elapsed_s", Float),
    Column("moving_s", Float),
    Column("distance_m", Float),
    Column("avg_hr", Float),
    Column("max_hr", Float),
    Column("avg_power", Float),
    Column("avg_speed", Float),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "activity_source_id", "lap_index"),
)

activity_zone_time = Table(
    "activity_zone_time",
    metadata,
    Column("source", String, nullable=False),
    Column("activity_source_id", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("zone", Integer, nullable=False),
    Column("seconds", Float, nullable=False),
    Column("low", Float),
    *_provenance(),
    PrimaryKeyConstraint("source", "activity_source_id", "kind", "zone"),
)

sleep_session = Table(
    "sleep_session",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("subject_id", Integer, nullable=False),
    Column("local_date", Date, nullable=False),
    Column("start_utc", UTCDateTime),
    Column("end_utc", UTCDateTime),
    Column("duration_s", Float),
    Column("deep_s", Float),
    Column("light_s", Float),
    Column("rem_s", Float),
    Column("awake_s", Float),
    Column("score", Float),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "source_id"),
    Index("ix_sleep_session_local_date", "local_date"),
)

sleep_stage = Table(
    "sleep_stage",
    metadata,
    Column("source", String, nullable=False),
    Column("session_source_id", String, nullable=False),
    Column("start_utc", UTCDateTime, nullable=False),
    Column("end_utc", UTCDateTime, nullable=False),
    Column("stage", String, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "session_source_id", "start_utc"),
)

body_measurement = Table(
    "body_measurement",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("metric", String, nullable=False),
    Column("subject_id", Integer, nullable=False),
    Column("measured_at", UTCDateTime, nullable=False),
    Column("value", Float, nullable=False),
    Column("unit", String, nullable=False),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "source_id", "metric"),
    Index("ix_body_measurement_metric_measured_at", "metric", "measured_at"),
)

# Training zones with history: the zones valid on a date are the row with the latest
# valid_from on or before it (per kind and sport).
zone_set = Table(
    "zone_set",
    metadata,
    Column("source", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("sport", String, nullable=False),
    Column("valid_from", Date, nullable=False),
    Column("subject_id", Integer, nullable=False),
    Column("boundaries", JSON, nullable=False),
    Column("threshold", Float),
    Column("max_value", Float),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "kind", "sport", "valid_from"),
)

# The training calendar (coaching-plan workouts, scheduled workouts, events such as races) and
# the coaching plans themselves; a re-planned month replaces that month's rows.
planned_item = Table(
    "planned_item",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("subject_id", Integer, nullable=False),
    Column("date", Date, nullable=False, index=True),
    Column("kind", String, nullable=False),
    Column("title", String),
    Column("sport", String),
    Column("plan_id", String),
    Column("is_race", Boolean, nullable=False),
    Column("primary", Boolean, nullable=False),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "source_id"),
)

# Results and messages read from RunSynergy's MCP (#166). Replaced with every snapshot.
runsynergy_item = Table(
    "runsynergy_item",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("date", Date, nullable=False, index=True),
    Column("club", String, nullable=False),
    Column("title", String),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "source_id"),
)

# A small choice about a source, set in the portal and read everywhere (#425, migration
# 0100): RunSynergy's ``roles`` (which trainings come in as events). No row: never chosen.
source_setting = Table(
    "source_setting",
    metadata,
    Column("source", String, nullable=False),
    Column("name", String, nullable=False),
    Column("value", JSON, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("source", "name"),
)

# Race priority (A, B or C) chosen for a Garmin event, before races moved into VibeSynergy
# (``race``, migration 0053). Kept for the record; nothing reads it any more.
race_priority = Table(
    "race_priority",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("priority", String, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("source", "source_id"),
)

training_plan = Table(
    "training_plan",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("subject_id", Integer, nullable=False),
    Column("name", String, nullable=False),
    Column("start_date", Date),
    Column("end_date", Date),
    Column("status", String),
    Column("plan_type", String),
    Column("level", String),
    Column("extra", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("source", "source_id"),
)

# One row per decoded FIT file. The same file can arrive through several routes (API
# download, account export, a folder import); fit_id is identical for all copies.
fit_file = Table(
    "fit_file",
    metadata,
    Column("source", String, nullable=False),
    Column("fit_id", String, nullable=False, index=True),
    Column("file_type", String, nullable=False),
    Column("time_created", UTCDateTime),
    Column("manufacturer", String),
    Column("product", String),
    Column("serial_number", Integer),
    Column("start_utc", UTCDateTime),
    Column("sport", String),
    Column("source_activity_id", String),
    Column("messages", JSON, nullable=False),
    *_provenance(),
    PrimaryKeyConstraint("raw_item_id", "fit_id"),
)

# Derived: rebuilt by vibesynergy.derive from the tables above.

# Which activities from different sources are the same session. group_id is the
# "source:source_id" key of the group's primary activity.
activity_link = Table(
    "activity_link",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("group_id", String, nullable=False, index=True),
    Column(
        "rule",
        String,
        nullable=False,
    ),  # primary | same_id | fit_file | external_id | filename | time
    PrimaryKeyConstraint("source", "source_id"),
)

# A source copy that no longer exists where it came from (#151): Garmin answered 404 twice.
# The activity row and its history stay; the copy only leaves the group's live sources.
source_removed = Table(
    "source_removed",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("removed_at", UTCDateTime, nullable=False),
    Column("reason", String, nullable=False),  # write | read | sync
    PrimaryKeyConstraint("source", "source_id"),
)

# One row per real-world activity, fields chosen by the best-source rules.
activity_unified = Table(
    "activity_unified",
    metadata,
    Column("group_id", String, primary_key=True),
    Column("subject_id", Integer, nullable=False),
    Column("start_utc", UTCDateTime, nullable=False),
    Column("local_date", Date, nullable=False),
    Column("tz_offset_s", Integer),
    Column("sport", String, nullable=False),
    Column("name", String),
    Column("kind", String),  # NULL: personal workout; coaching: teaching a session
    Column("purpose", String),  # training | recovery | leisure | coached_by_me | race | test
    Column("elapsed_s", Float),
    Column("moving_s", Float),
    Column("distance_m", Float),
    Column("ascent_m", Float),
    Column("avg_hr", Float),
    Column("max_hr", Float),
    Column("avg_power", Float),
    Column("norm_power", Float),
    Column("avg_speed", Float),
    Column("calories", Float),
    Column("training_load", Float),
    Column("stream_key", String),  # parquet/streams/<stream_key>.parquet
    Column("primary_source", String, nullable=False),
    Column("sources", JSON, nullable=False),  # ["garmin:123", "strava:456", …]
    Column("updated_at", UTCDateTime, nullable=False),
    Index("ix_activity_unified_local_date", "local_date"),
)

# The same workouts without the copy read from Strava's API: what an AI sees (``ai_view``).
# Same columns and group ids; a workout that is only on Strava has no row.
activity_unified_ai = Table(
    "activity_unified_ai",
    metadata,
    *(
        Column(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable)
        for c in activity_unified.columns
    ),
    Index("ix_activity_unified_ai_local_date", "local_date"),
)

# Source identities survive a rebuild of activity_unified and a change of primary source.
coaching_override = Table(
    "coaching_override",
    metadata,
    Column("source_ref", String, primary_key=True),
    Column("is_coaching", Boolean, nullable=False),
)

coaching_rule = Table(
    "coaching_rule",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("match_type", String, nullable=False),
    Column("pattern", String, nullable=False),
)

activity_purpose_override = Table(
    "activity_purpose_override",
    metadata,
    Column("source_ref", String, primary_key=True),
    Column("purpose", String),  # NULL with auto_mark: an automatic mark the athlete undid
    Column("reason", String),
    # What the automatic race/test mark once set (#84), kept after the athlete's change.
    Column("auto_mark", String),
)

athlete_threshold = Table(
    "athlete_threshold",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("sport", String, nullable=False),
    Column("metric", String, nullable=False),
    Column("value", Float, nullable=False),
    Column("unit", String, nullable=False),
    Column("method", String, nullable=False),
    Column("source_device", String),
    Column("confidence", Float),
    Column("date_set", Date),
    Column("next_review", Date),
    Column("status", String, nullable=False),
    Column("history", JSON, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column(
        "superseded_by",
        Integer,
        ForeignKey("athlete_threshold.id"),
    ),
    Index("ix_athlete_threshold_sport_metric_status", "sport", "metric", "status"),
    Index(
        "uq_athlete_threshold_current_sport_metric",
        "sport",
        "metric",
        unique=True,
        sqlite_where=text("status = 'current'"),
    ),
)

# One value per day and metric, taken from the best source that has it.
daily_unified = Table(
    "daily_unified",
    metadata,
    Column("subject_id", Integer, nullable=False),
    Column("date", Date, nullable=False),
    Column("metric", String, nullable=False),
    Column("value", Float, nullable=False),
    Column("unit", String, nullable=False),
    Column("source", String, nullable=False),
    PrimaryKeyConstraint("subject_id", "date", "metric"),
    Index("ix_daily_unified_metric_date", "metric", "date"),
)

# OAuth 2.1 for the MCP endpoint (single user; approval with the portal account, #298). Codes
# and tokens are stored only as SHA-256 hashes, so a copy of the database grants no access.
oauth_client = Table(
    "oauth_client",
    metadata,
    Column("client_id", String, primary_key=True),
    Column("info", JSON, nullable=False),  # the registration (RFC 7591), as returned
    Column("created_at", UTCDateTime, nullable=False),
    Column("approved_at", UTCDateTime),  # first approval (portal account or passphrase)
    Column("revoked_at", UTCDateTime),
    # What the owner granted at the latest approval (consent), minus what was removed since.
    # Not the registration's ``scope``: that is only what the app may ask for (#303).
    Column("granted_scopes", JSON),
    # The last authenticated MCP call, refreshed at most once a minute (#345).
    Column("last_used_at", UTCDateTime),
)

oauth_grant = Table(
    "oauth_grant",
    metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("kind", String, nullable=False),  # code | access | refresh
    Column("client_id", String, ForeignKey("oauth_client.client_id"), nullable=False),
    Column("data", JSON, nullable=False),  # scopes, resource, PKCE challenge, redirect
    Column("expires_at", UTCDateTime),
    Column("created_at", UTCDateTime, nullable=False),
    Column("used_at", UTCDateTime),  # codes and refresh tokens are single use
    Index("ix_oauth_grant_client_id", "client_id"),
)

# Personal access tokens for MCP. Only a hash is stored; the token is shown once.
# expires_at is required for any token the loader will accept (there is no "never").
# scopes holds the granted names; the legacy value ["vibesynergy"] means every scope except publish.
mcp_pat = Table(
    "mcp_pat",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False, unique=True),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("token_prefix", String, nullable=False),  # first chars, for list/revoke hints
    Column("created_at", UTCDateTime, nullable=False),
    Column("last_used_at", UTCDateTime),
    Column("revoked_at", UTCDateTime),
    Column("expires_at", UTCDateTime),
    Column("scopes", JSON),
    Column("display_name", String),
)

# The role of each MCP connection (#118): ``own`` (the athlete's own agent, writes count as
# approved), ``primary`` (the one AI coach that gives the daily advice) or ``advisory``
# (notes and proposals only). ``client_id`` is the connection's id: an OAuth client id,
# ``pat:<id>`` or ``coach-runner`` (the AI coach inside VibeSynergy).
coach_role = Table(
    "coach_role",
    metadata,
    Column("client_id", String, primary_key=True),
    Column("role", String, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

# A plan change an AI coach may not make by itself (#118): the tool call is kept as it
# came in and carried out when the athlete approves it under Waiting for you.
plan_proposal = Table(
    "plan_proposal",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    Column("author_name", String),
    Column("role", String, nullable=False),
    Column("tool", String, nullable=False),
    Column("arguments", JSON, nullable=False),
    Column("reason", Text, nullable=False),
    Column("summary", JSON, nullable=False),
    Column("status", String, nullable=False),  # open | approved | rejected
    Column("decided_at", UTCDateTime),
    Column("result", JSON),
    Index("ix_plan_proposal_status", "status"),
)

# Per coach app (#319): may it apply plan changes the athlete agreed to in the chat?
# Off by default; only the athlete switches it, in Settings → Sharing → Coach apps.
coach_app_setting = Table(
    "coach_app_setting",
    metadata,
    Column("client_id", String, primary_key=True),
    Column("chat_apply", Boolean, nullable=False, server_default=text("0")),
    Column("updated_at", UTCDateTime, nullable=False),
)

# A plan change an AI coach applied because the athlete agreed to it in the chat (#319):
# one tool call, applied once (``idempotency_key`` per author), with his words and the
# inverse call that undoes it.
plan_chat_change = Table(
    "plan_chat_change",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    Column("author_name", String),
    Column("tool", String, nullable=False),
    Column("arguments", JSON, nullable=False),
    Column("reason", Text, nullable=False),
    Column("confirmation", Text, nullable=False),
    Column("idempotency_key", String, nullable=False),
    Column("status", String, nullable=False),  # applying | applied | undone
    Column("version", Integer),
    Column("summary", JSON),
    Column("undo", JSON),
    Column("undone_at", UTCDateTime),
    Column("undo_version", Integer),
    # chat: the athlete agreed to it in a chat (#319). full_ai: stored earlier, the AI coach
    # made it by itself in full AI mode (#844), so ``confirmation`` is empty.
    Column("kind", String, nullable=False, server_default="chat"),
    UniqueConstraint("author", "idempotency_key", name="uq_plan_chat_change_author_key"),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("at", UTCDateTime, nullable=False),
    Column("actor", String, nullable=False),
    Column("action", String, nullable=False),
    Column("detail", JSON, nullable=False),
    Column("client_id", String),
    Column("author", String),
    Column("scope", String),
    Column("target", String),
    Column("outcome", String),
    Column("ms", Integer),
    # Rows are looked up by action and target, and old read rows deleted by time (#203).
    Index("ix_audit_log_action_target", "action", "target"),
    Index("ix_audit_log_at", "at"),
)

# Secret links that show (parts of) the portal to someone without tailnet access. Only a hash
# of the code is kept; the link itself is shown once when it is made.
share_link = Table(
    "share_link",
    metadata,
    Column("id", String, primary_key=True),  # short public id, for revoking and listing
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("title", String, nullable=False),  # who it is for
    Column("pages", JSON, nullable=False),  # portal pages it shows
    Column("can_write", Boolean, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("expires_at", UTCDateTime),
    Column("revoked_at", UTCDateTime),
    Column("last_used_at", UTCDateTime),
    Column("uses", Integer, nullable=False),
)

# Your own diary: notes for a day, a span of days or one
# activity, with tags (sick, travel, alcohol, …); a short morning check-in; and an injury log
# with a pain score per day. Entered by you (through an AI app, the portal or the CLI), or
# imported from a source (e.g. Strava descriptions), which then sets ``source_ref``.
note = Table(
    "note",
    metadata,
    Column("id", String, primary_key=True),  # note_…
    Column("subject_id", Integer, nullable=False),
    Column("start_date", Date, nullable=False),
    Column("end_date", Date, nullable=False),  # = start_date for a single day
    Column("activity_id", String),  # optional: the activity it is about
    Column("text", Text, nullable=False),
    Column("tags", JSON, nullable=False),
    Column("source", String, nullable=False),  # portal | cli | client:<id> | ai | garmin | strava
    Column("source_ref", String),  # imported notes: the source's id, so re-imports update
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Index("ix_note_start_date_end_date", "start_date", "end_date"),
    Index("ix_note_source_source_ref", "source", "source_ref", unique=True),
)

# A workout's own texts (#114): one row per version of its name, public text or private text.
# Rows are only added, never changed; a restore is a new row (``restored_from``). ``kind``:
# seed (taken over from the notes and descriptions already there), edit or restore.
# ``source``: vs, strava, garmin or ai (a seed carries where its text came from).
workout_text = Table(
    "workout_text",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("group_id", String, nullable=False),
    Column("field", String, nullable=False),  # name | public | private
    Column("text", Text, nullable=False),
    Column("old_text", Text),
    Column("source", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("author", String),  # the MCP connection (client:<id>) or the portal
    Column("restored_from", Integer),
    Column("at", UTCDateTime, nullable=False),
    Index("ix_workout_text_group_id_field", "group_id", "field"),
)

# Morning check-in, 1 (bad) to 5 (good) except soreness and stress, where 1 is none/low.
checkin = Table(
    "checkin",
    metadata,
    Column("subject_id", Integer, nullable=False),
    Column("date", Date, nullable=False),
    Column("sleep_quality", Integer),
    Column("soreness", Integer),
    Column("mood", Integer),
    Column("stress", Integer),
    Column("motivation", Integer),
    Column("note", Text),
    # The athlete's choice on the night's sleep measurement (#53, #100): true = incomplete
    # (its sleep and readiness no longer count for the day's advice), false = it's right
    # (beats the automatic sleep check), null = no choice.
    Column("sleep_incomplete", Boolean),
    Column("updated_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("subject_id", "date"),
)

# The automatic sleep check of one night (#100): a derived result, recomputed whenever the
# night's inputs (``inputs``, a fingerprint of the raw versions) change. ``state`` is the
# check's own outcome; the athlete's choice is ``checkin.sleep_incomplete``.
sleep_check = Table(
    "sleep_check",
    metadata,
    Column("subject_id", Integer, nullable=False),
    Column("date", Date, nullable=False),
    Column("inputs", String, nullable=False),
    Column("state", String, nullable=False),
    Column("result", JSON, nullable=False),
    Column("checked_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("subject_id", "date"),
)

injury = Table(
    "injury",
    metadata,
    Column("id", String, primary_key=True),  # inj_…
    Column("subject_id", Integer, nullable=False),
    Column("body_part", String, nullable=False),  # see vibesynergy.query.journal.BODY_PARTS
    Column("side", String, nullable=False),  # left | right | both | none
    Column("kind", String, nullable=False),  # niggle | pain | injury | illness
    Column("title", String, nullable=False),
    Column("onset", Date, nullable=False),
    Column("status", String, nullable=False),  # active | improving | resolved
    Column("resolved_on", Date),
    Column("notes", Text, nullable=False),  # diagnosis, physio advice, return-to-run steps
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

# One entry per injury and day: the worst pain of that day.
injury_log = Table(
    "injury_log",
    metadata,
    Column("injury_id", String, ForeignKey("injury.id"), nullable=False),
    Column("date", Date, nullable=False),
    Column("pain", Integer, nullable=False),  # 0-10
    Column("timing", String, nullable=False),  # during | after | morning | rest
    Column("affects_movement", Boolean, nullable=False),
    Column("note", Text),
    Column("updated_at", UTCDateTime, nullable=False),
    # The pattern (#328), all optional: NULL is unknown, never 0. ``pain`` is the maximum.
    Column("pain_rest", Integer),  # 0-10 at rest
    Column("pain_movement", Integer),  # 0-10 during specific movements (see provoking)
    Column("pain_exercise", Integer),  # 0-10 during exercise
    Column("pain_exercise_sport", String),  # the sport of pain_exercise, when one
    Column("pain_after", Integer),  # 0-10 after exercise
    Column("pain_night", Boolean),  # pain at night
    Column("frequency", String),  # intermittent | frequent | continuous
    Column("duration", String),  # seconds | minutes | hours | persistent
    Column("character", JSON),  # list: sharp, dull, burning, radiating, electric
    Column("provoking", JSON),  # list of movements or activities, free text
    Column("course", String),  # better | stable | worse
    # #461 (migration 0105): where the entry came from. NULL on an entry of the old form.
    Column("source_text", Text),  # the athlete's own words, when it was written from them
    Column("author", String),  # user | coach
    Column("advice", Text),  # what it means for training, one line
    PrimaryKeyConstraint("injury_id", "date"),
)

# Lab results the athlete types in (#219): one value of one test on one day, with the lab's
# own reference range. Health data: never published or pushed, not reachable over SQL, and
# only readable over MCP with the lab.read right. A deleted row keeps ``removed_at``.
lab_result = Table(
    "lab_result",
    metadata,
    Column("id", String, primary_key=True),  # lab_…
    Column("subject_id", Integer, nullable=False),
    Column("date", Date, nullable=False),
    Column("test_key", String, nullable=False),  # query.lab_results.TESTS, or custom
    Column("custom_name", String),  # the name of a test outside the list
    Column("value", Float, nullable=False),
    Column("unit", String, nullable=False),
    Column("ref_low", Float),
    Column("ref_high", Float),
    Column("note", Text),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("removed_at", UTCDateTime),
    Index(None, "test_key", "date"),
)

# Every change to a lab result, oldest first, for the change log and undo (#219).
lab_result_change = Table(
    "lab_result_change",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("result_id", String, ForeignKey("lab_result.id"), nullable=False, index=True),
    Column("action", String, nullable=False),  # add | change | delete | undo
    Column("before", JSON),  # NULL on add
    Column("after", JSON),  # NULL when the result is gone afterwards
    Column("author", String, nullable=False),
    Column("at", UTCDateTime, nullable=False),
)

# Limits (#332): a lasting condition the athlete trains around (no jumping, no overhead
# pressing), next to the complaints that start, are followed and end. ``text`` is the
# athlete's own words and the source; ``reading`` is what VibeSynergy understood from it
# (sports paused, exercises left out or taken care with, until when), a cache that the
# parser, the AI coach or a new wording replaces. Never deleted: ending one keeps it.
athlete_limit = Table(
    "athlete_limit",
    metadata,
    Column("id", String, primary_key=True),  # lim_…
    Column("subject_id", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("reading", JSON, nullable=False),
    Column("read_by", String, nullable=False),  # parser | ai
    Column("status", String, nullable=False),  # active | ended
    Column("started_on", Date, nullable=False),
    Column("ended_on", Date),
    Column("end_reason", Text),
    Column("injury_id", String),  # the complaint it came from, when one
    Column("origin", String),  # where it was moved from: memory:<item id>
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

# Every change to a limit, oldest first: its text and reading before and after, who made it
# (portal, client:<id>, cli, coach-runner), when, and the plan revision it caused.
athlete_limit_change = Table(
    "athlete_limit_change",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("limit_id", String, ForeignKey("athlete_limit.id"), nullable=False),
    Column("action", String, nullable=False),  # add | change | reading | end | from_memory
    Column("old_text", Text),
    Column("new_text", Text),
    Column("old_reading", JSON),
    Column("new_reading", JSON),
    Column("author", String, nullable=False),
    Column("at", UTCDateTime, nullable=False),
    Column("revision", Integer),  # the plan revision it caused, when one
    Column("reason", Text),
    Index("ix_athlete_limit_change_limit_id_at", "limit_id", "at"),
)

# History fills (the "filler"): one row per run. An API run fetches month by month through the
# job queue, oldest first; an archive run imports an account export (Garmin, Strava) in a
# thread. Progress lives here, so a restart continues where it stopped.
history_fill = Table(
    "history_fill",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("source", String, nullable=False),
    Column("method", String, nullable=False),  # api | archive
    # running | waiting (API limit) | paused | done | stuck | cancelled | failed
    Column("status", String, nullable=False),
    Column("start", Date),  # api: the period to fill
    Column("end", Date),
    Column("next_month", Date),  # api: the first day of the next month to fetch
    Column("datasets", JSON),  # api: null = every history dataset of the source
    Column("partial", JSON, nullable=False),  # months where some datasets failed ("YYYY-MM")
    Column("retry", JSON, nullable=False),  # months being fetched again
    Column("retried", Boolean, nullable=False),
    Column("failures", Integer, nullable=False),  # failed attempts in a row
    Column("wait_until", UTCDateTime),
    Column("last_error", Text),
    Column("file", String),  # archive: the zip
    Column("done", Integer, nullable=False),  # months (api) or files (archive) done
    Column("total", Integer),
    Column("message", Text),
    Column("busy_s", Float, nullable=False),  # time spent working, for the ETA
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("finished_at", UTCDateTime),
    Column("counts", JSON),  # archive: what it brought in, {"files": n, "photos": n}
)

# Versioned user-authored coaching context and policy, scoped for future athlete profiles.
coach_head = Table(
    "coach_head",
    metadata,
    Column("subject_id", Integer, primary_key=True),
    Column("kind", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("active_version", Integer),
)
coach_revision = Table(
    "coach_revision",
    metadata,
    Column("subject_id", Integer, primary_key=True),
    Column("kind", String, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("schema_version", Integer, nullable=False),
    Column("payload", JSON, nullable=False),
    Column("effective", JSON, nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("actor", String, nullable=False),
    Column("reason", Text, nullable=False),
)
coach_event = Table(
    "coach_event",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("subject_id", Integer, nullable=False),
    Column("kind", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("action", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("actor", String, nullable=False),
    Column("reason", Text, nullable=False),
)

publication_ledger = Table(
    "publication_ledger",
    metadata,
    Column("source", String, primary_key=True),
    Column("source_id", String, primary_key=True),
    Column("assessment_id", String, nullable=False),
    Column("preview_version", String(64), nullable=False),
    Column("owned_block", Text, nullable=False),
    Column("base_description", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("state", String, nullable=False),  # pending | verified | uncertain
    Column("updated_at", UTCDateTime, nullable=False),
)
publication_mirror = Table(
    "publication_mirror",
    metadata,
    Column("group_id", String, primary_key=True),
    Column("strava_id", String, nullable=False),
    Column("garmin_id", String),
    Column("language", String, nullable=False),
    Column("state", String, nullable=False),  # active | expired | removed | conflict
    Column("first_published_at", UTCDateTime, nullable=False),
    Column("watch_until", UTCDateTime, nullable=False),
    Column("next_check_at", UTCDateTime, nullable=False),
    Column("last_checked_at", UTCDateTime),
    Column("last_result", JSON),
    Column("last_error", Text),
    Column("garmin_original", Text),  # Garmin's description before the first mirror write
    Column("garmin_original_title", Text),  # and its title before the first title write
    Column("updated_at", UTCDateTime, nullable=False),
)
# Two-way sync of a published workout's name and public text with Strava and Garmin (#114).
# ``synced``: per platform the last name and public text VibeSynergy wrote there or agreed
# with ({"strava": {"name": ..., "public": ..., "at": ...}, "garmin": {...}}), the third side
# of the three-way compare. ``noticed``: when an outside change was first seen in a synced
# copy ({"strava": {"name": {"hash": ..., "at": ...}}}).
text_sync = Table(
    "text_sync",
    metadata,
    Column("group_id", String, primary_key=True),
    Column("state", String, nullable=False),  # active | stopped | conflict
    Column("strava_id", String),
    Column("garmin_id", String),
    Column("synced", JSON, nullable=False),
    Column("noticed", JSON, nullable=False),
    Column("watch_until", UTCDateTime, nullable=False),
    Column("next_check_at", UTCDateTime),
    Column("seen_at", UTCDateTime, nullable=False),
    Column("last_checked_at", UTCDateTime),
    Column("last_result", JSON),
    Column("last_error", Text),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Index("ix_text_sync_state_next_check_at", "state", "next_check_at"),
)
publication_enrichment = Table(
    "publication_enrichment",
    metadata,
    Column("identity_id", String, primary_key=True),
    Column("plugin_id", String, primary_key=True),
    Column("version", String, nullable=False),
    Column("section", Text, nullable=False),
    Column("provenance", JSON, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)
# Owned Garmin → CalDAV mirrors. Personal events are never rows here. Titles and
# calendar bodies are not stored; fingerprint is a hash of the date and summary.
calendar_mirror = Table(
    "calendar_mirror",
    metadata,
    Column("origin_id", String, nullable=False),
    Column("calendar_url", String, nullable=False),
    Column("ledger_id", String, nullable=False),
    Column("intent_id", String, nullable=False),
    Column("idempotency_key", String, nullable=False),
    Column("account_id", String, nullable=False),
    Column("uid", String, nullable=False),
    Column("href", String, nullable=False),
    Column("etag", String),
    Column("sequence", Integer, nullable=False),
    Column("fingerprint", String),
    Column("pending_write", JSON),
    Column("event_date", Date),
    Column("state", String, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("last_action", String),
    Column("last_error", String),
    Column("updated_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("origin_id", "calendar_url"),
    Index("uq_calendar_mirror_uid", "calendar_url", "uid", unique=True),
)

# Workouts VibeSynergy delivered to Garmin itself (strength and pilates with exercise steps,
# the switched-on endurance sports, multisports), by plan session id since #232 (migration
# 0071; a multisport is ``brick:<id>+<id>``). fingerprint is the workout as built; replaced
# lists the scheduled ids of intervals.icu's empty copies VibeSynergy took off the calendar.
garmin_strength_delivery = Table(
    "garmin_strength_delivery",
    metadata,
    Column("session_id", String, primary_key=True),
    Column("event_date", Date),
    Column("fingerprint", String),
    Column("workout_id", Integer),
    Column("scheduled_id", Integer),
    Column("state", String),
    Column("replaced", JSON),
    Column("last_error", Text),
    Column("updated_at", UTCDateTime, nullable=False),
)

# Indoor rides VibeSynergy sent to Garmin (#477, migration 0106), one row per intervals.icu
# activity. state: ``sent`` (Garmin id read back), ``unverified`` (uploaded, not found again),
# ``skipped`` (Garmin already had it), ``no_file`` (intervals.icu keeps no file), ``failed``,
# ``removed`` (taken off Garmin again). Only rows with a ``garmin_activity_id`` are deleted.
garmin_upload_ledger = Table(
    "garmin_upload_ledger",
    metadata,
    Column("icu_activity_id", String, primary_key=True),
    Column("file_sha256", String(64)),
    Column("garmin_activity_id", Integer),
    Column("state", String, nullable=False),
    Column("error", Text),
    Column("start_utc", UTCDateTime),
    Column("elapsed_s", Float),
    Column("name", String),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

# The same ledger for the targets after Garmin (#559): one row per target and activity.
# ``remote_id`` is the id the target gave the copy (Strava: the activity id, as text),
# ``upload_id`` the target's upload, while it is still processing.
sync_upload_ledger = Table(
    "sync_upload_ledger",
    metadata,
    Column("target", String, primary_key=True),
    Column("activity_key", String, primary_key=True),
    Column("file_sha256", String(64)),
    Column("remote_id", String),
    Column("upload_id", String),
    Column("state", String, nullable=False),
    Column("error", Text),
    Column("start_utc", UTCDateTime),
    Column("elapsed_s", Float),
    Column("name", String),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

coach_decision_log = Table(
    "coach_decision_log",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("subject_id", Integer, nullable=False),
    Column("at", UTCDateTime, nullable=False),
    Column("kind", String, nullable=False),
    Column("author", String, nullable=False),
    Column("entry_type", String, nullable=False, server_default="note"),
    Column("idempotency_key", String),
    Column("for_date", Date),
    Column("valid_until", UTCDateTime),
    Column("plan_version_id", String),
    Column("session_id", String),
    Column("text", Text, nullable=False),
    Column("meta", JSON, nullable=False),
    Index("ix_coach_decision_log_subject_at", "subject_id", "at"),
    Index(
        "uq_coach_decision_log_idempotency_key",
        "idempotency_key",
        unique=True,
        sqlite_where=text("idempotency_key IS NOT NULL"),
    ),
)

# One stored fit of a personal model. ``diff`` is the parameter change against the
# chronologically previous run of the same model_id, computed when the row is written.
# Inserting an older run does not rewrite diffs already stored on later runs.
model_run = Table(
    "model_run",
    metadata,
    Column("id", String, primary_key=True),
    Column("model_id", String, nullable=False),
    Column("started_at", UTCDateTime, nullable=False),
    Column("finished_at", UTCDateTime, nullable=False),
    Column("params", JSON, nullable=False),
    Column("report", Text, nullable=False),
    Column("diff", JSON),
    Column("created_by", String, nullable=False),
    Index("ix_model_run_model_id_started_at", "model_id", "started_at"),
)

# A forecast attached to one coach entry. ``for_date`` is the day the outcome belongs to
# (the entry day plus ``horizon_days``). actual/error/scored_at stay empty until that
# day's daily_unified value exists. error = actual - predicted, filled once.
coach_prediction = Table(
    "coach_prediction",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("entry_id", Integer, ForeignKey("coach_decision_log.id"), nullable=False),
    Column("for_date", Date, nullable=False),
    Column("horizon_days", Integer, nullable=False),
    Column("metric", String, nullable=False),
    Column("predicted", Float, nullable=False),
    Column("ci_low", Float),
    Column("ci_high", Float),
    Column("model_id", String),
    Column("actual", Float),
    Column("error", Float),
    Column("scored_at", UTCDateTime),
    Index("ix_coach_prediction_entry_id", "entry_id"),
    Index("ix_coach_prediction_metric_for_date", "metric", "for_date"),
)

# Coaching knowledge: the current article, rule or source, plus one row per version.
# The full-text index (kb_fts) is derived from these tables and is not part of this metadata.
kb_article = Table(
    "kb_article",
    metadata,
    Column("id", String, primary_key=True),
    Column("slug", String, nullable=False),
    Column("topic", String, nullable=False),
    Column("title", String, nullable=False),
    Column("body_md", Text, nullable=False),
    Column("evidence_grade", String, nullable=False),
    Column("status", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    # #331 step 3: ``product`` (seeded from docs/kb/seeds.toml) or ``private`` (the athlete's
    # own; ``supplements`` names the product article it adds to). ``seed_base``: what the
    # last seed sync wrote, the base of its three-way merge.
    Column("layer", String, nullable=False, server_default="product"),
    Column("supplements", String),
    Column("seed_base", JSON),
    UniqueConstraint("slug", name="uq_kb_article_slug"),
    Index("ix_kb_article_topic", "topic"),
)
kb_article_revision = Table(
    "kb_article_revision",
    metadata,
    Column("article_id", String, ForeignKey("kb_article.id"), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("slug", String, nullable=False),
    Column("topic", String, nullable=False),
    Column("title", String, nullable=False),
    Column("body_md", Text, nullable=False),
    Column("evidence_grade", String, nullable=False),
    Column("status", String, nullable=False),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    # The proposal this version came from (#81); null for a direct write.
    Column("proposal_id", String),
)
kb_rule = Table(
    "kb_rule",
    metadata,
    Column("id", String, primary_key=True),
    Column("article_id", String, ForeignKey("kb_article.id"), nullable=False),
    Column("text", Text, nullable=False),
    Column("grade", String, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Index("ix_kb_rule_article_id", "article_id"),
)
kb_rule_revision = Table(
    "kb_rule_revision",
    metadata,
    Column("rule_id", String, ForeignKey("kb_rule.id"), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("article_id", String, ForeignKey("kb_article.id"), nullable=False),
    Column("text", Text, nullable=False),
    Column("grade", String, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    # The proposal this version came from (#81); null for a direct write.
    Column("proposal_id", String),
)
kb_source = Table(
    "kb_source",
    metadata,
    Column("id", String, primary_key=True),
    Column("article_id", String, ForeignKey("kb_article.id"), nullable=False),
    Column("citation", Text, nullable=False),
    Column("doi", String),
    Column("url", String),
    Column("verified_at", UTCDateTime),
    Column("version", Integer, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Index("ix_kb_source_article_id", "article_id"),
)
kb_source_revision = Table(
    "kb_source_revision",
    metadata,
    Column("source_id", String, ForeignKey("kb_source.id"), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("article_id", String, ForeignKey("kb_article.id"), nullable=False),
    Column("citation", Text, nullable=False),
    Column("doi", String),
    Column("url", String),
    Column("verified_at", UTCDateTime),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    # The proposal this version came from (#81); null for a direct write.
    Column("proposal_id", String),
)
kb_proposal = Table(
    "kb_proposal",
    metadata,
    Column("id", String, primary_key=True),
    Column("kind", String, nullable=False),
    Column("target", String, nullable=False),
    Column("base_version", Integer, nullable=False),
    Column("changes", JSON, nullable=False),
    Column("rationale", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("decided_at", UTCDateTime),
    Column("decided_by", String),
    # The server's check whether this is a pure lint fix (#137): {"applied", "reason",
    # "fixes": [{"field", "check", "found", "fixed"}]}. Null on proposals made before it.
    Column("editorial", JSON),
    # Why the change may apply without approval (#236): {"requested_by_athlete",
    # "request_ref", "basis": {"kind", ...}}. Null when none was given.
    Column("grounds", JSON),
    Index("ix_kb_proposal_status", "status"),
)

# A note on an article (#331): the athlete, or the athlete's coach, steers how an article
# applies to this athlete without changing the article. It supplements; it never overrides a
# method or a safety rule. ``deleted_at`` set means removed (kept for undo).
kb_note = Table(
    "kb_note",
    metadata,
    Column("id", String, primary_key=True),
    Column("article_id", String, ForeignKey("kb_article.id"), nullable=False),
    Column("text", Text, nullable=False),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("deleted_at", UTCDateTime),
    # Set only on a note that migration 0108 made from a private article: what that article
    # was, so a downgrade puts it back exactly.
    Column("origin", JSON),
    Column("version", Integer, nullable=False, server_default="1"),
    # Rule ids (a JSON list) the AI coach says this note departs from; null when none (#331).
    Column("departs_from", JSON),
    Index("ix_kb_note_article_id", "article_id"),
)
# One grounded knowledge-base change applied without approval (#236): asked for by the
# athlete or with a named basis, by a trusted author. The same entry model as a plan
# revision (``change_entry``): the reason and its grounds, a short diff (changed lines
# only), who made it, and ``status`` applied or reverted ("Herstellen" brings
# ``base_version`` back as ``reverted_version``). Comments are in ``change_comment``.
kb_change = Table(
    "kb_change",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("proposal_id", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("target", String, nullable=False),
    Column("title", String, nullable=False),
    Column("article", String),
    Column("created_at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    Column("reason", Text, nullable=False),
    Column("grounds", JSON, nullable=False),
    Column("base_version", Integer, nullable=False),
    Column("version", Integer, nullable=False),
    Column("diff", JSON, nullable=False),
    Column("status", String, nullable=False),
    Column("reverted_at", UTCDateTime),
    Column("reverted_version", Integer),
    Index("ix_kb_change_created_at", "created_at"),
)

# intervals.icu calendar cache. ``id`` is the intervals.icu event id. ``source`` is
# ``plan`` (the event has an external_id) or ``other`` (the athlete's own, or one
# intervals.icu created). ``session_key`` ties a brick's ``:fiets`` and ``:loop`` parts
# together; ``external_id`` keeps the full session key ``<date>:<sport>`` plus any suffix.
icu_event = Table(
    "icu_event",
    metadata,
    Column("id", String, primary_key=True),
    Column("external_id", String),
    Column("session_key", String),
    Column("brick_part", String),
    Column("source", String, nullable=False),
    Column("category", String, nullable=False),
    Column("type", String),
    Column("date", Date, nullable=False, index=True),
    Column("name", String),
    Column("description", Text),
    Column("workout_doc", JSON),
    Column("tags", JSON, nullable=False),
    Column("for_week", Boolean, nullable=False),
    Column("targets", JSON, nullable=False),
    Column("updated", UTCDateTime),
    Column("raw", JSON, nullable=False),
    Column("fetched_at", UTCDateTime, nullable=False),
    *_provenance(),
    Index("ix_icu_event_external_id", "external_id"),
    Index("ix_icu_event_session_key", "session_key"),
)

# RPE (1-10) and Feel (1 Strong … 5 Weak) entered in VibeSynergy for an activity that has no
# value on Garmin or intervals.icu. Keyed by a member ``source:source_id`` so it survives a
# rebuild of activity_unified. icu_* is the copy to intervals.icu: icu_error is "pending",
# "not_found" (not there yet), "conflict:<fields>" (a different value there, kept) or an
# error; icu_sent holds the intervals.icu fields VibeSynergy last wrote.
activity_effort = Table(
    "activity_effort",
    metadata,
    Column("source_ref", String, primary_key=True),
    Column("subject_id", Integer, nullable=False),
    Column("rpe", Integer),
    Column("feel", Integer),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("icu_activity_id", String),
    Column("icu_pushed_at", UTCDateTime),
    Column("icu_error", Text),
    Column("icu_sent", JSON),
)

# A strength baseline per exercise (#448): a working weight the athlete gave (``baseline``)
# or the result of the initial test (``test``), with its reps, reps in reserve and the day it
# was lifted. The newest row of an exercise counts as its history (``strength_load``); older
# rows stay as the record. ``exercise`` is the exercise library's id; ``weight_kg`` null is
# bodyweight. ``author``: portal, client:<id>, cli.
strength_baseline = Table(
    "strength_baseline",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("exercise", String, nullable=False),
    Column("weight_kg", Float),
    Column("reps", Integer, nullable=False),
    Column("rir", Float, nullable=False),
    Column("basis", String, nullable=False),  # baseline | test
    Column("lifted_on", Date, nullable=False),
    Column("note", Text),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Index("ix_strength_baseline_exercise", "exercise", "lifted_on"),
)

# One row per check-in date pushed to intervals.icu wellness. A newer check-in, or a
# last_error, is retried on the next intervals.icu sync. sent is only the check-in fields.
icu_checkin_push = Table(
    "icu_checkin_push",
    metadata,
    Column("date", Date, primary_key=True),
    Column("checkin_updated_at", UTCDateTime, nullable=False),
    Column("pushed_at", UTCDateTime),
    Column("last_error", Text),
    Column("sent", JSON),
)

# Agent events: small versioned notices for outside coach agents, e.g. activity.ready.
# agent_event_watch debounces new activities until their Garmin and Strava copies merged;
# refs are every member ``source:id`` seen, so a later merge never emits the activity twice.
agent_event_watch = Table(
    "agent_event_watch",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("group_id", String, nullable=False),
    Column("refs", JSON, nullable=False),
    Column("first_seen_at", UTCDateTime, nullable=False),
    Column("due_at", UTCDateTime, nullable=False),
    Column("event_id", String),
    Index("ix_coach_event_watch_first_seen_at", "first_seen_at"),
)

# One emitted event; data holds ids and non-sensitive facts only (docs/EVENTS.md).
agent_event = Table(
    "agent_event",
    metadata,
    Column("id", String, primary_key=True),
    Column("type", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("occurred_at", UTCDateTime, nullable=False),
    Column("data", JSON, nullable=False),
    Index("ix_coach_event_occurred_at", "occurred_at"),
)

# The outbox of the outgoing coach links: one row per event and webhook subscription. The
# links were removed in #182; the rows stay as their history and nothing writes new ones.
# state: pending, retry, sending, sent, failed, gave_up, skipped, expired, unknown.
agent_event_delivery = Table(
    "agent_event_delivery",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("event_id", String, nullable=False),
    Column("subscription_id", String, nullable=False),
    Column("state", String, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("next_at", UTCDateTime, nullable=False),
    Column("attempted_at", UTCDateTime),
    Column("sent_at", UTCDateTime),
    Column("http_status", Integer),
    Column("error", Text),
    Column("link", String),
    UniqueConstraint(
        "event_id", "subscription_id", name="uq_coach_event_delivery_event_id_subscription_id"
    ),
    Index("ix_coach_event_delivery_state_next_at", "state", "next_at"),
)

# API coach runner (docs/COACH_RUNNER.md): one row per job run. (job, run_key) is unique, so
# a scheduled job runs once per day and an insight once per event; attempts allows one retry.
# Usage and cost are written after every model turn, so a crash still counts its spend.
coach_run = Table(
    "coach_run",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("job", String, nullable=False),
    Column("run_key", String, nullable=False),
    Column("for_date", Date, nullable=False),
    Column("trigger", String, nullable=False),
    Column("status", String, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("model", String, nullable=False),
    Column("started_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("finished_at", UTCDateTime),
    Column("turns", Integer, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cache_write_tokens", Integer, nullable=False),
    Column("cache_read_tokens", Integer, nullable=False),
    Column("cost_usd", Float, nullable=False),
    Column("stop_reason", String),
    Column("error", Text),
    Column("entry_id", Integer),
    Column("mailed_at", UTCDateTime),
    Column("mail_error", Text),
    # Context blocks preloaded and output-contract issues, for the run log.
    Column("harness", JSON),
    UniqueConstraint("job", "run_key", name="uq_coach_run_job_run_key"),
    Index("ix_coach_run_started_at", "started_at"),
)

# The athlete's replies to a coach entry (Coach page). The next run reads the unread ones
# and marks them read with its run id.
coach_reply = Table(
    "coach_reply",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("entry_id", Integer, nullable=False),
    Column("at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("read_at", UTCDateTime),
    Column("read_run_id", Integer),
    Index("ix_coach_reply_entry_id", "entry_id"),
    Index("ix_coach_reply_read_at", "read_at"),
)

# The training plan as VibeSynergy's own model (docs/design/plan-model.md): the only plan the
# readers use (#111). intervals.icu gets a one-way copy; ``status`` is ``leading`` (a
# ``shadow`` plan, once filled from intervals.icu, was moved to ``leading`` by 0053). Every
# write is a plan_version; rows keep the version that last changed them.
plan = Table(
    "plan",
    metadata,
    Column("id", String, primary_key=True),
    Column("subject_id", Integer, nullable=False),
    Column("name", String, nullable=False),
    Column("method", String),
    Column("start", Date),
    Column("end", Date),
    Column("status", String, nullable=False),
    Column("current_version", Integer, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

plan_version = Table(
    "plan_version",
    metadata,
    Column("plan_id", String, nullable=False),
    Column("n", Integer, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    Column("reason", Text, nullable=False),
    Column("summary", JSON, nullable=False),
    PrimaryKeyConstraint("plan_id", "n"),
)

plan_week = Table(
    "plan_week",
    metadata,
    Column("plan_id", String, nullable=False),
    Column("n", Integer, nullable=False),
    Column("monday", Date, nullable=False),
    Column("phase", String),
    Column("kind", String),
    Column("hours_label", String),
    Column("note", Text),
    Column("version", Integer, nullable=False),
    # Planned hours per sport ({"run": 3.5, "ride": 4.0}), the season layer (#229).
    Column("hours", JSON),
    PrimaryKeyConstraint("plan_id", "n"),
)

plan_target = Table(
    "plan_target",
    metadata,
    Column("plan_id", String, nullable=False),
    Column("week", Integer, nullable=False),
    Column("sport", String, nullable=False),
    Column("time_s", Float),
    Column("distance_m", Float),
    Column("load", Float),
    Column("version", Integer, nullable=False),
    PrimaryKeyConstraint("plan_id", "week", "sport"),
)

plan_session = Table(
    "plan_session",
    metadata,
    Column("id", String, primary_key=True),
    Column("plan_id", String, nullable=False),
    Column("date", Date, nullable=False),
    Column("slot", String),
    Column("sport", String),
    Column("name", String),
    Column("duration_s", Float),
    Column("distance_m", Float),
    Column("workout", JSON, nullable=False),
    Column("description", Text),
    Column("status", String, nullable=False),
    Column("version", Integer, nullable=False),
    Index("ix_plan_session_plan_date", "plan_id", "date"),
)

# Start points and routes for planned workouts (#315). They hold places: not reachable over SQL,
# never published or pushed; a tool for an AI names a start point and never gives its place.
# What nothing can bring back is deleted (``query/routes.py``).
route_start = Table(
    "route_start",
    metadata,
    Column("id", String, primary_key=True),  # start_…
    Column("subject_id", Integer, nullable=False),
    Column("name", String, nullable=False),
    Column("latitude", Float, nullable=False),
    Column("longitude", Float, nullable=False),
    Column("is_default", Boolean, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("removed_at", UTCDateTime),
)

route = Table(
    "route",
    metadata,
    Column("id", String, primary_key=True),  # route_…
    Column("subject_id", Integer, nullable=False),
    Column("session_id", String, nullable=False),
    Column("start_name", String, nullable=False),  # as it was called when the route was made
    Column("engine", String, nullable=False),
    Column("gpx", Text, nullable=False),
    Column("distance_m", Integer, nullable=False),
    Column("ascent_m", Integer, nullable=False),
    Column("surface_m", JSON, nullable=False),  # OSM surface value to metres
    Column("signals_at_m", JSON, nullable=False),  # metres from the start, a list
    Column("repeated_share", Float, nullable=False),
    Column("params", JSON, nullable=False),  # what was asked: length, shape, direction, profile
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
)

# Which route a session has now and had before the last change (undo swaps them); null: none.
session_route = Table(
    "session_route",
    metadata,
    # plan_session.id, no foreign key: a plan import replaces sessions.
    Column("session_id", String, primary_key=True),
    Column("subject_id", Integer, nullable=False),
    Column("route_id", String, ForeignKey("route.id")),
    Column("before_id", String, ForeignKey("route.id")),
    Column("orphan_since", UTCDateTime),  # when the session was first seen gone from the plan
)

# A route the athlete made without a planned session (#1000): its name and sport. ``route`` and
# ``session_route`` hold the route itself, with this id as ``session_id``. No places.
own_route = Table(
    "own_route",
    metadata,
    Column("id", String, primary_key=True),  # own_…
    Column("subject_id", Integer, nullable=False),
    Column("name", String, nullable=False),
    Column("sport", String, nullable=False),  # Run | Ride
    Column("created_at", UTCDateTime, nullable=False),
    Column("removed_at", UTCDateTime),
)

# The courses VibeSynergy put on Garmin (#988), so that it never touches another one. No places.
garmin_course = Table(
    "garmin_course",
    metadata,
    Column("course_id", String, primary_key=True),  # Garmin's
    Column("subject_id", Integer, nullable=False),
    Column("session_id", String, nullable=False, index=True),  # plan_session.id, no foreign key
    # route.id, no foreign key: old routes are deleted; or ``NOT_PRIVATE`` or ``AWAY``
    # of ``query.garmin_course``
    Column("route_id", String, nullable=False),
    Column("name", String, nullable=False),
    Column("queued_at", UTCDateTime),  # when Garmin was asked to send it to the watch
    Column("created_at", UTCDateTime, nullable=False),
)

# One plan revision (#229): every week, target and session change of one rewrite of the
# season, in one plan version (``version``), with each item's state before and after
# (``changes``), the cause and a reason. A revision applies at once (the athlete's decision
# of 01-12-2026); ``flags`` says what the entry must state (a large change beyond the
# horizon, no clear cause, a chosen setting that did not fit). ``status`` is applied or
# reverted (``reverted_version``, ``reverted_at``): one undo reverts the whole revision.
plan_revision = Table(
    "plan_revision",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("plan_id", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    Column("reason", Text, nullable=False),
    Column("cause", JSON, nullable=False),
    Column("status", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("changes", JSON, nullable=False),
    Column("flags", JSON, nullable=False),
    Column("reverted_at", UTCDateTime),
    Column("reverted_version", Integer),
    # The AI coach's fine-tuning after the builder applied it (#229 phase 3), a list.
    Column("tuning", JSON),
    Index("ix_plan_revision_plan_id", "plan_id", "id"),
)

# The athlete's comments on an applied change ("Commentaar geven", #229, #236): one table
# for every entry of the shared change model (``change_entry``): ``subject`` is
# ``plan_revision`` or ``kb_change`` and ``subject_id`` its id. The AI coach reads them.
change_comment = Table(
    "change_comment",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("subject", String, nullable=False, server_default="plan_revision"),
    Column("subject_id", Integer, nullable=False),
    Column("at", UTCDateTime, nullable=False),
    Column("author", String, nullable=False),
    Column("text", Text, nullable=False),
    # Read by an AI coach's run (#229 phase 3), and the AI coach's answer.
    Column("read_at", UTCDateTime),
    Column("read_run_id", Integer),
    Column("answer", Text),
    Column("answered_at", UTCDateTime),
    Index("ix_change_comment_subject", "subject", "subject_id"),
)

# Drafts of the athlete's own plan changes (#245, "Opslaan als concept"): a builder-settings
# or race/event edit that changes nothing until it is carried out. One per ``subject``
# (``settings``, ``race:<id>``, ``race:new:<token>``); ``edit`` is the edit as the preview
# takes it. Nothing else reads it (not the replan fingerprint, the plan or the mirrors).
plan_draft = Table(
    "plan_draft",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("subject", String, nullable=False, unique=True),
    Column("edit", JSON, nullable=False),
    Column("title", String, nullable=False),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

# Concept plans (#382): a staged plan for a date range that an AI session writes, checks
# and submits. ``items`` holds the weeks, targets and sessions it would change, in the shape
# ``plan_revision.apply`` takes; ``base`` says whether the range starts from the stored plan
# (``stored``) or empty (``empty``: stored sessions, week fields and targets of the range it
# does not write are cleared on submit, see ``plan_concepts._inputs``). Nothing reads it
# for the plan, the calendar or a device: it changes nothing until it is submitted as one
# plan revision (``revision_id``). ``status``: open, submitted or discarded.
plan_concept = Table(
    "plan_concept",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("plan_id", String, nullable=False),
    Column("start", Date, nullable=False),
    Column("end", Date, nullable=False),
    Column("status", String, nullable=False),
    Column("base", String, nullable=False),
    Column("title", String, nullable=False),
    Column("request", Text),
    # The athlete's own message the request rests on (``comment:<id>``, ``reply:<id>``,
    # ``chat:<id>``); the plan version when the concept was opened (null: no plan yet, the
    # submit makes the first one) and the session ids, Mondays and targets of the range then.
    Column("request_ref", String),
    Column("plan_version", Integer),
    Column("snapshot", JSON),
    Column("choices", JSON),
    Column("items", JSON, nullable=False),
    Column("author", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("submitted_at", UTCDateTime),
    Column("revision_id", Integer),
    Column("result", JSON),
    Index("ix_plan_concept_status", "status"),
)

# Where a session lives outside VibeSynergy (intervals.icu event, Garmin workout) and its sync
# state: the idempotency record for the mirror and Garmin delivery.
plan_link = Table(
    "plan_link",
    metadata,
    Column("session_id", String, nullable=False),
    Column("target", String, nullable=False),
    Column("remote_id", String),
    Column("remote_version", String),
    Column("fingerprint", String),
    Column("synced_at", UTCDateTime),
    Column("last_error", Text),
    PrimaryKeyConstraint("session_id", "target"),
)

# Calendar items (#424 phase d1, migration 0104; the table was ``race`` until then): the races
# VibeSynergy owns (#91, #111), the only source of races and their A/B/C priority for the
# advice, the reports and the AI coach, and since #91 (migration 0060) every other event
# that matters to the plan: ``kind`` is ``race`` or the kind of event
# (``race_events.EVENT_KINDS``), ``end_date`` the last day of one that lasts longer. Garmin
# and intervals.icu events are not read as races; ``links`` names their copies there
# ({"garmin": source_id, "intervals": event id}). ``origin`` is who made the item: ``own``
# (the athlete), ``coach`` (the AI coach), ``runsynergy`` (the RunSynergy sync) or ``plan``
# (the plan, such as a fixed moment). A deleted item keeps its row (``deleted_at``), so a
# delete can be undone.
calendar_item = Table(
    "calendar_item",
    metadata,
    Column("id", String, primary_key=True),
    Column("subject_id", Integer, nullable=False),
    Column("name", String, nullable=False),
    Column("date", Date, nullable=False, index=True),
    Column("kind", String, nullable=False, server_default="race"),
    Column("end_date", Date),
    Column("sport", String),
    Column("distance_m", Float),
    Column("priority", String),
    Column("start_time", String),
    Column("location", String),
    Column("url", String),
    Column("goal_time", String),
    Column("notes", Text),
    Column("links", JSON, nullable=False),
    Column("origin", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("deleted_at", UTCDateTime),
    # A repeating event (#424, migration 0098, ``race_series``): ``repeat`` is its rule
    # (RFC 5545 shaped), its dates are worked out when read. A date changed on its own is a
    # row with ``series_id`` and ``occurrence`` (the date it replaces). ``duration_min``: how
    # long it takes; ``session``: the workout that goes with it (sport and minutes until it
    # is filled in).
    Column("repeat", JSON),
    Column("series_id", String, index=True),
    Column("occurrence", Date),
    Column("duration_min", Integer),
    Column("session", JSON),
    # The sport addendum (#424, migration 0102): a multisport race's ``format`` and its
    # ``legs`` (a brick's legs on an event), each ``{"sport", "distance_m", "goal_time"}``;
    # ``elevation_m`` the climb of a trail or ride race; ``water`` of a swim race (pool or
    # open_water).
    Column("format", String),
    Column("legs", JSON),
    Column("elevation_m", Float),
    Column("water", String),
    # The athlete's own load estimate (#451, migration 0103): easy, moderate or hard.
    Column("load", String),
    # The item's workout (#424 phase d1, migration 0104): the planned session
    # (``plan_session.id``) that is its content, or None. No foreign key: a plan import
    # replaces its sessions, and a link to one that is gone reads as no workout. A date of a
    # repeating item that has no row of its own keeps its link on the series row, in
    # ``links["workouts"]`` by date (``race_series.occurrence`` reads it into this field).
    Column("workout_id", String, index=True),
)

# Own settings per gear item, keyed by the gear ref ("strava:g123"): status
# (active, spare, retired), the lifetime limit in km and a note. Totals stay the source's.
gear_setting = Table(
    "gear_setting",
    metadata,
    Column("ref", String, primary_key=True),
    Column("status", String),
    Column("life_km", Float),
    Column("note", Text),
    Column("updated_at", UTCDateTime, nullable=False),
)

# Maintenance per gear item: what (chain, tyres, service…), every N km and/or days,
# and when and at how many km it was last done. "Due" is derived when gear is read.
# ``counted_at``: the ``updated_at`` for which ``last_km`` is settled for totals that count a
# session recorded twice once. Another moment or empty: an older version wrote it, until
# ``query.gear_sessions.correct``, which keeps the old value in ``last_km_before``
# (#1227); that equal to ``last_km``: put back by hand, and left so.
gear_service = Table(
    "gear_service",
    metadata,
    Column("id", String, primary_key=True),
    Column("ref", String, nullable=False, index=True),
    Column("what", String, nullable=False),
    Column("every_km", Float),
    Column("every_days", Integer),
    Column("last_done", Date),
    Column("last_km", Float),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("last_km_before", Float),
    Column("counted_at", UTCDateTime),
)

# Gear per activity, set by the athlete, keyed by each source copy ("strava:123") so
# it survives regrouping. ref NULL: no gear. It counts in the gear totals at once.
activity_gear = Table(
    "activity_gear",
    metadata,
    Column("source_ref", String, primary_key=True),
    Column("ref", String),
    Column("updated_at", UTCDateTime, nullable=False),
)

# Devices that get alerts as push notifications: one row per browser subscription.
push_subscription = Table(
    "push_subscription",
    metadata,
    Column("endpoint", String, primary_key=True),
    Column("p256dh", String, nullable=False),
    Column("auth", String, nullable=False),
    Column("agent", String),
    Column("created_at", UTCDateTime, nullable=False),
    Column("last_ok", UTCDateTime),
    Column("failures", Integer, nullable=False),
)

# Default gear per sport: activities of that sport from ``since`` on that have no gear
# from any source count on it.
gear_default = Table(
    "gear_default",
    metadata,
    Column("sport", String, primary_key=True),
    Column("ref", String, nullable=False),
    Column("since", Date, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

# Gear of your own in VibeSynergy (#114, phase 5), next to the bikes and shoes from Strava:
# swim gear (pull buoy, paddles, fins), a wetsuit, a trainer. ref "vs:<id>"; kind swim,
# bike, shoes or other.
gear_item = Table(
    "gear_item",
    metadata,
    Column("ref", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

# The one-time mapping of a VibeSynergy gear item to Garmin's gear (#114): a Strava item is
# its own Strava slot. garmin_uuid NULL: you said it is not on Garmin.
gear_map = Table(
    "gear_map",
    metadata,
    Column("ref", String, primary_key=True),
    Column("garmin_uuid", String),
    Column("updated_at", UTCDateTime, nullable=False),
)

# The extra items of a workout (swim gear and other gear without a km total), per source
# copy like ``activity_gear`` so they survive regrouping.
activity_gear_extra = Table(
    "activity_gear_extra",
    metadata,
    Column("source_ref", String, nullable=False),
    Column("ref", String, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("source_ref", "ref"),
)

# Every change of a workout's gear (#114): refs before and after, where it came from (vs,
# strava, garmin) and kind (edit, taken = an outside change taken in, overwritten = lost to
# a later change). Only ever added; found by any member key, like ``workout_text``.
gear_change = Table(
    "gear_change",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("group_id", String, nullable=False, index=True),
    Column("refs", JSON, nullable=False),
    Column("old_refs", JSON),
    Column("source", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("author", String),
    Column("at", UTCDateTime, nullable=False),
)

# Photos of a workout (#114, phase 6, ``query/workout_media.py``). The original and the two
# sizes the portal shows (re-encoded without the camera's location data) are blobs; a row is
# never deleted: removing it in VibeSynergy sets ``removed_at``. Found by any member key, like
# ``workout_text``. ``phash``: a 64-bit difference hash, to find the same photo from another
# place. ``source``: vs (added in the portal), strava or garmin.
media_item = Table(
    "media_item",
    metadata,
    Column("id", String, primary_key=True),
    Column("group_id", String, nullable=False, index=True),
    Column("sha256", String, nullable=False),
    Column("content_type", String, nullable=False),
    Column("size", Integer, nullable=False),
    Column("width", Integer, nullable=False),
    Column("height", Integer, nullable=False),
    Column("phash", String, nullable=False),
    Column("display_sha256", String, nullable=False),
    Column("thumb_sha256", String, nullable=False),
    Column("caption", String),
    Column("taken_at", UTCDateTime),
    Column("source", String, nullable=False),
    Column("author", String),
    Column("added_at", UTCDateTime, nullable=False),
    Column("removed_at", UTCDateTime),
    # A video (#114): its length, and the copy a browser plays (poster: display and thumb).
    Column("kind", String, nullable=False, server_default="photo"),
    Column("duration_s", Float),
    Column("stream_sha256", String),
    # Who sees it (#624): private (you, and an MCP agent with the media.read right), share
    # (also share links) or public_candidate (also share links; may later be offered for
    # publishing). ``public_id``: the stable opaque ``med_`` alias that share links and MCP
    # show; the row's own ``id`` keeps working.
    Column("visibility", String, nullable=False, server_default="private"),
    Column("public_id", String),
    Index("ux_media_item_public_id", "public_id", unique=True),
)

# A photo taken in from Strava or Garmin, by the platform's photo id: fetched once, and never
# back after you removed it in VibeSynergy.
media_origin = Table(
    "media_origin",
    metadata,
    Column("source", String, nullable=False),
    Column("photo_id", String, nullable=False),
    Column("source_id", String, nullable=False),  # the platform's activity id
    Column("media_id", String, nullable=False, index=True),
    Column("at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("source", "photo_id"),
)

# Every change of a workout's photos: added, merged (the same photo also came from another
# place), removed or restored. Only ever added.
media_change = Table(
    "media_change",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("group_id", String, nullable=False, index=True),
    Column("media_id", String, nullable=False),
    Column("action", String, nullable=False),
    Column("source", String, nullable=False),
    Column("author", String),
    Column("at", UTCDateTime, nullable=False),
    # A caption or visibility change: ``{"caption": {"from": .., "to": ..}, ...}`` (undo).
    Column("detail", JSON),
)

# An upload in progress (#624; used by the upload transfer, media PR 3): declared up front
# (size and SHA-256), filled by offset, finished when both match. ``token_hash``: SHA-256 of
# the one-time address, which is never stored. ``state``: open, complete, cancelled, expired.
media_transfer = Table(
    "media_transfer",
    metadata,
    Column("id", String, primary_key=True),
    Column("token_hash", String, nullable=False),
    Column("group_id", String, nullable=False),
    Column("media_id", String),  # set when finished
    Column("extension", String),
    Column("content_type", String),
    Column("size", Integer, nullable=False),
    Column("sha256", String, nullable=False),
    Column("offset", Integer, nullable=False, server_default="0"),
    Column("caption", String),
    Column("visibility", String, nullable=False, server_default="private"),
    Column("strip_location", Boolean, nullable=False, server_default=text("1")),
    Column("client", String),
    Column("state", String, nullable=False, server_default="open"),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("expires_at", UTCDateTime, nullable=False),
    Index("ux_media_transfer_token_hash", "token_hash", unique=True),
    Index("ix_media_transfer_group_id", "group_id"),
)

# Which Strava and Garmin copies were looked at for photos, with the stored version of the
# activity (``raw_id``): an unchanged copy is not read again (``query/media_pull.py``).
media_check = Table(
    "media_check",
    metadata,
    Column("source", String, nullable=False),
    Column("source_id", String, nullable=False),
    Column("raw_id", String),
    Column("photos", Integer, nullable=False),
    Column("checked_at", UTCDateTime, nullable=False),
    Column("next_at", UTCDateTime),
    Column("error", String),
    PrimaryKeyConstraint("source", "source_id"),
)

# Portal login (query/auth.py): one account per installation. Secrets never in plain text:
# the password as an scrypt hash, tokens and session ids as SHA-256 hashes, the TOTP secret
# in the encrypted secret store.
auth_account = Table(
    "auth_account",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String, nullable=False, unique=True),
    Column("password_hash", String),  # None until the first login sets it
    Column("password_set_at", UTCDateTime),
    Column("mfa_totp", Boolean, nullable=False, server_default=text("0")),  # authenticator app on
    Column("mfa_mail", Boolean, nullable=False, server_default=text("0")),  # code by mail on
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

auth_session = Table(
    "auth_session",
    metadata,
    Column("id", String, primary_key=True),  # sha256 of the cookie value
    Column("account_id", Integer, ForeignKey("auth_account.id"), nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("last_seen", UTCDateTime, nullable=False),
    Column("expires_at", UTCDateTime, nullable=False),
    Column("mfa_ok", Boolean, nullable=False),  # False: waiting for the second factor
    Column("client", String, nullable=False),
    Column("agent", String, nullable=False),
    # Only for a session that came through your own sign-in service (#1139): the key of its
    # renewal token in the secret store, the session's id at the service, and until when the
    # service's last answer counts.
    Column("openid_grant", String),
    Column("openid_sid", String),
    Column("openid_asking", UTCDateTime),  # a renewal is on its way until then at most
    Column("openid_asker", String),  # and whose it is: only that one gives it back
    Column("openid_until", UTCDateTime),
)

auth_token = Table(
    "auth_token",
    metadata,
    Column("hash", String, primary_key=True),  # sha256 of the link token or mailed code
    Column("account_id", Integer, ForeignKey("auth_account.id"), nullable=False),
    Column("purpose", String, nullable=False),  # login | reset | setup | mfa_mail
    Column("created_at", UTCDateTime, nullable=False),
    Column("expires_at", UTCDateTime, nullable=False),
    Column("used_at", UTCDateTime),
)

auth_attempt = Table(
    "auth_attempt",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("key", String, nullable=False),  # email:<address> or client:<address>
    Column("at", UTCDateTime, nullable=False),
    Column("ok", Boolean, nullable=False),
    Index("ix_auth_attempt_key_at", "key", "at"),
)

# Passkeys (WebAuthn, #405): the public half only; the private key never leaves the device.
# A passkey belongs to one relying-party id (the host name it was made on).
auth_passkey = Table(
    "auth_passkey",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("account_id", Integer, ForeignKey("auth_account.id"), nullable=False),
    Column("credential_id", String, nullable=False, unique=True),  # base64url
    Column("credential", String, nullable=False),  # base64url attested credential data
    Column("user_handle", String, nullable=False),  # base64url, the same for every passkey
    Column("rp_id", String, nullable=False),
    Column("name", String, nullable=False),
    Column("sign_count", Integer, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("last_used_at", UTCDateTime),
)

# One passkey ceremony in progress: random, single use, short-lived, bound to the browser by
# a cookie (the id is the SHA-256 of its value) and, to add a passkey, to the session.
auth_passkey_challenge = Table(
    "auth_passkey_challenge",
    metadata,
    Column("id", String, primary_key=True),
    Column("purpose", String, nullable=False),  # signin | register
    Column("challenge", String, nullable=False),  # base64url
    Column("origin", String, nullable=False),
    Column("rp_id", String, nullable=False),
    Column("session_id", String),  # register: the session that asked
    Column("user_handle", String),  # register: the WebAuthn user id it offered (base64url)
    Column("created_at", UTCDateTime, nullable=False),
    Column("expires_at", UTCDateTime, nullable=False),
)

# Log in with your own sign-in service (#1139). Issuer, client and subject together say who it
# is at the service; the name is only shown.
auth_openid = Table(
    "auth_openid",
    metadata,
    Column("account_id", Integer, ForeignKey("auth_account.id"), primary_key=True),
    Column("issuer", String, nullable=False),
    Column("client_id", String, nullable=False),
    Column("subject", String, nullable=False),
    Column("name", String, nullable=False),
    Column("connected_at", UTCDateTime, nullable=False),
    Column("turn", Integer, nullable=False),  # its place in the order of auth_openid_ended
    UniqueConstraint("issuer", "client_id", "subject", name="uq_auth_openid_subject"),
)

# A sign-in on its way to the service and back: random, single use, short-lived, bound to the
# browser by a cookie (the id is the SHA-256 of its value) and, to connect, to the session.
auth_openid_request = Table(
    "auth_openid_request",
    metadata,
    Column("id", String, primary_key=True),
    Column("purpose", String, nullable=False),  # signin | connect | confirm
    Column("issuer", String, nullable=False),
    Column("client_id", String, nullable=False),
    Column("state", String, nullable=False),
    Column("nonce", String, nullable=False),
    Column("verifier", String, nullable=False),
    Column("next", String, nullable=False),  # signin: the page to open afterwards
    Column("session_id", String),  # connect, confirm: the session that asked
    Column("subject", String),  # confirm: who the service said it is
    Column("name", String),
    Column("turn", Integer, nullable=False),  # how far auth_openid_ended was at the start
    Column("created_at", UTCDateTime, nullable=False),
    Column("expires_at", UTCDateTime, nullable=False),
)

# A sign-in the service ended (openid_sign_in), kept for a day: a sign-in that was on its way at
# that moment must not become a session after all. The id is a hash; ``turn`` says the order,
# counted in the row with the id "turn", so that a clock that is set back changes nothing.
auth_openid_ended = Table(
    "auth_openid_ended",
    metadata,
    Column("id", String, primary_key=True),
    Column("turn", Integer, nullable=False),
    Column("expires_at", UTCDateTime, nullable=False),
)

# The last version whose "What changed" an account saw (#140, vibesynergy.releases): the card
# after a release shows once. account_id 0 on an install without a portal account.
release_seen = Table(
    "release_seen",
    metadata,
    Column("account_id", Integer, primary_key=True, autoincrement=False),
    Column("version", String, nullable=False),
    Column("seen_at", UTCDateTime, nullable=False),
)

# VibeSynergy's own training load per activity (query.own_load), computed once from the
# heart-rate stream, power or pace. ``inputs`` fingerprints what it was computed from (the
# stream, the thresholds); a different fingerprint means it is computed again.
activity_load = Table(
    "activity_load",
    metadata,
    Column("group_id", String, primary_key=True),
    Column("inputs", String, nullable=False),
    Column("method", String, nullable=False),
    Column("load", Float, nullable=False),
    Column("computed_at", UTCDateTime, nullable=False),
)

# Time in zones per activity (query.zone_times), from the stream and the thresholds valid
# that day: ``zones`` is {zone number: seconds}; ``inputs`` fingerprints what it came from.
activity_zone_own = Table(
    "activity_zone_own",
    metadata,
    Column("group_id", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("inputs", String, nullable=False),
    Column("zones", JSON, nullable=False),
    Column("computed_at", UTCDateTime, nullable=False),
    PrimaryKeyConstraint("group_id", "kind"),
)

# A mirror's copy that another app or device changed, and that VibeSynergy put back
# (query.plan_conflict, #110): one row per item per mirror run. ``mirror`` is intervals,
# garmin or calendar; ``put_back`` is false for the calendar, which is never put back.
# ``changed_at`` is when the outside change was made, where the mirror says; ``writer`` who
# made it, where known.
mirror_putback = Table(
    "mirror_putback",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("mirror", String, nullable=False),
    Column("item", String, nullable=False),
    Column("name", String),
    Column("run", String, nullable=False),
    Column("at", UTCDateTime, nullable=False),
    Column("changed_at", UTCDateTime),
    Column("writer", String),
    Column("put_back", Boolean, nullable=False, server_default="1"),
    Index("ix_mirror_putback_mirror_at", "mirror", "at"),
)

# A mirror VibeSynergy stopped putting back (#110): ``held_at`` while it waits for the
# athlete, ``None`` after they confirmed (``reset_at``: put-backs before it no longer count).
mirror_hold = Table(
    "mirror_hold",
    metadata,
    Column("mirror", String, primary_key=True),
    Column("held_at", UTCDateTime),
    Column("reset_at", UTCDateTime),
    Column("reset_by", String),
)

# The chat with the AI coach (#382 step 3a, #124). One ``main`` session, continuous and
# permanent, created on first use (a partial unique index keeps it one); ``extra`` sessions
# come later (#382 step 3c). ``summary`` is the rolling summary of the older conversation,
# through message ``summary_through`` (its ``seq``); the newest messages are sent in full.
chat_session = Table(
    "chat_session",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("kind", String, nullable=False),  # main | extra
    Column("title", String),
    Column("created_at", UTCDateTime, nullable=False),
    Column("last_used_at", UTCDateTime, nullable=False),
    Column("summary", Text),
    Column("summary_through", Integer),
    Column("summary_at", UTCDateTime),
    # The function active in the session (#382 step 3b): {"id", "since", "message_id",
    # "concept_id"}, or null.
    Column("function", JSON),
    # When an extra session was set aside (#382 step 3c): hidden, restorable, never deleted.
    Column("set_aside_at", UTCDateTime),
    Index("uq_chat_session_main", "kind", unique=True, sqlite_where=text("kind = 'main'")),
)

# One message of a chat session, in order (``seq``). ``tools``: what the AI coach did in that
# turn, compact (tool, plain label, ok, and the link or undo a write returned); ``page``: the
# portal page it was sent from; ``status``: running, done, failed, stopped, limit or budget;
# ``note``: why a turn ended early, in a short code; ``run_id``: its ``coach_run`` row (cost).
chat_message = Table(
    "chat_message",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("session_id", Integer, ForeignKey("chat_session.id"), nullable=False),
    Column("seq", Integer, nullable=False),
    Column("role", String, nullable=False),  # user | assistant
    Column("text", Text, nullable=False, server_default=""),
    Column("tools", JSON),
    Column("cost_usd", Float),
    Column("status", String, nullable=False),
    Column("note", String),
    Column("page", JSON),
    Column("run_id", Integer),
    # The preset choices the message was sent with (#382 step 3b): {"function", "answers"}.
    Column("form", JSON),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    UniqueConstraint("session_id", "seq", name="uq_chat_message_session_id_seq"),
)

# A photo or file in the chat (#1014, ``query.chat_files``): the athlete's, or one the AI coach
# made. ``text``: what stands in a file with words; ``pages``: how many pages of a scan are kept
# as pictures. ``removed_at``: the athlete took it out of a sent message; its files, name and
# text are gone, the row says that it was there.
chat_file = Table(
    "chat_file",
    metadata,
    Column("id", String, primary_key=True),
    Column("origin", String, nullable=False),  # athlete | coach
    Column("kind", String, nullable=False),  # photo | file
    Column("name", String),
    Column("content_type", String, nullable=False),
    Column("size", Integer, nullable=False),
    Column("width", Integer),
    Column("height", Integer),
    Column("pages", Integer),
    Column("text", Text),
    Column("created_at", UTCDateTime, nullable=False),
    Column("removed_at", UTCDateTime),
)

# Where a file stands: in a message, or without ``message_id`` in the message field of the
# session, waiting to be sent. One file can stand in more than one message.
chat_file_use = Table(
    "chat_file_use",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("file_id", String, ForeignKey("chat_file.id"), nullable=False, index=True),
    Column("session_id", Integer, ForeignKey("chat_session.id"), nullable=False),
    Column("message_id", Integer, ForeignKey("chat_message.id"), index=True),
    Index(
        "uq_chat_file_use_waiting",
        "session_id",
        "file_id",
        unique=True,
        sqlite_where=text("message_id IS NULL"),
    ),
)
