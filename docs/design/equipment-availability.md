# Equipment availability shapes workouts (#256)

Status: the plan builder ticks and away periods are built for swim gear, for strength
equipment (`[strength_kit]` in the workout method) and for the band and foam roller of the
mobility and core sessions (`kit` on the exercise), as are the athlete's own dumbbells and smallest
plate for rounding strength weights, stored in the builder settings; the rest is a proposal, not approved. Part of the one-chat coaching (#382): equipment is told to
the AI coach in the chat, with a small form beside it. There is no separate wizard.

## Purpose

Planned workouts use only what the athlete can use, now or in a given period.

## Shows by default

Training → Gear gets one closed row "What you can use", with a count of items switched off.
Opened, it lists ticks by group: swim (pool, open water, fins, pull buoy, paddles, snorkel,
kickboard), ride (indoor trainer, power meter, road, gravel, MTB), run (treadmill, track,
hills, trail), strength (dumbbells, barbell, kettlebell, bench, pull-up bar, bands, mat),
measuring (heart-rate strap, lactate meter).

Nothing is asked up front. An item never touched counts as available. Gear of your own on
the same page ticks its item automatically.

## Behind a tap

- "Not available for a while": item, from, to (holiday, pool closed).
- Pool length.
- After a change that touches planned sessions: what changed, with undo.

## Where it lives

One store, three entrances: the Gear row, the same ticks in the plan builder, and the chat
("no pool this week"), which shows the small form with the change filled in.

## Data shape

- Tables `equipment_state` (key, available, detail) and `equipment_period` (key, from, to,
  available), one migration.
- The vocabulary (keys, groups, nl/en names) and what each template or exercise needs, with
  its alternative, live in the KB workout method. Exercises today carry `equipment` as free
  text; they gain a list of keys next to it.
- The athlete's swim bag in the KB `[swim_drills]` table moves to this store; the drills
  keep what they need.
- MCP: `vibesynergy_equipment` (read) and `vibesynergy_equipment_set` (write, same rights
  as diary writes).

A workout that needs a missing item takes the KB alternative. Without one, the AI coach
chooses something else and says why; the builder greys a method that needs the item (#253),
with the reason. The gear line lists only what is available. Temporary periods trigger the
normal replan (#259).

## Build steps

1. KB vocabulary and needs/alternatives, with a lint test.
2. Store, migration, query layer, MCP tools.
3. Workout rendering and plan checks read availability on the session date.
4. Gear row and builder ticks; chat form; preview of the plan effect (#245).
5. Docs, i18n, browser test.

## Open questions

| Question | Recommended default |
|---|---|
| Untouched item: available or not? | Available; ask little |
| Separate ticks per location (home, gym, holiday)? | No; periods cover it |
| Change sessions already on the watch? | Yes, the coming 14 days, through the normal mirror, with undo |
