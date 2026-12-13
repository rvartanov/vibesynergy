"""The user docs stay in step with the code: claims a test can check cheaply.

- Every ``vibesynergy <command> [subcommand]`` the docs name exists in the Typer app, and a
  source whose login the code refuses outright (it is connected in the portal) is not
  advertised as ``vibesynergy auth <source>``.
- The tool count in docs/MCP.md, docs/FEATURES.md and README.md is the number of registered
  tools.
- Portal menu paths written as "A → B → C" name a menu home and its tabs (nav.js), a Settings
  tab (settings_tabs.js) and, deeper down, a label the portal really shows (i18n keys).
- Relative links and their #anchors resolve.

What it does not check: prose (what a feature does), option flags, config keys, per-tool
parameters. Those still need a reader; see CONTRIBUTING.md.
"""

from __future__ import annotations

import ast
import inspect
import json
import re
import textwrap
from functools import cache
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest
import typer

from vibesynergy.cli.main import app

ROOT = Path(__file__).resolve().parents[1]
PORTAL = ROOT / "src" / "vibesynergy" / "portal" / "static"

# The docs a user or an AI assistant follows. CHANGELOG.md is history: it keeps old names.
USER_DOCS = [
    ROOT / "README.md",
    ROOT / "INSTALL.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "deploy" / "README.md",
    # The knowledge-base seeds in docs/kb are article texts for the AI coach (#331), not
    # user docs; their arrows are steps, not menu paths. The folder's README is a doc.
    *sorted(
        p
        for p in (ROOT / "docs").rglob("*.md")
        if p.parent != ROOT / "docs" / "kb" or p.name == "README.md"
    ),
]
LINK_DOCS = [*USER_DOCS, ROOT / "CHANGELOG.md", ROOT / "THIRD_PARTY.md"]


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT))


def _without_fences(text: str) -> str:
    return re.sub(r"^ *(```|~~~).*?^ *\1[^\n]*$", "", text, flags=re.S | re.M)


# --- (a) CLI commands ----------------------------------------------------------------------

# Named on purpose as gone or refused, in the sentence that says so.
CLI_NAMED_AS_GONE = {
    ("docs/MCP.md", "plan source"),  # "`vibesynergy plan source` is gone"
    ("docs/SOURCES.md", "auth caldav"),  # "only says where to go and exits non-zero"
}
# `vibesynergy` as a command: not a path (`/vibesynergy`, `src/vibesynergy`), a unit name
# (`vibesynergy.service`) or a container name followed by the command (`exec vibesynergy
# vibesynergy status`: the second one is the command).
COMMAND = re.compile(r"(?<![\w/.~-])vibesynergy\b(?!\.)")
WORD = re.compile(r"[ \t]+([a-z][\w-]*)")


def _code_parts(text: str) -> list[str]:
    """Fenced blocks and inline code spans: where a command is written to be typed."""
    fenced = re.findall(r"^ *(?:```|~~~)[^\n]*\n(.*?)^ *(?:```|~~~)", text, flags=re.S | re.M)
    inline = re.findall(r"`([^`\n]+)`", _without_fences(text))
    return fenced + inline


def _commands_named(text: str) -> list[list[str]]:
    found = []
    for part in _code_parts(text):
        for line in part.splitlines():
            for m in COMMAND.finditer(line):
                words = []
                rest = line[m.end() :]
                while (w := WORD.match(rest)) and len(words) < 3:
                    words.append(w.group(1))
                    rest = rest[w.end() :]
                if words and words[0] != "vibesynergy":
                    found.append(words)
    return found


def _is_group(command: object) -> bool:
    # Typer may bring its own copy of click, so no isinstance(click.Group).
    return isinstance(getattr(command, "commands", None), dict)


@cache
def _cli() -> Any:
    command = typer.main.get_command(app)
    assert _is_group(command)
    return command


def _resolve(words: list[str]) -> tuple[str, str | None]:
    """The command path the words name, and an error if they name none."""
    group = _cli()
    path: list[str] = []
    for word in words:
        if not _is_group(group):
            break  # the rest are arguments
        sub = group.commands.get(word)
        if sub is None:
            if path and (group.invoke_without_command or not group.no_args_is_help):
                break  # `vibesynergy mcp` runs on its own; the next word is an argument
            return " ".join([*path, word]), "no such command"
        path.append(word)
        group = sub
    return " ".join(path), None


def _refused_logins() -> set[str]:
    """Sources whose authenticate() only raises: they are connected in the portal."""
    refused = set()
    for ep in entry_points(group="vibesynergy.sources"):
        method = getattr(ep.load(), "authenticate", None)
        if method is None:
            continue
        tree = ast.parse(textwrap.dedent(inspect.getsource(method)))
        body = tree.body[0].body  # type: ignore[attr-defined]
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]  # the docstring
        if len(body) == 1 and isinstance(body[0], ast.Raise):
            refused.add(ep.name)
    return refused


def test_refused_logins_are_found() -> None:
    # The guard below is only as good as this list; these are portal-only today.
    assert {"garmin", "strava", "caldav", "intervals_icu", "runsynergy"} <= _refused_logins()
    assert "withings" not in _refused_logins()


@pytest.mark.parametrize("doc", USER_DOCS, ids=_rel)
def test_cli_commands_in_the_docs_exist(doc: Path) -> None:
    refused = _refused_logins()
    wrong = []
    for words in _commands_named(doc.read_text()):
        path, error = _resolve(words)
        if (_rel(doc), " ".join(words[:2])) in CLI_NAMED_AS_GONE:
            continue
        if error:
            wrong.append(f"vibesynergy {path}: {error}")
        elif path == "auth" and len(words) > 1 and words[1] in refused:
            wrong.append(f"vibesynergy auth {words[1]}: refused, connect it in the portal")
    assert not wrong, f"{_rel(doc)}: {sorted(set(wrong))}"


def test_the_command_finder_finds_commands() -> None:
    text = (
        "```bash\nuv run vibesynergy db upgrade\n"
        "docker exec -it vibesynergy vibesynergy status\n```\n"
        "Run `vibesynergy plan audit --full`; see `src/vibesynergy/cli`, `vibesynergy.service`."
    )
    assert _commands_named(text) == [["db", "upgrade"], ["status"], ["plan", "audit"]]
    assert _resolve(["plan", "nonsense"]) == ("plan nonsense", "no such command")
    assert _resolve(["sync", "demo"]) == ("sync", None)


# --- (b) the tool count --------------------------------------------------------------------

COUNT = re.compile(r"(?<![~\w])(\d{2,3}) tools\b")


def test_the_stated_tool_count_is_the_registry(runtime) -> None:
    from vibesynergy.mcp.server import build_server

    registered = len(build_server(runtime).vibesynergy_tool_scopes)  # type: ignore[attr-defined]
    for doc in (ROOT / "docs" / "MCP.md", ROOT / "docs" / "FEATURES.md", ROOT / "README.md"):
        counts = {int(n) for n in COUNT.findall(doc.read_text())}
        assert counts == {registered}, f"{_rel(doc)}: {sorted(counts)} tools, not {registered}"


# --- (c) portal menu paths -----------------------------------------------------------------

ARROW = " → "
# Arrows that are not a path through VibeSynergy's menu: another app's menu, a mapping, a
# flow. Matched against "<words before> → <words after>".
NOT_MENU_PATHS = [
    r"My Account → Download or delete your account",  # Strava's own settings
    r"Account → Data Management",  # Garmin's own account page
    r"QGIS → XYZ Tiles",
    r"Security → Report a vulnerability",  # GitHub
    r"Windows → container|Otherwise → uv",  # INSTALL.md's decision list
    r"discover → define → develop",
    r"Save → preview → Doorvoeren",
    r"Vitality → VibeSynergy",
    r"Strava → Garmin",
    r"connector → the VibeSynergy tools",
    r"SendUserMessage → the entry",
    r"own propose → approve → Garmin",
    r"text → workout JSON → intervals|workout JSON → intervals",
    r"strava\.com → Settings → My Account",
]


def _plain(text: str) -> str:
    """Prose only, on one line: no code, no emphasis, links as their text."""
    text = _without_fences(text)
    text = re.sub(r"`[^`]{0,200}`", "\x00", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_\"“”]", "", text)
    return re.sub(r"\s+", " ", text)


def _labels_of(js: str) -> list[str]:
    return re.findall(r'N\("([^"]+)"\)', js)


@cache
def _menu() -> tuple[dict[str, set[str]], set[str]]:
    """Top-level entries with the labels one level down, and every label the portal shows."""
    nav = (PORTAL / "js" / "nav.js").read_text()
    top: dict[str, set[str]] = {}
    homes = nav[nav.index("export const HOMES") : nav.index("const GROUPS")]
    for block in re.split(r"\n  \{\n|\n\];\n|\nexport const KNOWLEDGE", homes):
        labels = _labels_of(block)
        if labels:
            # A home's label, then its tabs and their sub-pages.
            top.setdefault(labels[0], set()).update(labels[1:])
    tabs = (PORTAL / "js" / "settings_tabs.js").read_text()
    themes = tabs[tabs.index("export const THEMES") : tabs.index("export function")]
    top["Settings"] = set(_labels_of(themes))
    top["Search"] = set()  # pages: anything they show may follow
    top["Waiting for you"] = set()

    keys = json.loads((PORTAL / "i18n" / "nl.json").read_text())
    shown = set()
    for key in keys:
        key = re.sub(r"\s*\(\{\w+\}\)$|[…:]$", "", key).strip()
        if key and "{" not in key and len(key) <= 60:
            shown.add(key)
    fmt = (PORTAL / "js" / "format.js").read_text()
    names = fmt[fmt.index("export function sourceName") :].split("\n", 2)[1]
    shown.update(re.findall(r'\w+: "([^"]+)"', names))  # Garmin, Strava, …
    return top, shown


def _longest_prefix(text: str, labels: set[str]) -> str | None:
    for label in sorted(labels, key=len, reverse=True):
        if text.startswith(label) and not text[len(label) : len(label) + 1].isalnum():
            return label
    return None


def _chain_after(plain: str, at: int) -> set[int]:
    """The arrows that continue the path whose arrow is at `at`."""
    chain = set()
    while 0 <= (k := plain.find(ARROW, at + 1)) - at < 60 and not re.search(
        r"[.;|]", plain[at + len(ARROW) : k]
    ):
        chain.add(k)
        at = k
    return chain


def _menu_path_errors(text: str) -> list[str]:
    top, shown = _menu()
    plain = _plain(text)
    errors = []
    consumed: set[int] = set()
    start = 0
    while (i := plain.find(ARROW, start)) >= 0:
        start = i + 1
        if i in consumed:
            continue
        before = plain[:i]
        window = f"{' '.join(before.split()[-4:])}{ARROW}{' '.join(plain[i + 3 :].split()[:8])}"
        if any(re.search(p, window) for p in NOT_MENU_PATHS):
            consumed |= _chain_after(plain, i)  # the rest of that chain is not one either
            continue
        if not before[-1:].isalpha():
            continue  # code, a number or a symbol on the left: a mapping, not a menu
        # A menu name is capitalised: "plan → phases" or "basis → opbouw" is a flow.
        clause = re.split(r"[.;:(|!?\x00]", before)[-1].split()[-3:]
        if not any(w[:1].isupper() for w in clause):
            continue
        home = next(
            (
                h
                for h in sorted(top, key=len, reverse=True)
                if before.endswith(h) and not before[-len(h) - 1 : -len(h)].isalnum()
            ),
            None,
        )
        if home is None:
            errors.append(f"not a menu: {window!r}")
            continue
        # Search and Waiting for you are pages, not menus: what follows is a section on them.
        options = top[home] or shown
        path, at = [home], i
        while True:
            rest = plain[at + len(ARROW) :]
            label = _longest_prefix(rest, options)
            if label is None:
                errors.append(f"no {rest[:30]!r} under {' → '.join(path)}")
                consumed |= _chain_after(plain, at)
                break
            path.append(label)
            at += len(ARROW) + len(label)
            if not plain.startswith(ARROW, at):
                break
            consumed.add(at)
            options = shown
    return errors


@pytest.mark.parametrize("doc", USER_DOCS, ids=_rel)
def test_menu_paths_in_the_docs_exist(doc: Path) -> None:
    errors = _menu_path_errors(doc.read_text())
    assert not errors, f"{_rel(doc)}: {errors}"


def test_the_menu_check_catches_old_paths() -> None:
    assert _menu_path_errors("Open Settings → Sources → Garmin history and Coach → Log.") == []
    assert _menu_path_errors("Switch it on in **Settings → AI coach → Tasks**.") == []
    assert _menu_path_errors("Open Knowledge base → Rules.") == []
    assert len(_menu_path_errors("Open Coach → Working method → Knowledge.")) == 1
    assert len(_menu_path_errors("Open Coach → Settings.")) == 1
    assert len(_menu_path_errors("Open Planning → Next week.")) == 1
    assert len(_menu_path_errors("Under Settings → Calendar.")) == 1


# --- (d) relative links and anchors --------------------------------------------------------

LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _anchor(heading: str) -> str:
    """GitHub's anchor for a heading."""
    heading = re.sub(r"`|\*\*|\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", heading).replace(" ", "-")


@cache
def _anchors(path: Path) -> set[str]:
    found: set[str] = set()
    seen: dict[str, int] = {}
    for line in _without_fences(path.read_text()).splitlines():
        if m := re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line):
            slug = _anchor(m.group(1))
            n = seen.get(slug, 0)
            seen[slug] = n + 1
            found.add(slug if n == 0 else f"{slug}-{n}")
    found.update(re.findall(r'<a\s+(?:name|id)="([^"]+)"', path.read_text()))
    return found


@pytest.mark.parametrize("doc", LINK_DOCS, ids=_rel)
def test_relative_links_and_anchors_resolve(doc: Path) -> None:
    broken = []
    for target in LINK.findall(_without_fences(doc.read_text())):
        if re.match(r"[a-z][\w+.-]*:", target):
            continue  # https:, mailto:
        file, _, anchor = target.partition("#")
        dest = (doc.parent / file).resolve() if file else doc
        if not dest.exists() or (anchor and dest.suffix == ".md" and anchor not in _anchors(dest)):
            broken.append(target)
    assert not broken, f"{_rel(doc)}: {broken}"


def test_anchors_are_githubs() -> None:
    assert _anchor("iCal / CalDAV calendars (`caldav`, opt-in, read-only)") == (
        "ical--caldav-calendars-caldav-opt-in-read-only"
    )
    assert _anchor("Withings (`withings`)") == "withings-withings"
    assert "versions-and-changelog" in _anchors(ROOT / "CONTRIBUTING.md")


# --- (e) neutral, durable docs --------------------------------------------------------------

# The docs say what VibeSynergy does for any user, in the present tense: no dated observations
# ("On 31-10-2026 the profile was private"), no work notes ("to verify on the first real
# import", "revisit if"). Dates in code (commands, JSON examples) are examples and are fine.
# History belongs in CHANGELOG.md, which is not a user doc.
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
NOT_NEUTRAL = re.compile(
    r"\b\d{1,2}-\d{1,2}-20\d{2}\b"  # 31-10-2026
    rf"|\b\d{{1,2}} {MONTH} 20\d{{2}}\b"  # 1 Nov 2026
    r"|\b20\d{2}-\d{2}-\d{2}\b"  # 2026-09-25 in prose
    r"|\bto (?:be )?verif(?:y|ied)\b|\brevisit\b|\bfirst real (?:sync|import|run)\b"
    r"|\bchecked against real\b",
    re.I,
)
# Files whose subject is a date (none yet). Add a file here only with a reason.
NEUTRAL_ALLOWED: set[str] = set()


def _not_neutral(text: str) -> list[str]:
    prose = re.sub(r"`[^`\n]+`", "", _without_fences(text))
    prose = re.sub(r"<!--.*?-->", "", prose, flags=re.S)
    return [m.group(0) for m in NOT_NEUTRAL.finditer(prose)]


@pytest.mark.parametrize("doc", USER_DOCS, ids=_rel)
def test_docs_are_neutral_and_durable(doc: Path) -> None:
    if _rel(doc) in NEUTRAL_ALLOWED:
        return
    found = _not_neutral(doc.read_text())
    assert not found, f"{_rel(doc)}: dated observation or work note in the docs: {found}"


def test_the_neutral_check_catches_dates_and_work_notes() -> None:
    assert _not_neutral("On 31-10-2026 the profile was private.")
    assert _not_neutral("Decided on 1 Nov 2026.")
    assert _not_neutral("The design of 2026-09-25.")
    assert _not_neutral("To verify on the first real import.")
    assert _not_neutral("Revisit if one is added.")
    assert not _not_neutral("`vibesynergy backfill garmin --start 2020-01-01`")
    assert not _not_neutral('```json\n{"day": "2026-09-24"}\n```\n')
    assert not _not_neutral("The server verifies the token.")
