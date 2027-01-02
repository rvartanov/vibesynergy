"""Versions and "What changed" (#140, the model of RunSynergy's releases.py).

- The version starts at ``0.1.0-beta.0.1``; every release adds one to the last number. A next
  minor (``0.2.0-beta.0.1``) only when the maintainer says so; out of beta it becomes ``1.0.0``.
- Every deploy that ships merged pull requests is a release. ``vibesynergy update`` makes it
  (``vibesynergy.cut_release``): it adds the next ``Release`` at the top of ``RELEASES`` with
  the deploy date and the items nobody released yet, renames ``## Unreleased`` in
  CHANGELOG.md, moves the lines of ``changelog.d/`` under it, commits that to ``main``, tags
  it ``v<version>`` and installs it. Several pull requests deployed at once make one release.
- A pull request that noticeably changes use adds its items at the end of ``ITEMS``: short,
  plain language (the communication rule), each for one audience: ``you`` (the person using
  the portal) or ``ai`` (AI coaches and AI apps, for MCP and harness changes). The English
  text is the key; the Dutch goes in a file in ``portal/static/i18n/nl/``. Small fixes add no
  items; their release gets a number only.
- The portal shows the version in the footer, the items for ``you`` once in a "What changed
  in version …" card after a release, and all of them under Waiting for you → Notices.
  "Seen" is kept per account (``release_seen``). The items for ``ai`` go into the MCP server
  information and ``vibesynergy_coach_handbook`` (``what_changed``).

``pyproject.toml`` keeps a valid PEP 440 version for the line (``0.1.0b0`` for
``0.1.0-beta.0.N``), because the number shown here is not one.

This module imports nothing from VibeSynergy: the release step loads the copy in a fresh
checkout of ``main`` on its own.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from vibesynergy.core.user_datetime import format_user_date

AUDIENCES = ("you", "ai")


@dataclass(frozen=True)
class Item:
    id: str  # stable and unique: the issue or pull request number and a word, "140-version"
    audience: str  # one of AUDIENCES
    text: str  # English; the Dutch is in portal/static/i18n/nl/


@dataclass(frozen=True)
class Release:
    version: str
    day: date
    items: tuple[str, ...] = ()  # ids from ITEMS; none for a release of small fixes


# Newest first. Written by `vibesynergy update`, not by hand.
RELEASES: tuple[Release, ...] = (
    # The next release goes below this line.
    Release("0.1.0-beta.0.53", date(2027, 1, 2)),
    Release("0.1.0-beta.0.52", date(2027, 1, 1)),
    Release("0.1.0-beta.0.51", date(2026, 12, 31)),
    Release("0.1.0-beta.0.50", date(2026, 12, 30)),
    Release(
        "0.1.0-beta.0.49",
        date(2026, 12, 29),
        (
            "125-garmin-naps",
            "125-ai-garmin-naps",
            "125-ai-activity-efforts",
            "382-session-chat",
            "382-activity-chat",
            "382-week-chat",
            "382-threshold-chat",
            "382-diary-chat",
            "382-race-chat",
            "331-kb-section",
            "331-kb-notes-custom",
            "463-activities-phone",
            "463-today-ahead",
            "463-calendar-phone",
            "463-today-say",
            "559-garmin-sync",
            "463-zones-use-this",
            "463-rpe-chips",
            "463-quick-add",
            "463-coach-settings",
            "463-diary",
            "443-workouts",
            "443-own-workouts",
            "443-edit-workouts",
            "443-own-workout-template",
            "443-build-from-parts",
            "443-coach-workout",
            "665-texts-chat",
            "125-economy-ability",
            "125-ai-economy-ability",
            "125-readiness-parts",
            "125-ai-readiness-parts",
            "125-activity-efforts",
        ),
    ),
    Release(
        "0.1.0-beta.0.48",
        date(2026, 12, 9),
        (
            "425-runsynergy-events",
            "424-events-part2",
            "424-ai-events-part2",
            "424-calendar-list",
        ),
    ),
    Release(
        "0.1.0-beta.0.47",
        date(2026, 12, 8),
        (
            "331-kb-seeds",
            "331-ai-kb-seeds",
            "295-model-picker",
            "291-ai-harness-reasoning",
            "334-accordion-everywhere",
            "336-diary-today-search",
            "336-ai-diary-search",
            "166-runsynergy-mcp",
            "166-ai-runsynergy-mcp",
            "168-start-tiles",
            "373-dates",
            "373-ai-dates",
            "387-dates-two-digits",
            "382-ai-plan-concepts",
            "83-ai-kb-rules-proposals",
            "382-ai-plan-check",
            "169-update-limit",
            "169-ai-update-limit",
            "296-period-picker",
            "382-chat",
            "382-ai-chat-history",
            "382-plan-in-chat",
            "382-ai-plan-in-chat",
            "382-chat-sessions",
            "382-ai-chat-sessions",
            "325-closing-line",
            "325-ai-closing-line",
            "287-stay-fit",
            "287-ai-stay-fit",
            "399-sign-in",
            "300-exercise-library",
            "300-ai-exercise-library",
            "405-passkeys",
            "417-plan-form",
            "433-plan-form-settings",
            "300-exercise-pictures",
            "ai-list-providers",
            "422-update-waits",
        ),
    ),
    Release(
        "0.1.0-beta.0.46",
        date(2026, 12, 7),
        (
            "335-builder-fewer-days",
            "335-ai-builder-preferences",
            "339-builder-choices",
            "339-ai-builder-choices",
            "340-keep-place",
            "330-put-back",
            "330-ai-put-back",
            "319-chat-agreed",
            "319-ai-chat-agreed",
            "327-running-power",
            "327-ai-running-power",
            "332-limits",
            "332-ai-limits",
            "218-chart-limits",
            "298-portal-signin",
            "80-retract",
            "80-ai-retract",
        ),
    ),
    Release(
        "0.1.0-beta.0.45",
        date(2026, 12, 6),
        (
            "317-test-laps",
            "317-ai-test-laps",
            "320-garmin-lt-pace",
            "320-ai-garmin-lt-pace",
            "323-garmin-false-putback",
            "328-injury-per-sport",
            "328-ai-injury-per-sport",
            "331-kb-archived",
            "331-ai-kb-archived",
        ),
    ),
    Release(
        "0.1.0-beta.0.44",
        date(2026, 12, 5),
        (
            "290-tests-race-weeks",
            "290-race-load",
            "290-day-choices",
            "302-garmin-own-only",
            "303-app-permissions",
        ),
    ),
    Release(
        "0.1.0-beta.0.43",
        date(2026, 12, 4),
        (
            "267-progress",
            "267-ai-progress",
            "247-homes",
            "247-today",
            "247-form",
            "247-form-zones",
            "247-plan",
            "247-plan-races",
            "247-training",
            "247-gear",
            "218-form-colours",
            "247-builder-prefs-one-open",
            "285-long-sessions",
            "247-health",
            "247-recovery",
            "290-builder-faults",
        ),
    ),
    Release(
        "0.1.0-beta.0.42",
        date(2026, 12, 3),
        (
            "132-ical-feed",
            "126-mobility",
            "126-ai-mobility",
            "244-swim-intensity",
            "245-plan-preview",
            "245-ai-plan-requests",
            "249-fixed-moments",
            "249-fixed-moments-ai",
            "250-core",
            "250-core-ai",
            "251-recent",
            "251-recent-ai",
            "253-methods",
            "252-method-cards",
            "253-methods-ai",
            "252-method-card-closed",
            "254-mixed",
            "254-mixed-ai",
            "259-triggers",
            "259-triggers-ai",
            "266-unsaved-forms",
            "266-refresh-button",
            "266-fixed-accordion",
            "260-caching",
            "260-caching-ai",
            "268-complete-plan",
            "268-placement",
            "268-complete-plan-ai",
            "275-optional-moment",
            "275-optional-moment-ai",
            "270-preferences",
            "270-builder-sections",
            "270-preferences-ai",
        ),
    ),
    Release(
        "0.1.0-beta.0.41",
        date(2026, 12, 2),
        (
            "229-taper-from-plan",
            "229-ai-foundations",
            "235-group-trainer",
            "229-season-revisions",
            "229-ai-season-layer",
            "229-replan-task",
            "229-ai-replan-task",
            "236-kb-grounded",
            "236-ai-kb-grounded",
            "229-season-view",
            "229-ai-season-chain",
        ),
    ),
    Release("0.1.0-beta.0.40", date(2026, 12, 1), ("232-garmin-direct", "232-ai-sport")),
    Release("0.1.0-beta.0.39", date(2026, 11, 28), ("205-daily-release",)),
    Release("0.1.0-beta.0.38", date(2026, 11, 28), ("help-offline",)),
    Release("0.1.0-beta.0.37", date(2026, 11, 27)),
    Release("0.1.0-beta.0.36", date(2026, 11, 27)),
    Release("0.1.0-beta.0.35", date(2026, 11, 27)),
    Release("0.1.0-beta.0.34", date(2026, 11, 27), ("today-colour-always",)),
    Release("0.1.0-beta.0.33", date(2026, 11, 27), ("chart-fit",)),
    Release("0.1.0-beta.0.32", date(2026, 11, 27)),
    Release("0.1.0-beta.0.31", date(2026, 11, 27)),
    Release("0.1.0-beta.0.30", date(2026, 11, 27)),
    Release("0.1.0-beta.0.29", date(2026, 11, 27), ("race-copy-end",)),
    Release("0.1.0-beta.0.28", date(2026, 11, 26), ("notice-click",)),
    Release("0.1.0-beta.0.27", date(2026, 11, 26)),
    Release("0.1.0-beta.0.26", date(2026, 11, 26), ("84-marks", "84-ai-marks")),
    Release("0.1.0-beta.0.25", date(2026, 11, 26)),
    Release("0.1.0-beta.0.24", date(2026, 11, 26), ("113-date", "113-ai-date")),
    Release("0.1.0-beta.0.23", date(2026, 11, 26), ("coach-page-speed",)),
    Release("0.1.0-beta.0.22", date(2026, 11, 25), ("192-complete", "192-ai-complete")),
    Release("0.1.0-beta.0.21", date(2026, 11, 25), ("112-gear-line", "112-ai-gear-line")),
    Release("0.1.0-beta.0.20", date(2026, 11, 25), ("114-multisport",)),
    Release("0.1.0-beta.0.19", date(2026, 11, 25), ("188-ai-names", "188-ai-workout-name")),
    Release("0.1.0-beta.0.18", date(2026, 11, 25), ("114-archive-photos", "114-videos")),
    Release("0.1.0-beta.0.17", date(2026, 11, 25), ("114-auto-names",)),
    Release("0.1.0-beta.0.16", date(2026, 11, 24), ("182-coach-links", "182-ai-coach-links")),
    Release("0.1.0-beta.0.15", date(2026, 11, 24), ("181-workout-links",)),
    Release("0.1.0-beta.0.14", date(2026, 11, 24), ("114-photos",)),
    Release("0.1.0-beta.0.13", date(2026, 11, 24), ("170-own-words", "170-ai-own-words")),
    Release("0.1.0-beta.0.12", date(2026, 11, 24)),
    Release("0.1.0-beta.0.11", date(2026, 11, 24), ("175-publish", "175-ai-publish")),
    Release("0.1.0-beta.0.10", date(2026, 11, 23), ("114-gear", "114-ai-gear")),
    Release("0.1.0-beta.0.9", date(2026, 11, 23), ("114-insight-texts", "114-ai-insight-texts")),
    Release("0.1.0-beta.0.8", date(2026, 11, 23), ("114-text-sync", "114-ai-text-sync")),
    Release("0.1.0-beta.0.7", date(2026, 11, 23), ("114-workout-page",)),
    Release("0.1.0-beta.0.6", date(2026, 11, 23), ("114-icu-off", "114-ai-texts")),
    Release("0.1.0-beta.0.5", date(2026, 11, 22), ("117-own-domain", "117-ai-portal-url")),
    Release("0.1.0-beta.0.4", date(2026, 11, 22), ("110-plan-conflict",)),
    Release("0.1.0-beta.0.3", date(2026, 11, 22), ("125-garmin-data", "125-ai-garmin-data")),
    Release("0.1.0-beta.0.2", date(2026, 11, 22), ("91-races", "91-ai-races")),
    Release("0.1.0-beta.0.1", date(2026, 11, 22), ("140-version", "140-ai-version")),
)

# What changed, oldest first. A pull request adds its items at the end; the next release
# takes every item no release has yet.
ITEMS: tuple[Item, ...] = (
    Item(
        "140-version",
        "you",
        "VibeSynergy now has a version number, at the bottom of every page. After an update "
        "you see once what changed; after that you find it under Waiting for you → Notices.",
    ),
    Item(
        "140-ai-version",
        "ai",
        "VibeSynergy now has a version number (0.1.0-beta.0.1, then .2 and so on with every "
        "update). What changed for AI apps is in the handbook (what_changed) and in the "
        "server information.",
    ),
    Item(
        "91-races",
        "you",
        "Add, change or delete your races and other events (a camp, a holiday, a time you "
        "can't train) on Planning & progress. VibeSynergy keeps them and copies them to "
        "intervals.icu.",
    ),
    Item(
        "91-ai-races",
        "ai",
        "Races and events have their own tools: vibesynergy_race_add, vibesynergy_event_add, "
        "vibesynergy_race_update, vibesynergy_race_delete, vibesynergy_race_revert and "
        "vibesynergy_races. Each write needs a reason. The athlete's own agent writes at "
        "once; an AI coach's own race change is a proposal unless it has his approval_id.",
    ),
    Item(
        "125-garmin-data",
        "you",
        "More Garmin data is now kept as measurements: morning readiness and what makes it up, "
        "Garmin's acute and chronic load and load focus, heat and altitude acclimation, endurance "
        "and hill score, running tolerance, lactate threshold and cycling FTP. New days fill in "
        "with every sync.",
    ),
    Item(
        "125-ai-garmin-data",
        "ai",
        "New Garmin metric ids in vibesynergy_catalog, vibesynergy_series and "
        "vibesynergy_day: recovery.readiness.morning and its factors "
        "(recovery.readiness.sleep, .hrv, .acute_load, …), recovery.recovery_time, "
        "training.load.acute/chronic/ratio, training.load_balance.*, "
        "training.running_tolerance, fitness.acclimation.*, fitness.endurance_score, "
        "fitness.hill_score.*, fitness.lactate_threshold.* and fitness.cycling_ftp. "
        "vibesynergy_activity has workout_steps and rounds for Garmin structured workouts "
        "and HIIT; each lap names its step in extra.wktStepIndex.",
    ),
    Item(
        "125-garmin-naps",
        "you",
        "Garmin's naps are now kept as measurements: the time you napped and the number of "
        "naps per day, apart from the night's sleep. Garmin's running economy, cycling "
        "ability and stamina curve are saved once a day for later use.",
    ),
    Item(
        "125-ai-garmin-naps",
        "ai",
        "New Garmin metric ids in vibesynergy_catalog, vibesynergy_series and "
        "vibesynergy_day: sleep.nap_duration (s) and sleep.nap_count. Naps are not part of "
        "sleep.duration.",
    ),
    Item(
        "125-ai-activity-efforts",
        "ai",
        "vibesynergy_activity now has efforts: the power curve of that activity and, for a "
        "run, its fastest times over 400 m to a half marathon, computed from its stored "
        "stream.",
    ),
    Item(
        "110-plan-conflict",
        "you",
        "When another app or device keeps overwriting your plan in intervals.icu, Garmin or "
        "your calendar, you get an alert that says where, which sessions and since when. After "
        "a few times VibeSynergy stops putting it back until you confirm under Waiting for "
        "you → Notices.",
    ),
    Item(
        "117-own-domain",
        "you",
        "Links in mails, notices and push now always open VibeSynergy on its own domain, "
        "also when you asked for them on another address. Settings → System shows that "
        "address, with the other addresses it can also be reached at.",
    ),
    Item(
        "117-ai-portal-url",
        "ai",
        "Every MCP result now carries meta.portal_url: the portal's own address. A link "
        "such as #/coach/report/7 opens at that address followed by the link.",
    ),
    Item(
        "114-icu-off",
        "you",
        "VibeSynergy no longer puts its block in intervals.icu: intervals.icu passed it on to "
        "Strava, and your own text there got lost. Strava and Garmin work as before.",
    ),
    Item(
        "114-ai-texts",
        "ai",
        "Every workout now has its own name, public text and private text in VibeSynergy, with "
        "a history of versions: vibesynergy_activity_texts reads them, "
        "vibesynergy_activity_set_texts writes them and vibesynergy_activity_restore_text "
        "restores an old version. The private text is context only, never for a public text.",
    ),
    Item(
        "114-workout-page",
        "you",
        "On the workout page you now edit the name, your public text and your private "
        "text, see every earlier version and put one back. The Publish tick puts your AI "
        "coach's insight and the figures on Strava; in Settings you choose whether new "
        "workouts start public or only for you.",
    ),
    Item(
        "114-text-sync",
        "you",
        "You can now keep a published workout's name and public text the same in "
        "VibeSynergy, on Strava and on Garmin: switch it on in Settings → Sync between "
        "sources. A change in one place reaches the others within minutes, and the "
        "workout's history shows what came from where.",
    ),
    Item(
        "114-ai-text-sync",
        "ai",
        "With the text sync on, a published workout's name and public text follow edits "
        "made on Strava and Garmin: texts can change with source strava or garmin, and a "
        "version that lost to a later change has kind overwritten. The private text never "
        "leaves VibeSynergy.",
    ),
    Item(
        "114-insight-texts",
        "you",
        "Your AI coach's insight now follows your workout texts. Publishing a workout "
        "in VibeSynergy has the insight written when there is none yet. Change the name "
        "or a text afterwards (here, or on Strava or Garmin) and your AI coach writes "
        "the insight again a few minutes later. Not right? Correct it on the workout "
        "page: only you see your correction, and the insight is rewritten with it in "
        "mind. Earlier insights stay in the history.",
    ),
    Item(
        "114-ai-insight-texts",
        "ai",
        "The insight run now also starts from VibeSynergy's own texts: after the "
        "Publish tick (the first insight), after a change of the name or a text (a "
        "rewrite of that one insight, a few minutes after the last edit, at most a few "
        "per workout per day) and after the athlete's correction of the insight. Its "
        "context has a new insight_rewrite block: the current insight, the texts "
        "changed after it and the athlete's corrections, which are private. A "
        "public_insight that quotes the private text or a correction is refused. "
        "vibesynergy_activity_texts lists the corrections with field correction.",
    ),
    Item(
        "114-gear",
        "you",
        "Link gear to a workout with one tap: its page suggests the gear you most "
        "likely used and says why. Add swim gear of your own, such as a pull buoy, on "
        "the Gear page, and match your gear with Garmin's once. The switch that keeps "
        "a published workout's name and texts the same on Strava and Garmin now keeps "
        "its gear the same too.",
    ),
    Item(
        "114-ai-gear",
        "ai",
        "vibesynergy_gear now also lists gear the athlete added in VibeSynergy (source "
        "vs, for example kind swim) without a km total. A workout can have one main "
        "item (bike or shoes) plus extra items; with the text sync on, Strava gets the "
        "main item and Garmin the items matched to its gear.",
    ),
    Item(
        "175-publish",
        "you",
        "Settings → Publishing and sync: choose where a published workout goes, Strava, "
        "Garmin or both. Each place keeps its own text with VibeSynergy's section below "
        "it; switch on keeping name, texts and gear the same to make them match. Your "
        "earlier Garmin choice carries over.",
    ),
    Item(
        "175-ai-publish",
        "ai",
        "Publishing a workout now goes to every place the athlete chose ([publication] "
        "targets: strava and/or garmin): vibesynergy_activity_publish and _unpublish "
        "return the other place's outcome in others. The old Strava to Garmin copy is "
        "gone; only the text sync writes names and public texts to Garmin.",
    ),
    Item(
        "170-own-words",
        "you",
        "Your AI coach now keeps what you wrote in the last 9 days in mind in every piece of "
        "advice: your check-in notes, complaints, diary notes and the name, texts and notes of "
        "each workout. Yesterday's \"shoulder felt stiff\" is in today's advice.",
    ),
    Item(
        "170-ai-own-words",
        "ai",
        "Every advice task (morning, evening, week, check-in, injury, reply) and the insight get "
        "context block recent_words: the athlete's own words of the last [coach_runner] "
        "recent_words_days days (default 9), newest first. Today and yesterday are verbatim; an "
        "older day marked samengevat is shortened, with complaints verbatim, and "
        "vibesynergy_notes, vibesynergy_injuries and vibesynergy_activity_texts give the full "
        "text. Today's check-in note is only in this block. The insight gets only names and "
        "public texts of the other workouts.",
    ),
    Item(
        "114-photos",
        "you",
        "Add photos to a workout on its page. The photos on its Strava and Garmin copies "
        "come in by themselves, each photo once, and show on share links too. Strava and "
        "Garmin take no photos from other apps, so the ones you add stay in VibeSynergy.",
    ),
    Item(
        "181-workout-links",
        "you",
        "A workout named in an advice, a plan change or Coming up now opens to its steps, "
        "and once done it takes you to the activity. On the plan page a done workout links "
        "to its activity too.",
    ),
    Item(
        "182-coach-links",
        "you",
        'The card "AI coach after a workout" under Coach → Settings is gone: nothing used it '
        "any more. Your AI coach in VibeSynergy still writes its insight as soon as you make a "
        "workout public.",
    ),
    Item(
        "182-ai-coach-links",
        "ai",
        "VibeSynergy no longer sends events to AI apps over webhooks (the outgoing coach links "
        "are gone). Read activity.ready, activity.published and coach.run_missed with "
        "vibesynergy_events; the vibesynergy.test event no longer exists.",
    ),
    Item(
        "114-auto-names",
        "you",
        "New workouts get a name by themselves: the title of their plan session, or else "
        'sport, part of the day and place, such as "Morning run Utrecht". A name you change '
        "yourself stays. Switch it off under Settings → Publishing and sync.",
    ),
    Item(
        "114-archive-photos",
        "you",
        "Importing your Strava archive now also brings the photos of your workouts, each "
        "photo once.",
    ),
    Item(
        "114-videos",
        "you",
        "Workouts can have videos now too. Add an MP4 or MOV on the workout page; the videos "
        "on Strava and in your Strava archive come in by themselves. They play on the workout "
        "page and on share links, without the place they were filmed.",
    ),
    Item(
        "188-ai-names",
        "you",
        "The AI coach now names new workouts when it writes the insight, after what you "
        "actually did, such as a Zwift ride. It no longer copies the plan title. A name "
        "you change yourself stays.",
    ),
    Item(
        "188-ai-workout-name",
        "ai",
        "vibesynergy_coach_write takes workout_name with the public insight: a short "
        "name for what was actually done, stored as the workout's name unless it is "
        "locked or the setting is off (harness rules v9).",
    ),
    Item(
        "114-multisport",
        "you",
        "A brick or triathlon you publish now gets its text on every part on Strava, with "
        "a short part line and the workout's name with the part. Garmin gets it once. A "
        "name you change on one part stays on that part.",
    ),
    Item(
        "112-gear-line",
        "you",
        "A planned workout that needs gear now says so at the top of its notes, like "
        '"Materiaal: pullbuoy, paddles": on the start page, in This week, in Garmin and '
        "in intervals.icu.",
    ),
    Item(
        "chart-fit",
        "you",
        "A chart in a start-page block you open again (such as the timeline) now fills the block "
        "instead of being squeezed.",
    ),
    Item(
        "112-ai-gear-line",
        "ai",
        "Harness rules v10: when the AI coach writes or changes a session that needs "
        'gear, it puts one line "Materiaal: …" at the top of the description; '
        "VibeSynergy adds it from the steps when it is missing.",
    ),
    Item(
        "192-complete",
        "you",
        "Every planned workout is now complete on its own: the AI coach writes every "
        'drill and step out by name, never "same drills as last week", so you have '
        "everything on the watch and the gear line sees what you need.",
    ),
    Item(
        "192-ai-complete",
        "ai",
        "Harness rules v11: every session the AI coach writes is complete on its own, "
        "with each drill and step named with its cue and no reference to another "
        "session for its content; a reference with nameless steps is refused "
        "(incomplete_reference), a reference with named steps is a warning.",
    ),
    Item(
        "coach-page-speed",
        "you",
        "The Coach page opens quickly again: it no longer waits for the whole message "
        "list, and that list is about ten times faster.",
    ),
    Item(
        "113-date",
        "you",
        "A group training from RunSynergy to adopt now shows which day it is for, with "
        "its start time, under Waiting for you, on Planning and as a notice. It says "
        "when that day has passed or already has another session, so you can decide.",
    ),
    Item(
        "113-ai-date",
        "ai",
        "vibesynergy_plan lists group_trainings: the RunSynergy workouts matched to a "
        '"Training geven" session, with date, start, when, state, past and same_day.',
    ),
    Item(
        "84-marks",
        "you",
        "Mark a workout as a race or a test. A test or race that was planned is marked by "
        "itself, and you can undo it. A test gives your new thresholds as proposals under "
        "Zones & thresholds.",
    ),
    Item(
        "84-ai-marks",
        "ai",
        "The purpose test is new. VibeSynergy computes FTP, CSS, LTHR, threshold pace and max "
        "HR from a marked test or race as proposals; vibesynergy_threshold_test shows how. "
        "The test evaluation explains them and does not compute again.",
    ),
    Item(
        "notice-click",
        "you",
        "A notice at the top of the page now goes away once you click it, not only with its "
        "close button.",
    ),
    Item(
        "race-copy-end",
        "you",
        "A race you add no longer sets off the warning that another app keeps changing your plan "
        "in intervals.icu.",
    ),
    Item(
        "today-colour-always",
        "you",
        "The Today card on the start page and the Coach page now always shows the current "
        "colour on its edge, also once the day is done. Without a colour the edge stays grey, "
        "never green, and a short line says why.",
    ),
    Item(
        "help-offline",
        "you",
        "Help is offline for now. The video manuals are gone; Help comes back later as written "
        "guides.",
    ),
    Item(
        "205-daily-release",
        "you",
        "A new version comes at most once a day, with everything since the last one.",
    ),
    Item(
        "232-garmin-direct",
        "you",
        "Your planned workouts now reach your Garmin straight from your plan, also when "
        "intervals.icu does not take them. When one is not on your watch yet, the Planning "
        "page says why and has a Try again button.",
    ),
    Item(
        "232-ai-sport",
        "ai",
        "Plan sessions reach Garmin from VibeSynergy's plan itself, not through intervals.icu. "
        "vibesynergy_plan_session_set stores sport as intervals.icu's type (running becomes "
        "Run, strength becomes WeightTraining) and refuses an unknown one; the horizon in "
        "vibesynergy_today gives each missing session a cause and lists pending ones apart.",
    ),
    Item(
        "229-taper-from-plan",
        "you",
        "The taper now comes from your plan's own weeks. The start page shows your plan's "
        "phase, and the race week by name.",
    ),
    Item(
        "229-ai-foundations",
        "ai",
        "plan_phase is read from the plan's weeks (race_week, taper or build, with source, "
        "week_phase and week_kind); there is no fixed 14-day taper. The standing approval "
        "to fill a free slot holds only inside the plan horizon (coach handbook, "
        "connection.plan_horizon). vibesynergy_race_set_priority is a plan tool now: "
        "audited with an audit_id, and an AI coach's own change is a proposal.",
    ),
    Item(
        "235-group-trainer",
        "you",
        "A group training you adopt from RunSynergy is now a trainer workout: warm-up and "
        "cool-down until you press lap, the core in time steps per block, and no "
        "heart-rate target anywhere. Each step says what the runners do.",
    ),
    Item(
        "229-season-revisions",
        "you",
        "When your plan is revised, you get a notice that says what changed per week and why. "
        "You can undo the whole revision in one go, or leave a comment for your AI coach.",
    ),
    Item(
        "229-ai-season-layer",
        "ai",
        "vibesynergy_plan_week_set also sets a week's phase, kind, hours per sport and "
        "targets in one plan version. vibesynergy_plan_revisions lists the plan's revisions "
        "with their flags, per-week before and after and the athlete's comments; read the "
        "comments before you change the plan again. vibesynergy_plan_revision_revert undoes "
        "a whole revision. A write with approval_id now records the approval in its reason.",
    ),
    Item(
        "229-replan-task",
        "you",
        "Your AI coach can now revise your season plan by itself when a race, an event, a "
        "plan setting, an injury or a missed week changes, or when you comment on a "
        "revision. Each revision comes with a notice, undo and comments. It starts once your "
        "plan has its first revision.",
    ),
    Item(
        "229-ai-replan-task",
        "ai",
        "The harness has a replan task (Schema herzien): the plan builder rebuilds from the "
        "first affected week, then the AI coach fine-tunes inside the same revision with "
        "vibesynergy_revision_tune, applied at once, and answers the athlete's comments on "
        "revisions. That tool works only in that run; elsewhere use the plan tools. Revision "
        "comments now carry read_at and the AI coach's answer.",
    ),
    Item(
        "236-kb-grounded",
        "you",
        "Your AI coach can now change a coaching text at once when you asked for it, or when the "
        "change rests on a source, your own data or your settings. You see what changed and why, "
        "and you can restore the previous version or leave a comment.",
    ),
    Item(
        "236-ai-kb-grounded",
        "ai",
        "vibesynergy_kb_propose_change applies a change at once, for the athlete's own agent or "
        "the primary AI coach, when it is grounded: requested_by_athlete with request_ref, or a "
        "basis (a KB source, a pattern in the athlete's own data with metric and period, or a "
        "setting). Without grounds it stays a proposal; an advisory AI coach's change always "
        "waits. vibesynergy_changes lists plan revisions and KB changes in one shape with the "
        "athlete's comments; vibesynergy_change_comment answers them.",
    ),
    Item(
        "229-season-view",
        "you",
        "Planning & progress has a Season tab: every week up to your A race with its phase, "
        "hours per sport and the races and events on it, and your latest plan revisions with "
        "what changed per week, undo and comments. The calendar shows your whole season; "
        "sessions after the plan horizon say they can still change.",
    ),
    Item(
        "229-ai-season-chain",
        "ai",
        "A plan revision now reaches intervals.icu as one batch when the replan run ends, with "
        "the week notes and targets of the whole season. A revision that touches today or "
        "tomorrow makes a new version of the daily advice (change kind revision), within the "
        "daily limit and after the replan run.",
    ),
    Item(
        "132-ical-feed",
        "you",
        "Subscribe to your plan in any calendar app: Settings, Publishing and sync has a "
        "calendar link with every session of your season and its workout, your races and "
        "events. Copying to your own calendar now copies your plan instead of the Garmin "
        "schedule.",
    ),
    Item(
        "126-mobility",
        "you",
        "Mobility is a choice in the plan builder, next to strength: how often, how long "
        "and when (after an easy session, on a rest day or before a run). The sessions come "
        "with their exercises to your watch, never on a hard day.",
    ),
    Item(
        "126-ai-mobility",
        "ai",
        "Mobility sessions (mobility_hips, _ankle, _thoracic, _general in "
        "vibesynergy_workout_library; type Yoga, Garmin's mobility workout) are light load: "
        "add, move or skip them like any session, never on a hard day. Their content and "
        "the builder's defaults come only from the workout-method article.",
    ),
    Item(
        "244-swim-intensity",
        "you",
        "Swim workouts on your watch show their intensity (Easy, Moderate, Hard) like a swim "
        "made in Garmin Connect, instead of a speed in km/h; rests count down at the wall and "
        "distances are in metres.",
    ),
    Item(
        "245-plan-preview",
        "you",
        "Before your own change of the plan builder, a race or an event reshapes your "
        "season, you see what it changes per week. Then carry it out, keep it as a draft "
        "or cancel. A change you ask your AI coach for is carried out at once, with a notice.",
    ),
    Item(
        "245-ai-plan-requests",
        "ai",
        "When the athlete asks you to change a plan builder setting "
        "(vibesynergy_plan_settings_set), a race or an event, carry it out at once with "
        "requested_by_athlete and request_ref: "
        "the season is rebuilt with a notice quoting him. vibesynergy_plan_preview shows the "
        "effect first, without writing.",
    ),
    Item(
        "249-fixed-moments",
        "you",
        "Fixed moments in the plan builder now cover every sport and kind: giving a "
        "training, pilates, core and stability, yoga, a group class, mobility, mountain "
        "biking, open water, walking and more. Give each its time of day, load and how "
        "often (every week, every other week or sometimes); it only replaces a session "
        "of the same kind and comes with a complete workout.",
    ),
    Item(
        "249-fixed-moments-ai",
        "ai",
        "vibesynergy_plan_settings_set takes fixed moments with kind, time, load, "
        "frequency (weekly, biweekly with start, optional), counts_toward_hours and "
        "in_race_week. Which kinds count as mobility, core or strength comes from "
        "[fixed_kinds] in the workout method; a sport moment's template from "
        "[fixed_templates].",
    ),
    Item(
        "250-core",
        "you",
        "Core & stability is its own choice in the plan builder, next to strength and "
        "mobility: how often, how long and when (after an easy session, on a rest day or "
        "after a strength session). The sessions come with their exercises to your watch, "
        "never on a hard day; a pilates or core class in your fixed moments counts as one.",
    ),
    Item(
        "250-core-ai",
        "ai",
        "Core and stability sessions (core_anti_rotation, _hip_stability, _runner, _swimmer "
        "in vibesynergy_workout_library; type WeightTraining, slot core) are light to "
        "moderate load: never on a hard day, never in place of another session. "
        "vibesynergy_plan_settings_set takes core like mobility; content and defaults come "
        "only from the workout-method article.",
    ),
    Item(
        "251-recent",
        "you",
        "A new or revised plan now builds on your recent training instead of starting from "
        "zero: it starts from the hours you trained the last weeks and goes on with your "
        "rhythm and phase. The preview shows where it starts. Turn it off in the plan "
        "builder to start from your settings alone.",
    ),
    Item(
        "251-recent-ai",
        "ai",
        "vibesynergy_plan_settings_set takes recent (on by default): the build starts from "
        "the athlete's recent weekly hours, rhythm, phase, a recent A race, open injuries, "
        "form and recent tests, by the season method's [recent]; without that table it "
        "names the missing rule and builds from the settings alone. vibesynergy_plan_preview "
        "returns start_point.",
    ),
    Item(
        "253-methods",
        "you",
        "The plan builder offers more training methods, only those that fit your sport and "
        "distance, and the one you choose now shapes your whole season. Cycling and swimming "
        "can be the plan's own sport.",
    ),
    Item(
        "252-method-cards",
        "you",
        "Each training method has a card in the plan builder: how it works in your plan, its "
        "goal, pros, cons and who it suits. The other choices have a short explanation too.",
    ),
    Item(
        "253-methods-ai",
        "ai",
        "Training methods live in the KB as method-<id> articles (topic plan-methods) and drive "
        "the season, workouts and tests. vibesynergy_plan_settings_set takes method and "
        "sport_methods; the replan run's revision block has the method's adjust rules, the "
        "daily advice inputs too.",
    ),
    Item(
        "252-method-card-closed",
        "you",
        "The plan builder shows only the description of the training method you chose, "
        "closed, right under the choice. Open it to read it; choosing another method shows "
        "that one.",
    ),
    Item(
        "254-mixed",
        "you",
        "A B or C race in another sport than your goal race now gets its own block in your "
        "plan, borrowed from your main sport's easy hours. If it does not fit, the preview "
        "lets you choose: aim to finish, make it a C race, raise your hours or accept the "
        "risk. The plan builder lists all races in your season.",
    ),
    Item(
        "254-mixed-ai",
        "ai",
        "B/C races in another sport than the A race get race blocks from the season method's "
        "[blocks] (dose per distance, borrow share, taper share). vibesynergy_plan_preview "
        "returns blocks, new_sports and block warnings with choices and their edits; "
        "vibesynergy_plan_settings_set takes block_sports and race_blocks.",
    ),
    Item(
        "259-triggers",
        "you",
        "Your plan is also revised when your training, body or season asks for it: a partial "
        "week, a missed key session, extra load, an injury that is over, days of low readiness, "
        "a new threshold, a race result or the end of your season. Each does the least that "
        "works.",
    ),
    Item(
        "259-triggers-ai",
        "ai",
        "Replan triggers come from [triggers] in the season-method KB article, overridable per "
        "training method; the replan run's cause names each trigger, its action (tune, rerender "
        "or replan) and its data. Triggers without a KB rule stay off (audit "
        "replan.triggers_off).",
    ),
    Item(
        "266-unsaved-forms",
        "you",
        "The page no longer refreshes while you fill something in. After a reload the plan "
        "builder and the race form offer your unsaved changes back.",
    ),
    Item(
        "266-refresh-button",
        "you",
        "Every page shows when it was updated, with a Refresh button right under the header.",
    ),
    Item(
        "266-fixed-accordion",
        "you",
        "Fixed moments in the plan builder are closed rows with a short summary; open one to "
        "change it.",
    ),
    Item(
        "260-caching",
        "you",
        "Your AI coach costs less: every run starts with the same text about you, kept "
        "ready for an hour and kept warm only when that is cheaper. New data close together "
        "gives one update. Coach → Settings shows the cost per task.",
    ),
    Item(
        "260-caching-ai",
        "ai",
        "The coach runner shares one cached prompt prefix (tools, guide, stable athlete "
        "context) across tasks with a 1-hour TTL and keep-warm when cheaper; per-run "
        "context comes after it. vibesynergy_model_runs with model_id ai_coach returns "
        "the cost and cache report per task.",
    ),
    Item(
        "268-complete-plan",
        "you",
        "Your season plan is complete at once: key sessions that a fixed moment or rest day "
        "blocks move to another free day, and no ride or run is longer than the knowledge "
        "base allows.",
    ),
    Item(
        "268-placement",
        "you",
        "Strength, mobility and core can go on fixed days or several placements at once.",
    ),
    Item(
        "268-complete-plan-ai",
        "ai",
        "The season engine fills every week at once: blocked key sessions are relocated, "
        "sessions stay within [limits] of season-method or the method, and the revision flags "
        "relocated, incomplete and limits name the rest. vibesynergy_plan_settings_set takes "
        "strength_place and mobility/core days and combined placements.",
    ),
    Item(
        "275-optional-moment",
        "you",
        "A fixed moment you only do sometimes no longer changes your plan. Do you do it after "
        "all, adopt its group training or tell the AI coach: the AI coach adjusts that week.",
    ),
    Item(
        "275-optional-moment-ai",
        "ai",
        "A fixed moment with frequency optional holds nothing in the season engine. Adopting "
        "its RunSynergy group training adds the session and queues the replan at once with "
        "cause moment (action tune) for that week only.",
    ),
    Item(
        "270-preferences",
        "you",
        "The plan builder has day and time preferences: swim days, your long run on Saturday, "
        "key sessions in the morning, days that stay easy and more. Every choice is several "
        "days or none; the plan follows them where your method allows and says so when it "
        "can't.",
    ),
    Item(
        "270-builder-sections",
        "you",
        "The plan builder is easier to scan: closed sections with a one-line summary, weekdays "
        "as tap chips, options only when they apply and Save always in reach.",
    ),
    Item(
        "270-preferences-ai",
        "ai",
        "vibesynergy_plan_settings_set takes preferences (#270): day keys (swim_days, "
        "run_days, ride_days, long_run_days, long_ride_days, brick_days, key_<sport>_days, "
        "test_days, open_water_days, hard_days, easy_days; lists of weekdays), time keys "
        "(key_time, long_time, easy_time, <sport>_time, strength_time), max_per_day and "
        "longest. Soft: the season engine follows them where spacing and hard-day rules allow; "
        "the preferences and preference flags name where they landed and what was not met.",
    ),
    Item(
        "267-progress",
        "you",
        "While your plan is being revised you see where it is, next to Updated · Refresh and "
        "on the plan pages, until Plan revised with a link to the revision. Carry out again "
        "while one runs and you choose: wait, interrupt it, or keep a draft.",
    ),
    Item(
        "267-ai-progress",
        "ai",
        "vibesynergy_plan_revisions has progress (#267): whether a revision is running (the "
        "builder, the AI coach's fine-tuning, the copy to intervals.icu and Garmin) and a "
        "summary. While one runs, your plan, race and setting changes answer "
        "queued_behind_revision and are carried out when it ends.",
    ),
    Item(
        "247-homes",
        "you",
        "A new menu with five homes: Today, Plan, Training, Health and Coach, each with "
        "its tabs. On your phone they are a bar at the bottom, with Search, Insight and "
        "Settings under More. Each home opens on the tab you were last on; old addresses "
        "keep working.",
    ),
    Item(
        "247-today",
        "you",
        "Today is eight tiles in your order, folded to what matters: advice, check-in, "
        "recovery, form, this week, coming up, the day in numbers and complaints. Open one "
        "with a tap; a filled-in check-in moves to the bottom.",
    ),
    Item(
        "247-form",
        "you",
        "The new Form tile shows your form zone, fitness and fatigue against a week ago, and "
        "the last six weeks. Form uses the same five zones everywhere, with bounds from the "
        "knowledge base.",
    ),
    Item(
        "247-form-zones",
        "ai",
        "Form zones (transition, fresh, grey, optimal, high_risk) take their bounds from the "
        "knowledge-base article form-zones; change them there with vibesynergy_kb_propose_change.",
    ),
    Item(
        "247-plan",
        "you",
        "Plan is tidier. Week shows your week, whether your workouts are on your watch and "
        "the coming days, where you can move or skip a session. Season holds every week up to "
        "your A race, your races and events, plan against done and the downloads.",
    ),
    Item(
        "247-plan-races",
        "you",
        "Races and events are a list of closed rows: open one to see or change it, one at a "
        "time. The calendar opens on the week on your phone.",
    ),
    Item(
        "247-training",
        "you",
        "Training is tidier. Form holds fitness, fatigue and form with the line to your "
        "races, the volume per week and the time in zones. Performance holds your best "
        "efforts, race predictions, VO2max and the power curve.",
    ),
    Item(
        "247-gear",
        "you",
        "Gear is a list of closed rows: open one item to see or change it, one at a time, "
        "and keep your changes with Save. Gear of your own opens right after you add it.",
    ),
    Item(
        "218-form-colours",
        "you",
        "The form line takes the colour of its form zone, with a mark on days in Transition "
        "or High risk and the zone's name when you point at a day.",
    ),
    Item(
        "247-builder-prefs-one-open",
        "you",
        "In the plan builder's Preferences, one row is open at a time, like the fixed moments.",
    ),
    Item(
        "285-long-sessions",
        "you",
        "Long sessions grow to the distance: your swims follow the week's swim hours, the long "
        "course gets a long swim and a third swim, and the long run and ride build to their "
        "maximum before the taper.",
    ),
    Item(
        "247-health",
        "you",
        "Complaints is the one place for pain and injuries: add one with the body map, open "
        "one row at a time to log today's pain with Save, and see the pain next to your "
        "training. The diary holds your notes and check-ins day by day.",
    ),
    Item(
        "247-recovery",
        "you",
        "Recovery shows each night's HRV in the colour of where it falls against your normal "
        "band, with a mark below it, and your recovery markers that were under Zones.",
    ),
    Item(
        "290-builder-faults",
        "you",
        "Long sessions start from the long session you do now and grow by small steps from "
        "week to week, also from one phase to the next. Key sessions keep their own length, "
        "and the plan revision says what did not fit.",
    ),
    Item(
        "290-tests-race-weeks",
        "you",
        "Tests are spread out and only in the right phases, a test or race counts as a hard "
        "day, and race weeks stay light: no long session or hard work on the easy days around "
        "a B or C race, one endurance session per sport a day, and a shorter long session "
        "right after a race simulation.",
    ),
    Item(
        "290-race-load",
        "you",
        "A race week no longer crowds its other days: a B race's week loses volume, a long "
        "race is that week's long session, and the days after a race hold no test or hard "
        "session.",
    ),
    Item(
        "290-day-choices",
        "you",
        "The plan builder asks for days per sport only: your old hard days and longest "
        "session moved to the key and long-session days of each sport. It warns when chosen "
        "days contradict each other, and a key session stays on its sport's own days.",
    ),
    Item(
        "302-garmin-own-only",
        "you",
        "VibeSynergy no longer removes a Garmin workout it did not create. A workout of yours "
        "with the same name as a planned session stays; the Planning page names it as twice "
        "on your Garmin, so you can remove it yourself.",
    ),
    Item(
        "303-app-permissions",
        "you",
        "Taking a permission away from a connected app now only ever narrows what its tokens "
        "already hold. A permission you declined when you approved the app stays declined; to "
        "give an app more, approve it again.",
    ),
    Item(
        "317-test-laps",
        "you",
        "A test the plan splits into parts, like the run test's first 10 and last 20 minutes, "
        "now counts when it is recorded as laps in a row without a break. Its new thresholds "
        "wait for you under Zones & thresholds, and the mail after a test links there or says "
        "why there is no proposal.",
    ),
    Item(
        "317-ai-test-laps",
        "ai",
        "vibesynergy_threshold_test reads a test recorded as consecutive laps (basis.from "
        "'laps') and gives every missing value a reason in plain words (why). The test "
        "evaluation and threshold check never ask for 'akkoord': a threshold proposal is taken "
        "over under Zones & thresholds.",
    ),
    Item(
        "320-garmin-lt-pace",
        "you",
        "The threshold pace VibeSynergy sets in your Garmin profile is right now; before, "
        "Garmin got a slower pace than your plan's. If you set your thresholds in Garmin "
        "before, press 'Set your plan in Garmin' once under Zones & thresholds. Right after "
        "that the page compares with what Garmin holds then, and names each difference once "
        "with both values.",
    ),
    Item(
        "320-ai-garmin-lt-pace",
        "ai",
        "Garmin's lactate threshold pace (the profile in vibesynergy_thresholds and "
        "fitness.lactate_threshold.pace) is read in Garmin's own unit now, so it is the "
        "pace Garmin really holds. After a push vibesynergy_thresholds compares with "
        "Garmin's settings as they were right after it.",
    ),
    Item(
        "323-garmin-false-putback",
        "you",
        "No more false 'another app keeps changing your plan in Garmin' alert. A workout "
        "counts as removed from Garmin only when a complete read of Garmin's calendar and a "
        "fresh one agree; VibeSynergy replacing its own workouts never counts.",
    ),
    Item(
        "328-injury-per-sport",
        "you",
        "Pain is now judged per complaint and per sport. Short pain that comes and goes with one "
        "movement rests only the sports that load that spot (from the knowledge base), with easy "
        "training otherwise and advice to have it checked; constant pain, pain at rest or during "
        "exercise, and anything unclear still mean rest for the whole day. When you log pain, "
        "'More about the pain' lets you say how it behaves.",
    ),
    Item(
        "328-ai-injury-per-sport",
        "ai",
        "vibesynergy_log_injury takes the pattern of the pain (pain_rest, pain_movement, "
        "pain_exercise, pain_after, pain_night, frequency, duration, character, provoking, "
        "course); leave out what is not known. The safety floor carries sports, "
        "restricted_sessions and restrictions; pain_scoped and pain_worsening are hard rules, and "
        "a session in restricted_sessions can never be kept by an AI coach acting on its own.",
    ),
    Item(
        "331-kb-archived",
        "you",
        "Archived knowledge-base articles are now really out of use: they no longer show up "
        "in search, the AI coach's handbook, the coach booklet or the plan export, and "
        "their rules are never used. You can still open one and bring it back. The booklet "
        "and the export now print the rules of the training method you chose. Coach → "
        "Working method warns about texts that refer to a rule or article that is no longer "
        "in use.",
    ),
    Item(
        "331-ai-kb-archived",
        "ai",
        "An archived knowledge-base article is out of use: vibesynergy_kb_search, the "
        "handbook's articles and rule_ids, and every context leave it and its rules out; "
        "vibesynergy_kb_get still reads it by slug with in_use false (never follow or cite "
        "it), and without slug or rule_id lists the articles in use. No article is the "
        "plan: the plan is vibesynergy_plan_model and its rules come from the chosen method "
        "(method in vibesynergy_coach_state). The lint also names dead rule and article "
        "references and personal markers in product articles.",
    ),
    Item(
        "331-kb-seeds",
        "you",
        "The knowledge base that comes with VibeSynergy is now complete in every install: the "
        "AI coach's working method, the training methods, the season and workout methods and the "
        "evidence. Your own additions can live in a private article that adds to a product "
        "article and never replaces it. A product update never overwrites your own edits: it "
        "is merged, and a conflict is shown for you to decide.",
    ),
    Item(
        "331-ai-kb-seeds",
        "ai",
        "Knowledge-base articles have a layer: product (the same for every install) or private "
        "(the athlete's own). vibesynergy_kb_upsert takes layer and supplements: a private "
        "article has its own slug and rule ids and names the product article it supplements; "
        "it never replaces a product article or rule. vibesynergy_kb_get shows layer, "
        "supplements, supplemented_by and seed. Keep product text free of anything personal.",
    ),
    Item(
        "335-builder-fewer-days",
        "you",
        "The plan builder asks for fewer days: your swim days and the day of your long run "
        "and long ride. Your training method places the rest, and the brick goes with the "
        "long ride. Choices you made before for the other days are ignored now and named "
        "once; your next Save removes them. In the builder only one section is open at a "
        "time.",
    ),
    Item(
        "335-ai-builder-preferences",
        "ai",
        "vibesynergy_plan_settings_set takes fewer preferences: swim_days, long_run_days "
        "and long_ride_days. run_days, ride_days, the key, brick, test and "
        "open-water days, easy_days, hard_days and every *_time are ignored: sent back "
        "unchanged they stay, a new value is refused, [] removes one. Replies list stored "
        "ones in preferences_unused.",
    ),
    Item(
        "339-builder-choices",
        "you",
        "The plan builder's choices follow from each other: your main race sets the sport, "
        "and only training methods that fit the sport and distance are offered; when a "
        'choice no longer fits, the builder changes it and says why. You can choose "No '
        'race"; it needs a method that works without a race, which is not there yet. You '
        "now pick the days you train instead of the rest days. Strength, mobility and core "
        "are a tick each with the method; how often and on which days, and two sessions on "
        "one day, follow your method. Your earlier choices for those are named once and "
        "removed at your next Save.",
    ),
    Item(
        "339-ai-builder-choices",
        "ai",
        "vibesynergy_plan_settings_set refuses a sport or method that does not fit the main"
        " race (the method's sports, distances and no_race in the knowledge base) and takes"
        " training_days (rest_days is still read and converted). doubles, strength_place, "
        "max_per_day and the frequency and days of mobility and core are no longer used: "
        "sent back unchanged they are ignored, a new value is refused; replies list them in"
        ' preferences_unused. goal {"none": true} means no main race.',
    ),
    Item(
        "340-keep-place",
        "you",
        "When you come back to the portal after using another app, open sections, where you"
        " scrolled and what you typed in the plan builder stay as they were, also when your"
        " phone reloaded the page.",
    ),
    Item(
        "330-put-back",
        "you",
        "A skipped session can be put back: in the calendar's day and under Plan → Week it "
        "shows with Put back, and it returns exactly as it was, with intervals.icu and "
        "Garmin following within minutes. A past day, or a session changed or replaced "
        "since, says why it cannot.",
    ),
    Item(
        "330-ai-put-back",
        "ai",
        "vibesynergy_plan_session_skip with put_back=true puts a skipped session back as it "
        "was before the skip, with the same rights as skipping. Refused with the reason on "
        "a past day or when the session changed or was replaced since.",
    ),
    Item(
        "319-chat-agreed",
        "you",
        'Settings → Sharing → Coach apps has, per app, "May apply plan changes I agreed to in '
        'the chat". A change you said yes to in that chat is carried out at once and shows '
        "under Waiting for you with Undo; what the safety rules hold back still waits for you.",
    ),
    Item(
        "319-ai-chat-agreed",
        "ai",
        "Plan tools take athlete_confirmed with the athlete's words (confirmation) and an "
        "idempotency_key: for an app he allowed, a change he agreed to in the chat applies once "
        "(status applied, change_id, undo). Every proposal answers status waiting with its "
        "proposal_id and link.",
    ),
    Item(
        "295-model-picker",
        "you",
        "Settings → AI coach → Tasks: pick the model from your provider's own list, and choose "
        "per task how much your AI coach reasons. Only the levels the model takes are shown.",
    ),
    Item(
        "291-ai-harness-reasoning",
        "ai",
        "vibesynergy_harness_tasks shows each task's reasoning level next to its provider and "
        "model; vibesynergy_model_runs and the cost report group runs by level.",
    ),
    Item(
        "334-accordion-everywhere",
        "you",
        "On every page, opening a collapsible row closes the others in its set (settings "
        "cards, gear cards, workout details, history lists, the AI coach's log and more), "
        "and a row you open scrolls to the top when its title is out of sight. A closed "
        "row shows a one-line summary after its title.",
    ),
    Item(
        "336-diary-today-search",
        "you",
        "The Diary is now a tab of Today, and you can search it: type a word (also part of a "
        "word) and see the notes and check-in notes that contain it, with the match marked. "
        "Choose a period and the kind of entry; the results open one at a time. Old links to "
        "the Diary keep working.",
    ),
    Item(
        "336-ai-diary-search",
        "ai",
        "vibesynergy_notes takes query: it keeps only the notes and check-in notes that "
        "contain those words (case-insensitive, parts of words). The global search finds "
        "check-in notes too.",
    ),
    Item(
        "327-running-power",
        "you",
        "A run test with running power also gives a running power threshold and its zones, "
        "from your training method. Take it over on Zones & thresholds, also in Garmin and "
        "intervals.icu if you like; each power value says what it was measured with.",
    ),
    Item(
        "327-ai-running-power",
        "ai",
        "vibesynergy_thresholds and vibesynergy_threshold_test include threshold_power for "
        "running (from the KB method's run_test.evaluation.power_pct and [run_power] zones) "
        "with power_source; vibesynergy_coach_threshold_propose takes power_source.",
    ),
    Item(
        "332-limits",
        "you",
        "Health → Complaints has Limits: things you train around for longer, such as exercises "
        "a sensitive joint rules out. Write one in your own words; VibeSynergy shows how it "
        "understood it, a pause of a whole sport waits for your tap, the plan leaves out what it "
        "excludes and says so in the workout, and every change is kept with its plan revision.",
    ),
    Item(
        "332-ai-limits",
        "ai",
        "vibesynergy_limits, vibesynergy_limit_add, vibesynergy_limit_change and "
        "vibesynergy_limit_end keep the athlete's limits as plan tools: the primary AI coach "
        "writes at once, a corrected reading included, named in the history and with undo; an "
        "advisory one proposes, or applies a chat agreement when the app may. Limits are in "
        "vibesynergy_injuries and vibesynergy_coach_state; vibesynergy_limit_from_memory moves "
        "a coach-memory item into a limit word for word.",
    ),
    Item(
        "166-runsynergy-mcp",
        "you",
        "Settings → Sources → RunSynergy has Connect with RunSynergy: sign in with your own "
        "login and two-factor step, and the trainings you join, your Cooper tests and race "
        "results and your messages with the group coach come in. Messages show under Waiting for "
        "you and stay private. The calendar link stays as the fallback, and no training shows "
        "twice.",
    ),
    Item(
        "166-ai-runsynergy-mcp",
        "ai",
        "vibesynergy_day, vibesynergy_plan (runsynergy_trainings) and vibesynergy_calendar "
        "carry the RunSynergy trainings with the athlete's role in each (coach or runner) and "
        "his own results; vibesynergy_day also his messages with the group coach, marked private: "
        "never for public texts.",
    ),
    Item(
        "218-chart-limits",
        "you",
        "Charts colour what crosses a limit: resting heart rate well above your usual, a short "
        "night, low readiness, pain and high blood pressure show in red (or orange for the "
        "milder step) with a triangle or stripes, the limit as a dashed line and its meaning in "
        "the key.",
    ),
    Item(
        "298-portal-signin",
        "you",
        "Approving an AI app now uses your portal login: the same password, link by mail and "
        "second step. Already logged in on that address? Then you only confirm what the app may "
        "do. The separate passphrase is only for an installation without a portal account.",
    ),
    Item(
        "168-start-tiles",
        "you",
        "The start page is calmer: each tile is one row with one line of key figures, such as "
        "your form and its zone. Tap a tile for its details; one is open at a time. The page "
        "opens with today's advice, and the Form tile opens to fitness, fatigue and form.",
    ),
    Item(
        "373-dates",
        "you",
        "Dates read the same everywhere: day-month-year (12-11-2026) and the time as 19:30."
        " Where the day matters, such as a training, a planned session, a message or an "
        "alert, the weekday comes first: short in lists (Thu 12-11-2026 19:30), in full "
        "where there is room.",
    ),
    Item(
        "373-ai-dates",
        "ai",
        "Texts meant for people (notices, mail and push subjects, advice labels, group "
        "training 'when') write dates as dd-mm-yyyy with a short weekday where the day "
        'matters: "Thu 12-11-2026 19:30". Data fields stay ISO.',
    ),
    Item(
        "387-dates-two-digits",
        "you",
        "Dates now always show two digits for the day and the month: 09-12-2026, and with a "
        "weekday Wed 09-12-2026, in the portal, in mail and in push texts.",
    ),
    Item(
        "80-retract",
        "you",
        "On the Coach page you can retract a message with a reason. It leaves the feed and "
        "your AI coach's context, and stays in the history (Show retracted messages), struck "
        "through, with who retracted it and why. You can undo it; nothing is deleted.",
    ),
    Item(
        "80-ai-retract",
        "ai",
        "vibesynergy_coach_retract(entry_id, reason) retracts an entry the app wrote itself: "
        "a new row, nothing deleted. A retracted entry leaves the feed, the brief and the "
        "context and is no run of its task; vibesynergy_coach_entries(include_retracted=true) "
        "lists it with who, when and why.",
    ),
    Item(
        "382-ai-plan-concepts",
        "ai",
        "Concept plans: vibesynergy_plan_concept_open opens a staged plan for a date "
        "range with the athlete's request and choices; vibesynergy_plan_concept_write "
        "takes weeks, targets and sessions in the shapes of revision_tune; "
        "vibesynergy_plan_concept_check runs the plan checks on it as it would be; "
        "vibesynergy_plan_concept is the preview; vibesynergy_plan_concept_submit "
        "applies it as one revision with undo (the primary AI coach with approval_id, "
        "VibeSynergy's own AI coach on the athlete's own comment or reply, an app he "
        "allowed to apply what he agreed to in the chat; agreements and his own sessions "
        "become proposals); "
        "vibesynergy_plan_concept_discard sets it aside. Nothing reaches the plan "
        "before the submit.",
    ),
    Item(
        "83-ai-kb-rules-proposals",
        "ai",
        "vibesynergy_kb_rules gives the text of many active rules in one call (ids, "
        "article or prefix; unknown ids in missing); vibesynergy_kb_proposals lists the "
        "knowledge-base proposals with their status and who decided; each version in "
        "vibesynergy_kb_get names its proposal; "
        "vibesynergy_coach_handbook(include_rule_text=true) adds rule texts.",
    ),
    Item(
        "382-ai-plan-check",
        "ai",
        "vibesynergy_plan_check checks the stored plan, whoever made it, against the plan "
        "builder's invariants: the whole plan, from_week/to_week or one revision_id. Each "
        "finding gives where, what was found, the rule it rests on and a severity (worth a "
        "look, likely a problem); not_checked says what could not be read reliably. The "
        "plan writes and revision_tune return findings for the weeks they touched. "
        "Information only: nothing is refused.",
    ),
    Item(
        "169-update-limit",
        "you",
        'Settings → AI coach has a tick box "Limit updates to n per day", on by default with '
        "10. A number you saved before stays. Untick it and there is no daily limit: only "
        "your monthly budget stops updates, and quick changes still make one update.",
    ),
    Item(
        "169-ai-update-limit",
        "ai",
        "vibesynergy_coach_state has update_limit (limited, max_runs, runs_today): the "
        "athlete's daily limit on automatic advice updates. limited=false means no daily "
        "limit; only the monthly budget stops updates.",
    ),
    Item(
        "296-period-picker",
        "you",
        "Every page with charts now chooses its period the same way, with the picker the "
        "Health pages had: the same choices, from 7 days to all time or your own dates. "
        "Training → Form and Performance use it too, one choice for all charts on the page, "
        "and each page remembers what you chose last.",
    ),
    Item(
        "382-chat",
        "you",
        "Chat with your AI coach from every page: the speech-bubble button at the top "
        "opens it. Ask about your training, your plan or how you feel; what you ask it to "
        "change is done at once and shows an Undo. What you type stays until you send it, "
        "the answer comes in as it is written, and each answer shows what it cost.",
    ),
    Item(
        "382-ai-chat-history",
        "ai",
        "vibesynergy_chat_history reads the athlete's chat with the AI coach in "
        "VibeSynergy: the rolling summary and a page of messages with what each answer "
        "did and its undo.",
    ),
    Item(
        "382-plan-in-chat",
        "you",
        "Make my plan in the chat: on the plan builder page, say what you want and check "
        "a few prefilled choices. Your AI coach makes a concept plan with you and shows "
        "what changes; Carry out applies it with an Undo, Draft keeps it for later. "
        "The old builder stays.",
    ),
    Item(
        "382-ai-plan-in-chat",
        "ai",
        "While the athlete makes a plan in the chat, the AI coach writes a concept "
        "(vibesynergy_plan_concept_open, _write, _check) and shows it; the athlete "
        "applies it himself in the portal. No new MCP tools.",
    ),
    Item(
        "382-chat-sessions",
        "you",
        "Start separate conversations with your AI coach under Coach → Conversations, next to"
        " the main chat; the main chat knows what you discussed there.",
    ),
    Item(
        "382-ai-chat-sessions",
        "ai",
        "vibesynergy_chat_history takes a session_id for an extra session and lists every "
        "session with list_sessions.",
    ),
    Item(
        "325-closing-line",
        "you",
        "Every text VibeSynergy publishes on Strava or Garmin now ends with a link to "
        "VibeSynergy and its slogan, in English. It cannot be switched off or changed, so "
        "the opening and closing line settings are gone. Texts already published change at "
        "their next publication; restoring your own text removes the block with the line.",
    ),
    Item(
        "325-ai-closing-line",
        "ai",
        "Published activity blocks end with a fixed closing line (product link and slogan). "
        "vibesynergy_activity_publication_preview and vibesynergy_activity_publish show it in "
        "the text; the publication opener and closer settings are removed.",
    ),
    Item(
        "287-stay-fit",
        "you",
        'With "No race" the plan builder now offers Stay fit: varied training over one or '
        "more sports, mostly easy with one harder session a week, strength twice a week "
        "and mobility, in blocks of three or four weeks with a new theme each, without a "
        "peak. Ask the AI coach in the chat to make the plan.",
    ),
    Item(
        "287-ai-stay-fit",
        "ai",
        "The knowledge base has method-stayfit (no_race = true) and evidence-stay-fit with "
        "the rules FIT-1 to FIT-8: how to plan without a goal race (weekly structures for 3 "
        "to 7 days and several sports, themed blocks, strength and mobility, progress "
        "without a race, moving to a race method). Read them with vibesynergy_kb_get or "
        "vibesynergy_kb_rules.",
    ),
    Item(
        "399-sign-in",
        "you",
        "Your AI coach can run on your own plan with a provider instead of an API key, where "
        "the provider allows it: Settings → AI coach → AI providers → Sign in. Runs on it show "
        "as included in your plan, and Unlink ends it.",
    ),
    Item(
        "300-exercise-library",
        "you",
        "Every exercise in a strength, core or mobility workout now opens to its explanation:"
        " the main point, how to do it, common mistakes, an easier and a harder version, and "
        "when to take care. Tap the exercise name in the workout.",
    ),
    Item(
        "300-ai-exercise-library",
        "ai",
        "vibesynergy_exercises(exercise=...) returns an exercise's library entry in Dutch and"
        " English (steps, cue, mistakes, easier and harder version, when to take care), found"
        " by id, name or Garmin code; without it, it lists the library. The library is the "
        "knowledge-base articles exercises-strength, -core, -mobility and -activation.",
    ),
    Item(
        "405-passkeys",
        "you",
        "You can log in with a passkey: Face ID, a fingerprint or your device's PIN. Add one "
        "in Settings → Account; it replaces the second step, and your password keeps working.",
    ),
    Item(
        "417-plan-form",
        "you",
        "Making a plan is now one form: your choices in short groups, then a small field for "
        "anything you want to add, then one button. A choice that does not fit what you chose "
        "before is greyed with the reason, and one that no longer fits is cleared with a note.",
    ),
    Item(
        "433-plan-form-settings",
        "you",
        "Building a plan is now one form with your plan settings in it too: test weeks, rhythm "
        "and taper, fixed moments, preferences and other races, filled in with what you "
        "saved. They go with Make my plan and are saved when you apply the plan.",
    ),
    Item(
        "300-exercise-pictures",
        "you",
        "Many exercise explanations now show a drawing of the start and end position, with "
        "who made it and its licence. With more than one picture set installed, choose one "
        "under Settings, System.",
    ),
    Item(
        "ai-list-providers",
        "you",
        "Settings → AI coach now lists six AI providers in one fixed order, and one more of "
        "them takes a sign-in with your account. Every task has its own model again, from a "
        "dropdown of the provider's current list, with its thinking level and a "
        "recommendation; the chat has its own lines for the plan and the summary.",
    ),
    Item(
        "422-update-waits",
        "you",
        "An update waits until your AI coach has finished an answer or report. If the app "
        "restarts anyway, what your AI coach made is kept, the chat says so, and a plan you "
        "asked for goes on by itself.",
    ),
    Item(
        "425-runsynergy-events",
        "you",
        "RunSynergy trainings now appear as events by themselves, with their workout. Tick "
        "whether you are a coach, an athlete or both under Settings → Sources → RunSynergy. A "
        "change or cancellation in RunSynergy follows; what you change yourself stays.",
    ),
    Item(
        "424-events-part2",
        "you",
        "Your fixed moments are now repeating events under Races and events, each with its "
        "workout; one Undo takes that back. A race you add, change or delete saves at once and "
        "no longer rebuilds your plan: let the AI coach adjust only the weeks around it.",
    ),
    Item(
        "424-ai-events-part2",
        "ai",
        "A race add, change or delete no longer rebuilds the plan: revise only its taper and "
        "recovery weeks through a plan concept when the athlete asks. Fixed moments are "
        "repeating events; vibesynergy_plan_settings_set no longer takes fixed.",
    ),
    Item(
        "424-calendar-list",
        "you",
        "Calendar → Overview now lists the month or week you look at, day by day, and Today "
        "scrolls to today. Plan → Week is gone: its week text and the watch check are on top "
        "of the calendar's week view. Plan against done is under Training.",
    ),
    Item(
        "382-session-chat",
        "you",
        "Move, swap or skip a planned session with your AI coach in the chat. "
        "Each change has Undo.",
    ),
    Item(
        "382-activity-chat",
        "you",
        "Talk over a completed activity with your AI coach and adjust your coming sessions.",
    ),
    Item(
        "382-week-chat",
        "you",
        "Look back on your week with your AI coach, and adjust the coming week with Undo.",
    ),
    Item(
        "382-threshold-chat",
        "you",
        "Plan a threshold test with your AI coach and find it in your plan, with Undo.",
    ),
    Item(
        "382-diary-chat",
        "you",
        "Talk over a diary note with your AI coach and adjust the coming days with Undo.",
    ),
    Item(
        "382-race-chat",
        "you",
        "Adjust your plan to a race change with your AI coach, with Undo.",
    ),
    Item(
        "331-kb-section",
        "you",
        "Browse the knowledge base under More: methods, workouts, articles, rules, sources "
        "and changes, with search.",
    ),
    Item(
        "331-kb-notes-custom",
        "you",
        "Add notes to knowledge base articles and write your own custom articles, "
        "or ask your AI coach to draft one.",
    ),
    Item(
        "463-activities-phone",
        "you",
        "Activities on a phone is a list of cards with one search box and sport chips instead "
        "of a clipped table, and the Training and Coach tabs no longer cut off their last names.",
    ),
    Item(
        "463-today-ahead",
        "you",
        "Today now has one Ahead tile for the week and what comes after it, and the repeated "
        "advice card is gone from Coach → Messages. Today's numbers (steps, stress, timeline) "
        "are under Health → Recovery & sleep.",
    ),
    Item(
        "463-calendar-phone",
        "you",
        "The calendar week on a phone now shows the first day on the first screen: the "
        "status is one short line, and plan against done sits in one closed row below the days.",
    ),
    Item(
        "463-today-say",
        "you",
        'On Today you now say what happened in one box, with chips for "I\'m ill" and '
        '"Something hurts": your AI coach drafts a note with tags or a complaint for you to '
        "check and save with one tap. Without an AI coach you fill in the fields yourself.",
    ),
    Item(
        "559-garmin-sync",
        "you",
        "Send the activities Garmin is missing to Garmin: one switch under Settings → "
        "Publishing and sync, for every activity from your other services after you "
        "switch it on.",
    ),
    Item(
        "463-zones-use-this",
        "you",
        'Zones & thresholds now offer what your data shows with one tap: "Use this" for a '
        "maximum heart rate (the highest of the last 12 months) and for the heart rates under "
        "About you, with Undo. What Garmin and intervals.icu hold sits behind one line, "
        '"Differs from your watch".',
    ),
    Item(
        "463-rpe-chips",
        "you",
        "After a session, RPE and Feel are chips you tap, not a list of ten. When your watch "
        "gave no value, VibeSynergy suggests one from your heart rate, the length of the "
        "session and the plan; a suggestion is marked with a star and only counts once you "
        "tap it.",
    ),
    Item(
        "463-quick-add",
        "you",
        "Quick add now starts with one line: say what you did or plan, and your AI coach "
        "fills in a card to check and save. The plain buttons stay below it.",
    ),
    Item(
        "463-coach-settings",
        "you",
        "Settings → AI coach is one page. Say in a sentence how you want your AI coach and it "
        "shows what would change, with the cost; one tap applies it, and each change has its "
        "own Undo. Your AI coach, Tasks, Limits and provider and Advanced are closed rows with a "
        "one-line summary. Your notes stay under Coach → Memory.",
    ),
    Item(
        "463-diary",
        "you",
        "Today → Diary starts with one box: say what happened, and your AI coach fills in the "
        "tags on a card to check and save, with Undo for the tags. Below it is the feed of "
        "each day: your workouts, notes and check-ins. Searching is under More → Search.",
    ),
    Item(
        "443-workouts",
        "you",
        "Training has a new tab, Workouts: every ready workout per sport with how long it "
        "takes, and your own with a small icon. Open one to see its steps and repeat blocks, "
        "copy it into your own, or use it on a date.",
    ),
    Item(
        "443-own-workouts",
        "ai",
        "vibesynergy_workout_library also lists the athlete's own workouts (own:<slug>, "
        "private knowledge-base articles of topic custom-workout) and the sport profiles of "
        "the workout method.",
    ),
    Item(
        "443-edit-workouts",
        "you",
        "You can change your own workouts: name, what it is for, sport, steps and repeat "
        "blocks, with a preview of the result and an Undo. A workout on a date can be kept in "
        'your library with "Save to library" on its sheet.',
    ),
    Item(
        "443-own-workout-template",
        "ai",
        "vibesynergy_plan_session_set takes an own workout (template_id own:<slug>) as "
        "template, like a ready workout.",
    ),
    Item(
        "443-build-from-parts",
        "you",
        "Make a new workout in Training → Workouts, or edit your own, and add steps and "
        "repeat blocks from other workouts.",
    ),
    Item(
        "443-coach-workout",
        "you",
        "Ask your AI coach in Training → Workouts for a workout, or for a shorter, easier or "
        "other-sport version of one: it is saved in your library with an Undo.",
    ),
    Item(
        "665-texts-chat",
        "you",
        "Let your AI coach write the name and public text of an activity, with Undo; a "
        "published one you see first.",
    ),
    Item(
        "125-economy-ability",
        "you",
        "Garmin's running economy and the three scores of its cycling ability are now "
        "measurements you can follow over time, from the day Garmin set them.",
    ),
    Item(
        "125-ai-economy-ability",
        "ai",
        "New Garmin metric ids in vibesynergy_catalog, vibesynergy_series and "
        "vibesynergy_day: fitness.running_economy (ml/kg/km, lower is better) and "
        "fitness.cycling_ability.aerobic_endurance, .aerobic_capacity and .anaerobic_capacity "
        "(score).",
    ),
    Item(
        "125-readiness-parts",
        "you",
        "Recovery & sleep shows what makes up this morning's readiness. After a badly "
        "measured night only the parts from that night drop out; recovery time, training load "
        "and stress still count.",
    ),
    Item(
        "125-ai-readiness-parts",
        "ai",
        "vibesynergy_today has readiness_parts: Garmin's morning readiness with its parts, "
        "and per part whether it counts after a badly measured night.",
    ),
    Item(
        "125-activity-efforts",
        "you",
        "An activity's page has a closed row Best efforts: a run's fastest time per distance, "
        "and the best average power per duration when the activity has power.",
    ),
)

VERSION = RELEASES[0].version
FIRST = "0.1.0-beta.0.1"
DASH = "\u2013"  # the en dash of the CHANGELOG headings
MARKER = "    # The next release goes below this line.\n"
_BETA = re.compile(r"^(\d+)\.(\d+)\.(\d+)-beta\.(\d+)\.(\d+)$")
_FINAL = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def version_key(version: str) -> tuple[int, ...]:
    """Sort order: 0.1.0-beta.0.1 < 0.1.0-beta.0.2 < 0.1.0-beta.1.1 < 0.1.0 < 0.1.1."""
    if m := _BETA.match(version):
        major, minor, patch, line, number = map(int, m.groups())
        return (major, minor, patch, 0, line, number)
    if m := _FINAL.match(version):
        major, minor, patch = map(int, m.groups())
        return (major, minor, patch, 1, 0, 0)
    raise ValueError(f"not a VibeSynergy version: {version!r}")


def next_version(version: str | None) -> str:
    """The number after ``version``: one more on the last number (a beta's count, or the
    patch of a version out of beta)."""
    if not version:
        return FIRST
    if m := _BETA.match(version):
        *head, number = m.groups()
        return f"{head[0]}.{head[1]}.{head[2]}-beta.{head[3]}.{int(number) + 1}"
    if m := _FINAL.match(version):
        major, minor, patch = m.groups()
        return f"{major}.{minor}.{int(patch) + 1}"
    raise ValueError(f"not a VibeSynergy version: {version!r}")


def items_of(release: Release, audience: str | None = None) -> list[Item]:
    by_id = {item.id: item for item in ITEMS}
    found = [by_id[i] for i in release.items if i in by_id]
    return [item for item in found if audience is None or item.audience == audience]


def unreleased() -> list[Item]:
    """Items no release has yet: what the next release will carry."""
    taken = {i for release in RELEASES for i in release.items}
    return [item for item in ITEMS if item.id not in taken]


def history(audience: str | None = None) -> list[tuple[Release, list[Item]]]:
    """Every release with items (for ``audience``), newest first."""
    return [(r, found) for r in RELEASES if (found := items_of(r, audience))]


def unseen(seen: str | None, joined: date | None, audience: str = "you"):
    """Releases with items the account did not see yet: newer than ``seen`` (the last version
    it saw) and made after the account was created (a new account gets no old news)."""
    out = []
    for release, found in history(audience):
        if seen and version_key(release.version) <= version_key(seen):
            continue
        if joined and release.day <= joined:
            continue
        out.append((release, found))
    return out


def as_dict(release: Release, found: list[Item]) -> dict:
    return {
        "version": release.version,
        "date": release.day.isoformat(),
        "items": [{"id": item.id, "audience": item.audience, "text": item.text} for item in found],
    }


# --- making a release (vibesynergy.cut_release runs these on a fresh checkout of main) --------


def release_source(version: str, day: date, ids: list[str]) -> str:
    """The new entry of RELEASES, formatted as ``ruff format`` leaves it."""
    when = f"date({day.year}, {day.month}, {day.day})"
    if not ids:
        return f'    Release("{version}", {when}),\n'
    inner = f'"{ids[0]}",' if len(ids) == 1 else ", ".join(f'"{i}"' for i in ids)
    one = f'    Release("{version}", {when}, ({inner})),\n'
    if len(one) <= 101:  # 100 characters and the newline
        return one
    lines = "".join(f'            "{i}",\n' for i in ids)
    head = f'    Release(\n        "{version}",\n        {when},\n'
    return f"{head}        (\n{lines}        ),\n    ),\n"


def stamp_source(text: str, version: str, day: date, ids: list[str]) -> str:
    """releases.py with the new release on top of RELEASES."""
    if MARKER not in text:
        raise ValueError("releases.py lost the line that marks where the next release goes")
    return text.replace(MARKER, MARKER + release_source(version, day, ids), 1)


def stamp_changelog(text: str, version: str, day: date, waiting: Sequence[str] = ()) -> str:
    """CHANGELOG.md with ``## Unreleased`` renamed to the version and date, and a new empty
    ``## Unreleased`` above it for the next pull requests. ``waiting`` holds the texts of
    the files in ``changelog.d/``: their lines follow the ones that were under Unreleased. A
    release without lines (only changes behind the scenes) says so."""
    heading = "## Unreleased\n"
    found = re.search(f"^{heading}", text, re.MULTILINE)
    if not found:
        raise ValueError("CHANGELOG.md has no '## Unreleased' section")
    before, after = text[: found.start()], text[found.end() :]
    older = re.search(r"^## ", after, re.MULTILINE)
    cut = older.start() if older else len(after)
    parts = [part.strip("\n") for part in (after[:cut], *waiting)]
    lines = "\n".join(part for part in parts if part.strip()) or "Small fixes behind the scenes."
    rest = f"\n{after[cut:]}" if older else ""
    return f"{before}{heading}\n## {version} {DASH} {format_user_date(day)}\n\n{lines}\n{rest}"
