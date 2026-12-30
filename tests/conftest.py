from __future__ import annotations

import logging
import os
import sqlite3
import sys
import zlib
from contextlib import closing
from pathlib import Path

import build_once
import pytest
from tests_helpers import contact_window_off, no_live_intervals_icu, portal_login_off

from vibesynergy.core import timeutil
from vibesynergy.core.config import Settings, load_settings
from vibesynergy.runtime import Runtime
from vibesynergy.store import db

REAL_CLOCK = {name: getattr(timeutil, name) for name in ("utc_now", "today_in")}


def in_part(nodeid: str, part: str) -> bool:
    """Whether a test belongs to ``part`` ("2/3"): its name decides, the same on every machine,
    so the parts together hold each test exactly once (CI runs them side by side)."""
    number, parts = (int(value) for value in part.split("/"))
    if not 1 <= number <= parts:
        raise ValueError(f"VIBESYNERGY_TEST_PART: {part!r} is no part")
    return zlib.crc32(nodeid.encode()) % parts == number - 1


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    part = os.environ.get("VIBESYNERGY_TEST_PART", "")
    if not part:
        return
    keep = [item for item in items if in_part(item.nodeid, part)]
    config.hook.pytest_deselected(items=[item for item in items if not in_part(item.nodeid, part)])
    items[:] = keep


def write_config(path: Path, *, demo: bool = True, extra: str = "") -> Path:
    path.write_text(
        f"""
[user]
timezone = "Europe/Amsterdam"

[sources.demo]
enabled = {"true" if demo else "false"}
{extra}
"""
    )
    return path


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolated config and data locations for a test."""
    config = write_config(tmp_path / "config.toml")
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    return config


@pytest.fixture
def settings(env: Path) -> Settings:
    return load_settings()


@pytest.fixture
def runtime(settings: Settings):
    rt = Runtime.open(settings)
    rt.migrate()
    yield rt
    rt.close()


@pytest.fixture(autouse=True)
def _restore_log_filters():
    """A filter a test leaves on a logger or the root handlers (the intervals.icu redaction
    adds one with that test's fake key) must not rewrite later tests' log text."""
    names = (
        "",
        "vibesynergy.sources.intervals_icu",
        "vibesynergy.sync.engine",
        "vibesynergy.sync.worker",
    )
    loggers = [logging.getLogger(name) for name in names]
    saved = {id(item): (item, list(item.filters)) for item in loggers}
    for handler in logging.getLogger().handlers:
        saved[id(handler)] = (handler, list(handler.filters))
    yield
    for item, filters in saved.values():
        item.filters[:] = filters
    for handler in logging.getLogger().handlers:
        if id(handler) not in saved:
            handler.filters[:] = [f for f in handler.filters if type(f).__name__ != "_RedactFilter"]


@pytest.fixture(scope="session", autouse=True)
def _migrate_once(tmp_path_factory: pytest.TempPathFactory):
    """Run all migrations once per test process and copy the result into each new database.

    That took most of the time of a test. Only an empty database that goes straight to the
    newest revision gets the copy; every other upgrade runs the migrations themselves.
    """
    path = tmp_path_factory.mktemp("migrated") / "vibesynergy.sqlite"
    migrate = db.upgrade
    engine = db.create_db_engine(path)
    migrate(engine)
    engine.dispose()

    def upgrade(engine, revision: str = "head") -> None:
        with closing(engine.raw_connection()) as target:
            empty = not target.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            if empty and revision == "head":
                with closing(sqlite3.connect(path)) as source:
                    source.backup(target.driver_connection)
                return
        migrate(engine, revision)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "upgrade", upgrade)
        yield


@pytest.fixture(scope="session", autouse=True)
def _repeated_work_once():
    with pytest.MonkeyPatch.context() as patch:
        build_once.install(patch)
        yield


def put_back_real_clock() -> None:
    """A module that is first imported while a test has a made-up clock in ``timeutil`` copies
    that clock with its ``from ... import``, and ``monkeypatch`` does not know about the copy."""
    for name, module in list(sys.modules.items()):
        if not name.startswith("vibesynergy"):
            continue
        for attribute, real in REAL_CLOCK.items():
            held = vars(module).get(attribute)
            # A function of the app's own with this name stays.
            own = str(getattr(held, "__module__", "")).startswith("vibesynergy")
            if held is not None and held is not real and not own:
                setattr(module, attribute, real)


@pytest.fixture(autouse=True)
def _real_clock_after_each_test():
    yield
    put_back_real_clock()


@pytest.fixture(autouse=True)
def _no_live_intervals_icu(monkeypatch: pytest.MonkeyPatch) -> None:
    no_live_intervals_icu(monkeypatch)


@pytest.fixture(autouse=True)
def _no_live_model_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    """The AI providers' model lists (#295) never reach the network in tests."""
    from vibesynergy.coach_runner import catalog

    def offline(provider, key, base_url):
        raise catalog.CatalogError("could not reach the provider")

    monkeypatch.setattr(catalog, "fetch_models", offline)


@pytest.fixture(autouse=True)
def _no_background_update_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """A page that shows the version starts no check for updates on GitHub in tests."""
    from vibesynergy.query import about

    monkeypatch.setattr(about, "_in_background", lambda check: None)


@pytest.fixture(autouse=True)
def _models_as_before(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No model is chosen in code (the AI list): a new install chooses its models first. Tests
    that are not about that choice run as an install from before it, on the model those ran
    on (``settings.LEGACY_MODEL``); ``@pytest.mark.fresh_install`` tests the new install."""
    if request.node.get_closest_marker("fresh_install"):
        return
    from vibesynergy.coach_runner import settings as runner_settings

    monkeypatch.setattr(runner_settings, "_legacy", lambda saved: True)


@pytest.fixture(autouse=True)
def _contact_window_off(monkeypatch: pytest.MonkeyPatch) -> None:
    contact_window_off(monkeypatch)


@pytest.fixture(autouse=True)
def _portal_login_off(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if not request.node.get_closest_marker("auth"):
        portal_login_off(monkeypatch)


def drop_workout_method(rt) -> None:
    """Remove the articles migrations seed into every new database: the workout method
    (0058, #142) and the form zones (0077, #247), for a test that counts the knowledge-base
    articles it writes itself."""
    from sqlalchemy import text

    with rt.engine.begin() as conn:
        ids = conn.execute(
            text("SELECT id FROM kb_article WHERE slug IN ('workout-method', 'form-zones')")
        )
        for (article_id,) in ids.all():
            conn.execute(
                text("DELETE FROM kb_article_revision WHERE article_id = :i"), {"i": article_id}
            )
            conn.execute(text("DELETE FROM kb_article WHERE id = :i"), {"i": article_id})
        conn.execute(text("DROP TABLE IF EXISTS kb_fts"))


def method_with_rules(engine, rule_ids: list[str], method: str = "friel") -> None:
    """A training-method article (``method-<id>``) whose adjust rule cites ``rule_ids``:
    the smallest method the plan's rules (``plan_rules``, #331) read. Made-up content."""
    from vibesynergy.query import knowledge

    cited = ", ".join(f'"{r}"' for r in rule_ids)
    knowledge.upsert_article(
        engine,
        slug=f"method-{method}",
        author="user",
        title=f"Methode {method}",
        topic="plan-methods",
        body_md=(
            "## Kernprincipes\n\nVoorbeeld.\n\n```toml\n[method]\n"
            f'id = "{method}"\nname = "Voorbeeldmethode"\n\n[adjust]\nrules = [\n'
            '  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", '
            f"kb = [{cited}] }},\n"
            "]\n```\n"
        ),
    )
