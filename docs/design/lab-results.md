# Lab results under Health (#219)

Status: built with the recommended defaults below (#219): the store, the MCP tools with their
own rights, the page and the import from a CSV file or a PDF with text ([FEATURES.md](../FEATURES.md#health)). Not
built: girth and skinfolds on Body, and step 3 of the import from a file.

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
5. Import from a file, below.

## Import from a file

Approved by the maintainer. **From a file** stands beside "Add result". It reads the file, shows
every result to check, and stores only what the athlete saves, in one go with one Undo.

- **Read on the device where possible.** A CSV or a PDF with text is read in the browser. The
  file is never uploaded, stored or sent to an AI service.
- **A scan or photo needs an AI service.** The page shows the image, lets the athlete cover
  parts of it (name, date of birth, patient number), and sends it only after a tap on "Let AI
  read this", every time. Covered parts and the location in a photo are removed before it is
  sent. VibeSynergy keeps the image nowhere, logs included. The AI only copies what is there;
  what is not clear stays empty. Without a model that reads images the button is greyed with
  the reason.
- **Never guess.** A value, unit or date that can mean two things is left for the athlete. A
  result without an exact number is shown with its reason and not stored.
- **Leaving loses nothing.** The results being checked are kept in the tab until Save or
  Cancel; the file and its name are not.

All three steps are built: CSV and the check screen, PDF with text, and scans and photos.

How a picture travels: the browser draws the page on a canvas with the covers painted in and
makes a new JPEG of it (no EXIF, at most 2400 pixels and 3.5 MB), one request per page. The
server (`coach_runner/lab_reader.py`) holds it in memory for one model call with a fixed
instruction and no data of the athlete, and returns the copied texts. The browser reads those
with the same rules as a CSV or PDF. The run row holds only counts and cost; a provider's own
error text is not kept, because it can repeat what was sent.

## Open questions

| Question | Recommended default |
|---|---|
| Girth and skinfolds on Body? | Yes |
| Reference range per entry or per test? | Per entry, prefilled from the last one; labs differ |
| Values outside range in the coach's context? | Yes, as a signal, never a block |
| Do connected MCP apps read them with the general read right? | No; a separate opt-in right, as for media |
