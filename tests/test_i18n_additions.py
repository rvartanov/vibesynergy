"""New Dutch texts stand in their own files beside nl.json; the app and the portal see one."""

import json
import re

import pytest
from starlette.testclient import TestClient

from vibesynergy import i18n
from vibesynergy.portal import app as portal_app


def _forget() -> None:
    """The catalogue is read once per process: read it again."""
    i18n._dutch.cache_clear()
    portal_app._dutch_file.cache_clear()


@pytest.fixture
def addition(tmp_path, monkeypatch):
    base = tmp_path / "nl.json"
    base.write_text(json.dumps({"One": "Een"}))
    (tmp_path / "nl").mkdir()
    (tmp_path / "nl" / "1-two.json").write_text(json.dumps({"Two é": "Twee é"}))
    (tmp_path / "nl" / "README.md").write_text("not a catalogue")
    monkeypatch.setattr(i18n, "CATALOGUE", base)
    monkeypatch.setattr(i18n, "ADDITIONS", tmp_path / "nl")
    _forget()
    yield
    _forget()


def test_the_files_are_one_catalogue(addition) -> None:
    assert i18n.dutch_catalogue() == {"One": "Een", "Two é": "Twee é"}


def test_the_portal_gets_one_file_under_every_address(addition, runtime) -> None:
    client = TestClient(
        portal_app.create_portal_app(runtime), base_url="http://127.0.0.1", follow_redirects=False
    )
    version = portal_app.asset_version()
    for base in ("/static", f"/static/v/{version}", "/static/v/0123456789ab"):
        reply = client.get(f"{base}/i18n/nl.json")
        assert reply.status_code == 200, base
        assert reply.headers["content-type"].startswith("application/json")
        assert reply.json() == {"One": "Een", "Two é": "Twee é"}
        again = client.get(f"{base}/i18n/nl.json", headers={"if-none-match": reply.headers["etag"]})
        assert again.status_code == 304
    assert client.get("/static/i18n/en.json").json()["msg.info"] == "Info"


def test_a_key_stands_in_one_place_and_a_file_has_a_number_and_a_word() -> None:
    seen = dict.fromkeys(json.loads(i18n.CATALOGUE.read_text(encoding="utf-8")), "nl.json")
    twice = []
    for path in sorted(i18n.ADDITIONS.glob("*.json")):
        assert re.fullmatch(r"\d+-[a-z0-9-]+\.json", path.name), path.name
        for key in json.loads(path.read_text(encoding="utf-8")):
            if key in seen:
                twice.append((key, seen[key], path.name))
            seen[key] = path.name
    assert not twice, f"keep one of each: {twice}"
