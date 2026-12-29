# Third-party code and licenses

VibeSynergy is licensed under MIT (see LICENSE). This file records every
piece of third-party code so the licence stays clear. Keep it current: **any PR that
adds a dependency or vendors/adapts outside code must update this file.**

## Rules

- Prefer dependencies over copying code.
- Vendored or adapted code goes in `vendor/<name>/` (or is clearly marked in place) with its
  original LICENSE file, the upstream URL and commit, and a note of local changes.
- Before vendoring, check compatibility: permissive licenses (MIT, BSD, Apache-2.0) are fine;
  copyleft licenses (GPL, AGPL, LGPL for static inclusion) constrain the final license and
  need an explicit decision first.
- Data formats and API endpoint knowledge (e.g. which Garmin endpoints exist) are not code;
  learning them from another project is fine, copying its implementation is vendoring.

## Runtime dependencies

| Package | Version | License | Upstream |
|---|---|---|---|
| defusedxml | 0.7.1 | PSF-2.0 | https://github.com/tiran/defusedxml |
| icalendar | 7.3.3 | BSD-2-Clause | https://github.com/collective/icalendar |
| recurring-ical-events | 3.10.3 | LGPL-3.0-or-later | https://github.com/niccokunzmann/python-recurring-ical-events |
| alembic | 1.20.1 | MIT | https://alembic.sqlalchemy.org |
| fastapi | 0.168.4 | MIT | https://github.com/fastapi/fastapi |
| fido2 | 2.3.0 | BSD-2-Clause (bundles the Public Suffix List, MPL-2.0, used unmodified; a few files Apache-2.0) | https://github.com/Yubico/python-fido2 |
| fitdecode | 0.11.0 | MIT | https://github.com/polyvertex/fitdecode |
| mcp | 2.4.1 | MIT | https://github.com/modelcontextprotocol/python-sdk |
| garminconnect | 0.3.23 | MIT | https://github.com/cyberjunky/python-garminconnect |
| pillow | 13.0.0 | MIT-CMU | https://github.com/python-pillow/Pillow |
| pyarrow | 27.0.0 | Apache-2.0 | https://arrow.apache.org |
| requests | 2.34.2 | Apache-2.0 | https://requests.readthedocs.io |
| python-ulid | 4.2.0 | MIT | https://github.com/mdomke/python-ulid |
| rich | 15.0.0 | MIT | https://github.com/Textualize/rich |
| sqlalchemy | 2.1.10 | MIT | https://www.sqlalchemy.org |
| typer | 0.29.5 | MIT | https://github.com/fastapi/typer |
| uvicorn | 0.58.0 | BSD-3-Clause | https://github.com/encode/uvicorn |
| zstandard | 0.26.0 | BSD-3-Clause | https://github.com/indygreg/python-zstandard |

Pulled in by the above (not used directly): curl_cffi 0.17.1 (MIT; ships a
libcurl-impersonate build, curl license), cffi 2.1.1 (MIT-0), pycparser 3.12 (BSD-3-Clause),
ua-generator 2.1.11 (Apache-2.0), urllib3 2.8.1 (MIT),
idna 3.22 (BSD-3-Clause), charset-normalizer 3.5.3 (MIT), certifi 2026.11.20 (MPL-2.0: used
unmodified as a separate package, so no obligations beyond keeping its notice).
starlette 1.11.2 (BSD-3-Clause), pydantic 2.14.4 and pydantic-core 2.50.5 (MIT),
annotated-types 0.8.0 (MIT), typing-inspection 0.4.5 (MIT), anyio 4.16.0 (MIT),
h11 0.16.0 (MIT), click 8.5.1 (BSD-3-Clause); via mcp: mcp-types 2.4.1 (MIT),
httpx2 2.18.2 (BSD-3-Clause), jsonschema 4.26.0 + jsonschema-specifications, referencing,
rpds-py, attrs (all MIT), opentelemetry-api 1.46.2 (Apache-2.0), pyjwt 2.15.1 (MIT),
cryptography 51.0.1 (Apache-2.0 OR BSD-3-Clause), python-multipart 0.0.37 (Apache-2.0),
sse-starlette 4.0.1 (BSD-3-Clause), typing-extensions 4.16.0 (PSF-2.0).
garminconnect 0.3 no longer depends on garth.

Notes:
- fitdecode ships a FIT profile generated from Garmin's FIT SDK. VibeSynergy uses it only
  through the fitdecode package and does not bundle the SDK itself.
- Garmin Connect is accessed through an unofficial API; that is a terms-of-use matter for
  the account owner, not a code license, and is recorded in the design

- Garmin endpoint knowledge for #125 (which activity sub-resources exist and that Garmin
  answers HTTP 500 for an activity without workout steps or rounds) comes from
  [slurp-garmin-mcp](https://github.com/rvartanov/slurp-garmin-mcp) (MIT), reference commit
  `94979eb`. No code is copied; the calls go through `garminconnect`.

Development-only: pytest (MIT), ruff (MIT). Browser tests only, never shipped or vendored:
Playwright (Apache-2.0), axe-core (MPL-2.0, fetched from npm into a cache) and Radicale
(GPL-3.0, run as a separate test server process).

## Vendored or adapted code

Browser libraries for the web portal, shipped unmodified as static files under
`src/vibesynergy/portal/static/vendor/` (the portal has no build step, so there is no Node at
build or run time). Each folder keeps the upstream licence; `VERSIONS` there records the
exact files. Only change: the trailing `sourceMappingURL` comment is removed, because the
source maps are not shipped.
`SHA256SUMS` there holds the SHA-256 of every vendored file and `tests/test_vendor_bundles.py` fails when one changes; after an intended update, regenerate it with `cd src/vibesynergy/portal/static/vendor && find . -type f ! -name SHA256SUMS ! -name VERSIONS | LC_ALL=C sort | sed 's|^\./||' | xargs sha256sum > SHA256SUMS` and update `VERSIONS` and this table.

| Package | Version | License | Files | Upstream |
|---|---|---|---|---|
| echarts | 6.1.0 | Apache-2.0 (LICENSE + NOTICE kept) | `dist/echarts.esm.min.mjs` | https://github.com/apache/echarts |
| maplibre-gl | 6.11.2 | BSD-3-Clause | `dist/maplibre-gl.mjs`, `-shared.mjs`, `-worker.mjs`, `maplibre-gl.css` | https://github.com/maplibre/maplibre-gl-js |
| pdfjs-dist | 6.5.438 | Apache-2.0 | `legacy/build/pdf.min.mjs`, `pdf.worker.min.mjs`, `wasm/{jbig2,openjpeg}_nowasm_fallback.js` (PDFium and OpenJPEG, BSD; licences kept) | https://github.com/mozilla/pdf.js |
| Lucide icons (38) | via design system `95c6dd561e96` | ISC (LICENSE kept) | `vendor/lucide/*.svg`; the same shapes inline in `js/ds_icons.js` | https://lucide.dev |

the author's design system ([rvartanov/design-system](https://github.com/rvartanov/design-system),
private) is vendored unmodified at the same commit: `css/semantic.css` (message and sport
colour tokens) and `js/ds_icons.js` (from its `js/icons.js`). Each file names the commit.

Map tiles come from OpenStreetMap's tile server by default (`[portal] tiles`). The portal
fetches them server-side with an identifying User-Agent, caches them on the server (as the OSM
tile usage policy asks) and serves them to the browser; prefetching is limited to the tiles
along a route. The map shows the required "© OpenStreetMap contributors" attribution. OSM
data is ODbL; the tiles are displayed for personal use, not redistributed.

## Pictures (exercise picture sets, #300)

Exercise picture sets live in `src/vibesynergy/exercise_sets/<set-id>/`, each with its own
licence in its `set.toml` and a `LICENSE` file. They are content, not code: the MIT licence of
VibeSynergy does not cover them, and their own licence applies to them (and only to them)
wherever they are copied.

| Set | Version | License | Files | Upstream |
|---|---|---|---|---|
| Workout Guide (Bryl Lim; 10 first frames after Everkinetic) | commit `aac599224bb9780305239607ef98540b7e0ce389` | CC BY-SA 4.0 | `exercise_sets/workout-guide/`: 71 SVG frames for 44 exercises | https://github.com/bryllim/workout-guide |

- **Changes:** frames chosen per exercise (start and end position, or one), renamed to
  `<exercise id>-<n>.svg` and recoloured from white to dark (`#172b35`) for a light
  background. The shapes are unchanged. The mapping, with the alt texts written for
  VibeSynergy, is `tools/exercise-set-mappings/workout-guide.toml`; the set is rebuilt with
  `tools/import_exercise_pictures.py --svg-fill "#172b35"`.
- **Credit:** shown under every picture. The set credits "Bryl Lim, Workout Guide
  (recoloured)"; a frame Workout Guide traced from Everkinetic (CC BY-SA 4.0,
  https://github.com/everkinetic/data) credits "Bryl Lim, Workout Guide, after Everkinetic
  (recoloured)", as Workout Guide's own `manifest.json` records per frame.
- **Share-alike:** the pictures and any change to them stay CC BY-SA 4.0.
- **Provenance:** upstream issue 7 in the Workout Guide repository (open at the time of
  import) asks how the frames not traced from Everkinetic were made. Workout Guide credits them
  to its author under CC BY-SA 4.0. Revisit the set if the answer changes their status.

## Planned (to review when added)

| Component | Expected license | Use |
|---|---|---|
| Garmin FIT SDK profile | Garmin FIT SDK license (FIT Protocol License) | only if a newer profile than fitdecode's is ever needed; check terms before bundling |
| duckdb, polars, numpy, scipy, statsmodels | MIT / MIT / BSD / BSD / BSD | analytics (dependencies) |
| Taxuspt/garmin_mcp | MIT | reference only, not copied |
| Golden Cheetah | GPL-3.0 | formula reference only; do not copy code |
| ECharts / MapLibre GL / PDF.js | Apache-2.0 / BSD-3-Clause / Apache-2.0 | portal (dependencies) |
| OpenStreetMap tiles | ODbL data, tile usage policy | portal maps; attribution required |

Calendar dependencies also bring x-wr-timezone 2.0.1 (LGPL-3.0-or-later), python-dateutil
2.9.0.post0 (BSD-3-Clause OR Apache-2.0), six 1.17.0 (MIT), and tzdata 2026.4 (Apache-2.0).
The LGPL calendar packages are installed unmodified as separate, replaceable Python packages;
no implementation is copied or statically bundled. Review redistribution obligations before
shipping a packaged application; do not silently freeze these dependencies into an executable.
