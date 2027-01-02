# What VibeSynergy does

Every feature, by area. Kept current with each change: a pull request that adds, changes or
removes a feature updates this list and [CHANGELOG.md](../CHANGELOG.md) (see
[CONTRIBUTING.md](../CONTRIBUTING.md#versions-and-changelog)). Details per area are in the
linked documents.

Status: beta (version 0.1.0-beta.0.N, see Versions below). The portal is in Dutch and English.

## Installing, updating and access

- **Install** as a container (Windows, macOS, Linux; amd64 and arm64), with `uv tool install`
  (macOS, Linux) or from source. Step by step for people and for AI assistants:
  [INSTALL.md](../INSTALL.md).
- **First login** by a one-time link from `vibesynergy init --email …` (valid 24 hours); a new
  one with `vibesynergy login-link`. **Password reset from the terminal**:
  `vibesynergy password-reset` mails (or with `--show`, prints) a 15-minute one-time link to
  choose a new password without the old one, clears the login lockout and audits
  `auth.reset.cli`; `--reset-mfa` also turns the second step off, removes every passkey, disconnects your own sign-in service and logs out every
  device at once (a
  plain reset says that passkeys keep working). Command line only (shell
  access is the proof), not in the portal or the AI apps.
- **Login**: password, or a one-time link by mail; "Forgot your password?" by mail.
  Optional second step: an authenticator app (TOTP) with 10 backup codes and a code by mail,
  each on or off by itself. With both on, sign-in asks for the app first and offers "send a
  code by mail instead"; a backup code works too. A passkey login still skips the second step.
  Setting up the app survives a reload or switching apps: the pending key is kept encrypted on
  the server for 30 minutes, only for the session that started it, and Settings → Account picks
  it up again (or cancels it). Every method turned on or off is mailed to the account's address
  with the source address and device; turning one off asks the password.
- **Login ran out**: every page and every failed save shows **Log in again**; it brings you
  back to the same page, with what you typed. The "Check and save" card, the sheet of a
  starting weight and the sheet of a calendar item or a planned session open again with
  **Restore**. What you typed stays in that browser tab, only for you, until you save or cancel.
  With a second step on, a reset stores the new password only after that step passed. A new
  password and "log out everywhere" also end every unused login link, reset link and mailed
  code sent before (#310).
  Brute-force brake (an address with too many wrong attempts waits 15 minutes; wrong
  passwords for your email from elsewhere only slow new places down, up to a minute, and
  never your own devices), sessions per device (log out one or all), a mail on a new login.
- **Passkeys** (#405): "Log in with a passkey" on the login page (and among the address
  field's suggestions where the browser offers that) with Face ID, a fingerprint or the
  device's PIN; no address or password needed. A passkey replaces the second step, also when
  that step is on; a password login keeps its second step. User verification is required, so a
  passkey that does not check who you are is refused. The same brake on failed attempts, the
  same audit log (`auth.login.passkey`) and the same mail on a new login as the password;
  adding or removing a passkey is mailed too, with the address, device and browser it came from ("via your server's proxy (address unknown)" when only a proxy was seen). Behind more than one proxy, `[server] trusted_proxies` lists the proxy ranges whose `X-Forwarded-For` is believed. Starting passkey sign-ins is limited per visitor. The sign-in limits count an IPv6 visitor per /64 network.
  A passkey works on the address it was added on (INSTALL.md, "Passkeys and the address").
  Passkeys are supported only in a top-level window on the portal's own address; an embedded or
  cross-origin sign-in is refused (#677).
  Not behind share links; linked AI apps and their sign-in are unchanged.
- **Your own sign-in service** (#1139): an extra "Log in with …" button for someone who runs an
  OpenID Connect service, off until `vibesynergy sign-in-service set` names one (`status` shows
  the addresses to register there, `off` stops it). Connect it in Settings → Account with your
  password and a fresh sign-in at the service; a person it does not know here is told so and
  never gets an account. Such a session counts for at most an hour, then the service is asked
  again; signing out there ends it. A strong sign-in there replaces the second
  step here, for the `acr` values given with `--strong`. Every other way in keeps working, also when the service does
  not answer. How it works: [own-sign-in-service.md](design/own-sign-in-service.md).
- **Unsaved drafts belong to the signed-in athlete** (#677): what you typed and have not saved
  stays in this tab under the athlete's id (`vs:draft:<athlete>:…`, `session_state.js`). A
  reload, or signing in again after the session expired, keeps it; a different athlete on the
  same tab never sees it. A share link opened in the same tab leaves it alone and does not show
  it. **Log out**, **Log out everywhere** and a session revoked elsewhere
  clear the drafts, the chat text not sent yet and the pending notification target
  (`clearSessionBound()`).
- **Settings → Account**: change the password and the second-step methods (each asks the password again),
  add passkeys (a full login and the password again; each with its own name, when it was
  added and last used) and remove them with one confirmation (the password keeps working),
  see and end your sessions.
- **Updates**: Settings → System → About this version shows waiting updates with what they
  bring (checked hourly in the background, or at once with **Check for updates**; when GitHub does not answer, the button says so and the next check is ten minutes later) and has **Update now** (one click when you are logged in; without a portal login it asks your password, or the coach passphrase when there is no account). On the command line
  `vibesynergy update` (`--check`; `--rev <commit|tag>` installs that revision instead of the newest `main`; it never pushes, tags or releases). An update waits for a running AI coach answer or report
  (#422; `--no-wait`, `--force`); one cut off anyway keeps what it made and a plan goes on by
  itself after the restart. Each update backs up the database right before the migrations and logs what
  it did (the newest 20 update logs are kept); a failed migration puts the backup back only when nothing else wrote to the database
  since (#305), otherwise it leaves the database as it is and says so. An update reports
  "ok" only after the restarted service has shown the new commit and database revision (and a
  start after the restart); otherwise the record says which of installed, migrated, started and
  verified are done, as a partial update. A container updates by pulling the new image.
- **Versions and "What changed"** (#140): the version (`0.1.0-beta.0.1`, `0.1.0-beta.0.2`, …;
  at most one a day, #205: the first release run of a day that brings new changes adds one to the
  last number, later ones that day wait for the next; `--urgent` makes one anyway) is at the bottom of every
  page with the commit, in `vibesynergy --version` and `vibesynergy version` (`--details` adds the commit and a fingerprint of the installed dependency set), `/version`, the
  MCP server information and Settings → System → About this version. The maintainer's
  **Release** workflow in GitHub Actions (or `vibesynergy release`) makes the release from merged pull requests: the next number with the
  date, the tag `v<version>`, and it prints "old → new" with what changed. A server update
  only installs a revision and never releases. After an update the
  first page you open shows a card "What changed in version …" once (kept per account);
  after that every version's changes are under Waiting for you → Notices. No push, no mail.
  AI coaches and AI apps read what changed for them in `vibesynergy_coach_handbook`
  (`what_changed`) and in the MCP server information.
- **Demo data** to look around without accounts: `vibesynergy init --demo`, then
  `vibesynergy sync demo`: three months of synthetic runs and rides with streams and a route,
  sleep, HRV, resting heart rate, steps and weight. The sessions are named in Dutch with the
  Netherlands region and in English with the other regions.
- **Get started**: a card on the start page with the first steps (a source, your zones,
  your AI coach, your goal), what is done and a link each; it can be put away. It stands on the
  coach screen too, where zones and goal are done in the conversation; "show the first steps"
  brings it up in the chat (#1049).
- **Backups**: `vibesynergy db backup` (online, safe while running). A copy is written under a
  temporary name, checked (integrity and migration revision) and flushed to disk, then renamed;
  only complete copies count and only older complete ones are rotated out.
  `vibesynergy db restore-drill` restores the newest one into scratch space and prints the
  restore time and the copy's age, no content.
- **Support bundle**: `vibesynergy support bundle` writes one zip for a bug report (version,
  setting names, database, sync and job state, earlier updates, recent warnings and errors). No
  secrets, personal data or message text go in, and nothing is sent anywhere.
- **Reaching it from other devices**: behind HTTPS (a reverse proxy or Tailscale), with the
  name in `[portal] hosts`. The portal itself only listens on the computer it runs on.
- **One own address** (#117): the canonical address (`[server] canonical_url`, else the first
  `[portal] hosts` domain, else the tailnet name) is in every link VibeSynergy shows or sends:
  login and reset mails, alert mails, notices, push, the coach report links and MCP
  `meta.portal_url`. Other names (the tailnet name, more `[portal] hosts`, `[server] aliases`)
  are aliases: an explicit list, accepted as host and origin, never used for links; any other
  Host is refused. Settings → System shows the address and "Also reachable at".
  `[server] redirect_aliases = true` sends portal pages opened on an alias to the address.

## Sources

Details: [SOURCES.md](SOURCES.md).

- **Garmin Connect**: activities with streams and laps, the steps of a structured workout
  and the rounds of a HIIT class, daily health (sleep, HRV, resting heart rate, stress, Body
  Battery, naps, readiness with its morning factors, steps, intraday heart rate), Garmin's own
  training model (acute and chronic load, load focus, running tolerance, endurance and hill
  score, heat and altitude acclimation, lactate threshold and cycling FTP history, running
  economy, cycling ability), zones and thresholds, the training calendar, gear. The
  stamina curve is archived daily, as are your Garmin courses and gear details. Health Snapshot sessions and ECG recordings are left alone unless you switch them on (`extra_datasets`); then they are archived only. History from the API or from a Garmin
  account export.
- **Garmin backup**: save your own key for Garmin's official Personal API under Settings →
  Sources → Garmin → Backup with your own Garmin key (#907). When the normal connection has
  brought nothing in for a day, your workouts, sleep, HRV, heart rate, day summary, VO2max and
  weight come in through the key; it stops by itself when the connection works again. Training
  readiness and training status are missing meanwhile, and the Garmin card says so. It only reads.
- **Missing activities to Garmin**: with the switch on (Settings → Publishing and sync, off by
  default), every new activity from your other services (intervals.icu, imported files) that
  Garmin does not have goes to Garmin Connect once, so its training load, recovery and
  training status are complete. Only activities after the switch went on are sent. Garmin
  already having it (also when a bike computer recorded the same session and started earlier
  or stopped later) means skipped. An activity only on Strava has no original file and is
  shown as such, unless you also tick "Also send activities that are only on Strava" (off by
  default; Strava's API terms limit passing its data on): then VibeSynergy builds a file from
  Strava's data two hours after the activity ends, or a manual activity on Garmin when there is
  no recorded data. The list behind the switch has "Remove from Garmin" to undo one upload
  (details in SOURCES.md).
- **Missing activities to Strava**: the same part of Settings has a switch per target; the
  Strava one (off by default) adds every new activity from Garmin, imported files and
  intervals.icu that Strava does not have to Strava once, as its original file, two hours
  after it ends (so Garmin's own link to Strava has time to bring its copy). An activity that
  Strava already has, also from another device or through that link, is skipped, and nothing
  from Strava ever goes back to Strava. An activity without an original file is shown as such.
  The switch is greyed with its reason when Strava is not connected, or with the button to give
  the permission to add activities. Strava's API cannot delete an activity, so Undo stops
  VibeSynergy keeping track of it and links to the activity on Strava, where you delete it
  yourself (details in SOURCES.md).
- **Missing activities to intervals.icu**: the third switch of that part (off by default)
  adds every new activity from Garmin and imported files that intervals.icu does not have to
  intervals.icu once, as its original file, two hours after it ends. An activity intervals.icu
  already has, also through its own Garmin or Strava link or from another device, is skipped;
  an activity without an original file (only on Strava) is shown as such. Undo deletes the
  activity on intervals.icu again (details in SOURCES.md).
- **Withings**: weight and body composition, blood pressure.
- **Strava**: activities, gear with mileage; history from the account archive, with the
  workouts' photos and videos. What comes from Strava's API shows in the portal and is not
  read by the AI coach or an AI app, because Strava's API policy does not allow it; the account
  archive and the copy from your watch are.
- **intervals.icu**: where VibeSynergy puts a copy of the active plan, so its workouts reach
  Zwift and the other services connected there. A one-way mirror: its events are never read
  as the plan, the week notes, the targets or the races, and a change made there changes
  nothing in the advice, the reports or the AI coach (#111). Read: the workout library, which
  plan workout an activity was paired with, and its calendar to check the copy. Not read:
  fitness, load, zones, RPE/Feel, compliance. The copies are kept in the audit log, not on
  the Coach page: Settings → Sources → intervals.icu shows when the last copy changed
  something and how many changes it made, with what was copied under Details (#141). The
  copy is optional (#207): **Copy my plan to intervals.icu** on that card, on by default.
  Switched off, nothing is copied and the copies from tomorrow on are removed there; your
  plan, and the workouts VibeSynergy puts on your Garmin itself, stay as they are.
- **RunSynergy** (the running-group app): the group trainings you give, read from your personal
  calendar link (Settings → Sources → RunSynergy). **Which trainings come in** (#425): tick
  "I am a coach", "I am an athlete" or both. Each training of a ticked role becomes an event
  by itself, with no step to adopt it: one you give a "Coaching a session" event (nothing in
  the plan moves, light load) with the trainer workout, one you join as a runner a "Group
  training" event with the group's workout (the event row offers to let the AI coach fit the
  weeks around it). Trainings on the same weekday become one weekly event; a single
  training on another day (a substitute turn) is an event of its own. Until the group
  schedule has the content for that day, the workout is a placeholder (kind and minutes)
  that never goes to the watch; then it is written as a planned session that day (a
  "Training geven" session already in the plan takes it). A change or cancellation in
  RunSynergy updates or removes the event and its workout; its title, time, kind and repeat
  are RunSynergy's and it is not deleted in VibeSynergy (#424 phase b), while your notes and
  your version of its workout stay yours. A date you took out of the plan (a skipped date of the series) is left out of the link's own list of trainings too. A training never makes a second event: not when
  both ways in report it, and not when you already made an event of that kind on that day
  (it is linked, never converted). In the group's workout the easy part between blocks (a
  jog, dribble, walk or DL1 between pyramid blocks, in a repeat, or what is left of a clock
  repeat) is a recovery step on the watch, not a running interval (#447); the words that
  mean easy are in the workout method article (`[group_training]`), and a changed build is
  written to the session on the next run. Each such event says "From RunSynergy"; every change is
  in the log with Undo. A role that is not ticked brings nothing in; until you choose, the
  trainings you give stay workout proposals as before:
  a trainer workout with no target: warm-up (with
  technique) and cool-down until lap, the core in time steps, one per block of the group
  schedule, so you can blow the whistle; each step says what the runners do, and the
  session's name gets the workout's length (#235). Adopt it on Today, under Waiting for you or on
  Planning, and it reaches the watch and counts as planned. Each proposal shows its day and
  start time ("do 20 nov, 19:30"), says when that day has passed or already has another
  session in the plan, comes as a notice (portal and push), and is in the MCP plan view
  (#113). Read only; the link is kept encrypted.
  **Connect with RunSynergy** (#166) links RunSynergy's MCP with your own login and
  two-factor step (OAuth, no keys): the trainings you join as a runner (added to the calendar
  link's, never twice), your Cooper tests and race results, and your messages with the group coach
  (under Waiting for you, read only and private). The card shows your role per running group,
  read again on every sync. The AI coach's brief and the MCP views (`vibesynergy_day`,
  `vibesynergy_plan`, `vibesynergy_calendar`) carry the trainings with your role in each and
  your results. The calendar link stays as the fallback and for the trainings you give.
- **CalDAV calendars** (e.g. iCloud): events on the calendar; optionally a copy of your
  VibeSynergy plan (sessions, races and events of the whole season) in a chosen calendar
  (#229; before: the Garmin schedule, whose copies it replaces from today on).
- **Calendar subscription (iCal feed)** (#132): a secret link (Settings → Publishing and
  sync) for Apple Calendar, Google Calendar, Outlook and others: every planned session of
  the season with its name, sport, planned duration and the full workout text, "can still
  change" beyond the plan horizon, the races and events as all-day events (a training that
  is also a planned session, such as a RunSynergy training with its workout, only once, as
  the session) and the week notes. Make a new link (the old one stops at once) or stop it. Needs the public address.
- **Files**: FIT, GPX and TCX, by upload, by a drop folder or by import
  (`vibesynergy import files <folder>`).
- **One activity per session** across all sources (Garmin, Strava, files, trainer apps such as
  MyWhoosh and Zwift), with the best source per measurement (`Settings → System → Best source
  per measurement`).
- **Sync**: on a schedule per source, webhooks where a source offers them, a job queue, re-sync
  of any period, problems with a retry, a coverage map per month (Settings → Sources → Status).
- **History**: per source an estimate and two ways to fill the past (API month by month, or
  the account export), resumable.

## Finding your way

- **Five homes** (#247): **Today · Plan · Training · Health · Coach**. Plan has Week,
  Calendar, Events, Build a plan and Progress; Training has Activities, Form,
  Performance, Zones & thresholds, Workouts, Routes and Gear; Today has Today and Diary (#336; the Diary says a note first, #463; its search is the Search page in the More menu); Health has Recovery & sleep, Body and
  Complaints; Coach has Messages, Conversations, Memory and Log. The More menu has the Knowledge base, a wiki with Methods, Workouts, Articles, Rules, Sources and Changes. The tab's name
  in the menu is the page's title.
- **On a phone** the five homes are a bar at the bottom; the header keeps + (quick add), the
  bell (Waiting for you) and **More** (Search, Insight: Metrics, Correlations and SQL, and
  Settings). On a laptop the homes sit in the header, with search and the gear next to More.
- **Tabs** are one row under the header (sideways scrolling on a phone), and each home opens
  on the tab you were last on (on that device).
- **Refresh and Compact** (#618): two small icon buttons (each with an accessible name and a
  tooltip) on the left under the header. Refresh draws the page again. Compact, shown only on a
  screen with collapsible parts, switches between Compact (one part open at a time, the default)
  and All open; it is remembered per screen, the same on every device. The More menu
  shows its sections collapsed, one open at a time; it opens on the section of the page you
  are on.
- **Each screen remembers what you opened** (#960): the sections you open or close by hand stay
  that way the next time you open that screen, in every browser and on every device (kept on the
  server in `portal-open-parts.json`, next to the preferences). The day, activity or article
  shown does not matter: the screen is the same. A link to one section still opens that one.
  The days in the week view, menus and small forms keep their own default, so today is the day
  that is open. A shared view starts from the defaults and changes nothing.
- **Coming back keeps your place** (#340): back from another app, the page keeps the
  sections you had open and where you scrolled, through the automatic refresh of a data
  page and also when the phone threw the page away and loads it anew (kept per tab in
  `sessionStorage` for 12 hours; a reload by hand still asks before putting typed input
  back). What you typed in the plan builder comes back without asking.
- **Old addresses keep working**: `#/calendar` opens Plan → Calendar, `#/diary` Today →
  Diary, and the older ones still redirect; share links open the same pages as before. The
  order of the homes and tabs, and which tabs show, are set under Settings → System → Menu.

## The day and the start page

- **Check-in and next workout, always**: the start page asks how you feel and shows your next
  workout, with how it should feel, also before any source is connected and on a day without
  training. The steps to get started stand below them.
- **Planned workouts open on the start page**: click one under Planned to fold open its
  steps, as in This week.
- **Reading a workout**: everywhere a planned workout opens, it says in plain words what to do,
  with a bar of its blocks to scale and per block how it should feel, from 1 to 10 and in how
  well you can talk. With your zones set, your own heart rate, pace or power stands beside it;
  without them only the feel shows, and a shared view never shows your own values. The zones
  and percentages the plan is written in are behind "Zones and percentages". The feel of each
  zone comes from the `[feel]` table of the knowledge base article `workout-method`.
- **Changed workouts**: a workout marked "changed" says why underneath (harder, longer,
  shorter, another distance or intensity, or another workout than planned).
- **Planned against done**: under each done or changed workout on the start page, the day
  view and in This week, two lines: "Planned:" with the planned main set (3x300 Middel,
  25' Z2) and "Done:" with what was done (sport, distance, time, the main sets from the laps,
  RPE). The content counts, not only the size: the planned steps are compared with the laps,
  so other sets or intervals in place of a steady session make it "changed". Too few laps to
  judge: "done, not checked". Two sessions of one sport on a day with two activities of that
  sport are paired by length when the lengths tell them clearly apart; otherwise both stay
  "uncertain" until you say what an activity was (its purpose on the activity page, or in
  the chat with your AI coach).
- **Length and distance of a planned session**: its own fields come first. Without them the
  title is read: "90 min" or "13.5 km" is the total, and "1 hour 30 min" is one length of 90
  minutes. "6 x 3 min" or "4 x 1 km" names only the main set (18 minutes, 4 km): the total
  stays unknown, because warm-up, recovery and cool-down are not in the title, so the main
  set is never shown or counted as the whole session.
- **Today** (`#/dashboard`, Vandaag; #247): six tiles in the athlete's order: Advice and
  plan, Check-in, Recovery, Form, Ahead and Complaints (only with open complaints; #463). Each open complaint or illness is a tile of its own right after the check-in (#911): the latest score, the trend, what it means for training and a one-tap "today? better / same / worse" that goes into the same log as Health → Complaints (a complaint without a score yet asks for the score). Below it, **Change pain score** changes today's score and keeps the rest of the day's entry, and **Resolved** closes the complaint, with Undo (#959). Resolved, its tile is gone the next time the page is drawn. A check-in filled in for today moves to the bottom, with the complaints, once each has an entry for today; until then both stay up. Under the check-in is one say-it box (#463): write what happened, or tap "I'm ill" (a choice saves at once, as on Health → Complaints) or "Something hurts". The AI coach reads the words into a draft card, a note with tags, a complaint, an illness or a calendar item (a training, an activity, a race or event, a calendar note), that you check and save with one tap (`today_say.js`, `POST /diary/draft`, nothing is stored until Save). Fields it filled carry a small mark with the name "Filled in by your AI coach"; a pain score is never filled in and a complaint needs the score you choose; tags on a saved note have Undo. The plain fields are there at once: when the AI coach is slow, fails or is not set up, your words stay and you fill the fields yourself. The box is the same component as the Complaints message field (`say_box.js`). Every tile
  is one row of an accordion (#168, `dash_tile.js`): closed, its title and one live line of key
  figures; one tap opens its details and closes the tile that was open, so one is open at a
  time. The first time, the page opens with today's advice open; a check-in still to fill in stays an open card
  until it is done, then becomes a tile whose line gives the answers. A link with
  `?section=<tile>` (also the former `calendar`, `week` and `upcoming`, which open Ahead) opens that tile. Once you open
  or close a tile yourself, the page opens that way on every visit and device (#960).
  Closed lines: the advice itself; the recovery summary; form with its zone ("Form -5 · High
  risk", the zone named by the server from the knowledge base, never colour alone); how the
  week goes and the next day with something planned; in a shared view that may not write, each complaint with its last pain. Opened: Recovery
  shows HRV, sleep and resting heart rate against your usual and last night; Form shows form,
  fitness and fatigue against a week ago, the last six weeks with the projection to the races,
  the ramp rate and this week's load per sport, and the way to Training → Form (#230); Ahead
  (the former This week and Coming up, #463) shows the week with a bar per sport, the day strip, a new best of the last 12 months and the way to
  this week in the calendar, and the days after this week. **The day in numbers** for today is a closed row at the bottom of Health → Recovery & sleep: the key numbers with 14-day sparklines,
  the timeline and other measurements (notes are in the Diary, weight, blood pressure, girths and skinfolds under Health → Body). "Get started" shows only while a setup step is open and you have not put it away. A group training waiting for a decision is one line to Waiting for you.
  Tiles can be reordered and hidden ("Arrange the start page", each with a one-line hint); a
  tile without data takes no space and one line at the bottom names it. Body, best efforts,
  the diary and the calendar have their own pages. Another day shows its plan and what was
  done, its coaching and the day tile (the key numbers, that night, the timeline, what you noted) for that day.
- **Form zones** (#247): form is named by one of five zones everywhere (Overgang, Fris,
  Grijze zone, Optimaal, Hoog risico), on form as a percentage of fitness. The bounds come
  from the knowledge-base article `form-zones` (added once by migration 0077); without valid
  bounds no zone is named. In the first four weeks of training there is no zone, no load ratio
  and no warning that load rises fast, on the start page, under Form, in the advice and in the
  MCP answers: there is nothing to compare with yet, and one sentence says so.
  Every night gets an automatic sleep check (heart rate all night, the usual bedtime and
  wake time, plausible sleep stages, HRV over the night, a night updated later, the check-in
  against the measurement): a night that may be off, incomplete or badly recorded is shown
  with the reason, and you answer "Yes, incomplete" or "No, it's right" (undo possible; also
  over MCP). A night from another source than Garmin is checked on its usual times, stages
  and the check-in. Sleep, HRV, readiness or resting heart rate of a badly recorded or incomplete
  night do not count for the advice. A check is counted again when the exact usual bedtime
  or wake time, the time zone or the method version changes, not only when they move by a
  quarter of an hour.
  Time in zones keeps nothing for a stream file that is missing: it is counted once the file
  is back, and again when the file at the same place changes.
  A night Garmin updated after its first reading, and a readiness that is the reading after
  training instead of the morning one, are named in the advice; the morning reading counts.
  A finished session is judged on how hard it was, not only how long: longer at a low effort
  is done, time above the planned zone is harder than planned, and the advice says which.
  Under a safety restriction the text follows its cause: a reported complaint, pain or
  illness points to a physio or doctor; measurements alone are about recovery; load alone
  about load.
- **Today's advice without a watch's own scores** (#322): it rests on HRV, sleep and resting
  heart rate; a readiness score from a watch is a note beside them. Without night measurements
  the advice follows your check-in, and with neither it says that your recovery is unknown and
  leaves the plan as it is.
- **Today's advice from your AI coach** (#89): with the setting "Daily advice" on AI (the
  default), the AI coach's advice decides the colour, the safety level and the reasons. When
  there is no valid advice from it, the fixed rules give it and the page says why (no advice
  yet, the run failed, the advice was incomplete, the AI is off, budget or service
  unavailable, or something new came in after it). Pain, illness or a complaint after the
  advice starts a new AI run at once. Under "Why this advice": where the AI and the rules differ.
  **Update advice** syncs every source, then asks the AI coach for new advice, with its
  progress. The start page, the Coach page, `vibesynergy_today` and the mail show the same
  advice. On its own, the AI coach can never make illness, a red-flag complaint, pain of 7
  or more, an injury that changes how you move, or a complaint getting worse milder than
  the rules.
- **Pain 3 and 4 (#684)**: the diary's warning on a complaint starts above 3/10 (4 and up),
  while the day's advice is more sensitive: from 3/10 it names the pain as something
  to weigh before hard work, without making the day stricter (you decide), and from 7/10 the
  day (or the loading sports) rests. A complaint that gets worse, or that changes how you
  move, still gives clear advice. The numbers are defined once
  (`query/injury_assessment.py`) and explained in the `injury-method` article.
- **Pain per complaint and per sport** (#328): each open complaint is judged on its own.
  High pain that is short, comes and goes and only with some movements, while rest is
  quieter and nights are free of it, rests only the sports that load that spot (from the knowledge-base article
  `injury-method`); other training stays easy, and the advice recommends having it assessed
  by a physiotherapist or doctor. Constant pain, pain at rest, during or after exercise or
  at night, pain that radiates or gets worse, and anything not known still rest the whole
  day. The advice lists per complaint what triggered it, which sessions rest and why, what
  stays fine and what must be true to resume; a planned session in a resting sport is named
  to skip. Without the knowledge-base rule the whole day rests and the advice names the
  missing rule. The AI coach can never keep a session in a resting sport, does not cancel an
  adapted session that spares the spot, and reconsiders sessions it skipped on an older
  reading by proposing them, never on its own.
- **Any day** (`#/dashboard/<date>`): past days with what happened. A day ahead opens the
  calendar's Day view (#466); a shared view without the calendar keeps the old page with
  what is planned and the weather forecast.
- **Typed numbers**: decimals with a comma or a point, and the region's thousands separator
  (5.000 in Dutch). When a number can mean two things in a field, the app asks which.
- **Quick add** (+ in the header) starts with one line, "Say what you did or plan", and a Send
  button; below it are **Measurement** (weight, blood pressure, girths or skinfolds), **Morning check-in** (each number with a face, from bad to good) and the
  four calendar types as buttons: Training, Note, Race or event and Activity. Send turns the
  sentence into a "Check and save" card through the same AI parser as Today's say-it box
  (`POST /diary/draft`, one coach run that counts toward the budget; `say_box.js`,
  `today_say.js`), so the two boxes read the same things: a training to plan, an activity you
  did, a race or event, a calendar note, and also a diary note, a complaint or an illness. The
  card opens at once with plain fields; what the AI fills in (type, day, time, sport, title,
  length, distance, and Done or Planned) carries the mark "Filled in by your AI coach", and
  anything the sentence leaves open stays empty. A day before today always means Done and a
  later day Planned; on today the AI's reading is preselected and the Done and Planned buttons
  change it. Nothing is saved before Save, and what was saved is said back with Undo. Without
  an AI coach, or when its monthly limit is reached, the line is greyed with its reason and a
  link to Settings → AI coach; the buttons below work as before and the AI never blocks them.
  A training, note or race or event button opens the item sheet on the day (today, or the day
  picked in the calendar or on a day page) with its Save and Undo; an activity you did and a
  measurement have their own small form with Save, and what was saved is said back with Undo.
  A weigh-in, blood pressure reading or activity typed in by hand is stored like data from a
  source (source `manual`): for that day's body and blood pressure value your own entry wins,
  and a recorded activity from a device wins over a typed-in one. **Search** (`/`) goes over
  activities, notes, coach messages, the knowledge base and gear.
- **Waiting for you** (the bell): proposals only you decide on (**Your decision**), and **Notices** about what went wrong or needs attention,
  including the warnings that appeared at the top of the screen in the last day, also after
  you closed them there. Your health, a connection that broke and another app that overwrites
  your plan come first, then newest first. The bell is for what you must know or decide: what
  you did or agreed to yourself is no notice (a plan change you agreed to in a chat stands
  under **Agreed in the chat**, with Undo; a revision you asked for is with the plan's
  revisions), a changed text of the knowledge base is listed with the methods and rules, a
  coach task counts once it was skipped more than once, the fallback model once a provider
  keeps failing, and a workout that is not on your Garmin from the day before. An item with a moment shows it (weekday, date and
  24-hour time) and a quiet icon named "New" until you read it: follow the notice, or use
  **Mark all as read**. The number at the bell is what waits for your decision plus the unread
  notices, on every device the same. A notice at the top of the screen goes away by itself
  after a while in view, or when you close it; it stays unread under the bell. A stop warning
  and a workout that is not on your Garmin stay at the top.
  Under the notices: **What changed in VibeSynergy**, per version (#140).

## Training

- **Activities**: one card per session, filters in the address, totals for the selection. A
  card shows the sport, name, day, time and sources, the key figures large (distance, time,
  pace or speed, climb, average heart rate or power, whichever there are), the route on a small
  map (map tiles through the portal's own cache with the route drawn over them, fetched only
  when the card comes into view; no map for an activity without positions) and the first three
  photos with how many more; the name and the photos open the activity. A wider screen can
  switch to the table (one row per session with pace or speed, power, heart rate, climb and
  sources), kept on the device; a phone always has the cards. On
  every width the filters are one search box and one closed Filters row: it names what is chosen
  (sport, period, order) with a count, opens to the sport chips (selects on a wide screen),
  period and order, and Reset filters next to it shows every activity again. The Training and Coach tab rows wrap on a phone instead of clipping their last labels.
- **Activity page**: summary, route map, aligned stream charts (a marker follows the route),
  laps, a closed row **Best efforts** (a run's fastest time per distance from 400 m to a half
  marathon, and the best average power from 5 seconds to 60 minutes; no row without that data;
  next to each value your best of the same sport in the 90 days before, with an icon at a new
  best, which the closed row names too; a share link leaves the comparison out),
  time in zones, the copy from each source, the training load and how it was counted,
  RPE and Feel, gear, purpose, notes, your name and texts with their history, the Publish
  tick, the published description, the workout's photos.
- **Race and test marks** (#84): the purpose *Race* or *Test* on a workout. A workout on the
  day of a planned test (named test, FTP or CSS) or one of your races of the same sport is
  marked by itself; *Not a test* / *Not a race* undoes it, and it is never marked again.
  A marked test or race gives its thresholds as proposals for you to take over: FTP from a
  ride test (a share of the mean power over the test length; the 20' step, else the best
  20 minutes), CSS from the 400 and 200 m swims, LTHR (the last 20' of the 30' run test)
  and threshold pace (the whole 30'), the running power threshold over the same 30' when the
  run has power (#327), and a higher max heart rate from a run or ride. Test
  lengths and distances come from the training method in the knowledge base. A test the plan
  splits into parts (the run test's first 10' and last 20') counts when it is recorded as
  laps in a row with no break between them (#317): no warm-up, cool-down, rest or recovery
  lap and no pause in between; the LTHR then comes from the last laps when they are exactly
  the last 20'. Without the data (no power meter, no laps of the test, a break in the test)
  there is no proposal, and the page says why in plain words. The newest test of each sport
  that gave no proposal is read again after every sync, so a better reading reaches a test
  already done; a proposal you took over or dismissed never comes back, and a value you set
  after the test is not proposed over. The activity page lists what the test or race gave;
  another purpose withdraws its open proposals. The AI coach's test evaluation uses only these
  values: its mail links to Zones & thresholds when a proposal waits there, or says why the
  test gave none. A threshold is taken over there, never by an 'akkoord' reply.
- **Photos of a workout** (#114): *Add photos* on the workout page (JPEG, PNG, WebP or GIF),
  and the photos on its Strava and Garmin copies come in by themselves. One photo is kept
  once, also when it comes from several places or in another size. Strava and Garmin take
  no photos from other apps, so a photo you add stays in VibeSynergy. Removing a photo
  only removes it here (it stays on Strava and Garmin, nothing is deleted there) and can be
  put back from the workout's photo history. Shown on the workout page and on share links
  with Activities, always without the camera's location data; a removed photo never.
  *Edit* on a photo or video sets its caption (the photo's text for screen readers) and who
  sees it, with an explicit *Save* and an *Undo*; both are in the photo history. *Only you*
  (the start for a new photo or video) keeps it off share links and out of the activity
  feed on a share link; *On share links* shows it there. Photos and videos that existed
  before visibility did are on share links. A share link names photos by an opaque id; the
  older ids keep working for you.
  Rolling back to a version before visibility shows every item on share links again; revoke
  the share links on the activities page before a downgrade.
- **Videos of a workout** (#114): MP4 and MOV (up to 500 MB), added on the workout page or
  taken in from Strava (also a streamed video) and the Strava archive, each video once (by
  its bytes and by Strava's id). Kept as they came; played from a copy without the file's
  metadata, with a poster frame, in the browser's own player (seeking works, also on a
  phone), on the workout page and on share links. They count toward the workout's 60 photos
  and videos. Needs ffmpeg (in the container); without it, photos are not affected.
- **Photos and videos for AI apps** (#624): an app with the `media.read` permission lists an
  activity's photos and videos with what is stored (kind, caption, size, duration, where it
  came from) and asks for a one-time download address. The address works once, for five
  minutes, on the same public address as the rest; it gives the copy a share link shows,
  without the camera's metadata and so without the place, never the original. The
  permission is off for every existing app and token until you add it (the consent page
  and Settings → Sharing list it); each call and each use of an address is in the audit log.
  An app with the permission sees every photo and video that is not removed, also the ones
  set to *Only you*, and each item says which visibility it has; the permission is your own
  grant to look. Items are named by their opaque `med_` id.
- **Adding photos and videos from AI apps** (#624): an app with the `media.write` permission
  (off until you add it) starts an upload with the size, SHA-256 and type, and sends the file in resumable chunks to a one-time address on the same public
  address; no file passes through the chat. The file is checked by its content, the size and
  checksum, then stored like a photo you add yourself; a photo you already have is not stored
  twice. The upload always lands as *Only you*; you change who sees it on the workout page. The
  camera's position (and XMP, IPTC, comments and trailing data) is removed from the kept
  original unless the app is told otherwise. Each connection may add 1 GB per day
  (configurable) and have 10 uploads open at once. Every step is in the
  audit log.
- **Changing and hiding photos and videos from AI apps, and who may** (#624): an app with
  `media.write` can change a caption or who sees an item and show a hidden one again; hiding
  one is a separate permission, `media.delete`. Nothing is erased: hiding keeps the file and
  its history, leaves Strava and Garmin alone and can be undone. Settings → Sharing → Photos
  and videos shows, per app and token, three switches (Look, Add and edit, Hide), with
  "Details" listing what that connection did with your photos and videos and when its rights
  changed. Taking a right away works at once; giving one asks your password.
- **RPE and Feel**: from Garmin, or your own entry, which is always possible and wins. They
  are chips you tap (1-10 and Strong to Weak), not selects. When neither you nor the watch gave
  a value, a chip is suggested from the time in each heart-rate zone, the length of the session
  and the plan item it completed (Feel only against a planned zone). A suggestion is a dashed
  chip with a star and the accessible name "suggested"; it is stored only when you tap it, and
  Clear takes your entry back.
- **Training load per session** (VibeSynergy's own): power (TSS) on the bike, pace against CSS
  in the water, otherwise the heart-rate stream (an hour at threshold is 100), with the
  thresholds valid on that day.
- **A session recorded twice** (two devices, or two services that were not merged) counts once in
  every total: time, distance, ascent, load, time in zones and the number of sessions. Two records
  are one session when their sports are of one family and they overlap for more than half of the
  shorter one; the one with the better measurement counts, and your own counts before one you
  marked as a training you give. A warm-up before a race, or two sports at the same time, stay two
  sessions. The second record stays in the lists, with a quiet icon named "Recorded twice, counted
  once".
- **Fitness, fatigue and form** (Training → Form): 42- and 7-day weighted averages, form zones
  (transition, fresh, grey, optimal, high risk), ramp rate.
- **Race predictions** (Training → Performance): 5 km, 10 km, 15 km, 10 miles, half marathon,
  marathon and 50 km, from one hour at your threshold pace, your races (a run marked as a race, over
  its whole distance) and your fastest runs of the last 12 weeks (Riegel; stricter beyond
  the half marathon), with how certain each is, the change against six weeks ago and
  Garmin's prediction next to it. Each race at one of the distances is set against the
  prediction of the day before it.
- **Projection to the races**: fitness and form per day if the plan is done as written, from
  each planned session's steps and intensity; the projected form on each race day.
- **Season chart** (#1191, `season_chart.js`, `query/season_chart.py`): the plan in weeks, one
  component wherever a season is shown. Per week a bar with a part per sport: filled is done,
  light with an edge is planned, an open outline is the plan of a week so far. A choice of
  load, hours or kilometres (miles); races, recovery and taper weeks with their icon, the
  phases as a band, today marked, and on Form a fitness line that can be switched on. One
  sentence above it says what it shows, the numbers are also a table, and a week opens its
  overview: planned and done in load, hours and distance, the longest workout, the days with a
  key or hard workout, and its workouts per day. By keyboard it is one slider (arrow keys a
  week, Page Up and Down four, Home, End). Every number has the source the page around it has:
  planned load is what the projection counts for that session, done load is the load behind
  fitness, and hours and distance are those of the calendar's bars. A week without a workout
  whose load is known has the load of its target, dashed and named as an estimate. An optional
  workout is listed, but is in no total. What is not known is marked and counted in words, never
  drawn as zero; a training you give is named beside the totals.
  It stands in the preview of a plan (the plan as it is as an outline over the new one), at the
  end of the plan form, on
  Training → Form, in the calendar's week view (four weeks on either side) and in the Ahead
  tile on Today (two weeks back, five ahead). It is read after the page is drawn, on Today when
  the tile opens, and again when the week's target changes in the calendar; when it does not
  load, its place says so with a way to try again. It is not part of a share link. The component draws any weeks it is given,
  without an account. API: `GET /api/season-chart` (`around`, `before`, `after`; `fitness` gives only the fitness per week).
- **Training → Form** (#247, took in the former Training analysis; its old address
  redirects): one row of choices for the page (the period, sport, and folded away how load is
  counted: VibeSynergy, heart-rate TRIMP, TSS or Garmin's load, with or without coaching),
  the fitness chart with the projection, the volume per week per sport, and the time in
  heart-rate, power and pace zones (counted from the streams with the zones of that day,
  with the easy/moderate/hard split and polarisation index; per week folded away). After new
  data the load and the zones are counted in the background, so the page need not wait for
  it; what is not counted yet when you open it is counted then, never shown old.
- **Form coloured by zone** (#218): the form line takes the colour of each day's form zone
  (bounds from the knowledge base, the zone named per day by the server), a marker on days
  in transition or high risk, and the zone's name in the tooltip and the key; the same on
  the Vorm tile. `charts.js` has the shared range colours (`rangeColour`,
  `rangeVisualMap`) for the next charts.
- **Charts by range** (#218): a value past a limit takes the limit's colour (danger for the
  strictest step, warning for a milder one) and a triangle (lines) or stripes (bars); the
  limit is a dashed line and the key and tooltip name it. The limits come with the data
  from `query/chart_ranges.py`, never from chart code: the safety floor's rules (resting
  heart rate `rhr_up_bpm` above the athlete's own 60-day norm, short sleep, low readiness,
  pain flag and refuse) and the blood-pressure stages of each reading's category. On Health
  → Recovery & sleep (resting heart rate, readiness, short nights per day only), Body
  (blood pressure), Complaints (pain) and the start page's readiness tile. Left one colour,
  for want of a known limit: weight, body composition, sleep score, bedtimes, Body
  Battery, stress, VO2max, volume, the planned-and-done trend, the metric explorer,
  correlations, SQL charts, the day timeline and the pain chart's load line. Already by
  range: HRV against the device's normal band, form by form zone, activity streams by the
  athlete's zones.
- **Training → Performance** (#247): best efforts per sport, the race predictions, the
  fitness markers (VO2max running and cycling, fitness age, `/api/fitness-markers`) and the
  power curve, closed until you open it because it reads every power file. One period
  choice sets the period of the best efforts, the markers and the power curve (#296).
  AI apps also get the power curve and the fastest running splits of one activity, worked
  out from its stored stream (`vibesynergy_activity`, `efforts`; #125).
- **Plan → Progress** (`#/planning/progress`; the former `#/zones/plan`, Training → Form →
  Plan against done, #424, leads there): plan against done as a card per week, this week and
  the three before it, each with the calendar's bars against the plan, the conclusion sentence
  and a link to the week in the calendar; then, under "Per week", plan against done: how the weeks went against the plan in one sentence first, then a chart of the
  planned and done hours per week (done per sport in its colour, the plan as a dashed
  outline, the share of the plan as a line) and, under "Per week and phase", the numbers per
  week and per phase; a week opens that week in the calendar. A share link that shares the
  plan shows it too.
- **One period picker** (#296): every page with charts (Training → Form and Performance,
  Health → Recovery & sleep, Body and Diary, Training → Activities, Insight → Metrics and
  Correlations) chooses its period with the same picker: 7 days, this week, 2 weeks, a
  month, 3 or 6 months, year to date, 12 months, all time, a calendar year or your own
  dates. One choice sets every chart on the page; each page remembers its last choice in
  this browser and keeps it in the address. A page leaves out a choice it cannot show.
- **Works without one brand's figures**: load, fitness, form, race predictions, records and
  the calendar's load are computed by VibeSynergy from time, distance, heart rate and power. A
  watch brand's own scores (readiness, body battery, its load) are shown as extras. Until you
  set zones, the load uses the highest heart rate your workouts show.
- **Zones & thresholds**: FTP, LTHR, max heart rate, threshold pace and CSS per sport, their
  zones, the history of each value with the test or race it came from (date and link),
  what Garmin and intervals.icu hold, the proposals from your tests and races and from the
  AI coach. A change saves at once; Garmin and intervals.icu only change when you tick them
  or press "Set your plan in …". Garmin gets per sport LTHR, max HR and heart rate zones,
  FTP, CSS and, for running, the lactate threshold in your profile (heart rate and pace).
  Heart rate zones follow Friel: zone 2 starts exactly at 85% (running) or 81% (cycling) of
  LTHR, a fractional bpm rounds up for a start and down for a top, and when max heart rate is
  below the top zones those zones are empty at max heart rate instead of running backwards.
  Time in zones and the heart-rate load read a stream the same way: each sample holds until the
  next one, at most 10 seconds.
  Right after a push VibeSynergy stores what Garmin then holds, so the comparison is
  current at once. Where a platform differs, one line on the sport tile says so ("Differs
  from your watch"); behind it each difference is named once with both values (the platform's
  and your plan's) next to the values side by side; a push that a platform partly kept names
  the part it kept (#320). The data can offer a value, marked "from your data" with a "Use
  this" tap: a maximum heart rate (the highest value held for about ten seconds in the last
  12 months, from at least three sessions, only when it is above the plan's value; without one in the
  plan, only after a maximal effort or well above the threshold heart rate) per
  sport, and the maximum and resting heart rate under About you. A sensor spike of a few
  seconds never counts (the heart-rate stream is read, see [SOURCES.md](SOURCES.md#maximum-heart-rate-from-your-streams));
  an activity without a stream counts only when another session of that sport has a maximum
  within 10 bpm. The suggestion comes from that sport's own activities (a swim never from a
  run, or the reverse) and names the activity it came from, with a link, so you can judge it.
  "Ignore" next to "Use this" hides that value from that activity for good; it shows in the
  history as ignored and has Undo, which offers it again (#695). Using one applies at once,
  shows in the history and has Undo, which brings back the value it replaced; with too little
  data the tile says so. Thresholds
  that need a test (FTP, LTHR, pace) are never derived this way; they come as proposals.
- **Running power** (#327): a run test with running power also proposes a running power
  threshold, from the same part of the test as the threshold pace, with the share and the
  power zones the training method in the knowledge base gives (none without them). Running
  power zones show next to the heart rate and pace zones, and go to Garmin and intervals.icu
  with the same "Also in …" boxes. Every power threshold says what it was measured with
  (the watch, a foot pod, a chest strap; for cycling the power meter or trainer), with the
  value, in the proposal and in the history; you can type it when you change a value.
  Running power differs between devices, so a run whose power comes from another source
  than your threshold says your power zones may not fit it.
- **Coach and plan texts as an ordered card** (#501): the AI coach writes a small markdown
  subset (`#` title, a lead line, `##` sections such as Totals, Per day, Watch out and Next,
  `###` one block per day, `-` lines with an indented detail line, `**bold**`, a leading `!`
  for a warning) and the portal shows it from one shared renderer (`js/rich_text.js`). Every
  part is its own block with white space above it; sport names get the sport icon, `Z1`…`Z7`
  the zone badge, weekdays a day chip, warnings the warning icon with its name. The title,
  lead and first section show; the other sections are behind one "More" row, and a "Watch
  out" block always stays in view. Text without that structure shows as paragraphs and
  nothing is dropped; the text is escaped first. The week's text in the week view and the
  calendar's week note use it. How the AI coach writes such a text lives in the knowledge-base
  article `coach-writing-style` (title of at most 8 words, one lead line, then Totals, Per day,
  Watch out and Next); the harness rules and every coach prompt point to it.
  The same card shows Today's advice, chat answers, the coach's messages and its answers to your
  comments on a plan change; a push or notice shows the lead line, not the markers. Once, the
  AI coach's replan run rewrites the plain week texts of this week and the next three in the
  new shape (content unchanged) as one plan revision with a log entry and undo.
- **Calendar** (Plan → Calendar, `#/schedule`): a day, a week or a month (Day · Week ·
  Month), each as a grid or as a list (#424, #466). The grid shows sessions in their sport's colour with their title (week: also
  time and distance; on a phone the week is a list of days). The calendar remembers the last
  view (month or week, grid or list) on this device; without one a phone opens on the week
  and a laptop on the month (#247). The day you pick shows the weather (°C/°F, wind in km/h,
  m/s, knots or Beaufort, and where), what was done and what is planned (a tap on a planned
  session opens it in the item sheet), and what was skipped, with Put back (#330: back exactly as it was; a past day, or a session
  changed or replaced since, says why not). Only what the athlete (or an AI coach on his
  word) skipped shows as skipped (#767); a session a plan change took out (a gone event, a
  rebuild, a revision) or a sync removed is not listed there, also for older ones, and stays
  in the revision log with its reason, what changed and Undo (#557). Its measurements are on Today ("Open the day").
  Every planned session of the season shows; one after the plan horizon is marked "planned,
  can still change" (#229). **Overview** (`#/schedule?view=month&list=1`, #424) shows the
  same span as one list by day: Month + Overview is the whole month, Week + Overview that
  week, each day with its races and events, what was done and what is planned. **Today** opens the span with today and scrolls to today, also when it is already
  shown. The former Overview address (`view=overview`, a year of weeks) opens the month as a
  list. **The week view** (#424 phase c) is the same view as the "This week" tile on Today
  (there in compact form: the days before today fold into one line, with a link to the
  calendar). In order: the week's text, which holds plan against done (#617: one conclusion
  sentence, then per sport the bars; fill: done; tick: where the plan says you should be now; behind is hatched, with a warning
  icon and bold numbers; the "on schedule" threshold, about 15 minutes or 10% behind, comes
  from the KB article `week-on-track` and may differ per sport or method; a tap on a sport
  shows only its sessions)), the watch check and a group training you join from RunSynergy
  (only when there is one; passing attendance to RunSynergy is not possible yet), then the
  days: in the grid today open (in another week the day in the address), the others closed
  (a wide screen shows seven open columns);
  in Week + Overview every day is an open block with its date on top and none folds, so the
  week reads at a glance. On every width, plan against done, its conclusion and the icon key
  sit inside the week's text, one closed row above the days (the week talk and what needs you,
  the watch check or a waiting group training, follow it). Each item shows its sport, kind (colour bar and icon), origin (plan, own,
  RunSynergy, AI coach) and status as icons with an accessible name; a key workout of the
  plan (a key session of its method) also shows a key icon, in the calendar, on Today and in
  the session sheet. The week's text is
  the plan's (it was the Week tab) as one closed bar: its summary says the phase and kind (or the focus) and the hours
  and distance planned; opened, it shows the week's number and title, the focus (the first
  paragraph of the week note), the targets per sport and the full note. Month + Overview has
  the same bar at the start of every week, one open at a time. On this week a line leads to
  Waiting for you when a group training waits. Whether your workouts are on your watch is on
  **Today** (#424 phase b).
  **Plan against done is shown the same way in every calendar view**, and only when you open
  it: the bars described above (total first, then one row per sport) are a closed row on top.
  In the week view that is the week's text with its summary the hours done against the plan; in the month (grid and Overview) it is the running
  week, shown only when the month holds it, in a compact size with the same fill, tick,
  hatching and status icons, its summary the hours done against the plan, with its key line
  and a link to Plan → Progress. In Month + Overview every day is a closed tile whose summary
  says the sports, the time and how it went (done, missed, race or Rest); today and the day in
  the address are open, and an open day has a link to the day. In every view the calendar's
  controls (month, Today, Day/Week/Month, Grid/Overview) stay in view below the header while
  the page scrolls.
  **Time or Distance** (#518): a chip pair next to the key line chooses what the bars count.
  It opens on distance when the plan sets a distance for a sport (a week target in km or
  planned sessions with a distance), else on time; the choice is kept on the device and applies
  to every bar view at once. Distance is in your Localisation unit (km or mi) with the same
  fill, tick, hatching, status icon and spoken sentence per row. A sport without a distance
  (strength, mobility) stays in time in distance mode, marked with a small clock and said so in
  its sentence; the Distance chip is greyed with its reason in a week that sets no distance.
  **The Day view** (`#/schedule?view=day&date=<date>`, #466) is a time line of 48 px per
  hour: on top one sentence (what is planned, or what you did when nothing else is; today with a link to today's
  advice), then the all-day items and sessions without a time in a band, then every timed
  item at its time (calendar items at their start and length, done activities at their
  start), at least 44 px high; items that overlap stand side by side. An item past
  midnight shows its real end, and its remainder stands on the next day (in the week view too);
  its hours count on the day it starts (#1178). Today has a line for
  the moment now. A tap on an empty hour opens the item sheet with that date and start time;
  a tap on an item opens it. ‹ › and a swipe move a day; Today jumps to today and scrolls to
  the line for now. Overview shows the day as a list. Every day of the week view and of the
  "This week" tile has a "Day ›" link, and a day ahead on Today (`#/dashboard/<date>`, the
  old `#/day/<date>`) opens here.
  **Jump with the mini calendar**: the month and year in the calendar's header open a small
  calendar with a month and a year choice and the month's grid. In Month view "Go to …" jumps
  to the chosen month, in Week view a tap on a day jumps to that week with the day open (a
  week row by keyboard opens the week), in Day view a tap on a day opens it. Escape or a tap
  outside closes it.
  **Calendar items** (#424 phase b): every event is a calendar item in the calendar, a bar in
  its kind's colour; a **Note** is quieter (an outlined, dashed bar with a note icon) because
  it does nothing to load or plan. The **+** at the bottom right, **+ Add** in the chosen day,
  or a tap on the chosen day again opens a new **item sheet** on that day; a tap on an item in
  the day opens its sheet. See "The item sheet" below.
  **One item model** (#424 phase d2): a tap on any item opens the same item sheet, also a
  workout the plan builder made (in the week, the month, the day and the "This week" tile on
  Today). A plan workout's sheet shows one line under its title on where it comes from ("From
  your plan, week 50"), its date and sport, and its workout (what goes to the watch). Change
  the date and press **✓** to move it, or **Skip this session** (asked first in the sheet) to
  take it out: both go through the plan, as a new plan version on the change log, and the
  calendar, intervals.icu and Garmin follow within minutes; the line after it offers **Undo**
  (the move back) or **Put back**. A plan workout has no Repeat, race fields, kind switch or
  delete: those belong to the calendar items you make. A planned session that a calendar item
  carries as its workout shows once, as that item. So does the session the plan made of a
  fixed moment, such as a club training: your own item has its steps and **Skip this session**,
  which leaves the item in the calendar. A done session opens its activity. The
  same items, in one shape, are at `/api/calendar-items` and the MCP tool
  `vibesynergy_calendar_items`.
  A training that was missed has an icon for it on its day, also as the workout of a club training, and a
  club training whose workout was skipped or moved has its own icon instead of counting as planned;
  a skipped one is not in what is ahead on Today.
- **Route** (#315): a planned run or ride outdoors has a Route in its sheet when a route
  router is set up (INSTALL.md). **Make route** compares four directions from your start
  point and keeps the best fit: the planned length, no traffic lights or busy roads to cross
  in the hard blocks, the chosen surface, little way twice. It shows the map with the hard
  blocks thicker, one line about traffic lights and busy crossings, one about the wind when
  the forecast gives 5 m/s or more, length, climb and surface, and **Download GPX**.
  With Garmin connected the route goes to your own Garmin account by itself (#988), as a private
  course named after the day and the workout, and to your watch at the next sync. A new route
  replaces it, a moved workout gives it the new date, a workout that leaves the plan or is skipped
  takes it along (put it back and the route goes again), a route made for another sport than the
  workout has now does not go, and **Take off Garmin** deletes it; under
  **Route on your watch** you switch the sending off, and then **Send to Garmin** does it on
  your tap. Only VibeSynergy's own courses are touched. A course that
  Garmin does not keep private never goes to the watch: it is deleted, and while Garmin refuses that,
  the route says so and VibeSynergy keeps trying. Garmin cannot tie a course to a
  workout: choose the course on the watch first, then the workout. **Route on your watch** says
  so, or without a Garmin link how to import the GPX yourself. **Another route**: loop or out and back, surface, flat or hilly, along the water, start
  point, past one of your places or a spot you tap on the map for this route only, or your
  own words to your AI coach. A new route applies at once, with Undo. **Choose one of my
  routes** takes a route you have already. **Training → Routes** (#1000) lists all your routes,
  also those of your workouts, and makes one for any day: sport and length first, then the same
  choices, starting from what you chose last. Such a route has a name you can change, goes to
  Garmin on your tap, and can be used for a workout. Your AI coach can see these routes (names and
  measures, no places) and make, rename, delete or restore one, from the chat, an AI app or the
  **Or say it yourself** field (#1015). A deleted route stays 30 days under **Deleted routes**, to put
  back. **Places**, on the same page, are where a route starts or passes: you pick them on the map and name
  them; they stay in your database, and an AI sees only the names. When five or more runs and rides of
  the last 90 days start at a place that is not in the list, the card offers it.
- **The item sheet** (#424 phase b): one form for every calendar item and race, like a phone
  calendar's, with one line under the title on where the item comes from (your plan, you,
  RunSynergy or the AI coach): **✕** closes without saving, **✓** saves at once with Undo; no Save button below
  and no reason field. On a phone it fills the screen, on a wide screen it is a panel on the
  right; the calendar beside it stays usable (choose another day, scroll). What you type
  stays in this tab until you save or close: after a reload the page offers it back
  (Restore opens the sheet with it), and ✕ or Escape with unsaved input asks **Close without
  saving?** first. Times follow the Localisation region (24-hour by default; type 19:30,
  1930 or 7:30 pm). A new one starts with **Calendar item | Race**; an
  existing one keeps its type (an item never becomes a race or the other way round). A
  calendar item has its title, start and end (or **All day**), **Repeat** (never, or every
  week or few weeks on chosen days, until a date or not), location, **Kind** with one line on
  what it does to the plan (Workout, Coaching a session, Group training, Training camp,
  Challenge, Not available, Note), its **Workout** and notes and link. The end of a new item
  moves with its start, also past midnight, until you set the end yourself; what stops a save
  scrolls into view and gets the focus (#1178). A new item is a
  **Workout**: its load is that of its workout, so the Workout row stands out and, until it
  has one, says "Workout still to add" with the three ways to add it. Under **Workout**, **Add** offers **Build it
  now** (sport, minutes and one line on what it is: planned on that day, so it goes to your
  watch), **Pick from the library** (a ready workout of the workout method) or **Let the AI
  coach make it** (the chat opens with the request written out, not sent); on a repeating
  item **Repeat the workout too** decides whether every date carries it or only the first. A
  race has its distance, priority **A/B/C** with one line each and a goal time (may stay
  empty). **Sport** (#424 sport addendum) sits right under the kind for a Workout, Coaching a
  session, Group training and a race (the other kinds have none; switching to one hides the
  sport and workout, keeps them while the sheet is open and drops them on save): six chips
  (Running, Trail, Cycling, Swimming, Strength, Multisport) and **More…** for the full list; a
  sport picked there is the seventh chip from then on. A new item starts with the sport you
  used last, marked "suggested". The item and its workout always have the same sport: the
  library shows only that sport's workouts, and changing the sport with a workout linked asks
  first (**Change nothing**, **Unlink the workout**, or **Let the AI coach make one** in the new
  sport), with Undo. A race's sport decides its distance: the chips come from the KB article
  `race-formats` (running 5, 10, 21.1 and 42.2 km; trail with the elevation gain; swimming
  1500 or 3800 m in a pool or open water; cycling with an optional elevation gain), always
  with **Other**. A **multisport** race has a **format** (Triathlon, Duathlon, Aquathlon,
  Swimrun, Other), a **standard distance** (Sprint, Olympic, Middle, Full, or **Custom
  distance** where you give each leg its distance) and its **legs**: edit their distances,
  add and remove legs (at least two, Undo after a remove) and move them with **Up**/**Down**
  (on a wide screen also Alt+↑/↓). The total goal time leads; a goal time per leg is under
  Details and only a hint. Switching a race between multisport and one sport asks first when
  it has legs. An item from RunSynergy keeps its sport read only. The calendar shows the
  sport's icon before the title (its name for a screen reader); an item without a sport has
  none. Saving or deleting one date of a repeating item asks
  **Only this one** or **This and all following**; a single item is deleted at once, with
  Undo. **An item from RunSynergy** keeps its source: title, time, kind and repeat are read
  only (changed in RunSynergy) and it cannot be deleted in VibeSynergy, also not through the
  MCP or the AI coach (the query layer refuses it); its notes and its
  workout are yours (change or delete the workout; deleted, it is not on your watch), never
  sent to RunSynergy and never overwritten by a sync. There is no reminder field: reminders
  come from your phone's calendar. API: the race API (`/api/races`), and
  `GET /api/workout-library` for the ready workouts.
  A made workout shows its steps in the sheet; **Edit the workout** opens its name and steps (intervals.icu text) with its own **Save workout**, which rewrites the linked session in place, so the watch and the plan follow. Two events of one sport on one day each have their own workout.
  An item with a workout has the switch **Counts toward your weekly hours**: off, the training
  comes on top of the hours you chose, so your own sessions keep their room. The plan follows
  the next time it is built.
- **Races** (Plan → Races, `#/planning/events`, #424 phase b; it was Events): your races
  only, each a card with its priority, date, place or distance and goal time; done races
  under **Earlier**, closed. **+ Race** and a tap on a card open the item sheet with Race
  chosen. A race draft is listed here too; Edit opens it in the sheet. Read-only on a share
  link.
- **Ready-made plans** (#430), on Build a plan, without the AI coach: ride base (8 weeks) and
  walking and running (14 weeks), each a goal in the form. Choose a start or race date, your
  training days and the long-session day; a plan that does not fit is greyed with its
  reason. The preview shows the weeks, the sessions and what else is in them (races,
  calendar items, limits). **Put in calendar** is one plan revision: it replaces the planned
  sessions from week 1 on and can be undone. See
  [ready-made-plans.md](plan-methods/ready-made-plans.md). **Start with walking and running** is
  for someone who does not run yet: 14 weeks, three times a week with a rest day in between, by
  feel, ending at 30 minutes without a break. After each week Today asks how to go on: to the
  next week, the same week again or a week back. The last two move the rest of the plan along,
  with undo; without an answer the plan goes on.
- **One form for every plan** (#1189): what you train for (a race, or a block without one) and the
  training method first, then a few plain questions about where you are now, then **Make it
  directly** (without AI) or **With the AI coach**, who gets the same answers. An install can
  switch this form and its plan templates off ([INSTALL.md](../INSTALL.md#problems)).
  - A goal or method without a plan template is grey with its reason. Ride base and walking and
    running are goals without a race. A run of 15 km or 10 miles (14.5 to 17 km) has plan templates
    of its own, between 10 km and the half marathon. The fixed 10 km and half marathon plans make way
    for the templates. The former form is in the closed row **Another goal, or all plan settings**.
  - What the app knows is filled in and says where it comes from; an estimate says it is one.
    With everything known you start at the summary. "I don't know" is always possible and means
    a careful start.
  - The preview shows where you start, what your goal asks, whether you get there and the first
    weeks. **Put in calendar** is one change; **Undo** brings back the plan and the settings.
  - A marathon plan that only your own holiday (four days or more) keeps from what the goal asks
    is made from 80% of it. The preview, the plan and your AI coach then say that it is tight
    because of your holiday, with the numbers. Below that it is not made, and you read what works.
  - When your earlier plan was for a later race that is gone, its workouts after the new plan
    go too. The preview says how many and from which day. When that race is still there, the
    training goes on to it, and the preview names the sports that go out.
  - On a plan that is under way new answers about the start change nothing. The form says so
    and offers to start again from the next week, or to go on with the plan.
- **Below Build a plan** (`#/planning/builder`, #229, #247): your open drafts (all of them,
  with "Carry out all drafts together"; a race draft is edited on Races), then
  closed rows with a one-line summary, one open at a time: the latest plan revisions with
  cause, flags, the per-week before and after, "Herstellen" and "Commentaar geven" and the
  AI coach's answers; and the downloads
  (Excel, PDF, CSV, the coach booklet, and a link to the calendar subscription). A revision's
  notice and feed entry link to it (`#/planning/builder?revision=<id>`), which opens its row.
  Read-only on a share link. API: `GET /api/plan/season`.
- **The former Season tab** (#247) is gone. Its old address keeps working:
  `#/planning/season?revision=<id>` opens that revision on Build a plan, and
  `#/planning/season` without it opens Races (the links that pointed there, such as the AI
  coach's and Undo links, were about races and events).
- **The former Week tab** (#424) is gone; Plan has the tabs Calendar · Races · Build a plan.
  Its week is the calendar's week view, with the week's text on top. Its old address
  (`#/planning`, also with `?week=<date>`) opens that week in the calendar; the alerts and
  notices about the watch link there too. A share link without the calendar opens Races.
- **Training plan**: the plan lives in VibeSynergy (weeks, phases, targets, sessions with
  steps) and every page, the advice and the AI coach read it there and only there; started in
  VibeSynergy (`vibesynergy plan create`) or copied once from intervals.icu
  (`vibesynergy plan import`), a plan builder (goal race, sport and distance, method,
  hours, rhythm, strength, mobility, core, rest days, fixed sessions) whose season (up to the A race, and up to the last
  race when that is later, with the B and C races and the events in it) is stored as the
  plan's season layer: per week phase, kind, hours per sport and targets, and a complete
  session for every training day (#229); delivery of the plan's workouts to Garmin (per
  sport, with a mark in front of the name: one for all, ⚡ by default, one per workout type with multisport joining its sports' marks, or none) and to intervals.icu;
  Garmin delivery reads the plan itself, so a workout reaches the watch also when
  intervals.icu refuses its copy, is not set up or its copy is switched off; a session's sport is one of intervals.icu's
  types (`running` is stored as `Run`, an unknown sport is refused); the calendar's
  "Are your workouts on your watch?" (on Today) says per missing workout why (intervals.icu or Garmin did
  not accept it, the copy to intervals.icu is off, not sent yet, or the session has no steps, with **Let the AI coach make the
  steps**), shows one changed minutes ago as on its way, and has **Try again**, which says in
  one line what it sent, what was already on the watch and what it could not send (the
  reasons under Details); a plan write that would leave a session without its Garmin block or
  steps is refused with what to add, and a session that lost them anyway keeps its earlier
  workout on the watch instead of disappearing from it (#445); an AI app with `plan.write` retries one session with `vibesynergy_garmin_retry` (one workout on Garmin however often it is retried; the whole plan only with an explicit scope, #444); Settings → Sources → intervals.icu lists the sessions it did not accept, with
  the reason;
  VibeSynergy's own words on the watch (the rest and lap instructions of a strength workout)
  are in the language from Settings → System, Dutch when none is chosen; changing the
  language does not send a delivered workout again, it applies from the next time the workout
  is sent;
  a pool swim reaches the watch like one made in Garmin's own swim editor (#244): each step's
  intensity as Garmin's swim intensity (Easy, Moderate, Hard; which word is which comes from
  the workout method's `[garmin_swim]` table, without it the step has only its text), never a
  speed in km/h, distances in metres in a 25 m pool and rests as a rest at the wall;
  a triathlon, duathlon or brick is one session per sport linked by slot (`ms1-swim`,
  `ms2-ride`, `ms3-run`), one entry in the calendar and one Garmin multisport workout. A rebuild or replan keeps
  such a group whole: when one part is yours (or past, or agreed), all its parts stay. A
  Garmin calendar workout or event that is not VibeSynergy's own (Garmin Coach's "Basis",
  "Drempel", one added by hand in Garmin) is not shown: not on the start page, the day view,
  the planning page, in the AI apps or to the AI coach, and it never counts as planned
  (#153). VibeSynergy's own copies on Garmin fold into their session; the synced Garmin
  calendar stays in the database and VibeSynergy does not change it. On Garmin VibeSynergy
  changes and deletes only the workouts its delivery ledger says it created (#302): a
  same-name workout on the same day that it did not create (an earlier intervals.icu copy,
  or your own) stays, and "Are your workouts on your watch?" names it as twice on your
  Garmin, so you can remove it by hand. A delivered workout you remove in Garmin is put back,
  but only when a complete read of Garmin's calendar says it is gone (#323): the read
  started at least 10 minutes after the delivery, covered that day, finished without an
  error and was not doubtful (Garmin sometimes answers a month without its scheduled
  workouts), and a fresh read of that month agrees. A one-day or failed read never counts.
  When two or more sessions of a month are gone and the fresh read shows no scheduled
  workout at all, or Garmin cannot be read, nothing is put back and the sessions wait for
  the next calendar read. VibeSynergy replacing its own workout (new thresholds, a replan,
  a moved day) is never a put-back.
- **Races**: VibeSynergy's own race list with an A/B/C priority per race (Plan → Races,
  `vibesynergy_race_set_priority`), each opened in the item sheet; the next A race is the
  primary race. A priority change is
  saved like every race change: with a reason, an undo and a plan change on the coach feed;
  an AI coach's own change waits for your yes (#229). The taper and the race week come from
  your plan's weeks; without a plan only the race week itself counts (#229).
- **Plan revisions** (#229): a rewrite of the season (week phase, kind, hours, targets and
  sessions) is one plan revision in one plan version, applied at once. Its entry on the coach
  feed and its notice ("Schema herzien") say what changed per week, before and after, and
  why; they say so when it is a large change beyond the plan horizon (the KB season method's
  stability rule), when it has no clear cause, and when a chosen builder setting did not fit
  (with what was done instead). One undo ("Herstellen") reverts the whole revision; the athlete
  can comment on it ("Commentaar geven") and the AI coach reads the comments. A rebuild keeps
  past days, agreements (a plan version with the athlete's yes, or his own change) and hand
  edits (a session not from a template), one session at a time; the rest of the week is built
  again. An undo agrees to nothing: what it puts back is built again like the rest, unless it
  was agreed or changed by the athlete before the undone change. A limit, new training values
  and a concept plan read it the same way (`plan_builder.agreed_on`). The preview of a change says
  how many agreed or changed sessions stay. A settings change that is only about mobility or
  core concerns only those sessions: the revision changes them and nothing else, so no week
  and no other day of the season moves. The plan model leaves out sessions a revision took
  out unless asked (`include_superseded`). Season sessions beyond the plan horizon are not
  copied to intervals.icu or delivered to Garmin until the horizon reaches them. Portal API:
  `GET /api/plan/revisions`, `GET /api/plan/revisions/{id}`, `POST …/{id}/revert`,
  `POST …/{id}/comments`; Build a plan shows them below its form with
  undo and comment buttons. The intervals.icu mirror copies the week notes and weekly targets
  of the whole season and waits while a replan run writes its revision, which queues one
  mirror when it ends. A week note or target another app changed there is put back and
  counted like a session (#110), so a put-back loop stops. A revision that touches today or
  tomorrow (a session, or the phase, hours or targets of their week) is a change for the
  daily advice (`revision`), which waits while a replan is queued or running.
- **A custom distance steers the plan** (#802): the kilometres of a custom distance map to the
  build-up of the nearest standard distance of the sport (the bands are data in the knowledge-base
  article `race-formats`, `[plan_bands]`; a triathlon is read by its bike leg), and the long
  sessions of each leg scale with the entered kilometres, never above the method's limits. A
  distance beyond the largest band is refused with a plain sentence. The kilometres come from
  the race you choose when it has them. The preview and the plan's summary name the goal
  properties the build follows (sport, distance, type, method) and the band. The replan and the plan checks read the same band, through one helper, so a stored plan is checked
  against the limits of that band. The training
  methods on offer, the plan form and the method's rules (advice, export, booklet) judge the
  custom distance as that band too.
- **Preview before your own plan change** (#245): saving a change of the plan builder
  settings, or adding, changing (date, priority, distance, sport, kind) or deleting a race or
  event, first shows what it would do to the season plan: a dry run of the same engine with
  the change in memory only (nothing is written), per week phase, kind and hours before and
  after, the sessions added, moved, changed or taken out (listed for the first weeks), the
  taper and recovery around each race, and the flags as warnings (in the language chosen in
  Settings → System: also the missing knowledge-base rules, race blocks, day and time
  preferences, long-session and hours lines, the starting point and the log entry, also of a
  revision made by a removed event, an applied concept, a limit, an undo or an approval). The builder
  writes session names, descriptions, fixed moments ("Coaching: …" for a training you give) and
  swim drill cues in that language too, as are sessions written from a concept by template,
  group trainings added from RunSynergy, and the step cues and exercise names of the workout
  method and the training methods; a cue an install has written as one text stays as written
  (#273). With "De AI-coach kan dit
  daarna nog verfijnen." **Doorvoeren** saves it and rebuilds the season from the first
  affected week at once (one revision with its notice, undo and comments) and queues the
  replan task without its quiet wait, so the AI coach fine-tunes that same revision.
  **Opslaan als concept** keeps a draft (one per subject: the builder settings, or one race
  or event) that changes nothing: not the replan fingerprint, the plan, the mirrors, Garmin
  or the calendar feeds. Drafts are listed on the season view, the plan builder and the races
  card, with Doorvoeren (preview again, then carry out; several together on the season
  view), Bewerken and Weggooien. A change of a race's name, place, link or notes saves at
  once. A builder setting, race or event the athlete asks the AI coach to change (MCP, a
  comment on a revision) is carried out at once with a notice quoting his request
  (`requested_by_athlete` with `request_ref`); `vibesynergy_plan_settings_set` writes the
  builder settings, `vibesynergy_plan_preview` shows the same before and after to AI apps.
  The season chart shows the plan as it is over the new one, week by week (#1191).
  The preview of a first plan says in a few sentences how many weeks it takes, the hours a
  week it starts and peaks at and the longest ride and run, and under **Good to know** where
  it could not follow a choice; the weeks, sessions and other notes wait under Details.
  Carrying out is bound to the preview the athlete saw: the preview carries a `token` (a
  digest of the edits, the plan's base version and the resulting changes), `POST
  /api/plan/changes` sends it back and the server compares it with a fresh one before it
  writes. When the plan moved in between (a second window, a sync, the AI coach) nothing is
  written and the dialog shows what would change now, to confirm again.
  Portal API: `POST /api/plan/preview`, `POST /api/plan/changes`, `GET`/`POST
  /api/plan/drafts`, `POST /api/plan/drafts/{id}/delete`.
- **A plan is whole or it is not stored** (#1145): the knowledge base says how long the
  longest run, ride and swim are before the taper for a distance it builds up (`reach` of the
  session limits) and how many long rides with a run after them it asks (a race simulation of your own, planned as
  one multisport, counts when its ride and run are long enough). The builder first
  tries to reach that inside the hours and limits: when the longest session of a sport stays
  short, it builds again with that length asked of the longest week, and the sport's other
  sessions give the minutes. A new plan, another goal or a rebuild of the season that still
  falls short is not stored: the current plan stays, and the preview names what falls short
  and what helps (more hours, a fixed training that does not count, another goal), with
  Doorvoeren greyed. A smaller change goes in as long as the plan gets no further from the
  goal than it is. A limit always applies, and a paused sport asks nothing. Code:
  `query/plan_goal.py`.
- **A revision in progress** (#267): while a revision runs, a status line next to
  "Gegevens van … · Vernieuwen" in the header (the polite live region), on the plan pages and in
  the plan builder says where it is: "Schema wordt herzien… (stap 1 van 3: de planbouwer
  bouwt het seizoen opnieuw op)", stap 2 the AI coach's fine-tuning, stap 3 the copy to
  intervals.icu and from there Garmin. It updates by itself (every few seconds while one
  runs) and ends with "Schema herzien" and a link to the revision for ten minutes; an
  interrupted or failed fine-tuning says so. **Doorvoeren while one runs** saves nothing
  until you choose, in the preview dialog: "Er loopt al een herziening (gestart om hh:mm)"
  with **Wacht en voer daarna uit** (kept, and carried out as the next revision when the
  running one ends, so that one never takes it in halfway), **Onderbreken en nu
  uitvoeren** (the running revision's AI coach stops before its next step: the plan
  builder's revision and any fine-tuning already written stay, its entry says
  "Onderbroken", and your change runs next from that plan, the AI coach told which
  revision it interrupted), **Opslaan als concept** and **Annuleren** (Escape). By
  keyboard, focus on the notice's heading. Every revision keeps its one undo. Portal API:
  `GET /api/plan/revision-status`; `POST /api/plan/changes` answers 409
  `revision_running` with the progress, and takes `when` (`after` or `interrupt`).
  The AI coach (MCP) gets the same progress in `vibesynergy_plan_revisions`; its direct
  plan changes (`vibesynergy_plan_session_set` and the other plan tools) and its race and
  setting changes wait for a running revision (`queued_behind_revision`) and are carried
  out when it ends; after a restart the scheduler carries out what was left waiting.
- **A small change stays small** (#807): a replan with `to_date` (a B or C race, for
  example) changes only the sessions from its first affected day to that day, also when that
  day falls midweek. Later sessions stay exactly as stored, the long-session growth, the test spacing and the hours cap are
  recomputed inside that window only, and what the build would otherwise have changed after it
  is named in the revision ("beyond_window": how many sessions and weeks, and the first day),
  not applied. Say so and the plan is rebuilt from that day on.
  A replan that starts in a later week goes on from the weeks that stay before it: the rhythm,
  the hours of the last load weeks, and the recovery days after a B or C race just before it.
- **The replan task, "Schema herzien"** (#229): when a race or event, the plan builder
  settings or a limit change, or you comment on a revision, your AI coach
  revises the season once a day, at the time of the evening report, with all of the day's
  changes together (one at a time, at most `[coach_runner] replans_per_day` a day, default
  one); a comment and a change you carried out yourself are followed a few
  minutes after the last change: the plan builder rebuilds from the first week that
  changes, then the AI coach fine-tunes within the knowledge base's rules in the same
  revision and answers your comments. Applied at once, with the cause in the entry and the
  notice ("Wedstrijd toegevoegd: Hometown 10K (B)"); a chosen setting that did not fit is
  named with what was done instead. Settings → AI coach has its switch and model. **Off** until
  the install sets `[coach_runner] replan = true`; until then the trigger only logs.
  Garmin and intervals.icu events are no races; the races they held moved into VibeSynergy
  once, and `vibesynergy plan import-races` copies new ones on request.
- **You decide about your plan**: logging a complaint or illness is a diary entry, tracked over
  time; the plan stays as it is. After a complaint, missed weeks or poor recovery for days
  the AI coach may make one proposal, under Waiting for you: which sessions would change, why,
  and what happens if you leave it. **Carry out** or **Do not do it**; a
  newer proposal takes the place of an open one, and one for a week that changed since is
  refused. One missed or extra training is no reason. An open complaint is taken as the known
  reason for missed training. A limit you set (temporary or permanent) is different: the
  sessions follow it at once, within your goal and method.
- **More replan triggers, from the knowledge base** (#259): a revision, or a proposal for what
  the app only observed, also starts on a partial week (done hours under the season method's
  `[recent] missed_share` of planned), an injury cleared (a return ramp), low readiness for several days (HRV, resting HR,
  readiness), a new confirmed threshold, fitness (CTL) off the plan's curve for weeks, a B or
  C race result and the end of the season after an A race (recovery, then a prompt for the
  next season); a race or event in a sport the plan does not train yet is named as such.
  Each trigger, its thresholds and its action come from `[triggers.<id>]` in the season
  method, overridable per training method, which can add its own (MAF stagnation, a grey-zone
  drift for polarised and 80/20, Lydiard's phase criteria, Daniels' race result, a new CSS
  or FTP for a sport method in a mixed plan). The action is the lightest that works: tune
  (the AI coach inside the horizon), rerender (sessions rebuilt from their templates with the
  new values; hand edits and agreements stay) or replan (the builder from next Monday). Each
  occurrence gives at most one revision, through the usual debounce and daily limit, and
  the audit row and the revision entry name the trigger and its data. A trigger without its
  rule stays off and is named (`replan.triggers_off`).
- **Races and events, added, changed and deleted** (#91): Plan → Races lists your races and the
  Calendar your other events as calendar items (training camp, challenge, group training,
  coaching a session, not available with its reason such as a holiday or work, note, over one
  or more days); each is added, changed and deleted in the item sheet, and a delete can be
  undone at once. AI apps use `vibesynergy_race_add`, `vibesynergy_event_add`,
  `vibesynergy_race_update`, `vibesynergy_race_delete`, `vibesynergy_race_revert` and
  `vibesynergy_races`, each write with a reason and undoable. One check for both (name, date,
  sport, distance, priority, start time, place, link, goal time, notes), and no doubles: one
  that is already there (same date, name and sport) is refused, and one that also comes from
  Garmin or intervals.icu becomes its linked copy and shows once. VibeSynergy keeps them;
  intervals.icu gets a copy (A/B/C race, or a note) that a change there never overwrites,
  and Garmin is only read. Your own request through your agent is carried out at once; the
  AI coach's own race change waits for your yes under Waiting for you. The events are on the
  calendar and in the AI coach's state.
- **Repeating events and the workout that goes with them** (#424): an event can repeat every
  week or every few weeks, on one or more weekdays, until a date or without an end, like an
  item in a phone calendar. It is one event, not a row per date: every view (calendar,
  Today, the plan pages, the calendar feed and calendar copy, the AI coach) sees its dates
  in the period it shows, at most a year ahead, and intervals.icu gets a note for each date
  of the next 8 weeks. One date can be skipped or changed on its own, and a change or delete
  can be for only this date, this date and the ones after it, or every date; each can be
  undone. An event can carry how long it takes and a workout that starts empty (only its
  sport and minutes): an empty workout is never sent to your watch or to intervals.icu; a
  planned session of that sport made for that day (by hand or by the AI coach) fills it.
  What an event does to your training follows from its kind (the knowledge-base article
  `event-kinds`, with first values): **Training camp** (its training is the planned
  sessions; an easy day after), **Challenge** (no race, but a real effort: a hard day, no
  other session that day and no hard session the day after), **Group training** (you train
  along: moderate load), **Coaching a session** (you are the coach: moderate load as an estimate, no hard
  day), **Not available** (you are not planned on its days) and **Note** (only in your calendar, no
  effect on load or plan).
  An estimate is corrected by what was measured (#451): the activity of that day (same
  sport, the one that overlaps the event's time best) is linked to the date, and the item
  sheet says "Measured: hard" with VibeSynergy's own load of it (its RPE counts when the
  activity has no load); a past date without an activity says "Not recorded" with a pointer
  to add a manual activity. The coming dates of a repeating group training or training you
  give start from the mean measured load of the last done dates (the window and thresholds
  are in `event-kinds`, `[learning]`), not from the kind's default; a single event keeps the
  kind's estimate. In the sheet's Estimate field you set one series to light, moderate or
  hard as its start; learning refines it once dates are done. Nothing is counted twice: the
  measured load is the one fitness already uses. Replanning stays with the activity triggers
  of the day's advice.
  The kind picker says this in one line while the kind is chosen. An event with a workout
  counts as load too. The AI coach turns "every Tuesday I give a training" into one
  repeating event. It is made and changed in the item sheet (see
  above): a date of a repeating event opens from the Calendar as that date, and its ✓ or
  Delete asks **Only this one** or **This and all following**. Saving an event changes its
  repeat only when you changed Repeat, so an edit never makes it repeat by itself. An event that is no race never changes your plan: adding, changing, repeating
  or deleting it, **Not available** included (the name is the reason, such as a holiday),
  saves at once, with Undo, and every planned session stays. After saving a training camp,
  a challenge, a group training or a time not available, one quiet line says your plan for
  those weeks can absorb it better, with **Let the AI coach adjust it**: the chat opens
  with the request written out, not sent, naming the event, its dates and the weeks, to
  revise only those weeks through a plan concept with a preview and spread the load as
  evenly as the method allows. A change of "this and later dates" is undone with one Undo.
  A race works the same way since #424 part 2: adding, changing or deleting it saves at
  once with Undo and no longer rebuilds the plan with the generator (the replan task does
  not either); the line after it names the weeks of its taper and recovery from the KB, and
  **Let the AI coach adjust it** asks to revise only those weeks, naming the race, its date
  and priority. **Make my plan** still builds a whole plan when you ask for one.
- **Workout library from the method**: run, ride, swim and strength templates whose every
  coaching value (cadence band, cues, % FTP and zones, warm-up and cool-down minutes,
  distances, exercises, names) is the knowledge-base article `workout-method` (Knowledge base →
  Workouts), not code. An AI coach proposes a change, you approve it as a diff, and
  the next workout uses it; sessions planned from a template are rebuilt on request
  (`vibesynergy_workout_rerender`, `vibesynergy plan rerender`), done sessions never change.
- **Gear in the workout's notes** (#112): a planned session that needs gear starts its notes
  with one line, "Materiaal: pullbuoy, paddles" (nl) or "Gear: pull buoy, paddles" (en), so
  it is on the start page, in This week, in the Garmin workout and in intervals.icu. The plan
  builder writes it when it generates a session; the AI coach adds it when it writes one
  (harness rules v10); and VibeSynergy adds it from the step text (pull buoy, paddles, fins,
  snorkel, kickboard, band, wetsuit; trainer for a ride, trail shoes for a run; mat, band and
  foam roller for mobility) when it is missing. Never twice.
- **Every workout complete on its own** (#192): a planned session never refers to another
  for its content ("zelfde drills als vorige week", "zoals in week 4", "same as last week").
  The AI coach writes each drill and step by name with its cue (harness rules v11). Writing a
  session (`vibesynergy_plan_session_set`) refuses such a reference when the work steps name
  nothing beyond an intensity or zone, and returns it as an `incomplete_reference` warning in
  `checks` when the steps are written out; the start page lists it with the other plan
  checks. The plan builder writes every drill out, also in a recovery week.
- **Strength and Pilates library** with Garmin exercise mapping.
- **Strength loads from a decision order** (#448): every weight in a strength session is a
  decision from the knowledge-base article `strength-load-method`, never a guess: the same
  exercise recently (its heaviest set converted with a reps-in-reserve table), longer ago
  (reduced per period without it), a related exercise (the library's `reference` and
  `factor`, on the low side), or with no usable history no weight: the AI coach asks you for
  a working weight you know or plans an initial test, and plans the basic level until then.
  Your done Garmin sessions (weight and reps per set, with the session's RPE) are the next
  starting point. Each loaded exercise line carries `weight=` and `src=` (where it came from;
  not shown on the watch); the plan checks name a line without them, with the suggested value.
  No session comes without its weights (#963): in the sessions of the coming four weeks
  VibeSynergy fills in each missing weight when the session is stored, and works it out again
  after every done session (a line under plan changes says so). Without usable history the
  exercise says how heavy it should feel. A weight that you or your AI coach wrote stays. A
  workout followed on the watch counts too: Garmin gives its weights without the reps, which
  then come from the session planned that day. A weight goes at most one step or 10 % above the
  last one, and not up at all in a recovery, taper or race week or while a limit of yours asks
  care with that exercise.
  The AI coach reads the suggestion with `vibesynergy_strength_loads` and stores your baseline
  with `vibesynergy_strength_baseline_set`. Older sessions get their loads after `vibesynergy
  normalise garmin --dataset activities`.
  Every loaded exercise has a max (1RM) its weights follow from (#457): one you know, the
  initial test (a strength test session for the usual loaded exercises, listed in the article:
  ramping sets of 8 up to the set with 2 reps in reserve, converted with the article's %1RM
  table, so nobody lifts a true 1RM), or an estimate (from recent sets, a related exercise or
  the basic level; written by the AI coach with one line why). A weight is max × %1RM for the
  reps plus reserve, rounded down to your own dumbbells or plates (#256), else the article's step. An estimate counts in the plan at
  once and never replaces real history.
  In the portal, **Training → Zones & thresholds → Starting weights** lists the loaded
  exercises in your next four weeks of sessions or done in the last three months: one row
  each with the weight × reps it starts from, its max and the source as a small icon with a
  name (last session, older session, estimate, your entry, test, from your max). Rows that
  wait for you (an estimate, or nothing yet) come first; one tap on the tick says "looks
  right" and makes the value your own entry. A tap on a row opens a sheet (a side panel on a
  wide screen): weight or bodyweight, reps, how many more reps were possible (optional), the
  max (optional), the history in a closed row, Save (never saved while typing) and Plan the
  initial test (asks your AI coach). A done session replaces the value on its own. Not part
  of a share link (`/api/strength/baselines`, author `portal`).
  In a strength session an exercise row names where its weight comes from (last session,
  older session, a related exercise, your working weight, your max, your initial test, an
  estimate, or the basics) once you open the row, never in its main line.
- The length of a strength, core or mobility session follows its exercises (#1111): sets,
  repetitions, both sides, rests and change-overs. A core or mobility session of a given length
  gets the number of sets that comes closest to it, guided by the rounds of the workout method;
  what is shorter on purpose shows its own length. A coming session from a template that plans
  clearly more time than its exercises take is built again so the exercises fill that time: one
  visible revision, with undo. A session you or your AI coach wrote keeps its exercises. Once the same exercises were done completely
  at least twice, the time they really took counts for the coming sessions; the sets stay as they
  are. A session with every set done is not "shorter than planned". Without recorded sets the
  calculated length stands.
- **Fixed moments** (#249) are repeating events since #424: an event with a workout is a
  fixed moment of its date for the plan builder. The first time Build a plan or Races and
  events opens after the update, each stored fixed moment becomes a repeating "Group
  training" (or "Coaching a session" for giving a training) event with its workout, once,
  with one Undo; an event already there on that weekday with that kind is linked instead of
  made twice, and what an event has no field for (the kind of class, load, time of day,
  counting toward the hours, race week, "sometimes") stays with it. The plan settings show
  one line linking to Races and events. The builder also keeps a key or hard session and a
  test off an event's hard day and the day after it when the KB article `event-kinds` says
  `day_after = "easy"` (no session at all after `"rest"`). What follows is how a moment is
  placed. Every kind the plan knows (road run, trail run,
  giving a training, road ride, mountain bike, indoor ride, pool swim, open water, strength,
  pilates, core and stability, yoga, group class, mobility, walk, hike, another workout),
  each with day, time of day, name, minutes, load (easy, moderate, hard), how often (every
  week, every other week from a start date, or sometimes), whether it counts toward the
  week's hours and whether it stays in race week. A sport moment takes the place of that
  day's easy session of its sport (any session of it when the moment is hard); which kinds
  count as mobility (one mobility session fewer that week), strength (it takes the day's
  strength session's place) or core and stability (one core session fewer that week, #250)
  comes from the workout method (`[fixed_kinds]`); anything else comes on top. Strength moves off the day before, of and
  after a hard moment. A "sometimes" moment is not planned and holds nothing (#275): the
  week is planned as if it weren't there. When it happens after all, you adopt its group
  training from RunSynergy (offered to add, since it is not in the plan) or tell the AI
  coach, and the AI coach adjusts that one week (replan with action tune: the hard-day
  spacing by the method). Every moment is a complete workout: giving a training is a trainer workout
  (filled from RunSynergy's group training when there is one, #235; the session stays tied to
  its moment, so a replan keeps its workout but counts it at the moment's set length, #763), a class one open step
  until you stop it, delivered as its Garmin type (pilates, yoga, mobility, strength,
  cardio), a sport moment the method's template at its load (`[fixed_templates]`) when it can
  be built within 5 minutes of the moment's length, else one
  timed step with its name and load. Moments stored in the older shape are read in the
  current one (#249).
- **Complete weeks at once** (#268): every week of the season gets its full set of sessions
  from the first build, not later. A key session (or a long one, a brick or a test) that
  cannot stay on its pattern day, because of a fixed moment, a day kept light, a rest day or
  the method's hard-day spacing, goes to the best other free day of that week: the method's
  alternative days first (`[pattern.<sport>.alternatives]`), else the nearest, a day without
  another session of its sport before a double, and a hard session only where the hard days
  and their spacing hold. A day never holds two hard sessions, whatever the sport: a hard
  swim next to a hard run (or a moderate key session next to a hard one) moves to another
  day, else it becomes its easier version. With two sessions a day allowed, an easy fixed moment of the same
  sport (a group run in the evening) leaves the key session on its day, in the morning. Only
  when no day fits does it become its easier version, named in the revision. Each session
  stays within the KB's minimum and maximum per sport, role, phase and distance
  (`[limits]` in `season-method` or the method); minutes above a maximum go to the other
  sessions of that sport, or the week stays below its hours: one calm line in the revision and
  the preview names per sport how far and in which weeks, with nothing to do (#290 F34). A test
  never shares its day with another session of its sport. After the build every week is
  checked (roles, limits, test days); what still is not there is a warning in the revision
  and the preview, and the AI coach's fine-tuning fills it instead of deferring it.
- **The hours maximum** (#731): the plan setting "The hours cover" (`hours_covers`) says what
  `hours_min` and `hours_max` and the week's hours target count: `all` training (the default:
  everything except core and mobility) or `endurance` only (swim, ride and run; strength,
  core, mobility and group classes come on top and show in `non_counting_min` of the week's
  hours fields, next to `covers`). The builder sizes the endurance sessions to the hours and
  the plan audit checks the title, the per-sport targets and the summed sessions against the
  maximum in that same definition. A week above the maximum is flagged or it fails the audit
  (`week.hours_cap`; `week.hours_agree` for title against targets). Weeks you agreed to
  (your own edits and approved proposals) are not rebuilt by a settings change: when your hours
  do not reach them, the revision carries one flag (`hours_cap`) naming those weeks, so you
  keep them or have them changed. Saying yes has a route: your own agent, or the primary AI
  coach on your request, replans with `release_agreed` (`vibesynergy_plan_replan_preview` lists
  the agreed weeks that would change first). It builds the weeks agreed through a plan revision
  again, as one revision with undo; your own edits to single sessions stay. Without your
  request or approval it is a proposal you accept under Waiting for you.
- **What was asked for or had a reason stays**: a change you ask for in the chat counts as your
  own edit, so a rebuild keeps it (a training set, moved or skipped, a week's hours, a weekly
  goal). A limit and new training values still reach a training you only moved. What the AI
  coach changes with a reason while it fine-tunes a revision stays too, with that reason in the
  revision's `kept`, as long as its place in the season is the same: the week keeps its phase
  and kind, and the season still has (or still lacks) that training there. Where the season
  changed, the new season goes first and the revision names what was not kept and why it was
  made (flag `coach_gone`; `query/coach_changes.py`).
- **Week notes follow their week** (#733): a revision that changes a week's hours or sessions
  and leaves its note as it was marks that note stale (flag `week_note_stale`), and the replan
  run asks the AI coach to rewrite it. The plan check `week.note_matches` compares a note with
  its week and shows it as outdated when the total hours it states, or the priority it gives a
  race, differ from the week's.
  After a rebuild (`vibesynergy_plan_replan_apply`) the stale weeks are queued for the AI
  coach's rewrite at once (`stale_notes` in the answer). Every other change to a week's
  sessions or hours does the same (#788): a session you move, skip or put back, a week's
  hours choice, a concept the AI coach submits and a revert; a fine-tuning step of the AI coach
  names the weeks whose note it still has to rewrite. A race-week note names only planned
  sessions with their planned length, and the name of a brick run shows whole minutes.
- **A rebuilt week's hours follow its sessions** (#755): when the sessions of a week cannot
  hold its hours target (each at the knowledge base's maximum), the week's hours are lowered to
  what they hold and the entry says so (`limits`); the weeks' hours and sessions then agree. A
  fixed coaching moment counts the slot length you set, not the steps of the group workout.
- **A week is built from its hours budget** (#810): strength is reserved before the sports
  divide the week, up to your maximum hours; it only goes when the week cannot hold it even
  there, and the entry names that reason. A week whose required sessions, each at the
  knowledge base's minimum (the long session at its step of the build-up), take more than its
  hours gets the hours its sessions need, named in one line of the entry (`minima`); a week
  whose sessions cannot take its hours (their own length, their maximum, the long session's
  step) is lowered to what they hold (`limits`). The method's own hours stay in
  `planned_hours` and `line_hours`, so recovery, taper and ramp still follow the method. In a
  week without a race, hours the pattern's shares leave over, or that a session at its
  maximum or its step cannot take, go to the easy and steady sessions, up to their maximum; key, long and brick sessions keep their length.
  An easy, recovery or steady session that does not fit is named with its week, such as when a
  fixed moment that counts takes a sport's hours; when each share would be too short for a
  workout, one session takes the minutes left. A week lighter around a race next week gets
  the hours of its sessions, and a single session longer than a normal day in a B race's week
  is made shorter.
- **A session leaves the plan when its event is gone** (#751): a planned session tied to a
  calendar event (a fixed moment, a group or RunSynergy training, a date of a weekly class)
  is taken out of the plan from tomorrow on when the event is deleted, its series ended or
  that one date was cancelled, whether in VibeSynergy or in the source calendar. It is one
  visible plan revision (cause "event", with undo and room for a comment): the week's hours
  and sport targets go down with it, its week note is marked stale, and the copies on Garmin
  and intervals.icu are removed as for any skipped session. Past sessions stay as history; an
  event that comes back is added again by the next sync; a removal you undid stays undone.
  The plan check `fixed.event_exists` flags a session tied to an event that does not exist.
- **Days in a row with endurance training** (#785): the season method's `[rest] max_streak_days`
  is the most days in a row with running, cycling or swimming. Where a week would go past it, the
  builder makes the shortest day of easy sessions of that run optional, with the reason in the
  session's notes (it stays in the plan; skip it when tired) and says so in the revision. Fixed
  moments, key, long and test sessions do not move; a run without such a day stays and is
  named. The plan check `rest.streak` reads the longest run in a built or a stored plan; a session
  marked optional does not count, a race day does.
- **Swims have intensity and endurance** (#738): the builder's own swim week is technique,
  a steady swim just below CSS (base), a CSS-pace set (build and peak) and a long swim; before
  an open-water race (middle and full triathlon, 3800 m and 5 km swims) the long swim is one
  continuous swim of 1.5 to 3.8 km (`swim_continuous`). A swim's planned time is each step's
  distance at the pace of its zone (zone paces are shares of the CSS pace; your confirmed CSS when you have one, else a
  reference pace), not one flat pace, so session length, week hours and calendar agree. A replan keeps your own swims but works out their minutes at that pace too. The plan checks `swim.zone_pace`, `swim.css_set` and `swim.continuous` guard it; `swim.continuous` also reads a stored plan, and `swim.text_pace` flags a swim step whose text gives a pace against CSS that is not the pace of its zone. The continuous swim replaces the long swim of every training method (or, in a method without a long swim, its largest non-key swim), so it grows with the method's long-session limits.
- **Long sessions grow to the distance** (#285): the swims are sized from the week's swim
  hours instead of a set length (the workout method names the parameter that scales a
  template, `scale`), with a long swim that builds to about the race distance on the long
  course and a third swim there in build and peak (the method's pattern). The long run, long
  ride and long swim grow toward their KB maximum in the last load weeks before the taper
  (`grow` in `[limits]`), taking minutes from the easy sessions of their own sport; a fixed
  moment that counts toward your hours (a group run you coach) shortens the easy sessions
  first, not the long one. Recovery and taper weeks keep their own, lower maximum. The share
  of the hours per sport comes from the knowledge base (`[split]` in `season-method`, or the
  training method's own). Every workout stays complete on its own. A plan with one sport, and
  a knowledge base without these values, builds as before.
- **Strength, mobility and core follow the method** (#268, #339): each is one tick next to
  the training method, always there unless the method excludes it (then greyed out with
  the reason); ticked by default when the method recommends it. How often, how long and on
  which days come from the method (`[mobility]`, `[core]` and the strength pattern in the
  knowledge base); without those values there are no such sessions and the preview says
  which rule is missing. The preview shows where each one lands, the time of day next to a
  fixed moment, the day a session moved from and a lighter version.
- **Strength periodisation** (#737, STR-1, STR-2): two heavy strength sessions a week in the
  base, one maintenance session in build and peak, none in the last 10 days before an A race,
  placed after the week's key session; it follows a key session that moves for a day
  preference, a rest day or a fixed moment, and stays off the days around a hard fixed
  moment. It is the same for every method; a method that deviates
  (the reverse and stay-fit methods) says why in its method card. Where strength goes comes
  from the method, not from a setting.
- **Choices that follow from each other** (#339): the main race sets the sport (a trail
  race also the type), and the method list holds only methods whose knowledge-base article
  (`[method] sports`, `distances`) fits the sport and distance. When a later choice no
  longer fits after you change an earlier one, the builder changes it and says why in one
  line; the server refuses a set that does not fit. A new race known only by its name
  never restricts the sport: a name that says triathlon in whole words ("halve triathlon",
  "Ironman") preselects it, any other name only shows "the name suggests …" (swimrun and
  aquathlon suggest nothing). "No race (stay fit)" is a goal too; it
  needs a method with `no_race = true`. The stay-fit method (`method-stayfit`, #287) is one:
  varied, fitness-focused training over one or more sports in blocks of three or four
  weeks, with strength and mobility, no peak and no taper. The AI coach makes the plan
  from it in the chat; its evidence is the article `evidence-stay-fit`.
- **Training days** (#339): you pick the days you train (at least two) instead of the rest
  days; the others are rest days, and stored rest days are read as the other days. Your
  method places the sessions; two on one day only when the method allows it
  (`[addons.doubles]`) and no other day has room. Next to an easy or fortnightly fixed
  moment the plan's session of that sport keeps its day (the moment counts in the load);
  a moderate moment moves it to a day with room first, else it stays unchanged as the
  day's second session; with a method that plans one a day it is eased or dropped there,
  and the notes name the method's rule. A hard moment's day is light, as before.
- **Day preferences** (#270, trimmed in #335): a "Voorkeuren" section in the plan builder
  and `preferences` in `vibesynergy_plan_settings_set`, all optional and few: the swim days
  (also the days the pool is open), the day of the long session per sport that has one (the
  long run, the long ride; the brick goes with the long ride unless a fixed moment says
  otherwise). Training days and fixed moments are their own settings. Your training method places every
  other session, and the AI coach moves a single one when you ask. Every day preference is
  several weekdays or "Geen voorkeur" (the default); the preference rows are an accordion,
  one open at a time. A preference is soft: a session goes to its preferred day nearest to
  it when the rest days, races, fixed moments, one session of a sport a day (an easy session of that sport swaps days when that is all that is in the way)
  and the method's hard days and spacing allow; otherwise to the day nearest a preferred day
  that fits. A fixed moment wins. Relocated sessions (#268) prefer their preferred days too.
  The preview and the revision entry list where the preferences landed ("lange duurloop op
  za: 16 van 18 weken") and each one not met, with why, the day it went to and the weeks;
  the draft marks "jouw dag" or "niet op jouw dag" per session. A long-session or swim day
  that is also a rest day is warned in the form and named in the notes.
- **Fewer day choices** (#335): the run and ride days, the key-session days per sport, the
  brick, test and open-water days, the days that stay easy and times of day are not in the
  builder. A value you stored for one of them stays in your settings but the
  builder ignores it; the builder page and the preview name them once ("Niet meer
  gebruikt"), and your next Save in the builder removes them. An AI client that sends one
  back unchanged is fine (it stays ignored), a new value is refused, and `[]` removes it.
  #339 adds at most sessions a day, two sessions on one day, the strength days and how
  often and on which days for mobility and core to these.
- **The plan builder in sections** (#270, #334, #339; for a shared read-only plan since #433; its settings are groups of the one plan form): six closed rows with a one-line
  summary, the first open: Doel en sport, Methode (with the strength, mobility and core
  ticks), Uren en trainingsdagen, Vaste momenten, Voorkeuren, Wedstrijden. They are one accordion: opening a section closes the
  others and, when its title is out of sight, scrolls it to the top; a closed section keeps
  its summary up to date while you edit. The fixed moments and the preference rows inside
  are accordions of their own. Weekday choices (training days, every day preference) are toggle chips (Ma … Zo and "Geen voorkeur") with
  `aria-pressed`; each preference is a closed row with its choice ("Lange duurloop: za of
  zo"). Options show only when they apply (an add-on's options while it is on, the long
  ride and swim days for a plan with those sports). Save stays at the bottom of the screen.
- **What you can use** (#256): a group of the plan form lists the gear the
  method's swims can need: a pool, and for the drills a pull buoy, kickboard, fins, snorkel
  and paddles. Without a pool the swims on those days are left out of the plan, and come back
  when the pool does; open water, fixed moments and your own sessions stay.
  Under Training → Gear you also set the pool length (25 m, 50 m or another): the distances
  of the swims come out on whole lengths, except in a test, and the Garmin workout uses it. Everything
  is ticked until you untick it; a drill that needs an unticked item takes the method's cue
  without it, and the gear line lists only what the session uses. A second group lists what
  the strength exercises can need (barbell, dumbbells, cable machine, pull-up bar): without
  it the workout takes the method's substitute, such as a goblet squat for a back squat, and
  its notes say what was swapped or left out. There you can also give your own dumbbells or
  kettlebells and your smallest plate: strength weights are then rounded down to what you can
  load (without a plate of your own, barbell weights go in steps of 5 kg: 2.5 kg on both
  sides), and an exercise your lightest is too heavy for goes without weight. A third group lists
  what the mobility and core exercises can need (resistance band, foam roller): without it the
  session takes the method's substitute, such as a hamstring stretch with a towel, or leaves
  the exercise out. Cycling lists a power meter or smart trainer: without it rides go by heart
  rate, on the bounds of Coggan's levels, the hardest intervals go on feel, no FTP test is
  planned, and a training method that needs power is greyed with that reason. Running lists a
  hill: without it a hill session becomes the same repeats on the flat. The AI coach can
  also mark an item away for a period (`equipment.away`), which applies to the sessions on those
  dates. A group is greyed with its reason when the plan has no swimming, no running, no cycling, no strength, or
  neither mobility nor core.
- **What you can use, under Training → Gear** (#256): one closed row with the same ticks and
  the periods an item is away, stored in the same
  place as the plan form's. Save writes the planned sessions of the coming 14 days again
  where the equipment decides them, as one plan revision, and says how many changed; Undo
  puts the sessions and the ticks back. The season itself is not rebuilt. Later sessions
  follow by themselves when they come near (a daily check). A session
  with a text of its own and a session you set or moved yourself stay as they are, and the row
  says how many still use something you do not have. An AI coach's change
  of only the equipment (`vibesynergy_plan_settings_set`) works the same way.
  In the chat you say it in words ("no pool next week"): the AI coach shows a small form with
  that filled in under its answer, and saving it does the same as the row.
  "Available again" ends the absence of now and leaves a separate later one; the form names
  both. When what you can use was changed elsewhere since the form was shown, it saves nothing
  and first shows what goes now.
- **Standing agreements about exercises, on Plan → Build a plan**: a list of what holds for this
  plan, every rebuild and every new plan until the athlete changes or stops it. A fixed exercise
  puts one exercise in the place of another, in every training or in one workout, every week or
  every other week, with its own sets and reps where wanted. Variation in strength, core or
  mobility lets the exercises of one group take turns; the groups, how often they turn, the
  lighter first week and the quiet days before a race come from the knowledge base
  (`workout-method`, `[variation]`; why in `evidence-exercise-variation`). Every change first
  shows which planned sessions it alters and what to weigh; saving is one plan revision, and its
  Undo puts the agreement back too. Only the exercises change. A limit or missing equipment keeps
  an exercise out, never the other way round. A session with a text of its own follows only a
  fixed exercise that is new or changed; an exercise put back for one day stays. The chat changes
  the same list after a typed yes (`chat_app_do`), an AI app with
  `vibesynergy_plan_settings_set` (`agreements`). Code: `query/standing_agreements.py`.
- **The plan builder audit** (#290): `vibesynergy plan audit` builds seasons for a matrix of
  made-up athletes (every method with every sport and distance it declares, hours, rhythm,
  taper, season length, add-ons, training days, fixed and "sometimes"
  moments, preferences, building on recent training, B and C races, and input just outside
  what a method declares) and checks each against the invariants of a responsible plan:
  complete weeks, session limits, long sessions, hours, recovery, taper, hard days, rest and
  race days, preferences, intensity, every workout's steps, targets, texts and watch
  payload, and revisions (apply, re-apply, a small change, undo). Every threshold comes from
  the knowledge base. The report lists per method what passes, warns or fails, with the
  smallest input that shows each failure, an error and a warning apart, and per case the
  worst severity, first date, largest deviation and number of affected weeks (in `--json`).
  `--full` adds a seeded sample, `--method` one method, `--json` a machine-readable report,
  `--against earlier.json` what a change resolved, made worse or newly broke, by case and
  severity rather than by count. It reads the installed database read-only and
  builds in a scratch copy of the KB; nothing is written to your plan. The fast set runs in
  the tests on the seed KB, with today's known failures listed there.
  The checks measure what the method defines: the intensity split reads the method's own
  `[intensity_check]` (top class, unit, denominator and the targets that count; fixed moments
  are shown apart, since their intensity is unknown), the variety check looks at whether a key
  session's work progresses from week to week (a method may repeat its key sessions with
  `[variety] repeat`), the phase weeks check passes when the builder kept the method's weeks
  band or the plan's notes say which phases do not fit the season, and the preference check
  lets a hard limit of the week (rest day, race, fixed moment) win without a finding and names
  the method rule when a preference gave way (#811).
- **Key sessions build up**: over the load weeks of a phase the key sessions grow by the steps
  of the season method's `[progression]` (reps, block length or minutes per workout), the last
  step in the phase's last load week; recovery, taper and race weeks keep the usual session, and
  so does a method that repeats its key sessions on purpose.
- **A week's hours as separate fields** (#679): every plan week keeps its hours target, the
  feasible range (what its sessions can hold within the knowledge base's limits), the counted
  minutes, the non-counting minutes (core, mobility, fixed moments not chosen to count) and,
  when the target and the feasible range differ, a reason (`minima_above_target`,
  `maxima_below_target`). The builder records them on each week, `vibesynergy_plan_model` and
  the plan revision diffs show them, and the plan audit checks that a week whose counted
  minutes miss its target says why (`week.hours_fields`). A session outside its limits does not
  stretch the range, and a stored week without configured hours has no target. A fixed session is linked to its
  moment by a stable key, not by name.
- **The week's "target vs. feasible" line** (#679): when a week's hours target is not what
  its sessions can hold, the calendar's week view shows one quiet line under the week header
  with an icon that has a name ("Your target is 12 h; with your days 10 h 30 fit", or "the
  sessions take at least ..."). Three choices sit under it: the change that fits (a day added,
  or shorter sessions, which goes to your AI coach in the chat; greyed with its reason when
  there is no free day, the sessions are already as short as they can be, or no AI coach is
  set up), moving the target to the nearest limit (one revision at once, with undo and room
  for a comment) and "Leave it" (remembered for that week until its target or range changes).
  Behind a native "Details" are the target, the feasible range, the counted and the
  not-counted time and the reason. Nothing shows when target and range agree, for a race week
  or for a week that has passed. A plan revision's per-week before and after (Plan → Build a
  plan) shows the same line and details, without the choices.
- **Plan review** (#61): choose a model for it under Settings → AI coach → Tasks, and once a day,
  when the plan changed, a separate AI looks at the coming two weeks for what does not fit: a
  note that says something else than the week, a text written for another day, a change whose
  reason is gone. You get no list of findings: your AI coach handles them in the evening. A text
  that is out of date it corrects itself (with undo in the plan's history); when a training
  should change you get one proposal to carry out or turn down. Turned down, it stays away.
  After many changes on one day it looks once more.
- **Internal review of a plan:** after your season plan was built or changed a lot, or when you
  choose "Have it reviewed" under Plan → Build a plan, two or three AI models look at the whole
  plan apart from each other: does it reach your goal, is it responsible, does it follow your
  method and wishes. A chair brings that together. You read what they found, who said it and
  where they disagree; what has to change comes as one proposal, and your plan changes only when
  you say yes. Choose the models under Settings → AI coach → Tasks → Internal review; without a
  model for the chair and two judges it does not run. Each review is three or four AI calls.
- **Plan checks on any plan** (#382): the audit's invariants also run on the stored plan,
  whoever made it (the builder, an AI coach, another app, the athlete by hand), through the
  MCP tool `vibesynergy_plan_check` and as `findings` in the results of the plan writes. A
  finding names the week, day and session, says what was found (English and Dutch), the
  knowledge-base rule or setting it rests on and a severity for information only ("worth a
  look" or "likely a problem"). Nothing is blocked, refused or changed. What cannot be read
  reliably from a stored plan (a hand-written session's role, a week without a kind) is
  skipped and listed as not checked, never guessed.
  On a plan made from a plan template only the rules that
  hold for any builder run; those of the season method are listed as not checked.
  The checks include one hard session a day (`day.one_hard`; a method whose core is a double
  day, such as the Norwegian threshold pair with a morning and an evening session, counts that
  pair once), a planned multisport with its parts in order and none missing
  (`multisport.whole`), a planned race simulation that takes its sport, terrain and
  intensity band from the race profile of the knowledge base, with a reason in its text when a
  band differs (`race_sim.matches_race`, a warning; the builder makes no simulation), the long
  bricks of a full-distance triathlon as valid ride and run pairs (BRICK-2: `brick.grows`
  counts only pairs that meet the ride, run, window and last-day rules, with the run straight
  after the ride, and names what blocks a
  missing one; the builder plans such pairs itself: the long ride of the last weeks becomes a
  brick ride with race-pace blocks and no cool-down, the brick run follows it the same day,
  and the fuelling cue (FUEL-2) is in the ride's text; when the long ride cannot grow to the
  pair's ride in the knowledge base's weekly step, the plan says so instead of jumping),
  pacing that does not overlap
  between an easy and a hard session of one sport (`pacing.consistent`) and, for the builder's
  own seasons, a race-pace long session before a race the method has one for
  (`long.race_practice`). A triathlon's distance comes from its kilometres first, then from
  words in its title.
- **Concept plans** (#382): an AI coach builds or reshapes a stretch of the plan as a
  concept first. It keeps your request and choices, starts from the plan as it is or from an
  empty range, and is written, checked with the plan checks and shown as a preview (per week
  what is added, changed, moved or taken out) without touching your plan, calendar or watch.
  Applied, it is one plan revision with an entry, a notice, undo and room for your comment;
  until then it stays a concept. Your agreements and the sessions you made yourself change
  only through a proposal you approve, unless you apply the concept yourself.
- **Workout lengths and long sessions** (#290): a workout never has a step without a length (a
  session too short for its warm-up and cool-down is one easy step; the smallest main part
  is `min_minutes` in the workout method). Key sessions keep the length of their structure
  (`[limits.<sport>.key]`); leftover minutes go to the easy and long sessions. A long
  session starts from the long session you do now (the middle value of the longest session
  per week over the lookback weeks), gains at most the KB's step per load week
  (`grow.step`), also across a phase boundary, and is named in the plan notes when it stays
  below what you do now or below the KB's build-up. A phase can name the limits it follows
  (`limits_as`), so reverse periodisation builds its long sessions in the volume block.
- **The long-session path** (#732): the step of the long session counts from the longest one so
  far in the season, also after a B or C race week, so a race week does not send it back to the
  base. `reach` in `[limits.<sport>.long]` is the share of the method maximum it reaches before
  the taper. The brick run grows with the phase (`grow` with `phases` in `[limits.run.brick]`).
  With the season method's `[recent] sport_floor`, a sport does not start far below its recent
  average in the first load weeks; what the hours cannot give is named. The plan audit checks
  all of it (`long.reaches_max`, `brick.grows`, `sport.recent_floor`).
- **Tests and race weeks** (#290): two tests of a sport are at least the season
  method's `test_fresh_weeks` apart (a test done before the plan counts), within the method's
  `every_weeks`; a method's test `phases` are kept; with several sports due the one that
  waited longest goes first. With `race_counts` a hard test or a B/C race takes one of the
  week's hard days, and a recovery week holds tests only when the method gives
  `recovery_tests`. A test is never on the day of a long session or a brick nor the day after
  a hard session, the day before stays easy, and no strength that day with
  `stop_days_before_A`. The easy days around a B or C race have no long session, key, brick
  or test, and the long session of that week is the easier one. A sport has one endurance
  session a day: a second one joins the first. Long sessions right after a race simulation
  (a multisport session you or the AI coach planned) are shorter by the season method's
  `[race_sim]`, and no test falls within its `test_free_before` days before one or its
  `test_free_days` after one (it waits for a later week, or is left out and the plan says so). What the KB does not say is named in the plan notes.
- **Tests and your own hard sessions count as hard days** (#784): a hard test takes one of the
  week's hard days whatever the method's `race_counts`, with the method's gap to its other
  hard days, and a hard fixed moment of yours (a group session with intensity) keeps its day
  while the plan's own hard sessions go to another day or become their easier version. The
  plan audit checks it (`hard.spacing`, `hard.race_counts`, `day.one_hard`).
- **When a test may be planned** (#735): the season method's `[tests]` holds the numbers.
  No test within `race_buffer_days` before or after a race of any priority (the test waits for a
  later week and the plan says so); a recovery week holds at most `per_recovery_week` tests; a
  sport whose key sessions are in % of a threshold (FTP, LTHR, threshold pace) gets a retest after
  `retest_weeks` weeks without a test, in a load or recovery week of its test's phases and at least
  the spacing after the last. In a load week a test takes a day that is not within
  `long_free_days` before a long ride or run, when there is one. The plan audit checks
  `test.spacing`, `test.near_race`, `test.before_long`, `test.near_simulation`, `test.per_week`
  and `test.retest_due` (a retest the builder had no room for is named, so a warning).
- **Race weeks and the days after a race** (#290): a B race's week loses volume:
  what cannot stay on its day for the easy days before the race becomes its easier template
  or goes (named), nothing moves onto the week's other days, sessions go (named, in the order
  of the season method's `[races.B] give_up`) while the days before the race hold more than the
  week's hours or a day holds more than a normal load day of the phase (without that rule they
  stay and the plan says the week is too full), and its long sessions keep the
  season method's `[races.<P>] long_share` of their minutes. A B or C race that takes at
  least as long as the week's long session of its sport is that week's long session (its
  goal time, else its distance at `[race_length] minutes_per_km`). The days after a B or C
  race, as many as `[races.<P>] recovery_days` gives for the race's length, hold no test and
  no key or hard session; the rows grow with the race length, from a day for a short race to
  a week or more for an ultra. What the KB does not say is named in the plan notes.
- **A race's own time counts in its week** (#734): the estimated time of a B or C race
  (`[races.<P>] race_load_share` of it, together at most `race_load_max_share` of the week's
  hours) comes off the hours of its week, so the other sessions get the rest. A group session
  on a race day is not counted twice. The plan audit checks it as `week.race_load`.
  A stored week does not keep its hours before the race, so there the sessions and the race are
  held to the athlete's maximum hours per week, and `not_checked` says so.
- **B and C races steer the rhythm** (#730, #783): the week after a B or C race that takes
  longer than the season method's `[races.<P>] recovery_week_over_minutes` is a recovery
  week in the 3:1 rhythm (the rhythm counts again from it), and its long session keeps at
  most `recovery_week_long_share` of the longest one so far. In the recovery days after such
  a race (`recovery_days`) there is no strength training when `recovery_strength = false`;
  the plan says it left it out. A B race's week has at most `sharpen_per_sport` sharpening
  sessions per sport and no hard strength in the `heavy_strength_days` before the race, also
  when those start in the week before. What
  the KB does not say is named in the plan notes.
- **Day choices per sport** (#290): the builder has no general "hard days" or "longest
  session"; such stored choices move on load to the key-session and long-session days
  of each sport (within the sport's own days, never a day that stays easy when another is
  left). The Voorkeuren section warns before a build when chosen days contradict each
  other (a key day that stays easy or is a rest day, a key or long day outside the sport's
  days, a sport whose only days all go to its long session); the plan notes say the same.
  A key session whose chosen days do not fit takes one of its sport's own days (the day of
  an easy session of that sport, which moves) before a day outside them, and never the day
  of another sport's long session or the day after a long session when another day fits.
- **Mobility** (#126): a choice in the plan builder next to strength: on or off, sessions per
  week, minutes per session and when (after an easy session, on a rest day, or before a run
  that is not hard; each explained on the page). What you leave alone follows the workout
  method's defaults, and every revision names them so you can change them. Mobility is light
  load: it never lands on a hard day, a race day or a day off, never takes another session's
  place and does not count against the week's hours. The sessions (hips and hamstrings, ankle
  and calf, upper back and shoulders for swimming, a general round) come from the workout
  method in the knowledge base only, each complete with its exercises, times or reps, cues
  and a gear line (mat, band, foam roller); without them the builder makes none and says
  which rule is missing. Between the exercises is a change-over of 15 seconds
  (`change_over_s` in the method), a rest step on the watch, and those rests count in the
  session's minutes; `vibesynergy_workout_rerender`
  adds it to sessions already planned. They reach Garmin as its mobility workout (stretches as exercise
  steps, a timed step with the text where Garmin has no exercise), intervals.icu as Yoga, and
  the calendar and iCal feed like every session. A mobility or yoga activity counts
  as done for a planned mobility session; Pilates is a sport of its own and sits with core and
  stability (#673). The AI coach adds, moves or skips mobility like any
  session (harness rules v15). `vibesynergy plan mobility on|off` switches it.
  The knowledge base explains mobility for the AI coach (#292): an evidence article
  (`evidence-mobility`: range of motion, timing before hard work, and what mobility does not
  do: it does not prevent injuries or speed recovery), a method (`mobility-method`: dose,
  which kind of mobility suits which kind of session, progression over the season, when not
  to stretch and when to see a professional) and eighteen sessions of four kinds: a block in
  or after a strength session, a short session (per area, per sport, after a hard day, a
  full-body rest-day session), a short activation before a run, ride or swim, and a focus
  session on one area (hips, ankles, upper back, shoulders). Every exercise names its cue,
  its hold or reps and a lighter and a harder variant. The AI coach chooses and places them
  with that guidance; the builder's own placement is unchanged.
- **Core & stability** (#250): its own choice in the plan builder next to strength and
  mobility: on or off, sessions per week, minutes per session and when (after an easy
  session, on a rest day, or after a strength session; each explained on the page). What you
  leave alone follows the workout method's `[core]` defaults, and every revision names them.
  Core is light to moderate load: never on a hard day (a strength day only when you choose
  "after a strength session"), a race day or a day off, never in another session's place,
  outside the week's hours, and on a day without mobility when another day fits. A fixed
  pilates or core moment counts as one of the week's core sessions and keeps its day free of
  another; whether a strength session's own core work counts is the method's
  (`strength_counts`). The sessions (anti-rotation, hip stability, a runner's core round, a
  swimmer's core round for triathlon) come from the workout method in the knowledge base
  only, each complete with exercises, times or reps, cues and a gear line (mat, band);
  without them the builder makes none and names the missing rule. They reach Garmin as a
  strength workout with exercise steps (plank, dead bug, bird dog, hip raises and the like;
  a timed step where Garmin has no exercise) that flows without lap-button pauses,
  intervals.icu as WeightTraining, and the calendar and iCal feed as "Core & stability". A
  core, pilates or strength activity counts as done for a planned core session. Pilates is its
  own sport (activities, planned classes and fixed moments); the week bars list it in the core
  and stability row, not under mobility (#673). The AI coach
  sets it with `vibesynergy_plan_settings_set` and sees it in the preview (harness rules
  v17). `vibesynergy plan core on|off` switches it.
- **Exercise library** (#300): every strength, core, mobility and activation exercise a
  workout can name (67 of them) is explained once, in Dutch and English: what it is for,
  how to do it in three to five steps, the main point, common mistakes, an easier and a
  harder version, and when to take care (a signal for you and the AI coach, not a ban). In a
  workout's exercise list (the calendar, the plan, the start page and anywhere a planned
  workout opens) each exercise is a numbered row that opens in place to its explanation, one
  at a time per workout; closed, it shows the exercise in bold with a symbol for an
  explanation (a book) and, when the picture set has them, for pictures (a picture), and
  below it what to do (sets, reps, rest, weight); a line separates the rows. The one step that only gives intervals.icu the
  session's length ("Main set", "40 min free") is left out of a strength session. The
  strength sessions of the workout library are named in full words, without abbreviations
  (such as "Strength build: squat 55 min"), and the AI coach writes names and labels without
  abbreviations (`coach-writing-style`). The library
  is coaching content in the knowledge base (`exercises-strength`, `exercises-core`,
  `exercises-mobility`, `exercises-activation`, synced with `vibesynergy kb sync`), so an
  edit there applies at once; an article an install lacks comes from its seed. An exercise
  is matched by its Garmin code, else by the start of its name. The AI coach reads an
  entry with `vibesynergy_exercises(exercise=...)` by id, name in either language or Garmin
  code. A test fails when a workout template names an exercise the library lacks.
- **Exercise pictures** (#300 part 2): an explanation shows one or two pictures of the
  exercise (a start and an end position) when the installed picture set has them, with one
  credit line naming the maker and the set's licence. Picture sets are modules shipped with
  the app, each a directory under `src/vibesynergy/exercise_sets/`; the pictures come from
  this server only, load when the row opens and keep a fixed square, on light paper in light
  and dark. With more than one set installed, Settings → System chooses the set or "No
  pictures", and whether an exercise the chosen set lacks takes its pictures from another
  set ("Fill gaps from the other sets", on by default; both saved at once); otherwise the
  one set is used. An exercise's pictures always come from one set, and the credit line
  names that set's maker and licence. An exercise no set has shows its explanation without
  one. The AI coach gets the same pictures from `vibesynergy_exercises(exercise=...)`.
  Installed: **Workout Guide** line drawings by Bryl Lim, partly after Everkinetic
  (CC BY-SA 4.0), recoloured for a light background, for 44 of the 67 exercises; licence
  and changes in THIRD_PARTY.md.

  *Adding a picture set:* download the set yourself, write a mapping file (the set's id,
  name, licence, licence address, credit, source address, version and style, and per library
  exercise id one or two pictures by their path in the download with an alt text in Dutch
  and English), then run `uv run python tools/import_exercise_pictures.py --source <download>
  --mapping <mapping.toml>` (`--svg-fill "#172b35"` recolours drawings made light for a
  dark background; a set's mapping is kept in `tools/exercise-set-mappings/`). It copies the mapped pictures into the set's directory with its
  `set.toml` and refuses a set that does not pass the check every set is held to: the
  licence and credit present, every id an exercise in the library, every file present inside
  the set's directory, SVG, WebP, PNG or JPEG of at most 300 kB, and no script or outside
  reference in an SVG (`tests/test_exercise_pictures.py`). Record the set in
  THIRD_PARTY.md and put a `LICENSE` note in its directory (a replaced set keeps it). The
  script downloads nothing.
- **Training methods from the knowledge base** (#253, #252): every method is one article
  `method-<id>` (topic `plan-methods`): the card text and one TOML definition, read by one
  reader (`plan_methods`). The builder offers the methods that fit the sport and distance
  (running, triathlon, cycling and swimming) and names the ones the knowledge base misses
  part of; choosing one fills in its defaults; an add-on it excludes is greyed out with the
  reason, one it includes says so. The season engine reads the method's phases (with their
  shares, fixed peak and cycles such as block periodisation's HIT weeks), rhythm, taper and
  recovery per A/B/C race, hard days (a hard session beyond the limit or too close to
  another becomes its easier template), the weekly pattern in roles that each sport's method
  fills with its templates, its tests, bricks and strength phases, and puts the intensity
  split on each week. Its own templates (with targets in its own words: VDOT paces, race
  pace, a MAF ceiling, lactate, RPE, CSS offsets, all relative) render for intervals.icu and
  Garmin; % of threshold pace is a new target. The daily advice inputs and the replan run get
  the method's adjust rules. Friel without its article builds as before. Under the method
  choice only the chosen method's card, closed ("Over {method}", #265: how VibeSynergy
  applies it, goal, pros, cons, for whom, sources) and a one-line help per
  builder choice from `plan-builder-help`; seeds in `docs/plan-methods`.
- **Mixed-sport seasons** (#254): the A race's sport and the chosen method set the season's
  backbone; each sport has its sport method (the main method's default, the KB's suggestion
  or the athlete's choice). A method plans a goal only when a method fills every sport of it
  (`[roles.<sport>]`): a swim method is no triathlon method, and the form, preview, MCP and
  draft refuse a method or sport method that leaves a sport empty (#801). A B or C race in another sport gets a race block of that sport
  (`race_blocks`): a maintenance dose all season, sharpening weeks before a B race (the long
  session building up, a specific session a week), then the B/C taper and easy days. The
  dose per distance, the block's length, how much of a week's hours it may borrow and the
  taper share are KB rules (`[blocks]` in `season-method`); without them no block is built
  and the rule is named. The block borrows from the main sport's easy volume, never its key
  sessions, keeps the week's hours, and its hard session keeps the hard-day spacing across
  sports (else it is eased). When the hours or the weeks do not cover the dose the preview
  warns and offers the choices (goal "finish", move to C, raise the hours, accept the risk),
  each a ready edit that runs the preview again. Adding a race in a sport the plan does not
  train asks whether to add the sport and with which method (`block_sports`,
  `sport_methods`); Doorvoeren makes one revision. The plan builder lists every race in the
  season with its priority or the one VS proposes (A for the goal, B or C by date, distance
  and sport from `[blocks]`); one Save carries out the settings and priorities together. The
  preview, the draft and the revision's entry list the blocks per race.
- **Build on your recent training** (#251): a checkbox in the plan builder, "Bouw verder op je
  recente training", on by default and stored with the builder settings (`recent`). On, a
  build or revision starts from where the athlete is: the first new week from his average
  weekly hours done (per sport, over the last weeks) within his hours range, each next load
  week no more than the ramp above the one before; the rhythm goes on (after a recovery week
  load week 1, in load week 2 of a 3:1 load week 3, also over the change from base to
  build); the base and build weeks already done
  count, so a revision does not restart base; a replan from a later date goes on from the weeks
  before it that stay as stored; after a recent A race (also one in the days before the first new week) its recovery weeks come
  first, and a long B or C race in that week makes it a recovery week; low form holds the first week, a sport tested
  recently gets no new test yet, and a missed week (too little of its planned hours) counts
  as the method says. Agreements and hand edits stay protected. Every value (weeks to look
  back, ramp, what a missed week is and how it counts, the injury ramp, the form limit, how
  long a test stays fresh) comes from `[recent]` in the KB season method; without it the
  build names the missing rule and starts from the settings alone, as with the checkbox off.
  An open complaint changes nothing here by itself: while one is open the builder offers
  "Build up more calmly in the first weeks" (off until you choose it, `calm_start`), which
  holds the hours until the first recovery week.
  The preview, the draft and the revision's entry show the starting point ("Laatste 4 weken
  gemiddeld 8,5 u (hardlopen 3,1 · fietsen 3,4 · zwemmen 1,6 · kracht 0,4); start week 6 op
  9 u, herstelweek 9 volgt je ritme"); the AI coach sets it with `vibesynergy_plan_settings_set`
  and reads it as `start_point` in `vibesynergy_plan_preview`.
- **One open at a time, everywhere (#334)**: every set of sibling collapsibles in the portal is a named
  `<details name>` group (`accordion.js`, bound once in `app.js`); opening one closes the others and scrolls it
  into view, and a closed row shows a one-line summary. Alone-in-place collapsibles, the per-source tables under
  Data (compared side by side) and a multisport's open parts are the listed exceptions.
- **Workouts** (#443): the workout library as a tab of Training. The ready workouts of the
  workout method and your own, per sport, each a closed row with its name, what it is for and
  how long it takes; your own carry a quiet icon with the name "Your own workout". Open one
  to see its steps and repeat blocks as an indented list (`4 times`: the work and the
  recovery inside it), with the exercises of a strength, core or mobility session; each
  exercise opens in place to its explanation and pictures from the exercise library, as in a
  planned workout. **Use on a
  date** opens the item sheet with this workout chosen; **Copy** makes a ready workout (or
  one of your own) into a new workout of your own, logged with an Undo. An own workout is a
  private knowledge-base article (topic `custom-workout`; steps in the workout model's text
  form), so it has versions and a change log, an update never overwrites it, and your AI
  coach can write one with `vibesynergy_kb_upsert`. The sport profiles of the workout method
  (`[profiles.<sport>]`: which fields a step has: run pace, heart rate and cadence; ride
  power, heart rate and cadence; swim distance, stroke and rest; strength, pilates, yoga and
  mobility exercise, reps, weight or time) are read by the page: a field that does not fit
  the sport is greyed with its reason; nothing is blocked. The item sheet's "Pick from the
  library" lists the same workouts, own ones included, and links here. **Edit** (own workouts
  only; a ready workout is read-only, copy it first) opens a form for the name, what it is
  for, the sport and the steps and repeat blocks: each step has a type (warm-up, work,
  recovery, rest, cool-down), how it ends (time, distance, or until you press lap), a target
  (a percentage of FTP, threshold heart rate or threshold pace, or a heart rate or pace zone),
  a cadence and a short note; steps and blocks are added, moved and removed with buttons. A
  preview of the structure follows the form when a field is left. A field the sport's profile
  does not have is greyed with its reason and stays usable. Typed fields have an explicit
  **Save**; what you typed is still there when you leave the page and come back. A save is a
  new version of the article, applied at once, with a line in the knowledge base's change log,
  an Undo and room for a comment; a workout that changed in the meantime is not overwritten.
  The exercises of a strength, core or mobility workout stay in its article. **Save to
  library** on the item sheet of a workout on a date (a plan workout, or an item with its own
  workout) keeps that workout as one of your own, logged with an Undo; the date's workout is
  unchanged. Your AI coach can put an own workout on a date with
  `vibesynergy_plan_session_set` (`template_id` `own:<slug>`).
  **New workout** opens the same form empty. While editing or making one, **Add from another
  workout** lists the steps and repeat blocks of a chosen workout; the ticked ones are added at
  the end (not for strength, core and mobility, which are made of exercises). With an AI coach
  set up, **Ask the AI coach** (on a workout: Shorter, Easier or Another sport and your own
  words; at the top: your own words) opens the chat with the "Make or adjust a workout"
  function: the coach saves the result as a workout of your own (a ready one is never changed),
  applied at once with an entry to undo in the knowledge base changes, and you can reply to
  refine it.
- **Gear**: shoes, bikes and the rest as an accordion (#247): each item one closed row with
  its distance against its lifetime and what needs attention, one open at a time; open, its
  details, your status, lifetime and note (kept with **Save**, never while you type; saving
  redraws only that item) and its service reminders. Default gear per sport; the Garmin
  mapping folds away once everything is matched. Gear of your own (#114):
  swim gear such as a pull buoy, paddles or fins, a wetsuit or a trainer, added on the Gear
  page; the new item opens in the list with focus in its first field. A one-time **mapping to Garmin's gear list** on the Gear page, with suggested
  matches by type and name (*Use the suggested matches*), each editable; a Strava bike or
  pair of shoes is its own Strava item.
- **Gear on the workout page** (#114): one tap links the gear VibeSynergy suggests, with the
  reason in words (the gear of your last workout of the same sport, else your default for
  the sport, else the bike or shoes you used last; retired gear never). A small picker
  takes other gear, no gear, or several extra items such as swim gear. Every change is kept
  in the workout's gear history (VibeSynergy, Strava or Garmin). The main item counts in the
  km totals at once. A session that was recorded twice counts once, on one item: your own
  choice on either record (the latest when they differ), else the gear a service gave, else
  the sport's default. It adds the longest distance of its records, so wear loses no
  kilometres; other totals take the record that counts. The page of either record names that item, and *Automatic* there
  clears your choice on both. Totals a service reports itself stay as it gives them. A
  maintenance item counts from the gear's total at the moment you save it. A total can be lower
  than the one an older service was saved at; the distance since that service is then 0 until
  the total passes it, and the reminder comes later. *Done today* starts it anew.

## Health

- **Recovery & sleep** (Recovery and Sleep are one page; `#/sleep` opens it on the Sleep
  chart): the day's advice from your AI coach on top, four chips (HRV against your normal
  band, resting heart rate, last night's sleep, readiness) and one chart with a switch: HRV
  against your own normal band (each night in the colour of where it falls, below the band
  also marked), resting heart rate, sleep per night (stages and score) and readiness with
  Body Battery. The chart opens on HRV, or on Sleep when the last night was marked bad.
  Over more than a year (366 days), "All time" too, every chart shows averages per week, Monday
  to Sunday, and the page says so: missing days are left out, a week without values stays a gap,
  the tooltips name the week and its number of days or nights, and a table lists the nights per
  week. A week is not judged against a limit or your band, which are meant per day; the chips
  keep your latest values and the period's sleep averages stay over all its nights.
  Closed rows hold the detail: this morning's readiness (Garmin's score and its six parts;
  after a night marked bad or incomplete the parts from that night are greyed with the reason,
  and recovery time, training load and stress still count, for your AI coach too), sleep stages and regularity (bed and wake times, hypnograms),
  during sleep (the other nightly measurements), the recovery markers your AI coach reads
  and the nights the sleep check marked, with the reason. Badly recorded or incomplete
  nights stay out of the HRV, sleep and readiness baselines and trends. Missing days are
  never drawn as zero. The AI coach also reads the 7-night averages of HRV (against your
  own range) and sleep duration.
- **Body**: the weigh-ins with a smoothed trend are open; body composition and blood
  pressure are closed rows with their latest value. **Girths and skinfolds** (#955) is a row
  too: you type in what you measured yourself (waist, thigh, hip, chest, upper arm, calf, and
  eight skinfolds), only the places you did, with one Save and Undo. Each girth shows its latest
  value, the change since the time before and a chart; skinfolds show as their sum in mm,
  compared only with a time you measured the same places, and never as a body fat percentage.
  "All measurements" lists every time with Edit and Delete. There is no judgement, target or
  reminder. The AI coach can read them like your weight; an AI may not name them in public text.
  Body, Today, Day and Recovery & sleep behind a share link leave them out; a link to Metrics,
  Correlations or the SQL page shows every metric, these too.
- **Complaints** (#461): the one home of complaints, illness and injuries, kept as a log by the
  AI coach. You tell the coach in your own words what hurts or that you are ill (a message field
  that opens the chat); the coach turns it into entries: body part and side, illness or injury,
  the score, how the pain behaves (#328: at rest, during movements, during and after exercise,
  at night, how often, how long, what brings it on, the course) and when it started. Unknown
  stays unknown, never zero; an open complaint is updated, never started twice; the coach asks
  at most one follow-up, and only when the answer changes the advice. Two quick buttons: "I'm
  ill" (cold, fever, stomach, other, and since when; a choice saves at once) and "Something
  hurts" (the same short form as on Today: where, side, score). There is no form with sliders. *Active* lists each complaint,
  worst first: a quiet icon with its name, the trend (better, same, worse), the latest score,
  since when and one line of what it means for training, with a one-tap "today? better / same /
  worse". A row opens to the warnings (fixed rules, not a diagnosis), the pain per day next to
  your training, how it goes (improving, worse again, resolved) and notes (physio advice,
  return-to-run step). The *Log* lists every entry newest first with who wrote it, "Your words"
  (what you wrote) behind a tap, **Undo** and a comment; entries apply at once, with no approval
  step. *Limits*, the *Body map* (a region filters the log) and *Healed* are closed rows. An
  illness keeps the `sick` tag on its days, so baselines skip them. Entries from before keep
  working and show without "Your words". Unsaved input is offered back after a reload. A link
  that shares the diary also shows the complaints. On Today each open complaint is a tile next to the check-in with the same status line and the same "today?" buttons (#911).
- **Limits** (#332), under Complaints: a complaint starts, is followed and ends; a limit is
  something you train around for longer ("no jumping while my knee is sore", "no overhead
  pressing"). A limit is one free text in your own words. VibeSynergy reads it when you
  save (exercises left out or taken care with, until when, a review date, advised by a
  professional or your own preference) and shows "Understood as …" under it; you correct
  that by changing the wording. It reads carefully: "no deadlift from the floor" takes care
  with deadlifts rather than leaving them all out, "goblet is fine" keeps the goblet squat,
  and "no running in the dark" pauses nothing. A pause of a whole sport read from your words
  is only a suggestion until you tap **Confirm the pause**. The plan follows at once as a
  normal plan revision with log and Undo (Undo also takes the limit back): strength,
  mobility and core workouts leave out excluded exercises and say so in the workout, an
  exercise to take care with carries your words on its own step, an excluded exercise
  with a substitute you named (a machine press instead of push-ups) is replaced by it, with
  the same sets and reps (your other limits hold for that one too), and the workout says what was swapped (#787), a workout with no exercise
  left is dropped with a note, a limit with nothing to read (no exercise, no sport) puts its
  own words as a reminder ("Adjusted for your limit: keep this in mind: …") on every
  strength, core and swim workout while it is in force and until it ends (#736; its review
  date, when it has one, marks it due), a library session an AI coach writes into the plan
  keeps to your limits from the start, a confirmed pause leaves out that sport until its date (the
  season is rebuilt from next Monday), and the season notes name what was left out. You get a
  warning when a limit would leave too little of the plan. Agreements and past days stay as
  they are. Every change is kept (old and new text, the reading, who, when and the plan
  revision it caused); an ended limit folds away and is never deleted. Ending a limit, or
  changing it so that it asks less, also puts back what it took out of the running week, from
  tomorrow on; what you skipped or changed since stays so, and a holiday stays free. Nothing
  comes back in a week that was laid out anew since (other training days, for example), nor a
  training you have no pool or equipment for. Ending a limit a
  professional advised asks who cleared it. Your own agent and your primary AI coach write
  limits at once (named in the history, with undo); an advisory AI coach proposes, or applies
  what you agreed to in the chat when you let that app. A share link with write access to
  your complaints writes them too, named in the history. One limit is open at a time.
- **Diary**: notes with dates and tags (e.g. sick, travel), linked to activities, and the
  feed of each day: everything that happened, the workouts (with their own notes), your notes
  and morning check-ins (stay in VibeSynergy); optional private copy of notes to
  intervals.icu. The check-in is
  made on Today or with +. A note is said first (#463): the page opens on the say-it box of
  Today (the same component, `say_box.js`, `today_say.js`, and the same `POST /diary/draft`),
  and its "Check and save" card holds the plain fields: the text, a date, the tags (a tap on
  "Add a tag", every tag there) and, when you choose, a complaint or an illness. Your AI coach
  fills the tags it reads in the words, each with the mark "Filled in by your AI coach"; a
  saved note says what was saved with "Undo tags". The plain fields are there at once and
  with no AI coach, over its limit or when it fails. The Diary has no search of its own: use
  the Search page in the More menu (an old `#/diary?q=` address goes there). Above each day's
  entries one compact line holds that day's own numbers: overnight HRV, resting heart rate,
  the night's sleep, fitness and form, each a link to where it is explained (the metric's
  chart, the day page, Training → Form). A share link sees them only when it also shows
  Insight → Metrics. A period longer than a month opens with its newest month; **Load more**
  adds the month before it and skips a month without entries, and a line says from which date
  the entries are shown. The loaded months stay when you save or delete something, refresh or
  reload the page.
- **Lab results** (#219): Health → Lab results has one row per test with the latest value,
  its date, a small trend and a quiet icon when it is outside its range (those rows first).
  A row opens a chart with the latest reference range as a band and every result with Edit
  and Delete; one form adds and changes a result with an explicit Save, and a save or delete
  can be undone. **From a file** reads a PDF or CSV file of your lab or patient portal in the browser:
  such a file is never uploaded or kept and goes to no AI service. You see every result it found,
  change or untick any of them, and save the rest together, with one Undo. A test that is not
  in the list is added under the lab's own name. What the file leaves unclear (a value, a unit,
  a date such as 01/02/2030, the date of one column) you fill in yourself, and a result of
  another sample than blood asks you to check its name; a result that is there already or has no
  exact number ("< 5") is greyed with its reason. A scan or photo, also taken on the spot,
  needs the AI: the page shows it, you cover what is nobody's business (name, date of birth,
  patient number), and only your tap on **Let AI read this** sends it to the AI service you
  chose, every time again. The picture goes out without the covered parts and without the place
  and time a photo carries, is kept nowhere, and counts toward the monthly limit; you compare
  the copied values with it before you save. When the chosen model cannot read images the
  button is grey and says why. An AI app you give the separate `lab.read` and `lab.write` rights can do the
  same from what you tell it from a lab report. Your AI coach weighs the
  latest result that is outside its range without naming the test or its value in what it
  writes. Lab results are never published, shared or sent to Strava, Garmin or another
  service than your own AI, and the public
  insight line refuses a text that names a lab test.

## Insight

- **Metrics**: any metrics over any period, shared time axis or indexed to the average,
  smoothing, a comparison period, statistics and a table.
- **Correlations**: two daily metrics, same day or with a lag of up to 7 days.
- **SQL**: one read-only SELECT over the documented tables, as a table or a chart.
- **Anomalies and baselines** (also over MCP), leaving out sick days.

## Knowledge base

A wiki that ships with VibeSynergy, in the More menu. Your AI coach reads it; you browse it.

- **Your language** (#273): a shipped article has its Dutch source text and, where translated,
  an English text in the same article. The portal, `vibesynergy_kb_get` and the method cards in
  the plan builder (card, add-on reasons, one-line help) show the language from Settings →
  System; an article with no text in your language shows the Dutch text with "(only in Dutch)".
  Your AI coach writes in that language too, in one order everywhere (reports, prompts,
  published text): the coach language from the coach settings, else the language from
  Settings → System, else Dutch for a background task. This also holds without a chosen coach
  profile. Custom articles and notes stay as written.
  `docs/kb/README.md` has the reading rule and lists what is still to translate.

- **Tabs**: Methods, Workouts, Articles, Rules, Sources and Changes, one row (the Workouts tab
  keeps the workout method and the exercise library and links to Training → Workouts, where
  the ready workouts and your own are), with a search
  field above it over the whole knowledge base (articles, rules and sources in use). Each
  tab is a list of closed rows with a one-line "used for"; quiet icons mark your own
  (custom) articles and articles that have notes.
- **An article** shows its text, its notes (author and date), its sources and the rules it
  holds or cites as links. Version history and whether it is shipped or custom sit in a
  collapsed Details. Shipped articles are read-only.
- **Notes**: on any article you add a note (free text, explicit Save), change it or remove
  it. Each note shows its author and date; every change is logged with an Undo, and your AI
  coach reads an article together with its notes. A note adds to an article and never
  overrides a method or a safety rule. When your AI coach judges that a note departs from a
  rule, the note carries a quiet icon with the text "Departs from rule X" (the rule links to
  its text); the rule still applies.
- **Custom articles**: "New custom article" in Methods, Workouts and Articles (title, text,
  sources, explicit Save), or "Ask your AI coach to draft it" with a few words about what
  it is for. A custom article is yours: you can edit, archive and bring it back; it carries
  an icon with the name "Custom article". Your AI coach uses it like a shipped one.
- **Archived articles** are hidden; "Show archived" lists them, read-only.
- **Changes**: what waits for your decision, the changes applied without asking (with Undo
  and comments) and the knowledge base's warnings.
- The AI coach's own instructions (the coach prompts) are under Settings → AI coach → Advanced.
  The old addresses of the Coach's Working method, Knowledge and Coach prompts pages redirect.

## The AI coach and AI apps

Details: [AI_HARNESS.md](AI_HARNESS.md), [COACH_RUNNER.md](COACH_RUNNER.md),
[COACH_PROTOCOL.md](COACH_PROTOCOL.md), [MCP.md](MCP.md).

- **AI coach inside VibeSynergy** on your own API key, with seven providers in this order:
  Anthropic (Claude), OpenAI, Google (Gemini), xAI (Grok), OpenRouter, any other
  OpenAI-compatible API or gateway (its address, and a key when it asks for one) and a local server
  (any of them works just as well: nothing a model reads names a model or provider,
  and what a provider lacks, such as thinking settings or prompt caching, is left out), or
  on your own account by signing in where the provider allows it (#399): **Sign in with
  OpenAI** shows a link and a short code, you type the code on any device and the card links
  by itself, and your ChatGPT plan is used instead of API credits (an unofficial route that
  may stop working; an API key always works); **Sign in with OpenRouter** sends you to
  openrouter.ai to approve VibeSynergy and back, and OpenRouter hands it a key of its own,
  paid from your credit (needs the portal on https). Anthropic only with an
  installer's own approved registration; Google and xAI take a key; see
  [INSTALL.md](../INSTALL.md)),
  off until you switch it on: morning advice, evening review, week review, race brief,
  check-in, injury and threshold tasks, each with its own switch, schedule, model and
  thinking level, a monthly limit with warnings for use on an API key, which you can switch off. No model is chosen for you: until you
  choose one for a task (the screen suggests one that fits the task's recommendation), the
  page says "Choose a model" and that task skips with one plain line; an install that
  already ran keeps the model it ran on.
- **Coach screen** (#1045): a button in the header shows only what matters: today's advice in
  one sentence, recovery, fitness and sleep, today's session and the next one, and under it the
  main chat. Up to four buttons above the message field fit the moment: the check-in while it is
  open, how it went after a workout, tomorrow in the evening. Tap a fact or a session to ask your AI coach about it; without an AI coach it opens
  its page. On a wide screen your week, the
  activities of the last 7 days and the month stand beside the conversation, the same parts as
  elsewhere in the app; on a phone they are folded behind one row, and the top folds to one line
  while you talk. The button on the screen brings
  the full app back, and this device remembers which of the two opens first.
- **Talk to the AI coach** (#1047): off until you turn on **Speech** (Settings → AI coach), per
  device. A microphone next to the message field writes what you say in it; you check the text
  and send it. "Read aloud" under an answer reads it, and the answer to a question you spoke is
  read by itself. You choose the language, the voice and the pace. Your browser does the
  listening and the reading; its maker may get the sound for that, VibeSynergy does not. For
  each of the two you can choose a paid service instead, with your own key: your recording or
  the text of the answer then goes to that service, and VibeSynergy keeps neither. It bills your
  own account there. Listening with it also works in an app on a phone's home screen: your words
  appear while you talk, and when you are done the whole recording is written out once more. For
  listening, for those first words and for reading aloud you choose the model from the provider's
  own list. The chat says whether it listens, writes down or reads aloud.
  Instead of in steps you can talk **live** (#1048): a conversation as on the phone, with the paid
  service. What you and the voice say shows on the screen, with the time and about what it costs.
  The service only listens and talks; your AI coach answers with its own memory, rules and Undo,
  and each question stands in the chat with its answer. The service gets your voice, the last
  messages of the chat and the answers. It ends after a silence and at a monthly maximum that you
  set or turn off. In the background or with the screen locked it goes on for 1, 5 or 15 minutes
  or until you end it, as you choose per device; the server ends one that a page no longer keeps.
  When your device pauses the microphone the chat says so, and takes it again when you return. Publishing is never done on a spoken yes: you type that one.
  Where the browser cannot listen, as can happen in an app on a phone's home screen, the chat
  points to the microphone on the keyboard.
- **Chat with the AI coach** (#382): the speech-bubble button in the header of every page
  opens one ongoing conversation, full screen on a phone and a side panel on a computer;
  the page stays underneath. The AI coach knows the page you write from, today's advice
  and your races. What you ask it to change (a session, a week, a race, a setting, the
  knowledge base) is done at once as your own request, with its Undo in the answer; an
  agreement goes to its memory, a complaint or note you mention can go in your diary. It can do
  what an AI app can over MCP (#995), so also your limits, check-in, plan builder settings, a
  replan, removing a race or fetching new data. It publishes a done activity on
  Strava or Garmin only after the chat showed you the exact text and you said yes, each time again: the app asks
  that question itself, and a changed text or place asks again. It
  looks at your lab results, photos and videos when your question asks for it; those then go
  to the AI service you chose, except photos that came from Strava. What you can do in the app
  you can ask for here: gear and its upkeep, start points, a threshold, a lab result, a photo's
  caption, a proposal that waits, your settings, undoing a change. It goes through the same
  checks and undo as the button on the page. What leaves VibeSynergy (a route to Garmin, taking a
  public text away), cannot be brought back, lets others see something or changes what the AI
  coach goes by waits for your typed yes, as does taking a race or event away. Yours alone: keys, passwords and connections, who has
  access, what the AI may cost, bug reports, database queries, starting a coach report and
  deleting a note. The plus next to Send adds a photo, a picture
  from the camera or a file (PDF, CSV or text, #1014): it stands above the message field until
  you send it, also on your other devices, and goes to the AI service you chose only then,
  without the place where a photo was taken. The **Files** tab shows the photos and files of
  every conversation; tap one to put it in the conversation, download it or remove it for good.
  Ask for a list or a table to keep, and the AI coach puts a text file or a CSV for your
  spreadsheet under its answer; it stands in the same tab.
  Ask how something develops, or let it choose, and it shows an **interactive chart** under its
  answer (#1046), of up to three metrics. It starts small, so the chat keeps the room; tap it for
  the full chart: tap a day for its value, choose 4 weeks, 3 months or
  1 year, open the values as a table or go on to Metrics. The AI coach only chooses what to
  show; the app draws the values it has stored.
  When it explains exercises, their **drawings** stand under the answer, one row per exercise;
  tap a row for how to do it. An exercise without a drawing shows its name.
  An answer about lab results in a file stays between you and the page, as with your stored
  ones. A model that cannot look at pictures shows the photo choices in grey, with the reason. What it
  changed or wrote in an answer is one collapsed line under it ("5 changes made", with a
  count per kind when there are several kinds). Opened, each change is told in plain words
  (the race and its date, the session and its day, the first words of a memory note, and
  from what to what where that is short), with its own Undo and Comment; several writes to
  the same thing in one answer are one entry showing the end result. "Undo everything from
  this answer" shows only when every change can be undone there, with one confirmation. A
  change that waits for you stays visible above the line; an answer that changed nothing
  has no line. Tell it what a done activity was (a training you gave, a race, leisure) or
  how it felt and it saves the purpose and effort with that activity; say that the public
  insight of an activity is not right and it passes your correction on, so the insight is
  written again and the published text follows. A change that cannot be made
  (a day in the past, beyond the plan) it explains; what the safety rules or your targets
  say about a change it tells you, and adapts or asks. The answer appears as it is written, a Stop button ends
  it, and closing the page loses nothing: the answer is there when you open the chat
  again. What you type stays on the device until you send it. An answer on
  an API key counts toward the monthly limit; a turn has a ceiling on steps and length.
  Without an AI coach set up the chat says so and links to Settings → AI coach. AI apps
  read it with `vibesynergy_chat_history`. The chat runs on the **Chat** task's model; making
  a plan runs on **Chat: helper model** from its first turn, and your AI coach calls that model
  in itself when a question needs hard weighing. Today, your recovery, this week and the next
  are at hand with every message, so an ordinary question is answered without looking up.
  It shows any part of the app under an answer, looking and working as on its own page: your
  week, a month, a day with its workouts, activities, one activity (its numbers, how it went, the
  route with charts, laps and zones), a night, the check-in of today, the forms of the
  + button for a measurement or an activity, exercises with their drawings, and a
  proposed threshold with **Take over**, **Ignore** and Undo, and the pages Zones & thresholds, Gear, Lab results,
  Form, Performance, Progress and Races as they are. Say a value ("I weigh
  75.2", "blood pressure 120 over 80", "I walked for 40 minutes yesterday") and the AI coach saves
  it, with Undo under the answer; for the rest
  a button to the right page (#1049). A plain request for a known part ("show my week", "what is planned tomorrow?", "show my
  sleep") and the matching buttons on the coach screen are answered by the app itself: at once and
  without an AI call (#1053).
- **Conversations** (Coach → Conversations, #382, #464): the chats with your AI coach, laid
  out like a usual chat app. On a computer (from 900 px) the list is on the left and the open
  chat on the right; on a phone the list comes first and a chat opens full screen with a back
  link. The main chat is always the first row and opens in the same chat window as the button
  at the top of every page; it cannot be archived or deleted. The **+** starts a separate
  conversation, with a title or named by your first message; the functions, such as making a
  plan, work there too. A row shows the title and the date of the last activity. The AI coach
  in the main chat knows what you discussed in the open ones (a short index, and it reads one
  when it needs to), and a separate conversation knows the main chat. The chat's **⋯** menu
  has **Archive conversation**, which hides one at once with one line "Archived." and Undo; it
  stays as it was under Archived and **Bring back** returns it. **Delete conversation** in the
  same menu removes it and its messages for good after one confirmation (a plan change made
  in it keeps its log and Undo; a concept left open in it goes back to the kept drafts); it
  waits while the AI coach is still answering. The portal reads the list with
  `GET /api/chat/sessions` (the main chat as `main`) and deletes with
  `DELETE /api/chat/sessions/{id}`.
- **Name and public text in the chat** (#665). **Write it with your AI coach** at the name and
  texts of a recent activity (or ask in the chat) has the coach propose a name and public text,
  in a short, factual or upbeat tone and with your own wishes. It is saved at once, with
  **Undo** and the earlier versions on the activity page. For a published activity whose texts
  are kept the same on Strava and Garmin, you see it first and save it with **Use this text**.
  The coach publishes only on your yes, and an AI insight that copies words from your private text, notes, check-in or complaints is refused, also from an AI app (#937). A name or public text from the AI coach or an AI app never adds a health detail (#922); what you type yourself is up to you. The same goes for the name an AI gives a planned session or an own workout, because your watch can use it as the title of the activity (#937).
- **Feedback on an activity** (#382). Beside the insight on your activity page, open the chat to discuss how it felt, anything that hurt and what to do next. Your AI coach can record a complaint and adjust upcoming sessions with Undo. Without a working AI coach the button is greyed, with the reason and a link to Settings → AI coach.
- **Review the week in the chat** (#382). **Discuss the week with your AI coach** on the week in
  Plan → Calendar opens the chat for last week (this week from Wednesday on, last week on Monday
  and Tuesday). Pick how the week felt and what to change for next week, or just write. The coach
  answers with a short review and may adjust the coming days; each change has a log line and
  Undo, and a past day is left alone. Without a working AI coach the button is greyed, with the reason
  and a link to Settings → AI coach; in a share link it is not shown.
- **Plan a threshold test in the chat** (#382). **Plan a test with your AI coach** at the top of
  Training → Zones & thresholds opens the chat with the `threshold` function. Pick the test (FTP
  on the bike, threshold run, CSS swim; a sport without training in the last 90 days is greyed
  with its reason) and a day, or let your AI coach suggest one, and add words of your own. The
  coach looks at how old your thresholds are, your recent training, recovery, complaints and the
  coming days of your plan, puts the test in the plan from the knowledge base's test protocol and
  keeps the days around it easy. Each change has a log line and Undo. Without a working AI coach the
  button is greyed, with the reason and a link to Settings → AI coach; it is not shown in a share link.
- **Talk about a diary note in the chat** (#382). **Discuss with your AI coach** on a note in
  Today → Diary (notes of the last 60 days) opens the chat with that note. Say whether you want
  just advice, an adjustment of the coming days or nothing to change, or just write. The coach
  weighs the note with the other notes of the last two weeks, your recovery, complaints and plan,
  and answers advice first; if it adjusts the coming days, each change has a log line and Undo and
  a past day is left alone. You can also ask in the chat without a note. The button shows only for
  your own notes and not in share links; in this dense list it is hidden, not greyed, without a
  working AI coach (the chat and the other entry buttons link to the setting).
- **Adjust the plan to a race change in the chat** (#382). **Discuss the plan with your AI coach**
  in the sheet of a coming race or one-off event (Plan → Races or the calendar) opens the chat with
  that race. Say what changed (a new race, the date moved, the priority changed, the race is dropped
  or something else) and add your own words. The coach weighs the race calendar, the weeks around the
  race, your training history, recovery, complaints and the plan methods, and answers advice first;
  if it adjusts the coming days, each change has a log line and Undo, a past day is left alone and
  the plan is checked afterwards. The background replan ("Schema herzien") keeps running as before.
  Without a working AI coach the button is greyed with its reason; it is not shown in share links.
- **Change a planned session in the chat** (#382): the planned session sheet in the calendar
  has **Change with your AI coach** for a future session. The `session` function offers move,
  swap or skip, days and sessions from your plan horizon, and optional words of your own.
  Past days and completed sessions stay as they are. Changes appear with log and Undo;
  a swap is two visible moves. The AI coach checks the plan and names one finding briefly.
- **Make my plan in the chat** (#382, one form since #417): Plan → Build a plan is one form.
  First the choices, in closed groups with a one-line summary, one open at a time: Goal (the
  race you train for or none, and how long), Sports (the sports only when you pick no race;
  what you add: strength, mobility and core, or nothing extra), Days and time (training
  days, time a week) and Method (a method or "let the AI coach choose"). Below them a small
  field, "Anything to add?", for anything in your own words; then one **Make my plan**
  button that sends the choices and your words together. What you chose and typed is kept in
  the tab (`sessionStorage`, the helper of the other forms): after the browser drops the
  page it comes back as you left it, after a reload by hand it asks first, and it goes when
  you make the plan. Choosing a method sets the test weeks, rhythm and taper, and the days
  you leave out are the rest days the day preferences are checked against. The questions the AI coach asks there are the same form. Pick a race and what VibeSynergy knows
  of it comes with it: its date sets the period, and its sport, distance and goal time show
  under it instead of being asked. Only what you set yourself (in the builder or with your
  races) is filled in; what you leave open, your AI coach works out, and it is told what came
  from the race, from your settings or was chosen now. After every choice the form asks the
  server what still fits (`POST /api/chat/functions/plan/fit`, one call for every field, from
  the knowledge-base methods: their sports, `no_race`, hours a week and the add-ons they
  leave out). An option that does not fit the answers before it is greyed (a dashed edge)
  with its reason in a line under the field that the option is described by, stays
  reachable by keyboard and cannot be chosen: a triathlon greys the methods not made for
  one, a few hours a week greys a method that asks for more, "no race" leaves only the
  stay-fit method, and a period longer than the time up to the race is greyed. A method is
  judged by the plan builder's own check (`choice_problems`, the method's `sports` and
  `distances`) on the settings the choices would save: the race's sport, and its distance
  read from the race as the builder reads it. A race without a usable distance leaves every
  method of its sport open; a duathlon greys a method whose sports cover none of the race's;
  a race whose sports the data cannot tell leaves the methods open with a line that the AI
  coach weighs the method. A saved fixed moment on a day you leave out is named under the
  days (it stays in your week, also on a rest day). Opening the form announces nothing: a
  saved choice that no longer fits shows as not chosen, greyed with its reason on the
  option. After your own change a later choice that no longer fits moves to the nearest
  that does (a period to about the same length, a method to "let the AI coach choose"), said
  in one plain line by that field; the server refuses on sending exactly what the form greys, and the refusal names the
  choice and its reason. The form waits for the answer to the last choice before it sends
  (one call about 150 ms after a quick run of choices, the last one wins). When the concept
  is applied the choices are saved whole: a goal race sets the plan's sport and distance
  with it, and strength, mobility and core are each written as themselves (the form applied
  unchanged leaves the settings as they were). The refresh never redraws a field, so what you typed and the focus stay. The
  plan settings are part of the same form (#433), as more groups after Method in the same
  accordion, each prefilled and with a summary: Tests and starting point (test weeks, build
  on your recent training), Rhythm and taper, Preferences (day preferences)
  and Other races (B and C priorities and race blocks of another sport), then one line that
  fixed moments are repeating events now, linking to Races and events (#424). They go with the
  one button and are saved with your choices when you apply the plan (race priorities
  through the races, like the builder); there is no separate settings page any more
  (`#/planning/builder/settings` opens the form). Without an AI coach it is the same form:
  its button shows what the builder makes of these choices and settings, to carry out or
  keep as a draft; the button then reads **Make a draft plan**, and one line says that it makes
  a draft and how to set up the AI coach. Without a plan the builder makes the first one from
  the settings; one that would not hold what the goal asks is not made, and the preview names the
  hours a week that are enough. With an AI coach the
  button opens the chat with "make my plan"
  active. Your AI coach reads the methods, your builder settings, races, limits and
  complaints, recent training, fitness and your present plan; asks only for what it still
  misses; then makes a concept plan, runs the plan checks on it and settles what it can
  itself (hours that do not add up, names that do not match the steps, fixed moments with
  the wrong length, the taper length from the method) before it shows you anything. Only a
  real conflict or an important choice reaches you, as a short question with options under
  its answer (at most three at once; you can also answer in words), never as a list. The
  answer carries a preview card that leads with one line, "Ready to apply" or "2 choices
  for you" (or "Needs your look: …" when it could not settle something), then the weeks,
  sessions per sport, what changes against your present plan (or that this becomes your
  first plan); the technical points sit in a collapsed "Details".
  A plan revision or replan never hands you a list of check points either.
  **Doorvoeren** applies exactly the version the card shows, as one plan revision with its
  entry and Undo (the Undo shows in the chat), and stores the choices you made in the form
  in your builder settings, so a later revision starts from them; while the AI coach is
  still answering it waits. **Concept** keeps it: it stays listed under the request block
  and can be shown again. A concept left unfinished (stopped, or a limit reached) is listed
  as "not finished"; **Weggooien** (Discard) closes any of them without changing the plan. A reply in the chat reworks the
  same concept; a message about something else ends the function. The chat has no menu for
  it: ask in your own words ("maak een schema voor …") and the AI coach shows the same
  form under its answer when it needs your choices; Plan → Build a plan stays. The AI coach never applies a concept made
  in the chat, also not in a scheduled run: only your button does. A build you start
  yourself may take more steps than a normal answer (its own ceilings), and the monthly cap
  still holds. Without an AI coach the block says so and links to the setting; the builder
  below it works as before.
  A chat without messages opens with a short introduction (fixed text, not written by the
  AI coach, so also shown when the chat is off): grouped example questions that fill the
  message field when pressed, without sending and without replacing what you typed.
- **Today's advice and your check-in in the chat** (#382): the advice card (start page and
  Coach page) has a quiet **Talk it over** button, and a filled-in check-in has **Talk about
  it with your AI coach**; both open the main chat with the function "Today's advice" active
  and a first line in your name. Your AI coach answers in the chat, in the same short
  written style as the advice (title, core, short blocks), and you reply in your own words
  ("I only have 40 minutes", "my legs are heavy"). It asks only what it cannot work out, as
  a small form under its answer (time today, how you feel; presets next to free text). When
  today's session no longer fits, it changes it as your own request: the change shows under
  the answer with Undo and a link to the plan. A complaint leads to coaching around it, not
  to a blocked day. There is no result card: the answer is the result. The morning advice
  itself is still written by the morning run; what you agreed goes into the coach memory.
- **Settings → AI coach → Tasks, one place per task**: every task of the AI coach is one card
  in its group (below). Its summary line says whether it is on, when it runs, and whether it has a
  model of its own. Open, it says first what the task is for, then its switch,
  its model, when it runs (time and days, or the event that starts it; the morning advice
  also holds the limit and the wait for updates during the day), Test now, the last run and
  the days it was skipped. Settings →
  AI coach → Limits and provider keeps what is not one task: the switch, the monthly limit, the
  contact window, your name, the AI providers and this month's use; the cache report is under
  Settings → AI coach → Advanced. A shared view still shows the plain list of tasks.
- **Settings → AI coach, one page** (#463): a box "Set up my coach", then five closed
  rows with a one-line summary each: **Your AI coach** (profile with humour and strictness,
  explanation detail, advice language), **Tasks** (how many are on),
  **Limits and provider** (provider, keys, monthly limit, contact window), **Speech** and **Advanced**
  (the cache and the coach prompts). Say in a sentence how you want your AI coach ("short
  and friendly, in English, no month report") and it shows what would change, line by line
  (old to new); one tap
  applies it. Each changed line carries the mark "Filled in by your AI coach" and its own
  Undo, and the change is logged. The provider, keys, monthly limit, contact window and the
  injury check are never set from a sentence: they stay manual (the limit and the contact
  window with their own Save). Without a working AI coach every field is a plain control
  and the box is greyed with the reason and a link to Limits and provider. The free notes
  your AI coach reads stay on Coach → Memory. The old addresses of the Coach's Settings, Tasks
  and Coach prompts pages and of the former Coaching settings open the page on their row. API: `POST /coach/setup`
  (the proposal; one model call counted as a coach run), `POST /coach/setup/apply` (the lines
  you accepted, or their undo).
- **Models per group, or per task** (Settings → AI coach → Tasks, #421, #1058): the tasks are
  in five groups, each one row with its models: **Chat**, **Daily advice**, **Training plan**,
  **Reviews and races** and **Background**. A group has a main model and, where it helps, a
  helper model for heavier work; in the chat the main model also calls the helper in for hard
  weighing, and it finishes the same answer, also from another provider. You choose the
  provider (only the ones you set up; the others say "not connected"), the model and the
  thinking level that model takes, saved as you change them; "As advised per task" gives each
  task its own level. Any task can have a model of its own; the group's row counts them, and
  one tap makes the group the same again. **Back to the recommendation** resets one group, and
  **All tasks at once** resets everything or puts one model on every task; you first see what
  changes. A quiet line says what is recommended and, once and without blocking, when your
  choice is clearly below it. With nothing chosen the suggestion is shown, marked
  "(recommended)", with **Use this model**; nothing is saved until you choose. The update
  changes nothing that runs. A plan concept is open in one conversation at a time.
- **Fallback model** (Settings → AI coach → Tasks, #1062): one model, best of another provider,
  that takes over when the provider of a task gives an error, in the chat and for every report.
  The answer and the notices say that it happened and why (a used-up limit is told apart), with
  the models, the provider's code and whether the fallback is paid per use behind a tap; the run
  log names them too. A provider that is busy for a moment is asked once more first.
  Off until you choose one.
- **Who handles a task** (Settings → AI coach → Tasks, #643): every task an AI agent can do
  has a choice on its card: **AI coach in VibeSynergy** (the default), **Your own AI agent** or
  **Both**. It saves as you change it, with Undo. With your own agent the AI coach's run of
  that task is skipped (no cost, no model needed) and the task is only recorded as `coach.due`
  for your agent over MCP; a task your agent misses stays missed, so a switched-off agent
  never spends API money unnoticed. With Both either may do the task and the first to write
  with the idempotency key wins. The two agent choices are greyed with "Connect your own AI
  agent over MCP first, with permission to write messages to you" until an MCP connection
  with the `coach.write` permission exists or has existed (an approved app or a token). When the chat is handled by
  your own agent, the chat accepts your messages even with the AI coach off, records each
  one as a `coach.due` for task `chat` (ids only) and says "Your own AI agent answers here."
  instead of asking you to set up the AI coach; your agent answers with
  `vibesynergy_chat_reply`; the small forms of the chat functions (today's advice, change a session, activity, week, threshold, diary, race) are stored with the message and read by the agent with `vibesynergy_chat_function`. Extra conversations and the plan-in-the-chat form stay with the
  AI coach in VibeSynergy. The plan revision (task `replan`) has the same choice: with your
  own agent the AI coach queues no revision and the changes wait as `coach.due` for the
  agent's `vibesynergy_plan_replan_apply`; with Both the first replan for the key wins.
  **Update advice** on the dashboard is a run you start yourself and still uses the AI coach.
  The insight rewrite after you change a workout's text (or comment on the insight) is a `coach.due` for the insight
  task too (reason `text_changed`, once per text version, after a few quiet minutes); the insight timing does not delay it.
- **Model picker** (Settings → AI coach → Tasks, #295, #291): the model is a dropdown of the
  provider's own list, fetched with your key, newest first with the provider's display name,
  kept for 12 hours, with **Refresh model list** and the time of the last fetch, and fetched
  again after a sign-in or unlink; another provider refills it at once. When a fetch fails
  the last list stays and the page says so. A model that left the list stays chosen as its
  own option, marked "no longer in the list", and keeps working until you change it. Only a
  provider without any list (a local server without one, or before the first fetch) gets a
  text field, with one line saying why and the refresh next to it; when the list comes the
  dropdown returns with your value. On save a model that is not in a fetched list is
  refused. OpenRouter's list holds only models that can use tools. The **thinking level**
  ("Denkniveau": off, low, medium, high, extra high, maximum) shows only the levels the
  chosen model takes (from the provider's list where it says so) and is hidden for a model
  without one; a stored level the model does not take shows and runs as the nearest one it
  does. The cache report shows the model and thinking level per task. The app shows
  no amounts (#1068): on a signed-in account a run has no price of its own. The monthly limit
  is a safety stop for use on an API key, folded in under Limits and provider; a tick box there
  switches it off, and then nothing pauses or warns until you switch it on again.
- **Cache** (Settings → AI coach, #260): every AI coach run starts with the same text
  about you and the tools, kept ready for an hour (or five minutes; automatic by default,
  from how close your runs follow each other) and kept warm in your active hours only when a
  next run is expected and that costs less than writing it again (Anthropic). OpenAI,
  Google, xAI, OpenRouter (through the model's own provider) and a local server cache the
  same stable start on their own. A report per task and
  reasoning level shows the runs, input, cache written and read, the share from the cache and how
  often it was kept warm; AI apps read it with `vibesynergy_model_runs` (`ai_coach`).
- **Contact window** (Settings → AI coach, default 07:00–23:00): when any AI coach may reach
  you. Outside it your AI coach still makes its advice and you see it in the portal, but
  its notice, push and mail wait until the window opens (for a day's advice only the
  newest version); AI coaches over MCP read the window and keep to it too. Only today's
  advice to rest because you reported illness or serious pain comes at once.
- **One handbook for every AI coach**: the handbook an AI app reads over MCP is generated
  from the same task list, schedule, contract and approval steps the AI coach inside
  VibeSynergy runs on, and an installed app serves the full protocol text.
- **Continuous advice**: your AI coach gives the day's advice at 07:00 (time in Settings →
  AI coach) and makes a new version when new data comes in: sleep or HRV, your check-in, a
  note, pain or an injury (at once), a workout, a plan change for today or tomorrow, or your
  reply. It waits until the data has been quiet for a while (you set how long, 30 minutes by
  default), so several syncs give one update. With a model chosen for the Advice check (a
  light one is recommended), that model first reads the advice and the new data and answers
  whether it changes the advice; only then the advice runs again (a note, pain, your check-in
  and a reply always do). Updates stay within a daily maximum you set with the tick box "Limit updates to n per day" (default on, 2; unticked there is no daily limit); at the maximum the fixed rules give the advice. The evening
  review's advice is for tomorrow. There is one current advice per day: the start page says
  when it was written and why, the Coach page lists the earlier versions, and a push or mail
  comes only for a new day's advice or a real change (#147).
- **A smaller fixed context per AI run**: each task of your AI coach is shown only the tools
  it needs (the day's advice, the reviews, tests and thresholds, the plan revision and the
  knowledge base each have their own list), knowledge-base articles are read when the task
  needs them rather than loaded every time, and in the chat a long tool result is cut at
  8,000 characters (`[coach_runner] chat_tool_result_chars`), so each run costs less.
- **One view per advice** (#138, #147): every advice is named after the day it is for and
  says when and why a version came, in plain words: "Advies voor vandaag – za 21 nov",
  "Bijgewerkt 13:48, na je training" (or na je check-in, nacht binnen, schema gewijzigd,
  avondvooruitblik). The banner, the push, the mail, Meldingen, the start page, the Coach
  page, the report page ("Advies") and the AI apps show the same words, made from the stored
  advice when they are read, so an old notice never shows an old wording. The banner is one
  or two lines ("Advies voor vandaag bijgewerkt om 13:48, na je training: … · Bekijk"). Once
  the day's sessions are done and your AI coach's version says so, the label is "Gedaan
  voor vandaag" with the recovery colour in a small line; the card's edge keeps the
  current colour (#217). Without a colour (advice off, not loaded, none yet) the edge is
  neutral, never green, and a short line says why. A version that only reports (a session done) is quiet:
  no push, no mail; the notice points at it. From the evening run until midnight the start
  page shows tomorrow's advice in a small card under today's. Notice and push texts end on a
  whole sentence or word, with "…".
- **Workouts you can open** (#181): every workout an advice names, on the Coach page and
  the report page, opens to its steps from VibeSynergy's plan, and once done it links to the
  activity; one the plan does not have stays plain text. A plan change on the Coach page
  shows its session the same way, as do the workouts under Coming up on the start page; on
  the plan page a done workout links to its activity. The stored advice is never changed:
  the links are made when it is read.
- **A reply gets its own answer** (#606): when you reply to a report on the Coach page, your
  AI coach writes one short answer under your reply, in the same thread, and the page shows it
  when it is there. It is one call without tools on the model you choose for the task
  "Answer to your reply" (Settings → AI coach → Tasks → Chat; a light model is
  recommended; without a model, or with the task off, a reply is read by the next update of
  the advice only). The answer never changes your plan: your reply also makes a new version of
  the advice, which carries out an "akkoord" or a change, and the advice check never holds that
  back. A reply that has an answer can no longer be changed. Each answer counts toward the
  monthly limit.
- **One ongoing conversation per day** (#115): every run of your AI coach (07:00, an
  update, the evening, a check-in, pain) starts from the day so far: the earlier versions
  of the advice and your replies. A new version says what changed and why ("Changed
  because: your resting HR is normal again …"), or it is refused. Every notice, push and
  mail shows a stored report and opens exactly that report; an older version is marked
  *Replaced* (on the Coach page and on its report page, with a link to the current one) and
  is never sent. The start page, the Coach page, the notices, the mail and the AI apps over
  MCP show the same thread in the same order, also when an AI coach in an app wrote a
  version. A daily check reports any gap on the Coach page.
- **Your own words in every advice** (#170): your AI coach works as in one ongoing session
  that moves along with the days. Every advice (morning, evening, week, check-in, injury)
  reads what you wrote in the last 9 days (`[coach_runner] recent_words_days`): your
  check-in notes, complaints, diary notes and per workout its name, public and private text
  and its notes, newest day first. Today and yesterday go in word for word; when there is
  a lot, older days are shortened (complaints stay word for word), and no day is left out.
  The line under a public workout reads only the names and public texts of your other
  workouts.
- **One harness for every AI coach**: each task has a versioned prompt and rules, a fixed
  context that starts with the safety outcome (the rules' level and reasons, sleep check,
  measurement gaps, check-in, complaints, injuries), and an output contract. An entry that
  misses the contract (wrong day, far too long, a daily advice without level, colour and
  reasons, or milder than the rules without saying why) is refused, for the built-in AI coach
  and for AI apps over MCP alike. It checks validity, not approval: what you ask through
  your own agent is already approved, and approval steps are for an AI coach acting on its
  own (the primary and any advisory AI coach), which also can never soften illness or real
  pain. Every entry records the harness version it was written under, how it came in and
  the role that wrote it.
- **Weekly check of the AI coach** (#61): once a week, in code and without AI cost, VibeSynergy
  looks back at the AI coach's own tasks: reports that did not come or did not finish, a task
  that got at least twice as dear, proposals that wait for more than three days, rules that
  are not in use and predictions that drift. It sends nothing. Settings → AI coach → Advanced
  shows the last one, and `vibesynergy_harness_tasks` gives it to an AI app (`audit`).
- **Plan checks**: every plan change is checked for gaps around it (a name that doesn't
  match the length, a strength session without a full warm-up, a reference to a session that
  is gone, nearby sessions that mention the changed one). The start page and the AI coach see
  what the checks find for the next two weeks. A rule proposal can't overwrite an unrelated
  rule by mistake.
- **Retract a message** (#80): any message on the Coach page can be retracted from its menu,
  with a reason, and the retraction undone. It is append-only: a retraction (and its undo) is a
  new row in the coach decision log, nothing is changed or deleted. A retracted message leaves
  the feed, search, the alerts, the brief and context of your AI coach and does not count as
  a run of its task (a missed run stays visible); **Show retracted messages** lists it struck
  through with who, when and why. An AI app retracts only what it wrote itself, with
  `vibesynergy_coach_retract`.
- **AI coach profile** (#468): the AI coach has a profile, its character and coaching type (a
  calm mentor, a data coach, a club trainer or a cheerful buddy). The profiles are
  knowledge-base articles of the topic `coach-profile` in Dutch and English, shipped as seeds,
  so they change without a release. The athlete picks one and may edit its text; the edit is a
  private article that supplements the profile, and reset archives it. Humour and strictness
  are two choices next to it, "feedback style" is absorbed into the profile and "detail" stays.
  The AI coach reads the profile in every run after the fixed prompt, whose safety knowledge
  and wording rules always come first. API: `GET /coach/profiles`, `POST /coach/policy`,
  `PUT /coach/profile/custom`. Under Settings → AI coach → Your AI coach a card shows the chosen
  profile with Change (the profiles; choosing saves at once) and Customise (the text with an
  explicit Save, humour, strictness and Reset to ready-made).
- **Coach page**: Messages (the history: the coach's messages and the active profile; today's advice itself is on Today, Messages keeps its earlier versions and the continuity check when there are any) (the check also flags a stored advice that uses internal names such as a safety level code), Conversations, Memory (your notes and what to remember) and Log; the AI coach's settings, tasks and prompts are one page, Settings → AI coach. A plan
  revision, and a change you ask for yourself, apply at once with an undo (Plan → Build a plan, below the form).
  New thresholds, an AI coach's own change to planned sessions outside a revision, and
  knowledge-base changes without a basis wait for your approval; a newer knowledge-base proposal from the same AI coach replaces its waiting one. A
  routine instruction or COACH rule that names a model or provider gives a warning, and
  an article's earlier slug keeps working (`claude-coach-loop` is now `ai-coach-loop`).
  Knowledge base → Changes (and every AI coach, in the handbook) also gets a warning for a text with
  a retired name, a rule range that does not match the rules in use, a rule or article that
  is not in use (also a whole family of rules that is gone, or an archived article, #331),
  a tool that does not exist, a threshold written as a fixed number instead of read live,
  or one of your own personal words (`[knowledge] private_markers` in config.toml: names,
  places, races) in a product article.
  An **archived** article is out of use everywhere (#331): not in search, the AI coach's
  handbook, the coach booklet, the plan export, the knowledge-base care task or any coach
  context, and neither are its rules. It stays readable with its history in the archive
  behind "Show archived" in the Knowledge base, and you can bring it back. No article is the plan:
  the plan is VibeSynergy's own, and the booklet and the export print the rules of the
  training method you chose (only rules in use).
  **Product and private (#331).** The knowledge base that ships with VibeSynergy (prompts,
  working method, training methods, season and workout methods, reference tables and
  evidence) is in the repository (`docs/kb/seeds.toml`); a new install gets all of it, and
  `vibesynergy db upgrade` (so also `vibesynergy update` and the container start) brings new
  articles and newer versions of articles you have not edited; `vibesynergy kb sync` also
  handles the edited ones with a three-way merge that keeps your own edits and shows a
  conflict instead of overwriting (each change with an undo). When updating the articles or
  their search index fails, `db upgrade` says so in a warning that names the reasons; running
  it again repairs both. Your own
  additions go in a private article that names the product article it supplements; it never
  replaces a product article or rule, and the booklet and the export print its rules after
  the method's. `vibesynergy kb check-seeds` checks the product texts for your personal words.
  **Used for (#467).** Every shipped article says what it is used for (`used_for` in
  `docs/kb/seeds.toml`: which part of VibeSynergy reads it and what it decides there, or that
  it is reading material for the AI coach). An article page shows it in a collapsed "Used
  for" near the top; articles you or the AI coach add show nothing. A test fails when a
  shipped article has no such text, or when the code file it names no longer holds its slug.
  The field is not part of what the sync compares, so it never causes a conflict.
  **Long distance, ultra and fuelling (#286).** Three methods the AI coach applies when it
  plans and advises, each with the evidence behind it: `ultra-method` (trail and ultra
  running: reading the race, time on feet, back-to-backs, climbing and descending, the longest
  session per distance; evidence in `evidence-ultra-trail`), `time-crunched-method` (a long
  distance on a fixed weekly hours budget, with variants for a finish goal, a busy job and a
  short distance on few hours; evidence in `evidence-time-efficient-training`) and
  `fuelling-method` (carbohydrate per hour by duration and sport, a step-by-step gut training,
  sweat test and sodium, a race-day plan and what to do about stomach trouble; evidence in
  `evidence-ultra-fuelling`). They arrive with `vibesynergy kb sync`; the plan builder's own
  methods are unchanged.
  A fix of such a
  warning that needs no judgment (an old name, a rule range, a threshold on an instruction
  line now read live) goes through without your approval, from VibeSynergy's daily check or
  from your own agent or primary AI coach, never from an advisory AI coach; Knowledge base → Changes
  lists each fix with an undo; it is no notice. A change that still waits
  for you stands there too and shows only the changed lines, with the full text one click away.
  A coaching text also changes without your approval when you asked for it, or when your own
  agent or primary AI coach names what the change rests on: a source in the knowledge base,
  a pattern in your own data, or a setting you chose (never from an advisory AI coach). The
  coach feed gets an entry with the changed lines, the
  reason and its basis; Knowledge base → Changes lists the
  change with **Herstellen** (the previous version back) and **Commentaar geven** (a comment
  your AI coach reads at its next knowledge-base care run, and may answer or follow up). A
  plan revision on the coach feed has the same two buttons.
  An AI coach reads the text of many rules in one call (`vibesynergy_kb_rules`), lists the
  knowledge-base proposals and what became of them (`vibesynergy_kb_proposals`), and sees
  per version of a text the proposal it came from and who approved it.
  Memory's "What to remember" is a compact list: one line per note (its kind, then the
  text); tap a line to edit it in place, with where it came from and Remove. A fixed day
  goes in the text; there is no weekday picker.
- **Shipped knowledge is read-only; notes steer it** (#331): the knowledge-base articles that come
  with VibeSynergy change only with a new version. You, or your AI coach, add a **note** to any
  article (author and date; changed or removed later, logged with an undo) to say how it applies
  to you. The AI coach reads an article together with its notes; a note supplements a method or a
  safety rule and never overrides it. A short private supplement from before became a note; a long
  one stays your own article that links to the shipped one. The notes are available over MCP
  (`vibesynergy_kb_notes` and the add, edit and remove tools); the portal screens follow.
- **Parts of the app in your own AI app** (#1056): ask a connected AI app for your week, a
  day, an activity, a night or another part, and it stands under the answer as in VibeSynergy
  itself, to look at; a button opens the page. This needs an AI app that supports MCP Apps;
  another one gives the link.
- **Any AI app over MCP** (Claude, ChatGPT, local models): 170 tools to read your data,
  write diary notes and coach entries, propose plan changes. Per app you choose the scopes
  (`read`, `read.expert`, `diary.write`, `coach.write`, `plan.propose`, `plan.write`, `sync`,
  `publish`, `sql`, `media.read`, `media.write`, `media.delete`, `lab.read`, `lab.write`, `issues`, `issues.file`). OAuth approved by logging in with your portal account (or a passphrase, without an
  account), or personal access tokens that expire.
- **Linked services for an AI agent** (#625): an AI app can ask which of Garmin, intervals.icu
  and Strava are linked, whether one needs a new sign-in, what it may do with each through
  VibeSynergy, and which MCP server of its own a service has for the rest
  (`vibesynergy_linked_services`). VibeSynergy passes on no free API calls.
- **Events for AI coaches** ([EVENTS.md](EVENTS.md)): VibeSynergy notes when a new workout is
  in, when you make it public on Strava and when a coach run was missed. Your AI coach inside
  VibeSynergy writes the insight of a new workout as soon as it is complete (*Right away*,
  the default, after a few quiet minutes in which a second copy can merge). On the Insight card
  (Settings → AI coach → Tasks) you can choose *With the next coach run* or *At a fixed time*
  (a time you set; the evening report's time until you do) instead: the insights of the day
  are then written together in one run, which costs less, and the workout page says when yours
  comes. Either way a workout gets one first insight; AI apps read the same
  events over MCP (`vibesynergy_events`). VibeSynergy sends them nowhere: there are no outgoing coach
  links (#182); stored secrets of such links from an older version are deleted, their history stays.
- **Coach apps** (Settings → Sharing): the connected apps, their scopes and activity, revoke. The connector address to hand out is the short `<public address>/mcp`; apps linked on `<public address>/vibesynergy/mcp` keep working.
- **More than one AI coach, with roles** (Settings → Sharing → Coach apps): each app and
  token is your own agent (writes count as approved), the primary AI coach (exactly one;
  gives the daily advice; a plan change needs your approval) or an advisory AI coach (a
  second opinion and proposals only). VibeSynergy enforces it for every write, whatever
  the app or model. Plan changes an AI coach may not make by itself wait under Waiting for
  you with Approve and Reject; approving carries them out. The primary AI coach may still
  fill the horizon by itself: a new session in a free slot inside the plan horizon (Settings,
  9 days by default, #229), in a week that has its note. An advisory AI coach's advice
  shows as "Second opinion" with the day's advice on the start page and the Coach page,
  flagged where it differs from your AI coach in safety level or a session decision.
- **Plan changes you agreed to in the chat** (#319, Settings → Sharing → Coach apps, per app,
  off by default): "May apply plan changes I agreed to in the chat". When you say yes in the
  chat with that app to one change (a session changed, moved, skipped or put back, a week
  note, a lower weekly target), it is carried out at once, once, instead of waiting for you.
  The change log and the Coach page say which app did it, "agreed in chat" and your words;
  Waiting for you lists it with Undo. A change the safety rules hold back (a day the floor
  says rest or no hard training, a higher target, season planning beyond the plan horizon,
  a past day) still waits for you, and races, builder settings, thresholds and the knowledge
  base never apply from a chat. Every waiting proposal gives the app the link to it under
  Waiting for you, so it can tell you where to approve it.

## Publishing

- **Activity descriptions** on Strava and Garmin: a block with statistics (in
  your temperature unit), the weather and an optional quote, added beside your own text and
  never replacing it. Automatic after an activity (new workouts *public*), or per activity. A ride recorded twice on
  Garmin (Zwift's upload and the watch) takes its figures from one copy. A copy deleted on
  Garmin is marked removed (kept on the workout page, "Garmin-kopie verwijderd op Garmin") and
  the description goes to the copy that is left. When nothing can be published, the workout
  page still shows your AI coach's insight and says why. Nothing is written to intervals.icu: it
  would pass the text on to Strava and overwrite yours there (#160); intervals.icu reads
  your activities itself.
- **Frame of the block** (#325, #697): VibeSynergy's block on Strava and Garmin always has the
  same frame: an opening line `<*VibeSynergy*>`, the content, an empty line and one closing
  line `<* https://vibesynergy.nl - Your data, your health, your potential. *>` (link and
  slogan; the slogan is English whatever the language). It is on from installation and is not
  a setting: neither line can be switched off or edited. Nothing follows the closing line. A
  block published earlier with the previous frame (`[/*]` ... `*/]`, or the first
  `[VibeSynergy]` ... `[/VibeSynergy]`) is recognised, replaced in place by the new frame at
  its next publication and never duplicated; restoring your own text removes the whole
  block, lines included. The publication preview shows the text exactly as it will be
  published.
- **Workout texts** (#114): every workout has its own name, public text and private text in
  VibeSynergy, with every change kept (when, from VibeSynergy, Strava, Garmin or the AI
  coach) and older versions restorable. They start from your notes and your own Strava and
  Garmin text, without VibeSynergy's block and without doubles. The private text is never
  published or shared. Edited on the workout page (#114): the name, a **public part** (your
  AI coach's insight and the figures, read-only, then your own public text) and a **private
  part** (your AI coach's comments, read-only, then your own private text), each with its
  history and **Restore**; also through AI apps (MCP), and your AI coach reads them.
- **Publish tick** on the workout page (#114): ticking it publishes VibeSynergy's block (the
  AI coach's insight, the figures, the optional weather and quote) in the description on each
  place under **Publish to**, below the text that is already there; unticking removes the
  block everywhere again. The name and your texts are not sent by it. Settings → Publishing
  and sync → **New workouts**: *public* (published by themselves, the tick starts on) or *only
  me* (the default: nothing goes out until you tick it). Unticking a workout, or having an AI
  app remove its block, keeps it to you on every place until you publish it again. When Strava
  or Garmin is down during a publication, VibeSynergy tries again by itself, a limited number
  of times, with the insight of that moment; a description you changed meanwhile is left for
  you to review.
- **Publish workouts** (#175, Settings → **Publishing and sync**): your workouts are
  VibeSynergy's, and publishing one writes it out. **Publish to**: Strava, Garmin or both (both
  by default; Garmin without Strava works too). Each place keeps its own text above
  VibeSynergy's block; *Keep name, texts and gear the same everywhere* makes them the same.
  One status line per place says whether it is connected, whether VibeSynergy may write
  there, when it last synced and which workouts need a look, with a link to the first. An older
  "Copy the Strava text to Garmin too" setting carries over as the Garmin tick.
- **Automatic workout names** (#114, #188, Settings → Publishing and sync → *Give workouts a
  name automatically*, on by default): when the AI coach writes the insight of a new workout,
  it writes a short name too, in the language of the published text, from what was actually
  done: the sport, indoor (Zwift, virtual, trainer) or outdoor, the structure or main set, the
  intensity, distance or duration, and the place of an outdoor workout. The plan only says
  what the session was meant to be; its title is not copied (a planned MTB ride done on Zwift
  is named as a Zwift ride). Without an insight the workout keeps its name from Garmin or
  Strava; VibeSynergy does not make names by a rule. The name is a version in the name's
  history (*AI coach · Named automatically*) and goes out with the text sync like a name you
  type. The stored name is the one name every list, the calendar, the day view, the iCal feed,
  the MCP tools and the mails show. A new insight (*Write the insight again*, a changed text, a correction) may rename it.
  A name you change yourself (here, or on Strava or Garmin and pulled in by the sync), or a
  version you restore, locks it: the workout page shows *Locked*, and the AI coach never names
  that workout again. The name the workout came in with from Garmin or Strava does not lock
  it. Only workouts that start after the setting first took effect (or was switched on again)
  are named, also when the insight comes days later; switched off, names are left alone.
- **The insight follows your texts** (#114): the AI coach's insight reads the workout's name,
  public text and private text in VibeSynergy (the private text as context only). Publishing
  from VibeSynergy (the tick, or *new workouts: public*) has the first insight written when
  there is none. A change of the name or a text after the insight (in VibeSynergy, or taken
  in from Strava or Garmin), a note you add to the workout or your own RPE or feel for it,
  has it rewritten a few minutes after the last edit; **Correct
  the insight** on the workout page stores your comment privately and has it rewritten at
  once with it in mind. At most `[coach_runner] insight_rewrites_per_day` rewrites per
  workout per day (default 3; 0 switches them off). The page shows when the insight is being
  written and the earlier insights; a new insight reaches every published section on Strava
  and Garmin by itself.
  An insight that the monthly limit held back is written once there is room again, for the
  last three days.
- **Names and texts the same everywhere** (#114, Settings → Publishing and sync → *Keep
  name, texts and gear the same everywhere*, off by default): a published workout's name and
  public text are kept the same in VibeSynergy and on the places under *Publish to* (Strava,
  Garmin); this is the only thing that writes them to Garmin (#175); the description is
  your public text, then VibeSynergy's block. A change in VibeSynergy, on Strava or on Garmin
  is taken in (with its source and time in the history) and passed on within a few minutes;
  when two places changed, the latest change wins and the other version stays in the history
  as "overwritten, from …". The first sync adds the paragraphs one platform has to the
  text, so nothing is lost or doubled. VibeSynergy never writes over a change it has not
  read, never touches a hand-edited block (that workout waits for review) and never sends the
  private text. Strava visibility is not changed: Strava's API can only make an activity more
  private, so the workout page says when only you can see it on Strava. A multisport
  (#114) gets its text once on Garmin, on the multisport activity; every part on
  Strava gets the same public text under a short part line (*Deel 2/3: fietsen*) and the
  workout's name with the part (*Example sim – zwemmen*), in the publication language. A text
  changed on one part becomes the workout's text and reaches Garmin and the other parts; a
  name changed on one part stays on that part only. Each part keeps its own gear. Zwift's
  copies (on Strava, on Garmin and the watch's) are one workout: the texts go to one Strava
  and one Garmin copy, the Zwift title gives way to the AI coach's name, and when the Garmin
  copy changes the new one gets the agreed name without locking it.
- **Gear the same everywhere** (#114, on the same switch and the same check as the name and
  texts, so no extra setting and no extra Strava reads): a published workout's gear is kept the same in
  VibeSynergy, on Strava (its one gear slot: the bike or the shoes) and on Garmin (the
  items you matched; a Garmin item you did not match is never touched). A change on Strava
  or Garmin is taken in with its source in the history and passed to the other; when two
  places changed, the latest wins and the other stays in the history as "overwritten". Swim
  gear and other gear without a slot there stays in VibeSynergy and is not put in the public
  text. VibeSynergy never writes over a gear change it has not read; gear Strava refuses
  (for example a bike on a run) is not pushed again until you pick other gear; the workout
  page says so, and the texts keep syncing. The preview on the workout page (*Preview full
  description*) shows the name, the text and the gear that go along when you publish.
- **No connection** (#1177): the app stays open and is not reloaded while the server does not
  answer. A page that could not be opened says so, with *Try again*, and opens by itself when the
  server is back. A save is not sent while there is no connection, and says that nothing was
  saved; when the connection breaks during a save, it says that the save is not certain. It is
  never sent again by itself. A page opened without a connection shows the offline page, which
  opens the same address again once the server answers.
- **Share links** (Settings → Sharing): read-only views of chosen pages, optionally with diary
  writing. The Coach page of a link has the messages, the knowledge with its log and when
  the tasks run; the AI coach's memory, instructions and settings are on no link.
  A link opens on its own content: only the diary on Diary, only the calendar on a list of the
  coming year's races and events. *Build a plan* is on no link; for a shared plan its changes
  and downloads are under Races.
- **The address share links use** (#231, Settings → System → Addresses): the public address
  (`[server] public_url`, the default) or the own address (`canonical_url`), saved as
  `[server] share_links = "public" | "own"`. Both addresses, also editable there (https,
  no path, applied after a restart), serve every link without a login through the same
  share guard and tile limit, so existing links keep working after a switch. Before saving,
  an address that resolves only to a private or CGNAT range (or not at all) gets a warning;
  the choice stays the athlete's. Settings → Sharing shows the address new links start
  with. OAuth redirects, webhooks and the MCP endpoint stay on the public address. Install
  without Tailscale: [INSTALL.md](../INSTALL.md#own-server-without-tailscale).
- **Moving the public address** (#530): every public address (connector and OAuth endpoints,
  share links, calendar feed, Strava and Withings callbacks) follows `[server] public_url`.
  `vibesynergy check urls` lists them and warns on a mismatch (canonical address, share
  address, passkey domain). After the address changed, Settings → Sources shows once what to
  redo: add the AI connector again, update the callback address at Strava (and Withings).
  Checklist: [INSTALL.md](../INSTALL.md#moving-to-a-new-public-address).

## Alerts

- **In the portal, by mail and by browser push** (Settings → Alerts), per kind: injury
  warning flags, recovery and training warnings, a login that stopped working, a source that
  stopped syncing, a failed sync job, history runs and imports, coach messages, a new or
  changed daily advice from your AI coach (by default push and portal, no email), a coach
  token about to expire. A failed sync job leaves the portal header as soon as the same data
  syncs successfully again.
- **A tapped push notification opens the page it is about** (the Inbox when one message
  covers several pages). On iOS and iPadOS 18.4 or later the browser opens that page itself;
  elsewhere the portal's service worker does. The address is the portal's own address
  (Settings → System), so install the home-screen app from that one.
- **A workout that did not reach your Garmin** (#232, portal by default): one line at the top of
  every page, first in the row and without a close button, until the coming days are right on
  your Garmin. It opens the week view, with the reason per workout and **Try again**. A workout
  sent in the last two hours is on its way and no problem yet.
- **Another app overwriting your plan** (#110, portal, mail and push by default): when
  another app or device keeps changing VibeSynergy's copy of your plan in intervals.icu
  (sessions, races and events), Garmin (a delivered workout that keeps being removed) or your
  calendar, the alert says where, which sessions, since when and, where the mirror says so,
  which app wrote it. One change by hand is no alert: it takes the same session put back
  twice within 3 hours (or the same app behind two put-backs). After 3 put-backs VibeSynergy
  stops putting that mirror back and says so; under Waiting for you → Notices you confirm the
  other app is stopped, and your plan goes back. Your own changes keep going out meanwhile.
  The calendar is never put back, so its alert only names what changed. The numbers are
  settings: `[alerts] plan_conflict_repeats`, `plan_conflict_hours`,
  `plan_conflict_stop_after`. A Garmin put-back counts only when Garmin confirms the workout
  gone (#323); the update with #323 starts the Garmin count anew, so earlier false
  put-backs neither keep this alert going nor stop the delivery. A race or event copy in
  intervals.icu counts only when it changed after VibeSynergy's own last write (#427): a
  copy intervals.icu merely reads back its own way (an event's sport on a note) is left as
  it is and never raises this alert; the update with #427 drops such put-backs and lifts a
  stop they caused.

## Settings

- **Sources**, **Sync**, **Alerts**, **Sharing**, **Account**, **AI coach** (its settings and
  tasks) and **System** (Localisation, daily advice (AI, rules only or off), weather place,
  colour theme and light or dark, the exercise picture set (with more than one installed), the menu, schedules, best source per measurement, drop folder, about this version).
  Edits save directly; settings the service reads at start say so with a restart banner.
- **Localisation** (#436, Settings → System): one region choice (Netherlands, the default;
  United States; United Kingdom; Germany/Europe) sets how dates, times, numbers and units
  look everywhere: date order (dd-mm-yyyy, or mm/dd/yyyy in the United States), 24- or
  12-hour clock, the first day of the week in the month and its mini calendar (Sunday in
  the United States; the week view and all that is counted per week run Monday to Sunday, as
  the plan does), decimal comma or point, distance with pace and speed (km or miles),
  elevation (m or ft), temperature (°C or °F), wind (km/h, m/s, knots, Beaufort or mph),
  weight and height (kg and cm, or lb and in in the United States). Under **Custom choices**
  each part can be set on its own; picking a region sets them all again. Language and time
  zone sit under the same heading. Region and parts save at once and apply on every device;
  Body charts, race predictions, calendar summaries and gear totals follow these display
  choices too. Enter distances, elevation, weights and running pace in your chosen units.
  The AI coach's training summaries, race descriptions on intervals.icu and
  offline plan exports use your distance unit. Running threshold paces in the exports and
  coach booklet use the same unit. Gear warnings use your distance unit, and strength load
  explanations use your weight unit. Swim sets keep their pool distances. Fixed race names
  (such as 5 km) keep their event distance.
  Values stay stored in metric, ISO and UTC. An older `[user] units = "imperial"` counts as
  the United States, and a `[user] temperature` or `wind` that differs from the region is
  kept as a custom part. The AI coach's context names the parts, so it writes in them.

## Feedback

- **Report a bug** in the footer of every page and under Settings → System: opens GitHub's
  bug form with the version, page, error and browser filled in; you send it from your own
  account.
- **Drafting through an AI app** (the `issues` permission, off unless you add it): the app
  looks for an existing issue and prepares a new one or a comment, checked for personal data;
  you submit it from your own account. Filing by itself is a second permission
  (`issues.file`) that also needs a GitHub token on the server; off by default.
- **Bug report and feature request forms** with the information that's needed:
  [REPORTING.md](REPORTING.md). Security problems privately via GitHub.
