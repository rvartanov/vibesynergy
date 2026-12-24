"""Hold a pull request until every finding of a review bot has an answer.

A review thread that a bot started counts as open until someone resolves it or a collaborator
of the repository answers in it (what fixed it, or why it is no defect). The result is one
check run, ``review-findings``, on the head commit. It is updated in place, so an answer turns
the same check green and no old failure stays behind.

Standard library and the ``gh`` command only. Reads ``GITHUB_REPOSITORY`` and the arguments.
Exit code 0 when the check run was written; when the token may not write it (a pull request
from a fork), 1 with open findings; 2 when the check could not run or its outcome could not be
written. Threads that cannot be read turn the check run red, so an old green one does not stay.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from typing import Any

NAME = "review-findings"
TRIES = 3
#: What GitHub says to a token without the right to write, as on a pull request from a fork.
READ_ONLY = "Resource not accessible"
#: Who can answer a finding: a comment by anyone else leaves it open.
TRUSTED = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isResolved
          path
          first: comments(first: 1) { nodes { url author { __typename } } }
          last: comments(last: 20) { nodes { authorAssociation author { __typename } } }
        }
      }
    }
  }
}
"""


def gh(*args: str, body: dict[str, Any] | None = None) -> Any:
    """One call to GitHub, tried again when it fails for another reason than a missing right."""
    problem = ""
    for attempt in range(TRIES):
        time.sleep(5 * attempt)
        done = subprocess.run(
            ["gh", "api", *args, *(["--input", "-"] if body is not None else [])],
            input=json.dumps(body) if body is not None else None,
            capture_output=True,
            text=True,
            check=False,
        )
        if not done.returncode:
            return json.loads(done.stdout)
        problem = done.stderr.strip() or "gh api failed"
        if READ_ONLY in problem:
            break
    raise RuntimeError(problem)


def is_bot(comment: dict[str, Any]) -> bool:
    return (comment.get("author") or {}).get("__typename") == "Bot"


def is_open(thread: dict[str, Any]) -> bool:
    """A bot started it, nobody resolved it and no collaborator answered in it."""
    first = thread["first"]["nodes"]
    if thread["isResolved"] or not first or not is_bot(first[0]):
        return False
    return not any(
        not is_bot(c) and c.get("authorAssociation") in TRUSTED for c in thread["last"]["nodes"]
    )


def threads(repo: str, number: int) -> list[dict[str, Any]]:
    owner, name = repo.split("/", 1)
    found: list[dict[str, Any]] = []
    after: str | None = None
    while True:
        variables = {"owner": owner, "name": name, "number": number, "after": after}
        reply = gh("graphql", body={"query": QUERY, "variables": variables})
        page = reply["data"]["repository"]["pullRequest"]["reviewThreads"]
        found += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return found
        after = page["pageInfo"]["endCursor"]


def result(found: list[dict[str, Any]]) -> dict[str, Any]:
    """The check run's outcome for these threads."""
    waiting = [t for t in found if is_open(t)]
    if not waiting:
        title, text = "No open findings", "Every finding of a review bot has an answer."
    else:
        title = f"{len(waiting)} open finding{'s' if len(waiting) > 1 else ''}"
        lines = [f"- `{t['path']}`: {t['first']['nodes'][0]['url']}" for t in waiting]
        text = "\n".join(
            [
                "Answer each finding in its thread before merging: name the commit that fixes "
                "it, or say why it is no defect.",
                "",
                *lines,
            ]
        )
    return {
        "status": "completed",
        "conclusion": "failure" if waiting else "success",
        "output": {"title": title, "summary": text},
    }


def write(repo: str, sha: str, outcome: dict[str, Any]) -> None:
    """The one check run of this name on the commit: updated, or made the first time."""
    known = gh(f"repos/{repo}/commits/{sha}/check-runs?check_name={NAME}")["check_runs"]
    if known:
        gh("-X", "PATCH", f"repos/{repo}/check-runs/{known[0]['id']}", body=outcome)
    else:
        body = {"name": NAME, "head_sha": sha, **outcome}
        gh("-X", "POST", f"repos/{repo}/check-runs", body=body)


def unreadable() -> dict[str, Any]:
    text = "The review threads could not be read. Run the job `look` again."
    output = {"title": "Not checked", "summary": text}
    return {"status": "completed", "conclusion": "failure", "output": output}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--number", type=int, required=True)
    parser.add_argument("--sha", required=True, help="the head commit of the pull request")
    args = parser.parse_args()
    repo = os.environ["GITHUB_REPOSITORY"]
    code = 0
    try:
        outcome = result(threads(repo, args.number))
    except (RuntimeError, KeyError, TypeError, ValueError) as exc:
        print(f"::error::The review threads could not be read: {exc}")
        outcome, code = unreadable(), 2
    print(f"{outcome['output']['title']}\n{outcome['output']['summary']}")
    try:
        write(repo, args.sha, outcome)
    except (RuntimeError, KeyError, TypeError, ValueError) as exc:
        if READ_ONLY not in str(exc):
            print(f"::error::The check run could not be written: {exc}")
            return 2
        print("::warning::This token may not write the check run; this job says it instead.")
        return code or (1 if outcome["conclusion"] == "failure" else 0)
    return code


if __name__ == "__main__":
    sys.exit(main())
