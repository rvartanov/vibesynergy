"""Texts the server writes for people (the Dashboard's verdict and advice, what needs
attention, trends, injury flags, alerts) in English or Dutch.

The same catalogue as the portal (portal/static/i18n/nl.json and the files in nl/ beside it,
read as one by ``dutch_catalogue``): the English text is the key,
values go in as {name} placeholders. English is the fallback. The portal passes its
language (``lang``); alerts follow the language chosen in the portal's preferences. The MCP
tools stay in English (they are read by a model, which answers in the user's language).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

CATALOGUE = Path(__file__).parent / "portal" / "static" / "i18n" / "nl.json"
ADDITIONS = CATALOGUE.with_suffix("")  # one file per change, see its README.md
LANGUAGES = ("en", "nl")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def dutch_catalogue() -> dict[str, str]:
    """Every Dutch text: nl.json and the files in nl/, which open pull requests add side by
    side without a conflict."""
    texts = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    for path in sorted(ADDITIONS.glob("*.json")):
        texts.update(json.loads(path.read_text(encoding="utf-8")))
    return texts


@cache
def _dutch() -> dict[str, str]:
    try:
        return dutch_catalogue()
    except (OSError, ValueError):
        return {}


class Text(str):
    """A translated sentence that remembers where it came from (the English text and its
    values), so a notice stored in one language can be written again in another when it is
    shown (``message`` stores it, ``render`` writes it again). ``lower`` keeps that link."""

    key: str
    values: dict[str, Any]
    lowered: bool

    def __new__(cls, value: str, key: str = "", values: dict[str, Any] | None = None):
        self = super().__new__(cls, value)
        self.key = key
        self.values = dict(values or {})
        self.lowered = False
        return self

    def lower(self) -> Text:
        out = Text(str.lower(self), self.key, self.values)
        out.lowered = True
        return out

    def message(self) -> dict[str, Any]:
        """The sentence as plain data (JSON-safe): its English text and values."""
        values = {
            name: value.message() if isinstance(value, Text) else _plain(value)
            for name, value in self.values.items()
        }
        return {"key": self.key, "values": values, "lower": self.lowered}


def _plain(value: Any) -> Any:
    return value if isinstance(value, (int, float, bool)) or value is None else str(value)


def render(message: dict[str, Any], tr: Translator) -> str:
    """A stored ``Text.message()`` in the language of ``tr``."""
    values = {
        name: render(value, tr) if isinstance(value, dict) and "key" in value else value
        for name, value in (message.get("values") or {}).items()
    }
    out = tr(str(message["key"]), **values)
    return out.lower() if message.get("lower") else out


class Translator:
    def __init__(self, lang: str = "en") -> None:
        self.lang = lang if lang in LANGUAGES else "en"

    def __call__(self, text: str, **values: Any) -> Text:
        template = _dutch().get(text, text) if self.lang == "nl" else text
        shown = _PLACEHOLDER.sub(
            lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template
        )
        return Text(shown, text, values)


ENGLISH = Translator("en")


class Refusal(ValueError):
    """What a person filled in and the app does not take, with a sentence to read: the English
    ``text`` is the catalogue key and ``values`` fill its {name} placeholders (a value that is
    itself a ``Text``, such as a field's name, is translated too). The portal writes it in the
    language of the request; chat and MCP read the English. ``at`` names the form field it is
    about. ``shown`` gives the values as the reader fills them in, such as limits in pounds; the
    English for chat and MCP keeps the stored unit, which is what a tool takes. A refusal
    without placeholders can stay a plain ``ValueError``: the portal's pages
    translate it (``js/api.js``)."""

    def __init__(
        self,
        text: str,
        *,
        at: str | None = None,
        shown: Callable[[], dict[str, Any]] | None = None,
        **values: Any,
    ) -> None:
        super().__init__(str(ENGLISH(text, **values)))
        self.text = text
        self.values = values
        self.at = at
        self.shown = shown

    def say(self, tr: Translator) -> str:
        values = {**self.values, **(self.shown() if self.shown else {})}
        shown = {
            name: tr(value.key, **value.values) if isinstance(value, Text) else value
            for name, value in values.items()
        }
        return str(tr(self.text, **shown))


def translator(lang: str | None) -> Translator:
    return Translator(lang or "en")


def negotiate_language(accept_language: str | None) -> str:
    """Pick ``en`` or ``nl`` from an ``Accept-Language`` header; English when absent or unknown."""
    if not accept_language:
        return "en"
    ranked: list[tuple[str, float]] = []
    for part in accept_language.split(","):
        piece = part.strip()
        if not piece:
            continue
        lang_piece, *params = [p.strip() for p in piece.split(";")]
        quality = 1.0
        q_seen = False
        for param in params:
            if not param.lower().startswith("q="):
                continue
            q_seen = True
            try:
                quality = float(param[2:].strip())
            except ValueError:
                quality = -1.0
                break
            if not math.isfinite(quality):
                quality = -1.0
                break
            if quality < 0 or quality > 1:
                quality = -1.0
                break
        if q_seen and quality <= 0:
            continue
        if quality < 0:
            continue
        code = lang_piece.lower().split("-", 1)[0]
        if code in LANGUAGES:
            ranked.append((code, quality))
    if not ranked:
        return "en"
    ranked.sort(key=lambda item: item[1], reverse=True)
    return ranked[0][0]


COOKIE = "vibesynergy-language"


def request_language(request: Any) -> str:
    """Cookie from Settings → System first, then ``Accept-Language``, then English."""
    cookie = ""
    accept = None
    if request is not None:
        cookies = getattr(request, "cookies", None)
        if cookies is not None:
            cookie = cookies.get(COOKIE) or ""
        headers = getattr(request, "headers", None)
        if headers is not None:
            accept = headers.get("accept-language")
    if cookie in LANGUAGES:
        return cookie
    return negotiate_language(accept)


def for_settings(settings: Any) -> Translator:
    """The language chosen in the portal (Settings → System), for alerts; English when
    it follows the browser, which the server can't know."""
    from vibesynergy.portal import prefs

    return translator(prefs.load(settings.data_dir).get("language"))
