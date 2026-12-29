# Security policy

VibeSynergy is a single-user, self-hosted app: you run it for yourself, on your own machine
or server. There is no hosted service run by the project.

## Reporting a problem privately

Please do not open a public issue for a security problem. Use GitHub's private reporting
instead: on the repository page open **Security → Report a vulnerability**
(a [private security advisory](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).
Say what you found, the version (footer of the portal, or `vibesynergy version`), and the
steps to see it. Leave out real health data, tokens and personal details.

## Checks in CI

- Secrets: gitleaks on every pull request and weekly over the full history (`secret-scan.yml`).
- Dependencies: pip-audit on the locked Python dependencies when the lock changes and weekly
  (`dependency-audit.yml`); Dependabot opens weekly, grouped update pull requests
  (`.github/dependabot.yml`). An advisory without a fixed release, in code VibeSynergy does not
  use, may be skipped there with a reason and an end date.

## In scope

- Getting into the portal, the MCP server or the API without signing in, or with less than
  the right permission (login, second step, passkeys, sessions, scopes, tokens). A passkey
  replaces the second step by design (#405); adding one needs a full login and the password,
  adding or removing one is mailed to the account, and `vibesynergy password-reset
  --reset-mfa` removes every passkey along with the second step and at once ends every session
  and every passkey ceremony in progress.
- Getting in through your own sign-in service (#1139) as somebody it did not name, or keeping a
  session it ended. A strong sign-in there replaces the second step by design; connecting needs
  a full login and the password, and `--reset-mfa` disconnects it.
- Stored credentials leaking (they are meant to be encrypted and never sent back to a page).
- Cross-site scripting, request forgery, injection, path traversal and similar flaws in the
  portal or the MCP server.
- Secrets or personal data committed to the repository.

## Out of scope

- Problems that need access to the machine or the data folder the app runs on.
- Missing hardening of your own server, proxy or network around the app.
- Denial of service by a signed-in owner, and findings in third-party services the app
  connects to (report those to their owners).

This is a small project run by one person: expect a reply when there is time, not a fixed
deadline. Fixes ship as a normal release and are named in the [CHANGELOG](CHANGELOG.md).
