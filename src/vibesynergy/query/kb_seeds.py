"""The product knowledge base in the repository, and its sync to an install (#331, step 3).

Every article that ships with VibeSynergy (the routine prompts, the coach's working method,
the training methods, the workout method, reference tables and the evidence) has a seed:
``docs/kb/seeds.toml`` lists them with their file, title, topic, grade, rules and sources.
Those articles are the ``product`` layer. The athlete's own text is the ``private`` layer: a
private article names the product article it ``supplements`` and never replaces one
(``knowledge.check_layer``). It never comes from, or goes to, the repository.

``sync`` brings the seeds to an install, per article:

- ``created``: the install has no such article (a fresh install gets the whole product KB);
- ``unchanged``: the article is the seed; ``adopted``: the same, now recorded as its base;
- ``updated``: the install did not edit the article since the last sync, so it follows the
  new seed, as a knowledge-base change with undo ("Herstellen");
- ``merged``: both changed: a three-way merge (the seed the article was last synced with,
  the article now, the new seed) per field, per rule and source, and in the text per
  section (a Markdown heading, or a table of the TOML block). Written like ``updated``;
- ``conflict``: both changed the same part: nothing is written, the parts are named;
- ``kept``: the install edited the article and the seed did not change;
- ``diverged``: the article differs from the seed and was never synced, so it is unknown
  whose change it is. Nothing is written until the owner chooses ``take`` (the seed) or
  ``adopt`` (keep the article, the seed becomes its base);
- ``private``: an article of the private layer has the slug; it is never written.

An edit of the install is never overwritten without ``take``. The athlete's article and its
history stay, and every write is a version with its entry in the change log.

``privacy_findings`` is the privacy lint of the seeds: personal markers of the install
(``[knowledge] private_markers``) and generic checks (e-mail addresses, IP addresses, private
host names, activity ids, phone numbers, full dates). A product seed holds none of them.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine

from vibesynergy.store.schema import kb_article, kb_rule, kb_source

MANIFEST = "kb/seeds.toml"
SEED_AUTHOR = "seed:docs/kb"
PRODUCT = "product"
PRIVATE = "private"
LAYERS = frozenset({PRODUCT, PRIVATE})
# Slugs of the product's own kinds: never a private article's (#331).
PRODUCT_PREFIXES = ("evidence-", "method-", "coach-prompt-")
REASON = "Productupdate van de kennisbank (seed {file})."
_LEADING_COMMENT = re.compile(r"\A\s*<!--.*?-->\s*", re.DOTALL)
_FIELDS = ("title", "topic", "evidence_grade", "status")


class SeedError(ValueError):
    """The manifest or a seed file is not usable."""


@dataclass(frozen=True)
class Seed:
    slug: str
    file: str
    title: str
    topic: str
    grade: str
    body_md: str
    status: str = "active"
    rules: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    sources: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def content(self) -> dict[str, Any]:
        """What the sync compares and merges (no verification dates: those are the
        install's own bookkeeping)."""
        return {
            "title": self.title,
            "topic": self.topic,
            "evidence_grade": self.grade,
            "status": self.status,
            "body_md": self.body_md,
            "rules": {
                r["id"]: {
                    "text": r["text"],
                    "grade": r.get("grade", "C"),
                    "active": bool(r.get("active", True)),
                }
                for r in self.rules
            },
            "sources": {
                s["id"]: {"citation": s["citation"], "doi": s.get("doi"), "url": s.get("url")}
                for s in self.sources
            },
        }


# --- the seeds -----------------------------------------------------------------------------


def seed_root() -> Path | None:
    """The folder with the seeds: the copy the wheel carries (``vibesynergy/_docs``), or in a
    checkout (an editable install, the tests) the repository's ``docs``."""
    packaged = Path(__file__).resolve().parents[1] / "_docs"
    if (packaged / MANIFEST).is_file():
        return packaged
    for parent in Path(__file__).resolve().parents:
        if (parent / "docs" / MANIFEST).is_file():
            return parent / "docs"
    return None


def load(root: Path | None = None) -> list[Seed]:
    """Every product seed, in the manifest's order. Raises ``SeedError`` on a broken one."""
    found = root or seed_root()
    if found is None:
        raise SeedError(f"no {MANIFEST} found")
    return list(_load(str(found)))


@cache
def _load(root: str) -> tuple[Seed, ...]:
    base = Path(root)
    try:
        data = tomllib.loads((base / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SeedError(f"{MANIFEST} does not read: {exc}") from exc
    seeds: list[Seed] = []
    slugs: set[str] = set()
    rule_ids: set[str] = set()
    for item in data.get("article") or []:
        slug = str(item.get("slug") or "")
        for key in ("slug", "file", "title", "topic"):
            if not str(item.get(key) or "").strip():
                raise SeedError(f"{MANIFEST}: {slug or '?'} has no {key}")
        if slug in slugs:
            raise SeedError(f"{MANIFEST}: {slug} is listed twice")
        slugs.add(slug)
        path = base / item["file"]
        if not path.is_file():
            raise SeedError(f"{MANIFEST}: {slug}: no file {item['file']}")
        body = _LEADING_COMMENT.sub("", path.read_text(encoding="utf-8"), count=1).strip()
        if not body:
            raise SeedError(f"{MANIFEST}: {slug}: {item['file']} is empty")
        rules = tuple(dict(r) for r in item.get("rules") or [])
        for rule in rules:
            if not rule.get("id") or not str(rule.get("text") or "").strip():
                raise SeedError(f"{MANIFEST}: {slug}: a rule needs id and text")
            if rule["id"] in rule_ids:
                raise SeedError(f"{MANIFEST}: rule {rule['id']} is listed twice")
            rule_ids.add(rule["id"])
        sources = tuple(dict(s) for s in item.get("sources") or [])
        for source in sources:
            if not source.get("id") or not str(source.get("citation") or "").strip():
                raise SeedError(f"{MANIFEST}: {slug}: a source needs id and citation")
        seeds.append(
            Seed(
                slug=slug,
                file=item["file"],
                title=item["title"],
                topic=item["topic"],
                grade=item.get("grade", "C"),
                status=item.get("status", "active"),
                body_md=body,
                rules=rules,
                sources=sources,
            )
        )
    return tuple(seeds)


def product_slugs() -> frozenset[str]:
    """The slugs of the product seeds; empty when the seeds are not found."""
    try:
        return frozenset(s.slug for s in load())
    except SeedError:
        return frozenset()


def product_rule_ids() -> frozenset[str]:
    """The rule ids of the product seeds; empty when the seeds are not found."""
    try:
        return frozenset(r["id"] for s in load() for r in s.rules)
    except SeedError:
        return frozenset()


def content_hash(content: Mapping[str, Any]) -> str:
    raw = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# --- the article as it is now ----------------------------------------------------------------


def live_content(conn: Connection, article: Mapping[Any, Any]) -> dict[str, Any]:
    rules = conn.execute(
        select(kb_rule).where(kb_rule.c.article_id == article["id"]).order_by(kb_rule.c.id)
    ).mappings()
    sources = conn.execute(
        select(kb_source).where(kb_source.c.article_id == article["id"]).order_by(kb_source.c.id)
    ).mappings()
    return {
        "title": article["title"],
        "topic": article["topic"],
        "evidence_grade": article["evidence_grade"],
        "status": article["status"],
        "body_md": str(article["body_md"] or "").strip(),
        "rules": {
            r["id"]: {"text": r["text"], "grade": r["grade"], "active": bool(r["active"])}
            for r in rules
        },
        "sources": {
            s["id"]: {"citation": s["citation"], "doi": s["doi"], "url": s["url"]} for s in sources
        },
    }


# --- three-way merge -------------------------------------------------------------------------

_CONFLICT = object()
_HEADING = re.compile(r"^#{1,6}\s")
_TOML_TABLE = re.compile(r"^\[\[?[^\]\[]+\]\]?\s*(?:#.*)?$")


def _pick(base: Any, local: Any, seed: Any) -> Any:
    """The three-way choice for one part: the side that changed, or ``_CONFLICT``."""
    if local == seed:
        return local
    if local == base:
        return seed
    if seed == base:
        return local
    return _CONFLICT


def chunks(text: str) -> list[tuple[str, str]]:
    """The text in parts, each with a key: the part before the first heading, then one part
    per Markdown heading, and within a ```toml block one part per table (``[x]``,
    ``[[x]]``). A key that repeats gets ``#2``, ``#3``. Joined with newlines they give the
    text back."""
    out: list[tuple[str, str]] = []
    seen: Counter[str] = Counter()
    key, lines = "(start)", []
    fence: str | None = None
    for line in text.split("\n"):
        stripped = line.strip()
        header = None
        if stripped.startswith("```"):
            fence = None if fence is not None else (stripped[3:].strip() or "code")
        elif fence is None and _HEADING.match(line):
            header = stripped
        elif fence == "toml" and _TOML_TABLE.match(stripped):
            header = stripped.split("#", 1)[0].strip()
        if header is not None:
            out.append((key, "\n".join(lines)))
            seen[header] += 1
            key = header if seen[header] == 1 else f"{header}#{seen[header]}"
            lines = []
        lines.append(line)
    out.append((key, "\n".join(lines)))
    return [(k, v) for k, v in out if not (k == "(start)" and v == "")]


def merge_text(base: str, local: str, seed: str) -> tuple[str | None, list[str]]:
    """Three-way merge of a text by its parts (``chunks``): (merged text, conflicting parts).
    The merged text is None when a part conflicts."""
    b, lo, s = dict(chunks(base)), chunks(local), chunks(seed)
    lmap, smap = dict(lo), dict(s)
    order = [k for k, _ in s]
    # Parts the install added keep their place: after the part before them in its text.
    for i, (k, _) in enumerate(lo):
        if k in smap or k in b:
            continue
        before = lo[i - 1][0] if i else None
        at = order.index(before) + 1 if before in order else 0
        order.insert(at, k)
    for k in [k for k, _ in lo] + list(b):
        if k not in order:
            order.append(k)
    out: list[str] = []
    conflicts: list[str] = []
    for k in order:
        value = _pick(b.get(k), lmap.get(k), smap.get(k))
        if value is _CONFLICT:
            conflicts.append(k)
        elif value is not None:
            out.append(value)
    return (None if conflicts else "\n".join(out)), conflicts


def merge(
    base: Mapping[str, Any], local: Mapping[str, Any], seed: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, list[str]]:
    """Three-way merge of an article's content: (merged, conflicts). A rule the seed drops
    is turned off (when the install did not change it); a source the seed drops stays."""
    out: dict[str, Any] = {}
    conflicts: list[str] = []
    for name in _FIELDS:
        value = _pick(base.get(name), local.get(name), seed.get(name))
        if value is _CONFLICT:
            conflicts.append(name)
        out[name] = value
    body, parts = merge_text(base["body_md"], local["body_md"], seed["body_md"])
    conflicts += [f"body_md: {p}" for p in parts]
    out["body_md"] = body
    for group in ("rules", "sources"):
        b, lo, s = base.get(group) or {}, local.get(group) or {}, seed.get(group) or {}
        merged: dict[str, Any] = {}
        for ident in list(s) + [i for i in lo if i not in s] + [i for i in b if i not in s]:
            if ident in merged:
                continue
            value = _pick(b.get(ident), lo.get(ident), s.get(ident))
            if value is _CONFLICT:
                conflicts.append(f"{group}: {ident}")
            elif value is not None:
                merged[ident] = value
            elif ident in lo:
                # Dropped by the seed, unchanged here: a rule is turned off, a source stays.
                merged[ident] = {**lo[ident], "active": False} if group == "rules" else lo[ident]
        out[group] = merged
    return (None if conflicts else out), conflicts


# --- the sync --------------------------------------------------------------------------------


def sync(
    engine: Engine,
    *,
    root: Path | None = None,
    apply: bool = True,
    take: Iterable[str] = (),
    adopt: Iterable[str] = (),
    author: str = SEED_AUTHOR,
    create_only: bool = False,
) -> dict[str, Any]:
    """Bring the product seeds to this install (see the module text). ``apply=False`` only
    says what would happen; ``create_only`` writes only the missing articles (``init``).
    ``take``: slugs that get the seed even over the install's own edits (a version with
    undo). ``adopt``: slugs whose differing text the install keeps, with the seed as the
    base of later merges."""
    from vibesynergy.query import knowledge

    seeds = load(root)
    take_set, adopt_set = set(take), set(adopt)
    unknown = (take_set | adopt_set) - {s.slug for s in seeds}
    if unknown:
        raise SeedError("no product seed for " + ", ".join(sorted(unknown)))
    results = []
    wrote = False
    for seed in seeds:
        with engine.begin() as conn:
            missing = (
                conn.execute(select(kb_article.c.id).where(kb_article.c.slug == seed.slug)).first()
                is None
            )
            result = _sync_one(
                conn,
                seed,
                apply=apply and (missing or not create_only),
                take=seed.slug in take_set,
                adopt=seed.slug in adopt_set,
                author=author,
            )
            written = ("created",) if create_only else ("created", "updated", "merged", "taken")
            wrote = wrote or (apply and result["action"] in written)
        results.append(result)
    if wrote:
        with engine.begin() as conn:
            knowledge._rebuild(conn)
    return {
        "applied": apply,
        "create_only": create_only,
        "results": results,
        "counts": dict(Counter(r["action"] for r in results)),
    }


def _sync_one(
    conn: Connection, seed: Seed, *, apply: bool, take: bool, adopt: bool, author: str
) -> dict[str, Any]:
    target = seed.content()
    digest = content_hash(target)
    result: dict[str, Any] = {"slug": seed.slug, "file": seed.file, "hash": digest[:12]}
    row = conn.execute(select(kb_article).where(kb_article.c.slug == seed.slug)).mappings().first()
    if row is None:
        clash = _clash(conn, seed)
        if clash:
            return {**result, "action": "conflict", "parts": clash}
        if apply:
            _create(conn, seed, author)
            _record(conn, seed.slug, target, digest, seed.file)
        return {**result, "action": "created"}
    if row["layer"] == PRIVATE:
        return {**result, "action": "private"}
    local = live_content(conn, row)
    stored = row["seed_base"] or None
    base = stored.get("content") if isinstance(stored, Mapping) else None
    base_hash = stored.get("hash") if isinstance(stored, Mapping) else None
    if local == target:
        action = "unchanged" if base_hash == digest else "adopted"
        if apply and action == "adopted":
            _record(conn, seed.slug, target, digest, seed.file)
        return {**result, "action": action}
    if take:
        if apply:
            _write(conn, seed, local, target, author)
            _record(conn, seed.slug, target, digest, seed.file)
        return {**result, "action": "taken"}
    if base is None:
        if adopt:
            if apply:
                _record(conn, seed.slug, target, digest, seed.file)
            return {**result, "action": "adopted", "kept_local": True}
        return {**result, "action": "diverged", "parts": _differences(local, target)}
    if base_hash == digest:
        return {**result, "action": "kept"}
    if local == base:
        if apply:
            _write(conn, seed, local, target, author)
            _record(conn, seed.slug, target, digest, seed.file)
        return {**result, "action": "updated"}
    merged, conflicts = merge(base, local, target)
    if merged is None:
        return {**result, "action": "conflict", "parts": conflicts}
    if apply:
        _write(conn, seed, local, merged, author)
        _record(conn, seed.slug, target, digest, seed.file)
    return {**result, "action": "merged"}


def _differences(local: Mapping[str, Any], target: Mapping[str, Any]) -> list[str]:
    """The parts where the article differs from the seed, named like merge conflicts."""
    out = [name for name in _FIELDS if local.get(name) != target.get(name)]
    if local["body_md"] != target["body_md"]:
        mine, theirs = dict(chunks(local["body_md"])), dict(chunks(target["body_md"]))
        out += [f"body_md: {k}" for k in {**theirs, **mine} if mine.get(k) != theirs.get(k)]
    for group in ("rules", "sources"):
        mine, theirs = local.get(group) or {}, target.get(group) or {}
        out += [f"{group}: {k}" for k in {**theirs, **mine} if mine.get(k) != theirs.get(k)]
    return out


def _clash(conn: Connection, seed: Seed) -> list[str]:
    """Rule or source ids of a missing seed article that another article already holds."""
    out = []
    for rule in seed.rules:
        if conn.execute(select(kb_rule.c.id).where(kb_rule.c.id == rule["id"])).first():
            out.append(f"rules: {rule['id']} belongs to another article")
    for source in seed.sources:
        if conn.execute(select(kb_source.c.id).where(kb_source.c.id == source["id"])).first():
            out.append(f"sources: {source['id']} belongs to another article")
    return out


def _create(conn: Connection, seed: Seed, author: str) -> None:
    from vibesynergy.query import knowledge

    knowledge._apply_article(
        conn,
        seed.slug,
        author,
        title=seed.title,
        body_md=seed.body_md,
        topic=seed.topic,
        evidence_grade=seed.grade,
        status=seed.status,
        revert_to=None,
    )
    article = conn.execute(select(kb_article).where(kb_article.c.slug == seed.slug)).mappings()
    article_id = article.one()["id"]
    for rule in seed.rules:
        knowledge._apply_rule(
            conn,
            rule["id"],
            author,
            {
                "article_slug": seed.slug,
                "text": rule["text"],
                "grade": rule.get("grade", "C"),
                "active": rule.get("active", True),
            },
            move=False,
        )
    for source in seed.sources:
        knowledge._apply_source(conn, dict(source), author, article_id)


def _record(conn: Connection, slug: str, content: Mapping[str, Any], digest: str, file: str):
    conn.execute(
        kb_article.update()
        .where(kb_article.c.slug == slug)
        .values(layer=PRODUCT, seed_base={"file": file, "hash": digest, "content": dict(content)})
    )


def _write(
    conn: Connection,
    seed: Seed,
    local: Mapping[str, Any],
    new: Mapping[str, Any],
    author: str,
) -> None:
    """Write ``new`` over ``local`` as knowledge-base changes (a version, an entry with
    undo), one per article, rule and source that differs."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import knowledge

    proposal = f"seed:{content_hash(new)[:12]}"
    reason = REASON.format(file=seed.file)
    grounds = {"requested_by_athlete": False, "seed": {"file": seed.file}}
    now = utc_now()

    def change(kind: str, target: str, changes: dict[str, Any]) -> None:
        knowledge._apply_grounded(
            conn,
            proposal,
            kind=kind,
            target=target,
            changes=changes,
            author=author,
            reason=reason,
            grounds=grounds,
            base=knowledge._version_of(conn, kind, target),
            now=now,
        )

    article = {k: new[k] for k in (*_FIELDS, "body_md") if new[k] != local[k]}
    if article:
        change("article", seed.slug, article)
    for ident, rule in new["rules"].items():
        if local["rules"].get(ident) != rule:
            change("rule", ident, {**rule, "article_slug": seed.slug})
    verified = {s["id"]: s.get("verified_at") for s in seed.sources}
    for ident, source in new["sources"].items():
        if local["sources"].get(ident) != source:
            payload = {**source, "article_slug": seed.slug}
            if ident not in local["sources"] and verified.get(ident):
                payload["verified_at"] = verified[ident]
            change("source", ident, payload)


# --- privacy lint ----------------------------------------------------------------------------

# Generic checks on product seeds; the install's own words come from ``private_markers``.
_GENERIC = (
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("ip_address", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    ("host", re.compile(r"\b[\w-]+\.(?:ts\.net|local|lan|home\.arpa)\b", re.I)),
    ("activity_id", re.compile(r"\b(?:strava|garmin)\s*[:#/]\s*\d{6,}|/activit(?:y|ies)/\d{6,}")),
    ("phone", re.compile(r"(?<!\w)\+\d{2}[\d \-]{8,}\d")),
    ("date", re.compile(r"\b\d{1,2}-\d{1,2}-20\d{2}\b|\b20\d{2}-\d{2}-\d{2}\b")),
)


def privacy_findings(
    markers: Iterable[str] = (), *, root: Path | None = None
) -> list[dict[str, Any]]:
    """What a product seed holds that is personal: ``{slug, where, check, found}`` per hit.
    ``where``: title, body, a rule id or a source id. Empty when the seeds are clean."""
    from vibesynergy.query import kb_lint

    words = kb_lint.clean_markers(list(markers))
    out: list[dict[str, Any]] = []
    for seed in load(root):
        texts: list[tuple[str, str]] = [("title", seed.title), ("body", seed.body_md)]
        texts += [(r["id"], str(r["text"])) for r in seed.rules]
        texts += [
            (s["id"], " ".join(str(s.get(k) or "") for k in ("citation", "doi", "url")))
            for s in seed.sources
        ]
        for where, value in texts:
            for check, pattern in _GENERIC:
                for match in pattern.finditer(value):
                    out.append(
                        {"slug": seed.slug, "where": where, "check": check, "found": match[0]}
                    )
            for word in kb_lint.private_markers(value, words):
                out.append({"slug": seed.slug, "where": where, "check": "marker", "found": word})
    return out
