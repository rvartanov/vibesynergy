"""The plan builder's session names and descriptions follow the athlete's language (#273)."""

from __future__ import annotations

import re
from datetime import date

from tests_helpers import fixed_moments_as_events

from vibesynergy.portal import prefs
from vibesynergy.query import plan_builder, session_purpose

TODAY = date(2026, 11, 9)
DUTCH = re.compile(
    r"Training geven|Vast moment|vast moment|belasting|Duurloop|Duurrit|Optioneel|Inlopen|Uitlopen"
    r"|Ademen|Rustig ·"
)


def _sessions(runtime, language: str) -> list[dict]:
    moments = [
        {"day": 1, "kind": "coaching", "name": "Run club", "minutes": 75, "load": "easy"},
        {"day": 3, "kind": "pilates", "name": "Studio", "minutes": 60, "load": "easy"},
    ]
    prefs.save(
        runtime.settings.data_dir,
        {
            "language": language,
            "plan_builder": {
                "goal": {"new": {"name": "Test 70.3", "date": "2027-03-07", "priority": "A"}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "fixed": moments,
            },
        },
    )
    fixed_moments_as_events(runtime, TODAY)
    found = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    return [s for w in found["weeks"] for s in w["sessions"]]


def test_english_sessions_have_no_dutch(runtime) -> None:
    sessions = _sessions(runtime, "en")
    seen = [f"{s['name']}\n{s.get('description') or ''}" for s in sessions]
    assert seen
    assert not [t for t in seen if DUTCH.search(t)]
    coached = [s for s in sessions if s["name"] == "Coaching: Run club"]
    assert coached
    assert session_purpose.derive("run", coached[0]["name"]) == session_purpose.COACHED


def test_dutch_sessions_stay_dutch(runtime) -> None:
    sessions = _sessions(runtime, "nl")
    assert any(s["name"] == "Training geven Run club" for s in sessions)
