"""The KB-write gate of the plan builder (#290 phase C).

A change to the articles the builder reads (``method-*``, ``season-method`` and
``workout-method``) can break plans as surely as a code change. Before such a change takes
effect without the athlete approving it case by case (``vibesynergy_kb_upsert``, a grounded
or editorial ``vibesynergy_kb_propose_change``, the product seed sync), this gate builds the
audit's fast cases of the affected methods twice, in scratch databases: once with the KB as
it is, once with the changed article. When the change brings error-level invariant
failures the KB does not have now, it is refused with the list, and the change stays a
proposal (or is not written).

Kept fast and bounded:

- a change outside the fenced ``toml`` blocks (the text a reader sees, not a value the
  builder reads) runs nothing;
- ``method-<id>``: the fast cases of that method only;
- ``season-method`` and ``workout-method`` are read by every method: one case per method,
  its first sport and distance at the method's defaults (``plan_audit.base_cases``);
- the revision checks are left out, the "before" run is cached per KB text (a passed
  check's "after" is the next change's "before"), and the whole check has a time limit.
  A check that does not finish in time refuses too: the change then waits for the
  athlete, who decides.

"New" is counted per method and invariant: it fails in a larger share of the cases than it
does now. A method that is not in the KB yet has no "now"; for it only the invariants that
must always hold (``plan_audit.ALWAYS``) count. All cases are made up (``plan_audit``)."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Seconds the whole check may take (both runs). The fast cases of one method take 20 to
# 50 s per run on a small machine; a cached "before" halves that.
TIMEOUT = 180.0
SHARED = ("season-method", "workout-method")
PREFIX = "method-"
_TOML = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
# The "before" runs, per KB text and method set; a handful is plenty.
_BASELINES: dict[str, tuple[dict[tuple[str, str], int], dict[str, int]]] = {}
_BASELINE_KEEP = 8


class Timeout(Exception):
    """The check ran out of time."""


class Refused(ValueError):
    """The change would break plans; ``verdict`` says how."""

    def __init__(self, verdict: Verdict) -> None:
        super().__init__(verdict.message())
        self.verdict = verdict


@dataclass
class Verdict:
    """What the gate found for one changed article."""

    slug: str
    checked: bool = False  # the cases ran
    reason: str | None = None  # why nothing ran: "not_gated", "no_builder_values"
    methods: list[str] = field(default_factory=list)
    cases: int = 0
    seconds: float = 0.0
    new: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    timed_out: bool = False
    timeout: float = TIMEOUT

    @property
    def ok(self) -> bool:
        return not self.new and not self.problems and not self.timed_out

    def message(self) -> str:
        if self.ok:
            if not self.checked:
                return f"{self.slug}: no value the plan builder reads changed."
            return (
                f"{self.slug}: the plan check found no new failures "
                f"({self.cases} cases of {', '.join(self.methods)}, {self.seconds:.0f} s)."
            )
        lines = [f"{self.slug}: this change is not applied, because it would break plans."]
        if self.problems:
            lines.append("The method no longer reads: " + ", ".join(self.problems) + ".")
        if self.timed_out:
            lines.append(
                f"The plan check did not finish within {self.timeout:.0f} s, so it could not "
                "show the change is safe. Propose it instead; the athlete decides."
            )
        for item in self.new:
            lines.append(
                f"- {item['method']}: {item['invariant']} fails in {item['after']} of "
                f"{item['cases_after']} cases (now {item['before']} of {item['cases_before']})"
                + (f"; e.g. {item['seen']}" if item.get("seen") else "")
            )
        return "\n".join(lines)

    def as_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "ok": self.ok,
            "checked": self.checked,
            "reason": self.reason,
            "methods": self.methods,
            "cases": self.cases,
            "seconds": round(self.seconds, 1),
            "new": self.new,
            "problems": self.problems,
            "timed_out": self.timed_out,
            "message": self.message(),
        }


def gated(slug: str | None) -> bool:
    """Whether the builder reads this article (the gate looks at its changes)."""
    return bool(slug) and (slug in SHARED or str(slug).startswith(PREFIX))


def builder_values(body_md: str | None) -> list[str]:
    """The fenced ``toml`` blocks of an article: what the builder reads of it."""
    return [m.group(1).strip() for m in _TOML.finditer(body_md or "")]


def check_article(
    engine: Any,
    slug: str,
    body_md: str | None,
    *,
    timeout: float | None = None,
    where: Path | None = None,
) -> Verdict:
    """The gate's verdict on giving ``slug`` the text ``body_md`` (None: no text change),
    within ``timeout`` seconds (default ``TIMEOUT``). The database behind ``engine`` is
    only read."""
    from vibesynergy.query import plan_audit

    timeout = TIMEOUT if timeout is None else timeout
    verdict = Verdict(slug=slug, timeout=timeout)
    if not gated(slug) or body_md is None:
        verdict.reason = "not_gated"
        return verdict
    before = plan_audit.current_articles(engine)
    old = next((a for a in before if a["slug"] == slug), None)
    if old is not None and builder_values(old.get("body_md")) == builder_values(body_md):
        verdict.reason = "no_builder_values"
        return verdict
    after = [a for a in before if a["slug"] != slug] + [
        {**(old or {"slug": slug, "title": slug, "topic": _topic(slug)}), "body_md": body_md}
    ]
    deadline = time.monotonic() + timeout
    began = time.monotonic()
    try:
        _run(verdict, before, after, deadline, where)
    except Timeout:
        verdict.timed_out = True
    verdict.seconds = time.monotonic() - began
    return verdict


def refuse_if_worse(engine: Any, slug: str, body_md: str | None, **kwargs: Any) -> Verdict:
    """``check_article``, raising ``Refused`` when the change would break plans."""
    verdict = check_article(engine, slug, body_md, **kwargs)
    if not verdict.ok:
        raise Refused(verdict)
    return verdict


def _topic(slug: str) -> str:
    from vibesynergy.query import plan_methods

    return plan_methods.TOPIC if slug.startswith(PREFIX) else slug


def _defs(articles: list[dict[str, Any]]) -> dict[str, Any]:
    from vibesynergy.query import plan_methods

    return {
        d.id: d
        for d in (
            plan_methods.definition({"slug": a["slug"], "body_md": a.get("body_md"), "version": 1})
            for a in articles
            if a["slug"].startswith(PREFIX) and plan_methods.ID.match(a["slug"][len(PREFIX) :])
        )
    }


def _cases(defs: dict[str, Any], slug: str) -> list[Any]:
    from vibesynergy.query import plan_audit

    if slug in SHARED:
        return [c for c in plan_audit.base_cases(defs) if c.revise]
    ident = slug[len(PREFIX) :]
    return [c for c in plan_audit.fast(defs) if c.method == ident]


def _counts(
    articles: list[dict[str, Any]], cases: list[Any], deadline: float, where: Path | None
) -> tuple[dict[tuple[str, str], int], dict[str, int], dict[tuple[str, str], str]]:
    """Per (method, invariant) the number of cases with an error-level failure; per method
    the number of cases; and one example of what was seen."""
    from vibesynergy.query import plan_audit

    def tick(_i: int, _n: int, _case: Any) -> None:
        if time.monotonic() > deadline:
            raise Timeout

    failing: dict[tuple[str, str], int] = defaultdict(int)
    seen: dict[tuple[str, str], str] = {}
    totals: dict[str, int] = defaultdict(int)
    with plan_audit.scratch(articles, where) as rt:
        for outcome in plan_audit.run(rt, cases, revisions=False, progress=tick):
            totals[outcome.case.method] += 1
            for f in outcome.failures:
                if f.severity != "error":
                    continue
                key = (outcome.case.method, f.invariant)
                if key not in seen:
                    seen[key] = str(f.seen)[:200]
                if f is next(x for x in outcome.failures if x.invariant == f.invariant):
                    failing[key] += 1
    return dict(failing), dict(totals), seen


def _run(
    verdict: Verdict,
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    deadline: float,
    where: Path | None,
) -> None:
    from vibesynergy.query import plan_audit

    defs_before, defs_after = _defs(before), _defs(after)
    if verdict.slug.startswith(PREFIX):
        ident = verdict.slug[len(PREFIX) :]
        new_defn, old_defn = defs_after.get(ident), defs_before.get(ident)
        if new_defn is not None:
            old = set(old_defn.missing + old_defn.problems) if old_defn else set()
            verdict.problems = [p for p in new_defn.missing + new_defn.problems if p not in old]
            if verdict.problems:
                return
    cases_after = _cases(defs_after, verdict.slug)
    verdict.methods = sorted({c.method for c in cases_after})
    verdict.cases = len(cases_after)
    if not cases_after:
        verdict.reason = "no_cases"
        return
    verdict.checked = True
    baseline = _BASELINES.get(_key(before, verdict.slug))
    if baseline is None:
        failing, totals, _ = _counts(before, _cases(defs_before, verdict.slug), deadline, where)
        baseline = _remember(before, verdict.slug, failing, totals)
    now_failing, now_totals = baseline
    failing, totals, seen = _counts(after, cases_after, deadline, where)
    for (method, invariant), count in sorted(failing.items()):
        known = method in now_totals
        if not known and invariant not in plan_audit.ALWAYS:
            continue
        was = now_failing.get((method, invariant), 0)
        n_was, n_now = now_totals.get(method, 0), totals.get(method, 1)
        if was and n_was and count / n_now <= was / n_was:
            continue
        verdict.new.append(
            {
                "method": method,
                "invariant": invariant,
                "before": was,
                "cases_before": n_was,
                "after": count,
                "cases_after": n_now,
                "seen": seen.get((method, invariant), ""),
            }
        )
    if not verdict.new:
        _remember(after, verdict.slug, failing, totals)


def _key(articles: list[dict[str, Any]], slug: str) -> str:
    raw = json.dumps([sorted(articles, key=lambda a: a["slug"]), slug], default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _remember(
    articles: list[dict[str, Any]],
    slug: str,
    failing: dict[tuple[str, str], int],
    totals: dict[str, int],
) -> tuple[dict[tuple[str, str], int], dict[str, int]]:
    while len(_BASELINES) >= _BASELINE_KEEP:
        _BASELINES.pop(next(iter(_BASELINES)))
    _BASELINES[_key(articles, slug)] = (failing, totals)
    return failing, totals
