"""Withings notification subscriptions (``vibesynergy webhooks subscribe withings``).

The callback URL carries a random token, because Withings does not sign notifications:
``<public_url>/vibesynergy/withings/notify/<token>``. Withings calls the URL when subscribing,
so ``vibesynergy serve`` must be running and reachable through the Funnel.
"""

from __future__ import annotations

import secrets as pysecrets
from urllib.parse import urlsplit

from vibesynergy.core.config import Settings
from vibesynergy.core.secrets import SecretStore
from vibesynergy.sources.withings.client import WithingsClient, WithingsError

WEBHOOK = "webhook"
_PATH = "/vibesynergy/withings/notify"
APPLIS = {1: "weight", 4: "blood pressure / SpO2", 16: "activity", 44: "sleep", 54: "ECG"}


def callback_url(settings: Settings, store: SecretStore) -> str:
    hook = store.get(WEBHOOK) or {}
    if not hook.get("token"):
        hook = {"token": pysecrets.token_urlsafe(32)}
        store.set(WEBHOOK, hook)
    if not settings.public_url:
        raise ValueError("set [server] public_url first")
    return f"{settings.public_url}{_PATH}/{hook['token']}"


def _own_callbacks(client: WithingsClient, store: SecretStore) -> list[tuple[int, str]]:
    """(appli, callback url) pairs Withings holds for this app that point at this install.

    An install is recognised by its secret token in the path, so subscriptions on an earlier
    public address are found too; callbacks of anything else are left alone.
    """
    token = (store.get(WEBHOOK) or {}).get("token")
    if not token:
        return []
    suffix = f"{_PATH}/{token}"
    found = []
    for profile in listing(client):
        url = str(profile.get("callbackurl") or "")
        appli = profile.get("appli")
        if isinstance(appli, int) and url.endswith(suffix):
            found.append((appli, url))
    return found


def _listed(
    client: WithingsClient, store: SecretStore, outcome: dict[str, str]
) -> list[tuple[int, str]]:
    """``_own_callbacks``; when Withings does not give the list, the work on the current
    address goes on and the outcome says the earlier addresses were not checked."""
    try:
        return _own_callbacks(client, store)
    except WithingsError as exc:
        outcome["earlier addresses"] = f"not checked: {exc}"
        return []


def _revoke(client: WithingsClient, appli: int, url: str) -> str:
    try:
        client.call("/notify", "revoke", callbackurl=url, appli=appli)
        return "removed"
    except WithingsError as exc:
        return str(exc)


def _label(appli: int, url: str, current: str) -> str:
    name = APPLIS.get(appli, f"appli {appli}")
    return name if url == current else f"{name} ({urlsplit(url).netloc})"


def subscribe(
    client: WithingsClient, settings: Settings, store: SecretStore, *, new_token: bool = False
) -> dict[str, str]:
    """Subscribe the current address; callbacks of this install on earlier addresses are
    revoked. ``new_token``: the secret path token is replaced too (when it leaked): every
    callback with the old token is revoked first, then the new address is subscribed."""
    outcome: dict[str, str] = {}
    if new_token:
        # The callbacks are found by the token in use; it changes only once every one of
        # them is gone, so a failure part-way leaves nothing unreachable (run it again).
        earlier = _own_callbacks(client, store)  # a failing list stops it here
        current = callback_url(settings, store)
        for appli, old in earlier:
            result = _revoke(client, appli, old)
            outcome[_label(appli, old, current)] = result
            if result != "removed":
                outcome["new token"] = "not set: a callback with the old token is still there"
                return outcome
        store.set(WEBHOOK, {"token": pysecrets.token_urlsafe(32)})
        earlier = []
    else:
        earlier = _listed(client, store, outcome)  # earlier public addresses of this install
    url = callback_url(settings, store)
    for appli, old in earlier:
        if old != url:
            outcome[_label(appli, old, url)] = _revoke(client, appli, old)
    for appli, label in APPLIS.items():
        try:
            client.call("/notify", "subscribe", callbackurl=url, appli=appli, comment="VibeSynergy")
            outcome[label] = "subscribed"
        except WithingsError as exc:
            outcome[label] = str(exc)
    return outcome


def unsubscribe(client: WithingsClient, settings: Settings, store: SecretStore) -> dict[str, str]:
    """Revoke every callback of this install that Withings lists, on any public address."""
    url = callback_url(settings, store)
    outcome: dict[str, str] = {}
    targets = {(appli, url) for appli in APPLIS}  # the current address, even if not listed
    targets.update(_listed(client, store, outcome))
    for appli, target in sorted(targets):
        outcome[_label(appli, target, url)] = _revoke(client, appli, target)
    return outcome


def listing(client: WithingsClient) -> list[dict]:
    return client.call("/notify", "list").get("profiles") or []
