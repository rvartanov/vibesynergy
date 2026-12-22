"""Configuration: one TOML file plus environment overrides.

Lookup order for the config file: ``VIBESYNERGY_CONFIG``, then
``$XDG_CONFIG_HOME/vibesynergy/config.toml`` (default ``~/.config/vibesynergy/config.toml``).
The data directory comes from ``VIBESYNERGY_DATA_DIR``, then ``[paths] data_dir`` in the file,
then ``$XDG_DATA_HOME/vibesynergy`` (default ``~/.local/share/vibesynergy``).
"""

from __future__ import annotations

import copy
import logging
import os
import re
import threading
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

log = logging.getLogger(__name__)
_AI_WARNED = False
_SECRET_URL_WARNED = False
# Sources that no longer exist. Old config sections, sync state rows and queued jobs that
# still name them are ignored rather than reported as problems.
RETIRED_SOURCES = frozenset({"icloud"})
_RETIRED_SOURCES_WARNED: set[tuple[str, str]] = set()  # (config table, source id)

UNITS = ("metric", "imperial")
DEFAULT_PORTAL_PORT = 8447  # [portal] port when the config does not set one
DEFAULT_SERVICE_PORT = 8448  # [server] port (API, webhooks, MCP) when the config does not set one
DEFAULT_CALENDAR_LOOKAHEAD_MONTHS = 12
MAX_CALENDAR_LOOKAHEAD_MONTHS = 60


class ConfigError(Exception):
    """The configuration file is missing values or contains invalid ones."""


@dataclass(frozen=True)
class Settings:
    config_path: Path
    data_dir: Path
    timezone: str = "UTC"
    units: str = "metric"
    temperature: str = "c"  # [user] temperature: c | f (weather and temperatures shown)
    wind: str = "kmh"  # [user] wind: kmh | ms | kn | bft
    # [user] sex / max_hr / resting_hr: for the HR training load (TRIMP); optional.
    athlete: dict[str, Any] = field(default_factory=dict)
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    server: dict[str, Any] = field(default_factory=dict)
    schedule: dict[str, Any] = field(default_factory=dict)
    portal: dict[str, Any] = field(default_factory=dict)
    best_source: dict[str, list[str]] = field(default_factory=dict)
    mail: dict[str, Any] = field(default_factory=dict)  # [mail]: smtp_*, imap_*, username
    alerts: dict[str, Any] = field(default_factory=dict)  # [alerts]: enabled, email_to
    dropfolder: dict[str, Any] = field(default_factory=dict)  # [dropfolder]: dir
    publication: dict[str, Any] = field(default_factory=dict)
    calendar: dict[str, Any] = field(default_factory=dict)  # [calendar]: lookahead_months
    bugs: dict[str, Any] = field(default_factory=dict)  # [bugs]: repo (owner/name) for new issues
    # [coach_runner]: defaults for the API coach (docs/COACH_RUNNER.md); the portal's
    # switch and cap override them. Off unless switched on in the portal.
    coach_runner: dict[str, Any] = field(default_factory=dict)
    # [knowledge]: private_markers, the install's own personal words (names, places, races)
    # the knowledge-base lint flags in product articles (#331). Never kept in the repository.
    knowledge: dict[str, Any] = field(default_factory=dict)
    # [routing]: url of a self-hosted BRouter for loop routes (#315). Off without it.
    routing: dict[str, Any] = field(default_factory=dict)

    @property
    def public_url(self) -> str | None:
        """Base URL of the public gateway (Tailscale Funnel), e.g. https://server.x.ts.net.
        OAuth redirects and webhooks are served under ``<public_url>/vibesynergy/``."""
        url = self.server.get("public_url")
        return str(url).rstrip("/") if url else None

    @property
    def service_port(self) -> int:
        """Port of the service (API, webhooks, MCP): ``[server] port``. The one place that
        knows the default; ``serve`` and the local MCP address both read it from here."""
        return int(self.server.get("port", DEFAULT_SERVICE_PORT))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "vibesynergy.sqlite"

    @property
    def blob_dir(self) -> Path:
        return self.data_dir / "blobs"

    @property
    def parquet_dir(self) -> Path:
        return self.data_dir / "parquet"

    @property
    def secrets_dir(self) -> Path:
        return self.config_path.parent / "secrets"

    def source_config(self, source_id: str) -> dict[str, Any]:
        return self.sources.get(source_id, {})

    def source_enabled(self, source_id: str) -> bool:
        return bool(self.source_config(source_id).get("enabled", False))


def _xdg(var: str, fallback: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / fallback)


def default_config_path() -> Path:
    env = os.environ.get("VIBESYNERGY_CONFIG")
    return (
        Path(env).expanduser()
        if env
        else _xdg("XDG_CONFIG_HOME", ".config") / "vibesynergy" / "config.toml"
    )


def load_settings(config_path: Path | None = None) -> Settings:
    path = config_path or default_config_path()
    try:
        raw = tomllib.loads(path.read_text()) if path.exists() else {}
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    paths = raw.get("paths", {})
    user = _without_retired(dict(raw.get("user", {})), "user")
    data_dir = (
        os.environ.get("VIBESYNERGY_DATA_DIR")
        or paths.get("data_dir")
        or _xdg("XDG_DATA_HOME", ".local/share") / "vibesynergy"
    )
    sources, schedule = dict(raw.get("sources", {})), dict(raw.get("schedule", {}))
    # Retired sources (the calendar source that was "icloud" is now "caldav"): their old
    # sections are ignored, with one warning.
    for table, name in ((sources, "sources"), (schedule, "schedule")):
        for retired in RETIRED_SOURCES & table.keys():
            table.pop(retired)
            if (name, retired) not in _RETIRED_SOURCES_WARNED:
                _RETIRED_SOURCES_WARNED.add((name, retired))
                log.warning(
                    "[%s] %s is ignored; that source has been removed (calendars use caldav, "
                    "set up in the portal under Settings → Sources → Calendar)",
                    name,
                    retired,
                )
    if "ai" in raw or raw.get("portal", {}).get("legacy_ai"):
        global _AI_WARNED
        if not _AI_WARNED:
            _AI_WARNED = True
            log.warning("[ai] settings are ignored; the internal coach has been removed")
    if "mcp_secret_url" in raw.get("server", {}):
        global _SECRET_URL_WARNED
        if not _SECRET_URL_WARNED:
            _SECRET_URL_WARNED = True
            log.warning(
                "[server] mcp_secret_url is ignored; the secret-link MCP address has been "
                "removed (use OAuth or a personal access token at /mcp)"
            )
    publication = migrate_publication(
        _without_retired(dict(raw.get("publication", {})), "publication")
    )
    _without_retired(dict(raw.get("coach", {})), "coach")  # nothing else lives in [coach]
    settings = Settings(
        config_path=path,
        data_dir=Path(data_dir).expanduser(),
        timezone=user.get("timezone", "UTC"),
        units=user.get("units", "metric"),
        temperature=user.get("temperature") or ("f" if user.get("units") == "imperial" else "c"),
        wind=user.get("wind", "kmh"),
        athlete={k: user[k] for k in ("sex", "max_hr", "resting_hr", "birth_date") if k in user},
        sources=sources,
        server=raw.get("server", {}),
        schedule=schedule,
        portal=raw.get("portal", {}),
        best_source=raw.get("best_source", {}),
        mail=raw.get("mail", {}),
        alerts=_without_retired(dict(raw.get("alerts", {})), "alerts"),
        dropfolder=raw.get("dropfolder", {}),
        publication=publication,
        calendar=raw.get("calendar") or {},
        bugs=raw.get("bugs") or {},
        coach_runner=raw.get("coach_runner") or {},
        knowledge=raw.get("knowledge") or {},
        routing=raw.get("routing") or {},
    )
    _validate(settings)
    return settings


# Keys nothing reads any more. An old config file still loads: each key is dropped with
# one warning per process.
RETIRED_KEYS = {
    # The AI insight section left publication with the internal coach; intervals.icu takes
    # no part in description sync any more (#114, #175).
    "publication": ("insight_enabled", "label_insight", "icu_description_enabled"),
    # The WhatsApp alert channel and its local bridge were removed on 31-10-2026.
    "alerts": ("whatsapp_phone", "whatsapp_bridge"),
    # VibeSynergy no longer adds approved workouts to Garmin.
    "coach": ("workout_push_enabled",),
    # Fitness is VibeSynergy's own calculation only; intervals.icu's is no longer read.
    "user": ("load_source",),
}
_RETIRED_KEYS_WARNED: set[str] = set()  # "[section] key"

# Where publishing writes (#175): Settings → Publishing and sync → "Publish to".
PUBLICATION_TARGETS = ("strava", "garmin")
# Keys an older config used that now mean something else: read once, saved the new way.
MIGRATED_PUBLICATION_KEYS = ("garmin_mirror_enabled",)


def migrate_publication(table: dict[str, Any]) -> dict[str, Any]:
    """``garmin_mirror_enabled`` (the old "Copy the Strava text to Garmin too") became the
    Garmin target under "Publish to" (#175). A file that still has it loads as
    ``targets``; the next save from the portal writes ``targets`` and drops the old key."""
    if "garmin_mirror_enabled" not in table:
        return table
    mirror = table.pop("garmin_mirror_enabled")
    if not isinstance(mirror, bool):
        raise ConfigError("[publication] garmin_mirror_enabled must be true or false")
    if "targets" not in table:
        table["targets"] = ["strava", "garmin"] if mirror else ["strava"]
    return table


# [publication] per config file, with the file's stamp when it was read (#203): the scheduler
# asks for it on every tick, and the publishing code on every workout.
_PUBLICATION_CACHE: dict[Path, tuple[tuple[int, int, int] | None, dict[str, Any]]] = {}
_PUBLICATION_LOCK = threading.Lock()
_SETTLE_NS = 2_000_000_000


def _file_stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def current_publication(path: Path) -> dict[str, Any]:
    """``[publication]`` as the config file holds it now. The file is read again only when
    it changed (time, size or inode); a portal save replaces the file and drops the entry
    too, so a saved setting counts on the next call. Each caller gets its own copy."""
    stamp = _file_stamp(path)
    with _PUBLICATION_LOCK:
        hit = _PUBLICATION_CACHE.get(path)
    # A file changed in the last moments may change again within the clock's resolution
    # with the same size (an edit in place): it is read again until it has settled.
    settled = stamp is None or time.time_ns() - stamp[0] > _SETTLE_NS
    if hit is None or hit[0] != stamp or not settled:
        hit = (stamp, load_settings(path).publication)
        with _PUBLICATION_LOCK:
            _PUBLICATION_CACHE[path] = hit
    return copy.deepcopy(hit[1])


def forget_publication(path: Path) -> None:
    """Read ``[publication]`` from disk on the next ``current_publication`` call."""
    with _PUBLICATION_LOCK:
        _PUBLICATION_CACHE.pop(path, None)


def publication_targets(publication: dict[str, Any]) -> list[str]:
    """Where a published workout goes, Strava first: both unless the file says otherwise."""
    chosen = publication.get("targets", list(PUBLICATION_TARGETS))
    return [t for t in PUBLICATION_TARGETS if t in chosen]


def _without_retired(table: dict[str, Any], section: str) -> dict[str, Any]:
    for key in RETIRED_KEYS.get(section, ()):
        if key in table:
            table.pop(key)
            name = f"[{section}] {key}"
            if name not in _RETIRED_KEYS_WARNED:
                _RETIRED_KEYS_WARNED.add(name)
                log.warning("%s is ignored; nothing uses it any more", name)
    return table


def _validate(settings: Settings) -> None:
    if not isinstance(settings.publication.get("auto_publish", False), bool):
        raise ConfigError("[publication] auto_publish must be true or false")
    since = settings.publication.get("auto_publish_since")
    if since is not None:
        try:
            datetime.fromisoformat(str(since))
        except ValueError as exc:
            raise ConfigError("[publication] auto_publish_since must be an ISO time") from exc
    named = settings.publication.get("auto_name_since")
    if named is not None:
        try:
            datetime.fromisoformat(str(named))
        except ValueError as exc:
            raise ConfigError("[publication] auto_name_since must be an ISO time") from exc
    if settings.publication.get("language", "nl") not in ("en", "nl"):
        raise ConfigError("[publication] language must be en or nl")
    from vibesynergy.query.publication_plugins import THEMES

    targets = settings.publication.get("targets", list(PUBLICATION_TARGETS))
    if (
        not isinstance(targets, list)
        or not targets
        or any(t not in PUBLICATION_TARGETS for t in targets)
        or len(set(targets)) != len(targets)
    ):
        raise ConfigError("[publication] targets must name strava and/or garmin")
    for key in ("quote_enabled", "weather_enabled", "text_sync_enabled", "auto_name_enabled"):
        if not isinstance(settings.publication.get(key, True), bool):
            raise ConfigError(f"[publication] {key} must be true or false")
    themes = settings.publication.get("quote_themes", list(THEMES))
    if not isinstance(themes, list) or any(t not in THEMES for t in themes):
        raise ConfigError("[publication] quote_themes contains an unknown theme")
    from vibesynergy.query.publication_plugins import COLLECTIONS

    sources = settings.publication.get("quote_sources", list(COLLECTIONS))
    if not isinstance(sources, list) or any(x not in COLLECTIONS for x in sources):
        raise ConfigError("[publication] quote_sources contains an unknown source")
    from vibesynergy.query.publication_plugins import PROVIDERS

    providers = settings.publication.get("quote_providers", list(PROVIDERS))
    if not isinstance(providers, list) or any(x not in PROVIDERS for x in providers):
        raise ConfigError("[publication] quote_providers contains an unknown provider")
    from vibesynergy.query.publication_format import (
        validate_label,
    )

    for key in ("label_stats", "label_quote"):
        if key in settings.publication:
            validate_label(key, settings.publication[key])
    try:
        ZoneInfo(settings.timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"unknown timezone {settings.timezone!r}") from exc
    if settings.units not in UNITS:
        raise ConfigError(f"units must be one of {UNITS}, got {settings.units!r}")
    from vibesynergy.core.weather_units import TEMPERATURES, WINDS

    if settings.temperature not in TEMPERATURES:
        raise ConfigError(f"[user] temperature must be one of {TEMPERATURES}")
    if settings.wind not in WINDS:
        raise ConfigError(f"[user] wind must be one of {WINDS}")
    sex = settings.athlete.get("sex")
    if sex is not None and sex not in ("male", "female"):
        raise ConfigError(f"[user] sex must be male or female, got {sex!r}")
    for key in ("max_hr", "resting_hr"):
        value = settings.athlete.get(key)
        if value is not None and not (isinstance(value, int | float) and 25 <= value <= 250):
            raise ConfigError(f"[user] {key} must be a heart rate in bpm, got {value!r}")
    if "birth_date" in settings.athlete:
        settings.athlete["birth_date"] = _birth_date(settings.athlete["birth_date"])
    security = settings.mail.get("smtp_security")
    if security is not None and security not in ("starttls", "ssl", "none"):
        raise ConfigError("[mail] smtp_security must be starttls, ssl or none")
    for key in ("smtp_port", "imap_port"):
        port = settings.mail.get(key)
        if port is not None and not (isinstance(port, int) and 0 < port < 65536):
            raise ConfigError(f"[mail] {key} must be a port number")
    url = settings.server.get("public_url")
    if url and not str(url).startswith("https://"):
        raise ConfigError("[server] public_url must start with https://")
    _check_addresses(settings.server)
    quota = settings.server.get("media_upload_quota_mb")
    if quota is not None and (
        isinstance(quota, bool) or not isinstance(quota, (int, float)) or quota <= 0
    ):
        raise ConfigError("[server] media_upload_quota_mb must be a number above 0")
    service_port = settings.server.get("port", DEFAULT_SERVICE_PORT)
    if not isinstance(service_port, int) or not 0 < service_port < 65536:
        raise ConfigError(f"[server] port must be a port number, got {service_port!r}")
    port = settings.portal.get("port", DEFAULT_PORTAL_PORT)
    if not isinstance(port, int) or not 0 < port < 65536:
        raise ConfigError(f"[portal] port must be a port number, got {port!r}")
    rp_id = settings.portal.get("passkey_rp_id")
    if rp_id is not None and not (
        isinstance(rp_id, str) and _HOSTNAME.fullmatch(rp_id.strip().lower().rstrip("."))
    ):
        # Passkeys for every name under one domain (#405); the browser refuses a shared
        # suffix such as ts.net itself.
        raise ConfigError('[portal] passkey_rp_id must be a domain name, e.g. "example.org"')
    for source_id, cfg in settings.sources.items():
        if not isinstance(cfg, dict):
            raise ConfigError(f"[sources.{source_id}] must be a table")
    caldav = settings.source_config("caldav")
    target = caldav.get("garmin_target_calendar")
    if target is not None:
        calendars = caldav.get("calendars", [])
        if (
            not isinstance(target, str)
            or not isinstance(calendars, list)
            or target not in {item.get("url") for item in calendars if isinstance(item, dict)}
        ):
            raise ConfigError("[sources.caldav] Garmin target must be a selected calendar")
    mirror = caldav.get("mirror_enabled", False)
    if not isinstance(mirror, bool):
        raise ConfigError("[sources.caldav] mirror_enabled must be true or false")
    if mirror and not target:
        raise ConfigError("[sources.caldav] copying Garmin workouts needs a selected calendar")
    if not isinstance(settings.calendar, dict):
        raise ConfigError("[calendar] must be a table")
    if not isinstance(settings.coach_runner, dict):
        raise ConfigError("[coach_runner] must be a table")
    for key in ("monthly_cap_usd", "max_turns", "max_output_tokens"):
        value = settings.coach_runner.get(key)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int | float) or value <= 0
        ):
            raise ConfigError(f"[coach_runner] {key} must be a positive number")
    # The replan task (#229 phase 3): off unless switched on.
    if not isinstance(settings.coach_runner.get("replan", False), bool):
        raise ConfigError("[coach_runner] replan must be true or false")
    # Bundled once a day with the evening report (AI cost part B): on unless switched off.
    for key in ("insight_batch", "replan_batch"):
        if not isinstance(settings.coach_runner.get(key, True), bool):
            raise ConfigError(f"[coach_runner] {key} must be true or false")
    per_day = settings.coach_runner.get("replans_per_day")
    if per_day is not None and (isinstance(per_day, bool) or not isinstance(per_day, int)):
        raise ConfigError("[coach_runner] replans_per_day must be a whole number")
    calendar_lookahead_months(settings)
    if not isinstance(settings.routing, dict):
        raise ConfigError("[routing] must be a table")
    router = settings.routing.get("url")
    if router and not (isinstance(router, str) and router.startswith(("http://", "https://"))):
        raise ConfigError("[routing] url must start with http:// or https://")
    if not isinstance(settings.knowledge, dict):
        raise ConfigError("[knowledge] must be a table")
    markers = settings.knowledge.get("private_markers", [])
    if not isinstance(markers, list) or not all(isinstance(m, str) for m in markers):
        raise ConfigError("[knowledge] private_markers must be a list of words")


def calendar_lookahead_months(settings: Settings) -> int:
    """How many months ahead Garmin and CalDAV calendar sync read. Default is one year."""
    if "lookahead_months" not in settings.calendar:
        return DEFAULT_CALENDAR_LOOKAHEAD_MONTHS
    value = settings.calendar["lookahead_months"]
    if type(value) is not int or not 1 <= value <= MAX_CALENDAR_LOOKAHEAD_MONTHS:
        raise ConfigError(
            "[calendar] lookahead_months must be a whole number of months from 1 to "
            f"{MAX_CALENDAR_LOOKAHEAD_MONTHS}"
        )
    return value


def detect_timezone() -> str:
    """Best-effort IANA name of the host's time zone."""
    if tz := os.environ.get("TZ"):
        return tz.lstrip(":")
    localtime = Path("/etc/localtime")
    if localtime.is_symlink():
        target = str(localtime.resolve())
        if "zoneinfo/" in target:
            return target.split("zoneinfo/", 1)[1]
    etc_tz = Path("/etc/timezone")
    if etc_tz.exists():
        return etc_tz.read_text().strip() or "UTC"
    return "UTC"


_HOSTNAME = re.compile(
    r"(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]"
)


# [server] share_links (#231): which address new share links start with.
SHARE_LINK_BASES = ("public", "own")


def _check_addresses(server: dict[str, Any]) -> None:
    """[server] canonical_url, aliases and redirect_aliases (#117)."""
    from urllib.parse import urlsplit

    url = server.get("canonical_url")
    if url is not None:
        parts = urlsplit(str(url).strip())
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.path.strip("/")
            or parts.query
            or parts.fragment
        ):
            raise ConfigError(
                "[server] canonical_url must be an https address without a path, "
                'e.g. "https://app.example.org"'
            )
    names = server.get("aliases")
    if names is not None and (
        not isinstance(names, list)
        or not all(
            isinstance(n, str) and _HOSTNAME.fullmatch(n.strip().lower().rstrip(".")) for n in names
        )
    ):
        raise ConfigError(
            '[server] aliases must be a list of host names, e.g. ["box.example.ts.net"]'
        )
    redirect = server.get("redirect_aliases")
    if redirect is not None and not isinstance(redirect, bool):
        raise ConfigError("[server] redirect_aliases must be true or false")
    proxies = server.get("trusted_proxies")
    if proxies is not None:
        from vibesynergy.core.client_ip import parse_networks

        try:
            if not isinstance(proxies, list):
                raise ValueError("not a list")
            parse_networks(proxies)
        except ValueError:
            raise ConfigError(
                '[server] trusted_proxies must be a list of address ranges, e.g. ["127.0.0.1/32", '
                '"::1/128", "192.0.2.0/24"]'
            ) from None
    if server.get("share_links") not in (None, *SHARE_LINK_BASES):
        raise ConfigError('[server] share_links must be "public" or "own"')


DEFAULT_CONFIG = """\
# VibeSynergy configuration.

[paths]
# data_dir = "~/.local/share/vibesynergy"

[user]
timezone = "{timezone}"
units = "metric"   # metric | imperial
# temperature = "c" # c | f; default f with imperial units
# wind = "kmh"      # kmh | ms | kn (knots) | bft (Beaufort) | mph
# The portal's Settings → System → Localisation (a region and custom parts) overrides units,
# temperature and wind once it is chosen there.
# For the heart-rate training load (TRIMP), all optional: sex = "male" | "female" (Banister's
# weighting; male when unset), max_hr and resting_hr in bpm (default: the highest max HR in
# your heart-rate zones and your median resting HR).
# sex = "male"

[server]
# Public address of this machine (Tailscale Funnel); needed for Withings/Strava login
# and for instant updates (webhooks). Example: "https://server.example.ts.net"
# public_url = ""
# The app's own address for every link VibeSynergy shows or sends (mail, notices, push).
# Default: the first domain in [portal] hosts, else the tailnet name on the portal port.
# canonical_url = "https://app.example.org"
# Other names the portal answers on (aliases); links still use canonical_url.
# aliases = ["server.example.ts.net"]
# Send portal pages opened on an alias to canonical_url (default false).
# redirect_aliases = false
# The address new share links start with: "public" (public_url, the default) or "own"
# (canonical_url). Both addresses serve every link; this only picks the one shown.
# share_links = "public"
# How many MB of photos and videos one AI app connection may upload in 24 hours (default 1024).
# media_upload_quota_mb = 1024

# Sources are disabled until enabled here. Each source documents its own options.
# See docs/SOURCES.md. To try VibeSynergy without any account, enable the demo source
# (synthetic data) and run `vibesynergy sync`.
# [sources.demo]
# enabled = true
#
# [sources.garmin]
# enabled = true

# How far ahead the Garmin training calendar and selected CalDAV calendars are read.
# 12 months is one year. A race further out waits until it falls inside this horizon.
# [calendar]
# lookahead_months = 12
"""


def write_default_config(path: Path, timezone: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DEFAULT_CONFIG.format(timezone=timezone))


def _birth_date(value: object) -> str:
    """[user] birth_date as ISO text. TOML may give a date or a string."""
    from datetime import date

    try:
        day = value if isinstance(value, date) else date.fromisoformat(str(value))
    except ValueError as exc:
        raise ConfigError(f"[user] birth_date must be a date (YYYY-MM-DD), got {value!r}") from exc
    if not (date(1900, 1, 1) <= day <= date.today()):
        raise ConfigError(f"[user] birth_date must be a past date, got {value!r}")
    return day.isoformat()
