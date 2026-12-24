# New Dutch texts

A pull request that adds Dutch texts puts them in one new file here, so open pull requests do
not conflict in `nl.json`. The name is the pull request or issue number and a word:
`<number>-<word>.json`, for example `141-plan-export.json`. The English text is the key:

```json
{
 "Export the week": "Exporteer de week"
}
```

The app reads `nl.json` and the files here as one catalogue (`vibesynergy.i18n.dutch_catalogue`),
and the portal gets it as one file. A text that already exists is changed or removed where it
stands, in `nl.json` or here. A key stands in one place only; `tests/test_i18n_additions.py` checks that.
