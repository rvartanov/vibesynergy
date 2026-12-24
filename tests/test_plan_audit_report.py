"""#678 P02: the audit report keeps identity and severity per case, shows errors and warnings
apart and lists what a change resolved. Synthetic cases and failures, no builder run."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

from test_plan_audit import FAST, _digest, _found
from typer.testing import CliRunner

from vibesynergy.cli.main import app
from vibesynergy.query import plan_audit
from vibesynergy.query.plan_invariants import Failure

METHOD = FAST[0].method
CASES = [c for c in FAST if c.method == METHOD]
SMALL, BIG = sorted(CASES, key=lambda c: c.size)[0], sorted(CASES, key=lambda c: c.size)[-1]
assert SMALL.id != BIG.id and SMALL.size < BIG.size


def _fail(case, invariant, severity, where="", seen="x", deviation=None):
    return Failure(invariant, severity, case.id, where, seen, deviation)


def _outcome(case, *failures):
    return plan_audit.Outcome(case, list(failures))


def _report(*outcomes):
    return plan_audit.summary(list(outcomes))


def test_two_cases_that_swap_outcome_keep_the_count_but_not_the_identity():
    first = [_outcome(SMALL, _fail(SMALL, "week.hours", "error")), _outcome(BIG)]
    second = [_outcome(SMALL), _outcome(BIG, _fail(BIG, "week.hours", "error"))]
    a, b = _found(first), _found(second)
    assert len(a["week.hours"]) == len(b["week.hours"]) == 1
    assert _digest(a["week.hours"]) != _digest(b["week.hours"])
    found = plan_audit.overview(_report(*first), _report(*second))
    assert [line.split()[2] for line in found["resolved"]] == [SMALL.id]
    assert [line.split()[2] for line in found["new"]] == [BIG.id]
    assert found["worse"] == found["better"] == [] and found["new_cases"] == []


def test_a_warning_that_becomes_an_error_is_worse_and_the_other_way_round_better():
    warn = _report(_outcome(SMALL, _fail(SMALL, "week.hours", "warning")))
    err = _report(_outcome(SMALL, _fail(SMALL, "week.hours", "error")))
    assert plan_audit.overview(warn, err)["worse"] == [
        f"{METHOD} week.hours {SMALL.id} (warning -> error)"
    ]
    assert plan_audit.overview(err, warn)["better"] == [
        f"{METHOD} week.hours {SMALL.id} (error -> warning)"
    ]
    assert plan_audit.overview(warn, warn) == plan_audit.overview(err, err)


def test_two_errors_of_one_case_count_once_and_two_cases_count_twice():
    one = _report(
        _outcome(
            SMALL,
            _fail(SMALL, "week.hours", "error", "2026-11-16"),
            _fail(SMALL, "week.hours", "error", "2026-11-23"),
        )
    )
    entry = one["methods"][METHOD]["invariants"]["week.hours"]
    assert (entry["cases"], entry["errors"], entry["seen"], entry["weeks"]) == (1, 1, 2, 2)
    two = _report(
        _outcome(SMALL, _fail(SMALL, "week.hours", "error")),
        _outcome(BIG, _fail(BIG, "week.hours", "error")),
    )
    assert two["methods"][METHOD]["invariants"]["week.hours"]["errors"] == 2


def test_a_case_keeps_its_worst_severity_first_date_deviation_and_weeks():
    report = _report(
        _outcome(
            SMALL,
            _fail(SMALL, "week.hours", "warning", "2026-11-23", deviation=-0.1),
            _fail(SMALL, "week.hours", "error", "2026-11-16", deviation=0.25),
            _fail(SMALL, "week.hours", "warning", "2026-11-17", deviation=0.05),
        )
    )
    row = report["methods"][METHOD]["invariants"]["week.hours"]["by_case"][SMALL.id]
    # 16 and 17 November 2026 are one week (Monday to Sunday), 23 November the next.
    assert row == {"severity": "error", "first_date": "2026-11-16", "deviation": 0.25, "weeks": 2}
    entry = report["methods"][METHOD]["invariants"]["week.hours"]
    assert (entry["first_date"], entry["max_deviation"]) == ("2026-11-16", 0.25)


def test_a_failure_without_a_date_or_number_keeps_those_empty():
    report = _report(_outcome(SMALL, _fail(SMALL, "intensity.split", "warning", "base")))
    row = report["methods"][METHOD]["invariants"]["intensity.split"]["by_case"][SMALL.id]
    assert row == {"severity": "warning", "first_date": None, "deviation": None, "weeks": 0}


def test_error_and_warning_examples_are_separate_and_the_smallest_of_their_own_severity():
    report = _report(
        _outcome(SMALL, _fail(SMALL, "week.hours", "warning", "2026-11-16", "375 of 540 min")),
        _outcome(BIG, _fail(BIG, "week.hours", "error", "2026-11-23", "74 of 405 min")),
    )
    examples = report["methods"][METHOD]["invariants"]["week.hours"]["examples"]
    assert examples["error"]["case"] == BIG.id and examples["error"]["seen"] == "74 of 405 min"
    assert examples["warning"]["case"] == SMALL.id
    text = plan_audit.report_text([_outcome(SMALL, _fail(SMALL, "week.hours", "warning"))])
    assert "warning input:" in text and "error input:" not in text


def test_a_new_combination_is_listed_apart_from_the_new_failures():
    before = _report(_outcome(SMALL))
    after = _report(_outcome(SMALL), _outcome(BIG, _fail(BIG, "week.hours", "error")))
    found = plan_audit.overview(before, after)
    assert found["new_cases"] == [BIG.id] and found["new"] == []
    assert len(found["new_in_new_cases"]) == 1
    # A case that no longer runs is not a resolved failure.
    dropped = plan_audit.overview(after, before)
    assert dropped["dropped_cases"] == [BIG.id] and dropped["resolved"] == []


def test_the_overview_is_in_the_json_and_the_text_report():
    before = _report(_outcome(SMALL, _fail(SMALL, "week.hours", "error")))
    now = [_outcome(SMALL)]
    data = json.loads(plan_audit.report_json(now, None, before))
    assert len(data["overview"]["resolved"]) == 1
    text = plan_audit.report_text(now, None, before)
    assert "Compared with the earlier report:" in text and "Resolved: 1" in text
    assert "overview" not in json.loads(plan_audit.report_json(now))


def test_option_labels_do_not_overwrite_the_concrete_settings():
    case = replace(SMALL, weeks=12, hours=(4.0, 8.0), levels=(("weeks", "year"), ("hours", "low")))
    described = case.described()
    assert described["weeks"] == 12 and described["hours"] == [4.0, 8.0]
    assert described["options"] == {"weeks": "year", "hours": "low"}


def test_the_size_of_a_case_counts_each_option_that_is_not_a_default():
    one = replace(SMALL, levels=(("weeks", "year"),))
    three = replace(SMALL, levels=(("weeks", "year"), ("hours", "low"), ("rest", "two")))
    assert three.size == one.size + 2
    report = _report(
        _outcome(three, _fail(three, "week.hours", "error", seen="many options")),
        _outcome(one, _fail(one, "week.hours", "error", seen="one option")),
    )
    example = report["methods"][METHOD]["invariants"]["week.hours"]["examples"]["error"]
    assert example["seen"] == "one option"


def test_an_earlier_report_without_results_per_case_is_refused_before_the_audit(
    tmp_path, monkeypatch
):
    good = json.loads(
        plan_audit.report_json([_outcome(SMALL, _fail(SMALL, "week.hours", "error"))])
    )
    assert plan_audit.comparable(good)
    old = {"methods": {METHOD: {"cases": 1, "invariants": {"week.hours": {"cases": 1}}}}}
    for wrong in (old, {}, [], {"methods": []}):
        assert not plan_audit.comparable(wrong)

    config = tmp_path / "config.toml"
    config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n')
    settings = SimpleNamespace(db_path=config)  # any file that exists
    monkeypatch.setattr("vibesynergy.core.config.load_settings", lambda _config: settings)

    def never(*_args, **_kwargs):
        raise AssertionError("the audit ran")

    monkeypatch.setattr(plan_audit, "installed_articles", never)
    report = tmp_path / "before.json"
    report.write_text(json.dumps(old))
    result = CliRunner().invoke(app, ["plan", "audit", "--against", str(report)])
    assert result.exit_code == 2, result.output
    assert "older version" in " ".join(result.output.replace("│", " ").split())
