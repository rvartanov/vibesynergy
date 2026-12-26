"""A slow page request says in the log where the time went, and nothing personal."""

from __future__ import annotations

import logging
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vibesynergy.portal import slow_requests
from vibesynergy.query import request_memo


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(slow_requests, "SLOW_S", 0.4)
    monkeypatch.setattr(slow_requests, "LOOK_AFTER_S", 0.05)
    monkeypatch.setattr(slow_requests, "EVERY_S", 0.02)
    app = FastAPI()

    @app.get("/thing/{name}")
    def thing(name: str, wait: float = 0) -> dict:
        return request_memo.once("x", lambda: time.sleep(wait) or {})

    @app.post("/thing/{name}")
    def change(name: str) -> dict:
        return {}

    return TestClient(slow_requests.SlowRequests(app))


def test_a_slow_read_names_its_route_and_the_functions_not_the_values(client, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=slow_requests.__name__):
        assert client.get("/thing/secret-name?wait=0.6&note=private").status_code == 200
    (line,) = [r.getMessage() for r in caplog.records if r.name == slow_requests.__name__]
    assert line.startswith("slow request /thing/{name}: 0.")
    assert "request_memo.once" in line
    assert "secret" not in line and "private" not in line


def test_a_quick_read_and_a_write_log_nothing(client, caplog, monkeypatch) -> None:
    # Limits no busy machine can cross: a read far below it, a write always over it.
    with caplog.at_level(logging.WARNING, logger=slow_requests.__name__):
        monkeypatch.setattr(slow_requests, "SLOW_S", 600)
        client.get("/thing/a")
        client.get("/nowhere")
        monkeypatch.setattr(slow_requests, "SLOW_S", 0)
        client.post("/thing/a")
    assert not [r for r in caplog.records if r.name == slow_requests.__name__]


def test_the_sampler_stops_when_no_read_is_left(client) -> None:
    client.get("/thing/a?wait=0.1")
    until = time.monotonic() + 5
    while any(t.name == "slow-requests" for t in threading.enumerate()):
        assert time.monotonic() < until
        time.sleep(0.02)
