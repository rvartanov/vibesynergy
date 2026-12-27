"""Read-only public annotation block from Garmin statistics (Strava's own figures when the
activity has no Garmin figures, the activity's own basics when it has neither: one block,
under the same label, with whatever there is).

The block is statistics only. Weather and a quote are added by the publication plugins.
This module does not contact a provider, require a saved assessment, authorize publication,
adopt existing markers, or modify a human-written description.
"""

from __future__ import annotations

from vibesynergy import ai_view
from vibesynergy.core.config import current_publication
from vibesynergy.core.localisation import for_settings
from vibesynergy.query import coach, evidence, publication_format, publication_insight

FORMAT_VERSION = 2


def insight(rt, activity_id: str) -> dict:
    """The coach's current public insight for the activity, for showing beside a blocked
    block: ``{"state": "present", "entry_id", "text"}`` or ``{"state": "missing"}``."""
    try:
        found = publication_insight.for_activity(rt.engine, activity_id)
    except (LookupError, ValueError):
        found = None
    if not found:
        return {"state": "missing"}
    return {"state": "present", "entry_id": found["entry_id"], "text": found["text"]}


def preview(rt, activity_id: str, *, language: str = "en") -> dict:
    if language not in publication_format.LABELS:
        raise ValueError("Supported annotation languages: en, nl")
    active_profile = coach.profile_binding(coach.snapshot(rt.engine, raw=rt.raw))
    result = {
        "assessment_state": None,
        "state": "blocked",
        "block": None,
        "publication_available": False,
        "publication_authorized": False,
        "plugins": {"quote": "off", "weather": "off"},
        "limitations": [
            "Preview of an additional block only; no existing description is changed.",
            "Live account, target, scopes, ownership and human-text checks are still required.",
            "No delivery ledger or publisher is enabled by this preview.",
        ],
        "active_profile": active_profile,
        "needs_revision": False,
    }
    # Only whitelisted Garmin numbers, formatted deterministically; never freeform text.
    fields = publication_format.garmin_fields(rt, activity_id)
    scale = for_settings(rt.settings).temperature
    stats = publication_format.stats_lines(fields, language, temperature=scale)
    source = "garmin"
    if not stats:
        # No Garmin figures: no Garmin copy, or one an indoor app (MyWhoosh, Zwift) uploaded
        # to Garmin Connect without them. Strava's own figures, then the activity's basics;
        # a workout from another source is published all the same.
        fields = publication_format.strava_fields(rt, activity_id)
        stats = publication_format.strava_stats_lines(fields, language, temperature=scale)
        source = "strava"
    if not stats:
        fields = publication_format.activity_fields(rt, activity_id)
        stats = publication_format.activity_stats_lines(fields, language)
        # The basics can be filled from Strava's copy: then they are Strava's figures too.
        own = publication_format.activity_fields(ai_view.runtime(rt), activity_id)
        source = "activity" if own == fields else "strava"
        fields = {k: v for k, v in fields.items() if k != "sport"}
    if not stats:
        # The coach's public sentence still shows on the workout page, with the reason (#146).
        return {**result, "reason": "no_public_statistics", "insight": insight(rt, activity_id)}
    labels = publication_format.section_labels(
        current_publication(rt.settings.config_path), language
    )
    block = publication_format.compose(
        insight=None,
        stats=stats,
        weather=None,
        quote=None,
        language=language,
        labels=labels,
    )
    valid = publication_format.clean(fields)
    return {
        **result,
        "state": "preview",
        "stats_source": source,
        "block": block,
        "stats": stats,
        "statistics": valid,
        "assessment_id": None,
        "input_version": None,
        "profile_version": active_profile.get("profile_version"),
        "active_profile": active_profile,
        "bound_versions": {},
        "needs_revision": False,
        "preview_version": evidence.digest(
            {"format": FORMAT_VERSION, "language": language, "block": block}
        ),
        "language": language,
    }
