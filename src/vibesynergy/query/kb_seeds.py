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
- ``failed``: the article raised an error (the reason is given); the others go on.

A ``conflict`` is also: an article of the private layer has the slug (it is never written),
or a write would add a rule or source id another article holds (it is never moved), or an
update would add a new source (a source has no undo; ``take`` adds it).

A run that writes also checks the search index against the text in use and makes it again
when it differs, also when no article changed: an earlier run may have failed halfway
(#1004). ``problems`` names what failed.

An edit of the install is never overwritten without ``take``. The athlete's article and its
history stay, and every write is a version with its entry in the change log.
Undo of a sync write also puts back the seed base from before it (``restore_seed_base``),
so the next sync sees the difference again.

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

from vibesynergy.query import kb_language
from vibesynergy.store.schema import kb_article, kb_rule, kb_source

MANIFEST = "kb/seeds.toml"
SEED_AUTHOR = "seed:docs/kb"
PRODUCT = "product"
PRIVATE = "private"
LAYERS = frozenset({PRODUCT, PRIVATE})
# Slugs of the product's own kinds: never a private article's (#331).
PRODUCT_PREFIXES = ("evidence-", "method-", "coach-prompt-")
# The fixed start of the line ``db upgrade`` prints when this part failed. ``updater`` and the
# deploy workflow look for it.
NOT_UPDATED = "Knowledge base not up to date"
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
    # What the article is used for (#467): shown on the article page and checked by a test. It
    # lives in the manifest, never in ``content()``, so the sync does not compare it and an
    # install that edited the article never gets a conflict over it.
    used_for: str = ""
    read_by: tuple[str, ...] = ()  # the code files (relative to the package) that read it
    read_marker: str = ""  # the text those files hold; the slug when empty
    # Language (#273): the English text lives in ``file_en`` and is appended to the body as a
    # section (``query/kb_language``). ``single_language`` is the reason an article has no
    # English text on purpose; ``en_pending`` marks one whose translation is still to come.
    file_en: str = ""
    single_language: str = ""
    en_pending: bool = False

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
        file_en = str(item.get("file_en") or "")
        single = str(item.get("single_language") or "").strip()
        pending = bool(item.get("en_pending", False))
        if file_en:
            en_path = base / file_en
            if not en_path.is_file():
                raise SeedError(f"{MANIFEST}: {slug}: no file {file_en}")
            english = _LEADING_COMMENT.sub("", en_path.read_text(encoding="utf-8"), count=1)
            if not english.strip():
                raise SeedError(f"{MANIFEST}: {slug}: {file_en} is empty")
            body = kb_language.join(body, {"en": english})
        if sum(bool(x) for x in (file_en, single, pending)) > 1:
            raise SeedError(
                f"{MANIFEST}: {slug}: file_en, single_language, en_pending exclude each other"
            )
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
                used_for=str(item.get("used_for") or "").strip(),
                read_by=tuple(str(x) for x in item.get("read_by") or ()),
                read_marker=str(item.get("read_marker") or ""),
                file_en=file_en,
                single_language=single,
                en_pending=pending,
            )
        )
    return tuple(seeds)


def product_slugs() -> frozenset[str]:
    """The slugs of the product seeds; empty when the seeds are not found."""
    try:
        return frozenset(s.slug for s in load())
    except SeedError:
        return frozenset()


def used_for(slug: str) -> str:
    """The "used for" text of a product seed (#467); empty for an article that is not one
    (the athlete's or the AI coach's own) or when the seeds are not found."""
    try:
        return next((s.used_for for s in load() if s.slug == slug), "")
    except SeedError:
        return ""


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


def chunks(text: str, by_content: Iterable[str] = ()) -> list[tuple[str, str]]:
    """The text in parts, each with a key: the part before the first heading, then one part
    per Markdown heading, and within a ```toml block one part per table (``[x]``,
    ``[[x]]``). A key that repeats gets ``#2``, ``#3``. A heading in ``by_content`` is keyed
    by its content (``heading@hash``), so a part keeps its key when one before it goes.
    Joined with newlines they give the text back."""
    content_keyed = set(by_content)
    out: list[tuple[str, str]] = []
    key, lines = "(start)", []
    header_of: list[str | None] = []
    current: str | None = None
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
            header_of.append(current)
            key, current, lines = header, header, []
        lines.append(line)
    out.append((key, "\n".join(lines)))
    header_of.append(current)
    keyed: list[tuple[str, str]] = []
    seen: Counter[str] = Counter()
    for (k, v), header in zip(out, header_of, strict=True):
        if k == "(start)" and v == "":
            continue
        if header is not None and header in content_keyed:
            k = f"{header}@{hashlib.sha256(v.encode()).hexdigest()[:12]}"
        seen[k] += 1
        keyed.append((k if seen[k] == 1 else f"{k}#{seen[k]}", v))
    return keyed


def _heading(key: str) -> str:
    head, _, n = key.rpartition("#")
    return head if head and n.isdigit() else key


def merge_text(base: str, local: str, seed: str) -> tuple[str | None, list[str]]:
    """Three-way merge of a text by its parts (``chunks``): (merged text, conflicting parts).
    The merged text is None when a part conflicts. Parts under a heading that repeats are
    matched by content, not by position; when both sides changed such a group and one of
    them added or edited a part in it, the group is a conflict (only deletions on both sides
    are kept together)."""
    repeated = _repeated_headings(base, local, seed)
    b_list = chunks(base, repeated)
    lo, s = chunks(local, repeated), chunks(seed, repeated)
    b, lmap, smap = dict(b_list), dict(lo), dict(s)
    conflicts: list[str] = []
    skip: set[str] = set()
    for heading in sorted(repeated):
        group = [Counter(v for k, v in parts if _group(k) == heading) for parts in (b_list, lo, s)]
        gb, gl, gs = group
        if gl != gb and gs != gb and gl != gs and (gl - gb or gs - gb):
            conflicts.append(heading)
            skip.add(heading)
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
    for k in order:
        if _group(k) in skip:
            continue
        value = _pick(b.get(k), lmap.get(k), smap.get(k))
        if value is _CONFLICT:
            conflicts.append(k)
        elif value is not None:
            out.append(value)
    return (None if conflicts else "\n".join(out)), conflicts


def _group(key: str) -> str:
    """The heading of a content-keyed part (``heading@hash``, maybe ``#n``)."""
    return _heading(key).split("@", 1)[0] if "@" in key else ""


def _repeated_headings(*texts: str) -> set[str]:
    out: set[str] = set()
    for text in texts:
        counts = Counter(_heading(k) for k, _ in chunks(text))
        out |= {k for k, n in counts.items() if n > 1 and k != "(start)"}
    return out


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
    unedited_only: bool = False,
) -> dict[str, Any]:
    """Bring the product seeds to this install (see the module text). ``apply=False`` only
    says what would happen; ``create_only`` writes only the missing articles (``init``).
    ``unedited_only`` (``db upgrade``, #451) writes missing articles and the ones the install
    did not edit; an edited article is left as it is (``skipped_edited``), merge or not.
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
    for seed in seeds:
        try:
            with engine.begin() as conn:
                conn.execution_options(kb_seed_slug=seed.slug)
                missing = (
                    conn.execute(
                        select(kb_article.c.id).where(kb_article.c.slug == seed.slug)
                    ).first()
                    is None
                )
                result = _sync_one(
                    conn,
                    seed,
                    apply=apply and (missing or not create_only),
                    take=seed.slug in take_set,
                    adopt=seed.slug in adopt_set,
                    author=author,
                    unedited_only=unedited_only,
                )
        except Exception as exc:  # one broken article never stops the others
            result = {
                "slug": seed.slug,
                "file": seed.file,
                "action": "failed",
                "reason": brief_error(exc),
            }
        results.append(result)
    index_error = None
    try:
        if apply:
            index = "rebuilt" if knowledge.repair_index(engine) else "current"
        else:
            with engine.connect() as conn:
                index = "current" if knowledge.index_is_current(conn) else "stale"
    except Exception as exc:  # the articles are written; the report says what is not
        index, index_error = "failed", brief_error(exc)
    return {
        "applied": apply,
        "create_only": create_only,
        "results": results,
        "counts": dict(Counter(r["action"] for r in results)),
        "index": index,
        "index_error": index_error,
    }


def brief_error(exc: BaseException) -> str:
    """The error without the SQL statement and its values: those hold whole article texts."""
    cause = getattr(exc, "orig", None) or exc
    return f"{type(cause).__name__}: {cause}"


def problems(report: Mapping[str, Any]) -> list[str]:
    """What failed in a ``sync``, one line for the search index and one per article."""
    out = [f"search index: {report['index_error']}"] if report["index"] == "failed" else []
    failed = [r for r in report["results"] if r["action"] == "failed"]
    return out + [f"{r['slug']}: {r['reason']}" for r in failed]


def install(engine: Engine) -> None:
    """The knowledge base of a fresh install, whole or not at all: for a database that is made
    to be read (the plan audit, the plan site)."""
    if failed := problems(sync(engine, create_only=True)):
        raise RuntimeError("the knowledge base is not complete: " + "; ".join(failed))


def _sync_one(
    conn: Connection,
    seed: Seed,
    *,
    apply: bool,
    take: bool,
    adopt: bool,
    author: str,
    unedited_only: bool = False,
) -> dict[str, Any]:
    target = seed.content()
    digest = content_hash(target)
    result: dict[str, Any] = {"slug": seed.slug, "file": seed.file, "hash": digest[:12]}
    row = conn.execute(select(kb_article).where(kb_article.c.slug == seed.slug)).mappings().first()
    if row is None:
        clash = _clash(conn, None, {r["id"] for r in seed.rules}, {s["id"] for s in seed.sources})
        if clash:
            return {**result, "action": "conflict", "parts": clash}
        if apply:
            _create(conn, seed, author)
            _record(conn, seed.slug, target, digest, seed.file)
        return {**result, "action": "created"}
    if row["layer"] == PRIVATE:
        return {
            **result,
            "action": "conflict",
            "parts": [f"slug: {seed.slug} is a private article of this install"],
        }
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
        if blocked := _blocked(conn, row["id"], local, target, take=True):
            return {**result, "action": "conflict", "parts": blocked}
        if apply:
            _write(conn, seed, local, target, author, stored, digest)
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
        if blocked := _blocked(conn, row["id"], local, target, take=False):
            return {**result, "action": "conflict", "parts": blocked}
        if apply:
            _write(conn, seed, local, target, author, stored, digest)
            _record(conn, seed.slug, target, digest, seed.file)
        return {**result, "action": "updated"}
    if unedited_only:
        return {**result, "action": "skipped_edited"}
    merged, conflicts = merge(base, local, target)
    if merged is None:
        return {**result, "action": "conflict", "parts": conflicts}
    if blocked := _blocked(conn, row["id"], local, merged, take=False):
        return {**result, "action": "conflict", "parts": blocked}
    if apply:
        _write(conn, seed, local, merged, author, stored, digest)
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


def _clash(
    conn: Connection, article_id: str | None, rule_ids: Iterable[str], source_ids: Iterable[str]
) -> list[str]:
    """Rule and source ids a write would add that another article (product or private)
    holds: writing them would move them. Nothing is moved; the ids are named."""
    out = []
    for table, group, ids in ((kb_rule, "rules", rule_ids), (kb_source, "sources", source_ids)):
        for ident in sorted(ids):
            owner = conn.execute(
                select(kb_article.c.id, kb_article.c.slug)
                .select_from(table.join(kb_article, table.c.article_id == kb_article.c.id))
                .where(table.c.id == ident)
            ).first()
            if owner is not None and owner.id != article_id:
                out.append(f"{group}: {ident} belongs to {owner.slug}")
    return out


def _blocked(
    conn: Connection,
    article_id: str,
    local: Mapping[str, Any],
    new: Mapping[str, Any],
    *,
    take: bool,
) -> list[str]:
    """Why writing ``new`` over ``local`` is refused: rule or source ids another article
    holds, and (unless the owner chose ``take``) new sources, since a source added cannot be
    taken out again by undo and every write of the sync is undoable."""
    rules = set(new["rules"]) - set(local["rules"])
    sources = set(new["sources"]) - set(local["sources"])
    out = _clash(conn, article_id, rules, sources)
    if not take:
        held = {p.split(" ", 2)[1] for p in out if p.startswith("sources: ")}
        out += [
            f"sources: {ident} is new; a new source has no undo, sync with take to add it"
            for ident in sorted(sources - held)
        ]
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
    stored: Mapping[str, Any] | None,
    digest: str,
) -> None:
    """Write ``new`` over ``local`` as knowledge-base changes (a version, an entry with
    undo), one per article, rule and source that differs. Each entry keeps the article's
    seed base from before (``base_before``): undo puts it back (``restore_seed_base``)."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import knowledge

    proposal = f"seed:{content_hash(new)[:12]}"
    reason = REASON.format(file=seed.file)
    grounds = {
        "requested_by_athlete": False,
        "seed": {
            "file": seed.file,
            "hash": digest,
            "base_before": dict(stored) if stored else None,
        },
    }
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


def restore_seed_base(conn: Connection, slug: str | None, grounds: Mapping[str, Any]) -> None:
    """After undo of a sync write: the article's seed base from before that write, when the
    base is still the one that write recorded (a later sync moved it on otherwise)."""
    seed = grounds.get("seed") if isinstance(grounds, Mapping) else None
    if not slug or not isinstance(seed, Mapping) or "base_before" not in seed:
        return
    row = conn.execute(select(kb_article.c.seed_base).where(kb_article.c.slug == slug)).first()
    current = row.seed_base if row is not None else None
    if isinstance(current, Mapping) and current.get("hash") == seed.get("hash"):
        conn.execute(
            kb_article.update()
            .where(kb_article.c.slug == slug)
            .values(seed_base=seed["base_before"])
        )


# --- privacy lint ----------------------------------------------------------------------------

# Generic checks on product seeds; the install's own words come from ``private_markers``.
_MONTHS = (
    r"jan(?:uari|uary)?|feb(?:ruari|ruary)?|maart|march|mar|mrt|apr(?:il)?|mei|may|"
    r"jun[ie]?|jul[iy]?|aug(?:ustus|ust)?|sep(?:t|tember)?|o[ck]t(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?"
)
_GENERIC = (
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("ip_address", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    (
        "ipv6",
        re.compile(
            r"(?<![\w:])(?=[\d:]*[a-f])(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}(?![\w:])"
            r"|(?<![\w:])(?:[0-9a-f]{1,4}:){1,7}:(?:[0-9a-f]{1,4})?(?![\w:])|(?<![\w:])::1\b",
            re.I,
        ),
    ),
    ("host", re.compile(r"\b[\w-]+\.(?:ts\.net|local|lan|home\.arpa)\b", re.I)),
    (
        "port",
        re.compile(
            r"\b[a-z][a-z+.-]*://[^\s/:?#]+:\d{1,5}\b|\b(?:localhost|[a-z][\w-]*(?:\.[\w-]+)+)"
            r":\d{2,5}\b",
            re.I,
        ),
    ),
    ("activity_id", re.compile(r"\b(?:strava|garmin)\s*[:#/]\s*\d{6,}|/activit(?:y|ies)/\d{6,}")),
    ("intervals_id", re.compile(r"\bi\d{4,}\b")),
    ("phone", re.compile(r"(?<!\w)\+\d{2}[\d \-]{8,}\d|(?<![\w.,/-])0[1-9](?:[ -]?\d){8}(?!\d)")),
    (
        "date",
        re.compile(
            r"\b\d{1,2}-\d{1,2}-20\d{2}\b|\b20\d{2}-\d{2}-\d{2}\b"
            r"|\b\d{1,2}/\d{1,2}/(?:19|20)?\d{2}\b"
            rf"|\b\d{{1,2}}\.?\s+(?:{_MONTHS})\.?\s+(?:19|20)\d{{2}}\b"
            rf"|\b(?:{_MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+(?:19|20)\d{{2}}\b",
            re.I,
        ),
    ),
)


def _scan(
    out: list[dict[str, Any]], slug: str, where: str, value: str, words: Iterable[str]
) -> None:
    from vibesynergy.query import kb_lint

    for check, pattern in _GENERIC:
        for match in pattern.finditer(value):
            out.append({"slug": slug, "where": where, "check": check, "found": match[0]})
    for word in kb_lint.private_markers(value, words):
        out.append({"slug": slug, "where": where, "check": "marker", "found": word})


def privacy_findings(
    markers: Iterable[str] = (), *, root: Path | None = None
) -> list[dict[str, Any]]:
    """What a product seed holds that is personal: ``{slug, where, check, found}`` per hit.
    ``where``: title, body, comment (the file's leading comment), a rule id or a source id;
    for a file under ``kb/`` that no seed lists (and the manifest's own comments) ``slug``
    is the file and ``where`` is ``file``. Empty when the seeds are clean."""
    from vibesynergy.query import kb_lint

    words = kb_lint.clean_markers(list(markers))
    found = root or seed_root()
    out: list[dict[str, Any]] = []
    listed: set[Path] = set()
    for seed in load(root):
        texts: list[tuple[str, str]] = [("title", seed.title), ("body", seed.body_md)]
        if found is not None:
            path = (found / seed.file).resolve()
            listed.add(path)
            lead = _LEADING_COMMENT.match(path.read_text(encoding="utf-8"))
            if lead:
                texts.append(("comment", lead[0]))
        texts += [(r["id"], str(r["text"])) for r in seed.rules]
        texts += [
            (s["id"], " ".join(str(s.get(k) or "") for k in ("citation", "doi", "url")))
            for s in seed.sources
        ]
        for where, value in texts:
            _scan(out, seed.slug, where, value, words)
    if found is not None:
        manifest = found / MANIFEST
        comments = "\n".join(
            line
            for line in manifest.read_text(encoding="utf-8").splitlines()
            if line.lstrip().startswith("#")
        )
        _scan(out, MANIFEST, "file", comments, words)
        for path in sorted((found / "kb").rglob("*")):
            if path.is_file() and path.resolve() not in listed and path != manifest:
                try:
                    value = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                _scan(out, path.relative_to(found).as_posix(), "file", value, words)
    return out
