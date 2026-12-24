"""A group training added to the plan is named in the athlete's language (#273)."""

from __future__ import annotations

from vibesynergy.query import group_training, session_purpose


def test_both_titles_mark_a_training_you_give() -> None:
    for title in ("Coaching: Run group 58'", "Training geven Run group 58'"):
        assert session_purpose.derive("run", title) == "coached_by_me"
    english, dutch = (group_training._adopt_reason(x) for x in ("en", "nl"))
    assert english == "Group training from RunSynergy taken over"
    assert dutch == "Groepstraining uit RunSynergy overgenomen"
