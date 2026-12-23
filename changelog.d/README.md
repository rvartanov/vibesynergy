# Changelog lines that wait for a release

A pull request that changes something you or an AI app notice adds one file here, so open
pull requests do not conflict in CHANGELOG.md. The name is the pull request or issue number
and a word: `changelog.d/<number>-<word>.md`, for example `141-plan-export.md`. In it, one or
more lines in plain language, as in CHANGELOG.md, each starting with `- `:

```markdown
- Plan → Calendar can export the week as a file (#141).
```

The release puts the lines under the new version in CHANGELOG.md, after the ones under
`## Unreleased`, by number, and removes the files. This file stays. See
[CONTRIBUTING.md](../CONTRIBUTING.md#versions-and-changelog).
