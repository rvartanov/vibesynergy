"""Filing issues and comments on GitHub with the install's own token (#316).

Off until the server's owner stores a token (``vibesynergy support issue-token``) and gives an
app the separate right ``issues.file``; without both, ``query.issue_reports`` makes a draft the
user submits. The token is one that can do little else: a fine-grained one for the repository,
or a classic one of a separate bot account with only ``public_repo`` (GitHub gives a
fine-grained token no access to a public repository its account does not own). It is kept in
the encrypted credential store with the repository it was given for, sent to GitHub's API only,
and never returned, logged or put in an error.

Every text went through the privacy screen before it gets here. The install files at most
``ISSUES_A_DAY`` issues and ``COMMENTS_A_DAY`` comments in 24 hours, all apps together,
counted in the audit log. A call is counted before it is sent; one GitHub clearly refused is
not, and one without an answer stays counted, for it may have arrived. After ``REFUSALS_A_DAY``
refusals nothing is sent until they are a day old or a new token is stored.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import requests
from requests.auth import AuthBase
from sqlalchemy import Connection, func, insert, select, update

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log

SECRETS = "github"
FILED = "issue.filed"
COMMENTED = "issue.commented"
ISSUES_A_DAY = 5
COMMENTS_A_DAY = 20
REFUSALS_A_DAY = 10

_API = "https://api.github.com"
_TIMEOUT = 20
_FINE = re.compile(r"github_pat_\w{20,}")
_CLASSIC = re.compile(r"ghp_\w{30,}")
_REFUSED = "refused"


def token(settings: Any, repo: str) -> str | None:
    """The token stored for this repository."""
    kept = SecretStore(settings.secrets_dir, SECRETS).get("issues") or {}
    return kept.get("token") if kept.get("repo") == repo else None


def save_token(settings: Any, repo: str, value: str) -> None:
    """Keep a token after asking GitHub what it is: it must see the repository, and a classic
    one may have no other right than ``public_repo``."""
    classic = bool(_CLASSIC.fullmatch(value))
    if not classic and not _FINE.fullmatch(value):
        raise ValueError(
            "This does not look like a GitHub token (github_pat_… for a fine-grained one, "
            "ghp_… for a classic one)."
        )
    try:
        reply = requests.get(
            f"{_API}/repos/{repo}",
            headers=_HEADERS,
            auth=_Bearer(value),
            timeout=_TIMEOUT,
            allow_redirects=False,
        )
    except requests.RequestException:
        raise ValueError("GitHub could not be reached, so the token was not kept.") from None
    if reply.status_code != 200:
        raise ValueError(
            f"GitHub does not accept this token for {repo} (status {reply.status_code}); it was "
            "not kept."
        )
    if classic and reply.headers.get("X-OAuth-Scopes", "").strip() != "public_repo":
        raise ValueError(
            "This classic token may do more than needed (or too little); it was not kept. Give "
            "it only the scope public_repo, on a separate bot account."
        )
    SecretStore(settings.secrets_dir, SECRETS).set(
        "issues", {"token": value, "repo": repo, "since": utc_now().isoformat()}
    )


def remove_token(settings: Any) -> None:
    SecretStore(settings.secrets_dir, SECRETS).set("issues", {})


_HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "vibesynergy"}


class _Bearer(AuthBase):
    """The stored token as the call's own sign-in, so that nothing else on the server is used."""

    def __init__(self, secret: str) -> None:
        self.secret = secret

    def __call__(self, r: requests.PreparedRequest) -> requests.PreparedRequest:
        r.headers["Authorization"] = f"Bearer {self.secret}"
        return r


def quiet(text: str) -> str:
    """The text without live references to others: GitHub mails everyone an ``@name`` names, and
    ``owner/repo#1`` leaves a mark on that repository's issue."""
    # ``&#64;`` and ``&commat;`` are an @ once GitHub renders them, ``&#35;`` and ``&num;`` a #.
    text = re.sub(r"&(?=#|commat;|num;)", "&amp;", text)
    text = re.sub(r"(?<![A-Za-z0-9])@(?=\w)", "@\u200b", text)
    return re.sub(r"(?<=[\w.-])#(?=\d)", "#\u200b", text)


def _refusals(conn: Connection, settings: Any, now: datetime) -> int:
    kept = SecretStore(settings.secrets_dir, SECRETS).get("issues") or {}
    since = max(now - timedelta(hours=24), datetime.fromisoformat(kept["since"]))
    return (
        conn.scalar(
            select(func.count()).where(
                audit_log.c.action.in_((FILED, COMMENTED)),
                audit_log.c.at > since,
                audit_log.c.outcome == _REFUSED,
            )
        )
        or 0
    )


def used_today(conn: Connection, action: str, now: datetime | None = None) -> int:
    since = (now or utc_now()) - timedelta(hours=24)
    return (
        conn.scalar(
            select(func.count()).where(
                audit_log.c.action == action,
                audit_log.c.at > since,
                audit_log.c.outcome != _REFUSED,
            )
        )
        or 0
    )


def file_issue(
    rt: Any, repo: str, client: str, author: str, *, title: str, body: str, bug: bool
) -> dict[str, Any]:
    payload = {
        "title": quiet(title),
        "body": quiet(body),
        "labels": ["bug" if bug else "enhancement"],
    }
    answer = _send(
        rt,
        repo,
        client,
        author,
        FILED,
        ISSUES_A_DAY,
        "new issues",
        f"/repos/{repo}/issues",
        payload,
        lambda reply: f"#{int(reply['number'])}",
    )
    return {
        "status": "filed",
        "number": answer["number"],
        "state": answer.get("state"),
        "url": answer.get("html_url"),
        "next": "Tell the user it is filed and public, and give them the address.",
    }


def post_comment(
    rt: Any, repo: str, client: str, author: str, *, number: int, body: str
) -> dict[str, Any]:
    answer = _send(
        rt,
        repo,
        client,
        author,
        COMMENTED,
        COMMENTS_A_DAY,
        "comments",
        f"/repos/{repo}/issues/{int(number)}/comments",
        {"body": quiet(body)},
        lambda reply: f"#{int(number)}",
    )
    return {
        "status": "posted",
        "number": int(number),
        "url": answer.get("html_url"),
        "next": "Tell the user it is posted and public, and give them the address.",
    }


def _send(
    rt: Any,
    repo: str,
    client: str,
    author: str,
    action: str,
    limit: int,
    what: str,
    path: str,
    payload: dict[str, Any],
    target: Callable[[dict[str, Any]], str],
) -> dict[str, Any]:
    secret = token(rt.settings, repo)
    if not secret:
        raise ValueError("This install has no GitHub token to file with.")
    now = utc_now()
    with rt.engine.begin() as conn:
        if _refusals(conn, rt.settings, now) >= REFUSALS_A_DAY:
            raise ValueError(
                "GitHub refused too many calls today, so nothing was sent. The server's owner "
                "can store a new token; until then make a draft (file=false)."
            )
        # The row first, then the count: two calls at once cannot both take the last place.
        row = conn.execute(
            insert(audit_log)
            .values(
                at=now,
                actor="mcp",
                action=action,
                client_id=client,
                author=author,
                scope="issues.file",
                outcome="sent",
                detail={},
            )
            .returning(audit_log.c.id)
        ).scalar_one()
        if used_today(conn, action, now) > limit:
            raise ValueError(
                f"This install files at most {limit} {what} a day. Nothing was sent; give the "
                "user the text, or try again tomorrow."
            )

    def done(outcome: str, where: str | None = None) -> None:
        with rt.engine.begin() as conn:
            conn.execute(
                update(audit_log).where(audit_log.c.id == row).values(outcome=outcome, target=where)
            )

    try:
        reply = requests.post(
            f"{_API}{path}",
            json=payload,
            headers=_HEADERS,
            auth=_Bearer(secret),
            timeout=_TIMEOUT,
            allow_redirects=False,  # the token goes to this address only
        )
        status = reply.status_code
        answer = dict(reply.json()) if status == 201 else {}
        where = target(answer) if status == 201 else None
    except (requests.RequestException, ValueError, KeyError, TypeError):
        status, answer, where = 0, {}, None
    if status == 201:
        done("ok", where)
        return answer
    if 300 <= status < 500:
        done(_REFUSED)
        raise ValueError(f"GitHub refused it (status {status}); nothing was filed. {_why(status)}")
    done("no answer")
    raise ValueError(
        "GitHub gave no clear answer; it may have arrived. Look with vibesynergy_issue_list, "
        "or for a comment with vibesynergy_issue_get, before you try again."
    )


def _why(status: int) -> str:
    if status < 400:
        return "The repository has moved: the server's owner sets the new name in [bugs] repo."
    if status in (403, 429):
        return (
            "GitHub's limit is reached or the token may not write issues there; do not try again "
            "now."
        )
    if status in (401, 404):
        return "The token has expired or was withdrawn: the server's owner can store a new one."
    return "GitHub does not take this text or this issue takes no comments."
