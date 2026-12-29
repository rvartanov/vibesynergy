# Sources

Deployment (service, Funnel path, logins, webhooks): see deploy/README.md.

How each source collects, what it stores and what is mapped into the canonical tables.
Everything a source returns is kept in the raw archive, mapped or not. Adding a mapper later
and running `vibesynergy normalise <source>` fills the canonical tables from history.
The daily values and unified activities that the portal and the AI coach read follow at the
next sync that changes something, or at once with `vibesynergy derive`.

## Typed in by hand (`manual`)

Quick add in the portal stores a weigh-in, a blood pressure reading or a done activity as
data of the source `manual`. It is not a plugin: nothing is fetched and nothing is mapped
again, the rows are written when you save (`query/manual_entries.py`, `POST /api/manual/...`),
and Undo removes them. For a day's body and blood pressure value `manual` ranks first in the
default order; for an activity the device's recording wins when both exist.

## Demo (`demo`)

Synthetic data to try VibeSynergy without an account: `vibesynergy init --demo` (or
`[sources.demo] enabled = true`), then `vibesynergy sync demo`. A first sync fills 90 days;
`vibesynergy backfill demo --start 2026-01-01` gives more. Everything is made up and
deterministic: a date always gives the same values, so syncing again changes nothing.

| Dataset | What it holds |
|---|---|
| `daily` | Steps, resting heart rate, last night's sleep (duration, deep, light, REM, awake, score, stages), overnight HRV with its baseline, and a weigh-in every few days |
| `activities` | A running and cycling week: intervals on Tuesday, an easy run on Wednesday, a tempo run on Thursday, a ride on most Saturdays and a long run on Sunday; now and then a session is skipped |
| `profile` | A snapshot, not mapped |

Each activity has a summary (time, distance, average and maximum heart rate, average
speed, climb, calories, and power on the bike), laps (per kilometre on foot, per five on
the bike) and a stream of one sample per ten seconds: heart rate, speed, cadence,
elevation, distance, position and, on the bike, power. A raw item is about 20 kB. The
position is a loop drawn around one made-up point in open polder land; it follows no real
road and no real person. Activities go through the normal mapper and unify path
(`activity`, `activity_lap`, a stream file per activity, `activity_unified`), so the
activity page, the calendar, Fitness and Best efforts work as with a real source. A session
or a night that has not ended yet is not there yet; the next sync has it.

Demo data does not count as "a source connected" in the Get started guide.

## Garmin (`garmin`, `garmin_export`)

### Setup

Connect Garmin in Settings → Sources. Enter the email and password there and, if Garmin
asks, enter the sign-in code in the same page. The password is used once and is not saved.
The session is encrypted in the server-side secret store. Settings → Publishing and sync
shows whether VibeSynergy may edit activity descriptions.

```bash
vibesynergy sync garmin              # incremental: last 7 days re-fetched (Garmin revises them)
vibesynergy backfill garmin --start 2020-01-01          # history, month by month, resumable
vibesynergy import garmin-export ~/Downloads/<export>.zip
vibesynergy import files ~/old-files/                   # FIT, GPX and TCX files, zips of them
```

The tokens are encrypted server-side. A failed login is not retried for 15 minutes, so one sync cannot hammer
Garmin's login.

### Datasets

`vibesynergy sources` lists all of them. By kind:

| Kind | Datasets | Raw item key |
|---|---|---|
| entity | `activities` (summary + splits, typed splits, HR/power time in zone, weather, gear, exercise sets; workout steps for a structured workout and rounds for HIIT, boxing and cardio classes, asked once per new or changed activity), `activity_files` (original download zip, fetched once) | activityId |
| daily | `wellness_files` (monitoring FIT zip; days ≥ 3 days old are fetched once; today skipped), `user_summary`, `heart_rate`, `rhr`, `sleep`, `hrv`, `stress`, `body_battery_events`, `respiration`, `spo2`, `steps`, `floors`, `intensity_minutes`, `all_day_events`, `lifestyle_logging`, `hydration`, `training_readiness`, `morning_training_readiness`, `training_status`, `max_metrics`, `fitness_age`; off by default: `nutrition_food_log`, `nutrition_meals`, `menstrual` | date |
| range (per month) | `body_composition`, `weigh_ins`, `blood_pressure`, `body_battery`, `endurance_score`, `hill_score`, `race_predictions`, `running_tolerance`, `lactate_threshold`, `scheduled_workouts`, `sleep_summary`, `hrv_range`, `max_metrics_range`, `weekly_steps`, `weekly_stress`, `weekly_intensity_minutes`, `device_solar`; off by default: `health_snapshots` (the Health Snapshot sessions and their samples), `ecg` (the ECG recordings per day), both at most once a day | `YYYY-MM` |
| snapshot | `profile`, `heart_rate_zones`\*, `power_zones`\*, `cycling_ftp`\*, `critical_swim_speed`\*, `lactate_threshold_latest`\*, `devices`, `gear`, `personal_records`, `badges`, `challenges` (including available and non-completed badge challenges), `goals`, `workouts`, `training_plans`, `activity_types`, `courses`\* (saved courses, favourites and each route, once a day), `gear_details`\* (the v2 gear list and each piece of gear's record, once a day), `sync_timestamp`\* (when a device last synced to Garmin, asked first in every sync); off by default: `pregnancy` | `current` |

Garmin's monthly `scheduled_workouts` response can temporarily omit every
`fbtAdaptiveWorkout` for a still active training plan. The raw response is archived, but
calendar reconciliation retains that plan's previously mapped workouts in the current
month when the response contains no adaptive workouts and the mapped `training_plans`
snapshot still identifies the plan as active over those dates. Other calendar items still
reconcile normally. A response with adaptive workouts (including replacements), or a plan
that has ended or disappeared from the current plan snapshot, removes absent workouts as
usual. Past dates before the fetch remain historical. The plan snapshot is fetched
separately, so an ended or replaced plan may need the next calendar refresh before its
old workouts are removed. Assessment plan inputs use stable item fields in date, kind,
source and source-ID order; raw receipt metadata is excluded.

The same reply can also leave out every scheduled workout (`itemType` `workout`) while the
rest of the month is there. Each finished `scheduled_workouts` read notes in its
`dataset_state.cursor` when it started, which days its window covered, and which months
were doubtful: a month that came back without any scheduled workout while its stored reply
had one dated today or later. The sync clears the cursor when it starts, so a running,
failed or cut-off read leaves none. A doubtful month is believed when the next read agrees.
Garmin delivery judges a delivered workout removed only from a complete read (see
[FEATURES.md](FEATURES.md), Plan).

\* History datasets: every version stays mapped, so zones and thresholds are known as they
were on each date (`zone_set.valid_from`).

In a detail bundle, one failing call (for example, no weather for an indoor ride) is recorded
under `errors` in the payload and the activity is still stored. Authentication and
rate-limit errors stop the dataset.

Workout steps (`stepdetails`) are asked only for an activity with a `workoutId`, rounds only
for HIIT, boxing, martial arts and cardio. Both never change once the activity is saved, so
a later sync copies them from the archived version instead of asking again, until the
activity's length, distance, lap count, start or workout changes. Garmin answers HTTP 500
for an activity without them; that answer is kept under `errors` and not asked again. A
timeout, a lost connection or a gateway error (502-504) is asked again at the next sync.
Laps keep coming from `splits` (`lapDTOs`, with `wktStepIndex` and `intensityType` per
lap); the separate `laps` endpoint returns the same list and is not called.

The library is `garminconnect`, pinned to an exact version in `pyproject.toml`;
`tests/test_garmin_contract.py` checks that every method VibeSynergy calls exists on that
version.

### Mapping

| Dataset | Canonical data |
|---|---|
| `user_summary` | `daily.steps`, `daily.floors`, `daily.distance`, `daily.active_calories`, `daily.total_calories`, `daily.intensity_minutes.*`, `hr.resting/min/max`, `recovery.stress.avg/rest_minutes/high_minutes`, `recovery.body_battery.max/min/charged/drained`, `spo2.avg/min`, `resp.waking_avg` |
| `sleep` | `sleep_session`, `sleep_stage`; `sleep.score/duration/deep/light/rem/awake/spo2_avg/avg_respiration/avg_stress/avg_hr/avg_hrv/restless_moments/resting_hr/skin_temp_deviation/body_battery_change` |
| `hrv` | `hrv.night_avg/weekly_avg/night_5min_high/baseline_low/baseline_high` |
| `training_readiness` | `recovery.readiness` (latest reading of the day) |
| `morning_training_readiness` | `recovery.readiness.morning` (first reading of the day) and its factors `recovery.readiness.sleep/sleep_history/recovery_time/hrv/acute_load/stress_history` (Garmin's %), `recovery.recovery_time` (min) |
| `training_status` | `training.load.acute/chronic/ratio`, `training.load_balance.aerobic_low/aerobic_high/anaerobic`, `fitness.acclimation.heat` (%) and `.altitude` (m); the primary training device's entry, only when it is dated that day (Garmin repeats the last value on days without a watch sync) |
| `respiration` | `resp.min`, `resp.max` |
| `endurance_score` | `fitness.endurance_score` on the day of the month's latest score |
| `hill_score` | `fitness.hill_score`, `fitness.hill_score.endurance/strength` per day |
| `running_tolerance` | `training.running_tolerance`, `training.running_impact_load` per week, dated to its first day |
| `lactate_threshold` | `fitness.lactate_threshold.hr` (bpm), `.pace` (s/km) and `.power` (W) per day, running series. Garmin's threshold speed, here and in the profile's `lactateThresholdSpeed`, is m/s divided by ten (12.0 km/h = 0.33333; its own values move in steps of 0.1 km/h): pace = 100 / speed (`sources/garmin/lactate_speed.py`) |
| `cycling_ftp` | `fitness.cycling_ftp` (W) on the day Garmin set it (history dataset) |
| `running_economy` | `fitness.running_economy` (ml/kg/km, lower is better) on the day Garmin set it (history dataset). The reply names no unit, so a number outside 100 to 400 is left out |
| `cycling_ability` | `fitness.cycling_ability.aerobic_endurance/aerobic_capacity/anaerobic_capacity` (score) on the day Garmin set them (history dataset) |
| `max_metrics`, `fitness_age` | `fitness.vo2max.run/ride`, `fitness.fitness_age` |
| `hydration` | `nutrition.hydration` |
| `naps` | `sleep.nap_duration` (s, all naps of the day) and `sleep.nap_count`; Garmin files a nap under the day it ended, and a nap is not part of `sleep.duration` |
| `body_composition` | `body_measurement` per weigh-in (time from `timestampGMT`); last of the day as `body.weight/bmi/fat_pct/water_pct/bone_mass/muscle_mass/visceral_fat` |
| `blood_pressure` | `body_measurement`; `bp.systolic/diastolic/pulse` |
| `race_predictions` | `fitness.race_pred.5k/10k/half/marathon` (seconds) |
| `heart_rate_zones`, `power_zones` | `zone_set` (boundaries are zone floors; HR adds max HR) |
| `profile` | `zone_set` kind `lt`, sport `running`: the profile's lactate threshold (heart rate as threshold, pace in s/km and auto-detection in `extra`), valid from the day fetched |
| `critical_swim_speed` | `zone_set` kind `css`, sport `swimming`: threshold in mm/s, valid from the measurement day |
| `activities` | `activity`, `activity_lap`, `activity_zone_time` |
| `activity_files` | `fit_file`; stream Parquet; `zone_set` from the file (what the device used) |
| `wellness_files` | `fit_file`; wellness Parquet (`hr.sample`, `stress.sample`, `resp.sample`, `steps.cumulative.<activity>`) |
| `heart_rate` | wellness Parquet `hr.sample` (every 2 min, from the API; complements the FIT files, which arrive days later) |
| `stress` | wellness Parquet `stress.sample` (every 3 min; "not measured" values dropped) and `bodybattery.sample` |

Archived but not mapped: `stamina` (the stamina curve for running and cycling; it answers only "latest as of today", so it is fetched at most once a day and stored as a history of changes), `courses` and `gear_details` (archive only: stored as a history of changes, no mapper), `sync_timestamp` (shows whether data changes while no device has synced; `tools/garmin_sync_probe.py` counts that read-only, and every sync still fetches everything), `health_snapshots` and `ecg` (only when switched on with `extra_datasets`; archive only, so no metric, portal page or AI coach tool shows what is in them), SpO2 and respiration intraday, weigh-in sources, devices, gear,
badges, personal records, goals and `device_solar` (no daily measurement), and datasets
whose values already come from a mapped one: `rhr` and `body_battery` (the daily summary),
`sleep_summary` (sleep), `hrv_range` (hrv), `max_metrics_range` (max_metrics), `weigh_ins`
(body composition), `steps`, `floors` and `intensity_minutes` (the wellness FIT files and
the summary), `weekly_steps`, `weekly_stress` and `weekly_intensity_minutes` (sums of
days). Their history stays in the archive for a later mapper. A plain sync fetches those
range datasets at most once an hour. `challenges` also stores available and non-completed badge challenges.
Solar and challenges use the same `errors` field as an activity detail bundle.

A plain sync leaves what moves slowly until it is an hour old: the profile, zones and
thresholds, devices, gear, personal records, badges, challenges, goals, the workout library,
the scores and predictions, `fitness_age`, `weigh_ins`, `body_battery`, and the dailies `rhr`,
`steps`, `floors` and `intensity_minutes` (the activity type catalogue: a day). Activities,
sleep, HRV, readiness, stress, weight, blood pressure and the training calendar come with
every sync.

A plain sync asks for today and yesterday of the other daily datasets. The six days before that
follow once an hour, and at once when yesterday's reply is new or changed (a watch that
synced again after days), so a late correction to an older day arrives at most an hour later.
The first sync after a restart, a sync after an error, a sync of a named dataset and a backfill
ask for every day.

### FIT files

`vibesynergy.fit` decodes FIT files with fitdecode:

- **Streams** go to `parquet/streams/<fit_id>.parquet`, one row per record, with UTC `t`
  plus `lat`, `lon`, `alt`, `dist`, `speed`, `hr`, `cadence`, `power`, `temp` and any other
  numeric field under its FIT name. Developer fields (Stryd, HRM running dynamics) are named
  `dev_<field name>`.
- **Wellness** samples go to `parquet/wellness/source=<source>/<fit_id>.parquet` as
  `(ts, metric, value)`.
- **Identity:** a file's `fit_id` is `manufacturer-serial-time_created`, so the same file
  from the API, the export and a folder shares one stream file. When the same monitoring
  file arrives from both `garmin` and `garmin_export`, two wellness files exist; the query
  layer deduplicates on `(ts, metric)`.
- **Activities from files:** files imported with `vibesynergy import files` (FIT, GPX and
  TCX, the same kinds as the upload and the drop folder) get an `activity`
  row keyed by `fit_id`, because they have no API summary. A GPX or TCX file records no
  average speed; it is derived from distance over time. They are linked to the same
  activity from other sources as described under [Combining sources](#combining-sources-dedup-and-best-source).

### Account export (`garmin_export`)

Upload it in Settings → Sources → Garmin → Garmin history (or Settings → Sources → History).
The upload is resumable in 8 MB chunks, so a multi-GB zip survives a dropped connection; the
import then runs as a background job with progress (a share of the zip, because most files
sit in nested zips). The Garmin card refuses a zip that is not the Garmin export. Importing
the same export again adds nothing.

The export zip is imported file by file: FIT files (including those in the nested
`UploadedFiles_*.zip`) by content hash, everything else by its path. The export is a separate
source so export rows never overwrite API rows. The two copies of an activity are linked
by their shared activityId (see [Combining sources](#combining-sources-dedup-and-best-source)).

Mapped: `*_summarizedActivities.json` (activities), `UDSFile_*.json` (daily summaries),
`*_sleepData.json` (sleep), `MetricsMaxMetData*.json` (VO2max). All other files are archived.
In `summarizedActivities`, times are epoch milliseconds, durations milliseconds, and distance
and elevation centimetres. The activityId of a FIT file is read from its name
(`_<digits>.fit`).

Garmin does not document the export format. After a mapper changes, `vibesynergy normalise
garmin_export` maps the archived files again; nothing needs to be imported again.

### The backup: Garmin's official Personal API

Garmin offers a personal API key for a person's own data. The athlete can save one under
Settings → Sources → Garmin → **Backup with your own Garmin key** (off until a key is saved).
VibeSynergy uses it only while the normal connection fails, and only to read
(`sources/garmin/personal.py`, `backup.py`, `query/garmin_backup.py`):

- When the normal connection still fails 24 hours after it last brought in activities, a day
  summary or sleep, the source `garmin_personal` switches itself on and fetches every hour. It
  switches itself off as soon as the normal connection works again. While Garmin is switched
  off or not connected in VibeSynergy, the backup does nothing.
- It leaves out the datasets that are switched off for the normal connection.
- Its rows are its own. An activity is linked to Garmin's normal copy by its number, and the
  normal connection wins wherever both have a value. It starts at most 14 days back (weight,
  which comes per month, at the first of that month).
- The key is checked with Garmin when it is saved, once a day after that and after a sync in
  which Garmin refused it, and is stored encrypted. A key of another account is not saved: its
  account must have one of the latest activities of the normal connection. Without any activity
  yet there is nothing to compare. The Garmin card says when it is refused, has expired or ends within a week.

What the key gives:

| | |
|---|---|
| Used | activities with their own record and FIT file, day summary (steps, distance, calories, heart rate, stress, Body Battery, intensity minutes, SpO2), sleep with score and stage totals, HRV, heart rate through the day, VO2max, weight |
| Missing ("not found") | training readiness, training status and load, laps, zones and weather of an activity (the FIT file has the laps), the course of the sleep stages, stress through the day, race predictions, endurance and hill score, fitness age, thresholds, gear, blood pressure, the calendar |

Garmin's own [overview](https://developer.garmin.com/gc-developer-program/overview/),
[Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-api/)
and [FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/) pages say:

- It is for personal, non-commercial use and not for commercial apps that serve several
  users. Training advice from your own data is allowed.
- On sending data to an outside AI service the FAQ gives no plain yes or no: you are
  responsible for knowing how that service stores and uses it.
- It covers activities (JSON and FIT), health and women's health data, to be fetched on
  request. Courses and training are listed only for the business tiers. The pages do not say
  how far back the data goes.
- Storing the data yourself is your own responsibility; no retention period is named.
- A key lasts 30, 90 or 180 days or one year and is renewed by hand. An access token lasts at
  most 24 hours. Rate limits exist, without published numbers.

Garmin's supplemental terms, shown when a key is created (version of October 2026), say:

- A key is personal: only the person it was issued to may use it, for applications, services or
  tools they develop or use for their own use. It may not be shared with anyone else in any
  way, so an installation should not hold the key of another athlete.
- Garmin may set and change rate limits, and slow down or refuse requests without notice.
  Breaking the terms can end the access and the key.
- They do not mention AI, storage or how far back the data goes. Garmin's general terms of use
  apply as well.

## Withings (`withings`)

Own thin client for the official API (`sources/withings/client.py`); no third-party
Withings library.

### Setup (on the server)

```toml
[server]
public_url = "https://server.your-tailnet.ts.net"   # the Funnel address

[sources.withings]
enabled = true
```

```bash
vibesynergy auth withings        # Client ID + Secret once, then approve in a browser
vibesynergy backfill withings --start 2020-01-01
```

The Withings developer app must list `<public_url>/vibesynergy/withings/callback` as its
callback URL. The login works without the server running: approve in any browser, then
paste the address it lands on (`…/callback?code=…`) back into the terminal. App credentials
and tokens are in `~/.config/vibesynergy/secrets/withings/` (encrypted, mode 0600). Withings replaces the
refresh token on every refresh, and the new one is saved immediately.

### Datasets and mapping

| Dataset | Kind | Canonical data |
|---|---|---|
| `measures` | month | `body_measurement` for every measure type (unknown types as `withings.meastype_<n>`); last of the day as daily metrics: `body.weight/fat_pct/fat_mass/lean_mass/muscle_mass/bone_mass/water_mass/visceral_fat/pwv/vascular_age/nerve_health/…`, `bp.systolic/diastolic/pulse`, `spo2.spot`, `body.temperature` |
| `activity` | month | `daily.steps/distance/elevation/active_calories/total_calories/intensity_minutes.*`, `hr.avg/min/max` |
| `intraday_activity` | day | wellness Parquet: `hr.sample`, `steps.sample`, `spo2.sample`, … |
| `workouts` | month | `activity` (source `withings`) |
| `sleep_summary` | month | `sleep_session`; `sleep.score/duration/deep/light/rem/awake/efficiency/latency/avg_hr/avg_respiration/snoring/apnea_hypopnea_index/wakeup_count` |
| `sleep_series` | day (noon to noon) | `sleep_stage`; wellness Parquet `sleep.hr_sample/rr_sample/snoring_sample/rmssd_sample` |
| `heart` | month | ECG list with every raw signal archived; `heart.afib_ecg`, BPM readings as `bp.*` |
| `devices`, `goals` | snapshot | raw only |

Pulse (meastype 11) is `bp.pulse` when it comes with a blood-pressure reading and `hr.spot`
otherwise (for example, standing on a scale). Where Withings and Garmin both report a
metric, the [best-source rules](#combining-sources-dedup-and-best-source) choose which one is
shown; both are stored.

### Account data export: not imported

Withings' "Download my data" zip (CSV files such as `weight.csv`, `bp.csv`, `sleep.csv`,
`activities.csv`, `raw_tracker_*.csv`, `raw_bed_*.csv`) is not imported. A backfill over the
API returns the full measure history, including manual entries and their `comment` field, and
activity and intraday data, so for scales, blood-pressure monitors and phone steps the export
adds nothing. The sleep files (`sleep.csv`, `raw_bed_*`) of Withings sleep devices and watches
are not covered by an export import either. The Withings card in Settings says no export is
needed.

## Strava (`strava`)

Own thin client for API v3 (`sources/strava/client.py`), which archives Strava's raw JSON.

### Setup

Connect Strava in Settings → Sources. Enter the app ID and secret there if they are not
already saved, then approve the requested `activity:write` scope in the opened Strava tab.
Settings reports the grant returned by Strava. The app secret and rotating tokens are
encrypted server-side; a read-only grant is insufficient for publication.

The API is for **new** activities only (webhook first, then a sync from the last one with a
two-day overlap, never further back than 30 days); `vibesynergy backfill strava` and the History
runs refuse older periods. Only the months an older run left partial can be completed (Settings →
Sources, "Fetch partial months again"): the month's list is asked once, what the account archive
already brought is left out, and when the budget is used up the month waits for the reset. The past comes from the account archive below, which you upload
under Settings → Sources → Strava. Slowly changing datasets (profile, gear, routes, clubs) are
fetched at most once a day (profile every 6 hours) and an activity is only fetched again when
its summary changed, so the daily budget stays for new activities. When Strava asks us to
wait, Sources says so in plain words.

The Strava API app's "Authorization Callback Domain" must be the host of `public_url`
(`server.your-tailnet.ts.net`).

### Datasets and mapping

| Dataset | Kind | Canonical data |
|---|---|---|
| `activities` | per activity | `activity` (source `strava`; description, device, gear, trainer/commute flags, external_id in `extra`), `activity_lap`, `activity_zone_time` |
| `activity_streams` | per activity, fetched once | stream Parquet `parquet/streams/strava-<id>.parquet` (`lat`, `lon`, `dist`, `alt`, `speed`, `hr`, `cadence`, `power`, `temp`, `moving`, `grade`) |
| `profile`, `gear`, `routes`, `starred_segments`, `clubs` | snapshot | raw only |

**Rate limits.** When the 15-minute budget is nearly used, scheduled syncs wait for the
next window. When the daily budget is used, the sync stops with a clear error and continues
on the next run. The last few calls of each budget stay available for a webhook fetch of
one new activity. A hard stop (Strava returns 429, or the budget is actually used up)
pauses those fetches too, until the reset. With
about 3 calls per activity for details plus 1 for streams, a day's budget covers several
hundred new activities; set `activity_details = false` to fetch summaries and streams only.
The history does not come over the API but from the account archive below.

### Account archive (`strava_export`): the history, without the API

strava.com → Settings → My Account → Download or delete your account → Request your archive.
The zip arrives by email; import it as is:

```bash
vibesynergy import strava-export ~/Downloads/export_<id>.zip
```

or upload it on Settings → Sources → Strava: resumable (an archive can be several GB), with
a progress count ("Importing: 120 of 700") while the server works. Activities already here (same Strava id, or the same start
time and distance as a Garmin recording) are recognised; importing twice is harmless.

| Dataset | Canonical data |
|---|---|
| `activities` (`activities.csv`) | `activity` (source `strava_export`, keyed by the Strava id: linked to the API's copy by id and to Garmin's by time; description, private note, gear and file name in `extra`) |
| `files` (originals: FIT, GPX, TCX, gzipped or not) | stream `strava-export-<id>` for that activity, preferred over the API's streams; a FIT file already archived through Garmin or an import is skipped by content hash |

Descriptions and private notes become diary notes (one per Strava activity, updated in place
when the API or a later archive has the same activity). The CSV isn't documented: repeated
columns keep their last (precise) value, older archives with one `Distance` column in km are
converted, and `Activity Date` is read as UTC in English or Dutch month names. Anything not
recognised stays in the raw archive; after a fix, `vibesynergy normalise strava_export` re-maps.

### What an AI gets from Strava

Strava's [API policy](https://www.strava.com/legal/api_policy) does not allow data from its API
in an AI's context (section 5.3) or behind another MCP server (5.16). So the AI coach and every
AI app on the MCP server read VibeSynergy through a view without the rows of the source
`strava` (`ai_view.py`): activities, laps, zones, streams, gear, texts and photos. The portal,
sync, publishing and uploads are unchanged.

- Garmin's copy, imported files and the account archive (`strava_export`) do count: they are
  the athlete's own files. A session recorded by a device is there with that copy's figures.
- `activity_unified_ai` holds the merged row without Strava's copy for each session that has
  one next to another copy; it is built together with `activity_unified`.
- An activity that is only on Strava does not exist for the AI: no insight, no event, no
  figures. Import the account archive, or let the device's own source bring it in.
- The training load and fitness an AI reads are computed from the same view: a workout that is
  only on Strava does not count there, so they can be lower than in the portal.

## Instant updates (webhooks)

`vibesynergy serve` receives notifications under `<public_url>/vibesynergy/`:

| Provider | Endpoint | What happens |
|---|---|---|
| Withings | `/vibesynergy/withings/notify/<random token>` | The notified category (weight, BP, activity, sleep, ECG) and dates are re-synced immediately. |
| Strava | `/vibesynergy/strava/webhook/<random token>` | Activity created: the activity and its streams are fetched. Updated: the activity is fetched again. Deleted: the activity is removed from the canonical tables, and its raw history is kept. |

Handlers only queue a job (priority above scheduled syncs) and reply at once. Strava
activity fetches run on their own worker lane, so a sync that has already started does
not hold a new upload. Every
notification is written to `audit_log`. Withings and Strava do not sign notifications, so each URL
carries a random token; a wrong token gets a 404. Strava events must also match the stored
subscription id and athlete, `object_id` must be a number, and a fetched activity of
another athlete is dropped.

**Subscription without a token.** A Strava subscription made to the untokenised
`/vibesynergy/strava/webhook` still receives events there until it subscribes again. Run `vibesynergy webhooks subscribe strava` once (with
`vibesynergy serve` running and reachable): it deletes the old subscription (Strava allows
one per app), creates one with the tokenised URL and closes the old path.
Scheduled syncs (`[schedule]`) remain the safety net if a notification is missed.

## Combining sources (dedup and best source)

Every source keeps its own rows. `vibesynergy.derive.unify` builds two combined tables after
every sync, fetch or import that changed data (or on demand with `vibesynergy derive`):

- **`activity_unified`**: one row per real-world activity. `activity_link` records which
  source rows belong together and why:

  | Rule | Meaning |
  |---|---|
  | `same_id` | Garmin API and Garmin export share the activityId |
  | `fit_file` | an imported FIT file is the file of a Garmin activity |
  | `external_id` | Strava's `external_id` holds the Garmin activityId (`garmin_ping_<id>`) |
  | `filename` | Strava or the archive upload name carries the Garmin activityId (`<id>.fit`, `_<id>.fit`, or a bare id) |
  | `time` | different sources, start within 2 min, duration within 10%, distance within 5%; merged only if every member of both groups agrees and no source appears twice |

  The primary row follows the priority garmin > garmin_export > files > strava > withings.
  Its gaps are filled from the other copies. The title comes from Strava when it differs
  there, because that means it was edited. Streams come from the original FIT file,
  otherwise from Strava.
- **`daily_unified`**: one value per day and metric, taken from the best source that has it.
  Defaults: `body.*` and `bp.*` Withings, then Garmin; `sleep.*` Garmin, then Withings;
  Garmin's own models (`training.*`, `recovery.readiness.*`, `recovery.recovery_time`,
  `fitness.acclimation.*`, `fitness.endurance_score`, `fitness.hill_score*`,
  `fitness.lactate_threshold.*`, `fitness.cycling_ftp`, `fitness.running_economy`,
  `fitness.cycling_ability.*`) Garmin only; everything else Garmin,
  then Withings, Strava, files. Settings → System → Best source per
  measurement shows, per metric, the sources that deliver it, the order in use and the source
  the value comes from now, and saves an order for one metric at once (`best-source.json` in
  the data folder, applied at the next derive). That beats the older per-prefix rules in
  the config, which still work and apply after a restart:

  ```toml
  [best_source]
  "sleep." = ["withings", "garmin"]     # e.g. if a Sleep Analyzer is more accurate
  ```

## iCal / CalDAV calendars (`caldav`, opt-in, read-only)

`calendar` uses an uncapped CalDAV VEVENT REPORT against **only explicitly selected HTTPS
collection URLs**. All selected collections must return complete, successful multistatus
responses with ETags and valid iCalendar data before one aggregate snapshot is archived.
There are no PUT/DELETE methods in this source. Personal appointments remain user-owned.
It works with any provider (iCloud, Google, Fastmail, Nextcloud, custom CalDAV servers).
A `[sources.icloud]` or `[schedule] icloud` entry (the source's former name) is ignored with
one warning, and its leftover sync state and queued jobs are not reported as problems.

### Setup (portal only)

Setup never happens in the shell or through environment variables: `vibesynergy auth caldav`
only says where to go and exits non-zero. In the portal, **Settings → Sources → iCal / CalDAV calendar**:

1. **Sign in.** Pick the provider (iCloud `https://caldav.icloud.com/`, Fastmail
   `https://caldav.fastmail.com/`, Nextcloud/other with your own HTTPS CalDAV address, or
   Google), enter the username and an **app-specific password**, **Connect**. The server
   discovers the account over HTTPS: the given URL and `/.well-known/caldav`, PROPFIND
   `current-user-principal` → `calendar-home-set` → a Depth-1 listing of collections that are
   calendars and support VEVENT (tasks lists are left out). At most five redirects are
   followed, and credentials are only re-sent to the same host or inside the provider's
   trusted domain (`*.icloud.com` for iCloud's `pNN-caldav.icloud.com`); any other redirect
   is refused. Failures are reported as wrong password, not a CalDAV server, or network error.
2. **Choose calendars.** Tick one or more of the discovered calendars and **Save selection**.
   The server accepts only URLs it discovered for this account (never names) and writes
   `[sources.caldav] enabled = true` and `calendars = [...]` to `config.toml` (non-secret;
   `fetch()` reads that table from the file at every sync, so a changed selection applies
   at the next sync). The running scheduler picks up the selection without a restart.
3. **Connected** shows provider, username, calendars and last sync, with **Change
   calendars**, **Sign in again** and **Disconnect** (deletes the stored credentials and the
   selection; already archived items remain).

**Garmin target calendar** is a separate selector on the calendar card under Settings → Sources.
It accepts one of the selected calendar URLs or None and saves immediately as
`[sources.caldav] garmin_target_calendar`. The Garmin `scheduled_workouts` sync reads this
target on each fetch and records it with the fetch request. Changing the selected calendars
or disconnecting clears a target that is no longer selected, and turns copying off with it.
**Copy your plan onto this calendar** is a separate switch, saved immediately as
`[sources.caldav] mirror_enabled` (default off). While it is off, nothing is written.
While it is on, one VibeSynergy job (`query/calendar_mirror.py`) copies **the VibeSynergy
plan** onto that calendar: every planned session of the season (key
`vs:session:<id>`, its name), every race (`vs:race:<id>`, with its priority) and every
other event (`vs:event:<id>`, over its days), as all-day events from today up to 400 days
ahead. A moved session moves, a session taken out of the plan is removed; only copies it
owns (UID, resource name and `X-HERMES-*` proof, recorded in the ledger, content unchanged)
are ever changed. Personal appointments are never created, changed or deleted. Google
sign-in stays read-only, so the switch cannot be turned on for Google.

*Copies of the Garmin schedule.* Copies with keys `garmin:…` (copies of the Garmin
schedule) are replaced: from today on, each one the job owns and nobody changed is removed
(an unknown one is first recorded, then removed on a later run) and the plan's own copy is
created in its place, so nothing shows twice. Past copies stay as they are, and a copy
someone edited stays too (a conflict, left alone). The **Preview calendar changes** button
counts these before copying is turned on. Garmin Coach and other workouts that are not in
the VibeSynergy plan are not copied.

**Calendar subscription (iCal)**: Settings → Publishing and sync makes a secret
link to an iCal feed of the plan (`query/ical_feed.py`), served by the public app at
`<public_url>/vibesynergy/calendar/<token>.ics` (also without the `/vibesynergy` prefix,
like share links), where calendar apps can fetch it. It needs `[server] public_url`. The
token is kept encrypted in the secret store (`ical_feed`); **Make a new link** replaces it
and the old address answers 404 at once, **Stop the link** removes it. A wrong address gets
the same plain 404. The feed is made on request (RFC 5545: all-day dates, stable UIDs per
session, race, event and week, `SEQUENCE` from the plan version, escaped and folded text,
`Cache-Control: private, max-age=300` and an ETag).

**Google** signs in with OAuth 2.0 (authorization code, PKCE, `state`): enter your own Google
OAuth *Web application* client ID and secret once, register the redirect URI the page shows
(`<portal address>/api/caldav/google/callback`), then **Sign in with Google**. Tokens are
refreshed automatically; CalDAV requests use `Authorization: Bearer` against
`https://apidata.googleusercontent.com/caldav/v2/`. The scope is
`https://www.googleapis.com/auth/calendar.readonly`, the narrowest read-only calendar scope.
If Google refuses that scope for an account, the sign-in reports it.

**Credentials** live in the secret store (`<config dir>/secrets/caldav/*.enc`), encrypted with
AES-256-GCM using a per-installation key in `<config dir>/keys/secrets.key` (0600, directory
0700, apart from the documents). The page never receives them back, only `connected` /
`password_set` / `client_set` flags. This protects copies and backups of the secrets folder
without the key; anyone who can read the service user's files can read both. Every other
source's credentials use the same store and key.

The mapper expands recurring events and exceptions over the requested range, including
moved/cancelled instances, all-day end-exclusive spans and DST. Floating times use the
configured timezone. A malformed series or more than 10,000 occurrences per resource fails
processing rather than silently truncating it. Old context remains available with an error
under Settings → Sources → Status. The snapshot preserves resource URLs, UID/recurrence identity, ETags and
original calendar content in the private raw archive; they stay private and do not belong
in issues or bug reports.

Intervals default to the recent 30 days plus `[calendar] lookahead_months` ahead
(12 months, one year, when that value is unset). Past snapshots remain archived.
Reconciliation removes missing context only within the complete range, including commitments
spanning its start. Future refreshes use the existing worker/scheduler (15 minutes when the
source is enabled). After a complete read, each refresh lists all VEVENT ETags and fetches
only new or changed objects with calendar-multiget. Missing objects are reconciled only
from a complete inventory. Partial multiget responses, failed properties and changing ETags
fail the refresh without replacing the previous archive/context. The existing raw archive
is the restart checkpoint; a new sign-in/discovery or a daily reconciliation forces a full
read. No separate calendar store or scheduler is introduced.

The calendar card under Settings → Sources also labels each selected collection as appointments, coaching,
planned personal exercise or unclassified. Selection uses the verified collection URL;
edits save directly and update the shared plan context. The label persists across syncs
and selection changes. Verified Garmin mirrors keep their own identity; no classification
creates write authority or converts a planned appointment into measured exercise/load.

Configuration written by the portal (synthetic example; you don't edit it by hand):

```toml
[sources.caldav]
enabled = true
calendars = [{ name = "Workouts", url = "https://calendar.example.test/account/workouts/" }]
```

A mapped Garmin `scheduled_workouts` row without `native_calendar_key` (from an older
mapper) needs `vibesynergy normalise garmin --dataset scheduled_workouts` before the mirror
adopts it; matching never falls back to a title/date guess.

Portal, API and MCP use the shared plan query. Personal commitments and unmatched mirrors do
not enter completed-training or adherence totals. Verified legacy mirrors retain their
`@hermes-garmin-v2` UIDs and deterministic resource identity; an exact unique Garmin native key
combines them for presentation. This is read-time identification, **not an adopted write ledger**.
Malformed ownership signals stop processing. Personal context is excluded from existing public
shared Today/Dashboard/Calendar pages. The Calendar page adds a dated agenda with source and
receipt information; the original metric heatmap remains available.

The source reads; the only writes are the guarded mirror's (ledger, conditional writes,
read-back). Copying stays off until the portal switch is on, and a failed Garmin or calendar
read never deletes. This source never writes anything back to Garmin.

The mirror ledger has a nullable `pending_write` checkpoint. Before each provider mutation the operation, intended fingerprint, date and sequence are
committed while preserving the previous owned fingerprint. A process interruption, timeout,
changed ETag or failed read-back leaves the checkpoint available for recovery. The next complete calendar read settles it without
guessing: the object shows the intended content (verified), still shows the recorded content
(the conditional write or delete is tried again against its current ETag), or is gone
(absent). Any other content stays a conflict and is not overwritten. A delete also needs the
Garmin schedule read to have reached the copy's date, and a ledger row recorded for another
account authorizes nothing until the copy is adopted again under the current account.
Recovery compares the saved intent even when Garmin has a newer revision, then handles
that revision on the next pass. Third-party content remains a conflict.

Garmin write coverage comes only from the latest complete, validated, fully processed sync
receipt, including the actual date range and current raw IDs. Pending mapping, malformed
months, interruptions, stale receipts and historical-only backfills cannot authorize writes;
the cumulative historical `synced_until` is not proof. Garmin collection and mirror writes
share a cross-process lock. Creates/updates are bounded by the receipt; deletion also stays
inside the 183-day planning window. Without a receipt nothing is written until a successful
schedule sync records one. Preview projects the post-adoption/recovery
writes in memory and does not mutate the ledger or provider.

References: [CalDAV RFC 4791](https://www.rfc-editor.org/rfc/rfc4791),
[icalendar](https://icalendar.readthedocs.io/en/latest/how-to/usage.html),
[recurrence handling](https://recurring-ical-events.readthedocs.io/en/latest/user-guide/examples.html).

## RunSynergy (`runsynergy`)

The group trainings you give and join, from the running-group app RunSynergy. Set up in the
portal only: paste your personal calendar link from RunSynergy under **Settings → Sources →
RunSynergy**, and/or link its MCP (below). Read only: nothing goes back to RunSynergy. The link is checked every 60 minutes (`[schedule] runsynergy`), from two weeks
back to a year ahead. Each training becomes a `group_training` planned item, never counted as
planned training itself; one you coach becomes a workout proposal for that day's session
(see [FEATURES.md](FEATURES.md)).

**MCP link (#166).** Next to the calendar link, **Connect with RunSynergy** links
RunSynergy's own MCP server (its maintained contract). VibeSynergy is the OAuth 2.1 client:
it reads RunSynergy's discovery documents, registers itself once as a public app (dynamic
client registration, no secret), and sends the browser to RunSynergy's sign-in with PKCE
(S256) and `resource`. Sign-in, token and registration addresses from discovery must be
https (plain http only on localhost, for tests); the page follows only an https sign-in
address. The user signs in with their own login and two-factor step;
RunSynergy sends the browser back to `/api/runsynergy/callback` on the portal (its own https
address, else `http://localhost:<port>`). Tokens are kept in the encrypted secret store
`runsynergy` (`mcp_server`, `mcp_client`, `mcp_tokens`, next to the calendar link `feed`).
RunSynergy rotates refresh tokens and revokes the whole link when one is used twice, so a
refresh runs under the store's file lock and saves the new pair before letting go (like
Strava). A `401` refreshes once and retries. **Unlink RunSynergy** revokes the refresh token
at RunSynergy and deletes the link here; the calendar link stays. Its results and messages
go at once (an empty snapshot replaces them); its trainings go with the next sync of the
calendar link, or at once when there is no calendar link. Disconnecting the source ends
both links and removes the results and messages; the trainings stay, as they did before.

The sync reads RunSynergy's runner tools over the `mcp` client (streamable HTTP), one session
per dataset, only for the running groups where `mijn_loopgroepen` lists the role `loper`:

| dataset | tools | how often |
|---|---|---|
| `trainings` | `mijn_loopgroepen`, `mijn_vandaag`, `mijn_schema` (the two weeks before this one, this week and the next two) | every sync (60 minutes) |
| `results` | `mijn_resultaten` | at most every 6 hours (`min_age_minutes`) |
| `messages` | `mijn_berichten` | at most every hour |

`trainings` is one snapshot of both ways in. The calendar link wins: it carries the role per
event and the parts of the training. A training from the MCP is added only when the
calendar has nothing for that group on that day (same training number in the UID, same
kind, same start time or same title), so the same training never shows twice; it gets `rol`
`loper` and `via` `mcp`. The two weeks back keep last week's trainings after Monday (the
snapshot covers 14 days back and replaces all rows of the one before). When the MCP fails
the calendar link still syncs, with a warning in the log. When the calendar link fails
(for example `404`: stopped or renewed) the MCP part still comes in and the link's last copy
is kept, but the sync still ends with the error (`CalendarLinkError`), so the sync status
and the Sources card show it until the link works again.
`results` and `messages` become `runsynergy_item` rows (migration 0092), replaced with every
snapshot. The role per running group is read again on every sync and shown on the card; a
role that ends takes its trainings, results and messages along on the next sync.

Messages are kept for 60 days from their own date. They are private: they show under
Waiting for you (the last 7 days, read only, never
marked as read in RunSynergy) and through the athlete's own MCP (`vibesynergy_day`), never in
the AI coach's brief or a public text. Only the runner tools are read, so no other runner's
data reaches VibeSynergy. Coach tools (RunSynergy step 2: his groups, today with attendance)
are a hook only (`mcp_client.COACH_TOOLS`); until they are read, the trainings he gives come
from the calendar link, so the calendar link cannot be dropped yet.

**Trainings as events (#425).** The roles ticked under **Which trainings come in**
(`source_setting` `runsynergy`/`roles`, migration 0100: `coach`, `athlete`, both or none;
no row until chosen) decide which trainings become events. After every RunSynergy sync, and
right after the roles are saved, `query.runsynergy_events.reconcile` brings them in line,
through the same event writes as the portal (`race_events`, author `runsynergy`, with undo):
a training he gives (role coach or assistant) is a `coaching_session` event, one he joins
(role `loper`) a `group_training` event; only `soort` `groep`, from today on. Trainings of
one role and group on one weekday make a weekly series once there are two; a date with
another start time, or with his own event of that kind, is an event of its own and a
skipped date of the series. The link is kept in `calendar_item.links["runsynergy"]` (training or
series key, group, role, what RunSynergy last said per field, the skipped dates the sync
set, and per date the workout it wrote; that workout is also the date's explicit workout link, `calendar_item.workout_id`, #424), so a field he changed, a workout he edited or
skipped and an event he deleted are left alone. The event's workout is the placeholder
(`session` `{sport, duration_min}`) until the group schedule has content; then the trainer
workout (`group_training.build`) or the group's workout (`group_training.build_runner`) is
written as a planned session that day of the plan VibeSynergy leads. A cancellation skips
that session and removes the event (a date of a series is skipped). Nothing asks for a
replan. Until roles are chosen nothing is made and the workout proposals stay; once chosen
they stop.

## intervals.icu (`intervals_icu`)

intervals.icu is where VibeSynergy puts the active plan, so its workouts reach Zwift and the
other services connected there. Read: calendar events (cached in `icu_event`),
the workout library, and activities for which plan workout intervals.icu paired them with
and its compliance (raw archive, one payload per month). Fitness, fatigue, form, load and time in zones are VibeSynergy's own
(`query/fitness_model.py`, `query/own_load.py`); intervals.icu's are not read, and its
`wellness` dataset is not synced.
Writes (plan events, descriptions, opt-in private notes) are described under
`query/icu_plan.py`, `query/icu_notes.py` and `query/activity_effort.py`.

The plan is copied only when intervals.icu is connected and Settings → Sources →
intervals.icu → "Copy my plan to intervals.icu" is on (the preference
`intervals_icu.plan_copy`, on by default; #207). It covers workouts, week notes, weekly
targets, races and events. Switched off, nothing is copied any more and the next mirror run
removes the copies dated after today, so no other service keeps an old plan
(`plan_model.withdraw`). It deletes only events VibeSynergy made or took over by
`plan import` (the event carries the `external_id` of a plan or calendar item); today's and past copies stay, and one that could
not be deleted is tried again at the next run. Switched on again, the copies are made anew.

The API key and athlete id are entered on the intervals.icu card under Settings → Sources
and stored encrypted (`secrets/intervals_icu/api.enc`). The page only sees whether a
key is set and the athlete id. When `INTERVALS_ICU_API_KEY` and `INTERVALS_ICU_ATHLETE_ID`
are set in the service environment, `vibesynergy serve` copies them into the store once at
start (and logs that the environment entries can go); until then a read falls back to them
with a deprecation warning. The stored key wins.

Turn the source on under Settings → Sources (`[sources.intervals_icu] enabled = true`). A
scheduled sync runs every 60 minutes. The calendar window is 14 days back through 300 days
ahead. Basic auth uses username `API_KEY`; the key is not logged.

The whole calendar is one raw item (`events`, item key `calendar`), and each new version
replaces the previous one's `icu_event` rows. So every events fetch asks for at least that
full span, even when the sync was given fewer days (Refresh today, `vibesynergy_refresh` with a
period); a wider window is kept. A narrow fetch would otherwise leave only those days in the
cache and drop races, later weeks and the last days' workouts until the next full sync.
The raw item stays a complete copy of the plan, so `rebuild` gives the same cache.

### Missing activities to Garmin

With the target `garmin` of the preference `sync_targets` on (off by default), every new
activity VibeSynergy reads from a source other than Garmin is uploaded to Garmin Connect once
(`query/garmin_rides.py`), so Garmin's load, recovery and training status are complete. The
sources are the intervals.icu activities in the raw archive (the original file is read from
`GET /activity/{id}/file`, read only, gunzipped), imported files (the stored FIT, TCX or GPX
file) and Strava. Strava's API gives streams, not the original file, and Strava's API
agreement limits passing Strava data on, so by default an activity only on Strava is not sent:
its ledger state is `no_file` and the list says so. With the target's `strava` flag on as well
(the box "Also send activities that are only on Strava", off by default; the athlete takes the
risk of Strava's terms), VibeSynergy builds a FIT file from the activity's summary and stored
streams (`fit/encode.py`: file_id with manufacturer "development", records, one lap, the
session and the activity) and uploads that. An activity without streams (entered by hand on
Strava) becomes a private manual activity on Garmin with its type, name, local start,
duration and distance. A Strava activity waits two hours after its end first, so a copy that
reaches Garmin by itself is there to match; the audit line says `built: strava_streams` or
`strava_summary`. The same activity from two sources is sent once: the copy with the original
file first, then a Strava copy VibeSynergy can build a file for, then a copy without a file. Only activities that start after the switch went on (`since` in
the preference) are sent; there is no backfill. An activity Garmin already has (start within
2 minutes and duration within 2 percent, or a Garmin activity sharing at least 80 percent of
the longer one's time, such as a bike computer that recorded the same session; checked on the
Garmin activities read and on Garmin itself, or refused by Garmin as a duplicate) is skipped.
After the upload the new Garmin activity is read back and its id stored in
`garmin_upload_ledger` (its key is the intervals.icu id, or `<source>:<id>` for another
source); every upload is a `garmin.ride_upload` line in the audit log, and a failure keeps its
reason in the ledger and is tried again after an hour for three days.

The older preference `garmin_rides` (with `garmin_rides_since`) is read as this target: on
stays on with its start date, and the file is rewritten at the next save.

The switch is the part "Send missing activities" of the card Publish workouts (Settings →
Publishing and sync), greyed with "Connect Garmin first" while Garmin is not linked. A quiet
line shows the start date and the counts; behind it the ledger list has date, activity,
source and state (sent, Garmin already has it, no original file, failed), and "Remove from
Garmin" for what was sent (one confirmation; it works only on activities in the ledger). The
intervals.icu card (Settings → Sources) says whether the switch is on and links there.
Strava is the second target and intervals.icu the third (both below).

The parts every target shares (the switch and its start time, the candidates from every
source, the overlap test, the ledger, the retry rules, the audit line) are in
`query/activity_sync.py`.

### Missing activities to Strava

With the target `strava` of `sync_targets` on (off by default), every new activity VibeSynergy
reads from another source than Strava is uploaded to Strava once (`query/strava_uploads.py`),
through the official `POST /uploads` (FIT, TCX or GPX; `StravaClient.upload_activity`, then
`GET /uploads/{id}` until Strava names the activity). It needs the `activity:write` scope,
which Settings → Sources already asks for when Strava is connected; a connection without it
is greyed with "Strava needs permission to add activities" and a button that opens the same
Strava consent (no other sign-in). The sources are Garmin (its original file from the raw
archive, `activity_files`), imported files and the intervals.icu activities that did not come
through Strava (the file from `GET /activity/{id}/file`). An activity without an original
file has the ledger state `no_file` and is tried again for three days. Never uploaded: Strava
activities (`strava`, `strava_export`), and a Garmin activity that VibeSynergy itself put on
Garmin (and the other way round, the Garmin target skips a Strava activity VibeSynergy
uploaded). An activity waits two hours after its end first, so Garmin's own link to Strava
(or any other service) has put its copy there and VibeSynergy has read it. Then it is skipped
when VibeSynergy has read a Strava activity with the same start (within 2 minutes and 2
percent duration) or sharing at least 80 percent of the longer one's time, when Strava's own
activity list has one, or when Strava refuses the file as a duplicate. Only activities that
start after the switch went on are sent. The ledger is `sync_upload_ledger` (target
`strava`; the key is `<source>:<id>` or the intervals.icu id; the Strava activity id and upload
id are stored as text); every upload is a `strava.activity_upload` line in the audit log, and
a failure keeps its reason and is tried again after an hour for three days. An upload Strava
is still processing after a few checks is `unverified` and never sent twice: the next runs
ask Strava for that upload again until it names the activity (`sent`) or refuses the file.

Strava's API has no call to delete an activity, so Undo cannot remove the uploaded activity:
it takes it off the ledger (state `removed`, never sent again, also not as the same activity
from another source) and the list links to it on
Strava, where the athlete deletes it. Activities are uploaded with Strava's defaults for the
account (who can see them is set on Strava). The uploads count against Strava's rate limits
like every other call.

### Missing activities to intervals.icu

With the target `intervals` of `sync_targets` on (off by default), every new activity VibeSynergy
reads from Garmin or an imported file is uploaded to intervals.icu once
(`query/intervals_uploads.py`), as its original file (FIT, TCX or GPX), through
`POST /athlete/{id}/activities` with the API key from Settings → Sources
(`IntervalsIcuClient.upload_activity`). The key needs no other permission. The file comes from
the raw archive (Garmin's `activity_files`) or the imported file; a Strava-only activity (Strava
gives no original file) or a Garmin activity without a stored file has the ledger state
`no_file` and is tried again for three days. Never uploaded: intervals.icu activities, a Garmin
activity VibeSynergy itself put on Garmin, a Strava activity VibeSynergy itself put on Strava
(and the other targets do not send on an intervals.icu activity VibeSynergy uploaded). An
activity waits two hours after its end first, so intervals.icu's own Garmin or Strava link has
brought its copy. Then it is skipped when the intervals.icu activities VibeSynergy has read
(the raw archive) or intervals.icu's own activity list have one with the same start (within 2
minutes and 2 percent duration) or sharing at least 80 percent of the longer one's time. Only
activities that start after the switch went on are sent. The ledger is `sync_upload_ledger`
(target `intervals`; the key is `<source>:<id>`; the intervals.icu activity id is `remote_id`);
every upload is an `intervals.activity_upload` line in the audit log, and a failure keeps its
reason and is tried again after an hour for three days. intervals.icu de-dupes uploads on a
hash of the file: when it had the file already (it answers 200, not 201, and names the existing
activity) the activity is `skipped` and its id is not kept. Only an upload intervals.icu answers
with 201 and exactly one activity is `sent`; any other answer (no activity named, or several,
as for a multisport file) is `unverified`: never sent twice and not removable.

Undo (`DELETE /activity/{id}`) deletes exactly the activity named in the ledger, nothing else;
an activity already gone counts as removed, and an undone activity is not sent again.

Each plan workout's `external_id` is `<date>:<sport>`. Brick parts add `:fiets` (bike) or
`:loop` (run) and share that calendar date as `session_key`. VibeSynergy's own plan writes
`<plan>:<date>:<slot>`; a slot `ms<n>-<sport>` (`ms1-swim`, `ms2-ride`, `ms3-run`) links the
sessions of a planned multisport in order (#74). Events with no `external_id`
are cached too, with `source` `other`. Plan events (they have an `external_id`) use
`source` `plan`. The cache key is the intervals.icu event id. `external_id` is indexed.

Only the copy of VibeSynergy's plan writes there; no MCP tool or page does (#207). It creates,
updates and deletes one event at a time, by event id: the cached version has to match, and the
live event has to match that cache, or the write is refused and tried again after the next
sync. There is no bulk upsert. Each write stores the before and after snapshot on the audit
log. Writes wait about a second between calls.

A Garmin workout with the same name and date as a plan workout is the copy intervals.icu
pushed. It is folded into that plan workout so it is not counted twice. Any other Garmin
workout on a plan day is listed as not in the plan; nothing is deleted on either side.

Morning check-ins stay in VibeSynergy: they are not written to intervals.icu. RPE and Feel are not read from or written to intervals.icu either (see below).

**RPE and Feel.** From Garmin (`directWorkoutRpe` 10-100 and `directWorkoutFeel` 0-100, 100
very strong, converted to RPE 1-10 and Feel 1 Strong … 5 Weak) or entered in VibeSynergy,
which is always possible and wins over Garmin's value (that stays visible as the other one).
Garmin is not written: `garminconnect` has no call for them. With no value from either,
the activity's `effort` carries a `suggested` value for RPE (from the heart-rate zones and the
length of the session) and, against a planned zone, for Feel. It is never stored and never
counts as your RPE or Feel for the plan comparison.

**Private notes (opt-in, off by default).** intervals.icu has no private activity note:
the description and activity chat follow the activity's visibility. Wellness `comments` can
be private: the athlete setting "Private wellness data" (`private_wellness_keys`) hides the
listed fields from everyone but the athlete and their coaches. With Settings → Sources →
intervals.icu → "Copy my diary notes to intervals.icu" on, the athlete's own notes for a day
(not the Garmin/Strava imports) go to that day's `comments`, and only while `comments` is in
`private_wellness_keys` (read before every write). An existing comment is only replaced
when it is still what VibeSynergy sent last (audit `icu.wellness_comments`). Garmin has no
private note field (the description follows the activity's privacy), so notes stay in
VibeSynergy there. While `comments` is not in `private_wellness_keys`, nothing is copied: add
Comments to the private wellness fields in intervals.icu first.

## Maximum heart rate from your streams

The max-heart-rate suggestion on Training → Zones & thresholds (and the maximum under About you and
the drift signal the coach reads) is not the activity summary's maximum: an optical or strap
sensor now and then reports a few samples far above anything the heart did, and the summary
keeps that one sample. VibeSynergy reads the per-second heart-rate stream of one sport's own
activities of the last 12 months, the stream with the highest reading first, and takes:

1. samples between 30 and 230 bpm only;
2. minus every sample more than 12 bpm above the median of the samples within 15 seconds on
   either side (a real maximum is reached by a climb, so its neighbours rise with it; a spike
   has calm neighbours);
3. the best mean over any 10 seconds of what is left, with samples over at least 70% of the
   window. One reading never fills a window by itself, so a stream with a reading only every ten
   seconds or more gives no held maximum.

An activity without a stream, or with too few readings in it, falls back to its summary
maximum, but only when another session of the same sport that year is within 10 bpm of it (by
its stream, when it has one); a lone high value is not trusted. A peak below 100 bpm is not
offered as a maximum. Without a maximum in your zones, a peak is offered only when the year holds a
maximal effort of that sport (marked as a race or test, or an effort of 9 or 10), or when it lies at
least 5% above that sport's own threshold heart rate: ordinary training shows how hard it was, not what the
heart can do.
The rule lives in `src/vibesynergy/query/hr_peak.py`; the knowledge base holds no value for it
(these are checks on data, not coaching values). Cadence and speed are not used as extra
checks. The values are defaults chosen from the following; a peak is never a replacement for
a maximal test, only a lower bound, so the suggestion only ever raises the plan's value.

- Robergs RA, Landwehr R. The surprising history of the "HRmax=220-age" equation. Journal of
  Exercise Physiology online 2002;5(2):1-10. Age formulas carry an error of 7-11 bpm and
  have no scientific merit for an individual, so the maximum is taken from the athlete's own
  data, not from a formula.
- Gillinov S, et al. Variable accuracy of wearable heart rate monitors during aerobic
  exercise. Medicine & Science in Sports & Exercise 2017;49(8):1697-1703.
  doi:10.1249/MSS.0000000000001284. The accuracy of optical wrist and forearm monitors varies
  with the exercise and is below that of a chest strap, so one reading is not evidence of a
  maximum.

An ignored suggestion (the same value from the same activity) is stored as a row of the
thresholds history with status `ignored`; undoing it sets `withdrawn`. No extra table.

## Strava request budget

Strava's known request-budget deadline is checkpointed locally beside its source credentials
(`request_budget.json` contains only a reset timestamp and fixed status text). New clients and
service restarts respect the same deadline; a shorter concurrent deadline cannot shorten an
already known longer wait. Both near-limit response headers and explicit HTTP 429 responses
set it. The stored deadline expires naturally, after which requests resume without an OAuth
reset. A checkpoint write failure preserves the successful provider reply and in-process
backoff, while logging that cross-process persistence failed. This coordinates VibeSynergy's
known deferral; it does not reserve quota against other applications or guarantee freshness
while Strava rejects requests.
