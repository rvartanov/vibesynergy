# The product knowledge base (#331)

VibeSynergy's knowledge base has two layers.

- **Product** (`layer = "product"`): the same for every install and kept in this repository.
  It covers the AI coach's routine prompts and working method, the training methods, the
  season and workout methods, the reference tables and the evidence articles with their rules
  and sources. A new install works from the repository alone.
- **Private** (`layer = "private"`): what is relevant to one athlete, kept only in that
  install. A private article (a custom article in the portal) has its own slug and may name in
  `supplements` the product article it adds to. It never replaces a product article: it cannot take a product slug
  (or an `evidence-*`, `method-*` or `coach-prompt-*` slug) and cannot take a product rule
  id. The booklet and the plan export print its rules after the method's
  (`plan_rules.private_supplements`), and `vibesynergy_kb_get` names it under the product
  article's `supplemented_by`.

A product article is read-only for the athlete and the AI coach: its text comes with a
VibeSynergy version. What steers it for one athlete is a **note** on the article (author and
date, changed or removed later, logged with an undo; `vibesynergy_kb_note_add`). A note
supplements the article and never overrides a method or a safety rule. A short private
supplement is such a note (migration 0108 made them from the private articles that were
only a remark: up to 1500 characters, no heading, no rules or sources of its own); a long
or structured one stays a private article with its link in `supplements`. Rule and source
history and pending proposals also keep their referenced articles. A converted article's slug
stays reserved so a downgrade can restore it.

## Language

An article is one row: the Dutch text is the source, and an English text sits in the same body
after a line `<!-- lang: en -->` (`query/kb_language.py`). In the repository the English text is
its own file, `file_en` in `seeds.toml` (`docs/kb/en/<slug>.md`, starting with its `# ` title),
and the seed loader appends it, so the sync compares and merges it like any other part. Structured
values (the ```toml block of a method, rules, sources) stay in the Dutch source; texts inside a
block carry `nl` and `en` keys (names, add-on reasons, the builder help). A reader of the English
text gets the source's ```toml block after it, so the definition is never lost.

Reading rule: the reader's language when the article has it, else the Dutch source text with
`fallback: true` (the portal shows "(only in Dutch)"), else the first text there is. The
language is the one in Settings → System (the portal's cookie or browser setting, and for the
MCP tools and the AI coach the saved setting; `auto` reads as Dutch there). A custom article and
a note are one text in the language of their author. A coach profile keeps its own
`## Nederlands` / `## English` sections.

Each seed has an English text (`file_en`), or says why not: `single_language = "<reason>"` for
text written for the AI coach in one language (the routine prompts, the working method; the AI
coach's output language comes from the setting), or `en_pending = true` while the translation is
still to come. `tests/test_kb_language.py` fails on an article with none of them and lists
which are pending. Rule and source wording stays Dutch for now.

Every shipped article now has English text or a stated reason. Some evidence articles were
written in English; their English text is a copy of the article (`docs/kb/en/<slug>.md`) until
the Dutch source text is written. A new product article gets its English text in the same pull
request; `en_pending` is for a translation that follows right after.

## The seeds

[`seeds.toml`](seeds.toml) lists every product article: `slug`, `file` (relative to
`docs/`), `title`, `topic`, `grade` and its `rules` and `sources`. The text is in the file:

- `coach-prompts/<job>.md`: the routine prompts;
- `plan-methods/method-<id>.md` and `plan-methods/plan-builder-help.md`: the training methods;
- `workout-method.md`: the workout library's values, with the shared templates of the methods;
- `kb/<slug>.md`: the rest (working method, season method, reference tables, evidence).

Each article also has `used_for` (what reads it and what it decides there, in the article's
own language), and where code reads it `read_by` (files relative to `src/vibesynergy`) and
optionally `read_marker` (the text those files hold; the slug when absent).
`tests/test_kb_used_for.py` fails on a missing `used_for` or a file that no longer holds the
slug. The portal shows `used_for` in a collapsed "Gebruikt voor" on the article page. These
three fields are not part of what the sync compares, so they never cause a conflict.

A leading `<!-- … -->` comment in a file is not part of the article. The wheel carries the
seeds (`vibesynergy/_docs`).

Product text holds nothing personal: no names, places, races, groups, dates, account or
activity ids. `vibesynergy kb check-seeds` checks the seeds with the install's own words
(`[knowledge] private_markers` in config.toml) and generic checks (e-mail addresses, IPv4
and IPv6 addresses, private host names, host:port and ports in URLs, activity ids,
intervals.icu ids, phone numbers, full dates in digits or words). It reads each seed's
title, text, leading comment, rules and sources, the manifest's comments and every other
file under `docs/kb`; the tests run the generic checks.

## The sync

`vibesynergy kb sync` shows per article what would happen; `--apply` writes. `vibesynergy init`
writes only the articles that are missing, so a new install gets the whole product KB.

| Action | When | Written |
|---|---|---|
| `created` | the install has no such article | yes |
| `unchanged` | the article is the seed | no |
| `adopted` | the article is the seed (or `--adopt`), now recorded as its base | base only |
| `updated` | the install did not edit it since the last sync; the seed changed | yes |
| `merged` | both changed, in different parts | yes |
| `conflict` | both changed the same part; a private article has the slug; a rule or source id the write would add belongs to another article; an update would add a new source | no |
| `kept` | the install edited it; the seed did not change | no |
| `diverged` | it differs from the seed and was never synced | no |
| `failed` | the article raised an error (the reason is shown); the others go on | no |

A run that writes also compares the search index with the text in use and makes it again when
it differs, also when no article changed, so a second run repairs what an earlier one left
half done. `db upgrade` also counts the articles that wait for a choice (`conflict`,
`diverged`). Without `--apply` the command says when the index is out of date. `kb sync` exits
with code 1 when an article or the index failed. `vibesynergy db upgrade` then prints
`WARNING: Knowledge base not up to date` with the reasons and keeps exit code 0: the database
is upgraded, and running it again after solving the cause repairs the rest.

The merge is three-way: the seed the article was last synced with (`kb_article.seed_base`),
the article now and the new seed. It compares the title, topic, grade and status as values,
the rules and sources by id, and the text per part: a Markdown heading, or a table
(`[name]`, `[[name]]`) in the TOML block. Parts under a heading that repeats are matched by
content, not position; when both sides changed such a group and one of them added or
edited a part, the group is a conflict. A rule the seed drops is turned off unless the
install changed it; a source stays. Every write has a change-log entry. Shipped read-only
articles also retain their protection on restore. For articles the athlete can change, undo
restores the earlier seed base so the next sync shows the difference again. A new source has no undo, so only `--take` adds one. An edit of the install is never overwritten: a conflict or a
diverged article waits until the owner runs `--take <slug>` (the seed, as a new version) or
`--adopt <slug>` (keep the article; the seed becomes the base of later merges).
