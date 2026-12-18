"""The language of a knowledge-base article (#273).

One article, one row: the body holds the source text (Dutch, ``nl``) and may end with
language sections, each started by a line ``<!-- lang: en -->``. The section runs to the
next marker or the end. Structured values (the ```toml block of a method, the rules, the
sources) are language neutral or carry their own ``nl``/``en`` keys; only prose is
sectioned. The shipped seeds keep the English text in its own file (``file_en`` in
``docs/kb/seeds.toml``) and the seed loader appends it as a section, so a translator never
edits the Dutch file.

Reading rule (the fallback rule):

1. the athlete's language, when the article has a section for it;
2. else Dutch, the source text of every article, with ``fallback`` set so the reader can
   show "only in Dutch";
3. else the first text there is.

A custom article or a note is one text as written, in the language of its author; it has
no sections and is shown as it is.
"""

from __future__ import annotations

import re
from typing import Any

LANGUAGES = ("nl", "en")
SOURCE = "nl"
_MARKER = re.compile(r"^[ \t]*<!--\s*lang:\s*([a-z]{2})\s*-->[ \t]*$", re.MULTILINE)
_TOML = re.compile(r"^```toml[ \t]*\n.*?^```[ \t]*$", re.DOTALL | re.MULTILINE)
_H1 = re.compile(r"^#[ \t]+(.+?)[ \t]*$", re.MULTILINE)


def marker(lang: str) -> str:
    return f"<!-- lang: {lang} -->"


def split(body: str | None) -> dict[str, str]:
    """The text per language: ``nl`` is what comes before the first marker (the source
    text), every other key is the section after its marker. A repeated marker is joined."""
    text = body or ""
    found = list(_MARKER.finditer(text))
    out = {SOURCE: (text[: found[0].start()] if found else text).strip()}
    for index, hit in enumerate(found):
        end = found[index + 1].start() if index + 1 < len(found) else len(text)
        lang = hit.group(1)
        section = text[hit.end() : end].strip()
        out[lang] = (out[lang] + "\n\n" + section).strip() if lang in out else section
    return out


def languages(body: str | None) -> list[str]:
    """The languages an article has text in, source first."""
    parts = split(body)
    return [lang for lang in LANGUAGES if parts.get(lang)] + [
        lang for lang in parts if lang not in LANGUAGES and parts[lang]
    ]


def join(source: str, sections: dict[str, str]) -> str:
    """The body for the source text and its language sections (the seed loader's way)."""
    out = [source.strip()]
    for lang, text in sections.items():
        if text.strip():
            out.append(f"{marker(lang)}\n\n{text.strip()}")
    return "\n\n".join(out)


def pick(body: str | None, language: str | None) -> tuple[str, str, bool]:
    """``(text, language_used, fallback)`` for one reader, by the reading rule above."""
    parts = split(body)
    want = language if language in LANGUAGES else SOURCE
    if parts.get(want):
        return parts[want], want, False
    if parts.get(SOURCE):
        return parts[SOURCE], SOURCE, True
    for lang, text in parts.items():
        if text:
            return text, lang, True
    return "", want, True


def title(body: str | None, language: str | None, default: str) -> str:
    """The article's title for a reader: the first ``# `` heading of the text in the
    language, else ``default`` (the stored title, which is the source language's)."""
    text, used, _fallback = pick(body, language)
    if used == SOURCE:
        return default
    found = _H1.search(text)
    return found.group(1).strip() if found else default


def view(body: str | None, language: str | None, default_title: str) -> dict[str, Any]:
    """What a reader gets: the text and title in the language (with the source text's
    ```toml blocks after a translated text), which language that is, which languages exist,
    and ``fallback`` (the reader's language is missing)."""
    text, used, fallback = pick(body, language)
    if used != SOURCE:
        # The structured block lives in the source text only and is language neutral: a
        # reader in another language still gets it (a method's definition, the form zones).
        blocks = [b for b in _TOML.findall(split(body)[SOURCE]) if b not in text]
        text = "\n\n".join([text, *blocks])
    return {
        "body_md": text,
        "title": title(body, language, default_title),
        "language": used,
        "languages": languages(body),
        "fallback": fallback,
    }


NAMES = {"nl": "Nederlands", "en": "English"}


def chosen_language(settings: Any) -> str | None:
    """``nl`` or ``en`` when the athlete chose a language in the portal, ``None`` for
    ``auto`` (the browser decides, which the server cannot see)."""
    from vibesynergy.portal import prefs

    chosen = prefs.load(settings.data_dir).get("language")
    return chosen if chosen in LANGUAGES else None


def pick_language(*choices: Any) -> str:
    """The one order of languages (#686 U04, #273): the first of ``choices`` that is ``nl``
    or ``en``, else the fallback of a background task (Dutch, the source language). Callers
    list their choices most specific first: an explicit coach language, then the portal
    language (``resolve_language``)."""
    return next((c for c in choices if c in LANGUAGES), SOURCE)


def resolve_language(settings: Any, explicit: Any = None) -> str:
    """``explicit`` (a coach, publication or request language), else the language chosen in
    the portal (Settings → System), else the fallback for a background task: ``nl`` or ``en``."""
    return pick_language(explicit, chosen_language(settings))


def athlete_language(settings: Any) -> str:
    """The language the athlete chose in the portal (Settings → System), for a reader with
    no request (the MCP tools, the AI coach): ``nl`` or ``en``; Dutch for ``auto``."""
    return resolve_language(settings)


def for_request(request: Any, settings: Any) -> str:
    """The language of a portal request, in the order the portal itself uses: the language
    cookie, then the language saved in Settings → System, then the browser's."""
    from vibesynergy import i18n

    cookies = getattr(request, "cookies", None)
    cookie = cookies.get(i18n.COOKIE) if cookies is not None else None
    if cookie in LANGUAGES:
        return cookie
    return chosen_language(settings) or i18n.request_language(request)
