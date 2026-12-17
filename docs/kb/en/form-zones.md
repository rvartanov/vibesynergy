# Form: the five zones of form

## What this is
Form is fitness minus fatigue (TSB). VibeSynergy always names form with one of five zones,
based on form as a percentage of fitness (Joe Friel). The portal (Today, Training → Form, the
races) and the AI coach read the boundaries below; the code only knows the names.

| Zone | Form as % of fitness | Meaning |
|---|---|---|
| Transition | above +20% | very rested; fitness fades away |
| Fresh | +5 to +20% | ready to race |
| Grey zone | -10 to +5% | keep fitness, do not build |
| Optimal | -30 to -10% | build fitness; some tiredness comes with it |
| High risk | below -30% | very tired; plan rest soon |

## Changing
An AI coach proposes a change with `vibesynergy_kb_propose_change` (kind `article`, target
`form-zones`, the whole new text in `body_md`). A new version applies at once, without code or
an update. If a boundary is missing, or they do not descend from Transition to Optimal,
VibeSynergy names no zone.

## Values
The table `[zones]`: each value is the lower bound of that zone in % of fitness. High risk has
no lower bound: everything below Optimal.

The table `[absolute]`: four bands on form in points (TSB, not in percentages): Fresh,
Neutral, Optimal training and Risk of overload. Each value is the lower bound of that band;
below Optimal training the Risk of overload begins. The label on the load, the signals for
the AI coach (deep fatigue), the notice and the line in the form chart read this one table,
so they always show the same boundaries.
