# Running VibeSynergy as a service

One athlete per installation, on a machine that is always on (a home server or a small VPS).

## 1. Install or update

```bash
uv tool install git+https://github.com/rvartanov/vibesynergy
vibesynergy init --email you@example.com   # first time: config, database and the login link
```

Updating: `vibesynergy update --check` says whether `main` on GitHub has something newer;
`vibesynergy update` then installs the newest commit of `main` (`uv tool install --force` at
that commit; `vibesynergy update --rev <commit|tag>` installs exactly that revision, also when
the uv receipt pins another one), backs up the database (`backups/before-update-*.sqlite`, the
newest three are kept), applies the migrations with the new code and restarts the user
service (without `--restart` or without a running user service it says to restart it:
`systemctl --user restart vibesynergy.service`), with a log in `reports/update-*.log` (the
newest 20 are kept).
If `db upgrade` fails (or the backup cannot be made), `update` reinstalls the previous build (with the dependency versions it ran with),
puts the pre-upgrade backup back when the migration changed the schema halfway (and nothing
else wrote meanwhile; otherwise it says what to restore by hand), leaves the service as it
was, prints `Rolled back to <short sha>` and exits non-zero. Migrations are also run in CI on
a database filled with synthetic rows (`tests/test_migrations_filled.py`).
When only the shipped knowledge base could not be brought up to date (for example because
SQLite has no writable temporary directory), the update goes on without a rollback, since the
database is fine: `db upgrade` keeps exit code 0 and prints `WARNING: Knowledge base not up to
date` with the reasons, and `update` puts that line in its log. Solve the cause and run
`vibesynergy db upgrade` again; it also repairs the search index.
Schema 0120 adds two columns to the gear maintenance table. Right after it, `db upgrade`
corrects the distance at each last service for sessions that were recorded twice, and prints old
and new per item. A distance that is not certain to be the gear's total of that moment stays as
it is, and is printed with the reason. `vibesynergy gear correct --dry-run` shows the same
without writing, also before the upgrade. The end says how many were left alone, per reason.
`vibesynergy gear correct --undo` puts the old distances back until you run `vibesynergy gear
correct` yourself; until then the kilometres since a service can be too low or negative, because
the totals count each session once. A downgrade of the schema puts them back too, and a later
upgrade corrects them again. A service stored since then stays. A service that the running
version stores during the upgrade is corrected when the new one starts.
It never commits, tags, pushes or releases anything; the maintainer does that with
the **Release** workflow in the GitHub Actions tab (on `main`) or `vibesynergy release`.
The release workflow publishes the tagged container image; deploying remains a separate
step. See [Versions and changelog](../CONTRIBUTING.md#versions-and-changelog). Settings → System → About this
version shows waiting updates (checked hourly) and has **Update now**, which needs no password when you are logged in
and runs the same update in its own systemd unit, so the restart doesn't cut it off. Run from a
git checkout instead: `git pull && uv sync && uv run vibesynergy db upgrade`, then restart.

`update` makes that backup itself. By hand, make an online backup while the service runs
(never copy the file while it is being written):

```bash
sqlite3 ~/.local/share/vibesynergy/db/vibesynergy.sqlite ".backup '/path/to/backup.sqlite'"
```

## 2. Configure `~/.config/vibesynergy/config.toml`

```toml
[user]
timezone = "Europe/Amsterdam"

[server]
public_url = "https://server.your-tailnet.ts.net"     # the Funnel address, no path
# port = 8448                                         # local port of the service (API, webhooks, MCP)
# If VibeSynergy runs behind more than one proxy, add each proxy's address range, so the login
# log, the attempt limits and the security mails show the visitor (default: the local machine):
# trusted_proxies = ["127.0.0.1/32", "::1/128", "192.0.2.0/24"]

[sources.garmin]
enabled = true

[sources.withings]
enabled = true

[sources.strava]
enabled = true

[schedule]            # minutes between automatic syncs (0 = off); also on Settings → Sources
garmin = 15
withings = 60
strava = 60
"garmin.scheduled_workouts" = 15   # one dataset more often: the training calendar
dropfolder = 5        # the drop folder check
alerts = 15           # the alert check
```

## 3. Run the service

```bash
mkdir -p ~/.config/systemd/user && cp deploy/vibesynergy.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now vibesynergy
loginctl enable-linger "$USER"
curl -s http://127.0.0.1:8448/vibesynergy/health
```

The service listens on 127.0.0.1 only, on `[server] port` (8448 unless you set it). It runs the webhook receivers, the job worker
and the scheduler.

**Update now** (Settings → System → About this version) updates a `uv tool` install: it
starts a transient user unit, `vibesynergy-update` (`systemd-run --user`), that runs
`vibesynergy update --yes --restart`. That installs the newest commit of `main` (`uv tool install
--force`), backs up the database, applies the migrations and restarts the service; because it
runs outside the service it survives that restart. Only when the portal login is off does it
ask for your account's password (or the coach passphrase, without an account); it is
audited (`portal.update.start`), and is refused while an update, a job or an AI coach turn
runs or when there is nothing new. `vibesynergy update` itself waits up to 15 minutes for a
running AI coach turn (`--no-wait`: refuse at once; `--force`: restart under it). When the
service stops while a turn runs, the turn ends at its next safe point (after its current
model response and tool round, at most about 70 seconds) and stores what it made, inside
systemd's stop timeout of 90 seconds (`TimeoutStopSec` in `vibesynergy.service`). A
container gets 10 seconds from `docker stop` by default; give it `--time 90`
(`stop_grace_period: 90s` in Compose) for the same. A container or a git checkout cannot update itself this way; the page says
what to do instead (pull the new image; `git pull`, `uv sync`, `vibesynergy db upgrade` and a
restart).

**Rolling back across migration 0109** (photo and video visibility): the downgrade drops
`media_item.visibility`, so afterwards a share link shows every item again, also those that
were private. Before downgrading, revoke the share links on the activities page.

Legacy: a server run from a checkout that has its own
`vibesynergy-autodeploy.service` user unit (not shipped here) gets the button too, and it
starts that unit.

`vibesynergy jobs release <id>` queues a job again that is still `running` for a worker that is
gone, for example after the database moved to a new machine (it shows the job and asks first;
`--yes` skips, `--force` also releases one whose worker is alive here). The attempt is not used.

Finished jobs stay in the queue. `uv run vibesynergy jobs prune` counts the done and cancelled
jobs older than 30 days (`--days`, `--dead` to include failed ones); `--apply` removes
them. It always keeps the newest finished job of each kind (sync status reads it) and the
history import jobs.

## 4. Expose only `/vibesynergy` through the Funnel

Expose only the `/vibesynergy` path, so nothing else on the machine is reachable. If the
Funnel already serves something on port 443, this adds a path next to it:

```bash
sudo tailscale funnel --bg --set-path /vibesynergy http://127.0.0.1:8448
tailscale funnel status      # /vibesynergy must be listed
curl -s https://server.your-tailnet.ts.net/vibesynergy/health
```

The service answers with or without the `/vibesynergy` prefix, so it does not matter whether
Tailscale strips it.

## 5. Log in and subscribe to instant updates

The developer apps must point at this machine:
- Withings app, callback URL: `https://server.your-tailnet.ts.net/vibesynergy/withings/callback`
- Strava app, Authorization Callback Domain: `server.your-tailnet.ts.net`


Connect Garmin and Strava in the portal under **Settings → Sources** (Strava needs the
callback domain above first). Withings is connected from the command line:

```bash
uv run vibesynergy auth withings
uv run vibesynergy webhooks subscribe withings    # needs step 4 working
uv run vibesynergy webhooks subscribe strava
```

## 6. Connect Claude (or another MCP client)

Open the portal and go to **Settings → Sharing → Coach apps**. Copy the coach address, which
is `https://your-public-address/mcp` when the public address is set.

Add that address as a custom connector in Claude (Settings, Connectors) and click Connect.
A VibeSynergy page opens that names the app. Log in there with your portal account: the same
password, link by mail and second step as the portal, and the same limits on failed
attempts. A browser that is already logged in to the portal on that address only confirms.
Then choose what the app may do and click Allow. Each app is approved once and keeps access
through its own tokens. Personal tokens (name, permissions, 30/90/365 days) are created on
the same page, confirmed with your password, and shown once.

Without a portal account (an install that skipped `vibesynergy init --email …`), set a
passphrase on that page (at least 12 characters) or with `vibesynergy mcp set-passphrase`,
and type it on the approval page instead. Once the account exists the page no longer offers
the passphrase. Apps approved before keep their access either way.

- Settings → Sharing → Coach apps → Activity lists what each app did. Revoke there, or with
  `uv run vibesynergy mcp revoke <client id>`.
- Wrong passwords and codes on the approval page count for the portal login too (and the
  other way round). Without an account: after 5 wrong passphrases in 15 minutes for one
  app, that app's approvals are blocked for the rest of those 15 minutes; other apps are
  not, and above 50 across all apps every approval waits. Every approval and failure is
  in the audit log.

**Secret MCP links** do not exist: `/vibesynergy/<secret>/mcp` answers 404 and a leftover
`[server] mcp_secret_url` line is ignored (one warning in the log; delete the line when
convenient). `secrets/mcp/access.json` and `secrets/mcp-clients/` are not read.

For local clients on the server itself, use stdio: `uv run vibesynergy mcp`. That session is the
athlete, not a coach app.

## 7. Web portal (tailnet only)

`vibesynergy serve` also runs the portal on 127.0.0.1:8447. Publish that port on the tailnet
only; this adds port 8447 and leaves the Funnel on 443 (Garmin connector and `/vibesynergy`)
as it is:

```bash
sudo tailscale serve --bg --https=8447 http://127.0.0.1:8447
tailscale serve status       # 8447 listed as tailnet only
tailscale funnel status      # unchanged: 443 still has the connector and /vibesynergy
```

Open https://server.your-tailnet.ts.net:8447 from any device on the tailnet. Settings, all
optional:

```toml
[portal]
port = 8447          # local port (must differ from `[server] port`)
enabled = true
hosts = []           # extra host names to accept besides localhost and the tailnet name;
                     # the first one is the own address (see "Own address and aliases")
tiles = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"   # map background (tile server)
tile_cache = true    # serve map tiles from the server's own cache (see below)
tile_max_age_days = 30
```

**Map tiles are cached on the server.** The browser gets map tiles from the portal
(`/tiles/{z}/{x}/{y}.png`), never from OpenStreetMap directly. The portal fetches a tile
once, keeps it under `~/.local/share/vibesynergy/tiles/osm/{z}/{x}/{y}.png`, refreshes it after
`tile_max_age_days`, and keeps serving the old copy when OpenStreetMap cannot be reached, so
every map viewed once also works offline. `uv run vibesynergy tiles status` shows the folder and
its size.

To have new activities' maps offline before you open them, cache their routes ahead:

```bash
uv run vibesynergy tiles prefetch --period last_7d     # the route tiles of last week's activities
```

It fetches only the tiles an activity page opens with plus those along the route (tens per
activity), one at a time with a pause, and at most `--limit` (2000) per run. OpenStreetMap's
tile policy forbids bulk downloading, so keep periods short; a daily run for `last_7d` (for
example from a systemd timer) is fine, a whole history is not.

Other tools can use the cache: as an XYZ tile layer from any tailnet device
(`https://server.your-tailnet.ts.net:8447/tiles/{z}/{x}/{y}.png`, e.g. QGIS → XYZ Tiles), or
directly from the folder on the server (`file:///home/<you>/.local/share/vibesynergy/tiles/osm/{z}/{x}/{y}.png`).
Show "© OpenStreetMap contributors" wherever the tiles are displayed.

## Moving to a new public address

Every public address of the install derives from `[server] public_url`: the AI connector and
its OAuth endpoints, share links, the calendar feed, the Strava and Withings callbacks and
webhooks. The paths stay `/vibesynergy/...`; only the host changes.

1. Make the new name serve `/vibesynergy/*` the way the old one did (section 4 above). Let the old name answer with a permanent redirect
   that keeps the method (308), so share links and calendar feeds keep working.
2. Set `[server] public_url` to the new address (Settings → System → Addresses, or the config
   file) and restart the service. If `canonical_url`, `[portal] hosts` or `passkey_rp_id`
   name the old host, change them too.
3. Run `vibesynergy check urls`. It prints every address the install publishes and warns when
   they disagree with `public_url`. With `--remote` it also asks Strava and Withings (read
   only) where they send notifications and warns about each one that still calls another host;
   run it again after step 5 to confirm none is left. It exits with 1 on any warning.
4. Register the AI connector again with the new connector address (`vibesynergy mcp --url`):
   an OAuth client cannot follow a redirect to another issuer.
5. Strava: set the Authorization Callback Domain of your Strava app to the new host, then run
   `vibesynergy webhooks subscribe strava`. Withings: update the callback URL of your Withings
   app, then `vibesynergy webhooks subscribe withings`.
6. Passkeys belong to a host name; add a passkey on the new host (a passkey made on a parent
   domain named in `[portal] passkey_rp_id` keeps working).
7. Share links and the calendar feed keep their path and secret, so only the host changes:
   links already handed out work through the redirect of step 1; give the new calendar feed
   address (Settings → Publishing and sync) to the calendar apps that subscribe and drop
   the old subscription once it works.
8. Nothing to re-register for Garmin and intervals.icu: VibeSynergy calls them, they never
   call it, and the plan copy on intervals.icu does not contain the address. The mail login
   links and portal links follow `canonical_url` (or `public_url`) from the restart on.
9. DNS and proxy: the new name resolves to the proxy, its certificate is valid, and it routes
   `/vibesynergy*` to the API port. `check urls` warns when the name does not resolve
   (`--no-dns` skips that).
10. Verify from outside the network: the portal login page answers 200; `<public_url>/mcp`
    answers 401 with a challenge naming the new host; `<public_url>/vibesynergy/.well-known/oauth-authorization-server`
    has the issuer and every endpoint on the new host; the old name answers 308 to the new one.
    Settings → Sources shows a notice once after the address changed; dismiss it when done.

## Own address and aliases

VibeSynergy has one own (canonical) address. Every link it shows or sends uses it: login and
reset mails, alert mails, notices, push, the coach report links, Settings → System and the
MCP `meta.portal_url`. Every other name the portal answers on is an alias: it keeps working,
but links never use it. The address is, in this order:

1. `[server] canonical_url`, when set;
2. else the first domain in `[portal] hosts` (https, behind your reverse proxy);
3. else the tailnet name on the portal port (`https://server.your-tailnet.ts.net:8447`).

```toml
[server]
public_url = "https://server.your-tailnet.ts.net"   # the public gateway (Funnel), see below
canonical_url = "https://app.example.org"            # optional; default: rule 2 or 3 above
aliases = ["other.example.org"]                      # optional: more names to accept
redirect_aliases = false                             # true: portal pages on an alias go on
                                                     # to canonical_url (308)
```

The aliases are an explicit list: localhost, the tailnet name from `public_url`, every
`[portal] hosts` name and `[server] aliases`. They are accepted as host and as origin for
writes (CSRF) and as return address after a source login (OAuth). A request with any other
Host is refused (421) before anything is built from it; links never read the request's Host
or `X-Forwarded-Host`. Session cookies are per name: after a login link from an alias you are
logged in on the own address.

`public_url` stays the address that services on the internet call: coach apps (MCP and its
OAuth), Strava and Withings logins and webhooks, and share links. Your own domain takes that
over only when it is reachable from the internet with `/vibesynergy` sent to the service port
(`[server] port`, 8448 by default); then set `public_url` to it, add the old name to `aliases`, and register the
new callback addresses with Strava and Withings. The Google calendar login keeps using the
tailnet name, because that address is registered at Google.

## Logging in

The portal has one account, made by `vibesynergy init --email …`. Every page asks for it:
a password, or a link by mail (needs `[mail]`), plus an optional second step (a code by
mail, or an authenticator app with ten backup codes). Forgot the password: "Forgot your
password?" on the login page mails a reset link; without mail, run `vibesynergy login-link`
on the server. Links work once and expire (15 minutes; the first one 24 hours). After five
wrong attempts for the address every further try is delayed (2 seconds, doubling up to a
minute); after twenty from one address, logging in from it pauses for 15 minutes.
Settings → Account changes the password and the second step (both ask for the password
again), adds and removes passkeys, and shows the devices you are logged in on. A passkey
belongs to the host name it was added on; see "Passkeys and the address" in INSTALL.md
(`[portal] passkey_rp_id` shares one passkey across the names under one domain).

Behind a reverse proxy, serve it over https only and pass `X-Forwarded-For` and
`X-Forwarded-Proto` (Caddy does both): sessions then use a Secure cookie and HSTS. Add the
public name to `[portal] hosts`. `[portal] auth = false` turns the login off; only do that on
a machine nobody else can reach.

## Bug reports

**Report a bug** in the footer of every page (and under Settings → System) opens GitHub's
bug report form for
`rvartanov/vibesynergy` (or `[bugs] repo = "owner/name"`, a fork) in a new tab, with the
version, the page, the error it showed and the browser filled in. The reporter adds what
happened and sends it from their own GitHub account; the server sends nothing and keeps no
GitHub token. What a report or a feature request needs: [docs/REPORTING.md](../docs/REPORTING.md).

## Deploying from GitHub Actions (optional)

A manual workflow in GitHub Actions (`deploy.yml`, run from the Actions tab or with
`gh workflow run deploy.yml -f sha=<full sha>`) deploys a chosen commit of `main` to the
production server. It runs only by hand, and only when the commit is on `main` and the CI
workflow is green on it; without a sha it takes the current head of `main`. The job runs in the
GitHub environment `production`, joins the private network as a short-lived CI node and asks
the server to install exactly that commit, which makes a backup first. The connection
details are repository secrets, never files in the repository. The Actions log is public, so the
workflow prints only fixed status lines (start, backup, done with the login status, or a generic
failure with the exit code, plus `rolled back to <short sha>` when the update undid itself); the server's own output stays in the server's log. The route from the
home machine (`vibesynergy update`) stays as the fallback.

## 8. History

Connect your sources (above), then fill in their past on **Settings → Sources → History**. Per source
there are two routes, with an estimate and a recommendation:

- **From the account export** (recommended when there's a lot of history): request it once,
  then importing takes minutes and hits no API limits. Upload the zip on the History card (an
  interrupted upload continues where it stopped), or put it in the drop folder
  (`~/.local/share/vibesynergy/inbox`): it's recognised, imported in the background, then moved to
  `imported/`.
  - Garmin: garmin.com → Account → Data Management → Export Your Data (a zip by email).
  - Strava: Settings → My Account → Download or delete your account → Request your archive.
- **Over the API** (Garmin: fine for a year or two; Withings, which has no export; Strava is
  not available this way, use its archive): the service fetches month by month in the
  background, after the regular syncs. A restart continues where it stopped, a rate limit
  waits until it resets, months where some datasets failed are fetched once more at the end, and after 6 failed tries
  in a row the run stops as stuck and sends an alert. Pause, resume or cancel on the card.
  After `vibesynergy auth withings` the command line offers to start it too.

Both can be combined: the export for the bulk, the regular syncs for everything after it.
Importing twice, or an export after an API fill, is harmless: the same files and activities
are recognised.

The same from the command line:

```bash
uv run vibesynergy backfill garmin --start 2020-01-01 --background   # the service fills it
uv run vibesynergy backfill garmin --start 2020-01-01                # or here, in the terminal
uv run vibesynergy import garmin-export ~/Downloads/<export>.zip
uv run vibesynergy import strava-export ~/Downloads/export_<id>.zip
```

`vibesynergy status` lists the runs too. Logs: `journalctl --user -u vibesynergy -f`.

## Manual checks

Run these by hand before relying on them; a repository test cannot settle them.

- [ ] **Garmin sync shapes:** after a real sync, check the archived replies for HRV,
  training readiness and the activity list against what the Garmin mappers read.
- [ ] **Garmin account export:** with a real export, check the units in the activity
  summaries, whether FIT file names carry the activity id, and which other files in it are
  worth mapping.
- [ ] **Host-root `/register`:** if the Funnel (or a proxy) on this server still forwards
  the host-root `/register` to another service and nothing uses it, remove that route.
  VibeSynergy does not point at it ([docs/MCP.md](../docs/MCP.md)).

## 9. Alerts by email (optional)

Calendar (iCal / CalDAV, any provider incl. iCloud and Google): in the portal, **Settings → Sources → iCal /
CalDAV calendar**: sign in, choose calendars, save. Nothing is entered in the shell; see
[docs/SOURCES.md](../docs/SOURCES.md#ical--caldav-calendars-caldav-opt-in-read-only). Deploying this
adds the `cryptography` dependency (`uv sync`); credentials are stored encrypted with a key in
`<config dir>/keys/`, or from a systemd credential. Built-in database backups contain only the database.
Include `secrets/` in file backups and store every key copy separately. The user-unit setup and
migration check are in [Secrets key and backups](../INSTALL.md#secrets-key-and-backups).

Alerts: in the portal, **Settings → Alerts**. Enter the address to alert, open **Mail
settings** (any provider: SMTP server, port, STARTTLS/SSL, username, an app-specific
password; optionally IMAP to keep a copy in Sent), press **Send test alert**, and restart
the service when the notice asks. There is no WhatsApp channel: an `[alerts] whatsapp_phone`
in the config is ignored with a warning.

Another app overwriting the plan (#110): three optional numbers under `[alerts]` say when a
put-back in intervals.icu, Garmin or the calendar is a fight and when VibeSynergy stops.
`plan_conflict_repeats` (default 2, at least 2): the same session put back this often, or
the same known app behind this many put-backs, is a fight. `plan_conflict_hours` (default
3): put-backs further apart start a new count. `plan_conflict_stop_after` (default 3, never
below the repeats): after this many put-backs in a fight that mirror is no longer put back
until you confirm under Waiting for you → Notices.

Push notifications: **Settings → Alerts → Push notifications → Turn on for this
device** (on an iPhone from the home-screen app, iOS 16.4+). Alerts then also arrive as a
notification; per kind of alert the Push column chooses which. VibeSynergy sends them itself
(Web Push, RFC 8291/8292): the message is encrypted for that one browser, so Apple's or
Google's push service only carries ciphertext. VibeSynergy's signing key is made on first use
and kept in the credential store (`secrets/push`). No extra package or account is needed;
devices that are gone are removed automatically.

## Coach

Advice comes from the AI coach inside VibeSynergy (off until you switch it on in Settings →
AI coach, with your own API key; see [docs/COACH_RUNNER.md](../docs/COACH_RUNNER.md)), or from
an AI app connected under Settings → Sharing → Coach apps. `serve` starts the sync, webhook,
archive and coach lanes. An old `[ai]` block in config is ignored; the service still starts.
