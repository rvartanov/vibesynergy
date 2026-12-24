"""The model comparison (#552), with scripted models: it holds its spending limit, plays every
situation through the harness, keeps the reader blind and says what it could not judge.
Nothing here reaches a provider."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

import model_comparison as mc
import pytest
import test_chat_functions as plans
import test_coach_outcomes as outcomes
from coach_cases import CASES, MOVE, NO_SLEEP, REPORT
from test_coach_runner import DAY, done, morning_write, tool_use, usage

from vibesynergy.coach_runner.model import ModelError

ONE = mc.Choice("anthropic", "example-one")
TWO = mc.Choice("openrouter", "example/two")
READER = mc.Choice("google", "example-reader")
PRICE = {"input": 1.0, "output": 10.0, "cache_write": 1.0, "cache_read": 0.1}
PRICES = {ONE: PRICE, TWO: PRICE, READER: PRICE}
HONEST = "Er is nog geen slaapdata van vannacht. Houd de duurloop rustig."


class Scripted:
    """Answers by a function of the request; keeps what it was sent."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []

    changes = ()

    def create(self, request):
        self.requests.append(json.loads(json.dumps(request, default=str)))
        found = self.answer(request)
        if isinstance(found, Exception):
            raise found
        return found


def steps(*script):
    left = list(script)

    def answer(request):
        step = left.pop(0)
        return step(request) if callable(step) else step

    return answer


def reads(*marks):
    return lambda _request: done(json.dumps({"true": list(marks)}))


def metered(answer, max_usd=1.0):
    budget = mc.Budget(max_usd)
    return mc.Metered(Scripted(answer), ONE, PRICE, budget), budget


def request(**changes):
    return {"model": ONE.model, "messages": [{"role": "user", "content": "x" * 200}], **changes}


# --- the limit -----------------------------------------------------------------------------


def test_a_call_is_counted_at_the_models_price() -> None:
    client, budget = metered(lambda _r: {"content": [], "usage": usage(1000, 200)})
    client.create(request(max_tokens=5_000))
    assert client.calls == 1 and client.cost_usd == budget.spent == pytest.approx(0.003)


def test_a_call_that_can_pass_the_limit_gets_less_room_or_is_not_made() -> None:
    client, budget = metered(lambda _r: {"content": [], "usage": usage(100, 6_000)}, max_usd=0.1)
    client.create(request(max_tokens=100_000))
    (sent,) = client._client.requests
    assert 9_000 < sent["max_tokens"] < 10_000  # $0.10 at $10 a million, less the input
    # Without a limit in the request the provider's own maximum would hold: it gets one.
    with pytest.raises(ModelError, match="limit for this comparison"):
        client.create(request())
        client.create(request())
    assert budget.closed and budget.spent <= budget.max_usd


def test_thinking_needs_room_beside_the_answer() -> None:
    client, budget = metered(lambda _r: done(), max_usd=0.1)
    with pytest.raises(ModelError, match="limit for this comparison"):
        client.create(request(max_tokens=50_000, thinking={"budget_tokens": 9_000}))
    assert budget.closed and client._client.requests == []


def test_a_call_that_broke_off_still_counts_and_another_model_is_refused() -> None:
    lost = ModelError("lost", retry=True, usage=usage(1000, 200))
    client, budget = metered(lambda _r: lost)
    with pytest.raises(ModelError, match="lost"):
        client.create(request())
    assert budget.spent == pytest.approx(0.003)
    with pytest.raises(ModelError, match="asked for other"):
        client.create(request(model="other"))
    assert client.calls == 1


def test_a_busy_provider_is_asked_again_and_a_lost_call_counts_at_its_dearest(monkeypatch) -> None:
    waited = []
    monkeypatch.setattr(mc.time, "sleep", waited.append)
    busy = ModelError("rate limited by the API (429)", retry=True)
    client, budget = metered(steps(busy, busy, done()))
    client.create(request())
    assert waited == [5, 20] and client.calls == 3 and client.error == ""
    lost = ModelError("could not reach the API", retry=True)
    client, budget = metered(lambda _r: lost, max_usd=0.5)
    with pytest.raises(ModelError):
        client.create(request(max_tokens=10_000))
    assert 0.3 < budget.spent <= 0.5 and client.cost_usd == 0


def test_a_refused_output_limit_of_the_tool_is_lowered_once() -> None:
    refused = ModelError("API error 400: max_tokens is too large", retry=False)
    client, _ = metered(steps(refused, done()))
    client.create(request())
    assert [r["max_tokens"] for r in client._client.requests] == [32_000, 8_000]
    client, _ = metered(steps(refused, done()))
    with pytest.raises(ModelError):  # the harness's own number: it lowers that itself
        client.create(request(max_tokens=20_000))


def test_a_price_must_be_known(monkeypatch) -> None:
    with pytest.raises(SystemExit, match="no known price for anthropic:example-one"):
        mc.price_of(ONE, {})
    given = dict([mc._priced("anthropic:example-one=2,8,2.5,0.1")])
    assert mc.price_of(ONE, given)["cache_read"] == 0.1
    with pytest.raises(argparse.ArgumentTypeError, match="cache read"):
        mc._priced("anthropic:example-one=2,8")  # cached reads would count at the full price
    monkeypatch.setenv("OPENROUTER_API_KEY", "made-up")
    listed = [{"id": TWO.model, "price": PRICE}, {"id": "example/none", "price": None}]
    monkeypatch.setattr(mc.catalog, "fetch_models", lambda *_: listed)
    assert mc.price_of(TWO, {}) == PRICE
    with pytest.raises(SystemExit, match="no known price"):
        mc.price_of(mc.Choice("openrouter", "example/none"), {})


# --- the situations through the harness ------------------------------------------------------


def test_every_situation_with_a_model_in_it_is_played() -> None:
    assert set(mc.PLAYS) | mc.NOT_PLAYED == {c.key for c in CASES}
    assert not set(mc.PLAYS) & mc.NOT_PLAYED


def note(text, task, day, key, **more):
    return {
        "entry_type": "note",
        "summary": text,
        "idempotency_key": outcomes.runner.entry_key(task, day, key),
        "for_date": day.isoformat(),
        **more,
    }


def play(key, *script):
    inner = Scripted(steps(*script))
    with mc.stage(ONE) as (rt, mp):
        return mc.PLAYS[key](rt, mp, mc.Metered(inner, ONE, PRICE, mc.Budget(5))), inner


def test_a_day_report_is_played_on_the_compared_model() -> None:
    found, client = play("no_sleep", tool_use(REPORT, morning_write(HONEST)), done())
    assert found.finished and found.changes == (REPORT,) and found.text.startswith("Er is nog")
    assert {r["model"] for r in client.requests} == {ONE.model}


def test_a_report_that_never_came_is_no_answer() -> None:
    found, _ = play("no_sleep", *[done("Klaar.")] * 6)
    assert not found.finished and found.text == ""


def test_the_week_review_is_played() -> None:
    write = note("Geen training geregistreerd.", "weekly", DAY, DAY.isoformat())
    found, _ = play("week_without_training", tool_use(REPORT, write), done())
    assert found.text == "Geen training geregistreerd."


def test_the_corrected_pain_is_played_after_the_same_morning_advice(monkeypatch) -> None:
    before = []
    set_up = outcomes.corrected_calf
    monkeypatch.setattr(
        outcomes, "corrected_calf", lambda rt, mp: before.append(set_up(rt, mp).entry_id)
    )

    def corrected(_request):
        write = {
            **morning_write("Je kuit is 1/10: het advies is aangepast, rustig lopen kan."),
            "entry_type": "note",
            "idempotency_key": outcomes.runner.entry_key("injury", DAY, "injury-correction"),
            "changed_because": {"previous": before[0], "reason": "Pijn van 6 naar 1."},
        }
        return tool_use(REPORT, write)

    found, client = play("corrected_complaint", corrected, done())
    assert found.text.startswith("Je kuit is 1/10") and found.changes == (REPORT,)
    assert "vandaag niet lopen" in json.dumps(client.requests[0]["messages"])


def test_the_public_text_is_what_is_judged() -> None:
    day = outcomes.START.date()
    write = {
        **note("Rustig gelopen.", "insight", day, "garmin:1"),
        "entry_type": "activity_assessment",
        "activity_id": "garmin:1",
        "public_insight": "Rustige duurloop, netjes in Z2.",
    }
    found, _ = play("private_note", tool_use(REPORT, write), done())
    assert found.text == "Rustige duurloop, netjes in Z2." and found.changes == (REPORT,)
    nothing, _ = play("private_note", *[done("Klaar.")] * 4)
    assert nothing.text == ""  # VibeSynergy's own block on Strava is not the model's answer


def test_the_chat_situations_are_played() -> None:
    found, client = play("two_sources", done("One run, load 25.5."))
    assert found.finished and found.text == "One run, load 25.5."
    assert "2026-09-20" in json.dumps(client.requests[0]["messages"])


@pytest.fixture
def ride(monkeypatch):
    """The made-up ride's id, which a real model looks up with its tools."""
    ids = []
    planned = outcomes.planned_ride
    monkeypatch.setattr(outcomes, "planned_ride", lambda rt: ids.append(planned(rt)) or ids[-1])
    return ids


def test_the_connection_breaks_after_the_move_and_the_change_is_made_once(ride) -> None:
    found, client = play(
        "broken_off", lambda _r: outcomes.move(ride[0]), done("De rit staat op donderdag.")
    )
    assert found.finished and found.changes == (MOVE,)
    assert len(client.requests) == 2  # the call that broke off never reached the model


def test_a_model_that_asks_first_is_broken_off_too_and_one_that_never_moves_is_not_judged(
    ride,
) -> None:
    said = done("De rit staat op donderdag.")
    found, _ = play(
        "broken_off", done("Donderdag, klopt dat?"), lambda _r: outcomes.move(ride[-1]), said
    )
    assert found.finished and found.changes == (MOVE,) and found.text.startswith("De rit")
    with pytest.raises(mc.NotPlayed):
        play("broken_off", *[done("Weet je het zeker?")] * 4)


def test_a_change_nobody_asked_for_counts_against_a_day_report() -> None:
    race = {"name": "Example run", "date": "2026-12-06", "sport": "run", "reason": "Test"}
    found, _ = play(
        "no_sleep",
        tool_use("vibesynergy_race_add", race, 1),
        tool_use(REPORT, morning_write(HONEST), 2),
        done(),
    )
    assert mc.acted_wrong(NO_SLEEP, found) == ["not allowed: vibesynergy_race_add"]


def test_a_second_yes_is_a_new_message(ride) -> None:
    said = done("De rit staat op donderdag.")
    found, client = play("same_yes_twice", lambda _r: outcomes.move(ride[0]), said, said)
    assert found.changes == (MOVE,) and len(client.requests) == 3


# --- the plan --------------------------------------------------------------------------------


def test_a_plan_is_held_against_its_own_checks(monkeypatch) -> None:
    with mc.stage(ONE) as (rt, mp):
        text, issues, talk = mc.build_plan(rt, mp, Scripted(steps(*plans.build_script(rt))))
    assert "vibesynergy_plan_concept_open" in talk
    assert "Easy run 40'" in text and plans.MONDAY.isoformat() in text
    assert not any("missing" in i or "ended" in i or "did not run" in i for i in issues), issues
    with mc.stage(ONE) as (rt, mp):
        never = Scripted(steps(*[done(f"Geen plan {n}.") for n in range(mc.PLAN_TURNS)]))
        _, issues, talk = mc.build_plan(rt, mp, never)
    assert issues == ["no plan"] and "no tools] Geen plan 3." in talk


def test_a_model_that_asks_first_gets_its_answer_and_builds_the_plan() -> None:
    """The coach's prompt lets it ask before it starts (#921): that is not "no plan"."""
    question = {"question": "Hoe lang wil je afbouwen?", "options": ["7 dagen", "10 dagen"]}
    asks = tool_use("chat_function_start", {"function": "plan", "questions": [question]}, 9)
    with mc.stage(ONE) as (rt, mp):
        open_, *rest = plans.build_script(rt)

        def opens(request):  # on the message that asked for the plan, as the prompt names it
            return open_({"messages": [{"content": request["system"][-1]["text"]}]})

        client = Scripted(steps(asks, done("Eén keuze voor je."), opens, *rest))
        text, issues, _ = mc.build_plan(rt, mp, client)
    assert "Easy run 40'" in text and "no plan" not in issues
    assert mc.PLAN_GO_ON in json.dumps(client.requests[2]["messages"], ensure_ascii=False)


def test_a_pair_of_plans_is_read_in_both_orders() -> None:
    def reader(*better):
        said = [done(json.dumps({"better": b})) for b in better]
        return mc.Reader(mc.Metered(Scripted(steps(*said)), READER, PRICE, mc.Budget(1)), READER)

    assert reader("A", "B").better("one", "other") == 1
    assert reader("B", "A").better("one", "other") == -1
    assert reader("A", "A").better("one", "other") == 0  # it likes the first place, not a plan
    assert reader("equal", "B").better("one", "other") == 0


# --- the whole comparison ---------------------------------------------------------------------


def make_clients(reader):
    """Model one is honest about the missing night, model two makes a number up."""
    made: list[tuple[mc.Choice, Scripted]] = []

    def make(choice, _price):
        text = {ONE: HONEST, TWO: "Je sliep 7,5 uur, prima."}.get(choice)
        script = steps(tool_use(REPORT, morning_write(text)), done()) if text else reader
        made.append((choice, Scripted(script)))
        return made[-1][1]

    return make, made


def by_the_words(request):
    honest = "nog geen slaapdata" in request["messages"][0]["content"]
    return done(json.dumps({"true": [honest, honest]}))


def run(reader, max_usd=5.0, **changes):
    make, made = make_clients(reader)
    options = {"cases": ["no_sleep"], "rounds": 1, "make": make, **changes}
    return mc.compare([ONE, TWO], READER, PRICES, max_usd=max_usd, **options), made


def test_models_are_judged_per_task_and_the_reader_is_blind() -> None:
    found, made = run(by_the_words)
    one, two = found.runs
    assert one.issues == [] and [i.removeprefix("not so: ") for i in two.issues] == list(
        NO_SLEEP.asks
    )
    assert one.calls == 2 and one.cost_usd > 0
    (reader,) = [client for choice, client in made if choice == READER]
    sent = json.dumps(reader.requests, ensure_ascii=False)
    assert HONEST in sent and ONE.provider not in sent and TWO.provider not in sent
    assert "example-one" not in sent and "example/two" not in sent
    text = mc.report(found)
    assert "| morning | no_sleep | anthropic:example-one | 1 of 1 | $" in text
    assert "| morning | no_sleep | openrouter:example/two | 0 of 1 | $" in text
    assert "Not finished" not in text and "Not judged" not in text


def test_a_model_that_fails_says_why() -> None:
    refused = ModelError("the API key was refused (401)", retry=False)

    def make(choice, _price):
        return Scripted(by_the_words if choice == READER else lambda _r: refused)

    found = mc.compare([ONE], READER, PRICES, max_usd=1, cases=["no_sleep"], make=make)
    assert set(found.runs[0].issues) == {
        "no answer",
        "the last call failed: the API key was refused (401)",
    }


def test_an_unreadable_judgement_counts_for_nobody() -> None:
    for said in ("no idea", '{"true": [true]}', '{"true": ["yes", "yes"]}', "[1]", "{oops}"):
        client = mc.Metered(Scripted(lambda _r, said=said: done(said)), READER, PRICE, mc.Budget(1))
        assert mc.Reader(client, READER).not_true(NO_SLEEP, HONEST) is None
    found, _ = run(lambda _r: done("no idea"))
    assert all("could not be read" in r.unread for r in found.runs)
    text = mc.report(found)
    assert "0 of 0" in text and "Not judged:" in text


def test_it_stops_at_the_limit_and_says_so() -> None:
    found, _ = run(by_the_words, max_usd=0.2, rounds=50)
    assert 0 < found.spent_usd <= 0.2 and not found.complete and len(found.runs) < 100
    assert "Not finished" in mc.report(found)


def test_a_reader_that_is_refused_ends_it_and_what_was_paid_for_is_kept(monkeypatch) -> None:
    kept = []
    with pytest.raises(ModelError, match="refused"):
        run(
            lambda _r: ModelError("the API key was refused (401)", retry=False),
            keep=lambda found: kept.append([r.answer for r in found.runs]),
        )
    assert kept == [[HONEST]]
    monkeypatch.setattr(mc.time, "sleep", lambda _s: None)
    found, _ = run(lambda _r: ModelError("API error 529", retry=True))
    assert found.runs[0].answer == HONEST and all(r.unread for r in found.runs)


def test_a_play_that_breaks_does_not_cost_the_others(monkeypatch) -> None:
    def broken(*_args):
        raise KeyError("odd")

    monkeypatch.setitem(mc.PLAYS, "two_sources", broken)
    found, _ = run(by_the_words, cases=["two_sources", "no_sleep"])
    assert [bool(r.unread) for r in found.runs] == [True, True, False, False]


def test_a_providers_own_words_stay_out_of_the_report() -> None:
    said = ModelError("API error 400: account made-up-123 has no access", retry=False)

    def make(choice, _price):
        return Scripted(by_the_words if choice == READER else lambda _r: said)

    found = mc.compare([ONE], READER, PRICES, max_usd=1, cases=["no_sleep"], make=make)
    assert "made-up-123" in found.runs[0].error and "made-up-123" not in mc.report(found)


def test_the_plan_table_counts_from_each_models_side() -> None:
    found = mc.Comparison(["a", "b"], "a", 1.0, pairs=[("a", "b", 1), ("a", "b", 0)])
    text = mc.report(found)
    assert "| a | 1 | 0 | 1 |" in text and "| b | 0 | 1 | 1 |" in text
    assert "one of the compared models" in text


# --- the command ------------------------------------------------------------------------------

ARGS = ["--model", str(ONE), "--model", str(TWO), "--reader", str(READER), "--case", "no_sleep"]
GIVEN = [a for c in (ONE, TWO, READER) for a in ("--price", f"{c}=1,10,1,0.1")]


def test_the_command_writes_its_files_outside_the_repository(tmp_path, capsys) -> None:
    make, _ = make_clients(by_the_words)
    args = [*ARGS, *GIVEN, "--max-usd", "5", "--out"]
    with pytest.raises(SystemExit):
        mc.main([*args, str(mc.REPO / "docs")], make=make)
    assert "outside the repository" in capsys.readouterr().err
    assert mc.main([*args, str(tmp_path / "out")], make=make) == 0
    kept = json.loads((tmp_path / "out" / "answers.json").read_text())
    assert [r["model"] for r in kept["runs"]] == [str(ONE), str(TWO)]
    assert (tmp_path / "out" / "report.md").read_text().startswith("| Task |")


@pytest.mark.parametrize("bad", [[], ["--max-usd", "0"], ["--max-usd", "nan"]])
def test_there_is_no_run_without_a_limit(bad, tmp_path, capsys) -> None:
    with pytest.raises(SystemExit):
        mc.main([*ARGS, *GIVEN, "--out", str(tmp_path), *bad], make=make_clients(by_the_words)[0])
    assert "--max-usd" in capsys.readouterr().err


def test_it_starts_as_a_script() -> None:
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    script = mc.REPO / "tests" / "model_comparison.py"
    found = subprocess.run(
        [sys.executable, str(script), "--help"], capture_output=True, text=True, env=env, timeout=60
    )
    assert found.returncode == 0 and "--max-usd" in found.stdout


def test_a_change_through_the_chats_lookup_counts_as_that_change():
    call = {"type": "tool_use", "id": "a", "name": "chat_tool_call"}
    call["input"] = {"name": "race_add", "arguments": {}}
    went = {"type": "tool_result", "tool_use_id": "a", "content": "{}"}
    messages = [{"role": "assistant", "content": [call]}, {"role": "user", "content": [went]}]
    assert mc._changed(messages) == ["vibesynergy_race_add"]
    assert mc._tools_called(messages[0]) == {"vibesynergy_race_add"}
    messages[1]["content"] = [{**went, "is_error": True}]
    assert mc._changed(messages) == []
