"""The plan site's own words: goals, ways of training, workouts and terms, for a reader who
knows no training language. English here; the Dutch is in the catalogue (``i18n``).

These are names and explanations, never values: how long, how hard and how often comes from
the knowledge base. No names of books, writers or brands.
"""

from __future__ import annotations

from typing import NamedTuple

# (sport, goal) -> its name, and the title of a plan for it.
GOALS = {
    ("run", "5k"): ("5 km", "Your plan for the 5 km"),
    ("run", "10k"): ("10 km", "Your plan for the 10 km"),
    ("run", "15k"): ("15 km", "Your plan for the 15 km"),
    ("run", "10mi"): ("10 miles", "Your plan for the 10 miles"),
    ("run", "half"): ("Half marathon", "Your plan for the half marathon"),
    ("run", "marathon"): ("Marathon", "Your plan for the marathon"),
    ("run", "ultra"): ("Ultra run", ""),
    ("run", "fit"): ("Stay fit", "Your running plan to stay fit"),
    ("run", "base"): ("Build a base", "Your running plan to build a base"),
    ("ride", "time_trial"): ("Time trial", "Your plan for the time trial"),
    ("ride", "road_race"): ("Road race", "Your plan for the road race"),
    ("ride", "gran_fondo"): ("Gran fondo", "Your plan for the gran fondo"),
    ("ride", "fit"): ("Stay fit", "Your cycling plan to stay fit"),
    ("ride", "base"): ("Build a base", "Your cycling plan to build a base"),
    ("swim", "750m"): ("750 m", "Your plan for the 750 m swim"),
    ("swim", "1500m"): ("1500 m", "Your plan for the 1500 m swim"),
    ("swim", "3800m"): ("3800 m", "Your plan for the 3800 m swim"),
    ("swim", "5k"): ("5 km", "Your plan for the 5 km swim"),
    ("swim", "fit"): ("Stay fit", "Your swimming plan to stay fit"),
    ("swim", "base"): ("Build a base", "Your swimming plan to build a base"),
    ("triathlon", "super_sprint"): ("Super sprint triathlon", ""),
    ("triathlon", "sprint"): ("Sprint triathlon", "Your plan for the sprint triathlon"),
    ("triathlon", "olympic"): ("Olympic triathlon", "Your plan for the Olympic triathlon"),
    ("triathlon", "middle"): ("Half triathlon", "Your plan for the half triathlon"),
    ("triathlon", "full"): ("Full triathlon", "Your plan for the full triathlon"),
}

# Method id -> an ordinary name and what it is.
METHODS = {
    "pyramidal": (
        "Easy and brisk",
        "Mostly easy, some of it around your threshold and a little above it.",
    ),
    "8020": (
        "Easy with a fixed share",
        "About 80% of your time easy, the rest at your threshold or above it.",
    ),
    "polarised": ("Very easy or very hard", "Almost nothing in between."),
    "friel": (
        "Step by step to your race",
        "First a wide base, then more and more work like that of your race.",
    ),
    "coggan": (
        "Around your threshold",
        "Much easy riding, with longer blocks just below and at your threshold.",
    ),
    "css": (
        "At your own threshold pace",
        "Technique and easy swimming, with repeats at the pace you can hold for a long time.",
    ),
    "stayfit": ("Keeping fit", "Mostly easy, with one brisk workout in most weeks."),
}

SPORTS = {
    "run": "Running",
    "ride": "Cycling",
    "swim": "Swimming",
    "strength": "Strength",
    "core": "Core training",
    "mobility": "Mobility training",
    "triathlon": "Triathlon",
}
PHASES = {
    "base": "Base",
    "build": "Build-up",
    "peak": "Peak",
    "taper": "Taper",
    "race": "Race week",
}
KINDS = {
    "load": "Training week",
    "recovery": "Recovery week",
    "taper": "Taper",
    "race": "Race week",
}
MEASURES = {"heart_rate": "Heart rate", "pace": "Pace", "power": "Power", "feel": "Feel"}
THRESHOLDS = {
    "heart_rate": "Threshold heart rate",
    "pace": "Threshold pace",
    "power": "Threshold power",
}


class Workout(NamedTuple):
    """What a workout is called, without its numbers, and why it is in the plan."""

    name: str
    why: str


WORKOUTS = {
    "run_easy": Workout(
        "Short easy run",
        "Easy running is the base of your plan: much practice, little fatigue.",
    ),
    "run_long": Workout(
        "Long easy run", "You practise being on your way for long, a little further each time."
    ),
    "run_long_race": Workout(
        "Long run with race pace", "You learn to run your race pace on tired legs."
    ),
    "run_race_blocks": Workout(
        "Running at race pace", "You keep the feel of your race pace without getting tired."
    ),
    "run_strides": Workout(
        "Easy run with short accelerations",
        "You practise running fast and relaxed, and it does not become a hard day.",
    ),
    "run_tempo_blocks": Workout(
        "Brisk blocks", "You get used to running faster, just below your threshold."
    ),
    "run_threshold": Workout(
        "Threshold intervals",
        "You run many minutes around your threshold. The short breaks keep the fatigue low.",
    ),
    "run_vo2": Workout(
        "Short hard intervals",
        "You train how much oxygen your body can use (VO2max), with a break after every block.",
    ),
    "run_long_intervals": Workout(
        "Long hard intervals",
        "You work above your threshold, long enough to gain much from it.",
    ),
    "run_test": Workout(
        "Running test",
        "It shows where your threshold lies now. Make your plan again with the result.",
    ),
    "run_brick": Workout(
        "Run right after the bike", "You get used to running on legs that have just cycled."
    ),
    "run_brick_race": Workout(
        "Run at race pace right after the bike",
        "You learn to find your race pace on legs that have just cycled.",
    ),
    "ride_endurance": Workout(
        "Easy ride", "Easy riding is the base of your plan: much practice, little fatigue."
    ),
    "ride_long": Workout(
        "Long easy ride", "You get used to hours in the saddle and learn to eat and drink."
    ),
    "ride_long_race": Workout(
        "Long ride with race pace", "You learn to ride your race pace on tired legs."
    ),
    "ride_to_run": Workout(
        "Long ride, then a run", "You learn to run on legs that have cycled for long."
    ),
    "ride_brick": Workout(
        "Long ride with race pace, then a run",
        "You rehearse the race: the pace, eating and drinking, and running after the bike.",
    ),
    "ride_force": Workout(
        "Strength on the bike", "You press harder on the pedals with slow turns, for strong legs."
    ),
    "ride_tempo": Workout(
        "Brisk blocks on the bike", "You learn to keep up a brisk pace for longer."
    ),
    "ride_sweetspot": Workout(
        "Long firm blocks on the bike",
        "You ride just below your threshold: much gain for a fatigue you can bear.",
    ),
    "ride_threshold": Workout(
        "Threshold blocks on the bike",
        "You ride many minutes around your threshold, so that you can hold it for longer.",
    ),
    "ride_vo2": Workout(
        "Short hard intervals on the bike",
        "You train how much oxygen your body can use (VO2max), with a break after every block.",
    ),
    "ride_race_blocks": Workout(
        "Riding at race pace", "You keep the feel of your race pace without getting tired."
    ),
    "ride_ftp_test": Workout(
        "Cycling test",
        "It shows where your threshold lies now. Make your plan again with the result.",
    ),
    "swim_technique": Workout(
        "Swimming: technique", "With a better stroke you go faster for the same effort."
    ),
    "swim_long": Workout(
        "Swimming: long blocks", "You build up to long distances, at an even pace."
    ),
    "swim_continuous": Workout(
        "Swimming: without a stop", "You get used to swimming on without a wall or a break."
    ),
    "swim_steady": Workout(
        "Swimming: brisk blocks", "You learn to keep up a brisk pace, just below your threshold."
    ),
    "swim_css": Workout(
        "Swimming: threshold pace",
        "You swim many metres around your threshold. The short breaks keep the fatigue low.",
    ),
    "swim_race": Workout("Swimming: race pace", "You learn to swim the pace of your race."),
    "swim_css_test": Workout(
        "Swimming test",
        "It shows where your threshold lies now. Make your plan again with the result.",
    ),
    "strength_aa": Workout(
        "Strength: tendons and technique",
        "Your tendons get used to strength training and you learn to do the exercises well.",
    ),
    "strength_mt_a": Workout(
        "Strength: the squat", "The step to heavier training, with the squat as the main exercise."
    ),
    "strength_mt_b": Workout(
        "Strength: the hips", "The step to heavier training, with the weight on your hips."
    ),
    "strength_ms": Workout(
        "Strength: heavy", "Heavy weights and few repetitions make you stronger."
    ),
    "strength_sm": Workout(
        "Strength: keeping it up", "You keep the strength you have built, in little time."
    ),
    "core_runner": Workout(
        "Core: for runners", "A strong trunk keeps you running upright, also when you tire."
    ),
    "core_hip_stability": Workout(
        "Core: steady hips", "Strong glutes keep your hips and knees steady with every step."
    ),
    "core_anti_rotation": Workout(
        "Core: not twisting along",
        "You learn to hold your trunk still while your arms and legs move.",
    ),
    "core_swimmer": Workout(
        "Core: for swimmers", "A firm trunk and steady shoulders help you lie high in the water."
    ),
    "mobility_hips": Workout(
        "Mobility: hips and hamstrings", "Supple hips make it easier to take a free stride."
    ),
    "mobility_ankle": Workout(
        "Mobility: ankles and calves", "Supple ankles and calves help you to push off."
    ),
    "mobility_thoracic": Workout(
        "Mobility: upper back and shoulders",
        "You keep the room to turn and reach, for swimming and an easy position on the bike.",
    ),
    "mobility_general": Workout(
        "Mobility: the whole body", "A short round that keeps your whole body supple."
    ),
}

# What to do in a step, by the effort a template gives it (``plan_templates.EFFORT``).
RACE_PACE = "race pace"
STEPS = {
    "race": RACE_PACE,
    "strides": "accelerate: smooth and fast",
    "test": "all out, evenly paced",
}
EASY = {
    "warmup": {
        "run": "easy running to get warm",
        "ride": "easy riding to get warm",
        "swim": "easy swimming to get warm",
    },
    "cooldown": {
        "run": "easy running to finish",
        "ride": "easy riding to finish",
        "swim": "easy swimming to finish",
    },
    "recovery": {
        "run": "easy jog",
        "ride": "pedal lightly",
        "swim": "swim very lightly",
    },
    "work": {"run": "run easily", "ride": "ride easily", "swim": "swim easily"},
}

# Term -> (its name, what it means).
GLOSSARY = {
    "load": (
        "Load",
        "How long and how hard together. An easy hour counts for less than a hard hour.",
    ),
    "feel": (
        "Feel from 1 to 10",
        "How hard it feels: 1 is almost nothing, 10 is all you have.",
    ),
    "threshold": (
        "Threshold",
        "The effort you can hold for about an hour. Above it you tire quickly.",
    ),
    "strides": (
        "Acceleration",
        "A short stretch in which you run smoothly and fast, without sprinting.",
    ),
    "intervals": ("Intervals", "Hard or brisk blocks with an easy break after each one."),
    "vo2": (
        "VO2max",
        "The most oxygen your body can use. It rises with short and hard blocks.",
    ),
    "race_pace": ("Race pace", "The pace you can hold for the whole race."),
    "brick": ("Run after the bike", "Two workouts in a row, as in a triathlon."),
    "key": (
        "Key workout",
        "The most important workouts of a week. Skip another one rather than these.",
    ),
    "heavy_long": (
        "Hard long workout",
        "A long workout with blocks at race pace. Take it easy the day after.",
    ),
    "recovery": (
        "Recovery week",
        "A lighter week, in which your body grows stronger from the weeks before.",
    ),
    "taper": ("Taper", "You train less in the last weeks, so that you start fresh."),
}

# Words of the app's own cues that a visitor does not know, per language: (what, instead), in
# this order. What is left must be free of them (``tests/test_plan_site_view.py``).
PLAINER = {
    "nl": (
        (r"(?:Licht|Middel|Zwaar) = [^.:;]*(?:[.:;]\s*|$)", ""),
        (r"\(?RPE \d+(?:-\d+)?\)?[:;,]?\s*", ""),
        (r"Eerste (\d+)' rustig inlopen", r"Eerst \1 minuten rustig inlopen"),
        (
            r"Alleen bij goed herstel(; anders duurloop)?",
            "Doe dit alleen als je goed hersteld bent",
        ),
        (r"nooit tot falen", "stop altijd voordat het niet meer lukt"),
        (r"gelijkmatig Z2", "gelijkmatig door"),
        (r"brickloop", "loop"),
        (r"CSS-tempo", "drempeltempo"),
        (r"\bCSS\b", "drempeltempo"),
        (r"\b[Cc]adans naar eigen keuze", "trap zo snel als je prettig vindt"),
        (r"Lage cadans", "Trap langzaam en krachtig"),
        (r"\bcadans\b", "trapsnelheid"),
        (r"\b[Cc]ooling down\b", "uitrijden"),
        (r"rug neutraal", "rug recht"),
        (r"(\d+)'", r"\1 minuten"),
        (r", liefst op Zwift of de trainer", ", liefst binnen op een fietstrainer"),
        (r" \([A-Z]+-\d+\)", ""),
        (r"\bdrills?\b", "oefening"),
        (r" · ademen 3$", ", adem om de 3 slagen"),
        (r" · ", ", let op: "),
    ),
    "en": (
        (r"(?:Easy|Moderate|Hard) = [^.:;]*(?:[.:;]\s*|$)", ""),
        (r"\(?RPE \d+(?:-\d+)?\)?[:;,]?\s*", ""),
        (r"First (\d+)' easy, then steady Z2", r"First \1 minutes easy, then evenly on"),
        (
            r"Only when recovered(; otherwise an easy run)?",
            "Only do this when you have recovered well",
        ),
        (r"never to failure", "always stop before you can do no more"),
        (r"keep 1 to 3 reps in reserve", "keep 1 to 3 repetitions in reserve"),
        (r"brick run", "run"),
        (r"a cool-down", "easy riding to finish"),
        (r"CSS pace", "threshold pace"),
        (r"\bCSS\b", "threshold pace"),
        (r"own cadence", "turn the pedals as fast as you like"),
        (r"Low cadence", "Turn the pedals slowly and firmly"),
        (r"\bcadence\b", "pedalling speed"),
        (r"neutral back", "back straight"),
        (r"lower back neutral", "lower back straight"),
        (r"(\d+)'", r"\1 minutes"),
        (r" \([A-Z]+-\d+\)", ""),
        (r"\bdrills?\b", "exercise"),
        (r" · breathe 3$", ", breathe every 3 strokes"),
        (r" · ", ", mind: "),
        (r"\breps\b", "repetitions"),
    ),
}
