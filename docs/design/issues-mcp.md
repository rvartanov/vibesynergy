# Issues through MCP (#316)

Status: both ways are built ([MCP.md](../MCP.md) section 3.11). The token way has its own right,
`issues.file`, next to `issues`; what was filed shows in the app's activity under Settings →
Sharing, not in a list of its own.

## Purpose

An AI assistant in an MCP session reports a bug or idea, finds duplicates and adds
information, with the same rules as the portal ([REPORTING.md](../REPORTING.md)).

## Shows by default

Nothing new on the main screens. The "report a bug" button stays as it is. In Settings,
per connected app, a right "File issues", off by default.

## Behind a tap

A short list of what agents filed (number, title, agent, time) with links, and why a draft
was held back by the privacy check.

## Where it lives

`mcp/tools/` (new module) and `query/issue_reports.py`; the right is an opt-in scope
`issues` in `mcp/scopes.py`. `docs/MCP.md` and `docs/REPORTING.md` describe it.

## Two ways to send

- **Without a token** (the default): the tool returns a prefilled new-issue address, as the
  portal button does. The user creates the issue in their own account.
- **With a token** the install's owner adds as a secret (one repository, issues only): the
  tool creates the issue or comment itself. It is never returned or logged. This changes
  today's rule that the server keeps no GitHub token.

## Data shape

- Tools: `vibesynergy_issue_search` (candidate duplicates), `vibesynergy_issue_list`,
  `vibesynergy_issue_get`, `vibesynergy_issue_create`, `vibesynergy_issue_comment`.
- `create` takes the search's result id, so a duplicate check always happens. Returns
  number, address and status.
- Labels `bug` or `enhancement`; the agent sets no priority.
- The footer names the client app.
- The text is checked before sending: e-mail addresses, tokens, hostnames, addresses,
  coordinates, long ids. A held draft returns the reasons and nothing is sent. A pattern
  check cannot recognise every name or health detail; the tool description states the
  rules and the list in Settings shows what went out.
- Issues are public data written by others: the tools mark their text as data, not
  instructions.

## Build steps

1. Privacy check with tests on made-up strings.
2. Search, list, get and the prefilled address.
3. Token client, comment, create, rate limit.
4. Scope, Settings row and log, docs.

## Open questions

| Question | Recommended default |
|---|---|
| Whose token files the issue? | A dedicated bot or app token per install, not a personal one |
| Ship both ways at once? | First the prefilled address, then the token way |
| Limit per day? | Five new issues and twenty comments per install |
