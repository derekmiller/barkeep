# Deployment

Two environments share one image:

| | Workstation (macOS) | Production (Linux host `roadkill`) |
|---|---|---|
| Compose files | `compose.yaml` + `compose.dev.yaml` | `compose.yaml` + `deploy/compose.n8n.lan.yaml`, via `./scripts/compose.sh` |
| Postgres port | published on `127.0.0.1:5432` | not published |
| Ingest | `run --rm ingest` by hand | `barkeep-ingest.timer` |
| Backups | the laptop's own backups | `barkeep-backup.timer` |

Production topology on `roadkill`:

```
   project: barkeep
     db      ──▶ Postgres, unpublished
     ingest  ──▶ one IMAP pass, run by a systemd timer

   db also joins the external `barkeep_data` network, so BI tools and
   automation (Metabase and n8n, in derekmiller/homelab) reach the analytics
   views without exposing Postgres on `edge`.
```

Run the steps in order; each ends with a check that must pass before the next
one means anything.

## 0. Preflight

```bash
./scripts/preflight.sh
```

Read-only. `FAIL` means the deployment cannot work as written (no systemd, no
Compose v2, user not in the `docker` group); `WARN` means decide, don't ignore.

## 1. Provision the host

Ubuntu/Debian, systemd, Docker CE from Docker's apt repository.

```bash
sudo apt update && sudo apt -y upgrade
sudo apt -y install ca-certificates curl gnupg ufw rsync git

sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
ARCH=$(dpkg --print-architecture)
CODENAME=$(. /etc/os-release && echo "$VERSION_CODENAME")
printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' "$ARCH" "$CODENAME" | sudo tee /etc/apt/sources.list.d/docker.list

sudo apt update
sudo apt -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Bounded container logs, because the default `json-file` driver grows forever:

```bash
sudo tee /etc/docker/daemon.json >/dev/null <<'EOF'
{
  "log-driver": "local",
  "log-opts": { "max-size": "10m", "max-file": "3" },
  "live-restore": true
}
EOF
sudo systemctl restart docker
```

Users and firewall. `docker` group membership is root-equivalent, so keep it to
the admin and the service account:

```bash
sudo usermod -aG docker "$USER"          # re-login for this to take effect
sudo useradd --system --create-home --home-dir /var/lib/barkeep --shell /usr/sbin/nologin barkeep
sudo usermod -aG docker barkeep

sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from 192.168.0.0/24 to any port 22 proto tcp
sudo ufw allow from 192.168.0.0/24 to any port 80 proto tcp
sudo ufw allow from 192.168.0.0/24 to any port 443 proto tcp
sudo ufw --force enable

sudo timedatectl set-ntp true
```

Adjust the subnet. **`ufw` does not filter ports published by containers** —
Docker inserts its own iptables rules ahead of it. That is fine here: Postgres is
never published, and Caddy's 80/443 are the only published ports. When you add
another service, do not assume `ufw` is protecting its published port.

## 2. DNS

Barkeep publishes no site name and no port; the host's DNS records, TLS, and
reverse proxy belong to `derekmiller/homelab`. Set a DHCP reservation for the
host address if one is not already in place: a DNS record is only as stable as
the lease.

## 3. Deploy barkeep

Create the checkout owned by the admin user, so `git pull` and edits never need
`sudo`; the service account reads it through ordinary file permissions.

```bash
sudo install -d -o "$USER" -g "$USER" /opt/barkeep
```

If the repository is private, the clone needs credentials. A read-only deploy key
beats a personal token: it cannot push, and it is scoped to this one repo.

```bash
ssh-keygen -t ed25519 -N '' -C "$(hostname)-deploy" -f ~/.ssh/barkeep_deploy
cat ~/.ssh/barkeep_deploy.pub
```

Add the public key under the repository's **Settings → Deploy keys**, read access
only, and tell SSH to use it for this host:

```bash
cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/barkeep_deploy
  IdentitiesOnly yes
EOF
chmod 600 ~/.ssh/config
ssh -T git@github.com      # "successfully authenticated" without a shell
```

Then clone, over SSH for a private repo or HTTPS if it is public:

```bash
git clone git@github.com:derekmiller/barkeep.git /opt/barkeep
# public alternative:
# git clone https://github.com/derekmiller/barkeep.git /opt/barkeep

cd /opt/barkeep
git log --oneline -1       # newest commit on main; compare with GitHub if unsure
git status -sb             # expect "## main...origin/main", nothing modified
cp .env.example .env
```

Fill in `.env`. The values that matter in production:

| Variable | Why |
|---|---|
| `IMAP_SENDER` | required; the From allowlist. Unsolicited mail to the alias cannot inject reports |
| `IMAP_USER`, `IMAP_MAILBOX` | the real account and the dedicated label, never `INBOX` |
| `BARKEEP_VENUE_ALIASES` | `54011=Bay_Horse_Tavern`. **Commented out in `.env.example`.** Without it the scheduled report's location id creates a second venue that double-counts every day |
| `POSTGRES_PASSWORD` | container credential; a distinct value here is cheap |
| `DATABASE_URL` | only used by host-run tools; containers use the `db` service name |

Create the app password (a separate one from any workstation instance, so either
can be revoked alone):

```bash
mkdir -p secrets
# Rotating an existing password: the old file is owned by the container user at
# mode 400, so it cannot be overwritten in place — remove it first.
sudo rm -f secrets/imap_password
read -rsp 'App password: ' P
printf '%s' "$P" > secrets/imap_password
unset P; echo
```

The value must be exactly **16 bytes**. Two mistakes produce the same
`[AUTHENTICATIONFAILED]` as a revoked password, and both are common: a trailing
newline (`echo` instead of `printf`, 17 bytes) and Google's four-group display
pasted verbatim (`abcd efgh ijkl mnop`, 19 bytes). Strip and confirm:

```bash
tr -d '[:space:]' < secrets/imap_password > secrets/imap_password.clean &&
  mv secrets/imap_password.clean secrets/imap_password
sudo stat -c '%s bytes' secrets/imap_password      # 16
```

Then ownership. Two files, two different readers, no overlap:

| Path | Read by | Owner / mode |
|---|---|---|
| `.env` | `docker compose`, as `barkeep` | `barkeep:barkeep` `640` |
| `secrets/` (directory) | Compose, which stats the path | `barkeep:barkeep` `750` |
| `secrets/imap_password` | the container, as UID **10001** | `10001:10001` `400` |

Compose bind-mounts file secrets on Linux, so the container sees the *host*
owner and mode. `chgrp barkeep` and `640` looks reasonable and leaves the poller
unable to read its own password:

```bash
sudo chown barkeep:barkeep .env secrets
sudo chmod 640 .env && sudo chmod 750 secrets
sudo chown 10001:10001 secrets/imap_password
sudo chmod 400 secrets/imap_password
```

Prove it with the reader production actually uses, not with `sudo cat`:

```bash
./scripts/compose.sh --profile ingest \
  run --rm --entrypoint sh ingest -c 'wc -c < /run/secrets/imap_password'
```

`16` is the only acceptable answer. `Permission denied` means the owner and mode
are wrong; any other number means the password itself is malformed or truncated.

Build and start. The `barkeep_data` network is created once and survives
`down`:

```bash
sudo -u barkeep docker network create barkeep_data 2>/dev/null || true
./scripts/compose.sh --profile ingest build
./scripts/compose.sh up -d
```

`--profile ingest` is required for `build`: `migrate`, `ingest`, and `backfill`
sit behind that profile, and Compose only acts on active services, so without it
the command reports `No services to build` and leaves you with no image.

`up -d` deliberately omits the profile — it starts `db` only.
Adding `--profile ingest` here would launch `ingest` and `backfill` as
containers; they are one-shot jobs driven by `run --rm` or the timers.

`./scripts/compose.sh` is a thin wrapper around
`docker compose -f compose.yaml -f deploy/compose.n8n.lan.yaml`. Use it for
every production command: the override attaches `db` to `barkeep_data`. Any
command that recreates `db` without it detaches Postgres from n8n and Metabase.
The wrapper cds to the checkout, so it works from any directory, and the
explicit `-f` form still works and means the same thing.

Check:

```bash
./scripts/compose.sh ps                                  # db healthy
./scripts/compose.sh exec -T db pg_isready -U barkeep -d barkeep
```

### The BI login

Metabase reads the data through a `LOGIN` role that is limited to the
`analytics` views (`metabase_reader`, created by migration `005`). Connecting as
the database owner works and looks fine, which is exactly why this exists: the
owner can read `core`, so the "analytics is the public contract" rule would only
be a convention. Metabase runs as its own stack in `derekmiller/homelab` and
joins `barkeep_data` to reach this database.

The migration deliberately sets no password — a numbered SQL file is committed.
Set it once, with `psql`'s `\password`, which prompts and sends only the hash:

```bash
./scripts/compose.sh exec db psql -U barkeep -d barkeep \
  -c '\password metabase_reader'
```

Then in Metabase: **Admin → Databases → Add a database**, type **PostgreSQL**,
host `db` (the service name on `barkeep_data`; `localhost` is the Metabase
container), port `5432`, database `barkeep`, user `metabase_reader`, and that
password. Leave "use an SSH tunnel" off.

The connection's **Browse** list shows `analytics` only. If it shows `core`,
Metabase is still connected as the owner — fix the existing database's
credentials rather than adding a second one.

## 4. Load the history

`data/raw/` is gitignored, so the clone has nothing to load. Copy it from the
workstation that has the corpus:

```bash
rsync -av data/raw/ roadkill:/opt/barkeep/data/raw/
```

No `--chmod`: macOS ships openrsync, which rejects it. The corpus is mounted
read-only and the image runs as **UID 10001**, so the files must be readable by
that user. Do not lock them to 600:

```bash
sudo chmod -R a+rX /opt/barkeep/data/raw
```

`a+rX` grants `r` to everyone and adds execute only to directories — enough to
traverse and read, and the `:ro` mount makes the whole thing immutable anyway.
Get this wrong and the loader fails with `PermissionError: [Errno 13] Permission
denied: '/data/raw'` before it opens a single CSV, because `iterdir()` cannot
traverse the directory.

Then, on the host:

```bash
./scripts/compose.sh --profile ingest run --rm backfill
```

The compose service applies migrations, then loads every supported report CSV,
skipping files whose names match no report contract (the retired weekly format
and any other CSV). Expect a run of `loaded:` lines and a final summary of loaded
files.

Verify against the known history:

```bash
./scripts/compose.sh exec -T db psql -U barkeep -d barkeep -c "
  SELECT (SELECT count(*) FROM core.report)         AS reports,
         (SELECT count(*) FROM core.sale_line)      AS lines,
         (SELECT count(*) FROM core.report_summary) AS summaries,
         (SELECT min(business_date) FROM core.report) AS first_day,
         (SELECT max(business_date) FROM core.report) AS last_day"
```

Expect one `core.report` per loaded business date, a matching number of
`report_summary` rows, and the line count spanning the daily corpus. Then check
for missing days in the range (a business date with no report is a gap):

```bash
./scripts/compose.sh exec -T db psql -U barkeep -d barkeep -c "
  SELECT count(*) AS missing_days
  FROM generate_series(
      (SELECT min(business_date) FROM core.report),
      (SELECT max(business_date) FROM core.report),
      interval '1 day'
  ) AS day
  WHERE day::date NOT IN (SELECT business_date FROM core.report)"
```

Fee and voided lines are stored but excluded from aggregates; sanity-check that
the line table still holds them:

```bash
./scripts/compose.sh exec -T db psql -U barkeep -d barkeep -c "
  SELECT count(*) FILTER (WHERE sales_category = 'Fees') AS fee_lines,
         count(*) FILTER (WHERE is_voided)              AS void_lines
  FROM core.sale_line"
```

If the backfill reports `0 files`, the directory is empty — the mount is
read-only and silently accepts nothing.

## 5. Timers

Six units: the ingest, backup, and health services, with a timer for each. The
health timer writes Prometheus metrics every minute for the monitoring stack in
`derekmiller/homelab`; see [Monitoring](#monitoring).

```bash
sudo cp deploy/barkeep-ingest.service deploy/barkeep-ingest.timer \
        deploy/barkeep-backup.service deploy/barkeep-backup.timer \
        deploy/barkeep-health.service deploy/barkeep-health.timer \
        /etc/systemd/system/
sudo systemctl daemon-reload
```

Before enabling the health timer, create the textfile directory the homelab
`node-exporter` container mounts read-only:

```bash
sudo install -d -o barkeep -g barkeep -m 0755 /var/lib/node-exporter/textfile
```

Dry-run both before trusting the schedule:

```bash
sudo systemctl start barkeep-ingest
journalctl -u barkeep-ingest -n 50 --no-pager

sudo systemctl start barkeep-backup
journalctl -u barkeep-backup -n 20 --no-pager
```

The ingest dry run should print a wall of `skipped: … (identical report already
loaded)` — the backfill already holds every day the mailbox offers. That is the
proof that search, sender filter, attachment extraction, and hash matching work
against the real server. `loaded:` is a day the backfill missed; `failed:` names
a file; `error:` is a single line for a configuration or connection problem.

Then enable:

```bash
sudo systemctl enable --now barkeep-ingest.timer barkeep-backup.timer \
  barkeep-health.timer
systemctl list-timers 'barkeep-*'
```

The dry-run starts above also seed `/var/lib/barkeep/status/*.last_success`,
which the health alerts read. Run ingest and backup once after installing the
updated units (or rely on the dry-run starts) before relying on missed-run
alerts.

Ingest fires daily at 07:30 host time (catch-up after downtime via `Persistent`),
backup at 03:30 with a randomised delay. `OnCalendar` is local time; add
`TimeZone=` to a timer if the host runs UTC and you schedule in local time. The
ingest hour must sit **after** the report mail arrives: TouchBistro mails one
business day per report, after that day closes, so 07:30 is behind the overnight
send. Daily because the report is daily — a late or missing day is caught on the
next firing, and the content hash makes the re-run a no-op rather than a
duplicate.

On failure a unit retries at five-minute intervals, three attempts within two
hours, then waits for the next daily firing — a revoked app password does not
hammer Gmail all day.

`Requires=docker.service` matches the Docker CE and RHEL packages. A
socket-activated install needs `docker.socket` instead. Both units hard-code
`/opt/barkeep`; edit `WorkingDirectory`, `Documentation`, and `ExecStart` if the
checkout lives elsewhere.

## 6. Backups

Dumps land in `/var/lib/barkeep-backup`, mode `0700`, owned by `barkeep`; 14 days
are kept. Each dump is verified (non-empty, valid gzip, ends with pg_dump's
completion marker) before rotation, so a failed backup never deletes the last
good copy.

Copy them off the host — a backup on the same disk is a backup of nothing. Create
a key for the service user and allow it to rsync to another machine:

```bash
sudo -u barkeep ssh-keygen -t ed25519 -N '' -C barkeep-backup
sudo -u barkeep ssh-copy-id you@workstation
sudo tee /etc/barkeep/backup.env >/dev/null <<'EOF'
BARKEEP_BACKUP_REMOTE=you@workstation:/Users/you/barkeep-backups
BARKEEP_BACKUP_KEEP=30
EOF
```

Prove a restore works at least once. This is the step that turns a file into a
backup:

```bash
DUMP=$(sudo ls -1t /var/lib/barkeep-backup/*.sql.gz | head -1)
./scripts/compose.sh exec -T db psql -U barkeep -d postgres \
  -c 'DROP DATABASE IF EXISTS restore_test' -c 'CREATE DATABASE restore_test'
sudo zcat "$DUMP" | ./scripts/compose.sh exec -T db psql -q -U barkeep -d restore_test
./scripts/compose.sh exec -T db psql -U barkeep -d restore_test -c \
  'SELECT count(*) AS reports FROM core.report'
./scripts/compose.sh exec -T db psql -U barkeep -d postgres -c 'DROP DATABASE restore_test'
```

Expect one row per loaded business date, matching production. Compare against
`SELECT count(*) FROM core.report` on production rather than trusting any fixed
number, and read `0` as a failed restore, not an empty database. The dump
includes the `analytics` views, so a restored database is immediately usable by
BI.

## 7. Cut over from the workstation

Two hosts polling the same mailbox into two different databases is not harmful
but it is confusing: Metabase shows one of them while the other keeps moving.

```bash
# on the workstation
docker compose -f compose.yaml -f compose.dev.yaml down
```

Delete the workstation's `secrets/imap_password` if the instance is retiring, and
revoke that app password in the Google account. The workstation's volume can stay
as an archive; do not point its Metabase at production.

## 8. Routine operations

| Task | Command |
|---|---|
| Poll now | `./scripts/compose.sh --profile ingest run --rm ingest` |
| Back up now | `sudo systemctl start barkeep-backup` |
| Logs for the timer | `journalctl -u barkeep-ingest --since yesterday` |
| Query the database | `./scripts/compose.sh exec db psql -U barkeep -d barkeep` |
| Upgrade the code | see [Upgrading](#upgrading) |
| Apply new migrations | `./scripts/compose.sh --profile ingest build && ./scripts/compose.sh --profile ingest run --rm migrate` |

Migration SQL is baked into the image (`COPY sql ./sql`), so `migrate` only sees
files present when the image was built. Rebuild before migrating; an image from
before a pull reports `No migrations to apply`.

### Upgrading

```bash
cd /opt/barkeep
git pull
./scripts/compose.sh --profile ingest build
./scripts/compose.sh up -d
```

Not `up -d --build`: the profile-gated services would be skipped, and the timers
would keep running the previous image while `git log` says otherwise.

Schema changes apply on the next ingest or backfill run. To apply them now:

```bash
./scripts/compose.sh --profile ingest run --rm migrate
```

This assumes the `build` step above just ran. The image bakes in `sql/`, so
running `migrate` against the previous image silently checks only the migrations
that image was built with and reports `No migrations to apply`.

The override file matters on every command that can recreate `db`, including
`run`: `deploy/compose.n8n.lan.yaml` attaches `db` to `barkeep_data`, and
`./scripts/compose.sh` supplies it so this cannot be got wrong by hand; check
with:

```bash
./scripts/compose.sh config | sed -n '/^  db:/,/^  [a-z]/p' | grep -c 'barkeep_data:'
```

It must print at least `1` (`db` attached to `barkeep_data`; otherwise n8n and
Metabase cannot resolve the database).

### n8n Postgres access

n8n runs in the `homelab` Compose project and stays on `edge` for its own
webhooks and integrations. It must not reach Postgres through `edge`: instead
`deploy/compose.n8n.lan.yaml` attaches `db` to the separate external
`barkeep_data` network, and the n8n service joins that network as an external
network in its own Compose file. From there the database host is `db`, port
`5432`, database `barkeep`.

Log in as `n8n_reader` (migration `009`), not as the `barkeep` owner role. Like
`metabase_reader`, it is a `LOGIN` in `analytics_reader`: it reads the
`analytics` views and cannot see `core`. Set its password once, out of band:

```bash
./scripts/compose.sh exec db psql -U barkeep -d barkeep \
  -c '\password n8n_reader'
```

Confirm the path from the n8n container itself before changing credentials:

```bash
docker exec <n8n-container> getent hosts db
```

An empty answer means n8n is not on `barkeep_data` or `db` was not recreated
with the override; `getaddrinfo EAI_AGAIN db` in n8n is the same symptom.

### Metabase Postgres access

Metabase uses the same `db` host on `barkeep_data` as `metabase_reader`
(migration `005`), with its own password set out of band:

```bash
./scripts/compose.sh exec db psql -U barkeep -d barkeep \
  -c '\password metabase_reader'
```

Its application database, application configuration, Caddy site, and backups
live in `derekmiller/homelab` under `hosts/roadkill/metabase/`.

### Agent Postgres access

Postgres MCP Pro connects over `barkeep_data` as `agent_reader` (migration
`011`), a separate `LOGIN` in `analytics_reader` with the same `analytics`-only
boundary as `metabase_reader` and `n8n_reader`. The role also sets
`default_transaction_read_only`, a 30-second `statement_timeout`, and a
60-second `idle_in_transaction_session_timeout` as defence in depth. Set its
password once, out of band:

```bash
./scripts/compose.sh exec db psql -U barkeep -d barkeep \
  -c '\password agent_reader'
```

## 9. Troubleshooting

| Symptom | Likely cause |
|---|---|
| `Failed to execute /opt/barkeep/scripts/compose.sh: Permission denied` / `status=203/EXEC` | a `git pull` under a restrictive umask left a script mode 700 or a Compose file mode 600 owned by another user. Fix with `chmod 755 scripts/*.sh`, `chmod a+r deploy/*.yaml`, and confirm as `barkeep` with `scripts/check-runtime-permissions.sh` |
| `permission check failed` from ExecStartPre or `barkeep_permissions_ok 0` | the same readable/executable check; the message names the path and the fix is ownership/mode, not a code change |
| `error: cannot connect to IMAP host` | host DNS or egress: `getent hosts imap.gmail.com` on the host |
| `error: missing IMAP configuration: SENDER` | `IMAP_SENDER` empty in `.env` |
| `error: cannot read secret file …` or `Permission denied` for `secrets/imap_password` | the container reads the bind-mounted file as UID **10001**, so the host owner and mode are what matter: file `10001:10001` `400`. `barkeep` does not read it and `chgrp barkeep` `640` cannot work |
| IMAP `[AUTHENTICATIONFAILED]` | the app password is not exactly 16 bytes: `sudo stat -c '%s bytes' secrets/imap_password` catches a trailing newline (17) or Google's grouped display with spaces (19) |
| Ingest prints `note: no report mail matched` | the label is empty or the Gmail filter is not applying it; check the filter, and check Spam — filters skip spam unless the filter says otherwise |
| Ingest prints `warning: newest loaded report is N days old` | mail is arriving somewhere the poller does not look: wrong label, wrong mailbox, or `IMAP_SENDER` no longer matching |
| n8n `getaddrinfo EAI_AGAIN db` | n8n not on `barkeep_data`, or `db` not attached to it: the n8n Compose project must join `barkeep_data` as an external network, and `./scripts/compose.sh config` must show `db` on it |
| Timer never fires | `systemctl list-timers barkeep-ingest.timer`; blank `NEXT` means not enabled |
| Backfill loads `0 files` | `data/raw` empty on the host |
| `PermissionError: … '/data/raw'` | corpus not readable by the container's UID 10001; `sudo chmod -R a+rX data/raw` |
| `PermissionError: … '/app/sql/NNN_*.sql'` | the pulled file was checked out under a restrictive umask and baked into the image unreadable by UID 10001; `chmod -R a+rX sql` and rebuild |
| `No migrations to apply` right after a pull adds one | the image predates the pull; rebuild with `./scripts/compose.sh --profile ingest build`, then `run --rm migrate`. The migrate command prints how many SQL files the image checked |
| `No services to build` | `build` ran without `--profile ingest`; Compose skips profile-gated services |
| Days doubled under two venues | `BARKEEP_VENUE_ALIASES` missing from the host `.env` |
| No barkeep alerts firing | check `barkeep-health.timer`, `/var/lib/node-exporter/textfile/barkeep.prom`, and the homelab `node-exporter` textfile mount |

## 9.1 Monitoring

`barkeep-health.timer` runs every minute as `barkeep` and writes
`/var/lib/node-exporter/textfile/barkeep.prom` with service failure, last
success, data freshness, backup size, permission, and database health metrics.
The homelab `node-exporter` container reads that directory through its textfile
collector; Prometheus rules there alert to ntfy through Alertmanager.

Ingest and backup record their last result from systemd's `ExecStopPost=`, so
failures before Python starts — including a `203/EXEC` — are still visible. The
units also check permissions in `ExecStartPre=` so a broken checkout fails with
a clear message before Compose runs.

`barkeep_ingest_report_overdue` expects the previous calendar day's business
date after `BARKEEP_REPORT_CUTOFF` (default `09:30`, host-local time; configurable
in `barkeep-health.service`). Before the cutoff it is `0`; after it, a missing
or older newest report makes it `1` and the homelab `BarkeepReportNotArrived`
warning fires. It reports `NaN` when the database is unavailable so that outage
is alerted by `BarkeepDbUnhealthy` instead.

## 10. Dependency updates

Pinned versions are bumped by pull request, not by a program on the host.
Renovate runs as a GitHub Action (`.github/workflows/renovate.yml`) — here and in
[`derekmiller/homelab`](https://github.com/derekmiller/homelab) — and opens a PR
against `renovate.json`'s rules; you merge it. There is no update daemon on
`roadkill`, nothing has write access to the Docker socket, and no third-party app
is installed on either repository.

The workflow runs **hourly** on purpose: the cron decides how often Renovate
looks, while the schedule inside `renovate.json` is the real gate. It
authenticates with `RENOVATE_TOKEN`, a fine-grained token scoped to this
repository with `contents: write`, `pull_requests: write`, and `issues: write`
(the last is for the Dependency Dashboard). The default `GITHUB_TOKEN` keeps
read-only access.

Two costs of running on Actions:

- A scheduled workflow is **disabled after 60 days without repository activity**.
  If PRs stop, run `gh workflow list --all` before suspecting the configuration.
- **This repo has no CI.** A dependency PR is verified by hand: `pytest` for the
  Python dependencies, and the §8 upgrade steps for an image tag. Nothing merges
  itself for exactly that reason.

It manages:

| File | What |
|---|---|
| `compose.yaml` | `postgres:16` |
| `Dockerfile` | `python:3.12-slim` |
| `pyproject.toml` | `psycopg[binary]`, `pytest`, `setuptools` |

GitHub Action versions are **not** managed. Bumping one means editing
`.github/workflows`, which needs the Workflows permission on `RENOVATE_TOKEN` —
a permission an hourly job should not hold, because it can rewrite CI. The
dashboard lists those updates as ignored; bump them by hand, keeping the
commit-sha pin in `renovate.yml` rather than switching it to a tag.

The `build: .` services have no image tag, so they are ignored — that is
correct, and they are rebuilt by the upgrade steps in §8, not by Renovate.

**A merged PR is not a deployment.** Nothing restarts. The host still does
`git pull` and `up -d` as in §8.

### Deliberate exceptions

- **Postgres majors are disabled** in `renovate.json`. `16` -> `17` is a
  `pg_upgrade`, not a tag change. Minor and patch updates within `16` still
  arrive as PRs.
- **The Python base image is held on 3.12** — minor and major bumps are
  disabled, patch updates still arrive. `3.12` -> `3.15` counts as a *minor* by
  Renovate's rules, so a majors-only rule would have let it through. Moving the
  interpreter means rebuilding the image and re-checking `psycopg`'s binary
  wheels; do it as a deliberate edit, then run the suite.
- **`requires-python`** is left alone; it is a supported-versions floor, not a
  dependency.

### Urgent security updates

There are two lanes. Routine bumps wait for the weekend schedule; anything that
looks like a vulnerability does not.

```jsonc
"vulnerabilityAlerts": { "schedule": ["at any time"], "minimumReleaseAge": null }
```

That block is event-driven, not schedule-driven: Renovate reads GitHub's advisory
database and opens a `security`-labelled PR as soon as a release that fixes a
known vulnerability exists. `minimumReleaseAge: null` matters — without it the
urgent PR waits out the same multi-day stability window as a routine bump, which
defeats the point.

Two caveats, both real:

- **Dependabot alerts must be enabled** on this repo (Settings → Code security).
  Renovate uses them as its advisory feed; the feature does nothing until they
  are on.
- **Coverage is per-ecosystem, not per-image.** The Python dependencies
  (`psycopg`, `pytest`, `setuptools`) are well covered. Advisory data for a
  pinned container tag like `postgres:16` is thin, so treat silence there as
  "no advisory found", never as "known safe". Postgres is upgraded on its own
  schedule regardless — see the postgres rule above.

A security PR still gets reviewed and merged by hand, and merging still does not
deploy. The urgent lane shortens *detection*, not the decision.

### When no PRs appear

- Check the Dependency Dashboard issue before anything else: it lists what
  Renovate found, what it skipped, and why.
- Registry lookups are anonymous, so Docker Hub can rate-limit them. If PRs stop
  across the board, that is the first suspect.

Renovate compares tags, not digests. If you care that a tag was re-pushed under
the same name, that needs digest updates turned on explicitly; today it is off.
