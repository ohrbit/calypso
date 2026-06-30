# Calypso

**Calypso** is the managed CHADD Grow platform backend.  
It handles customer registration, Stripe checkout, autonomous Hetzner VPS provisioning, and dashboard state — so a new customer goes from sign-up to a running Home Assistant / Grafana / Node-RED / MQTT stack in minutes.

---

## Table of contents

1. [What Calypso does](#what-calypso-does)
2. [Architecture overview](#architecture-overview)
3. [Repository layout](#repository-layout)
4. [Prerequisites](#prerequisites)
5. [Installation](#installation)
6. [Configuration](#configuration)
7. [Running the services](#running-the-services)
8. [API reference](#api-reference)
9. [Provisioning flow](#provisioning-flow)
10. [Deploying customer stacks (CHADD)](#deploying-customer-stacks-chadd)
11. [Nginx / reverse proxy](#nginx--reverse-proxy)
12. [Troubleshooting](#troubleshooting)
13. [Security](#security)
14. [License](#license)

---

## What Calypso does

- Registers customers and creates Stripe Checkout sessions.
- Maps Stripe `checkout.session.completed` events to deployments (backfill + 3 customer-id fallbacks).
- Provisions Hetzner VPS instances via `hcloud`.
- Uploads the local CHADD package, writes `.env`, initialises volumes, and brings the stack up with Docker Compose.
- Exposes a dashboard-status API consumed by the web frontend.
- Runs the agent webhook on a dedicated port, fully decoupled from the deploy path.

---

## Architecture overview

```
Customer browser
      │
      ▼
Nginx (:80)
  ├─ /api/*        → calypso_backend(:5000)
  └─ /webhooks/    → agent_webhook(:8645)
```

- **calypso_backend.py** — Flask API that serves registration, login, deployment status and logs.
- **agent_webhook.py** — Stripe webhook handler that triggers deployment in a daemon thread; never blocks the HTTP response.
- **calypso_agent.py** — Autonomous deploy agent that provisions Hetzner VPS and deploys the CHADD stack.
- **Frontend** — Static HTML/CSS/JS under `frontend/` that consumes `/api/login` and `/api/status`.

---

## Repository layout

```
/opt/calypso/
├── calypso_backend.py       # Flask backend
├── agent_webhook.py         # Stripe webhook handler
├── calypso_agent.py         # Hetzner VPS + CHADD deploy agent
├── calypso.db               # SQLite database (customers + deployments)
├── .env                     # Credentials and feature flags
├── frontend/
│   ├── index.html
│   ├── login.html
│   ├── dashboard.html
│   ├── success.html
│   ├── style.css
│   ├── api.js
│   └── favicon.ico
├── chadd/
│   ├── docker-compose.yml   # Customer stack definition
│   ├── config/
│   │   └── mosquitto.conf   # MQTT broker default config
│   ├── scripts/
│   │   └── init_volumes.sh  # Volume ownership + permissions
│   ├── env.template
│   └── gitignore
├── logs/
│   ├── backend.log
│   ├── backend-restart.log
│   ├── agent_webhook.log
│   └── calypso_agent_5001.log
├── skills/
│   └── skills_sh.json
├── venv/                    # Python virtual environment
├── setup_calypso_server.sh
├── setup_hermes_webhook.sh
└── setup_stripe_skills.sh
```

---

## Prerequisites

- Debian 13 (or Ubuntu 22.04+)
- Python 3.11+
- Hetzner Cloud account with SSH key registered
- Stripe account with webhook secret
- Nginx
- Docker + Docker Compose plugin on customer VPS targets

---

## Installation

### 1. Clone the repository

Place the repo at `/opt/calypso` (or clone into the chosen path).

```bash
sudo mkdir -p /opt/calypso
sudo chown -R "$USER":"$USER" /opt/calypso
git clone <REPO_URL> /opt/calypso
```

### 2. Create and activate the virtualenv

```bash
python3 -m venv /opt/calypso/venv
source /opt/calypso/venv/bin/activate
pip install -r /opt/calypso/requirements.txt
```

### 3. Configure the environment

```bash
cp /opt/calypso/.env.example /opt/calypso/.env   # create from template if needed
nano /opt/calypso/.env
```

Minimum `.env` values:

```env
STRIPE_SECRET=<your-stripe-secret>
STRIPE_PRICE_ID=<stripe-price-id>
STRIPE_WEBHOOK_SECRET=<stripe-webhook-secret>
HETZNER_API_TOKEN=<hetzner-cloud-token>
HETZNER_SERVER_TYPE=cpx22
HETZNER_LOCATION=nbg1
CALYPSO_SSH_KEY_NAME=<hetzner-ssh-key-name>
CALYPSO_SSH_KEY_PATH=/root/.ssh/calypso_rsa
CHADD_REPO_URL=https://github.com/multiply-a1/CHADD_PxPICS
JWT_SECRET=<random-32+ char string>
```

### 4. Initialise the database

The database is created automatically on first backend boot. You can also initialise it manually:

```bash
/opt/calypso/venv/bin/python3 -c "from calypso_backend import init_db; init_db()"
```

---

## Configuration

All configuration lives in `/opt/calypso/.env`.  
Key variables:

| Variable | Purpose |
|----------|---------|
| `STRIPE_SECRET` | Stripe secret key (live or test) |
| `STRIPE_PRICE_ID` | Checkout price ID |
| `STRIPE_WEBHOOK_SECRET` | Webhook signing secret |
| `HETZNER_API_TOKEN` | Hetzner Cloud API token |
| `HETZNER_SERVER_TYPE` | Hetzner server type (e.g. `cpx22`) |
| `HETZNER_LOCATION` | Hetzner datacenter code (e.g. `nbg1`) |
| `CALYPSO_SSH_KEY_NAME` | SSH key name registered in Hetzner |
| `CALYPSO_SSH_KEY_PATH` | Local path to the SSH private key |
| `CHADD_REPO_URL` | CHADD package source (tarball or repo) |
| `JWT_SECRET` | Stable JWT signing secret; changing this invalidates all existing tokens |

### Frontend URLs

These control where the Stripe Checkout success/cancel pages point back to:

- `FRONTEND_URL`
- `CALYPSO_DEFAULT_FRONTEND_URL`
- `SERVER_IP` (also added to CORS origins)

---

## Running the services

### Backend

```bash
/opt/calypso/venv/bin/python3 /opt/calypso/calypso_backend.py
```

### Agent webhook

```bash
/opt/calypso/venv/bin/python3 /opt/calypso/agent_webhook.py
```

### Nginx

Authoritative config:

```
/etc/nginx/sites-available/calypso
```

Local source of truth:

```
/opt/calypso/frontend_nginx.conf
```

Apply changes:

```bash
sudo cp /opt/calypso/frontend_nginx.conf /etc/nginx/sites-available/calypso
sudo nginx -t && sudo systemctl reload nginx
```

### Recommended systemd units

The repo ships with a service template:

```
/opt/calypso/calypso-gateway_systemd.service
```

---

## API reference

### `POST /api/register`

Register a new customer and create a Stripe Checkout session.

**Request body (without Stripe session):**

```json
{
  "email": "user@example.com",
  "password": "secret",
  "provider": "managed",
  "server_ip": "",
  "ssh_username": "root",
  "ha_enabled": true
}
```

**Request body (with Stripe session):**

```json
{
  "email": "user@example.com",
  "password": "secret",
  "session_id": "cs_test_...",
  "provider": "managed",
  "server_ip": "",
  "ssh_username": "root",
  "ha_enabled": true,
  "ha_token": "...",
  "grafana_password": "..."
}
```

**Responses:**
- `201` with `{ "checkout_url": "..." }`
- `202` with `{ "status": "provisioning", "customer_id": "..." }`
- `400` if Stripe session invalid or Checkout not completed
- `409` if email already exists

---

### `POST /api/login`

Issue a JWT for the customer.

**Request body:**

```json
{
  "email": "user@example.com",
  "password": "secret"
}
```

**Responses:**
- `200` with `{ "token": "<jwt>" }`
- `401` on bad credentials

---

### `GET /api/status`

Return deployment status for the authenticated customer.

**Headers:**

```
Authorization: Bearer <token>
```

**Success response:**

```json
{
  "deployment_status": "ready",
  "services": {
    "ha_url": "http://203.0.113.10:8123",
    "grafana_url": "http://203.0.113.10:3000",
    "nodered_url": "http://203.0.113.10:1880",
    "mqtt_host": "203.0.113.10",
    "mqtt_port": 1883,
    "server_ip": "203.0.113.10",
    "provider": "managed"
  }
}
```

Possible `deployment_status` values:

- `provisioning`
- `deploying`
- `starting`
- `ready`

---

### `GET /api/logs/<dep_id>`

Return logs for a specific deployment record.

---

## Provisioning flow

1. Customer signs up and pays via Stripe Checkout.
2. `agent_webhook.py` handles `checkout.session.completed`.
3. Deployment record is created or backfilled from the event.
4. `calypso_agent.py deploy <customer_id> <email>` is started in a background thread.
5. Agent:
   - Provisions a Hetzner VPS (`cpx22`, `nbg1` by default).
   - Waits for SSH.
   - Uploads the CHADD package as a tarball.
   - Writes `/opt/chadd/.env` with generated credentials.
   - Runs `init_volumes.sh` to fix volume ownership.
   - Runs `docker compose down && docker compose up -d`.
   - Runs a post-deploy hook to ensure volumes + `mosquitto.conf` are correct and restarts affected containers.
6. Deployment record is updated with service URLs.

---

## Deploying customer stacks (CHADD)

The CHADD stack runs on the customer VPS:

- Home Assistant
- Grafana
- Node-RED
- Mosquitto
- InfluxDB

### Volume and permission initialisation

`chadd/scripts/init_volumes.sh` must be executed on the customer VPS before `docker compose up`.

The deploy agent runs the script automatically:

```bash
test -d $PKG/scripts && bash $PKG/scripts/init_volumes.sh || true
```

### Required container user IDs

| Service | UID:GID |
|---------|---------|
| Node-RED | `1000:1000` |
| Grafana | `472:472` |
| Mosquitto | `1883:1883` |

The post-deploy hook enforces these owners and recreates `/opt/chadd/mosquitto/config/mosquitto.conf` when missing.

---

## Nginx / reverse proxy

The authoritative site config is at:

```
/etc/nginx/sites-available/calypso
```

The local file to edit is:

```
/opt/calypso/frontend_nginx.conf
```

Apply:

```bash
sudo cp /opt/calypso/frontend_nginx.conf /etc/nginx/sites-available/calypso
sudo nginx -t && sudo systemctl reload nginx
```

Routing rules:

| Path | Destination |
|------|--------------|
| `/api/*` | `http://127.0.0.1:5000` |
| `/webhooks/calypso-stripe` | `http://127.0.0.1:8645` |
| `/` | `frontend/` static files |

---

## Troubleshooting

### Dashboard shows `waiting for payment` after successful payment

The deploy succeeded, but `customers.server_ip` is empty in SQLite.  
Run:

```bash
/opt/calypso/venv/bin/python3 -c "
import sqlite3, sys
conn = sqlite3.connect('/opt/calypso/calypso.db')
cust = conn.execute('SELECT id FROM customers WHERE email=?', (sys.argv[1],)).fetchone()
dep = conn.execute('SELECT server_ip FROM deployments WHERE customer_id=? ORDER BY started_at DESC LIMIT 1', (cust[0],)).fetchone()
conn.execute('UPDATE customers SET server_ip=? WHERE id=?', (dep[0], cust[0]))
conn.commit()
print('Synced', sys.argv[1], '->', dep[0])
" user@example.com
```

### Node-RED / Grafana not reachable after deploy

Cause: volume permissions reset by `docker compose up` or missing `mosquitto.conf`.

Quick repair on the customer VPS:

```bash
chmod -R 777 /opt/chadd/nodered/data /opt/chadd/mosquitto /opt/chadd/grafana
docker restart chadd_nodered chadd_grafana chadd_mosquitto
```

Permanent fix: make sure the deploy agent runs the post-deploy hook (see `calypso_agent.py`).

### Webhook hangs and blocks subsequent events

Check whether `agent_webhook.py` is running and bound to the correct port:

```bash
pgrep -af 'agent_webhook.py'
ss -ltnp | grep ':8645'
```

Restart:

```bash
pkill -f agent_webhook.py
/opt/calypso/venv/bin/python3 /opt/calypso/agent_webhook.py
```

### Deploy loop / hanging `server.status == "running"`

The agent has a hard timeout (`PROVISION_TIMEOUT_SECONDS`, default `1800`). If the server never enters `running`, the agent aborts instead of looping forever.

### `api/status` returns `pending` even after reload

Missing or changed `JWT_SECRET` invalidates tokens after every restart. Keep `JWT_SECRET` stable in `.env`.

### InfluxDB dashboard missing in the frontend

InfluxDB is deployed as part of the CHADD stack on port `8086` and is **not** exposed on the dashboard page. It is reachable directly on `<server_ip>:8086`.

---

## Security

- `.env` must never be committed. The file contains API tokens and JWT secrets.
- The SQLite database (`calypso.db`) contains password hashes and should be protected with filesystem permissions.
- Stripe events must be verified using `STRIPE_WEBHOOK_SECRET`.
- JWT tokens expire after 30 days.
- Customer VPS access is done over SSH using a Hetzner-registered key.

---

## License

Proprietary — © Calypso / OHRBIT
