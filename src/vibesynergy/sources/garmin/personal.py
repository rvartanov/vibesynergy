"""The athlete's own key for Garmin's official Personal API (#907): storage and session.

The key lives in the encrypted secret store (``secrets/garmin_personal/key.enc``). It is sent
to Garmin only, to exchange it for an access token of at most a day, and it is never logged,
returned or put in an error. The token stays in memory.

``connect`` gives the same ``garminconnect.Garmin`` object the normal connection uses, with
its requests going to the Personal API instead. That client only reads: anything but a GET is
refused here, before it leaves the machine.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from typing import Any

import requests

from vibesynergy.core.secrets import SecretError, SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.sources.http_timeout import DEFAULT_HTTP_TIMEOUT_SECONDS

log = logging.getLogger(__name__)

SOURCE_ID = "garmin_personal"
KEY = "key"
BASE = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
LONGEST_KEY_DAYS = 366
_TEXT = re.compile(r"[\x21-\x7e]{16,8192}")  # printable, no spaces: safe inside a header

UNREACHABLE = "Garmin could not be reached. Try again later."
REFUSED = "Garmin does not accept this key. Copy it again or make a new one."
BUSY = "Garmin asks to slow down. Try again in an hour."
OTHER = "This key belongs to another Garmin account than the one connected here."
CHANGED = "The key was changed or removed in the meantime. Save it again."


class GarminKeyError(ValueError):
    """Why the key could not be used, in words for the athlete. ``reason`` is ``refused``,
    ``rate_limit`` or ``failed``."""

    def __init__(self, message: str, reason: str = "refused") -> None:
        super().__init__(message)
        self.reason = reason


def store(secrets_dir: Path) -> SecretStore:
    return SecretStore(secrets_dir, SOURCE_ID)


@cache
def _warn_unreadable(name: str) -> None:
    log.warning("the Garmin backup's %s cannot be read; it counts as not set", name)


def read(secrets_dir: Path, name: str) -> dict[str, Any]:
    """A stored document, empty when there is none. An unreadable one (damaged, or without
    the installation's own key) stops only the backup; saving a key again repairs it."""
    try:
        return store(secrets_dir).get(name) or {}
    except (SecretError, OSError):
        _warn_unreadable(name)
        return {}


def token_for(key: str, timeout_s: float = DEFAULT_HTTP_TIMEOUT_SECONDS) -> str:
    """Exchange the key for an access token."""
    try:
        reply = requests.post(
            BASE + TOKEN_PATH,
            headers={"Authorization": f"ApiKey {key}", "User-Agent": "VibeSynergy"},
            timeout=timeout_s,
            allow_redirects=False,
        )
    except requests.RequestException:
        # Without the cause: its text can quote the request.
        raise GarminKeyError(UNREACHABLE, "failed") from None
    if reply.status_code == 429:
        raise GarminKeyError(BUSY, "rate_limit")
    if reply.status_code >= 500:
        raise GarminKeyError(UNREACHABLE, "failed")
    # Garmin answers with the token in plain text; take the usual JSON form as well.
    token = reply.text.strip().strip('"')
    if token.startswith("{"):
        try:
            token = str(json.loads(token).get("access_token") or "")
        except ValueError:
            token = ""
    own_error = reply.status_code in (400, 403) and reply.text.lstrip().startswith("{")
    if reply.status_code == 401 or own_error:
        raise GarminKeyError(REFUSED)
    if reply.status_code not in (200, 201) or not _TEXT.fullmatch(token) or token.count(".") != 2:
        # A block page, a redirect or a page in the token's place says nothing about the key.
        raise GarminKeyError(UNREACHABLE, "failed")
    return token


def _same_account(key: str, token: str, known: dict[str, date]) -> bool:
    """Whether the key's account has one of the ``known`` activities (Garmin's number and
    day) of the normal connection. Garmin gives a key no name to compare."""
    try:
        listed = _session(key, token=token).get_activities_by_date(
            min(known.values()).isoformat(), max(known.values()).isoformat()
        )
    except Exception:  # without the cause, as above
        raise GarminKeyError(UNREACHABLE, "failed") from None
    return any(str(row.get("activityId")) in known for row in listed or [])


def save(
    secrets_dir: Path,
    key: str,
    expires: date | None,
    today: date,
    known: dict[str, date] | None = None,
) -> None:
    """Check the key with Garmin and store it: Garmin accepts it, and it is of the account
    with the ``known`` activities. A refused key leaves the stored one alone, and one that was
    removed or replaced during the check stays so."""
    key = key.strip()
    if not _TEXT.fullmatch(key):
        raise GarminKeyError("Paste the whole key from Garmin.")
    if expires is None or not today < expires <= today + timedelta(days=LONGEST_KEY_DAYS):
        raise GarminKeyError("Enter the date the key ends, at most a year from now.")
    before = read(secrets_dir, KEY)
    token = token_for(key)
    if known and not _same_account(key, token, known):
        raise GarminKeyError(OTHER)
    secrets = store(secrets_dir)
    with secrets.lock(KEY):
        if read(secrets_dir, KEY) != before:
            raise GarminKeyError(CHANGED)
        secrets.set(
            KEY,
            {"api_key": key, "expires": expires.isoformat(), "saved_at": utc_now().isoformat()},
        )


def _client_class():
    from garminconnect.client import Client  # imported lazily: pulls in curl_cffi
    from garminconnect.exceptions import (
        GarminConnectAuthenticationError,
        GarminConnectConnectionError,
        GarminConnectTooManyRequestsError,
    )

    errors = {
        "refused": GarminConnectAuthenticationError,
        "rate_limit": GarminConnectTooManyRequestsError,
    }

    class PersonalClient(Client):
        """garminconnect's transport, with the key's own host, token and headers."""

        def __init__(self, key: str, timeout_s: float, token: str | None = None) -> None:
            super().__init__()
            self._connectapi = BASE
            self._personal_key = key
            self._timeout_s = timeout_s
            self.di_token = token

        def _refresh_session(self, *, raise_on_rejection: bool = False) -> None:
            """Called for the first request and after a 401 (the token lasts at most a day).
            A refused key always raises, whatever ``raise_on_rejection`` (garminconnect's own
            choice for its refresh token) says."""
            del raise_on_rejection
            try:
                self.di_token = token_for(self._personal_key, self._timeout_s)
            except GarminKeyError as exc:
                self.di_token = None
                raise errors.get(exc.reason, GarminConnectConnectionError)(str(exc)) from None

        def _token_expires_soon(self) -> bool:
            return False

        def get_api_headers(self) -> dict[str, str]:
            if not self.di_token:
                self._refresh_session()
            return {
                "Authorization": f"Bearer {self.di_token}",
                "Accept": "application/json",
                "User-Agent": "VibeSynergy",
            }

        def _resolve_url(self, path: str) -> str:
            if path.startswith("https://"):
                raise ValueError("The Personal API key is only sent to its own host")
            return super()._resolve_url(path)

        def _run_request(self, method: str, path: str, **kwargs: Any) -> Any:
            if method != "GET":
                raise ValueError("The Personal API connection only reads")
            kwargs.setdefault("timeout", self._timeout_s)
            kwargs["allow_redirects"] = False
            return super()._run_request(method, path, **kwargs)

    return PersonalClient


def _session(key: str, *, token: str | None = None, timeout_s: float | None = None) -> Any:
    from garminconnect import Garmin

    api = Garmin()
    api.client = _client_class()(key, timeout_s or DEFAULT_HTTP_TIMEOUT_SECONDS, token)
    return api


def connect(secrets: SecretStore, *, request_timeout_s: float | None = None) -> Any:
    """A ``garminconnect.Garmin`` that reads through the Personal API with the stored key."""
    found = secrets.get(KEY)
    if not found:
        raise GarminKeyError("Save your Garmin key first.")
    return _session(found["api_key"], timeout_s=request_timeout_s)
