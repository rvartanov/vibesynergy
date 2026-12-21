"""Withings notification subscriptions, against a fake HTTP client (no real call)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from vibesynergy.core.secrets import SecretStore
from vibesynergy.sources import oauth
from vibesynergy.sources.withings import webhooks as hooks
from vibesynergy.sources.withings.client import WithingsClient, WithingsError

NOW = "https://now.example.test"
OLD = "https://old.example.test"
PATH = "/vibesynergy/withings/notify"


class FakeNotify:
    """Holds a set of (appli, callbackurl) subscriptions; answers list, subscribe, revoke."""

    def __init__(self, subs: list[tuple[int, str]]) -> None:
        self.subs = list(subs)
        self.calls: list[tuple[str, dict]] = []
        self.list_fails = False

    def __call__(self, url: str, data: dict[str, Any], headers: dict[str, str]) -> dict:
        if url.endswith("/v2/oauth2"):
            return {"status": 0, "body": {"access_token": "a", "refresh_token": "r",
                                          "expires_in": 3600, "userid": "1"}}  # fmt: skip
        action = data["action"]
        self.calls.append((action, dict(data)))
        if action == "list" and self.list_fails:
            return {"status": 2555, "error": "list not available"}
        if action == "list":
            profiles = [{"appli": a, "callbackurl": u, "comment": "x"} for a, u in self.subs]
            return {"status": 0, "body": {"profiles": profiles}}
        key = (data["appli"], data["callbackurl"])
        if action == "revoke":
            self.subs = [s for s in self.subs if s != key]
        elif action == "subscribe":
            self.subs.append(key)
        return {"status": 0, "body": {}}


def _setup(settings, tmp_path, subs):
    store = SecretStore(tmp_path / "secrets", "withings")
    store.set(oauth.APP, {"client_id": "cid", "client_secret": "cs"})
    oauth.save_tokens(store, {"access_token": "a", "refresh_token": "r", "expires_in": 3600})
    store.set(hooks.WEBHOOK, {"token": "tok"})
    fake = FakeNotify(subs)
    return (
        WithingsClient(store, post=fake, interval=0),
        replace(settings, server={"public_url": NOW}),
        store,
        fake,
    )


def test_unsubscribe_revokes_every_address_of_this_install(settings, tmp_path) -> None:
    subs = [
        (1, f"{NOW}{PATH}/tok"),
        (16, f"{NOW}{PATH}/tok"),
        (1, f"{OLD}{PATH}/tok"),
        (44, f"{OLD}{PATH}/tok"),
        (1, "https://other.example.test/elsewhere"),  # another app's callback
        (4, f"{OLD}{PATH}/another-token"),  # another install
    ]
    client, s, store, fake = _setup(settings, tmp_path, subs)
    outcome = hooks.unsubscribe(client, s, store)
    assert set(outcome.values()) == {"removed"}
    assert "weight (old.example.test)" in outcome and "sleep (old.example.test)" in outcome
    assert fake.subs == [
        (1, "https://other.example.test/elsewhere"),
        (4, f"{OLD}{PATH}/another-token"),
    ]


def test_unsubscribe_without_listing_still_revokes_the_current_address(settings, tmp_path) -> None:
    client, s, store, fake = _setup(settings, tmp_path, [])
    outcome = hooks.unsubscribe(client, s, store)
    assert len(outcome) == len(hooks.APPLIS)
    revoked = [d for a, d in fake.calls if a == "revoke"]
    assert {d["callbackurl"] for d in revoked} == {f"{NOW}{PATH}/tok"}


def test_subscribe_drops_earlier_addresses_first(settings, tmp_path) -> None:
    client, s, store, fake = _setup(settings, tmp_path, [(1, f"{OLD}{PATH}/tok")])
    outcome = hooks.subscribe(client, s, store)
    assert outcome["weight (old.example.test)"] == "removed"
    assert (1, f"{OLD}{PATH}/tok") not in fake.subs
    assert {u for _, u in fake.subs} == {f"{NOW}{PATH}/tok"}
    assert len(fake.subs) == len(hooks.APPLIS)


def test_a_failing_list_does_not_stop_subscribe_or_unsubscribe(settings, tmp_path) -> None:
    client, s, store, fake = _setup(settings, tmp_path, [])
    fake.list_fails = True
    outcome = hooks.subscribe(client, s, store)
    assert outcome.pop("earlier addresses").startswith("not checked")
    assert set(outcome.values()) == {"subscribed"} and len(fake.subs) == len(hooks.APPLIS)
    outcome = hooks.unsubscribe(client, s, store)
    assert outcome.pop("earlier addresses").startswith("not checked")
    assert set(outcome.values()) == {"removed"} and fake.subs == []
    assert "tok" not in str(outcome)


def test_subscribe_with_a_new_token_revokes_the_old_token_everywhere(settings, tmp_path) -> None:
    subs = [(1, f"{OLD}{PATH}/tok"), (16, f"{NOW}{PATH}/tok")]
    client, s, store, fake = _setup(settings, tmp_path, subs)
    hooks.subscribe(client, s, store, new_token=True)
    token = (store.get(hooks.WEBHOOK) or {})["token"]
    assert token != "tok"
    assert not any(u.endswith("/tok") for _, u in fake.subs)
    assert {u for _, u in fake.subs} == {f"{NOW}{PATH}/{token}"}
    assert len(fake.subs) == len(hooks.APPLIS)


def test_a_new_token_is_not_set_while_old_callbacks_remain(settings, tmp_path) -> None:
    client, s, store, fake = _setup(settings, tmp_path, [(1, f"{OLD}{PATH}/tok")])
    fake.list_fails = True
    with pytest.raises(WithingsError):
        hooks.subscribe(client, s, store, new_token=True)
    assert (store.get(hooks.WEBHOOK) or {})["token"] == "tok"
