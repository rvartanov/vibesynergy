"""Settings page API: read and change the configuration, see source logins, manage the apps
connected to the MCP endpoint, and restart the service so changes apply.

Every change goes through ``core.config_edit`` (known settings only, validated, previous
file kept). The running service keeps its settings until it restarts; the page offers that.
"""

from __future__ import annotations

import dataclasses
import queue
import re
import secrets
import subprocess
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from vibesynergy import alerts, bugs, dropfolder, i18n, mailer
from vibesynergy.api import oauth as mcp_oauth
from vibesynergy.core import config_edit, public_address
from vibesynergy.core.config import (
    DEFAULT_PORTAL_PORT,
    SHARE_LINK_BASES,
    ConfigError,
    load_settings,
    publication_targets,
)
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.derive.unify import DEFAULT_BEST_SOURCE
from vibesynergy.portal import auth_gate, open_parts, prefs, share
from vibesynergy.portal.hosts import (
    LOCAL_HOSTS,
    aliases,
    canonical_url,
    normalize_address,
    normalize_hostname,
    reachability_warning,
    share_base,
    validate_portal_address,
)
from vibesynergy.query import (
    auth,
    coach,
    cross_sync,
    publication_auto,
    text_sync,
    thresholds,
    views,
)
from vibesynergy.query import best_source as best_source_q
from vibesynergy.query.linked_services import LOGIN_ERRORS
from vibesynergy.query.publication_format import LABELS
from vibesynergy.query.publication_plugins import COLLECTIONS, PROVIDERS, THEMES, quotes_left
from vibesynergy.runtime import Runtime
from vibesynergy.sources import oauth as source_oauth
from vibesynergy.sources.base import DatasetKind
from vibesynergy.sources.garmin import personal as garmin_personal
from vibesynergy.sources.registry import SourceError
from vibesynergy.sources.strava.client import AUTHORIZE_URL, SCOPES, budget_wait
from vibesynergy.store.schema import audit_log
from vibesynergy.sync.scheduler import DEFAULT_MINUTES, SERVICE_MINUTES


class SettingsChange(BaseModel):
    changes: dict[str, Any]


class AddressCheck(BaseModel):
    """The values typed on Settings → System → Addresses, before they are saved (#231)."""

    model_config = ConfigDict(extra="forbid")
    public_url: str | None = None
    canonical_url: str | None = None
    share_links: str | None = None


class SecretRequest(BaseModel):
    value: str


class StravaConnect(BaseModel):
    client_id: str | None = None
    client_secret: str | None = None
    portal: str | None = None


class GarminConnect(BaseModel):
    email: str
    password: str


class RunSynergyLink(BaseModel):
    """The personal calendar link from RunSynergy (Mijn gegevens → Agendalink)."""

    url: str = Field(min_length=10, max_length=600)


class IcuCredentials(BaseModel):
    """intervals.icu key and athlete id. An empty key keeps the stored one."""

    api_key: str = Field(default="", max_length=200)
    athlete_id: str = Field(min_length=1, max_length=40)


class GarminKey(BaseModel):
    """The athlete's own key for Garmin's Personal API and the day it ends."""

    # Both optional here and checked in ``personal.save``: a framework refusal would quote the
    # request, and with it the key.
    api_key: str = ""
    expires: date | None = None


class GarminMfa(BaseModel):
    session: str
    code: str


_garmin_logins: dict[str, dict] = {}


def _start_garmin_login(settings, email: str, password: str) -> str:
    """Keep the one-time password only in a waiting worker, never in config or a response."""
    from vibesynergy.sources.garmin.client import _garmin_class, save_tokens

    session = secrets.token_urlsafe(24)
    state = {"state": "connecting", "created": time.time(), "mfa": queue.Queue(maxsize=1)}
    _garmin_logins[session] = state

    def run():
        try:
            store = SecretStore(settings.secrets_dir, "garmin")

            def prompt():
                state["state"] = "mfa"
                return state["mfa"].get(timeout=300)

            with store.lock("tokens"):
                api = _garmin_class()(email=email, password=password, prompt_mfa=prompt)
                api.login()
                name = api.display_name or email
                profile_id = api.profile_id if type(api.profile_id) is int else None
                prior = store.get("account") or {}
                if (prior.get("name") and prior["name"] != name) or (
                    prior.get("id") is not None
                    and profile_id is not None
                    and prior["id"] != profile_id
                ):
                    raise ValueError("A different Garmin account is connected")
                save_tokens(store, api)
                store.set(
                    "account",
                    {"name": name, **({"id": profile_id} if profile_id is not None else {})},
                )
            state["state"] = "connected"
            alerts.note_athlete_resolved(settings, kind="login")  # his own fix: no "resolved"
        except Exception:
            state["state"] = "failed"

    threading.Thread(target=run, daemon=True).start()
    return session


TEST_TEXT = "This is a test from VibeSynergy's alerts. If you can read this, alerts reach you."
TEST_SUBJECT = "VibeSynergy: test alert"


class ResetRequest(BaseModel):
    prefix: str | None = None


class MetricOrder(BaseModel):
    metric: str = Field(max_length=100)
    order: list[str] | None = Field(default=None, max_length=16)


class RevokeRequest(BaseModel):
    client_id: str


class RoleRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=200)
    role: str


class MediaRightRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=200)
    scope: str
    on: bool
    passphrase: str = ""


class ChatApplyRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=200)
    on: bool


class HostChange(BaseModel):
    action: str  # add | remove
    host: str
    confirm: bool = False  # removing the name this page was opened on


# The portal answers only on the names it knows; removing the one in use locks this browser
# out until the config is fixed by hand (an outage on 31-10-2026). Ask first.
CURRENT_HOST_WARNING = (
    "You opened this page on that address. After the restart it will no longer work here."
)


class ShareRequest(BaseModel):
    title: str
    pages: list[str]
    can_write: bool = False
    expires_in_days: float | None = 7


class ShareEdit(BaseModel):
    title: str | None = None
    pages: list[str] | None = None
    can_write: bool | None = None


class RevokeShareRequest(BaseModel):
    id: str


class PatCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(min_length=1)
    days: int
    display_name: str | None = Field(default=None, max_length=80)
    # A token grants access, so the tailnet alone is not enough: the portal password, or
    # the coach passphrase while there is no portal account (#298).
    passphrase: str = Field(default="", max_length=1024)


class AlertDismiss(BaseModel):
    key: str = Field(max_length=200)


class PatId(BaseModel):
    id: str


class ClientRename(BaseModel):
    client_id: str
    display_name: str = Field(min_length=1, max_length=80)


class PushSubscription(BaseModel):
    endpoint: str = Field(max_length=2000)
    p256dh: str = Field(default="", max_length=200)
    auth: str = Field(default="", max_length=100)
    agent: str = Field(default="", max_length=300)


class UpdateBody(BaseModel):
    # Only asked without a portal login: the account's password, or the coach passphrase.
    passphrase: str = Field(default="", max_length=1024)


class PassphraseBody(BaseModel):
    new: str
    current: str | None = None


class OpenPartsChange(BaseModel):
    screen: str
    parts: dict[str, bool] | None = None
    all_open: bool | None = None


class PrefsChange(BaseModel):
    changes: dict[str, Any]


class RideRemove(BaseModel):
    id: str


class CoachEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    payload: dict[str, Any]
    expected_version: int = Field(ge=0)
    reason: str | None = Field(default=None, max_length=1000)


class CoachActivate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=1000)


class CoachRestore(CoachActivate):
    version: int = Field(ge=1)


class CoachPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    payload: dict[str, Any]


def _with_conflicts(result: dict, kind: str) -> dict:
    if kind != "policy":
        return result
    for key in ("draft", "active"):
        revision = result.get(key)
        if isinstance(revision, dict) and isinstance(revision.get("payload"), dict):
            revision["conflicts"] = coach.policy_conflicts(revision["payload"])
    return result


def systemd_unit(cgroup_file: Path = Path("/proc/self/cgroup")) -> str | None:
    """The systemd user unit this process runs in (e.g. vibesynergy.service), if any."""
    try:
        line = cgroup_file.read_text().strip().splitlines()[-1]
    except OSError:
        return None
    last = line.rsplit("/", 1)[-1]
    return last if "user@" in line and re.fullmatch(r"[\w@.-]+\.service", last) else None


def build_settings_router(rt: Runtime) -> APIRouter:
    router = APIRouter()
    settings = rt.settings

    @router.post("/sources/strava/connect")
    def strava_connect(request: StravaConnect) -> dict[str, Any]:
        store = SecretStore(settings.secrets_dir, "strava")
        app = store.get(source_oauth.APP)
        if request.client_id or request.client_secret:
            if (
                not request.client_id
                or not request.client_id.isdigit()
                or not request.client_secret
            ):
                raise ValueError("Enter a valid Strava app ID and secret")
            if app and app["client_id"] != request.client_id and store.get("athlete"):
                raise ValueError("Disconnect the previous Strava account before changing its app")
            app = {"client_id": request.client_id, "client_secret": request.client_secret}
            store.set(source_oauth.APP, app)
        if not app:
            raise ValueError("Enter the Strava app ID and secret")
        # Migrate a pre-existing plain secret into encrypted storage.
        store.set(source_oauth.APP, app)
        state = secrets.token_urlsafe(32)
        portal = ""
        if request.portal:
            portal = validate_portal_address(settings, request.portal)
        pending_store = SecretStore(settings.secrets_dir, source_oauth.PUBLICATION_OAUTH)
        source_oauth.store_publication_oauth_pending(
            pending_store, state, source="strava", portal=portal, created=time.time()
        )
        params = {
            "client_id": app["client_id"],
            "response_type": "code",
            "redirect_uri": source_oauth.redirect_uri(settings, "strava"),
            "approval_prompt": "force",
            "scope": SCOPES,
            "state": state,
        }
        return {"data": {"url": f"{AUTHORIZE_URL}?{urlencode(params)}"}}

    @router.post("/sources/garmin/connect")
    def garmin_connect(request: GarminConnect) -> dict[str, Any]:
        if not request.email.strip() or not request.password:
            raise ValueError("Enter your Garmin email and password")
        return {"data": {"session": _start_garmin_login(settings, request.email, request.password)}}

    @router.get("/sources/garmin/connect/{session}")
    def garmin_connect_status(session: str) -> dict[str, Any]:
        state = _garmin_logins.get(session)
        if not state or time.time() - state["created"] > 600:
            raise ValueError("Garmin sign-in has ended; start again")
        return {"data": {"state": state["state"]}}

    @router.post("/sources/garmin/mfa")
    def garmin_mfa(request: GarminMfa) -> dict[str, Any]:
        state = _garmin_logins.get(request.session)
        if not state or state["state"] != "mfa" or not request.code.strip():
            raise ValueError("Start Garmin sign-in again")
        state["state"] = "connecting"
        state["mfa"].put_nowait(request.code.strip())
        return {"data": {"state": "connecting"}}

    def garmin_key_audit(action: str) -> None:
        with rt.engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(), actor="portal", action=f"garmin.personal_key.{action}", detail={}
                )
            )

    @router.get("/sources/garmin/key")
    def garmin_key_status() -> dict[str, Any]:
        """Whether a key is set, when it ends and the trial's findings; never the key."""
        return {"data": garmin_personal.status(settings.secrets_dir, today_in(settings.timezone))}

    @router.post("/sources/garmin/key")
    def garmin_key_save(request: GarminKey) -> dict[str, Any]:
        found = garmin_personal.save(
            settings.secrets_dir, request.api_key, request.expires, today_in(settings.timezone)
        )
        garmin_key_audit("saved")
        return {"data": found}

    @router.post("/sources/garmin/key/remove")
    def garmin_key_remove() -> dict[str, Any]:
        garmin_personal.clear(settings.secrets_dir)
        garmin_key_audit("removed")
        return {"data": garmin_personal.status(settings.secrets_dir, today_in(settings.timezone))}

    @router.post("/sources/garmin/key/trial")
    def garmin_key_trial() -> dict[str, Any]:
        found = garmin_personal.start_trial(settings.secrets_dir, today_in(settings.timezone))
        garmin_key_audit("tested")
        return {"data": found}

    @router.get("/sources/intervals_icu/credentials")
    def icu_credentials_status() -> dict[str, Any]:
        """Whether a key is set and the athlete id; never the key."""
        from vibesynergy.sources.intervals_icu import credentials

        return {"data": credentials.status(settings.secrets_dir)}

    @router.post("/sources/intervals_icu/credentials")
    def icu_credentials_save(request: IcuCredentials) -> dict[str, Any]:
        from vibesynergy.sources.intervals_icu import credentials

        credentials.save(settings.secrets_dir, request.api_key, request.athlete_id)
        alerts.note_athlete_resolved(settings, kind="login")
        with rt.engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(),
                    actor="portal",
                    action="intervals_icu.credentials.saved",
                    detail={"athlete_id": request.athlete_id.strip()},
                )
            )
        return {"data": credentials.status(settings.secrets_dir)}

    def send_missing_garmin() -> dict[str, Any]:
        from vibesynergy.query import garmin_rides

        return garmin_rides.card(rt.engine, settings.data_dir, garmin_rides.garmin_ready(rt))

    def send_missing_strava() -> dict[str, Any]:
        from vibesynergy.query import strava_uploads

        return strava_uploads.card(rt)

    def send_missing_intervals() -> dict[str, Any]:
        from vibesynergy.query import intervals_uploads

        return intervals_uploads.card(rt)

    @router.get("/sources/runsynergy/link")
    def runsynergy_link_status() -> dict[str, Any]:
        """Whether a calendar link is set and its host; never the link."""
        from vibesynergy.sources.runsynergy import feed

        return {"data": feed.status(settings.secrets_dir)}

    @router.post("/sources/runsynergy/link")
    def runsynergy_link_save(request: RunSynergyLink) -> dict[str, Any]:
        """Store the link, switch the source on and read it once now."""
        from vibesynergy.sources.runsynergy import feed

        found = feed.save(settings.secrets_dir, request.url)
        alerts.note_athlete_resolved(settings, kind="login")
        config_edit.apply_changes(
            settings.config_path, {"sources": {"runsynergy": {"enabled": True}}}
        )
        with rt.engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(),
                    actor="portal",
                    action="runsynergy.link.saved",
                    detail={"host": found["host"]},
                )
            )
        rt.jobs.enqueue("sync", {"source": "runsynergy"}, dedupe_key="sync:runsynergy")
        return {"data": found}

    @router.post("/sources/{source_id}/disconnect")
    def source_disconnect(source_id: str) -> dict[str, Any]:
        if source_id == "runsynergy":
            from vibesynergy.sources.runsynergy import feed, forget_mcp_data, mcp_link

            feed.clear(settings.secrets_dir)
            mcp_link.disconnect(mcp_link.store_for(settings.secrets_dir))
            # Private results and messages go; the trainings stay as before #166.
            forget_mcp_data(rt.sync, trainings=False)
            config_edit.apply_changes(
                settings.config_path, {"sources": {"runsynergy": {"enabled": False}}}
            )
            return {"data": {"state": "disconnected"}}
        if source_id == "intervals_icu":
            from vibesynergy.sources.intervals_icu import credentials

            credentials.clear(settings.secrets_dir)
            return {"data": {"state": "disconnected"}}
        if source_id not in {"strava", "garmin"}:
            raise ValueError("Only Garmin and Strava can be disconnected here")
        store = SecretStore(settings.secrets_dir, source_id)
        with store.lock("tokens"):
            for name in ("tokens", "account", "athlete", "app", "request_budget"):
                store.delete(name)
        return {"data": {"state": "disconnected"}}

    def current() -> dict[str, Any]:
        """The settings as the config file says now (may differ from the running ones)."""
        path = settings.config_path
        on_disk = load_settings(path) if path.exists() else settings
        sources = []
        for sid, cls in rt.registry.available().items():
            if sid == "demo":
                continue
            source = rt.registry.get(sid, require_enabled=False)
            specs = [s for s in source.datasets() if s.kind is not DatasetKind.FILE]
            cfg = on_disk.source_config(sid)
            only, extra = cfg.get("datasets"), set(cfg.get("extra_datasets", []))
            row = {
                "id": sid,
                "name": getattr(cls, "name", sid),
                "enabled": on_disk.source_enabled(sid),
                "import_only": not specs,
                "datasets": [
                    {
                        "name": s.name,
                        "description": s.description,
                        "default": s.default_enabled,
                        "synced": s.name in only if only else s.default_enabled or s.name in extra,
                    }
                    for s in specs
                ],
                "login": login_status(sid) if specs else None,
                "budget_wait": budget_wait(SecretStore(settings.secrets_dir, sid))
                if sid == "strava"
                else None,
            }
            if sid == "intervals_icu":
                from vibesynergy.query import icu_notes

                row["private_notes"] = icu_notes.enabled(settings.data_dir)
                # The plan mirror's last copy: a quiet line, not the coach feed (#141).
                from vibesynergy.query import plan_model

                row["plan_copy_on"] = plan_model.copy_enabled(settings.data_dir)
                row["plan_copy"] = plan_model.last_copy(rt.engine)
                # Sessions intervals.icu did not take, with its reason (#232).
                row["plan_copy_errors"] = plan_model.copy_errors(rt.engine)
                # Missing activities go to Garmin (#477, #559): the switch lives on the
                # publication card; this card only says whether it is on.
                from vibesynergy.query import garmin_rides

                row["send_missing_garmin"] = garmin_rides.enabled(settings.data_dir)
            if sid == "garmin":
                row["personal_key"] = garmin_personal.status(
                    settings.secrets_dir, today_in(settings.timezone)
                )
                from vibesynergy.portal import prefs as portal_prefs
                from vibesynergy.query import garmin_strength

                stored_prefs = portal_prefs.load(settings.data_dir)
                row["garmin_delivery"] = stored_prefs.get("garmin_delivery") or []
                row["garmin_mark"] = stored_prefs.get("garmin_mark") or ""
                row["garmin_mark_default"] = garmin_strength.MARK
                row["garmin_mark_mode"] = stored_prefs.get("garmin_mark_mode") or "one"
                row["garmin_marks"] = {
                    **garmin_strength.TYPE_MARKS,
                    **(stored_prefs.get("garmin_marks") or {}),
                }
                row["garmin_marks_default"] = garmin_strength.TYPE_MARKS
            sources.append(row)
        return {
            "config_path": str(path),
            "user": {
                "timezone": on_disk.timezone,
                "units": on_disk.units,
                "temperature": on_disk.temperature,
                "wind": on_disk.wind,
                **{
                    k: on_disk.athlete.get(k) for k in ("sex", "max_hr", "resting_hr", "birth_date")
                },
            },
            "sources": sources,
            "publication": {
                "auto_publish": on_disk.publication.get("auto_publish") is True,
                "language": on_disk.publication.get("language"),
                "auto": publication_auto.status(rt),
                # On by default; a saved false switches one off.
                "quote_enabled": bool(on_disk.publication.get("quote_enabled", True)),
                "weather_enabled": bool(on_disk.publication.get("weather_enabled", True)),
                # "Publish to" (#175): an older file's Garmin copy switch reads as Garmin.
                "targets": publication_targets(on_disk.publication),
                "text_sync_enabled": on_disk.publication.get("text_sync_enabled") is True,
                # "Send missing activities" (#559): one entry per target, Garmin first.
                "send_missing": [
                    send_missing_garmin(),
                    send_missing_strava(),
                    send_missing_intervals(),
                ],
                "text_sync": text_sync.status(rt),
                # On by default (#114, phase 7a); a saved false switches it off.
                "auto_name_enabled": on_disk.publication.get("auto_name_enabled", True)
                is not False,
                "quote_themes": on_disk.publication.get("quote_themes", list(THEMES)),
                "quote_sources": on_disk.publication.get("quote_sources", list(COLLECTIONS)),
                "sources": list(COLLECTIONS),
                "quote_providers": on_disk.publication.get("quote_providers", list(PROVIDERS)),
                "providers": list(PROVIDERS),
                "quotes_left": quotes_left(
                    rt, on_disk.publication.get("quote_themes", list(THEMES))
                ),
                "themes": list(THEMES),
                "label_stats": on_disk.publication.get("label_stats"),
                "label_quote": on_disk.publication.get("label_quote"),
                "defaults": {
                    "labels": {
                        lang: {k: LABELS[lang][k] for k in ("stats", "quote")} for lang in LABELS
                    },
                },
            },
            # Every interval that can be set, with its default; the configured ones override.
            "schedule": {
                "defaults": {**DEFAULT_MINUTES, **SERVICE_MINUTES},
                "configured": dict(on_disk.schedule),
            },
            "best_source": best_source(on_disk, sources),
            "best_source_custom": sorted(on_disk.best_source),
            "portal": {
                "tile_cache": bool(on_disk.portal.get("tile_cache", True)),
                "tile_max_age_days": on_disk.portal.get("tile_max_age_days"),
                "port": on_disk.portal.get("port", DEFAULT_PORTAL_PORT),
            },
            # One-time notice after [server] public_url moved (#530); None otherwise.
            "address_notice": public_address.notice(on_disk),
            "read_only": {
                "mcp_url": f"{on_disk.public_url}/mcp" if on_disk.public_url else None,
                "portal_url": canonical_url(on_disk),
                # #117: the app's own address sets every link; the others are aliases.
                "canonical_url": canonical_url(on_disk),
                "aliases": aliases(on_disk),
                "redirect_aliases": on_disk.server.get("redirect_aliases") is True,
                "data_dir": str(on_disk.data_dir),
                "public_url": on_disk.public_url,
                # #231: the address new share links start with.
                "share_base": share_base(on_disk),
                "local_url": f"http://127.0.0.1:{on_disk.portal.get('port', DEFAULT_PORTAL_PORT)}",
            },
            "portal_hosts": [str(h) for h in on_disk.portal.get("hosts", [])],
            # Settings → System → Addresses (#231): the values as written in the file.
            "addresses": {
                "public_url": on_disk.server.get("public_url"),
                "canonical_url": on_disk.server.get("canonical_url"),
                "share_links": on_disk.server.get("share_links") or "public",
            },
            "mail": {
                **{k: on_disk.mail.get(k) for k in config_edit.MAIL_KEYS},
                "password_set": bool(mailer._password(on_disk)),
            },
            "alerts": {
                **{k: on_disk.alerts.get(k) for k in config_edit.ALERT_KEYS},
                "channels": alerts.channels(on_disk, rt.engine),
                "account_email": alerts.account_email(rt.engine),
                "open": alerts.open_alerts(settings),
                "every_minutes": on_disk.schedule.get("alerts", alerts.ALERT_MINUTES),
                "kinds": [
                    {"id": kind, "label": label, "default": default}
                    for kind, (label, default) in alerts.KINDS.items()
                ],
                "routes": alerts.routes(settings),
            },
            "dropfolder": {
                "dir": on_disk.dropfolder.get("dir"),
                "effective": str(dropfolder.folder(on_disk)),
            },
            "thresholds": _threshold_summary(rt.engine),
            "cross_sync": cross_sync.overview(rt.engine, publication_auto.attempts(rt)),
            "restart_needed": _differs(settings, on_disk),
            "restart_tabs": restart_tabs(settings, on_disk),
            "can_restart": systemd_unit() is not None,
        }

    def best_source(on_disk, sources: list[dict[str, Any]]) -> dict[str, list[str]]:
        """Per metric prefix the order in use: the saved one, else the default for what is
        connected and has data."""
        prefixes = sorted({*DEFAULT_BEST_SOURCE, *on_disk.best_source})
        connected = {s["id"] for s in sources if s["enabled"] or s["import_only"]}
        connected |= {sid for sid in rt.registry.available() if on_disk.source_enabled(sid)}
        defaults = views.default_source_order(rt.engine, prefixes, connected)
        return {p: list(on_disk.best_source.get(p) or defaults[p]) for p in prefixes}

    def login_status(sid: str) -> dict[str, Any]:
        if sid == "caldav":  # set up in the portal, not with a command
            connected = bool(SecretStore(settings.secrets_dir, sid).get("account"))
            return {
                "state": "logged in" if connected else "not logged in",
                "error": None,
                "setup": "#/settings/calendar",
            }
        if sid == "runsynergy":
            from vibesynergy.sources.runsynergy import feed, mcp_link

            link = feed.status(settings.secrets_dir)
            mcp = mcp_link.status(mcp_link.store_for(settings.secrets_dir))
            problems = views.sync_status(rt.engine, sid)["problems"]
            from vibesynergy.query import runsynergy

            chosen = runsynergy.roles(rt.engine)
            return {
                "state": "logged in" if link["set"] or mcp["linked"] else "not logged in",
                "account": link["host"] or mcp["host"],
                "calendar_link": link["set"],
                "mcp": mcp,
                "roles": None if chosen is None else sorted(chosen),
                "error": (problems[0]["last_error"] or "")[:200] or None if problems else None,
                "write_access": None,
                "app_set": None,
            }
        if sid == "intervals_icu":
            from vibesynergy.sources.intervals_icu import credentials

            found = credentials.status(settings.secrets_dir)
            return {
                "state": "logged in" if found["set"] else "not logged in",
                "account": found["athlete_id"],
                # "environment": still the legacy env file; saving on the card moves it.
                "origin": found["origin"],
                "error": None,
                "write_access": None,
                "app_set": None,
            }
        tokens = SecretStore(settings.secrets_dir, sid).get("tokens") or {}
        problems = [
            d
            for d in views.sync_status(rt.engine, sid)["problems"]
            if any(marker in (d["last_error"] or "") for marker in LOGIN_ERRORS)
        ]
        state = "logged in" if tokens else "not logged in"
        if tokens and problems:
            state = "login failing"
        return {
            "state": state,
            "account": _account_name(SecretStore(settings.secrets_dir, sid).get("account")),
            "error": problems[0]["last_error"][:200] if problems else None,
            "write_access": (
                "granted"
                if "activity:write" in source_oauth.scope_set(tokens.get("scope"))
                else "not granted"
                if sid == "strava"
                else "available"
                if sid == "garmin" and bool(tokens)
                else "not granted"
            )
            if sid in {"strava", "garmin"}
            else None,
            "app_set": bool(SecretStore(settings.secrets_dir, sid).get("app"))
            if sid == "strava"
            else None,
        }

    def server_changes(values: Any) -> dict[str, Any]:
        """Settings → System → Addresses (#231): https addresses without a path; an empty
        one goes back to the default; "public" for share links is the default too."""
        if not isinstance(values, dict):
            raise ValueError("[server] must be a table")
        out: dict[str, Any] = {}
        labels = {"public_url": "The public address", "canonical_url": "The own address"}
        for key, value in values.items():
            if key in labels:
                out[key] = normalize_address(value, label=labels[key])
            elif key == "share_links":
                if value not in (None, "", *SHARE_LINK_BASES):
                    raise ValueError('Share links use "public" or "own".')
                out[key] = value if value == "own" else None
            else:
                out[key] = value  # config_edit refuses the keys it does not know
        return out

    @router.post("/settings/addresses/check")
    def check_addresses(request: AddressCheck) -> dict[str, Any]:
        """Before saving: the address share links would use with these values, and a warning
        when it is only reachable inside the own network (#231). Nothing is written."""
        path = settings.config_path
        on_disk = load_settings(path) if path.exists() else settings
        server = {**on_disk.server}
        for key, value in server_changes(request.model_dump(exclude_unset=True)).items():
            if value is None:
                server.pop(key, None)
            else:
                server[key] = value
        proposed = dataclasses.replace(on_disk, server=server)
        base = share_base(proposed)
        return {"data": {"share_base": base, "warning": reachability_warning(base)}}

    @router.post("/settings/address_notice/dismiss")
    def dismiss_address_notice() -> dict[str, Any]:
        path = settings.config_path
        public_address.dismiss(load_settings(path) if path.exists() else settings)
        return {"data": current()}

    @router.get("/settings")
    def get_settings() -> dict[str, Any]:
        return {"data": current()}

    @router.post("/settings")
    def change_settings(request: SettingsChange) -> dict[str, Any]:
        changes = request.changes
        if "server" in changes:
            changes["server"] = server_changes(changes["server"])

        def known_source(sid: str):
            try:
                return rt.registry.get(sid, require_enabled=False)
            except SourceError as exc:
                raise ValueError(str(exc)) from exc

        for sid, values in (changes.get("sources") or {}).items():
            source = known_source(sid)
            wanted = (values or {}).get("datasets")
            if wanted is not None:
                known = {s.name for s in source.datasets() if s.kind is not DatasetKind.FILE}
                unknown = set(wanted) - known
                if unknown:
                    raise ValueError(f"{sid} has no dataset {', '.join(sorted(unknown))}")
                defaults = {s.name for s in source.datasets() if s.default_enabled} & known
                if set(wanted) == defaults:  # the default set: drop the override
                    values["datasets"] = None
        for key in changes.get("schedule") or {}:
            if key in SERVICE_MINUTES:
                continue
            sid, _, dataset = key.partition(".")
            source = known_source(sid)
            if dataset and dataset not in {s.name for s in source.datasets()}:
                raise ValueError(f"{sid} has no dataset {dataset}")
        publication_change = changes.get("publication")
        if isinstance(publication_change, dict) and "auto_publish" in publication_change:
            publication_change.pop("auto_publish_since", None)
            if publication_change["auto_publish"] is True:
                path = settings.config_path
                was_on = path.exists() and load_settings(path).publication.get("auto_publish")
                if was_on is not True:
                    # Only activities that start from now on: switching on never backfills.
                    publication_change["auto_publish_since"] = utc_now().isoformat()
            else:
                publication_change["auto_publish"] = None  # off is the default
        if (
            isinstance(publication_change, dict)
            and "text_sync_enabled" in publication_change
            and publication_change["text_sync_enabled"] is not True
        ):
            publication_change["text_sync_enabled"] = None  # off is the default (#114)
        if isinstance(publication_change, dict) and "auto_name_enabled" in publication_change:
            publication_change.pop("auto_name_since", None)
            if publication_change["auto_name_enabled"] is False:
                publication_change["auto_name_enabled"] = False
            else:
                publication_change["auto_name_enabled"] = None  # on is the default (#114)
                path = settings.config_path
                was = load_settings(path).publication if path.exists() else {}
                if was.get("auto_name_enabled") is False:
                    # Switched back on: only workouts from now on, never the ones in between.
                    publication_change["auto_name_since"] = utc_now().isoformat()
        try:
            saved = config_edit.apply_changes(settings.config_path, changes)
        except ConfigError as exc:
            raise ValueError(str(exc)) from exc
        if "schedule" in changes:
            # The scheduler reads this same dict. Reload its due times now.
            settings.schedule.clear()
            settings.schedule.update(saved.schedule)
            if rt.scheduler is not None:
                rt.scheduler.reload()
        return {"data": current()}

    @router.get("/settings/best_source")
    def best_source_overview() -> dict[str, Any]:
        """Per daily metric: the sources that deliver it, the order in use, the winner now."""
        return {"data": best_source_q.overview(rt.engine, rt.settings)}

    @router.post("/settings/best_source/metric")
    def best_source_metric(request: MetricOrder) -> dict[str, Any]:
        """Save the order for one metric (best first), or drop it with an empty order. Saved
        at once; the next derive (after a sync that brings data) applies it."""
        best_source_q.save(rt.settings.data_dir, request.metric, request.order)
        return {"data": best_source_q.overview(rt.engine, rt.settings)}

    @router.post("/settings/best_source/reset")
    def reset_best_source(request: ResetRequest) -> dict[str, Any]:
        """Back to the default order: for one prefix, or for all when none is given."""
        path = settings.config_path
        saved = load_settings(path).best_source if path.exists() else {}
        prefixes = sorted(saved) if request.prefix is None else [request.prefix]
        prefixes = [p for p in prefixes if p in saved]
        if prefixes:
            try:
                config_edit.apply_changes(path, {"best_source": dict.fromkeys(prefixes)})
            except ConfigError as exc:
                raise ValueError(str(exc)) from exc
        return {"data": current()}

    @router.post("/settings/portal_hosts")
    def portal_hosts(change: HostChange, request: Request) -> dict[str, Any]:
        """Add or remove a portal (sub)domain in ``[portal] hosts``. Applies after a restart;
        DNS and the reverse proxy outside VibeSynergy must point the name at the portal too."""
        path = settings.config_path
        on_disk = load_settings(path) if path.exists() else settings
        hosts = [str(h).lower() for h in on_disk.portal.get("hosts", [])]
        if change.action == "add":
            host = normalize_hostname(change.host)
            public = urlsplit(on_disk.public_url).hostname if on_disk.public_url else None
            if host in hosts or host in LOCAL_HOSTS or host == public:
                raise ValueError("That address is already allowed.")
            hosts.append(host)
        elif change.action == "remove":
            host = str(change.host or "").strip().lower()
            if host not in hosts:
                raise ValueError("That address is not in the list.")
            if host == (request.url.hostname or "").lower() and not change.confirm:
                raise ValueError(CURRENT_HOST_WARNING)
            hosts.remove(host)
        else:
            raise ValueError("action must be add or remove")
        try:
            config_edit.set_portal_hosts(path, hosts)
        except ConfigError as exc:
            raise ValueError(str(exc)) from exc
        return {"data": current()}

    @router.post("/mail/password")
    def mail_password(request: SecretRequest) -> dict[str, Any]:
        """Store the mail password (write-only: it is never sent back to the page)."""
        if not request.value:
            raise ValueError("the password is empty")
        mailer.save_password(settings, request.value)
        return {"data": current()}

    @router.get("/alerts")
    def open_alerts(lang: str | None = None) -> dict[str, Any]:
        """For the portal's banner: open alerts and recent events routed to the portal. An
        advice notice is made from its entry now, in the page's language (#147)."""
        return {"data": alerts.for_portal(settings, rt.engine, rt=rt, lang=lang)}

    @router.post("/alerts/dismiss")
    def alerts_dismiss(request: AlertDismiss) -> dict[str, Any]:
        """The athlete dismissed an alert: if it ends later, that is his doing (#224)."""
        alerts.note_athlete_resolved(settings, kind="dismissed", key=request.key)
        return {"data": {"key": request.key}}

    @router.post("/alerts/test")
    def alerts_test() -> dict[str, Any]:
        """Send a test alert with the settings as saved (the config file, not the running
        service), so a new setup can be tried before restarting."""
        on_disk = load_settings(settings.config_path)
        sent, errors = [], []
        to = alerts.recipient(on_disk, rt.engine)
        if to:
            try:
                tr = i18n.for_settings(on_disk)
                mailer.send(on_disk, to, tr(TEST_SUBJECT), tr(TEST_TEXT))
                sent.append("email")
            except mailer.MailError as exc:
                errors.append(f"email: {exc}")
        if not sent and not errors:
            raise ValueError("no alert channel set up: add an email address (and mail settings)")
        return {"data": {"sent": sent, "errors": errors}}

    # Push notifications on this device -------------------------------------------

    @router.get("/bugs")
    def bug_reports() -> dict[str, Any]:
        """Where the bug button sends you: a new issue on GitHub."""
        return {
            "data": {"repo": bugs.repo(settings), "new_issue_url": bugs.new_issue_url(settings)}
        }

    @router.get("/push")
    def push_state() -> dict[str, Any]:
        """The key a browser subscribes with, and the devices that get alerts as push."""
        from vibesynergy import webpush

        return {
            "data": {
                "key": webpush.public_key(settings),
                "devices": [
                    {"endpoint": d["endpoint"], "agent": d["agent"], "since": str(d["created_at"])}
                    for d in webpush.subscriptions(rt.engine)
                ],
            }
        }

    @router.post("/push/subscribe")
    def push_subscribe(request: PushSubscription) -> dict[str, Any]:
        from vibesynergy import webpush

        webpush.subscribe(rt.engine, request.endpoint, request.p256dh, request.auth, request.agent)
        _audit_portal("portal.push.subscribe", {"agent": request.agent[:80]})
        return {"data": {"subscribed": True}}

    @router.post("/push/unsubscribe")
    def push_unsubscribe(request: PushSubscription) -> dict[str, Any]:
        from vibesynergy import webpush

        webpush.unsubscribe(rt.engine, request.endpoint)
        _audit_portal("portal.push.unsubscribe", {})
        return {"data": {"subscribed": False}}

    @router.post("/push/test")
    def push_test() -> dict[str, Any]:
        from vibesynergy import webpush

        tr = i18n.for_settings(rt.settings)
        sent = webpush.send_all(rt, "VibeSynergy", tr(TEST_TEXT), url="/#/settings/alerts")
        if not sent:
            raise ValueError("No device took the test notification. Turn push on again.")
        return {"data": {"sent": sent}}

    @router.post("/settings/restart")
    def restart() -> dict[str, Any]:
        """Restart the systemd unit so the saved settings apply (the page reloads after)."""
        unit = systemd_unit()
        if unit is None:
            raise ValueError("not running as a systemd user service; restart it yourself")
        # Delayed, so this answer reaches the browser first; --no-block hands the restart to
        # systemd, which carries it out even though it stops this process (and this shell).
        subprocess.Popen(
            ["sh", "-c", f"sleep 1 && systemctl --user --no-block restart {unit}"],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {"data": {"restarting": unit}}

    @router.get("/coach")
    def coach_settings() -> dict[str, Any]:
        """Coach page → Settings: how the coach talks to you, notes, things to remember."""
        return {
            "data": {
                "catalogue": coach.catalogue(),
                "policy": _with_conflicts(coach.state(rt.engine, "policy"), "policy"),
                "context": coach.state(rt.engine, "context"),
            }
        }

    @router.post("/coach/{kind}/preview")
    def coach_preview(kind: str, request: CoachPreview) -> dict[str, Any]:
        result = coach.preview(kind, request.payload)
        if kind == "policy":
            result["conflicts"] = coach.policy_conflicts(result["payload"])
        return {"data": result}

    @router.post("/coach/{kind}/draft")
    def coach_save(kind: str, request: CoachEdit) -> dict[str, Any]:
        saved = coach.save_draft(rt.engine, kind, **request.model_dump(), actor="portal")
        return {"data": _with_conflicts(saved, kind)}

    @router.post("/coach/{kind}/apply")
    def coach_apply(kind: str, request: CoachEdit) -> dict[str, Any]:
        """Save and activate in one step (immediate settings)."""
        result = coach.apply_active(rt.engine, kind, **request.model_dump(), actor="portal")
        return {"data": _with_conflicts(result, kind)}

    @router.post("/coach/{kind}/activate")
    def coach_activate(kind: str, request: CoachActivate) -> dict[str, Any]:
        result = coach.activate(rt.engine, kind, **request.model_dump(), actor="portal")
        return {"data": _with_conflicts(result, kind)}

    @router.post("/coach/{kind}/restore")
    def coach_restore(kind: str, request: CoachRestore) -> dict[str, Any]:
        return {
            "data": _with_conflicts(
                coach.restore_draft(rt.engine, kind, **request.model_dump(), actor="portal"),
                kind,
            )
        }

    @router.get("/icu-notes/status")
    def icu_notes_status() -> dict[str, Any]:
        """Whether intervals.icu keeps wellness comments private (read live, nothing written)."""
        from vibesynergy.query import icu_notes
        from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient, IntervalsIcuError

        try:
            client = IntervalsIcuClient.from_env()
            return {"data": {"connected": True, **icu_notes.status(client)}}
        except IntervalsIcuError:
            return {"data": {"connected": False, "private": False}}

    @router.get("/setup")
    def setup_guide_state() -> dict[str, Any]:
        """The "Get started" guide: which setup steps are done, and whether it was put away."""
        from vibesynergy.query import setup_guide

        dismissed = bool(prefs.load(settings.data_dir).get("setup_guide_dismissed"))
        return {"data": {**setup_guide.state(rt), "dismissed": dismissed}}

    @router.get("/prefs")
    def get_prefs() -> dict[str, Any]:
        return {"data": prefs.load(settings.data_dir)}

    @router.post("/prefs")
    def change_prefs(request: PrefsChange) -> dict[str, Any]:
        """The portal's own preferences (the menu order): saved at once, no restart."""
        changes = dict(request.changes)
        from vibesynergy.query import garmin_rides, intervals_uploads, strava_uploads

        # Switching on starts the clock: only activities after it are sent (#477, #559). The
        # time is set by the switch only; a page from before #559 still sends ``garmin_rides``.
        legacy = changes.pop("garmin_rides", None)
        if isinstance(legacy, bool):
            garmin_rides.set_enabled(settings.data_dir, legacy)
        changes.pop("garmin_rides_since", None)
        targets = changes.pop("sync_targets", None)
        if isinstance(targets, dict):
            for target, entry in targets.items():
                if not isinstance(entry, dict):
                    raise HTTPException(422, f"unknown sync target {target!r}")
                if target == garmin_rides.TARGET:
                    if isinstance(entry.get("on"), bool):
                        garmin_rides.set_enabled(settings.data_dir, entry["on"])
                    if isinstance(entry.get("strava"), bool):
                        garmin_rides.set_strava(settings.data_dir, entry["strava"])
                elif target == strava_uploads.TARGET:
                    if isinstance(entry.get("on"), bool):
                        strava_uploads.set_enabled(settings.data_dir, entry["on"])
                elif target == intervals_uploads.TARGET:
                    if isinstance(entry.get("on"), bool):
                        intervals_uploads.set_enabled(settings.data_dir, entry["on"])
                else:
                    raise HTTPException(422, f"unknown sync target {target!r}")
        saved = prefs.save(settings.data_dir, changes)
        from vibesynergy.query import plan_model

        if plan_model.COPY_PREF in changes:  # copy now, or take the copies ahead away (#207)
            if not plan_model.copy_enabled(settings.data_dir):
                # Nothing is put back there any more: a held mirror has nothing to confirm.
                from vibesynergy import alerts
                from vibesynergy.query import plan_conflict

                if plan_conflict.held(rt.engine, plan_conflict.INTERVALS):
                    plan_conflict.resume(rt.engine, plan_conflict.INTERVALS, by="athlete")
                    alerts.note_athlete_resolved(
                        settings,
                        kind="plan_conflict",
                        key=f"plan_conflict:{plan_conflict.INTERVALS}",
                    )
            plan_model.mirror_soon(rt.jobs)
        return {"data": saved}

    @router.get("/open-parts")
    def get_open_parts() -> dict[str, Any]:
        """Which collapsible parts are open on each screen (#960)."""
        return {"data": open_parts.load(settings.data_dir)}

    @router.post("/open-parts")
    def change_open_parts(request: OpenPartsChange) -> dict[str, Any]:
        saved = open_parts.save(settings.data_dir, request.screen, request.parts, request.all_open)
        return {"data": saved}

    @router.post("/garmin_rides/remove")
    def garmin_ride_remove(request: RideRemove) -> dict[str, Any]:
        """Undo one upload: delete that ride on Garmin (the portal asks once before this)."""
        from vibesynergy.query import garmin_rides
        from vibesynergy.sources.garmin.client import connect

        secrets = SecretStore(settings.secrets_dir, "garmin")
        with secrets.lock("activity-write"):
            done = garmin_rides.remove(rt.engine, request.id, lambda: connect(secrets))
        if not done:
            raise HTTPException(404, "that ride was not sent by VibeSynergy")
        return {"data": {"removed": True}}

    @router.post("/strava_uploads/remove")
    def strava_upload_remove(request: RideRemove) -> dict[str, Any]:
        """Undo one upload. Strava's API cannot delete an activity: it leaves the ledger (it is
        never sent again) and the answer says which activity to delete on Strava."""
        from vibesynergy.query import strava_uploads

        found = strava_uploads.forget(rt.engine, request.id)
        if found is None:
            raise HTTPException(404, "that activity was not sent by VibeSynergy")
        return {"data": {"removed": True, "strava_activity_id": found}}

    @router.post("/intervals_uploads/remove")
    def intervals_upload_remove(request: RideRemove) -> dict[str, Any]:
        """Undo one upload: delete that activity on intervals.icu (only one in the ledger)."""
        from vibesynergy.query import intervals_uploads
        from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient

        try:
            done = intervals_uploads.remove(rt.engine, request.id, IntervalsIcuClient.from_env)
        except Exception as exc:
            raise HTTPException(502, str(exc)[:300]) from exc
        if not done:
            raise HTTPException(404, "that activity was not sent by VibeSynergy")
        return {"data": {"removed": True}}

    def ical_state() -> dict[str, Any]:
        from vibesynergy.query import ical_feed

        return {
            "data": {
                "url": ical_feed.address(settings),
                "active": ical_feed.token(settings) is not None,
                "public_address": bool(settings.public_url),
            }
        }

    @router.get("/ical_feed")
    def ical_feed_state() -> dict[str, Any]:
        """The iCal feed of the plan (#132): its secret address, once made."""
        return ical_state()

    @router.post("/ical_feed/renew")
    def ical_feed_renew() -> dict[str, Any]:
        """Make the feed, or give it a new address: the old one stops working at once."""
        from vibesynergy.query import ical_feed

        if not settings.public_url:
            raise ValueError(
                "The calendar link needs VibeSynergy's public address: set public_url under "
                "[server] in config.toml and restart."
            )
        ical_feed.renew(settings)
        return ical_state()

    @router.post("/ical_feed/stop")
    def ical_feed_stop() -> dict[str, Any]:
        """No feed: the address stops working."""
        from vibesynergy.query import ical_feed

        ical_feed.stop(settings)
        return ical_state()

    @router.get("/share_links")
    def share_links() -> dict[str, Any]:
        """Links that still open. Revoked and expired ones stay in the database and show
        up in the log on Settings -> Sharing."""
        links = [link for link in share.list_links(rt.engine) if link["state"] == "active"]
        return {
            "data": {
                "links": links,
                "pages": list(share.CHOICES),
                "all": share.ALL,
                # Without an address others reach (#231) a link can't be made: say so first.
                "ready": bool(share_base(settings)),
                "base": share_base(settings),
            }
        }

    @router.post("/share_links")
    def create_share_link(request: ShareRequest) -> dict[str, Any]:
        base = share_base(settings)
        if not base:
            raise ValueError(
                "Share links need an address others can reach: set the public address "
                "(public_url) on Settings → System → Addresses and restart."
            )
        code, row = share.create(
            rt.engine,
            request.title,
            request.pages,
            can_write=request.can_write,
            expires_in_days=request.expires_in_days,
        )
        url = f"{base}/vibesynergy/share/{code}/"
        return {"data": {"link": row, "url": url, **share_links()["data"]}}

    @router.post("/share_links/revoke")
    def revoke_share_link(request: RevokeShareRequest) -> dict[str, Any]:
        if not share.revoke(rt.engine, request.id):
            raise ValueError("no active link with that id")
        return share_links()

    @router.post("/share_links/{link_id}")
    def edit_share_link(link_id: str, request: ShareEdit) -> dict[str, Any]:
        """Change an open link in place (pages, title, write access); saved directly."""
        try:
            row = share.edit(rt.engine, link_id, **request.model_dump())
        except LookupError as exc:
            raise ValueError(str(exc)) from exc
        return {"data": {"link": row}}

    def _iso(value: Any) -> str | None:
        return value.isoformat() if value else None

    def _mcp_payload() -> dict[str, Any]:
        from vibesynergy.mcp.scopes import COACH_SCOPES, SCOPE_LABELS, SCOPES

        rows = mcp_oauth.list_clients(rt.engine)
        for row in rows:
            for key in ("created", "approved", "revoked", "last_used"):
                row[key] = _iso(row[key])
        tokens = mcp_oauth.list_personal_access_tokens(rt.engine)
        for row in tokens:
            for key in ("created", "last_used", "expires_at", "revoked"):
                row[key] = _iso(row[key])
        names: dict[str, str] = {}
        for row in rows:
            label = row.get("display_name") or row.get("name")
            if label:
                names[f"client:{row['client_id']}"] = label
        for row in tokens:
            names[f"client:pat:{row['id']}"] = row["display_name"] or row["name"]
        # The role of each connection among the AI coaches (#118).
        from vibesynergy.mcp import roles

        found = roles.stored(rt.engine)
        # May the app apply plan changes the athlete agreed to in the chat (#319)?
        from vibesynergy.query import chat_approval

        chat = chat_approval.all_enabled(rt.engine)
        from vibesynergy.query import media_rights

        for row in rows:
            row["role"] = roles.role_of(rt.engine, row["client_id"], found)
            row["chat_apply"] = row["client_id"] in chat
            # Photo and video rights (#624): granted now, and offered at the next approval.
            row["media"] = media_rights.media_of(row["scopes"])
            row["media_offered"] = media_rights.media_of(row["offered"])
        for row in tokens:
            row["role"] = roles.role_of(rt.engine, f"pat:{row['id']}", found)
            row["chat_apply"] = f"pat:{row['id']}" in chat
            row["media"] = media_rights.media_of(row["scopes"])
        store = SecretStore(settings.secrets_dir, "mcp")
        return {
            "clients": rows,
            "tokens": tokens,
            "names": names,
            "roles": [
                {
                    "id": role,
                    "label": roles.ROLE_LABELS[role],
                    "explanation": roles.ROLE_EXPLANATIONS[role],
                }
                for role in roles.ROLES
            ],
            "runner": {
                "client_id": roles.RUNNER_CLIENT,
                "role": roles.role_of(rt.engine, roles.RUNNER_CLIENT, found),
            },
            "passphrase_set": bool(store.get("passphrase")),
            # With a portal account, apps are approved by signing in with it (#298).
            "account": auth.account(rt.engine) is not None,
            "confirm": auth.confirm_method(rt.engine, auth_gate.auth_required(rt.settings)),
            "scopes": [{"id": scope, "label": SCOPE_LABELS[scope]} for scope in SCOPES],
            "coach_scopes": list(COACH_SCOPES),
            "mcp_url": (f"{settings.public_url}/mcp" if settings.public_url else None),
        }

    @router.get("/mcp_clients")
    def mcp_clients() -> dict[str, Any]:
        return {"data": _mcp_payload()}

    @router.post("/mcp_clients/revoke")
    def revoke(request: RevokeRequest) -> dict[str, Any]:
        if not mcp_oauth.revoke_client(rt.engine, request.client_id):
            raise ValueError("No active app with that id.")
        return {"data": _mcp_payload()}

    @router.post("/mcp_clients/rename")
    def rename_client(request: ClientRename) -> dict[str, Any]:
        if not mcp_oauth.rename_oauth_client(rt.engine, request.client_id, request.display_name):
            raise ValueError("No app with that id.")
        return {"data": _mcp_payload()}

    @router.post("/mcp/role")
    def set_role(request: RoleRequest) -> dict[str, Any]:
        """The role of one connection among the AI coaches (#118). ``client_id`` is an
        app's id, ``pat:<id>`` for a token, or ``coach-runner``."""
        from vibesynergy.mcp import roles

        known = {roles.RUNNER_CLIENT}
        known |= {row["client_id"] for row in mcp_oauth.list_clients(rt.engine)}
        known |= {f"pat:{row['id']}" for row in mcp_oauth.list_personal_access_tokens(rt.engine)}
        if request.client_id not in known:
            raise ValueError("No app or token with that id.")
        roles.set_role(rt.engine, request.client_id, request.role)
        return {"data": _mcp_payload()}

    @router.post("/mcp/chat_apply")
    def set_chat_apply(request: ChatApplyRequest) -> dict[str, Any]:
        """Per app (#319): may it apply plan changes the athlete agreed to in the chat? Off
        by default. Only here, in the athlete's own portal: no MCP tool switches it. The
        change is in the audit log (``coach.chat_apply.set``)."""
        from vibesynergy.query import chat_approval

        known = {row["client_id"] for row in mcp_oauth.list_clients(rt.engine)}
        known |= {f"pat:{row['id']}" for row in mcp_oauth.list_personal_access_tokens(rt.engine)}
        if request.client_id not in known:
            raise ValueError("No app or token with that id.")
        chat_approval.set_enabled(rt.engine, request.client_id, request.on)
        return {"data": _mcp_payload()}

    @router.post("/mcp/media_rights")
    def set_media_right(request: MediaRightRequest, http: Request) -> dict[str, Any]:
        """Switch one photo and video right of one connection (#624): ``media.read``,
        ``media.write`` or ``media.delete``. Taking a right away works at once, also for
        tokens already issued. Giving one needs the same confirmation as a new token; for an
        app it only lets the app ask for it at its next approval (no live token widens).
        The scope change is in the audit log, with the connection."""
        from vibesynergy.query import media_rights

        if request.scope not in media_rights.MEDIA_SCOPES:
            raise ValueError("Unknown photo and video right.")
        if request.on:
            confirm_access(request.passphrase, "media_right", http)
        change = {"add": [request.scope]} if request.on else {"remove": [request.scope]}
        if request.client_id.startswith("pat:"):
            tokens = {row["id"]: row for row in mcp_oauth.list_personal_access_tokens(rt.engine)}
            token = tokens.get(request.client_id.removeprefix("pat:"))
            if token is None or token["revoked"]:
                raise ValueError("No active token with that id.")
            mcp_oauth.update_personal_access_token_scopes(rt.engine, token["name"], **change)
        else:
            mcp_oauth.update_oauth_client_scopes(rt.engine, request.client_id, **change)
        return {"data": _mcp_payload()}

    @router.get("/mcp/media_activity")
    def media_activity(client_id: str, limit: int = 40) -> dict[str, Any]:
        """What one connection did with photos and videos, and when its rights changed."""
        from vibesynergy.query import media_rights

        return {"data": {"events": media_rights.activity(rt.engine, client_id, limit=limit)}}

    @router.get("/mcp/pats")
    def list_pats() -> dict[str, Any]:
        return {"data": _mcp_payload()}

    # Wrong passphrases on access-granting Settings writes: the same rule as the app
    # approve page (5 per 15 minutes), counted for the portal as one key.
    limiter = mcp_oauth.PassphraseLimiter()

    def confirm_access(secret: str, action: str, http: Request) -> None:
        """The check before a step that lets an app in: the portal password again (with the
        login's own brake), being logged in, or the passphrase while there is no account."""
        method = auth.confirm_method(rt.engine, auth_gate.auth_required(rt.settings))
        if method == "none":
            return
        if method == "password":
            from vibesynergy.portal.auth_api import recheck_password

            if refusal := recheck_password(rt, http, secret):
                _audit_portal("portal.password.denied", {"action": action})
                raise ValueError(refusal.error)
            return
        confirm_passphrase(secret, action)

    def confirm_passphrase(passphrase: str, action: str) -> None:
        store = SecretStore(settings.secrets_dir, "mcp")
        if not store.get("passphrase"):
            raise ValueError("Set the coach passphrase first.")
        if limiter.locked("portal"):
            _audit_portal("portal.passphrase.locked", {"action": action})
            raise ValueError("Too many wrong attempts. Try again in 15 minutes.")
        if not mcp_oauth.check_passphrase(store, passphrase):
            limiter.fail("portal")
            _audit_portal("portal.passphrase.denied", {"action": action})
            raise ValueError("The passphrase does not match.")

    def _audit_portal(action: str, detail: dict[str, Any]) -> None:
        with rt.engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(), actor="portal", action=action, detail=detail
                )
            )

    @router.post("/settings/update")
    def update_now(request: UpdateBody, http: Request) -> dict[str, Any]:
        """Settings → System → Update now. With the portal login on, being logged in is
        enough (the login gate lets nobody else reach this); without a login it asks the
        account's password (or the coach passphrase while there is no account), because
        then anyone who reaches the portal could start it."""
        from vibesynergy.query import about

        if not auth_gate.auth_required(rt.settings):
            confirm_access(request.passphrase, "update", http)
        started = about.start_update(rt)
        _audit_portal("portal.update.start", started)
        return {"data": started}

    @router.post("/mcp/pats")
    def create_pat(request: PatCreate, http: Request) -> dict[str, Any]:
        from sqlalchemy.exc import IntegrityError

        confirm_access(request.passphrase, "create_pat", http)
        try:
            token = mcp_oauth.create_personal_access_token(
                rt.engine,
                request.name,
                scopes=request.scopes,
                days=request.days,
                display_name=request.display_name,
            )
        except IntegrityError as exc:
            raise ValueError("That name is already used.") from exc
        alerts.note_athlete_resolved(settings, kind="token")  # the new token answers the warning
        payload = _mcp_payload()
        # The secret is in this response only. Later reads show the prefix.
        payload["token"] = token
        return {"data": payload}

    @router.post("/mcp/pats/revoke")
    def revoke_pat(request: PatId) -> dict[str, Any]:
        if not mcp_oauth.revoke_personal_access_token(rt.engine, request.id):
            raise ValueError("No active token with that id.")
        alerts.note_athlete_resolved(settings, kind="token", key=f"token:{request.id}")
        return {"data": _mcp_payload()}

    @router.post("/mcp/passphrase")
    def set_mcp_passphrase(request: PassphraseBody) -> dict[str, Any]:
        store = SecretStore(settings.secrets_dir, "mcp")
        if store.get("passphrase"):
            if limiter.locked("portal"):
                raise ValueError("Too many wrong attempts. Try again in 15 minutes.")
            if not (request.current and mcp_oauth.check_passphrase(store, request.current)):
                limiter.fail("portal")
                _audit_portal("portal.passphrase.denied", {"action": "change_passphrase"})
                raise ValueError("The current passphrase does not match.")
        mcp_oauth.set_passphrase(store, request.new)
        return {"data": {"set": True}}

    @router.get("/mcp/passphrase")
    def passphrase_status() -> dict[str, Any]:
        store = SecretStore(settings.secrets_dir, "mcp")
        return {"data": {"set": bool(store.get("passphrase"))}}

    @router.get("/mcp/activity")
    def mcp_activity(client_id: str | None = None, limit: int = 80) -> dict[str, Any]:
        from sqlalchemy import select

        capped = min(max(limit, 1), 200)
        query = (
            select(audit_log)
            .where(audit_log.c.actor == "mcp")
            .order_by(audit_log.c.id.desc())
            .limit(capped)
        )
        if client_id:
            query = query.where(audit_log.c.client_id == client_id)
        with rt.engine.connect() as conn:
            rows = conn.execute(query).all()
        events = [
            {
                "id": row.id,
                "at": _iso(row.at),
                "client_id": row.client_id,
                "author": row.author,
                "action": row.action,
                "scope": row.scope,
                "target": row.target,
                "outcome": row.outcome,
            }
            for row in rows
        ]
        if not client_id:
            events = sorted(events + _access_ended(), key=lambda e: e["at"] or "", reverse=True)[
                :capped
            ]
        return {"data": {"events": events}}

    def _access_ended() -> list[dict[str, Any]]:
        """When an app, a token or a share link stopped working, read from their own rows.
        The lists show only what still has access; this is where the history lives."""
        now = utc_now()
        out: list[dict[str, Any]] = []

        def add(kind: str, ident: str, name: str, at: Any) -> None:
            when = at if isinstance(at, str) else _iso(at)
            out.append({"id": f"{kind}:{ident}", "at": when, "action": kind, "author": name})

        for row in mcp_oauth.list_clients(rt.engine):
            if row["revoked"]:
                name = row["display_name"] or row["name"] or row["client_id"]
                add("access.app_revoked", row["client_id"], name, row["revoked"])
        for row in mcp_oauth.list_personal_access_tokens(rt.engine):
            name = row["display_name"] or row["name"]
            if row["revoked"]:
                add("access.token_revoked", row["id"], name, row["revoked"])
            elif row["expires_at"] and row["expires_at"] <= now:
                add("access.token_expired", row["id"], name, row["expires_at"])
        for link in share.list_links(rt.engine):
            if link["state"] == "revoked":
                add("access.link_revoked", link["id"], link["title"], link["revoked_at"])
            elif link["state"] == "expired":
                add("access.link_expired", link["id"], link["title"], link["expires_at"])
        return out

    return router


def _account_name(account: Any) -> str | None:
    if not isinstance(account, dict):
        return None
    for key in ("name", "email", "username"):
        value = account.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _threshold_summary(engine) -> dict[str, Any]:
    run = thresholds.current_values(engine).get("run") or {}

    def pick(metric: str, *, per_minute: bool = False) -> dict[str, Any] | None:
        row = run.get(metric)
        if not row:
            return None
        if per_minute:  # this form asks for minutes per km
            return {"value": round(row["value"] / 60, 2), "unit": "min/km", "sport": "run"}
        return {"value": row["value"], "unit": row["unit"], "sport": "run"}

    return {"lthr": pick("lthr"), "threshold_pace": pick("threshold_pace", per_minute=True)}


# Settings tab that holds each config field the running service only reads at start, so
# the portal shows the restart notice only where a saved change still waits for a restart.
RESTART_TABS: dict[str, tuple[str, ...]] = {
    "timezone": ("system",),
    "units": ("system",),
    "temperature": ("system",),
    "wind": ("system",),
    "athlete": ("training",),  # Training → Zones & thresholds, "About you"
    "sources": ("sources",),  # datasets live on the source cards
    "schedule": ("sources", "system"),  # per source on its card; service checks in System
    "portal": ("system",),
    "best_source": ("system",),
    "mail": ("alerts",),
    "alerts": ("alerts",),
    "dropfolder": ("system",),
    "server": ("system",),  # Settings → System → Addresses (#231)
}


def restart_tabs(running, on_disk) -> list[str]:
    """Settings tabs with a saved change that applies after the next restart."""
    tabs = {
        tab
        for field, owners in RESTART_TABS.items()
        if getattr(running, field) != getattr(on_disk, field)
        for tab in owners
    }
    return sorted(tabs)


def _differs(running, on_disk) -> bool:
    fields = (
        "timezone",
        "units",
        "temperature",
        "wind",
        "athlete",
        "sources",
        "schedule",
        "portal",
        "best_source",
        "mail",
        "alerts",
        "dropfolder",
        "server",
    )
    return any(getattr(running, f) != getattr(on_disk, f) for f in fields)
