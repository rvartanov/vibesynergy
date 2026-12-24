"""Training methods from the knowledge base: one reader for every method (#253, #252).

A training method (Friel, polarised, Daniels, CSS, ...) is one knowledge-base article
``method-<id>`` (topic ``plan-methods``): the Dutch description for the builder's card (#252)
and one fenced ``toml`` block with the method's definition (the shape is in
``docs/plan-methods/README.md``). Every part of the chain reads it here:

- the plan builder: which methods fit the chosen sport and distance, the add-ons a method
  includes, recommends, allows or excludes (with the reason), what it needs and its defaults;
- the season engine (``plan_builder``): phases, rhythm, taper and recovery per A/B/C race,
  hard days, the intensity split and the weekly pattern in standard roles (``easy``,
  ``long``, ``key1`` ...) that resolve to templates per sport;
- the workout library: a method's own templates (``[templates.<id>]``), with the targets in
  the method's own words turned into relative targets from its ``[zones.<sport>]``;
- the daily advice, the AI coach and the replan run: the method's ``[adjust]`` rules, its
  intensity split and hard days (``context``).

No method content lives in code: the code only reads the definition. A method whose
definition misses a required table, or uses a template the workout method does not have, is
not offered; the builder names what is missing. Friel without its article is the builder of
before #253 (the season method ``season-method`` and the builder's own pattern), so a plan
keeps working until the articles are there.

The one-line explanations of the builder's choices (#252) are the article
``plan-builder-help`` (``[options]`` and ``[modes]``).
"""

from __future__ import annotations

import copy
import functools
import re
import tomllib
from dataclasses import dataclass, field
from typing import Any, TypeGuard

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import kb_language

TOPIC = "plan-methods"
PREFIX = "method-"
HELP_SLUG = "plan-builder-help"
# Friel is the builder of before #253: without its article the season comes from the season
# method and the builder's own pattern, as it did.
BUILTIN = "friel"
ID = re.compile(r"^[a-z0-9_]{2,40}$")
_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)

KINDS = ("season", "sport")
BUILDER_SPORTS = ("run", "triathlon", "ride", "swim")
PLAN_SPORTS = ("run", "ride", "swim")
STANDARD_PHASES = ("base", "build", "peak", "recovery", "taper", "race")
ROLES = ("easy", "long", "recovery", "steady", "key1", "key2", "key3", "brick")
# A role the sport method does not fill falls back to the next one.
ROLE_FALLBACK = {
    "key3": "key2",
    "key2": "key1",
    "key1": "easy",
    "steady": "easy",
    "recovery": "easy",
    "long": "easy",
    "brick": "easy",
}
RHYTHMS = ("3:1", "2:1", "none", "block")
CYCLE = {"3:1": 4, "2:1": 3}
# What ``[intensity_check]`` divides by: every step of the planned sessions, only their work
# steps, or the planned sessions themselves (#811).
DENOMINATORS = ("planned", "work", "sessions")
ADDONS = (
    "strength",
    "core",
    "mobility",
    "tests",
    "doubles",
    "bricks",
    "strides",
    "hills",
    "lactate_testing",
    "low_hr_cap",
    "race_pace_blocks",
    "open_water",
)
MODES = ("includes", "recommends", "allows", "excludes")
# The add-ons the builder has a setting for (key in the settings).
SETTING_ADDONS = ("strength", "tests", "doubles", "mobility", "core")
TEST_WHEN = ("recovery", "phase_end", "fixed", "after_recovery")
# The sections of the description card (#252), in order; the first five must be there.
CARD = ("Kernprincipes", "Doel", "Voordelen", "Nadelen", "Voor wie", "Bronnen")
# The same sections of the card in English (#273), in the same order.
CARD_EN = ("Core principles", "Goal", "Advantages", "Disadvantages", "For whom", "Sources")
CARD_NAMES = {"nl": CARD, "en": CARD_EN}


# --- reading the articles ---------------------------------------------------------------------


def _rows(engine: Engine | None) -> list[dict[str, Any]]:
    """The active method articles and the help article."""
    if engine is None:
        return []
    from vibesynergy.store.schema import kb_article

    with engine.connect() as conn:
        rows = conn.execute(
            select(kb_article).where(
                (kb_article.c.slug.like(PREFIX + "%")) | (kb_article.c.slug == HELP_SLUG)
            )
        ).mappings()
        return [dict(r) for r in rows if r["status"] == "active"]


def split(body_md: str | None) -> tuple[str, dict[str, Any] | None, str | None]:
    """(the card text above the block, the block's tables, what is wrong with the block)."""
    body = body_md or ""
    found = _BLOCK.search(body)
    if found is None:
        return body.strip(), None, "the article has no ```toml block"
    above = body[: found.start()]
    # The heading right above the block belongs to the block, not to the card.
    above = re.sub(r"\n#+ [^\n]*\s*\Z", "", above.rstrip()).strip()
    try:
        data = tomllib.loads(found.group(1))
    except tomllib.TOMLDecodeError as exc:
        return above, None, f"the toml block does not read: {exc}"
    return above, data, None


_BOLD_LINE = re.compile(r"^\*\*(?P<title>[^*]+?):?\*\*:?\s*(?P<rest>.*)$")


def _plain(text: str) -> str:
    """Markdown emphasis and code marks out: the card is plain text."""
    return re.sub(r"[*`_]{1,2}(\S(?:.*?\S)?)[*`_]{1,2}", r"\1", text).strip()


def card(text: str) -> list[dict[str, Any]]:
    """The card's sections from the article text: ``**Doel:** ...`` or ``**Voordelen**``
    followed by bullets. Headings and other text are left out."""
    out: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        found = _BOLD_LINE.match(line)
        if raw.startswith("  ") and line and current is not None and current["items"]:
            current["items"][-1] += " " + _plain(line)  # a bullet that goes on
        elif found:
            title = found.group("title").strip()
            current = {"title": title, "text": _plain(found.group("rest")), "items": []}
            out.append(current)
        elif line.startswith(("- ", "* ")) and current is not None:
            current["items"].append(_plain(line[2:]))
        elif line and current is not None and not line.startswith("#") and not current["items"]:
            current["text"] = (current["text"] + " " + _plain(line)).strip()
        elif not line or line.startswith("#"):
            continue
    return out


def _section(sections: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    return next((s for s in sections if s["title"].lower().startswith(name.lower())), None)


@dataclass
class Definition:
    """One training method as its article defines it."""

    id: str
    version: int | None
    data: dict[str, Any]
    card: list[dict[str, Any]]
    missing: list[str] = field(default_factory=list)  # required parts that are not there
    problems: list[str] = field(default_factory=list)  # parts in the wrong form
    # The card per language (#273); ``card`` is the Dutch one.
    cards: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def card_for(self, lang: str) -> tuple[list[dict[str, Any]], str]:
        """The card in the athlete's language and the language it is in: the Dutch card
        stands in for a missing translation (the reading rule of ``kb_language``)."""
        if self.cards.get(lang):
            return self.cards[lang], lang
        return self.card, kb_language.SOURCE

    @property
    def complete(self) -> bool:
        return not self.missing

    @property
    def method(self) -> dict[str, Any]:
        return _dict(self.data.get("method"))

    def name(self, lang: str = "nl") -> str:
        found = self.method.get("name")
        if isinstance(found, dict):
            return str(found.get(lang) or found.get("nl") or self.id)
        return str(found or self.id)

    @property
    def kinds(self) -> list[str]:
        return [k for k in self.method.get("kind") or [] if k in KINDS]

    @property
    def no_race(self) -> bool:
        """Whether the method works without a main race (``[method] no_race = true``, #339):
        only such a method is offered for a plan without a race (#287)."""
        return self.method.get("no_race") is True

    def fits(self, sport: str | None, distance: str | None) -> bool:
        """Whether the method is offered for this builder sport and distance. A distance
        not known (None) leaves every distance of the sport open (#417: generous)."""
        if sport not in (self.method.get("sports") or []):
            return False
        if distance is None:
            return True
        distances = _dict(self.method.get("distances")).get(sport or "")
        if distances is None:
            return True  # every distance of the sport
        return distance in distances

    def table(self, *path: str) -> dict[str, Any]:
        node: Any = self.data
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        return node if isinstance(node, dict) else {}

    def addon(self, name: str) -> dict[str, Any]:
        return self.table("addons", name)

    def mode(self, name: str) -> str | None:
        found = self.addon(name).get("mode")
        return found if found in MODES else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


# What a goal sport is made of: the plan sports a plan for it must fill with sessions. A goal
# in one sport is that sport.
GOAL_SPORTS = {"triathlon": ("swim", "ride", "run")}


def goal_sports(sport: str | None) -> tuple[str, ...]:
    """The plan sports a plan for this goal sport must fill (a triathlon: swim, ride, run)."""
    if sport in GOAL_SPORTS:
        return GOAL_SPORTS[str(sport)]
    return (sport,) if sport in PLAN_SPORTS else ()


def fills(defn: Definition, plan_sport: str, sport: str | None, distance: str | None) -> bool:
    """Whether a method has the roles to fill one plan sport (``[roles.<sport>]``, with its
    variants for this goal): the one answer to "which sport can this method fill"."""
    roles = _dict(resolved(defn, sport, distance).get("roles"))
    return bool(_dict(roles.get(plan_sport)))


def filler(
    defn: Definition,
    plan_sport: str,
    chosen: dict[str, Any],
    sport: str | None,
    distance: str | None,
) -> str:
    """The id of the method that fills a plan sport of a season: the athlete's choice, else
    the one the method names (``[method] sport_methods``), else the method itself."""
    named = _dict(_dict(resolved(defn, sport, distance).get("method")).get("sport_methods"))
    wanted = chosen.get(plan_sport) or named.get(plan_sport)
    return defn.id if not wanted or wanted == "self" else str(wanted)


def season_gaps(
    defn: Definition,
    found: dict[str, Definition],
    current: dict[str, Any],
    standing_in: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Where a season method cannot fill what the goal needs (#801), from the articles alone:
    ``mixes`` the sport methods chosen for a sport they have no roles for or that are not in
    the knowledge base (``[(sport, method)]``), and ``gaps`` the sports of the goal no method
    fills, so the method cannot plan the whole goal (a swim method for a triathlon). One check
    for the builder, its preview, the form and MCP. ``standing_in``: per sport the method the
    builder uses instead of a sport method that is not usable."""
    sport, distance = current.get("sport"), current.get("distance")
    chosen = {k: v for k, v in _dict(current.get("sport_methods")).items() if isinstance(v, str)}
    mixes: list[tuple[str, str]] = []
    for plan_sport, wanted in chosen.items():
        if wanted in ("self", defn.id):
            continue
        other = found.get(wanted)
        if (
            other is None
            or "sport" not in other.kinds
            or not fills(other, plan_sport, sport, distance)
        ):
            mixes.append((plan_sport, wanted))
    gaps = []
    mixed = {x for x, _ in mixes}  # named already, not a gap too
    for plan_sport in goal_sports(sport):
        if plan_sport in mixed:
            continue
        ident = (standing_in or {}).get(plan_sport) or filler(
            defn, plan_sport, chosen, sport, distance
        )
        other = defn if ident == defn.id else found.get(ident)
        if other is None or not fills(other, plan_sport, sport, distance):
            gaps.append(plan_sport)
    return {"mixes": mixes, "gaps": gaps}


def _deep(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep(out[key], value)
        else:
            out[key] = value
    return out


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """``over`` on top of ``base``, table by table."""
    return _deep(base, over)


def _number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def check(data: dict[str, Any] | None, ident: str) -> tuple[list[str], list[str]]:
    """(missing, problems) of a definition: what is required and not there, and what is
    there in a form the reader does not read. Templates are checked in ``usable``."""
    if data is None:
        return ["toml"], []
    missing: list[str] = []
    problems: list[str] = []
    method = _dict(data.get("method"))
    if not method:
        return ["method"], []
    if method.get("id") != ident:
        problems.append("method.id")
    if not isinstance(_dict(method.get("name")).get("nl"), str):
        missing.append("method.name")
    kinds = method.get("kind")
    if not isinstance(kinds, list) or not kinds or set(kinds) - set(KINDS):
        missing.append("method.kind")
        kinds = []
    sports = method.get("sports")
    if not isinstance(sports, list) or not sports or set(sports) - set(BUILDER_SPORTS):
        missing.append("method.sports")
    if "no_race" in method and not isinstance(method["no_race"], bool):
        problems.append("method.no_race")
    if "season" in kinds:
        season = _dict(data.get("season"))
        phases = season.get("phases")
        if not isinstance(phases, list) or not phases:
            missing.append("season.phases")
        else:
            for i, phase in enumerate(phases):
                if (
                    not isinstance(phase, dict)
                    or not isinstance(phase.get("id"), str)
                    or phase.get("maps_to") not in STANDARD_PHASES
                ):
                    problems.append(f"season.phases[{i}]")
                elif "share" in phase and not _number(phase["share"]):
                    problems.append(f"season.phases[{i}].share")
                elif "fixed" in phase and not _number(phase["fixed"]):
                    problems.append(f"season.phases[{i}].fixed")
                elif "limits_as" in phase and phase["limits_as"] not in STANDARD_PHASES:
                    problems.append(f"season.phases[{i}].limits_as")
            if not any(isinstance(p, dict) and _number(p.get("share")) for p in phases):
                missing.append("season.phases.share")
        rhythm = _dict(season.get("rhythm"))
        options = rhythm.get("options")
        if not rhythm:
            missing.append("season.rhythm")
        elif not isinstance(options, list) or not options or set(options) - set(RHYTHMS):
            problems.append("season.rhythm.options")
        elif rhythm.get("default") not in options:
            problems.append("season.rhythm.default")
        elif not _number(rhythm.get("recovery_share")) and set(options) & set(CYCLE):
            missing.append("season.rhythm.recovery_share")
        if "block" in (options or []) and not any(
            isinstance(p, dict) and p.get("cycle") for p in phases or []
        ):
            missing.append("season.phases.cycle")
        for key in ("intensity", "hard_days", "pattern"):
            if not _dict(data.get(key)):
                missing.append(key)
        check = _dict(data.get("intensity_check"))
        if check:
            if not isinstance(check.get("top"), str):
                missing.append("intensity_check.top")
            if check.get("unit", "time") not in ("time", "sessions"):
                problems.append("intensity_check.unit")
            if check.get("denominator", "planned") not in DENOMINATORS:
                problems.append("intensity_check.denominator")
            if not all(_number(v) for v in _dict(check.get("from")).values()):
                problems.append("intensity_check.from")
        if not _dict(_dict(data.get("hard_days")).get("per_week")) and _dict(data.get("hard_days")):
            missing.append("hard_days.per_week")
    if "sport" in kinds:
        roles = _dict(data.get("roles"))
        if not roles:
            missing.append("roles")
        if not _dict(data.get("zones")):
            missing.append("zones")
    for name, addon in _dict(data.get("addons")).items():
        if name not in ADDONS:
            problems.append(f"addons.{name}")
        elif _dict(addon).get("mode") not in MODES:
            problems.append(f"addons.{name}.mode")
        elif addon.get("mode") == "excludes" and not _dict(addon.get("reason")).get("nl"):
            missing.append(f"addons.{name}.reason")
    for sport, test in _dict(data.get("tests")).items():
        test = _dict(test)
        if not isinstance(test.get("template"), str):
            problems.append(f"tests.{sport}.template")
        if test.get("when", "recovery") not in TEST_WHEN:
            problems.append(f"tests.{sport}.when")
    return missing, problems


def definition(row: dict[str, Any]) -> Definition:
    ident = row["slug"][len(PREFIX) :]
    # Reading an article (its TOML block and its card) is cached on its exact text: a page
    # asks for the methods several times per request. Each call gets its own copy.
    data, cards, missing, problems, by_lang = copy.deepcopy(
        _parsed(ident, row.get("body_md") or "")
    )
    return Definition(ident, row.get("version"), data, cards, missing, problems, by_lang)


@functools.lru_cache(maxsize=64)
def _parsed(
    ident: str, body_md: str
) -> tuple[
    dict[str, Any], list[dict[str, Any]], list[str], list[str], dict[str, list[dict[str, Any]]]
]:
    sections = kb_language.split(body_md)
    text, data, error = split(sections[kb_language.SOURCE])
    missing, problems = check(data, ident)
    if error:
        problems.append(error)
    by_lang = {lang: card(body) for lang, body in sections.items() if lang != kb_language.SOURCE}
    by_lang[kb_language.SOURCE] = card(text)
    return data or {}, by_lang[kb_language.SOURCE], missing, problems, by_lang


def definitions(engine: Engine | None) -> dict[str, Definition]:
    """Every method article, by method id (complete or not)."""
    out = {}
    for row in _rows(engine):
        if row["slug"].startswith(PREFIX) and ID.match(row["slug"][len(PREFIX) :]):
            found = definition(row)
            out[found.id] = found
    return out


def get(engine: Engine | None, ident: str | None) -> Definition | None:
    """One method's definition; only its own article is read."""
    slug = PREFIX + (ident or "")
    if not ident or not ID.match(ident):
        return None
    row = next((r for r in _rows(engine) if r["slug"] == slug), None)
    return definition(row) if row else None


def help_texts(engine: Engine | None, lang: str = "nl") -> dict[str, Any]:
    """The builder's one-line explanations (#252) from ``plan-builder-help``: ``options``
    (per choice) and ``modes`` (per add-on mode) in the athlete's language, the Dutch text
    for a choice with no translation; ``{}`` without the article."""
    row = next((r for r in _rows(engine) if r["slug"] == HELP_SLUG), None)
    if row is None:
        return {}
    _text, data, _error = split(kb_language.split(row.get("body_md"))[kb_language.SOURCE])
    out: dict[str, Any] = {}
    for table in ("options", "modes"):
        out[table] = {
            key: str(value.get(lang) if isinstance(value.get(lang), str) else value.get("nl"))
            for key, value in _dict((data or {}).get(table)).items()
            if isinstance(value, dict) and isinstance(value.get("nl"), str)
        }
    return out


# --- variants and templates -------------------------------------------------------------------


def resolved(defn: Definition, sport: str | None, distance: str | None) -> dict[str, Any]:
    """The definition's tables with the variants for this sport and distance on top
    (``[variants.<name>]`` with ``applies = { triathlon = ["middle", "full"] }``)."""
    data = {k: v for k, v in defn.data.items() if k != "variants"}
    for variant in _dict(defn.data.get("variants")).values():
        applies = _dict(_dict(variant).get("applies"))
        if distance in (applies.get(sport or "") or []):
            data = _deep(data, {k: v for k, v in variant.items() if k != "applies"})
    return data


def _step_targets(step: dict[str, Any], zones: dict[str, Any]) -> dict[str, Any]:
    """A method step with its own words (``daniels_pace = ["T"]``, ``race_pace``,
    ``hr_cap``) given the relative target the method's zones name for that word, unless
    the step has one already."""
    from vibesynergy.query import workout_method

    if any(k in step for k in workout_method.TARGETS) or "target" in step:
        return step
    targets = {
        key: value
        for table in (zones.get("fallback"), zones.get("targets"))
        for key, value in _dict(table).items()
        if isinstance(value, dict)
    }
    for key in ("daniels_pace", "race_pace"):
        if step.get(key):
            found = _dict(targets.get(str(step[key][0])))
            return {**step, **{k: v for k, v in found.items() if k in workout_method.TARGETS}}
    if step.get("hr_cap"):
        found = _dict(targets.get(str(step["hr_cap"])))
        return {**step, **{k: v for k, v in found.items() if k in workout_method.TARGETS}}
    return step


def method_templates(defn: Definition) -> dict[str, dict[str, Any]]:
    """The method's own templates (``[templates.<id>]``), in the workout method's form, with
    the targets its zones give (``_step_targets``). A template that does not read is left
    out (``usable`` names it)."""
    from vibesynergy.query import workout_method

    out = {}
    for tid, raw in _dict(defn.data.get("templates")).items():
        if not isinstance(raw, dict):
            continue
        sport = workout_method.template_sport(tid, raw)
        zones = defn.table("zones", sport or "")
        steps = {
            name: _step_targets(step, zones) if isinstance(step, dict) else step
            for name, step in _dict(raw.get("steps")).items()
        }
        found = workout_method.structured_template(tid, {**raw, "steps": steps}, [], [])
        if found is not None:
            out[tid] = found
    return out


def templates(engine: Engine | None) -> dict[str, dict[str, Any]]:
    """Every template the method articles define, for the workout library."""
    out: dict[str, dict[str, Any]] = {}
    for defn in definitions(engine).values():
        for tid, values in method_templates(defn).items():
            out.setdefault(tid, values)
    return out


def _referenced(data: dict[str, Any]) -> set[str]:
    """Every template id the definition names (roles, patterns, tests, add-ons)."""
    out: set[str] = set()

    def walk_roles(node: Any) -> None:
        for value in _dict(node).values():
            if isinstance(value, str):
                out.add(value)
            else:
                walk_roles(value)

    walk_roles(data.get("roles"))
    for rows in _dict(data.get("pattern")).values():
        for key, value in _dict(rows).items():
            if key == "drop_order" or not isinstance(value, list):
                continue
            for row in value:
                role = row.get("role") if isinstance(row, dict) else row[1] if row else None
                if isinstance(role, str):
                    out.add(role)
    for test in _dict(data.get("tests")).values():
        if isinstance(_dict(test).get("template"), str):
            out.add(test["template"])
    for templates_ in _dict(
        _dict(_dict(data.get("addons")).get("strength")).get("phases")
    ).values():
        out |= {t for t in templates_ or [] if isinstance(t, str)}
    return out - set(ROLES)


def usable(defn: Definition, workout: Any) -> list[str]:
    """What keeps a method from being offered: its missing parts and the templates it names
    that the workout method cannot build (``template <id>``)."""
    from vibesynergy.query import workout_library

    missing = list(defn.missing)
    data = defn.data
    for variant in _dict(data.get("variants")).values():
        data = _deep(data, {k: v for k, v in _dict(variant).items() if k != "applies"})
    for tid in sorted(_referenced(data)):
        if not workout.has(tid) or workout_library.template(tid, workout) is None:
            missing.append(f"template {tid}")
    return missing


# --- the builder ------------------------------------------------------------------------------


def offered(
    engine: Engine | None,
    sport: str | None,
    distance: str | None,
    workout: Any = None,
    defs: dict[str, Definition] | None = None,
    lang: str = "nl",
) -> list[dict[str, Any]]:
    """Every method the knowledge base has (and Friel), with whether it is offered for this
    sport and distance and, when not, why: ``missing`` (parts the definition lacks) or
    ``fits = False``. The builder lists the offered ones and names the others."""
    from vibesynergy.query import workout_method

    workout = workout if workout is not None else workout_method.load(engine)
    found = defs if defs is not None else definitions(engine)
    out = []
    for ident in sorted(found, key=lambda i: (i != BUILTIN, found[i].name())):
        defn = found[ident]
        missing = usable(defn, workout)
        # The sports it can plan as a whole goal (#801): a swim method is no triathlon method.
        whole = [
            x
            for x in defn.method.get("sports") or []
            if x in BUILDER_SPORTS and not season_gaps(defn, found, {"sport": x})["gaps"]
        ]
        fits = defn.fits(sport, distance) and sport in whole if defn.method else False
        out.append(
            {
                "id": ident,
                "name": defn.name(lang),
                "season": "season" in defn.kinds,
                "fits": fits,
                "missing": missing,
                "offered": fits and not missing and "season" in defn.kinds,
                "builtin": False,
                # What it fits, so the builder can filter while the athlete changes the sport.
                "sports": whole,
                "distances": _dict(defn.method.get("distances")),
                # Works without a main race (#339, #287).
                "no_race": defn.no_race,
            }
        )
    if BUILTIN not in found:
        out.insert(
            0,
            {
                "id": BUILTIN,
                "name": "Friel",
                "season": True,
                "fits": True,
                "missing": [],
                "offered": True,
                "builtin": True,
                "sports": list(BUILDER_SPORTS),
                "distances": {},
                "no_race": False,
            },
        )
    return out


def option_defaults(info: dict[str, Any]) -> dict[str, Any]:
    """The six options a method fills in (#804): rhythm, taper weeks, strength, tests, mobility
    and core, from the method's ``defaults``, its rhythms and its add-on modes (``card_info``'s
    fields). The one place that decides them: the builder completes a request that leaves
    options out with them (``plan_builder.settings``), and the portal form takes them from
    ``method_info[id].completed`` when a method is picked, so both give the same plan.
    An option the method says nothing about is not in the result."""
    found = _dict(info.get("defaults"))
    addons = _dict(info.get("addons"))
    rhythms = [r for r in info.get("rhythms") or [] if r in RHYTHMS]
    out: dict[str, Any] = {}
    if rhythms:
        out["rhythm"] = found.get("rhythm") if found.get("rhythm") in rhythms else rhythms[0]
    taper = found.get("taper_weeks")
    if isinstance(taper, (int, float)) and not isinstance(taper, bool) and taper == taper:
        out["taper_weeks"] = int(taper)
    for key in ("strength", "tests"):
        if isinstance(found.get(key), bool):
            out[key] = found[key]
    for key in ("mobility", "core"):
        if isinstance(found.get(key), bool):
            out[key] = {"on": found[key]}
    for key in ("strength", "tests", "mobility", "core"):
        if _dict(addons.get(key)).get("mode") == "excludes":
            out[key] = {"on": False} if key in ("mobility", "core") else False
    # A tick the method recommends or includes, without a default of its own, starts ticked.
    for key in ("strength", "mobility", "core"):
        mode = _dict(addons.get(key)).get("mode")
        if isinstance(found.get(key), bool) or mode not in ("includes", "recommends"):
            continue
        out[key] = {"on": True} if key in ("mobility", "core") else True
    return out


def card_info(
    defn: Definition, sport: str | None, distance: str | None, lang: str = "nl"
) -> dict[str, Any]:
    """What the builder shows for a method (#252, #253): the card, the add-ons with their
    mode and reason, the needs, the defaults and the choices it allows."""
    data = resolved(defn, sport, distance)
    sections, card_lang = defn.card_for(lang)
    complete = all(_section(sections, name) for name in CARD_NAMES[card_lang][:5])
    addons = {}
    for name in ADDONS:
        addon = _dict(_dict(data.get("addons")).get(name))
        if addon.get("mode") not in MODES:
            continue
        applies = addon.get("applies")
        if isinstance(applies, list) and sport not in applies:
            continue
        addons[name] = {
            "mode": addon["mode"],
            "reason": _dict(addon.get("reason")).get(lang) or _dict(addon.get("reason")).get("nl"),
        }
    rhythm = _dict(_dict(data.get("season")).get("rhythm"))
    taper = _dict(_dict(data.get("races")).get("A")).get("taper_weeks")
    out = {
        "id": defn.id,
        "name": defn.name(lang),
        "card": sections if sections else [],
        "card_language": card_lang,
        "card_complete": complete,
        "addons": addons,
        "needs": _dict(data.get("needs")),
        "defaults": _dict(data.get("defaults")),
        "rhythms": [r for r in rhythm.get("options") or [] if r in RHYTHMS],
        "taper_weeks": taper if isinstance(taper, dict) else None,
        "level": _dict(data.get("method")).get("level"),
        "hours": _dict(data.get("method")).get("hours"),
        "evidence": _dict(data.get("method")).get("evidence"),
        "interpretation": _dict(data.get("method")).get("interpretation") or [],
        "slug": PREFIX + defn.id,
        "version": defn.version,
    }
    out["completed"] = option_defaults(out)  # what the method fills in (#804)
    return out


def conflicts(defn: Definition, current: dict[str, Any]) -> list[dict[str, Any]]:
    """The athlete's choices that go against the method (#253): an excluded add-on turned
    on, an included one turned off, a rhythm the method does not have. For the preview and
    the revision; the athlete's choice is kept."""
    data = resolved(defn, current.get("sport"), current.get("distance"))
    name = defn.name()
    out = []
    for addon in SETTING_ADDONS:
        found = _dict(_dict(data.get("addons")).get(addon))
        value = current.get(addon)
        on = bool(value.get("on")) if isinstance(value, dict) else bool(value)
        applies = found.get("applies")
        if isinstance(applies, list) and current.get("sport") not in applies:
            continue
        if found.get("mode") == "excludes" and on:
            reason = _dict(found.get("reason")).get("nl") or ""
            out.append(
                {
                    "kind": "method",
                    "addon": addon,
                    "text": f"{_ADDON_NL.get(addon, addon)} past niet bij {name}: {reason}".strip(),
                }
            )
        elif found.get("mode") == "includes" and not on:
            out.append(
                {
                    "kind": "method",
                    "addon": addon,
                    "text": f"{_ADDON_NL.get(addon, addon)} hoort bij {name}, maar staat uit.",
                }
            )
    options = _dict(_dict(data.get("season")).get("rhythm")).get("options") or []
    rhythm = current.get("rhythm")
    if options and rhythm and rhythm not in options:
        out.append(
            {
                "kind": "method",
                "setting": "rhythm",
                "text": f"Ritme {rhythm} hoort niet bij {name}; het schema volgt het ritme "
                f"{_dict(_dict(data.get('season')).get('rhythm')).get('default')}.",
            }
        )
    return out


_ADDON_NL = {
    "strength": "Kracht",
    "tests": "Testen",
    "doubles": "Dubbele dagen",
    "mobility": "Mobiliteit",
    "core": "Core en stabiliteit",
}


# --- the season engine ------------------------------------------------------------------------


@dataclass
class SeasonPlan:
    """A season method resolved for one plan: what the season engine reads (#253)."""

    defn: Definition
    data: dict[str, Any]  # the tables with the sport's variant on top
    sport_methods: dict[str, Definition]  # per plan sport, the method that fills its roles
    workout: Any
    notes: list[dict[str, Any]] = field(default_factory=list)
    # Per plan sport, the sport method's tables with its variants for this plan's sport and
    # distance on top (#285); a sport that is not here reads the method's tables as they are.
    sport_data: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return self.defn.id

    def _sport_tables(self, sport: str) -> dict[str, Any]:
        """The tables of the method that fills a sport: the season method's own (resolved),
        or the sport method's with its variants for this plan."""
        sport_defn = self.sport_methods.get(sport, self.defn)
        if sport_defn is self.defn:
            return self.data
        return self.sport_data.get(sport) or sport_defn.data

    def name(self) -> str:
        return self.defn.name()

    @property
    def phases(self) -> list[dict[str, Any]]:
        return [
            p for p in _dict(self.data.get("season")).get("phases") or [] if isinstance(p, dict)
        ]

    def maps_to(self, phase_id: str) -> str:
        if phase_id in STANDARD_PHASES:
            return phase_id
        found = next((p for p in self.phases if p["id"] == phase_id), None)
        return found["maps_to"] if found else phase_id

    def limits_as(self, phase_id: str | None) -> str | None:
        """The standard phase whose session limits a phase follows (``limits_as`` of the
        phase, #290): the volume block of reverse periodisation maps to the base, but its
        long sessions follow the peak's limits. None: the phase names none."""
        found = next((p for p in self.phases if p["id"] == phase_id), None)
        value = found.get("limits_as") if found else None
        return value if value in STANDARD_PHASES else None

    @property
    def rhythm(self) -> dict[str, Any]:
        return _dict(_dict(self.data.get("season")).get("rhythm"))

    def rhythm_for(self, chosen: str | None) -> str:
        options = self.rhythm.get("options") or []
        return chosen if chosen and chosen in options else str(self.rhythm.get("default"))

    @property
    def week_kinds(self) -> dict[str, Any]:
        return _dict(_dict(self.data.get("season")).get("week_kinds"))

    def races(self) -> dict[str, Any]:
        return _dict(self.data.get("races"))

    def per_week(self, phase_id: str, std: str, kind: str, week_kind: str | None) -> int | None:
        """The most hard days this week may have (``hard_days.per_week``; a cycle week kind's
        ``hard_sessions`` first)."""
        if week_kind:
            found = _dict(self.week_kinds.get(week_kind)).get("hard_sessions")
            if _number(found):
                return int(found)
        table = _dict(_dict(self.data.get("hard_days")).get("per_week"))
        for key in (kind if kind in ("recovery", "taper", "race") else None, phase_id, std):
            if key and _number(table.get(key)):
                return int(table[key])
        return None

    @property
    def min_gap_days(self) -> int:
        hours = _dict(self.data.get("hard_days")).get("min_gap_h")
        return int(hours // 24) if _number(hours) else 0

    def intensity(self, phase_id: str, std: str, kind: str) -> dict[str, Any] | None:
        table = _dict(self.data.get("intensity"))
        for key in (kind if kind in ("recovery", "taper", "race") else None, phase_id, std):
            if key and isinstance(table.get(key), dict):
                return {
                    "model": table.get("model"),
                    "count": table.get("count"),
                    "split": dict(table[key]),
                }
        return None

    # roles and the weekly pattern

    def _sport_phase(self, sport_defn: Definition, std: str) -> list[str]:
        """The sport method's own phase ids for a standard phase (``maps_to``)."""
        phases = _dict(sport_defn.data.get("season")).get("phases") or []
        return [p["id"] for p in phases if isinstance(p, dict) and p.get("maps_to") == std]

    def template(self, sport: str, keys: list[str], std: str, role: str) -> str | None:
        """The template that fills a role this week (kb-shape: the season method per week
        kind or phase, the sport method per phase and in general, then the role's fallback).
        ``keys``: the week's cycle kind and phase id, first match wins."""
        if role not in ROLES:
            return role  # a template id, as before the roles
        sport_defn = self.sport_methods.get(sport, self.defn)
        keys = [k for k in keys if k]
        seen: set[str] = set()
        while role and role not in seen:
            seen.add(role)
            own = _dict(_dict(self.data.get("roles")).get(sport))
            for key in keys:
                if isinstance(_dict(own.get(key)).get(role), str):
                    return own[key][role]
            theirs = _dict(_dict(self._sport_tables(sport).get("roles")).get(sport))
            mine = keys if sport_defn is self.defn else self._sport_phase(sport_defn, std)
            for key in [*mine, std]:
                if isinstance(_dict(theirs.get(key)).get(role), str):
                    return theirs[key][role]
            if isinstance(theirs.get(role), str):
                return theirs[role]
            role = ROLE_FALLBACK.get(role, "")
        return None

    def pattern(self, sport: str, keys: list[str]) -> list[tuple[int, str, float | None]] | None:
        """The rows of the week for a sport: the first of ``keys`` the pattern has. The
        season method's pattern, else the sport method's."""
        for source in (self.data, self._sport_tables(sport)):
            table = _dict(_dict(source.get("pattern")).get(sport))
            for key in keys:
                rows = table.get(key)
                if isinstance(rows, list):
                    return _rows_of(rows)
        return None

    def times(self, sport: str, keys: list[str]) -> dict[tuple[int, str], str]:
        """The time of day the pattern gives its rows (``slot = "am"`` or ``"pm"``), per
        ``(day, role)``, from the same table ``pattern`` reads. A row without a slot has none."""
        for source in (self.data, self._sport_tables(sport)):
            table = _dict(_dict(source.get("pattern")).get(sport))
            for key in keys:
                rows = table.get(key)
                if isinstance(rows, list):
                    return _times_of(rows)
        return {}

    def double_core(self) -> bool:
        """Whether two sessions on one day are the method's core (``[addons.doubles] mode =
        "includes"``): its pattern's slotted pair is then one hard day, not two (#805)."""
        return self.addon_mode("doubles") == "includes"

    def alternatives(self, sport: str, role: str | None) -> list[int]:
        """The weekdays the method names for a role when its pattern day is not free
        (``[pattern.<sport>.alternatives]``, ``key1 = [3, 4]``; #268), in order of
        preference: the season method's, else the sport method's. Empty: none named."""
        for source in (self.data, self._sport_tables(sport)):
            table = _dict(_dict(_dict(source.get("pattern")).get(sport)).get("alternatives"))
            days = table.get(role or "")
            if isinstance(days, list):
                return [d for d in days if isinstance(d, int) and not isinstance(d, bool)]
        return []

    def doubles(self) -> bool:
        """Whether the method allows two sessions on one day (``[addons.doubles]``)."""
        return self.addon_mode("doubles") != "excludes"

    def tests(self, sport: str) -> dict[str, Any] | None:
        """The test of a sport (``[tests.<sport>]``): the sport method's, else the season
        method's."""
        for source in (self._sport_tables(sport), self.data):
            found = _dict(_dict(source.get("tests")).get(sport))
            if isinstance(found.get("template"), str):
                return found
        return None

    def strength(
        self, phase_id: str, std: str, default: dict[str, Any] | None = None
    ) -> tuple[list[str], list[int]]:
        """The strength templates and days of a load week (``[addons.strength]``). A method
        that names no templates at all (no ``phases``) takes the season method's ``default``
        (``plan_builder._strength_rule``), within its own ``per_week``; one that leaves a
        phase out of its ``phases`` has no strength there."""
        addon = _dict(_dict(self.data.get("addons")).get("strength"))
        own = "phases" in addon
        rule = {} if own else _dict(default)
        phases = _dict(addon.get("phases") if own else rule.get("phases"))
        found = phases.get(phase_id, phases.get(std)) or []
        per_week = _dict(addon.get("per_week"))
        limit = per_week.get(phase_id, per_week.get(std))
        if limit is None:
            limit = _dict(rule.get("per_week")).get(std)
        templates_ = [t for t in found if isinstance(t, str)]
        if _number(limit):
            templates_ = templates_[: int(limit)]
        days = [d for d in addon.get("days") or [] if isinstance(d, int)]
        return templates_, days

    def strength_placement(self) -> list[str]:
        """Where the method puts strength (``[addons.strength] place``, #737): a placement or
        several in order of preference; empty when the method names none (its ``days``)."""
        found = _dict(_dict(self.data.get("addons")).get("strength")).get("place")
        if isinstance(found, str):
            found = [found]
        return [p for p in found or [] if isinstance(p, str)]

    def addon_mode(self, name: str) -> str | None:
        found = _dict(_dict(self.data.get("addons")).get(name)).get("mode")
        return found if found in MODES else None

    def bricks(self, sport: str | None) -> dict[str, Any] | None:
        addon = _dict(_dict(self.data.get("addons")).get("bricks"))
        if addon.get("mode") in (None, "excludes"):
            return None
        applies = addon.get("applies")
        if isinstance(applies, list) and sport not in applies:
            return None
        return addon


SLOT_TIMES = {"am": "morning", "pm": "evening"}


def _times_of(rows: list[Any]) -> dict[tuple[int, str], str]:
    """``{ day, role, slot = "am" }`` rows as ``{(day, role): "morning"}``; a row of the same
    day and role twice keeps its first."""
    out: dict[tuple[int, str], str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        day, role, slot = row.get("day"), row.get("role"), row.get("slot")
        if isinstance(day, int) and isinstance(role, str) and slot in SLOT_TIMES:
            out.setdefault((day, role), SLOT_TIMES[slot])
    return out


def _rows_of(rows: list[Any]) -> list[tuple[int, str, float | None]] | None:
    """``[[1, "key1"], [2, "easy", 0.3]]`` or ``{ day, role, share }`` rows."""
    out: list[tuple[int, str, float | None]] = []
    for row in rows:
        if isinstance(row, dict):
            day, role, share = row.get("day"), row.get("role"), row.get("share")
        elif isinstance(row, list) and len(row) in (2, 3):
            day, role = row[0], row[1]
            share = row[2] if len(row) == 3 else None
        else:
            return None
        if isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6:
            return None
        if not isinstance(role, str) or (share is not None and not _number(share)):
            return None
        out.append((day, role, float(share) if share is not None else None))
    return out


def season_plan(
    engine: Engine | None, current: dict[str, Any], workout: Any
) -> tuple[SeasonPlan | None, list[dict[str, Any]]]:
    """The season method for the builder's settings, or None for the builder of before #253
    (Friel without its article, or a method that is not complete: then a note says so)."""
    ident = current.get("method") or BUILTIN
    found = definitions(engine)
    defn = found.get(ident)
    sport, distance = current.get("sport"), current.get("distance")
    if defn is None:
        if ident == BUILTIN:
            return None, []
        return None, [_missing_note(ident, ["artikel " + PREFIX + ident])]
    missing = usable(defn, workout)
    if "season" not in defn.kinds:
        missing.append("method.kind season")
    if missing:
        return None, [_missing_note(defn.name(), missing)]
    notes: list[dict[str, Any]] = []
    if not defn.fits(sport, distance):
        notes.append(
            {
                "kind": "method",
                "text": f"{defn.name()} is niet bedoeld voor deze sport of afstand; het "
                "schema volgt de methode toch.",
            }
        )
    data = resolved(defn, sport, distance)
    chosen = _dict(current.get("sport_methods"))
    sport_methods: dict[str, Definition] = {}
    for plan_sport in PLAN_SPORTS:
        wanted = chosen.get(plan_sport) or _dict(data.get("method")).get("sport_methods", {}).get(
            plan_sport
        )
        if not wanted or wanted == "self" or wanted == defn.id:
            sport_methods[plan_sport] = defn
            continue
        other = found.get(wanted)
        if other is None or "sport" not in other.kinds or usable(other, workout):
            sport_methods[plan_sport] = defn
            notes.append(
                {
                    "kind": "method",
                    "text": f"De sportmethode {wanted} voor {plan_sport} is niet compleet in "
                    f"de kennisbank; {defn.name()} vult die sport.",
                }
            )
            continue
        sport_methods[plan_sport] = other
    sport_data = {
        plan_sport: resolved(other, sport, distance)
        for plan_sport, other in sport_methods.items()
        if other is not defn
    }
    plan = SeasonPlan(defn, data, sport_methods, workout, notes, sport_data)
    notes += conflicts(defn, current)
    return plan, notes


def _missing_note(name: str, missing: list[str]) -> dict[str, Any]:
    return {
        "kind": "method",
        "rule": "method",
        "missing": missing,
        "text": f"De methode {name} is niet compleet in de kennisbank (ontbreekt: "
        f"{', '.join(missing[:6])}); het schema volgt de seizoensmethode zoals voorheen.",
    }


# --- the daily advice, the AI coach and the replan run ----------------------------------------


def context(engine: Engine | None, current: dict[str, Any]) -> dict[str, Any] | None:
    """The chosen method for the daily advice, the AI coach and the replan run: its name, its
    ``[adjust]`` rules (keep, ease or skip per load class and signal, with the KB rules
    behind them), its intensity split and hard days, and the article to read. None when the
    method has no definition in the knowledge base."""
    defn = get(engine, current.get("method") or BUILTIN)
    if defn is None or not defn.complete:
        return None
    from vibesynergy.query import knowledge, plan_custom_distance

    current = plan_custom_distance.shown(engine, current)
    data = resolved(defn, current.get("sport"), current.get("distance"))
    adjust = _dict(data.get("adjust"))
    # Only KB rules in use are cited: a rule of an archived article, or one that is not
    # there, never reaches a coach context (#331); the lint names the dead reference.
    used = knowledge.rules_in_use(engine) if engine is not None else set()
    rules = [
        {**r, "kb": [k for k in r["kb"] if k in used]} if isinstance(r.get("kb"), list) else r
        for r in adjust.get("rules") or []
        if isinstance(r, dict)
    ]
    return {
        "id": defn.id,
        "name": defn.name(),
        "article": PREFIX + defn.id,
        "version": defn.version,
        "adjust": {
            "rules": rules,
            "missed_key": adjust.get("missed_key"),
            "ease_to": adjust.get("ease_to"),
        },
        "intensity": _dict(data.get("intensity")),
        "hard_days": _dict(data.get("hard_days")),
        # An active plan article of before the plan builder still counts until archived.
        "legacy_plan": knowledge.legacy_plan(engine) if engine is not None else None,
    }


def cited_rules(defn: Definition, sport: str | None, distance: str | None) -> list[str]:
    """The KB rule ids the method cites (``kb`` of its adjust rules, ``kb_rules`` of its
    templates and wherever else it names them), each once, in order of appearance."""
    out: list[str] = []

    def walk(value: Any, key: str | None = None) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            if key in ("kb", "kb_rules"):
                for v in value:
                    if isinstance(v, str) and v not in out:
                        out.append(v)
            else:
                for v in value:
                    walk(v)

    walk(resolved(defn, sport, distance))
    return out
