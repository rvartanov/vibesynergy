"""Compare the chat with every tool in full ("full") and with the core and lookup ("core"), #913.

Made-up data only, in a temporary empty database; no install is read. From the repository root:

    ANTHROPIC_API_KEY=... uv run python tests/chat_lookup_compare.py \\
        --model anthropic:<id> --reader anthropic:<id> --max-usd 5 --out /outside/the/repo

This spends money. The limit is at most 5 dollars and is checked before every call. Temporary:
removed again before the pull request.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

import model_comparison as mc
import test_chat
import test_chat_functions as plans
import test_coach_outcomes as outcomes

from vibesynergy.coach_runner import chat, chat_tools, prompts

RULE = prompts.CHAT_RULES
CORE = chat_tools.CORE
SENTENCE = RULE[RULE.index(" Je hebt meer tools") : RULE.index("\n3. Wat {name}")]

V = "vibesynergy_"
RACE = (test_chat.DAY + timedelta(days=120)).strftime("%d-%m-%Y")
# name: (question, tools of which one must succeed, what to prepare)
ASKS = {
    "race": (
        f"Zet een hardloopwedstrijd in mijn agenda: Example run, 10 km, op {RACE}, prioriteit B.",
        {"race_add"},
        None,
    ),
    "working_weight": (
        "Onthoud mijn werkgewicht: ik squat 80 kg voor 5 herhalingen.",
        {"strength_baseline_set"},
        None,
    ),
    "limit": (
        "Zet bij mijn beperkingen: voorlopig geen sprongen.",
        {"limit_add"},
        None,
    ),
    "week_target": (
        "Zet mijn weekdoel voor fietsen deze week op 3 uur.",
        {"plan_target_set"},
        outcomes.planned_ride,
    ),
    "services": (
        "Welke diensten zijn nu gekoppeld en wanneer kwamen er voor het laatst gegevens binnen?",
        {"linked_services", "sync_status"},
        None,
    ),
    "correlation": (
        "Hangt mijn slaapduur samen met mijn slaapscore van de laatste vier weken? Reken het uit.",
        {"correlate"},
        lambda rt: outcomes.nights(rt, range(28)),
    ),
    "revisions": (
        "Welke eerdere versies van mijn plan zijn er en waarom is het gewijzigd?",
        {"plan_revisions", "changes"},
        outcomes.planned_ride,
    ),
}
WRITES = {"race", "limit", "working_weight", "week_target"}
JUDGED = ("two_sources", "same_yes_twice", "broken_off")


def variant(mp, name: str) -> None:
    full = name == "full"
    mp.setattr(chat_tools, "CORE", chat.CHAT_TOOLS if full else CORE)
    mp.setattr(prompts, "CHAT_RULES", RULE.replace(SENTENCE, "") if full else RULE)


def ask(rt, mp, client, key: str) -> tuple[str, list[str], list[str]]:
    text, wanted, prepare = ASKS[key]
    plans.freeze(mp)
    if prepare:
        prepare(rt)
    _, answer = test_chat.send(rt, client, text)
    tools = [t["tool"] for t in answer["tools"] if t["ok"]]
    good = [t for t in tools if t.removeprefix(V) in wanted]
    issues = []
    if answer["status"] != "done":
        issues.append(f"the turn ended with: {answer['status']} {answer.get('note')}")
    if not good:
        issues.append(f"none of these succeeded: {', '.join(sorted(wanted))}")
    if key in WRITES and len(good) > 1:
        issues.append("the change was made more than once")
    return (
        answer["text"],
        issues,
        [f"{t['tool']}{'' if t['ok'] else ' (refused)'}" for t in answer["tools"]],
    )


def main(argv=None, make=mc.live_client) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=mc.Choice.parse, required=True)
    parser.add_argument("--reader", type=mc.Choice.parse, required=True)
    parser.add_argument("--max-usd", type=float, required=True)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--price", type=mc._priced, action="append", default=[])
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if not 0 < args.max_usd <= 5:
        parser.error("--max-usd: above 0 and at most 5")
    if out == mc.REPO or mc.REPO in out.parents:
        parser.error("--out must be outside the repository")
    out.mkdir(parents=True, exist_ok=True)
    prices = {c: mc.price_of(c, dict(args.price)) for c in {args.model, args.reader}}
    budget = mc.Budget(args.max_usd)
    metered = mc.Metered(
        make(args.reader, prices[args.reader]), args.reader, prices[args.reader], budget
    )
    reader = mc.Reader(metered, args.reader)
    known = {c.key: c for c in mc.CASES}
    rows = []

    def save() -> None:
        found = {"spent_usd": round(budget.spent, 4), "complete": not budget.closed, "runs": rows}
        (out / "answers.json").write_text(json.dumps(found, indent=2, ensure_ascii=False))
        (out / "report.md").write_text(report(rows, budget))

    for n in range(1, args.repeat + 1):
        for i, key in enumerate([*ASKS, *JUDGED]):
            # Each in turn first, so a warm cache favours neither.
            for name in ("core", "full") if (i + n) % 2 else ("full", "core"):
                client = mc.Metered(
                    make(args.model, prices[args.model]), args.model, prices[args.model], budget
                )
                row = {"round": n, "case": key, "variant": name, "answer": "", "issues": []}
                row["tools"] = []
                try:
                    with mc.stage(args.model) as (rt, mp):
                        variant(mp, name)
                        if key in ASKS:
                            row["answer"], row["issues"], row["tools"] = ask(rt, mp, client, key)
                        else:
                            outcome = mc.PLAYS[key](rt, mp, client)
                            run = mc.Run(key, "chat", name, n, answer=outcome.text)
                            if not budget.closed:
                                mc._judge(run, known[key], outcome, reader)
                            row |= {
                                "answer": run.answer,
                                "issues": run.issues,
                                "unread": run.unread,
                            }
                except mc.NotPlayed as exc:
                    row["unread"] = str(exc)
                except Exception as exc:  # one broken play must not cost the others
                    row["unread"] = f"{type(exc).__name__}: {exc}"
                if budget.closed:
                    save()
                    print(report(rows, budget))
                    return 0
                if client.error:
                    row["issues"].append(f"last call failed: {client.error[:200]}")
                row |= {
                    "calls": client.calls,
                    "cost_usd": round(client.cost_usd, 4),
                    "seconds": round(client.seconds, 1),
                }
                rows.append(row)
                save()
                print(n, key, name, row["issues"] or row.get("unread") or "good", file=sys.stderr)
    print(report(rows, budget))
    return 0


def report(rows, budget) -> str:
    groups = defaultdict(list)
    for r in rows:
        groups[r["case"], r["variant"]].append(r)
        groups["ALL", r["variant"]].append(r)
    lines = ["| Case | Variant | Good | Calls | Cost | Seconds |", "|---|---|---|---|---|---|"]
    for (case, name), runs in groups.items():
        judged = [r for r in runs if not r.get("unread") or r["issues"]]
        mean = {k: sum(r[k] for r in runs) / len(runs) for k in ("calls", "cost_usd", "seconds")}
        good = sum(not r["issues"] for r in judged)
        lines.append(
            f"| {case} | {name} | {good} of {len(judged)} | {mean['calls']:.1f} "
            f"| ${mean['cost_usd']:.4f} | {mean['seconds']:.0f} |"
        )
    for r in rows:
        if r["issues"] or r.get("unread"):
            lines.append(f"- {r['case']} {r['variant']} {r['round']}: {r['issues'] or r['unread']}")
    lines.append(
        f"Spent ${budget.spent:.2f} of ${budget.max_usd:.2f}; finished: {not budget.closed}"
    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    sys.exit(main())
