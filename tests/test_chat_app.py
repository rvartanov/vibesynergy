"""The chat does what the athlete can do in the app (``chat_app_do``), through the routes the
buttons use. The model is a scripted fake; all data is synthetic."""

from __future__ import annotations

import inspect
import json

import pytest
from sqlalchemy import select
from test_chat import FakeModel, enable, last_answer, rt, said, seen, tool_use  # noqa: F401
from test_chat_functions import portal
from test_i18n import dutch

from vibesynergy.coach_runner import chat, chat_app
from vibesynergy.portal import prefs
from vibesynergy.query import chat_changes, routes
from vibesynergy.store.schema import chat_message

SEND = {"action": "session_route_send", "params": {"session_id": "plan:2030-01-01:run"}}


def _do(n: int = 1, **args):
    return tool_use(chat_app.TOOL, args, n)


def _send(rt, text: str, *script, **more):  # noqa: F811
    enable(rt)
    model = FakeModel(*script)
    more.setdefault("page", seen(rt))
    chat.send(rt, text, client=model, background=False, **more)
    return model, last_answer(rt)


def _api(app):
    """Every route behind the portal's middlewares, also those of the routers in it."""
    while not hasattr(app, "routes"):
        app = app.app
    for route in app.routes:
        inner = getattr(route, "original_router", None)
        yield from [route] if inner is None else inner.routes


def _told(model, request: int = 1) -> str:
    content = model.requests[request]["messages"][-1]["content"]
    return next(b["content"] for b in content if b.get("type") == "tool_result")


# --- parity: nothing the app can do is forgotten ------------------------------------------------


def test_every_write_of_the_portal_is_an_action_or_has_its_reason(rt):  # noqa: F811
    taken = {(a.method, a.path) for a in chat_app.ACTIONS.values()}
    writes = {
        (method, route.path)
        for route in _api(portal(rt).app)
        for method in getattr(route, "methods", None) or ()
        if method not in ("GET", "HEAD", "OPTIONS")
    }
    writes = {k for k in writes if not k[1].startswith("/auth/")}  # signing in
    assert len(writes) > 150
    missing = sorted(k for k in writes - taken if chat_app.why_not(k[1]) is None)
    assert not missing, f"add to chat_app.ACTIONS or NOT_HERE: {missing}"
    paths = {path for _, path in writes}
    stale = [
        key
        for key in chat_app.NOT_HERE
        if not any(p == key or (key[-1] == "*" and p.startswith(key[:-1])) for p in paths)
    ]
    assert not stale, f"no such route any more: {stale}"
    assert not {a.path for a in chat_app.ACTIONS.values() if not a.reads} & set(chat_app.NOT_HERE)


def test_every_action_is_a_route_the_chat_can_call(rt):  # noqa: F811
    routes_now = chat_app.endpoints(rt)
    for name, action in chat_app.ACTIONS.items():
        endpoint = routes_now[(action.method, action.path)]
        body, _, rest = chat_app._parts(endpoint)
        for p in inspect.signature(endpoint).parameters.values():
            # A parameter the chat cannot fill (the request itself) would fail at the call.
            assert p.default is not p.empty or p.name == body or rest[p.name] is not None, name
        schema = chat_app.parameters(action, endpoint)
        assert not set(action.without) & set(schema["properties"]), name
        assert json.dumps(schema)


def test_keys_access_and_money_are_no_action():
    closed = ("/mcp", "/share_links", "/sources", "/settings", "/coach-runner", "/ical_feed")
    for name, action in chat_app.ACTIONS.items():
        assert not action.path.startswith((*closed, "/auth", "/mail", "/push", "/sql")), name
    assert not {"sync_targets", "garmin_routes", "garmin_delivery"} & set(chat_app.PREFS)
    assert set(chat_app.PREFS) <= set(prefs.VALIDATORS)


def test_every_line_under_an_answer_has_its_dutch():
    nl = dutch()
    labels = {a.label for a in chat_app.ACTIONS.values() if a.label}
    assert not {label for label in labels if label not in nl}


# --- doing something ------------------------------------------------------------------------------


def test_an_action_is_described_first_then_done_and_shown_with_where_to_undo(rt):  # noqa: F811
    place = {"name": "The park", "latitude": 52.0, "longitude": 5.0}
    model, answer = _send(
        rt,
        "Zet het park als startpunt",
        _do(action="start_add"),
        _do(2, action="start_add", params=place),
        said("Staat erin."),
    )
    found = json.loads(_told(model))
    assert set(found["params"]["required"]) == {"name", "latitude", "longitude"}
    assert [s["name"] for s in routes.starts(rt.engine)] == ["The park"]
    looked, done = answer["tools"]
    assert looked["ok"] and not looked.get("write")
    assert done["write"] and done["undo"]["link"] == "#/routes"
    (entry,) = chat_changes.group(answer["tools"])["entries"]
    assert (entry["kind"], entry["action"], entry["label"]) == ("route", "add", "A start point")


def test_asking_what_an_action_takes_carries_nothing_out(rt, monkeypatch):  # noqa: F811
    from vibesynergy.query import inbox

    seen = []
    monkeypatch.setattr(inbox, "mark_seen", lambda *a, **k: seen.append(a))
    model, _ = _send(
        rt,
        "Kun je meldingen op gelezen zetten?",
        _do(action="notices_read"),
        _do(2, action="workout_gear_read"),
        said("Ja, dat kan."),
    )
    assert not seen
    assert '"until"' in _told(model)
    assert '"required": ["id"]' in _told(model, 2)


def test_without_an_action_it_lists_them(rt):  # noqa: F811
    model, answer = _send(rt, "Wat kun je?", _do(), said("Veel."))
    assert answer["tools"][0]["ok"] and "gear_default: " in _told(model)
    assert len(_told(model)) < 8000  # all of it fits one tool answer


def test_a_wrong_call_says_what_is_wrong_and_changes_nothing(rt):  # noqa: F811
    model, answer = _send(
        rt,
        "Voeg een startpunt toe",
        _do(action="start_add", params={"name": "X", "colour": "red"}),
        said("Dat lukte niet."),
    )
    assert "unknown: colour" in _told(model) and '"required"' in _told(model)
    assert answer["tools"][0]["ok"] is False and routes.starts(rt.engine) == []


def test_preferences_change_but_not_what_goes_elsewhere(rt):  # noqa: F811
    model, answer = _send(
        rt,
        "Zet de taal op Engels en stuur alles naar Strava",
        _do(action="settings_change", params={"changes": {"language": "en"}}),
        _do(2, action="settings_change", params={"changes": {"sync_targets": {}}}),
        said("De taal staat op Engels."),
    )
    assert prefs.load(rt.settings.data_dir) == {"language": "en"}
    assert [t["ok"] for t in answer["tools"]] == [True, False]
    assert "sync_targets" in _told(model, 2)


def test_a_threshold_is_stored_but_never_sent_along(rt):  # noqa: F811
    value = {"sport": "bike", "metric": "ftp", "value": 250}
    model, answer = _send(
        rt,
        "Mijn FTP is 250",
        _do(action="threshold_set", params={**value, "push": {"garmin": True}}),
        _do(2, action="threshold_set", params=value),
        said("Staat erin."),
    )
    assert [t["ok"] for t in answer["tools"]] == [False, True]
    assert "not from the chat: push" in _told(model)


def test_a_lab_result_stays_out_of_what_is_kept(rt):  # noqa: F811
    from vibesynergy.query import lab_results

    entry = {"date": "2026-09-01", "test": "ferritin", "value": 50, "unit": "µg/L"}
    _, answer = _send(
        rt,
        "Sla op",
        _do(action="lab_add", params=entry),
        said("Je ferritine is opgeslagen."),
    )
    assert answer["tools"][0]["ok"], answer
    assert len(lab_results.results(rt.engine)) == 1
    with rt.engine.connect() as conn:
        row = conn.execute(select(chat_message).where(chat_message.c.role == "assistant")).one()
    assert chat.lab_free(dict(row._mapping)) == chat.LAB_LEFT_OUT


# --- his own yes ----------------------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch):
    calls = []
    from vibesynergy.query import garmin_course

    monkeypatch.setattr(garmin_course, "send", lambda _, ident: calls.append(ident))
    monkeypatch.setattr("vibesynergy.query.route_suggest.is_on", lambda settings: False)
    return calls


def test_sending_waits_for_a_plain_yes_to_exactly_that(rt, sent):  # noqa: F811
    model, answer = _send(
        rt, "Stuur de route", _do(**SEND), said("Deze route gaat naar je horloge.")
    )
    assert sent == [] and answer["tools"][0]["ask"]["action"] == "session_route_send"
    assert "Not done yet" in _told(model)
    assert answer["text"].endswith("Zal ik dit zo uitvoeren, op Garmin?")
    assert not chat_changes.group(answer["tools"])["entries"]
    # Another call than the one he was asked about waits again.
    other = {**SEND, "params": {"session_id": "plan:2030-01-02:run"}}
    _send(rt, "Ja", _do(**other), said("Dan deze route."))
    assert sent == []
    model, _ = _send(rt, "Ja, doe maar", _do(**other), said("Verstuurd."))
    assert sent == ["plan:2030-01-02:run"]
    # The model of the next turn read which call his yes is for.
    assert "alleen na zijn ja" in json.dumps(model.requests[0]["messages"], ensure_ascii=False)


@pytest.mark.parametrize(
    ("asked", "reply"),
    [
        ("Deze route gaat naar je horloge.", "Ja, maar pas morgen"),
        ("Deze route gaat naar je horloge.", "Hoe ver is het?"),
        ("Zal ik hem versturen?", "Ja"),
        ("Zal ik hem naar Garmin sturen? Of eerst korter maken?", "Ja"),
    ],
)
def test_less_than_a_yes_to_one_question_sends_nothing(rt, sent, asked, reply):  # noqa: F811
    _send(rt, "Stuur de route", _do(**SEND), said(asked))
    _send(rt, reply, _do(**SEND), said("Ik wacht."))
    assert sent == []


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("article_add", {"section": "training", "title": "Mine", "body_md": "Do it."}),
        ("earlier_version", {"kind": "rule", "target": "X-1", "version": 1}),
        ("change_undo", {"subject": "kb_change", "change_id": 1}),
    ],
)
def test_what_the_coach_goes_by_waits_for_a_yes_and_is_shown(rt, action, params):  # noqa: F811
    assert chat_app.ACTIONS[action].asks == ()
    call = {"action": action, "params": params}
    _, answer = _send(rt, "Pas aan", _do(**call), said("Dit verandert er."))
    asked = next(t["ask"] for t in answer["tools"] if t.get("ask"))
    assert asked["params"] == params and asked["label"] == chat_app.ACTIONS[action].label
    assert not any(t.get("write") for t in answer["tools"])


def test_a_yes_with_a_number_picks_something_else(rt, sent):  # noqa: F811
    _send(rt, "Stuur de route", _do(**SEND), said("Deze route gaat naar je horloge."))
    _send(rt, "ok 2", _do(**SEND), said("Ik wacht."))
    assert not sent


def test_a_spoken_yes_is_not_enough(rt, sent):  # noqa: F811
    _send(rt, "Stuur de route", _do(**SEND), said("Deze route gaat naar je horloge."))
    page = {**seen(rt), "spoken": "live"}
    model, _ = _send(rt, "Ja", _do(**SEND), said("Typ je ja even."), page=page)
    assert sent == [] and "spoken" in _told(model)


def test_a_yes_from_a_page_that_ran_behind_does_nothing(rt, sent):  # noqa: F811
    _send(rt, "Stuur de route", _do(**SEND), said("Deze route gaat naar je horloge."))
    behind = seen(rt)
    _send(rt, "Stuur de route", _do(**SEND), said("Deze route gaat naar je horloge."))
    _send(rt, "Ja", _do(**SEND), said("Ik wacht."), page=behind)
    assert sent == []


def test_the_call_a_yes_leads_to_takes_only_its_own_arguments():
    """A race's name and date stand on the page; the tool takes a reason instead of them."""
    asked = {
        "action": chat_app.RACE_DELETE,
        "params": {"race_id": "race-a", "scope": "one", "name": "Example", "date": "2030-05-04"},
    }
    call = json.loads(chat_app.note(asked).split(": ", 1)[1].removesuffix("]"))
    assert call.pop("reason") and call == {"race_id": "race-a", "scope": "one"}
