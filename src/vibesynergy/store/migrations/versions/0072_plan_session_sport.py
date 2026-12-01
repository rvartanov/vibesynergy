"""One sport vocabulary in the plan (#232): ``plan_session.sport`` as intervals.icu's type.

Sessions were saved with ``running``, ``ride`` or ``strength``; intervals.icu refused those
types, so the sessions had no copy there. Each known spelling becomes the type (``Run``,
``Ride``, ``WeightTraining``, ...), the same table as ``query/sport_types`` at the time of
writing. A value it does not know stays as it is. The mirror sees the changed sport and
copies those sessions again.

Revision ID: 0072
Revises: 0071
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None

log = logging.getLogger("vibesynergy.store.migrations")

TYPES = (
    "Run",
    "TrailRun",
    "VirtualRun",
    "Ride",
    "VirtualRide",
    "MountainBikeRide",
    "GravelRide",
    "Swim",
    "OpenWaterSwim",
    "WeightTraining",
    "Workout",
    "Walk",
    "Hike",
    "Yoga",
    "Rowing",
    "NordicSki",
    "Other",
)
ALIASES = {
    "running": "Run",
    "jog": "Run",
    "jogging": "Run",
    "hardlopen": "Run",
    "trail": "TrailRun",
    "trailrunning": "TrailRun",
    "treadmill": "VirtualRun",
    "treadmillrunning": "VirtualRun",
    "cycling": "Ride",
    "bike": "Ride",
    "biking": "Ride",
    "roadcycling": "Ride",
    "roadbike": "Ride",
    "fietsen": "Ride",
    "virtualcycling": "VirtualRide",
    "indoorcycling": "VirtualRide",
    "indoorride": "VirtualRide",
    "zwift": "VirtualRide",
    "mtb": "MountainBikeRide",
    "mountainbike": "MountainBikeRide",
    "mountainbiking": "MountainBikeRide",
    "gravel": "GravelRide",
    "gravelcycling": "GravelRide",
    "swimming": "Swim",
    "zwemmen": "Swim",
    "poolswim": "Swim",
    "lapswimming": "Swim",
    "openwater": "OpenWaterSwim",
    "openwaterswimming": "OpenWaterSwim",
    "strength": "WeightTraining",
    "strengthtraining": "WeightTraining",
    "weight": "WeightTraining",
    "weights": "WeightTraining",
    "kracht": "WeightTraining",
    "krachttraining": "WeightTraining",
    "walking": "Walk",
    "wandelen": "Walk",
    "hiking": "Hike",
    "rowing": "Rowing",
    "row": "Rowing",
    "roeien": "Rowing",
    "crosscountryskiing": "NordicSki",
}


def _key(value: str) -> str:
    return "".join(ch for ch in value.casefold() if ch not in " -_")


LOOKUP = {**{_key(t): t for t in TYPES}, **ALIASES}


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT DISTINCT sport FROM plan_session WHERE sport IS NOT NULL")
    ).all()
    fixed = 0
    for (sport,) in rows:
        found = LOOKUP.get(_key(sport))
        if found and found != sport:
            fixed += bind.execute(
                sa.text("UPDATE plan_session SET sport = :new WHERE sport = :old"),
                {"new": found, "old": sport},
            ).rowcount
        elif not found:
            log.warning("plan_session: sport %r is not an intervals.icu type; left as it is", sport)
    if fixed:
        log.info("plan_session: %d sessions got intervals.icu's sport type", fixed)


def downgrade() -> None:
    # The old spellings were mistakes; nothing to put back.
    pass
