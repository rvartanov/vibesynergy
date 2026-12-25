"""Pictures for the exercise library (#300 part 2): picture sets are modules found by scanning
one directory, checked against one rule set, chosen with one setting, and served from the
portal's own origin. The two sets under tests/fixtures/exercise_sets are stick figures drawn
for these tests (CC0); no downloaded picture is used. Synthetic data only."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from vibesynergy.mcp.server import build_server
from vibesynergy.portal import prefs
from vibesynergy.portal.app import content_security_policy, create_portal_app
from vibesynergy.portal.share import Share
from vibesynergy.query import exercise_library, exercise_pictures

FIXTURES = Path(__file__).parent / "fixtures" / "exercise_sets"
TOOL = Path(__file__).parents[1] / "tools" / "import_exercise_pictures.py"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M1 1h8"/></svg>'
HEAD = """id = "{id}"
name = "Example set"
licence = "CC0 1.0"
licence_url = "https://creativecommons.org/publicdomain/zero/1.0/"
credit = "Example credit"
source_url = "https://example.test/set"
version = "1"
style = "Lines"
"""


def _known() -> set[str]:
    return set(exercise_library.load(None).entries)


@pytest.fixture
def fixture_sets(monkeypatch):
    monkeypatch.setattr(exercise_pictures, "ROOT", FIXTURES)
    return FIXTURES


def _set(root: Path, set_id: str, body: str, files: dict[str, str | bytes]) -> Path:
    directory = root / set_id
    directory.mkdir(parents=True)
    (directory / "set.toml").write_text(HEAD.format(id=set_id) + body)
    for name, content in files.items():
        if isinstance(content, bytes):
            (directory / name).write_bytes(content)
        else:
            (directory / name).write_text(content)
    return directory


def _picture(entry_id: str, name: str) -> str:
    return f'\n[[exercises.{entry_id}]]\nfile = "{name}"\nalt.nl = "Een"\nalt.en = "One"\n'


# --- every set holds ------------------------------------------------------------------------


def test_every_installed_set_and_the_test_sets_pass_the_check() -> None:
    known = _known()
    installed = [
        d
        for d in sorted(exercise_pictures.ROOT.glob("*"))
        if (d / exercise_pictures.MANIFEST).is_file()
    ]
    for directory in [*installed, FIXTURES / "test-line", FIXTURES / "test-dots"]:
        assert exercise_pictures.check_set(directory, known) == [], directory.name


def test_the_check_names_what_is_wrong(tmp_path) -> None:
    known = _known()
    root = tmp_path / "sets"
    big = b"0" * (exercise_pictures.MAX_BYTES + 1)
    script = SVG.replace("<path", "<script>x</script><path")
    handler = SVG.replace("<path", '<path onload="x"')
    remote = SVG.replace("<path", '<image href="https://example.test/x.png"/><path')
    cases = {
        "unknown-id": (_picture("no_such_exercise", "a.svg"), {"a.svg": SVG}),
        "missing-file": (_picture("plank", "a.svg"), {}),
        "outside": (_picture("plank", "../a.svg"), {}),
        "format": (_picture("plank", "a.gif"), {"a.gif": b"GIF89a"}),
        "too-big": (_picture("plank", "a.png"), {"a.png": big}),
        "script": (_picture("plank", "a.svg"), {"a.svg": script}),
        "handler": (_picture("plank", "a.svg"), {"a.svg": handler}),
        "remote": (_picture("plank", "a.svg"), {"a.svg": remote}),
        "three": (
            _picture("plank", "a.svg") + _picture("plank", "a.svg") + _picture("plank", "a.svg"),
            {"a.svg": SVG},
        ),
        "no-alt": ('\n[[exercises.plank]]\nfile = "a.svg"\nalt.nl = "Een"\n', {"a.svg": SVG}),
    }
    expected = {
        "unknown-id": "not an exercise in the library",
        "missing-file": "is missing",
        "outside": "not a plain file name",
        "format": "is not one of",
        "too-big": "more than",
        "script": "script or an outside reference",
        "handler": "script or an outside reference",
        "remote": "script or an outside reference",
        "three": "one or 2 pictures",
        "no-alt": "alt text needs nl and en",
    }
    for set_id, (body, files) in cases.items():
        problems = exercise_pictures.check_set(_set(root, set_id, body, files), known)
        assert any(expected[set_id] in p for p in problems), (set_id, problems)

    # The manifest: a missing licence, an id that is not the directory's name, an extra field.
    bad = _set(root, "bad-head", _picture("plank", "a.svg"), {"a.svg": SVG})
    text = (bad / "set.toml").read_text()
    text = text.replace('licence = "CC0 1.0"\n', "").replace('id = "bad-head"', 'id = "other"')
    (bad / "set.toml").write_text('colour = "red"\n' + text)
    problems = "\n".join(exercise_pictures.check_set(bad, known))
    for part in ("licence is missing", "not the directory's name", "colour is not"):
        assert part in problems
    # A set whose manifest does not hold is not installed; a good one is.
    _set(root, "good", _picture("plank", "a.svg"), {"a.svg": SVG})
    assert [s.id for s in exercise_pictures.installed(root)] == sorted(
        s for s in {*cases, "good"} - {"bad-head"}
    )


def test_a_symlinked_picture_is_refused(tmp_path) -> None:
    outside = tmp_path / "elsewhere.svg"
    outside.write_text(SVG)
    directory = _set(tmp_path / "sets", "linked", _picture("plank", "a.svg"), {})
    (directory / "a.svg").symlink_to(outside)
    assert exercise_pictures.check_set(directory, _known()) != []


# --- which set is shown ---------------------------------------------------------------------


def test_the_setting_chooses_the_set_the_first_is_the_default(fixture_sets, tmp_path) -> None:
    assert [s.id for s in exercise_pictures.installed()] == ["test-dots", "test-line"]
    assert exercise_pictures.active(None).id == "test-dots"
    assert exercise_pictures.active(tmp_path).id == "test-dots"
    prefs.save(tmp_path, {"exercise_pictures": "test-line"})
    assert exercise_pictures.active(tmp_path).id == "test-line"
    prefs.save(tmp_path, {"exercise_pictures": "gone-set"})  # not installed: the default
    assert exercise_pictures.active(tmp_path).id == "test-dots"
    prefs.save(tmp_path, {"exercise_pictures": "none"})
    assert exercise_pictures.active(tmp_path) is None
    for wrong in ("Test Line", "../x", 3, ""):
        with pytest.raises(ValueError):
            prefs.save(tmp_path, {"exercise_pictures": wrong})
    state = exercise_pictures.state(tmp_path)
    assert state["active"] is None and state["choice"] == "none"
    assert [s["licence"] for s in state["sets"]] == ["CC BY 4.0", "CC0 1.0"]


def test_no_set_installed_means_no_pictures(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(exercise_pictures, "ROOT", tmp_path / "none-here")
    out = exercise_library.portal(None, "nl", tmp_path)
    assert out["picture_set"] is None
    assert all(e["pictures"] == [] for e in out["entries"].values())


def test_the_library_carries_the_active_sets_pictures(fixture_sets, tmp_path) -> None:
    prefs.save(tmp_path, {"exercise_pictures": "test-line"})
    out = exercise_library.portal(None, "nl", tmp_path)
    squat = out["entries"]["goblet_squat"]["pictures"]
    assert [p["src"] for p in squat] == [
        "exercises/pictures/test-line/goblet_squat-1.svg",
        "exercises/pictures/test-line/goblet_squat-2.svg",
    ]
    assert squat[0]["alt"].startswith("Rechtop staan") and squat[0]["credit"] == "Test drawings"
    assert squat[0]["set"] == "test-line" and squat[0]["licence"] == "CC0 1.0"
    assert out["picture_set"]["id"] == "test-line"
    # This set has no plank: it comes from the other set, with that set's credit and licence.
    plank = out["entries"]["plank"]["pictures"]
    assert plank == [
        {
            "src": "exercises/pictures/test-dots/plank-1.svg",
            "alt": "Plank op de onderarmen, lichaam in één lijn",
            "credit": "Test dots, plank",
            "set": "test-dots",
            "licence": "CC BY 4.0",
            "licence_url": "https://creativecommons.org/licenses/by/4.0/",
        }
    ]
    # Filling gaps switched off: only the chosen set.
    prefs.save(tmp_path, {"exercise_pictures_fill": False})
    out = exercise_library.portal(None, "en", tmp_path)
    assert out["entries"]["plank"]["pictures"] == []
    assert len(out["entries"]["goblet_squat"]["pictures"]) == 2
    assert exercise_pictures.state(tmp_path)["fill"] is False
    with pytest.raises(ValueError):
        prefs.save(tmp_path, {"exercise_pictures_fill": "yes"})
    # The other set first: goblet squat comes from the set that has it, never a mix.
    prefs.save(tmp_path, {"exercise_pictures": "test-dots", "exercise_pictures_fill": True})
    out = exercise_library.portal(None, "en", tmp_path)
    assert {p["set"] for p in out["entries"]["goblet_squat"]["pictures"]} == {"test-line"}
    assert out["entries"]["plank"]["pictures"][0]["set"] == "test-dots"
    # "No pictures" means none from any set.
    prefs.save(tmp_path, {"exercise_pictures": "none"})
    assert exercise_library.portal(None, "en", tmp_path)["entries"]["plank"]["pictures"] == []


def test_the_shipped_sets_name_their_licence_and_credit_every_picture() -> None:
    sets = {s.id: s for s in exercise_pictures.installed()}
    guide = sets["workout-guide"]
    assert guide.info["licence"] == "CC BY-SA 4.0"
    assert guide.info["licence_url"] == "https://creativecommons.org/licenses/by-sa/4.0/"
    assert "aac599224bb9780305239607ef98540b7e0ce389" in guide.info["source_url"]
    assert (exercise_pictures.ROOT / "workout-guide" / "LICENSE").is_file()
    assert len(guide.exercises) >= 40
    for found in sets.values():
        for entry_id in found.exercises:
            for picture in exercise_pictures.pictures([found], entry_id):
                assert picture["credit"] and picture["licence"], (found.id, entry_id)


def test_the_ai_coach_reads_the_pictures_in_both_languages(fixture_sets, runtime) -> None:
    prefs.save(runtime.settings.data_dir, {"exercise_pictures": "test-line"})

    async def call():
        async with Client(build_server(runtime)) as client:
            return await client.call_tool("vibesynergy_exercises", {"exercise": "goblet squat"})

    result = anyio.run(call)
    assert not result.is_error
    found = result.structured_content or json.loads(result.content[0].text)
    data = found.get("data", found)
    pictures = data["entry"]["pictures"]
    assert len(pictures) == 2 and set(pictures[0]["alt"]) == {"nl", "en"}
    assert data["picture_set"]["id"] == "test-line"


# --- the portal -----------------------------------------------------------------------------


def test_the_portal_serves_only_listed_pictures_from_its_own_origin(fixture_sets, runtime) -> None:
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    reply = client.get("/api/exercises/pictures/test-line/goblet_squat-1.svg")
    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("image/svg+xml")
    assert reply.headers["x-content-type-options"] == "nosniff"
    assert "script-src 'self'" in reply.headers["content-security-policy"]
    for path in (
        "/api/exercises/pictures/test-line/set.toml",
        "/api/exercises/pictures/test-line/plank-1.svg",
        "/api/exercises/pictures/test-line/..%2Fset.toml",
        "/api/exercises/pictures/no-set/goblet_squat-1.svg",
    ):
        assert client.get(path).status_code == 404, path
    sets = client.get("/api/exercises/picture-sets").json()["data"]
    assert [s["id"] for s in sets["sets"]] == ["test-dots", "test-line"]
    assert sets["active"] == "test-dots"
    library = client.get("/api/exercises/library", params={"lang": "en"}).json()["data"]
    assert library["picture_set"]["id"] == "test-dots"
    # Pictures come from this origin: the policy allows no outside image host for them.
    assert "img-src 'self' data: blob:" in content_security_policy([])


def test_a_share_link_may_show_the_pictures() -> None:
    link = Share("x", "x", ("schedule",), False)
    assert link.allows("GET", "/exercises/pictures/test-line/goblet_squat-1.svg")
    assert not link.allows("POST", "/exercises/pictures/test-line/goblet_squat-1.svg")
    assert not link.allows("GET", "/exercises/picture-sets")


# --- the importer ---------------------------------------------------------------------------


def _importer():
    import importlib.util

    spec = importlib.util.spec_from_file_location("import_exercise_pictures", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_importer_turns_a_downloaded_set_into_a_module(tmp_path) -> None:
    tool = _importer()
    download = tmp_path / "download"
    (download / "goblet-squat").mkdir(parents=True)
    shutil.copy(FIXTURES / "test-line/goblet_squat-1.svg", download / "goblet-squat/Frame 1.SVG")
    shutil.copy(FIXTURES / "test-line/goblet_squat-2.svg", download / "goblet-squat/frame-2.svg")
    mapping = tmp_path / "mapping.toml"
    mapping.write_text(
        HEAD.format(id="example-line")
        + '\n[[exercises.goblet_squat]]\nsource = "goblet-squat/Frame 1.SVG"\n'
        + 'alt.nl = "Rechtop"\nalt.en = "Upright"\ncredit = "Drawing: \\"A\\" Author"\n'
        + '\n[[exercises.goblet_squat]]\nsource = "goblet-squat/frame-2.svg"\n'
        + 'alt.nl = "Diep"\nalt.en = "Deep"\n'
    )
    root = tmp_path / "sets"
    args = ["--source", str(download), "--mapping", str(mapping), "--root", str(root)]
    assert tool.main(args) == 0
    made = root / "example-line"
    assert sorted(p.name for p in made.iterdir()) == [
        "goblet_squat-1.svg",
        "goblet_squat-2.svg",
        "set.toml",
    ]
    assert exercise_pictures.check_set(made, _known()) == []
    found = exercise_pictures.installed(root)[0]
    assert found.exercises["goblet_squat"][0]["credit"] == 'Drawing: "A" Author'
    assert [p.name for p in root.iterdir()] == ["example-line"]  # no work directory left

    # An installed set stays unless --replace; a failing check writes nothing.
    assert tool.main(args) == 2
    broken = mapping.read_text().replace("goblet-squat/frame-2.svg", "../outside.svg")
    mapping.write_text(broken.replace('id = "example-line"', 'id = "example-two"'))
    assert tool.main(args) == 1
    assert not (root / "example-two").exists()
    remote = broken.replace("../outside.svg", "https://example.test/a.svg")
    mapping.write_text(remote.replace('id = "example-line"', 'id = "example-two"'))
    assert tool.main(args) == 1
    assert [p.name for p in root.iterdir()] == ["example-line"]


def test_the_importer_recolours_drawings_and_keeps_the_licence_note(tmp_path) -> None:
    tool = _importer()
    assert tool.recolour('<path fill="#fff"/><g fill="none" style="fill:white"/>', "#172b35") == (
        '<path fill="#172b35"/><g fill="none" style="fill:#172b35"/>'
    )
    download = tmp_path / "download"
    download.mkdir()
    (download / "plank.svg").write_text(SVG.replace("<path", '<path fill="#fff"'))
    mapping = tmp_path / "mapping.toml"
    mapping.write_text(
        HEAD.format(id="example-white")
        + '\n[[exercises.plank]]\nsource = "plank.svg"\nalt.nl = "Plank"\nalt.en = "Plank"\n'
    )
    root = tmp_path / "sets"
    args = ["--source", str(download), "--mapping", str(mapping), "--root", str(root)]
    assert tool.main([*args, "--svg-fill", "red"]) == 2  # a colour such as #172b35
    assert tool.main([*args, "--svg-fill", "#172b35"]) == 0
    made = root / "example-white"
    assert 'fill="#172b35"' in (made / "plank-1.svg").read_text()
    (made / "LICENSE").write_text("CC0 note")
    assert tool.main([*args, "--replace"]) == 0
    assert (made / "LICENSE").read_text() == "CC0 note"
    assert 'fill="#fff"' in (made / "plank-1.svg").read_text()


def test_a_set_is_checked_again_only_when_a_file_changed(tmp_path, monkeypatch) -> None:
    shutil.copytree(FIXTURES / "test-line", tmp_path / "test-line")
    checked: list[str] = []
    original = exercise_pictures.read_set

    def counted(directory, known=None):
        checked.append(directory.name)
        return original(directory, known)

    monkeypatch.setattr(exercise_pictures, "read_set", counted)
    first = exercise_pictures.installed(tmp_path)
    assert exercise_pictures.installed(tmp_path) == first and len(checked) == 1
    entry, shown = next(iter(first[0].exercises.items()))
    (tmp_path / "test-line" / shown[0]["file"]).unlink()
    assert entry not in exercise_pictures.installed(tmp_path)[0].exercises
    assert len(checked) == 2
