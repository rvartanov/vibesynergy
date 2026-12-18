# Fuelling method: long sessions and races

## What this is
The way of working for eating and drinking during long trainings and races: half and full triathlon, marathon, long bike rides and ultras. The AI coach weighs this knowledge when planning and in the race plan: these are guidelines with their reasons, not fixed rules, and the code enforces none of it. The grounding is in `evidence-long-course-fuelling-pacing` (triathlon, FUEL-1 to FUEL-4) and `evidence-ultra-fuelling` (ultra, gut, drinking, UFUEL-1 to UFUEL-6).

Fuelling is personal. What the athlete tolerates in training comes before any number below. With a medical condition (diabetes, bowel disease, a past eating disorder), in pregnancy or with ongoing complaints, the coach refers to a doctor or sports dietitian.

## How many carbohydrates per hour
| Duration or kind of effort | Carbohydrates per hour | Grade | Remark |
|---|---|---|---|
| Up to about 75 min | none needed, possibly a sip of sports drink | B | water in the heat |
| 1–2.5 h | 30–60 g | B | one sugar is enough |
| Longer than 2.5 h, cycling or triathlon | 60–90 g, trained up to 90–100 g | B | glucose or maltodextrin with fructose (UFUEL-2) |
| Full triathlon (race) | bike 80–100 g, run 60–80 g | B | FUEL-1, only what worked in training |
| Marathon | 30–60 g, more when trained | B | gels with water; running tolerates less than cycling |
| Ultra running | base 30–50 g, trained 60–90 g | B/C | plus some protein and savoury food in long ultras (UFUEL-1) |
| Ultra of more than about 12 h | 150–400 kcal per hour from varied food | C | taste and stomach decide; something "real" every few hours |

The upper part of each range is for those who have built it up in training. A new product or a higher amount never comes for the first time on race day.

## Gut training: the step plan
The gut gets used to eating during effort (UFUEL-3, FUEL-2).

1. **Starting point**: the amount that works now without complaints, usually 30–60 g per hour.
2. **Every long session** in Build and Peak (or the specific phase) with the race fuelling, at or around the race effort. For runners also the long run, not only the ride.
3. **Every 1–2 weeks about 10 g per hour more** as long as complaints stay low.
4. **Complaint score** after every long session (0–10: nausea, bloating, cramps, urgency). If the score rises, go a step back and stay there for a few weeks.
5. **Race form**: the same products, flavours and packaging as in the race; for ultras also the solid and savoury food of the aid stations.
6. **At least two weeks**, preferably the whole last 6–10 weeks; the adaptation fades again if it is not maintained.

## Drinking and salt
1. **Sweat test** (FUEL-3): weigh yourself naked before and after an hour at easy to moderate effort, counting what you drank. The difference in kg is about the sweat loss in litres per hour. Once cool, once warm.
2. **Goal**: in a race, lose no more than 2–3% of body weight and never gain weight (UFUEL-4). Thirst is a good guide; a fixed drinking schedule above thirst is not.
3. **Salt**: someone who sweats a lot and salty (white edges on clothing, a salty taste), or runs long in the heat, takes sodium along, often a few hundred mg per hour. Salt does not prevent hyponatraemia if the athlete drinks too much.
4. **Heat**: see HEAT-1 and HEAT-2 for acclimatisation and adjusted goals.

## The race plan
| Moment | What |
|---|---|
| 36–48 h before | carbohydrate loading for long races (FUEL-4), low in fibre and fat, familiar food |
| Day before | no new products; if sensitive: less fibre and FODMAPs |
| 2–4 h before the start | a breakfast with carbohydrates that went well in training |
| First hour | start eating and drinking early, in small portions |
| On the way | a fixed schedule every 15–20 min (a sip, a bite), with the amount from the gut training |
| Aid stations | know what is there; use only what has been practised; walking at the station is fine (PACE-2) |
| Night or late hours | caffeine in a low dose, practised in training |
| After the finish | drink and eat with carbohydrates and protein; recovery per ULTRA-1 after long races |

The plan is on paper or in the race letter: per hour how many grams, which products, where to refill.

## Daily nutrition around training
- Match carbohydrates to the training: more on hard and long days, less on easy ones (REDS-2). For ultra runners in training, 5–8 g/kg per day as a guide (`evidence-ultra-fuelling`).
- Protein about 1.6 g/kg per day, spread over the day (MAST-4).
- Do not structurally eat less or train fasted to lose weight in a heavy period; falling weight with tiredness is a signal (REDS-1).

## Solving stomach problems
| Complaint | Likely cause | What the coach suggests |
|---|---|---|
| Nauseous, especially uphill or in the heat | effort too hard, heat, less blood to the gut | lower the effort, cool down, small sips, a bit less each time (UFUEL-5) |
| Bloated, sloshing feeling | too concentrated or too much at once | smaller portions more often, gel with water, dilute the drink |
| Cramps or urgency | fibre, fat or FODMAPs beforehand, too much fructose without training | adjust breakfast and the day before, gut training with the mix |
| No longer wanting to eat | taste fatigue, heat, tiredness | alternate sweet and savoury, liquid calories, cold food |
| Dizzy, weak, "empty" | too few carbohydrates | eat earlier and more often, take the amount from the gut training |

## Signals for the coach
The app coaches and adjusts; it forbids nothing. These signals call for a conversation or an adjustment:
- **Heavier after a long session or race, with headache, nausea, swollen hands or confusion**: may be hyponatraemia. Stop drinking and get medical help at once; this is not an ordinary stomach complaint.
- **Painkillers during long effort**: the coach advises against ibuprofen and other NSAIDs (UFUEL-6) and discusses why the athlete needs them.
- **Blood in vomit or stool, or severe abdominal pain**: stop and see a doctor.
- **The same stomach complaints despite gut training**: involve a sports dietitian or doctor.
- **Eating becomes a source of worry or guilt**: do not steer further on weight; start the conversation and suggest help.

## How the AI coach uses this
- For every session of more than 90 minutes, put the fuelling in the description: how many grams per hour and in what form, fitting the phase of the gut training.
- Keep the complaint scores and the sweat test in the coach memory, so that the next step and the race plan rest on them.
- For a long A race, make a race plan like the table, with the athlete's own numbers.
- Explain how certain something is (the grade) if the athlete asks why.
- Propose a change to this text with `vibesynergy_kb_propose_change`.
