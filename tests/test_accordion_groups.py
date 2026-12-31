"""One open collapsible at a time, everywhere in the portal (#334).

Every `<details>` in the portal's JavaScript either belongs to a named group
(`<details name="…">`, closed by accordion.js, which app.js binds on the whole page) or is on
the list below: a collapsible that is alone in its place, or a deliberate exception with its
reason. A new `<details>` without a name fails here until it is grouped or listed.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "src" / "vibesynergy" / "portal" / "static" / "js"

# File -> how many unnamed `<details>` it holds. Each is alone in its place (one disclosure
# on a card or form) unless a reason says otherwise.
UNGROUPED = {
    # Alone on its card or form.
    "about_version.js": 2,  # the About card; the update log inside it
    "annotation_preview.js": 1,
    "archive_import.js": 1,
    "change_entry.js": 1,  # one comment form per change card
    "chat_chart.js": 1,  # the values of one chart as a table
    "chat_function.js": 1,  # the saved concepts of a form, alone under it
    "coach_runner_settings.js": 3,  # "Always added" rules, "shared start rewritten", the key limit
    "coach_settings.js": 1,  # provenance inside one open note
    "daily_review.js": 1,  # one coach note per card
    "form_block.js": 1,
    "pages/focus.js": 1,  # the week, activities and month together, one row on a phone
    "pages/activities.js": 1,  # "Period and order" on a phone (#463)
    "pages/workouts.js": 1,  # "What a step can have" inside one open workout (#443)
    "pages/coach.js": 2,  # coach note per message; the archive of earlier messages
    "pages/dashboard.js": 2,  # "Other measurements"; the parts of one multisport activity
    "pages/metrics.js": 1,
    "pages/recovery.js": 1,  # "The day in numbers" for today, loaded when opened (#463)
    "pages/sql.js": 1,
    "pages/zones.js": 3,  # counting choice in a form, power curve, history inside a sport
    "plan_builder.js": 1,  # the method card under the method choice
    "plan_preview.js": 1,  # Details of the first plan's preview
    "quicklog.js": 1,
    "race_predictions.js": 1,
    "release_news.js": 1,  # the list of changes on its card
    "season_chart.js": 2,  # the weeks as a table; in a preview, the open week as it is now
    "settings_access.js": 3,  # the token form; "Other apps and tokens"; each connection's
    # photo and video details (compared side by side, so several may be open)
    "settings_sources.js": 2,  # the plan-copy and indoor-rides details of the intervals.icu card
    "settings_sync.js": 3,  # "What goes in the text" and its themes, inside one form, and the
    # ledger of sent activities (#559)
    "settings_system.js": 1,  # the custom parts inside the Localisation card
    "setup_guide.js": 1,
    "sleep_detail.js": 1,  # the weeks of a long period as a table, alone in its row
    "start_blocks.js": 1,  # the next workout, alone on its card
    "workout_text.js": 1,  # "Zones and percentages" under one workout
    "sync_error.js": 1,
    "training_analysis.js": 1,
    "workout_gear.js": 1,  # the gear picker
    # Exceptions with a reason.
    "body_sizes.js": 1,  # "Other places" of the girths and of the skinfolds, in one form: what
    # is typed in the one stays in sight while the other is open (#955)
    "pages/schedule.js": 5,  # the week note; two reading views of a multisport's parts, open
    # on purpose so the parts show (several may be open at once); the closed "plan against
    # done" row, alone in its place; the day tiles of Month + Overview, where today and the day
    # in the address are open together
    "pages/data.js": 1,  # one table per source: the athlete compares the sync state of two
    # sources side by side
    # Built by another change (limits and complaints), converted there.
    "pages/limits.js": 1,
}


def _unnamed() -> Counter[str]:
    found: Counter[str] = Counter()
    for path in sorted(JS.rglob("*.js")):
        text = re.sub(r"(?m)^\s*//.*$", "", path.read_text())
        for tag in re.finditer(r"<details\b([^>]*)>", text):
            if not re.search(r"\bname=", tag.group(1)):
                found[str(path.relative_to(JS))] += 1
    return found


def test_every_details_is_in_a_named_group_or_on_the_list() -> None:
    found = _unnamed()
    new = {f: n for f, n in found.items() if n > UNGROUPED.get(f, 0)}
    assert not new, f'<details> without name="…" (one open at a time, #334): {new}'
    stale = {f: n for f, n in UNGROUPED.items() if found.get(f, 0) < n}
    assert not stale, f"listed as ungrouped but now grouped or gone, shrink the list: {stale}"
