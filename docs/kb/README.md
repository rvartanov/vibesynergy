# The product knowledge base (#331)

VibeSynergy's knowledge base has two layers.

- **Product** (`layer = "product"`): the same for every install and kept in this repository.
  It covers the AI coach's routine prompts and working method, the training methods, the
  season and workout methods, the reference tables and the evidence articles with their rules
  and sources. A new install works from the repository alone.
- **Private** (`layer = "private"`): what is relevant to one athlete, kept only in that
  install. A private article has its own slug and names in `supplements` the product
  article it adds to. It never replaces a product article: it cannot take a product slug
  (or an `evidence-*`, `method-*` or `coach-prompt-*` slug) and cannot take a product rule
  id. The booklet and the plan export print its rules after the method's
  (`plan_rules.private_supplements`), and `vibesynergy_kb_get` names it under the product
  article's `supplemented_by`.

## The seeds

[`seeds.toml`](seeds.toml) lists every product article: `slug`, `file` (relative to
`docs/`), `title`, `topic`, `grade` and its `rules` and `sources`. The text is in the file:

- `coach-prompts/<job>.md`: the routine prompts;
- `plan-methods/method-<id>.md` and `plan-methods/plan-builder-help.md`: the training methods;
- `workout-method.md`: the workout library's values, with the shared templates of the methods;
- `kb/<slug>.md`: the rest (working method, season method, reference tables, evidence).

A leading `<!-- … -->` comment in a file is not part of the article. The wheel carries the
seeds (`vibesynergy/_docs`).

Product text holds nothing personal: no names, places, races, groups, dates, account or
activity ids. `vibesynergy kb check-seeds` checks the seeds with the install's own words
(`[knowledge] private_markers` in config.toml) and generic checks (e-mail addresses, IP
addresses, private host names, activity ids, phone numbers, full dates); the tests run the
generic checks.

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
| `conflict` | both changed the same part | no |
| `kept` | the install edited it; the seed did not change | no |
| `diverged` | it differs from the seed and was never synced | no |
| `private` | a private article has the slug | never |

The merge is three-way: the seed the article was last synced with (`kb_article.seed_base`),
the article now and the new seed. It compares the title, topic, grade and status as values,
the rules and sources by id, and the text per part: a Markdown heading, or a table
(`[name]`, `[[name]]`) in the TOML block. A rule the seed drops is turned off unless the
install changed it; a source stays. Every write is a knowledge-base change with its entry
and undo ("Herstellen"). An edit of the install is never overwritten: a conflict or a
diverged article waits until the owner runs `--take <slug>` (the seed, as a new version) or
`--adopt <slug>` (keep the article; the seed becomes the base of later merges).
