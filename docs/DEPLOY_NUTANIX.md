# Deploying TaskFlow on a Nutanix VM

Goal: run the stack in Docker on an Ubuntu VM on the company Nutanix cluster, reachable from the lab
network, deployed by hand with one script. There is no CD pipeline.

> Prism menu names differ between Prism Element / Prism Central and AOS versions. The steps say *what* to
> configure; follow your version's screen. Ask the lab admin for Prism access, the cluster to use, the
> **subnet (VLAN)** to attach, and a static IP or DHCP reservation.

## 0. What you'll end up with

| Item | Value |
|---|---|
| VM | Ubuntu 24.04 LTS; 4 vCPU, 8 GB RAM, 40 GB disk (the AI model is hosted, so no GPU or large memory) |
| Network | one NIC on a lab subnet your laptop can reach; fixed IP; **outbound HTTPS to `api.groq.com`** for AI planning |
| Access | SSH (key-based) as `deploy`; app on `https://<vm-ip>/` |
| Containers | nginx, api, worker, db, mailpit (a test inbox for the demo; delivers nothing) |
| Email | off until set in `.env` (section 5b): the demo inbox, or your mail server on port 587 |

## 1. Get an Ubuntu image into Nutanix (once)

Use an **Ubuntu cloud image** (`*-server-cloudimg-amd64.img`) so cloud-init can bootstrap the VM.

1. Download the image from Canonical's official site.
2. Prism: **Images → Upload Image**, type **Disk**, choose the storage container, name it `ubuntu-24.04-cloudimg`.
   Only an ISO? Create the VM with a blank disk and the ISO as CD-ROM, install by hand, then run the commands
   from `deploy/cloud-init.yaml` manually.

## 2. Prepare your SSH key (PowerShell on Windows 11)

```powershell
ssh-keygen -t ed25519 -C "taskflow-lab"
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub   # paste this into deploy/cloud-init.yaml
```

## 3. Create the VM

Prism: **Compute & Storage → VMs → Create VM**.

1. Name `taskflow`; 4 vCPUs; 8 GiB memory.
2. **Disks → Add disk → Clone from Image Service** → `ubuntu-24.04-cloudimg`; 40 GiB.
3. **NIC → Add NIC** → the lab subnet.
4. **Guest customization → Custom Script (cloud-init)** → paste `deploy/cloud-init.yaml`.
5. Save, **Power on**, wait 2–3 minutes for cloud-init.

## 4. First login

```bash
ssh deploy@<vm-ip>
ls /var/log/cloud-init-taskflow-done && docker --version && docker compose version
```
If Docker is missing: `sudo cat /var/log/cloud-init-output.log`.

## 5. Install the app

```bash
cd /opt/taskflow
git clone <your-repo-url> .
cp .env.example .env
nano .env                          # POSTGRES_PASSWORD, SECRET_KEY (long random), APP_BASE_URL=https://<vm-ip>, LLM_API_KEY
chmod +x deploy/*.sh
./deploy/deploy.sh                 # builds, starts, migrates, waits for /api/health
docker compose exec api python -m app.cli create-admin --name "Your Name" --email you@company.com
```
`create-admin` asks for the password twice without showing it. It makes the first admin; everyone
else is invited from the People screen.

## 5a. AI planning key (free)

The model runs at Groq, not on the VM: `openai/gpt-oss-120b`, an open-weight model, with
`qwen/qwen3.8-27b` as the fallback. Both are on Groq's free plan, which needs no card.

1. Sign in at `https://console.groq.com`, open **API Keys**, create a key named `taskflow-lab`.
   In **Data Controls**, turn on **Zero Data Retention**: Groq doesn't train on API data, but otherwise
   may keep request logs for up to 30 days for abuse checks.
2. Put it in `.env` as `LLM_API_KEY=...` (never in git), then run
   `./deploy/deploy.sh <tag>` with the release you run now, such as `v2.0`. Without a tag it would also
   move the server to the newest `main`.
3. Check it from the VM, which also proves the lab firewall lets the VM reach Groq:
   ```bash
   docker compose exec api python -m app.cli check-llm
   # OK   api.groq.com · openai/gpt-oss-120b  0.9s  answered
   # OK   api.groq.com · qwen/qwen3.8-27b     0.7s  answered
   ```
`FAIL ... could not connect` means outbound HTTPS is blocked: ask the lab admin to allow
`api.groq.com:443` (or set `HTTPS_PROXY` for the api container). `HTTP 401` means a wrong key.
Without a key the app still works; only the "Plan with AI" button is off.

Free-plan limits are per model and per organisation (December 2026: 10 requests a minute, 100 a day,
8,000 tokens a minute). A plan is one or two requests, so this covers a team comfortably; the
limits change often, so check the console's **Limits** page.

## 5b. Email (optional)

Email is off until `SMTP_HOST` is set in `.env`: invites then show a link to copy, as before, and
no follow-up email is sent (the in-app notifications work all the same). Two ways to turn it on:

**The demo inbox (Mailpit).** It runs with the stack, catches every email the app sends and
delivers none, so reviewers can see the invites, reminders, alerts and the Monday report without
anyone receiving mail. In `.env`:
```
SMTP_HOST=mailpit
SMTP_PORT=1025
SMTP_STARTTLS=false
SMTP_FROM=TaskFlow <taskflow@example.com>
```
then `./deploy/deploy.sh <tag>`, with the release you run now. Its page is bound to the VM itself; open it from your laptop through an
SSH tunnel and browse to `http://localhost:8025`:
```powershell
ssh -L 8025:127.0.0.1:8025 deploy@<vm-ip>
```
Never publish port 8025: Mailpit has no login and shows live set-password links.

**A real mail server** (the company's, or a provider's), on port 587 with STARTTLS (465 is not
supported):
```
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_STARTTLS=true
SMTP_USERNAME=taskflow@example.com
SMTP_PASSWORD=...
SMTP_FROM=TaskFlow <taskflow@example.com>
```
The app refuses to start with a username or password but no STARTTLS on a server that isn't local.
Test it from the VM; it says whether the email went, or prints the server's reply (never the
settings) when it didn't:
```bash
docker compose exec worker python -m app.cli check-mail you@example.com
```
SMTP doesn't go through an HTTPS proxy (`HTTPS_PROXY` only helps the AI calls): a lab that reaches
the internet only through a proxy needs the firewall opened for the mail server on port 587. While
the server can't be reached, the worker logs one line every 5 minutes and keeps trying; an invite,
blocked alert or report not sent within a day fails, and the day's follow-ups lapse (the next
morning's run sends what still applies).

## 5c. Demo data (optional, for a review)

To show TaskFlow with believable data: the three demo people (one admin, two employees) and four
sample projects, one archived, with a few weeks of history and an AI plan waiting for review. On a production
server the seed commands refuse unless told `--allow-production` and given a demo password of your
own (10 or more characters, not the one in the README), so nobody can sign in with a published
password. They also refuse beside projects of the server's own, so a real deployment never gets
sample projects mixed in. Set the password without it reaching your shell history or a file, then
pass it into the container by name:
```bash
read -rs TASKFLOW_DEMO_PASSWORD; export TASKFLOW_DEMO_PASSWORD   # type it; nothing is shown
docker compose exec -e TASKFLOW_DEMO_PASSWORD api python -m app.cli seed-sample --allow-production
unset TASKFLOW_DEMO_PASSWORD
```
`seed-sample` adds the people too. Sign in as `meera@example.com` (admin), `asha@example.com` or
`ravi@example.com` (employees) with that password. With email on, the sample data queues
three alerts (a blocked task and a Critical issue) to the demo people's example.com addresses: use the
demo inbox (5b), where they show up, not a real mail server. Running the command again changes nothing.

## 6. HTTPS

Logins make HTTPS worth it. Put the certificate and key from the company CA in `deploy/certs/`
(`taskflow.crt`, `taskflow.key`); without one, generate a self-signed pair for the lab demo:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=<vm-ip>" \
  -keyout deploy/certs/taskflow.key -out deploy/certs/taskflow.crt
```

## 7. Verify from your laptop

```powershell
curl -k https://<vm-ip>/api/health
start https://<vm-ip>/          # the app
start https://<vm-ip>/docs      # Swagger UI
```

## 8. Operate it

| Task | Command (on the VM, in `/opt/taskflow`) |
|---|---|
| Update | snapshot the VM in Prism, `./deploy/backup.sh`, then `./deploy/deploy.sh v2.0` (a release, by its tag) or `./deploy/deploy.sh` (the newest `main`) |
| Logs | `docker compose logs -f api worker` |
| Test email | `docker compose exec worker python -m app.cli check-mail you@example.com` |
| Restart | `docker compose restart` |
| Backup now | `./deploy/backup.sh` → `backups/taskflow-<date>.sql.gz` (the database) and `backups/taskflow-uploads-<date>.tar.gz` (the attached files) |
| Nightly backup | `crontab -e` → `0 2 * * * /opt/taskflow/deploy/backup.sh` |
| Restore | see section 9 |
| Roll back | `./deploy/deploy.sh <older-tag>` if the database didn't change in between, else restore the snapshot: see below |

### Update and roll back

**Before every update**, take a snapshot of the VM in Prism and a backup (`./deploy/backup.sh`). The
snapshot is what a roll back may need; the backup is a second copy of the data. Then deploy the release:
a tag that doesn't exist is refused before anything is stopped or built.

**The first update, from v1.0,** takes a few lines more. v1.0's own `deploy.sh` knows no tags, so get the
new one first; and git won't replace scripts that `chmod` has changed, so undo that before. After the
snapshot and the backup:
```bash
cd /opt/taskflow
chmod -x deploy/*.sh
git checkout main && git pull --ff-only
chmod +x deploy/*.sh
./deploy/deploy.sh v2.0
```
v1.0's `backup.sh` stops with a syntax error if `.env` has a sender such as
`SMTP_FROM=TaskFlow <taskflow@example.com>`. The snapshot is then the only copy, so make sure it is there.

**Rolling back** depends on whether the database changed between the two releases. This lists the
migrations that did it, if any:
```bash
git diff --stat v2.0 v2.1 -- :/backend/alembic/versions     # the older tag, then the newer
```
- **It prints nothing:** `./deploy/deploy.sh v2.0`. No data is lost.
- **It prints files** (v1.0 to v2.0 does): restore the snapshot in Prism. That puts the whole VM back to the
  moment of the snapshot: code, database, uploaded files, `.env`, certificates and `backups/`. Everything
  since then is lost, including a backup made after it. So take the snapshot right before the update, and
  copy `backups/` off the VM first if you may need it.

An older release can't start on a newer database: its API stops at "Can't locate revision", and the
deploy says the containers didn't start and shows that line in the logs. The app is down until you go on, but
nothing in the database has changed by then, so deploying the newer tag again puts it right. Restoring the
backup (section 9) isn't a way back to an older release either: it starts the release that is installed,
which brings the old database up to date again.

## 9. Restore a backup

A backup is two files of the same date: the database, and the files people attached. Restore both.
**This replaces everything in the app with what was there when the backup was made**, so back up the
present state first with `./deploy/backup.sh`. That run writes over a backup made earlier today, so if
today's is the one you want to restore:
1. copy today's two files out of `backups/`;
2. run `./deploy/backup.sh`;
3. move the two files it made to another folder: they are the present state, not what you restore;
4. copy the first two back into `backups/`.

Set the date in the third line and paste the whole block, brackets included: they make it stop at the
first failure instead of carrying on.

```bash
(
set -euo pipefail; cd /opt/taskflow
day=2027-01-11                                   # the date in the two file names

# Is the backup there and whole? Nothing has been touched yet.
gunzip -c "backups/taskflow-$day.sql.gz" | tail -n 8 | grep 'dump complete'
gzip -t "backups/taskflow-uploads-$day.tar.gz"
echo OK

docker compose stop api worker                   # nobody writes meanwhile
# the dump needs an empty database
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB"'
docker compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
gunzip -c "backups/taskflow-$day.sql.gz" |
  docker compose exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose run --rm --no-deps -T api tar -C /app -xzf - < "backups/taskflow-uploads-$day.tar.gz"

docker compose start api worker                  # the API brings an older schema up to date
docker compose restart frontend                  # nginx looks up the API's address only once
echo RESTORED
)
```
- **No `OK`:** it stopped before touching anything. That backup is missing or cut short: use another.
  The exception is a backup made by v1.0, which had no attachments and so no uploads file: leave out the two
  lines that name `taskflow-uploads`. The API brings that older database up to date when it starts.
- **`OK` but no `RESTORED`:** the app is still stopped. Put right what the last message says and paste the
  block again; it starts from the beginning.
- One `set_config` table and several `setval` tables from psql are normal.

Then check `curl -k https://localhost/api/health` (`curl http://localhost/api/health` on a server without
HTTPS), and open a project's file in the app.

- The database is dumped before the files are archived. A file deleted between the two is listed but
  answers "not found": delete its line.
- Files added since the backup stay on the volume with no row naming them. They do no harm.
- `docker compose down -v` deletes both volumes, the database and the files. Plain `down`, a rebuild and
  `deploy.sh` keep them.

## Troubleshooting

| Symptom | Check |
|---|---|
| Can't SSH | right subnet? `ufw` allows OpenSSH? key pasted correctly in cloud-init? |
| Page times out | lab firewall or VLAN routing; `sudo ufw status` shows 80 and 443 allowed |
| `/api/health` 502 | `docker compose ps`; `docker compose logs api` (usually a wrong DB password in `.env`) |
| `check-llm` fails | see section 5a; the app keeps working without AI |
| Changed DB password, login fails | Postgres reads it only on first start: `ALTER USER` inside the db container, or `docker compose down -v` (wipes data, attached files too) |
