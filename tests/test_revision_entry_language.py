"""The revision's entry and reason lines follow the athlete's language (#273)."""

from __future__ import annotations

from vibesynergy import i18n


def test_the_reason_lines_have_a_dutch_text() -> None:
    dutch = i18n.translator("nl")
    for key, values in (
        ("Plan revision {n} undone", {"n": 3}),
        ("{n} session(s) dropped: the limits leave none of their exercises", {"n": 2}),
        ("approved by the athlete, proposal {id}", {"id": 7}),
        ("approved by the athlete, {ref}", {"ref": "reply:3"}),
    ):
        assert dutch(key, **values) != i18n.translator("en")(key, **values)
    # The season builder reads an approval in either language as agreed.
    from vibesynergy.query import plan_builder

    for language in ("nl", "en"):
        said = i18n.translator(language)("approved by the athlete, proposal {id}", id=1)
        assert plan_builder._AGREED.search(said)
