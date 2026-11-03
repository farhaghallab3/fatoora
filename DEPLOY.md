# Deploying Fatoora Connect

This guide takes you from an empty Oracle Cloud server to a running system. Follow the steps in order.
Every command is meant to be copied and pasted. Nothing here needs Docker.

**Your server**

| | |
|---|---|
| Provider | Oracle Cloud Always Free, region `me-jeddah-1` |
| Machine | `VM.Standard.A1.Flex` (ARM64), Ubuntu 24.04 |
| Login | user `ubuntu` |
| Public IP | `207.127.103.224` |
| API address | `https://api.207-127-103-224.sslip.io` |
| Dashboard address | `https://app.207-127-103-224.sslip.io` |
| Code | `https://github.com/farhaghallab3/fatoora` (private) |

`sslip.io` is a free service: a name like `api.207-127-103-224.sslip.io` always points to the IP inside it.
It lets you have HTTPS without buying a domain. You can switch to your own domain later (section 6).

**What runs on the server**

```
Internet -> nginx (ports 80/443)
              |-- app.<domain>  -> the dashboard (static files in frontend/dist)
              '-- api.<domain>  -> gunicorn (Django API)  -> PostgreSQL 16
                                   celery worker + celery beat -> Redis
```

Three services are managed by systemd: `fatoora-gunicorn`, `fatoora-celery-worker`, `fatoora-celery-beat`.

---

## 1. Open ports 80 and 443 in the Oracle console

Oracle blocks all web traffic by default. You must allow it **in the Oracle website** (the script in step 3
handles the firewall *inside* the server, but not this one).

1. Sign in at <https://cloud.oracle.com>. Make sure the region at the top right is **Saudi Arabia West (Jeddah)**.
2. Click the **menu icon** (three lines, top left) -> **Networking** -> **Virtual cloud networks**.
3. Click the name of your VCN (the one your server uses, usually called `vcn-...`).
4. Open the **Security** tab (in some versions it is on the left: **Security Lists**).
5. Click **Default Security List for vcn-...**.
6. Open the **Security rules** tab and click **Add Ingress Rules**.
7. Fill in the first rule:
   - **Stateless**: leave it unchecked
   - **Source Type**: `CIDR`
   - **Source CIDR**: `0.0.0.0/0`
   - **IP Protocol**: `TCP`
   - **Source Port Range**: leave empty
   - **Destination Port Range**: `80`
   - **Description**: `HTTP`
8. Click **+ Another Ingress Rule** and fill in the same, but **Destination Port Range**: `443` and
   **Description**: `HTTPS`.
9. Click **Add Ingress Rules**.

You should now see rules for ports 22, 80 and 443 in the list.

> Can't find it? Another way: **Compute** -> **Instances** -> click your instance -> **Networking** tab ->
> click the **subnet** -> click the **Default Security List** -> **Add Ingress Rules**.

---

## 2. Get the code onto the server

### 2a. On your own computer: push the code to GitHub

Push the project to the private repository `https://github.com/farhaghallab3/fatoora` the way you normally do.
Check on github.com that the folders `deploy/`, `frontend/` and the file `DEPLOY.md` are there.
Check that `.env` is **not** there (it is in `.gitignore`, and must never be pushed).

### 2b. Connect to the server

On your computer (PowerShell, or any terminal), use the SSH key Oracle gave you when you created the server:

```bash
ssh -i path/to/your-oracle-key.key ubuntu@207.127.103.224
```

### 2c. Create the `fatoora` user and a deploy key

The app runs as its own limited user, `fatoora`. The deploy key lets the server read your private repository
(read only). Run on the server:

```bash
sudo apt-get update && sudo apt-get install -y git
sudo useradd --system --shell /bin/bash --home-dir /var/lib/fatoora --create-home fatoora
sudo install -d -o fatoora -g fatoora -m 700 /var/lib/fatoora/.ssh
sudo install -d -o fatoora -g fatoora -m 750 /srv/fatoora-connect
sudo -u fatoora ssh-keygen -t ed25519 -N "" -C "fatoora-server" -f /var/lib/fatoora/.ssh/id_ed25519
sudo -u fatoora sh -c 'ssh-keyscan -t ed25519 github.com >> /var/lib/fatoora/.ssh/known_hosts'
sudo cat /var/lib/fatoora/.ssh/id_ed25519.pub
```

The last command prints one line starting with `ssh-ed25519`. Copy the whole line.

### 2d. Add the key to GitHub

1. Open <https://github.com/farhaghallab3/fatoora> -> **Settings** -> **Deploy keys** -> **Add deploy key**.
2. **Title**: `oracle-server`. **Key**: paste the line you copied.
3. Leave **Allow write access** unchecked. Click **Add key**.

### 2e. Clone the repository

```bash
sudo -u fatoora git clone git@github.com:farhaghallab3/fatoora.git /srv/fatoora-connect
```

(`git@github.com:farhaghallab3/fatoora.git` is the SSH address of the same repository; a deploy key needs the SSH form.)

---

## 3. Install, configure and start

### 3a. Run the setup script (once)

```bash
sudo bash /srv/fatoora-connect/deploy/scripts/setup_server.sh
```

It takes a few minutes. It installs Python, PostgreSQL 16, Redis, nginx, Node 20 and certbot, creates the
database, opens the firewall and installs the services. It is safe to run again.

At the end it prints the **database password and a `DATABASE_URL=` line. It is shown only once. Copy it now.**
(To choose the password yourself: `sudo bash /srv/fatoora-connect/deploy/scripts/setup_server.sh MyPassword123`;
use only letters, digits and `. _ ~ -`.)

### 3b. Fill in the `.env` file

```bash
sudo -u fatoora cp /srv/fatoora-connect/deploy/env.production.example /srv/fatoora-connect/.env
sudo -u fatoora chmod 600 /srv/fatoora-connect/.env
```

Make three secrets (run each, copy the output):

```bash
openssl rand -base64 48 | tr -d '\n'; echo        # -> DJANGO_SECRET_KEY
openssl rand -base64 32 | tr '+/' '-_'             # -> FIELD_ENCRYPTION_KEY
echo "ops-$(openssl rand -hex 6)/"                 # -> DJANGO_ADMIN_URL (your secret admin path)
```

Open the file and fill in the empty values:

```bash
sudo -u fatoora nano /srv/fatoora-connect/.env
```

- `DJANGO_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, `DJANGO_ADMIN_URL`: the three values above.
- `DATABASE_URL`: the line the setup script printed.
- `SALES_WHATSAPP_NUMBER`: your WhatsApp sales number, digits only (example `966501234567`).
- `DOMAIN_API` / `DOMAIN_APP`: already set for your server; leave as they are.

Save in nano with `Ctrl+O`, `Enter`, then `Ctrl+X`.

> **Stop. Do section 7 now**: copy `FIELD_ENCRYPTION_KEY` somewhere safe *off the server* before going on.

### 3c. Deploy the app

```bash
sudo bash /srv/fatoora-connect/deploy/scripts/deploy.sh
```

This builds the Python environment, creates the database tables, builds the dashboard, starts the three services
and checks `/api/health/`. It takes a few minutes the first time. If anything is wrong it stops with a clear
message and the last log lines. When it ends with **"Deploy finished"**, the app is running.

### 3d. Turn on HTTPS

```bash
sudo bash /srv/fatoora-connect/deploy/scripts/issue_https.sh you@example.com
```

Use your real email (Let's Encrypt sends expiry warnings there). Renewal is automatic.
Now check it in a browser: `https://api.207-127-103-224.sslip.io/api/health/` should show
`{"status":"ok",...}`.

> If certbot says **"too many certificates"** or a **rate limit** error: `sslip.io` is shared by many people and
> Let's Encrypt limits it. Wait a few days, or use your own domain (section 6).

---

## 4. First use

### 4a. Create your admin account

```bash
cd /srv/fatoora-connect
sudo -u fatoora env DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python manage.py createsuperuser
```

The admin site is at `https://api.207-127-103-224.sslip.io/<your DJANGO_ADMIN_URL>` (for example
`.../ops-1a2b3c4d5e6f/`). It is not at `/admin/`.

### 4b. Open the dashboard and onboard in `simulation`

1. Open `https://app.207-127-103-224.sslip.io`, click **Register**, create your own company account.
   Choose the **simulation** environment. (`production` needs a paid plan, see 4c.)
2. Follow the **ZATCA onboarding** wizard for an EGS unit. You will need an OTP from the Fatoora portal
   (simulation environment).
3. Create and sign a test invoice and watch it reach ZATCA's simulation.

Only move a company to `production` after the simulation works.

### 4c. Activate a paid plan for a customer (manual, no payment gateway)

New companies start on the free **Sandbox** plan (sandbox + simulation only, 200 signed invoices a month).
When a customer pays you:

1. Open the admin site -> **Billing** -> **Subscriptions** -> click the customer's company.
2. Set **Plan** (Starter, Business or Pro) and **Save**.
3. Back in the list, tick the company, choose the action **Activate for 1 month** (or **1 year**), click **Go**.
   Running the action again extends the period (the new month starts when the old one ends).

The customer can now switch to `production` in the dashboard, and the plan page shows their usage.
When a plan ends, new invoices stop being signed in `production`; invoices that are already signed are
**still sent to ZATCA** (that is a legal duty, the plan never blocks it).

---

## 5. Everyday commands

**Update to the latest code** (after you pushed to GitHub):

```bash
sudo bash /srv/fatoora-connect/deploy/scripts/deploy.sh --pull
```

**See logs** (`-f` = keep following, press `Ctrl+C` to stop):

```bash
sudo journalctl -u fatoora-gunicorn -f          # the API
sudo journalctl -u fatoora-celery-worker -f     # ZATCA submissions and webhooks
sudo journalctl -u fatoora-celery-beat -f       # scheduled jobs
sudo journalctl -u fatoora-gunicorn -n 100 --no-pager   # last 100 lines
sudo tail -n 100 /srv/fatoora-connect/logs/error.log    # errors only (rotating files; journalctl is the complete record)
sudo tail -n 50 /var/log/nginx/error.log
```

**Status, restart, stop:**

```bash
systemctl status fatoora-gunicorn fatoora-celery-worker fatoora-celery-beat
sudo systemctl restart fatoora-gunicorn fatoora-celery-worker fatoora-celery-beat
sudo systemctl restart fatoora-gunicorn         # just the API
sudo systemctl reload nginx
curl -s https://api.207-127-103-224.sslip.io/api/health/
```

**Backups.** A backup runs every night at 03:00 and is kept for 14 days in `/var/backups/fatoora`.

```bash
sudo bash /srv/fatoora-connect/deploy/scripts/backup_db.sh      # make one now
sudo ls -lh /var/backups/fatoora                                # see them
sudo cat /var/log/fatoora-backup.log                            # the cron log
```

Copy backups **off the server** now and then (a dead server takes its own backups with it). From your computer:

```bash
ssh -i path/to/your-oracle-key.key ubuntu@207.127.103.224 "sudo cat /var/backups/fatoora/fatoora_YYYY-MM-DD_HHMMSS.sql.gz" > fatoora-backup.sql.gz
```

Restore (this **replaces** the data in the database; stop the app first):

```bash
sudo systemctl stop fatoora-gunicorn fatoora-celery-worker fatoora-celery-beat
sudo -u postgres dropdb fatoora && sudo -u postgres createdb -O fatoora fatoora
sudo sh -c 'gunzip -c /var/backups/fatoora/fatoora_YYYY-MM-DD_HHMMSS.sql.gz | sudo -u postgres psql -d fatoora'
sudo systemctl start fatoora-gunicorn fatoora-celery-worker fatoora-celery-beat
```

**Common problems**

| Problem | What to check |
|---|---|
| Browser cannot connect at all | Step 1 (Oracle rules for 80/443). Then `sudo iptables -L INPUT -n --line-numbers`: ports 80 and 443 must be listed *before* the REJECT line. |
| `502 Bad Gateway` | The API is down: `systemctl status fatoora-gunicorn` and `journalctl -u fatoora-gunicorn -n 50`. |
| Dashboard loads but shows network errors | `DOMAIN_API` in `.env` was wrong when you built. Fix it, run `deploy.sh` again (the dashboard is built with that address). |
| Login says too many attempts | The login limit is 10 per minute per IP (`AUTH_THROTTLE_RATE` in `.env`). Wait a minute. |
| `deploy.sh` stops at the health check | Read the log lines it prints. Usually a wrong value in `.env` (`DATABASE_URL`, `DJANGO_ADMIN_URL` empty, ...). |

---

## 6. Switching to a real domain later

Example: you buy `fatoora.example`. You will use `api.fatoora.example` and `app.fatoora.example`.

1. At your domain registrar, add two **A records** pointing to `207.127.103.224`: `api` and `app`.
   Wait until `nslookup api.fatoora.example` shows that IP.
2. Edit the `.env` file: change only the two lines
   ```
   DOMAIN_API=api.fatoora.example
   DOMAIN_APP=app.fatoora.example
   ```
   (the allowed hosts, CSRF origins and CORS origin follow from these two. If you set `DJANGO_ALLOWED_HOSTS`,
   `DJANGO_CSRF_TRUSTED_ORIGINS` or `CORS_ALLOWED_ORIGINS` yourself, update them too).
3. Rewrite the nginx site for the new names (this replaces the old file, including the old certificate lines):
   ```bash
   sudo FORCE_NGINX=1 DOMAIN_API=api.fatoora.example DOMAIN_APP=app.fatoora.example \
        bash /srv/fatoora-connect/deploy/scripts/render_nginx.sh
   ```
4. Rebuild the dashboard for the new API address and restart:
   ```bash
   sudo bash /srv/fatoora-connect/deploy/scripts/deploy.sh
   ```
5. Get the certificate for the new names:
   ```bash
   sudo bash /srv/fatoora-connect/deploy/scripts/issue_https.sh you@example.com
   ```
6. Tell your API customers the new API address. Webhook secrets and API keys do not change.

(You can also just edit `server_name` in `/etc/nginx/sites-available/fatoora.conf` by hand instead of step 3.)

---

## 7. ⚠️ BIG WARNING: back up `FIELD_ENCRYPTION_KEY` OFF the server

`FIELD_ENCRYPTION_KEY` in `/srv/fatoora-connect/.env` encrypts **every customer's ZATCA private key and CSID
secret** stored in the database.

- **If you lose this key, all those private keys are lost forever.** There is no way to recover them.
  Every customer would have to onboard again with ZATCA, and invoices could not be signed until they did.
- The nightly database backups **do not contain this key**. A backup without the key is useless.
- If the server dies or is deleted, the key dies with it.

Do this **before you onboard the first customer**:

1. Show the key: `sudo grep '^FIELD_ENCRYPTION_KEY=' /srv/fatoora-connect/.env`
2. Save it in a **password manager** (and a second place, for example a printed copy in a safe).
3. Never put it on GitHub, in email or in chat. Never change it while the system holds data
   (rotation means putting the new key first and the old one after it, comma separated).

Also keep copies of `DJANGO_SECRET_KEY` and the whole `.env` file in the same safe place. Nothing else on the
server is irreplaceable: the code is on GitHub and the data is in the backups.
