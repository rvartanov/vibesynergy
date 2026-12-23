# Lab results under Health (#219)

Status: built with the recommended defaults below (#219): the store, the MCP tools with their
own rights, and the page ([FEATURES.md](../FEATURES.md#health)). Not built: girth and skinfolds on
Body, and CSV import.

## Purpose

Keep lab results the athlete types in, see each test over time against its reference range,
and let the AI coach weigh them.

## Shows by default

A "Lab results" page in Health: one row per test with the latest value, its date, a small trend line,
and a quiet icon with an accessible name when outside range. Rows outside range come first.
Empty: one line and "Add result".

## Behind a tap

A test opens its history: chart with the reference range as a band (range colours differ
from zone colours), a table and notes. The add/edit form: date, test (common list or free
text), value, unit, reference low and high, note. Explicit Save. Edits and deletes go to
the change log with undo; delete asks once.

## Where it lives

A fourth tab in Health, beside Recovery & sleep, Body and Complaints. Girth and skinfolds
go on Body, not here: they pair with weight and have no lab range.

## Data shape

- `lab_result` (id, date, test_key, custom_name, value, unit, ref_low, ref_high, note,
  created_at, updated_at), one migration plus `store/schema.py`.
- A test catalogue (key, i18n name, usual unit).
- `query/lab_results.py`; MCP `vibesynergy_lab_results` (read, by test and period) and
  `vibesynergy_lab_result_set` (write), with tool roles in `mcp/roles.py`.
- Never part of publication or a push to Strava, Garmin or intervals.icu. A share includes
  it only when its scope says so. Tests assert both.

## Build steps

1. Migration, query layer, tests.
2. MCP tools and roles.
3. Page, i18n, chart, axe browser test at phone width.
4. Privacy exclusion tests, FEATURES.md, MCP.md.
5. Later: CSV import.

## Open questions

| Question | Recommended default |
|---|---|
| Girth and skinfolds on Body? | Yes |
| Reference range per entry or per test? | Per entry, prefilled from the last one; labs differ |
| Values outside range in the coach's context? | Yes, as a signal, never a block |
| Do connected MCP apps read them with the general read right? | No; a separate opt-in right, as for media |
