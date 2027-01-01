# Installing VibeSynergy

VibeSynergy runs on your own computer or server. Pick one way:

| Your computer | Easiest way |
|---|---|
| Windows | [Container](#a-container-windows-macos-linux) (Docker Desktop) |
| macOS | [Container](#a-container-windows-macos-linux), or [uv](#b-uv-macos-and-linux) |
| Linux, home server, VPS | [uv](#b-uv-macos-and-linux), or the container |

Installing with an AI assistant (Claude Code, Codex, Cursor, …)? Point it at
[For AI assistants](#for-ai-assistants) below.

Status: beta (`0.1.0-beta.0.…`). Expect changes between versions; the current version and what changed are in [CHANGELOG.md](CHANGELOG.md).

## A. Container (Windows, macOS, Linux)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows, macOS),
or Docker / Podman (Linux). The image is `ghcr.io/rvartanov/vibesynergy` for amd64 and arm64
(Apple silicon included).

1. Make a folder, save [compose.yaml](compose.yaml) in it, and put your email address in it at
   `VIBESYNERGY_EMAIL`.
2. Start it:

   ```bash
   docker compose up -d
   ```

3. Get your one-time login link (valid 24 hours):

   ```bash
   docker compose logs vibesynergy
   ```

   It looks like `http://127.0.0.1:8447/login#link=…`. Open it in your browser on the same
   computer, choose a password, and optionally a second step (an authenticator app, a code
   by mail, or both).

Without compose:

```bash
docker run -d --name vibesynergy --restart unless-stopped -e VIBESYNERGY_EMAIL=you@example.com -p 127.0.0.1:8447:8447 -v vibesynergy-data:/data ghcr.io/rvartanov/vibesynergy:latest
```

Everything (settings, encrypted tokens, the database, files) lives in the `vibesynergy-data`
volume. Other commands run inside the container:

```bash
docker exec -it vibesynergy vibesynergy status
docker exec -it vibesynergy vibesynergy login-link   # a new login link
docker exec -it vibesynergy vibesynergy password-reset   # a link to choose a new password
docker exec -it vibesynergy vibesynergy db backup    # a copy of the database in /data/share/backups
```

**Updating**: `docker compose pull && docker compose up -d`. A new image backs up the
database before it applies its changes.

## B. uv (macOS and Linux)

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/getting-started/installation/).
On Windows, use the container, or this route inside WSL.

```bash
uv tool install git+https://github.com/rvartanov/vibesynergy
vibesynergy init --email you@example.com
vibesynergy serve
```

`init` prints your one-time login link; open it while `serve` runs. The portal is at
http://127.0.0.1:8447.

- Settings: `~/.config/vibesynergy/config.toml`. Data: `~/.local/share/vibesynergy`.
- Keep it running in the background (Linux, systemd): [deploy/README.md](deploy/README.md).
- **Dependency versions**: the container and every `vibesynergy update` run the dependency versions the
  release was tested with (`uv.lock`). The first `uv tool install` resolves them freely, so run
  `vibesynergy update` once after it to pin them.
- **Updating**: `vibesynergy update` (install the newest `main`, backup, database changes, restart;
  `vibesynergy update --rev <commit|tag>` installs that revision; it never pushes or releases), or
  **Update now** in Settings → System → About this version. While your AI coach is writing
  an answer or a report, `update` waits for it (up to 15 minutes; `--no-wait` stops at
  once, `--force` updates anyway) and **Update now** asks you to try again later. A job still
  marked running by a worker on another machine (the database moved) blocks `update` until you
  run `vibesynergy jobs release <id>`. When the database change fails halfway, the update puts the
  pre-update backup back only if no table of the backup has changed since (an altered table is
  compared on the columns the backup has) and it can hold the database's write lock until the
  restore is done; otherwise it leaves the database as it is and says so, and the backup stays
  in `backups/` to restore by hand once nothing writes.
  An update goes through four states: **installed** (new code), **migrated** (database at the
  new revision), **started** (the service was restarted and runs) and **verified** (the service
  itself reports the new commit and revision, and a start after the restart; it is asked up to
  12 times, 5 seconds apart). Only all four is success. If one is missing, for example the
  restart is refused, the service does not answer, an old instance still runs, `--no-restart` was
  used or there is no user service, the update ends as **partial** with exit status 1 and says
  what is missing; the new version stays installed, so restart the service by hand and check
  `/version` (it shows the commit and the database revision). The record is in `deploy.json`
  and `reports/update-*.log`.
  Every update also leaves release evidence: `deploy.json` names the version, commit and a
  fingerprint of the installed dependency set (`release`) next to what ran before
  (`previous`), and `reports/releases.jsonl` keeps one line per update (it is never
  overwritten). `vibesynergy version --details` (or `--json`) shows the same for the running
  install, and `/version` carries the dependency fingerprint as `packages_digest`; equal
  fingerprints mean equal dependency versions. Before an update replaces the install, the
  exact dependency set that ran is kept in `previous-package/` of the data folder (one
  generation); a rollback after a failed update installs the previous commit with those
  versions instead of resolving them again, and falls back to the plain commit if that fails.

## C. From source (developers)

```bash
git clone https://github.com/rvartanov/vibesynergy
cd vibesynergy
uv sync
uv run vibesynergy init --email you@example.com
uv run vibesynergy serve
```

See [CONTRIBUTING.md](CONTRIBUTING.md).

## After installing

- **Look around first** with synthetic data, no account needed: `vibesynergy init --demo` then
  `vibesynergy sync demo` (container: `VIBESYNERGY_DEMO: "1"` in `compose.yaml` before the
  first start).
- **Your own data**: Settings → Sources: Garmin, Withings, Strava, intervals.icu, calendars, or
  an account export. See [docs/SOURCES.md](docs/SOURCES.md).
- **An AI app**: Settings → Sharing → Coach apps. See [docs/MCP.md](docs/MCP.md).

## Reaching it from other devices

The portal only answers on the computer it runs on, on purpose. To use it from your phone,
put it behind HTTPS: a reverse proxy such as Caddy, or Tailscale. Then add that name to
`[portal] hosts` in the config. The first name there is VibeSynergy's own address: every link
in mail, notices and push uses it, also when you open the portal on another name (an alias).
Never publish port 8447 without HTTPS. The login needs a
secure connection (or the computer itself), so it won't work over plain `http://` from
another device. See [deploy/README.md](deploy/README.md).

### Passkeys and the address

Passkey sign-in and registration are supported only in a top-level browser window on the
portal's own address; embedded (iframe) or cross-origin use is refused. Platform
authenticators (Face ID, fingerprint, a device PIN) and roaming ones (a security key) work
when they verify the user; the browser tests use a synthetic virtual authenticator.

A passkey (Settings → Account) belongs to the address you added it on: the host name in the
browser's address bar. VibeSynergy takes that name only when it is one of the names in the
config (localhost, the own address, the tailnet name, `[portal] hosts`, `[server] aliases`),
never from an unchecked request, and checks the exact address again when the passkey is used.
Passkeys need `https://`, or `http://localhost` on the computer itself; on plain `http://` on
another name the browser does not offer them, and the login page says so.

- Reach the portal on more than one name? A passkey added on one name works only there. Add
  one per name you use, or use one name for logging in.
- All names under one domain (`vs.example.org`, `app.example.org`)? Set
  `[portal] passkey_rp_id = "example.org"` before adding passkeys: then one passkey works on
  every name under it. It must be a domain you own, not a shared suffix such as `ts.net`.
- Change the address (or `passkey_rp_id`) later? Passkeys made for the old name stop working
  on the new one. Log in with your password and second step, remove the old passkeys and add
  new ones. Nothing else changes.

Adding or removing a passkey sends a mail to the account's address (when mail is set up), like
a new login does.

### Your own sign-in service

Do you run a sign-in service that speaks OpenID Connect? VibeSynergy can offer it as an extra way
to log in, next to the password, the login link and passkeys. It is off until you set it.

1. `vibesynergy sign-in-service status` shows the return address and the sign-out address.
   Register VibeSynergy at your service with exactly those; it gives you a client ID and a secret.
2. `vibesynergy sign-in-service set --issuer https://login.example.org --client-id … --name "Example"`
   asks for the secret and keeps it encrypted. `--secret-file` reads it from a file. Does your
   service say in `acr` that somebody used a passkey or a second step? Name that value with
   `--strong` (repeat it for more), and VibeSynergy does not ask its own second step after it.
3. Log in the way you always do, and connect your account in Settings → Account.

The service needs the code flow with PKCE (`S256`), an `auth_time` in its ID tokens, and all its
addresses on its own `https://` name. It works on the portal's canonical address only: after a
change of address, register the new ones. [All it must do](docs/design/own-sign-in-service.md#what-the-service-must-do).
`vibesynergy sign-in-service off` stops it.

Is the secrets key a systemd credential, then `set` needs it too: see
[Running the CLI by hand](#secrets-key-and-backups).

## Own server without Tailscale

On a VPS or your own server with a domain, one name can do everything: logins, webhooks,
coach apps, the portal and share links (#231).

1. Point the domain (here `app.example.org`) at the server.
2. Put a reverse proxy in front that sends `/vibesynergy/` to the service port (default
   8448) and everything else to the portal port (default 8447). With Caddy:

   ```
   app.example.org {
       handle /vibesynergy/* {
           reverse_proxy 127.0.0.1:8448
       }
       handle {
           reverse_proxy 127.0.0.1:8447
       }
   }
   ```

3. Settings → System → Addresses: set the public address and the own address both to
   `https://app.example.org`, and "Share links use" to the own address. Or in the config:

   ```toml
   [server]
   public_url = "https://app.example.org"
   canonical_url = "https://app.example.org"
   share_links = "own"
   ```

4. Restart VibeSynergy.

If VibeSynergy runs behind more than one proxy (for example a reverse proxy on the same
machine and another proxy in front of it, reached over a private network), add each proxy's
address range, so the login log, the failed-attempt limits and the security mails show the
visitor and not a proxy:

```toml
[server]
trusted_proxies = ["127.0.0.1/32", "::1/128", "192.0.2.0/24"]   # the local proxy + your upstream proxy
```

The default is the local machine only (`127.0.0.1/32` and `::1/128`). The visitor is the
right-most `X-Forwarded-For` address that is not a trusted proxy; a request that does not
come from a trusted proxy is never believed about its own address. Every proxy must add the
address it saw to `X-Forwarded-For` (or send `X-Real-IP` when it is the only one).

Share links (`/vibesynergy/share/<code>/`) open on both addresses, without a login, so a link
made earlier keeps working when you switch. When the address you choose for share links is
only reachable inside your own network (a tailnet name, a private range), Settings warns you
before saving; the choice stays yours.

## Signing in to an AI provider instead of an API key (optional)

The AI coach inside VibeSynergy runs on an API key per provider, set under Settings → AI
coach → AI providers. For some providers it can also run on your own account: **Sign in**
next to the key field (#399). A linked account wins over the key; **Unlink** removes it
again. Tokens are kept encrypted like the keys and never shown.

**OpenAI: works without any setup, but unofficially.** **Sign in with OpenAI** uses the same
device-code sign-in as OpenAI's own command-line tool and runs the AI coach on your ChatGPT
plan instead of API credits. The card shows a link and a short code: open the link on any
device, type the code, and the card turns to "Signed in" by itself. There is no address to
copy or paste, whichever machine the browser is on. What to know:

- **This route is not official.** OpenAI offers it to its own tool, not to other apps, and it
  can change or stop working without notice; VibeSynergy uses that tool's public client
  identifier for it (one named constant in `coach_runner/signin.py`). An API key always
  works. You use it at your own risk, and it needs a ChatGPT plan that allows it.
- The AI coach's use counts against your plan, with the limits you set at
  [chatgpt.com/settings/usage](https://chatgpt.com/settings/usage); the cost report shows
  those runs as "included in your plan", and the monthly dollar limit covers API-key runs
  only.
- The token goes to the ChatGPT backend's Responses endpoint, streamed; which models you get
  is your account's own list. The code is valid for 15 minutes, then the card says so and
  **Try again** gives a new one. Unlinking revokes the sign-in at OpenAI where it can; you
  can also disconnect it in your ChatGPT settings.
- To switch it off: `[coach_runner.signin.openai] enabled = false` in the config.

**Anthropic: not offered to other apps.** Anthropic does not allow other apps to offer
sign-in with a Claude account or to use Claude plan credentials, unless
Anthropic approved that beforehand
([Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance),
[Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)). VibeSynergy ships
no client id or endpoints for it, so the card says sign-in is not set up and you use an API
key. Only an installer who has Anthropic's written approval and a client registration of
their own fills in what Anthropic gave them; the redirect address to register is
`<your portal address>/auth/callback`:

```toml
[coach_runner.signin.anthropic]
client_id = "<the client id Anthropic issued to you>"
authorize_url = "https://…"
token_url = "https://…"
revocation_url = "https://…"   # optional
issuer = "https://…"           # needed when the sign-in returns an ID token
jwks_uri = "https://…"         # optional: else found through the issuer's discovery document
scopes = "…"
base_url = "https://…"         # optional: another API address
```

An ID token from the sign-in is only accepted when its signature checks out against the
provider's published keys and it names this issuer, this client and this sign-in attempt.

The same keys can override OpenAI's defaults (`client_id` for a client id you requested from
OpenAI, the endpoints for a test server).

**OpenRouter: sign in with your account (official).** **Sign in with OpenRouter** sends you
to openrouter.ai, where you approve VibeSynergy; you come back to the portal and OpenRouter
hands VibeSynergy an API key of its own (OAuth with PKCE). The key is kept encrypted like a
typed one, used instead of a typed key, and paid from your OpenRouter credit: those runs
count toward the monthly dollar limit like any key. The way back is the portal's own address,
`<your portal address>/auth/callback`, so this needs the portal on **https** with its address
set (see above); without it the card says so and you paste a key instead. **Unlink** forgets
the key here; to end it at OpenRouter too, delete it in your OpenRouter key settings.

**Google (Gemini) and xAI (Grok)** offer no sign-in to other apps; they take a key. A Google
key is made in Google AI Studio.

**Models.** VibeSynergy names no model by default: after adding a key or signing in, choose
a model for each task under Settings → AI coach → Tasks, from the provider's own list (the
screen suggests one that fits the task's recommendation, and **Recommended model for every
task** fills them all after a preview). Until then a task without a model does not run; the
settings page and each skipped run say so. An install that already ran keeps the model it
ran on.

## Route router (optional)

Loop routes come from [BRouter](https://github.com/abrensch/brouter), a routing service you
run yourself. With it, a planned run or ride gets a Route with a GPX file. It needs about 400 MB
of memory and, in Europe, mostly 80 to 200 MB of disk per map file (the largest is about 260 MB).
Without Docker, see [below](#route-router-without-docker).

1. Save [deploy/brouter.yaml](deploy/brouter.yaml) in a folder.
2. Get the map file of your region. A file covers 5 by 5 degrees and is named after its
   south-west corner ([list](https://brouter.de/brouter/segments4/)): `E10_N45` runs from 10 to 15
   degrees east and 45 to 50 north. Name more than one if you live near an edge.

   ```bash
   docker compose -f brouter.yaml run --rm map-data E10_N45
   docker compose -f brouter.yaml up -d
   ```

3. Name the router in the config and restart VibeSynergy:

   ```toml
   [routing]
   url = "http://127.0.0.1:17777"
   ```

   If VibeSynergy runs in a container too, put both files in one folder and give both to each
   command (`docker compose -f compose.yaml -f brouter.yaml …`). Add the setting once like
   this; the config is in the volume:

   ```bash
   docker compose exec vibesynergy \
     sh -c 'grep -q "^\[routing\]" /data/config/config.toml || printf "\n[routing]\nurl = \"http://brouter:17777\"\n" >> /data/config/config.toml'
   docker compose -f compose.yaml -f brouter.yaml restart vibesynergy
   ```

New map files appear weekly; once every few months is enough. Run the `map-data` line again and
then `docker compose -f brouter.yaml restart brouter`.

The start point of a route and a place it passes are sent to that address, so use a router of
your own. The finished route goes to the athlete's own Garmin account as a private course when
Garmin is connected; they can switch that off at the route. BRouter prints every request with these places, so the file keeps no log for it, and
only this computer can reach it. Map data is from OpenStreetMap contributors.

### Route router without Docker

On Linux with systemd, BRouter runs as a service of its own user. It needs Java 11 or newer. As
root:

```bash
apt install default-jre-headless unzip
useradd --system --home-dir /var/lib/brouter --shell /usr/sbin/nologin brouter
cd "$(mktemp -d)"
curl -fsSLO https://github.com/abrensch/brouter/releases/download/v1.7.11/brouter-1.7.11.zip
echo "d90c0849020d93bec4e0c194f5904b65b768db7a1af72cac3390d9cde7b2693e  brouter-1.7.11.zip" | sha256sum -c
unzip -q brouter-1.7.11.zip
install -d -m 755 /opt/brouter /var/lib/brouter/maps
cp -r brouter-1.7.11/brouter-1.7.11-all.jar brouter-1.7.11/profiles2 /opt/brouter/
```

Get the map files you need, named as above. Run this again to renew one, then
`systemctl restart brouter`:

```bash
name=E10_N45
curl -fsS --retry 3 -o /var/lib/brouter/maps/$name.part https://brouter.de/brouter/segments4/$name.rd5 \
  && chmod 644 /var/lib/brouter/maps/$name.part \
  && mv /var/lib/brouter/maps/$name.part /var/lib/brouter/maps/$name.rd5
```

Copy [deploy/brouter.service](deploy/brouter.service) to `/etc/systemd/system/` and start it with
`systemctl daemon-reload && systemctl enable --now brouter`. It uses at most 768 MB, listens on
this computer only and keeps no log. Then set `[routing] url` as in step 3.

## Secrets key and backups

Stored credentials live in encrypted documents under `<config dir>/secrets/`. A file-only
install reads `<config dir>/keys/secrets.key` and creates it on first use only when there
are no encrypted documents. To supply the same key through a systemd user unit, prepare
the credential source as the service user:

```bash
dest="$HOME/.config/credstore/vibesynergy-secrets-key"
install -d -m 0700 "$(dirname "$dest")"
```

**Fresh install with no key or encrypted documents.** Create 32 random bytes once.
The shell refuses to overwrite an existing credential:

```bash
(umask 077; set -o noclobber; head -c 32 /dev/urandom > "$dest")
```

**Existing install.** Copy the original key. Set `old` to the actual key file path.
The hard link publishes the completed copy only if the destination is free. If it already
exists, leave both keys in place and verify them before continuing.

```bash
old="<config dir>/keys/secrets.key"
(
  set -e
  copy=$(mktemp "$(dirname "$dest")/.migration.XXXXXXXX")
  trap 'rm -f -- "$copy"' EXIT
  install -m 600 -- "$old" "$copy"
  ln -T -- "$copy" "$dest"
)
```

Enable the following line in the user unit (see `deploy/vibesynergy.service`), then run
`systemctl --user daemon-reload` and `systemctl --user restart vibesynergy`. A system unit
can use an owner-only source under `/etc/credstore`.

```ini
[Service]
LoadCredential=vibesynergy-secrets-key:%h/.config/credstore/vibesynergy-secrets-key
```

**Verify a migration before removing the old key.** `vibesynergy secrets key-source`
reports the calling process's environment. Run the check in a user unit with the same
credential, executable and config as the service (supply `--config` for a custom config):

```bash
systemd-run --user -P --wait -p "LoadCredential=vibesynergy-secrets-key:$dest" \
  "$HOME/.local/bin/vibesynergy" secrets key-source --verify
```

Require exit status 0 and output beginning with `credential`. This checks both copies
agree and authenticates one existing encrypted document in memory. An empty store has
nothing to authenticate. Only after successful verification and saving a separate recovery
copy in a password or secret store, remove the old file with `rm -- "$old"`. If the
credential is missing, an existing key file still works and the process logs a warning.

**Backups and restore.** The built-in database backups (`vibesynergy db backup` and the
update backup) use the SQLite backup API. A copy is written to a temporary name in the same
folder, checked (integrity and migration revision) and flushed to disk, then renamed, so an
interrupted or full-disk copy never looks like a backup and the older good copies stay; a
failed copy does not rotate anything out. They contain neither the key nor the encrypted
documents, nor the photos and files from the chat (`chat-files/` in the data directory): include that
folder in a file-level backup. After going back to a version without them, delete that folder by
hand. `vibesynergy db restore-drill` restores the newest usable copy into scratch space and
prints how long the restore took and how old the copy is. The `backups/` and `reports/` folders
and the files in them (and `deploy.json`) are readable by their owner only (0700 and 0600), and
the folders are set back to that at every backup or update: a job that copies them elsewhere
runs as the service's user or as root, not as another user through group rights. Include `secrets/` in a file-level backup and keep every key copy elsewhere.
Exclude both `keys/` and the credential source from that backup.

**Running the CLI by hand.** Only the service units get the credential. A plain
`vibesynergy` call in a shell fails with "no key at ..." and a hint about this. Run the command
inside a transient unit that loads the same credential, as in the verification above, for example
`systemd-run --user -P --wait -p "LoadCredential=vibesynergy-secrets-key:$dest" "$HOME/.local/bin/vibesynergy" <command>`,
or keep that line in a small wrapper script. Does VibeSynergy run as a system service under an
account of its own, then use `sudo systemd-run --uid=<that account>` instead of
`systemd-run --user`, which finds no user session there.

CI restores a backup of a synthetic database into a fresh directory on every run
(`tests/test_backup_restore.py`) and checks integrity, schema and row counts. That does not replace
the restore test below, which also covers your own key copy.

Test a restore quarterly and after changing the backup setup. Restore the database and
`secrets/` into scratch data and config directories. Restore the original key from its separate
recovery copy, as a credential or owner-only key file. Run `vibesynergy secrets key-source --verify`
against the scratch config in the matching environment. Without the original key, accounts must be connected again.

## Moving to a new public address

Every public address of the install derives from `[server] public_url`: the AI connector and
its OAuth endpoints, share links, the calendar feed, the Strava and Withings callbacks and
webhooks. The paths stay `/vibesynergy/...`; only the host changes.

1. Make the new name serve `/vibesynergy/*` the way the old one did (INSTALL.md, deploy
   section "Expose only `/vibesynergy`"). Let the old name answer with a permanent redirect
   that keeps the method (308), so share links and calendar feeds keep working.
2. Set `[server] public_url` to the new address (Settings → System → Addresses, or the config
   file) and restart the service. If `canonical_url`, `[portal] hosts` or `passkey_rp_id`
   name the old host, change them too.
3. Run `vibesynergy check urls`. It prints every address the install publishes and warns when
   they disagree with `public_url`. With `--remote` it also asks Strava and Withings (read
   only) where they send notifications and warns about each one that still calls another host;
   run it again after step 5 to confirm none is left. It exits with 1 on any warning.
4. Register the AI connector again with the new connector address (`vibesynergy mcp --url`,
   `<public_url>/mcp`):
   an OAuth client cannot follow a redirect to another issuer.
5. Strava: set the Authorization Callback Domain of your Strava app to the new host, then run
   `vibesynergy webhooks subscribe strava`. Withings: update the callback URL of your Withings
   app, then `vibesynergy webhooks subscribe withings`; it also removes the notifications that still
   point at the old address (`vibesynergy webhooks unsubscribe withings` removes all of them).
   Add `--new-token` when the secret token in the callback URL leaked: the callbacks with the
   old token are removed and the new URL is subscribed.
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

## Problems

| What you see | What to do |
|---|---|
| The link says it expired or was used | Make a new one: `vibesynergy login-link` (container: `docker exec -it vibesynergy vibesynergy login-link`). |
| Forgot your password | "Forgot your password?" on the login page (needs mail set up), a new login link as above, or `vibesynergy password-reset` (container: `docker exec -it vibesynergy vibesynergy password-reset`): mails a 15-minute link to choose a new password without the old one, or prints it when mail is not set up (`--show` always prints it). It also clears the login lockout. Passkeys keep working after a plain reset (the command says so). |
| Locked out of the second step too (lost phone and backup codes), or a device with a passkey lost | `vibesynergy password-reset --reset-mfa`: as above, the second step is turned off, every passkey is removed and your own sign-in service is disconnected (each is a full way in) and every device is logged out at once; set them up again in Settings → Account after logging in. Without `--reset-mfa` the second step is still asked after the new password, and passkeys keep working. |
| Login keeps asking again from another device | You're on plain `http://`: use HTTPS (see above). |
| `serve` refuses to start: old database | `vibesynergy db upgrade`, then start again. |
| Port 8447 already in use | Container: change the left side of `127.0.0.1:8447:8447` (and use that port in the login link too). uv: `[portal] port = 8457` in the config. |
| You want plans as they were made before plan templates | Set the environment variable `VIBESYNERGY_PLAN_TEMPLATES` to `0` and start again. Container: `VIBESYNERGY_PLAN_TEMPLATES: "0"` in `compose.yaml` (or `-e VIBESYNERGY_PLAN_TEMPLATES=0` with `docker run`). systemd: `Environment=VIBESYNERGY_PLAN_TEMPLATES=0` in the unit. The plan you have stays; the plan form, plans without a race and plans from a template are then off, and the ready-made 10 km and half marathon plans are back. |
| Something else | **Report a bug** in the footer of every page (and under Settings → System) opens a bug report on GitHub. What it needs: [docs/REPORTING.md](docs/REPORTING.md). |

For a bug report, `vibesynergy support bundle` writes one zip in the current folder: version,
setting names, the state of the database, sync and jobs, earlier updates, and recent warnings and
errors. It holds no passwords, tokens, personal data or message text, and nothing is sent
anywhere; look through it before you share it. In a container, save the log first
(`docker logs <name> > service.log 2>&1`) and pass it with `--log service.log`.

## Removing it

- Container: `docker compose down`, then `docker volume rm <folder>_vibesynergy-data`
  (this deletes all data).
- uv: `uv tool uninstall vibesynergy`, then delete `~/.config/vibesynergy` and
  `~/.local/share/vibesynergy` if you want the data gone too.

## For AI assistants

You are installing VibeSynergy for a person on their own machine. Follow these steps in
order. Stop and ask when a step says so.

**Rules**

- Ask the person for their email address. Don't guess it.
- The login link is the person's key. Show it to them and let them open it. Don't open it,
  don't set their password, and don't type passwords or tokens for them.
- Keep the portal on `127.0.0.1`. Don't publish it to the network or the internet. HTTPS
  exposure is the person's decision (see "Reaching it from other devices").
- Don't edit `config.toml` with regex or `sed`. Use the portal's Settings, a TOML-aware
  editor, or `vibesynergy` commands.
- Don't connect data sources (Garmin, Strava, …) for them: those logins are theirs, in
  Settings → Sources.

**1. Choose the route.** Windows → container. macOS or Linux with Docker already installed and
the person prefers it → container. Otherwise → uv. Check:

```bash
docker version --format '{{.Server.Version}}'   # a version: Docker works
uv --version                                    # a version: uv works
python3 --version                               # 3.12 or newer for the uv route
```

If neither Docker nor uv is there, ask which one the person wants installed.

**2a. Container.**

```bash
mkdir -p vibesynergy && cd vibesynergy
curl -fsSLO https://raw.githubusercontent.com/rvartanov/vibesynergy/main/compose.yaml
```

Replace `you@example.com` in `compose.yaml` with their address (one line, `VIBESYNERGY_EMAIL`),
then:

```bash
docker compose up -d
docker compose logs vibesynergy | grep "/login#link="
```

Expected: a line `http://127.0.0.1:8447/login#link=…` within a minute. The check:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8447/login   # 200
docker inspect -f '{{.State.Health.Status}}' vibesynergy               # healthy (after ~1 min)
```

**2b. uv.**

```bash
uv tool install git+https://github.com/rvartanov/vibesynergy
vibesynergy version                              # 0.1.0-beta.0.… (CHANGELOG.md)
vibesynergy init --email PERSON@EXAMPLE.COM      # prints the login link
```

Start it: on Linux with systemd, as a user service (`deploy/vibesynergy.service`, see
[deploy/README.md](deploy/README.md)): copy it to `~/.config/systemd/user/` (`mkdir -p ~/.config/systemd/user` first), then
`systemctl --user daemon-reload && systemctl --user enable --now vibesynergy`. Otherwise run
`vibesynergy serve` in a terminal that stays open. The check:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8447/login   # 200
curl -s http://127.0.0.1:8448/vibesynergy/health                       # {"ok":true,…}
```

**3. Hand over.** Tell the person: open the link on this computer within 24 hours, choose a
password, and optionally set up a second step. Then connect their own accounts in
Settings → Sources (or, to look around first, `vibesynergy init --demo && vibesynergy sync demo`). A new link: `vibesynergy login-link`.

**When something fails:** show the last 30 lines of `docker compose logs vibesynergy` or
`journalctl --user -u vibesynergy -n 30`, and use the Problems table above. Don't delete the
data volume or the data folder to "start over" without the person's yes. It holds their data.
