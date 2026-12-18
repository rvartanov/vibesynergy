# Mobility method: what, how much, when and how to go on

## What this is
The way of working for mobility in endurance sport. The AI coach weighs this knowledge when planning: these are guidelines with their reasons, not fixed rules, and the code enforces none of it. The grounding per claim, with grade and source, is in `evidence-mobility`. The sessions themselves (exercises, times, repetitions, cues, easier and harder variants) are in the `mobility_*` templates in `workout-method`.

The athlete may deviate when they have a reasonable reason (they feel better with a longer session, they already do yoga, they want to give an area extra attention). The AI coach only says why if a choice is dangerous or extreme: long holds right before a race, carrying on through pain, or mobility instead of strength training as injury prevention.

## What mobility does, and what it does not
- It gives room to move and a loose feeling, with little time (MOB-1).
- It does not prevent injuries, does not speed up recovery and does not make running more economical (MOB-3). Whoever wants to prevent injuries does strength training (STR-1, STR-3).
- An endurance athlete needs the room their technique asks for (ankle and hip extension for the stride, hip and upper back for the position on the bike, upper back and shoulders for the swim stroke), not as much flexibility as possible.

## Principles
1. **Find the limitation.** Choose the area that limits the technique or that the athlete calls stiff, not everything at once. Without a clear limitation, the choice follows the sport (table *Per sport*).
2. **First room, then strength in that room.** Start with easy holds (gaining room), then go to PNF (holding the room) and end with active and loaded work at the end of the range (strength in the new room). That is also the order of the focus sessions and the build-up over the season.
3. **Few exercises.** Three to five exercises per session, aimed at one to three areas; a mixed whole-body session has six.
4. **Light tension, never pain** (MOB-5). Breathe calmly; breathe out when going deeper.
5. **Strength counts** (MOB-4). Squat, Romanian deadlift, lunge and calf raise over the full range also build room. If strength is in the plan, a short block after it is often enough.

## Dose
- About 10 minutes per week per area that matters is enough; about 4 minutes per area per session (MOB-1). More is allowed, but adds little.
- Spread over at least two days a week; more often helps keep the gain (MOB-6).
- Holds: 2–3 × 30 s per side is the standard. Up to 60 s at a time is allowed after or apart from hard training.
- PNF: 5 s of light tension against the stretch (about a fifth of the strength), relax, breathe out and go a little deeper; 2–3 times. One to two times a week per area is enough.
- Foam rolling is optional: 30–60 s per muscle group, as a warm-up or for the feel. For more ankle room, rolling the calf does not help.

## Four kinds of sessions
| Kind | Templates | Length | When |
|---|---|---|---|
| A. Block in or after strength | `mobility_block_lower`, `mobility_block_upper` | 8–10' | after the last strength exercise, the areas the exercises do not touch |
| B. Short separate session | `mobility_hips`, `_ankle`, `_thoracic`, `_general`, `_run`, `_ride`, `_swim`, `_after_hard`, `_rest_day` | 6–20' | after an easy training, after a hard day (`_after_hard`) or on a rest day (`_rest_day`) |
| C. Activation | `mobility_activate_run`, `_ride`, `_swim` | 5' | right before a training, especially a hard one |
| D. Focus session | `mobility_focus_hips`, `_ankle`, `_thoracic`, `_shoulders` | 15' | on an easy day, in the build-up of the season, for one limitation |

Per goal:
- **After an easy training:** a B session for the sport or area the week needs (`mobility_run`, `_ride`, `_swim` or an area).
- **After a hard training:** `mobility_after_hard`: short, light holds, no PNF. It is for the feel; it does not speed up recovery.
- **On a rest day:** `mobility_rest_day`, a mixed whole-body session. Same honesty: room and a loose feeling, no faster recovery and no injury prevention.
- **Before a training:** a C activation for that sport.
- **Problem area:** a D focus session (hips, ankles, upper back, shoulders), once or twice a week as long as the area is the limitation.

## Per sport
| Sport | Areas | Sessions |
|---|---|---|
| Running | ankle and calf, hip flexor and hip extension, hamstring, hip rotation | `mobility_run`, `_hips`, `_ankle`, `mobility_block_lower` |
| Cycling | hip flexor, hamstring, glutes, upper back in extension, neck | `mobility_ride`, `_hips`, `_thoracic` |
| Swimming | upper back rotation, shoulder reach overhead, lat, chest | `mobility_swim`, `_thoracic`, `mobility_block_upper` |
| Triathlon | all three; alternate per week | the sessions of the three sports in turn |

## Placement: kind of mobility with kind of training
A guideline with its reason and the grade of the evidence (see `evidence-mobility`). The AI coach applies it and may deviate if the week gives a reason.

| Moment | Dynamic (swings, activation) | Short hold (≤ 45 s) | Long hold (≥ 60 s) or PNF | Active or loaded end range | Foam rolling |
|---|---|---|---|---|---|
| Right before easy endurance training | good: warms up (A) | fine: costs no performance (A) | better not: no gain beforehand, better afterwards (C) | fine, light (C) | fine: small gain in range (A) |
| Right before hard or explosive training (intervals, sprint, heavy strength, race) | best choice: can help strength and sprint (A) | fine, with dynamic work after (A) | not in the hours before: a few percent less strength and speed (A) | no: tires what you need soon (C) | fine, short (A) |
| After easy endurance training | fine (C) | good: warm tissue, no performance needed any more (C) | good: the best moment for gaining room (C) | good (C) | fine (A) |
| After hard training | fine, easy (C) | good, light, for the feel; no faster recovery (A) | better not: no recovery gain, an extra stimulus on tired muscles (C) | no: the muscles are already tired (C) | fine: slightly less soreness (A) |
| After strength (block A) | fine (C) | good: the standard of the block (A) | fine (C) | not needed: the strength exercises did that already (A) | fine (C) |
| Rest day (separate) | good (C) | good (A) | good, also PNF (A) | good: the focus sessions (C) | fine (A) |
| Day before a key session or race | good (C) | good, short (A) | better not: no new depth, possibly a stiff or tired feeling (C) | no: no new stimulus (C) | fine (A) |
| Race day | only activation (A) | short, with dynamic work after (A) | no (A) | no (C) | fine, short (A) |

## Build-up over the season
Not the same session every week: the sessions change per week and every exercise can go a step easier or harder (the label names both).

| Phase | Goal | How |
|---|---|---|
| Base | gain room | B and D sessions, easy holds and PNF; after about 4 weeks the harder variants and active end range |
| Build | keep the room | block A and B sessions; more active and dynamic work, fewer long holds; D only for a limitation |
| Peak | keep | short: block A or B, dynamic beforehand; no long holds before key sessions |
| Taper and race week | stay fresh | short, dynamic, light holds; nothing new |
| Recovery week | keep the number | same number of sessions, shorter and lighter (MOB-6) |

An exercise goes a step harder if the standard variant feels easy for two weeks (the athlete reaches the depth without effort and without soreness afterwards), and a step easier with pain or if the position does not work. This is a coaching choice, not a test.

## When not, and when to see a professional
- **Acute pain or injury in the area:** let that area rest and follow `injury-method`; do not stretch an acutely strained muscle.
- **Sharp, tingling or radiating pain, or numbness:** stop (MOB-5). If it returns: have it assessed by a physiotherapist or doctor.
- **Hypermobility (very loose joints):** no passive end holds; choose the active and loaded variants (strength and control).
- **Pregnancy, after an operation or with a joint prosthesis:** do not push to the end of the range; follow the advice of the practitioner.
- **A limitation that does not change after 6–8 weeks of focused work, or pain with an ordinary movement:** have it assessed; it may not be a matter of mobility.

## How the AI coach uses this
- Choose per week the kind of session to go with the training next to it (table *Placement*) and the area to go with the sport and the limitation (table *Per sport*). If strength is in the plan, a block A is the most obvious choice (MOB-4).
- Build sessions from the `mobility_*` templates with `vibesynergy_workout_library`; every session is complete on its own (exercises, times or repetitions, cues, easier and harder), never "same as last week".
- Never call mobility recovery or injury prevention. Say what it does: room and a loose feeling.
- If the athlete deviates, accept it if it is reasonable; name a risk only if the choice is dangerous or extreme, in one sentence with the reason.
- Propose a change to this text with `vibesynergy_kb_propose_change`.
