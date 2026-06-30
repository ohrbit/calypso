---
name: chadd-deploy
description: >
  Deploy a full CHADD Grow stack for a new Calypso customer.
  Triggered automatically by Hermes webhook-subscriptions when a
  Stripe checkout.session.completed event is received.
  Provisions a Hetzner VPS (or customer server), deploys Home Assistant,
  Node-RED, InfluxDB, Mosquitto, Grafana and Telegraf via Docker Compose,
  and returns the customer's service URLs.
version: 0.3.0
author: OHRBIT
platforms: [linux]
metadata:
  hermes:
    tags: [calypso, chadd, hetzner, docker, homeassistant, iot, hydroponics, deployment, devops, stripe]
    category: devops
    requires_toolsets: [terminal]
    related_skills: [stripe-projects, webhook-subscriptions, mpp-agent]
    config:
      - key: chadd.calypso_root
        description: "Absolute path to the Calypso repo on this server"
        default: "/opt/calypso"
        prompt: "Path to your calypso repo root"
      - key: chadd.hetzner_server_type
        description: "Hetzner server type to provision for customers"
        default: "cx22"
        prompt: "Hetzner server type (cx22 for demo, cx32 for production)"
required_environment_variables:
  - name: HETZNER_API_TOKEN
    prompt: "Hetzner Cloud API token (read+write)"
    help: "https://console.hetzner.cloud → Security → API Tokens"
    required_for: provisioning new customer servers
  - name: INFLUX_TOKEN
    prompt: "InfluxDB admin token for the customer stack"
    required_for: stack credentials injection
  - name: GRAFANA_PASSWORD
    prompt: "Grafana admin password for the customer stack"
    required_for: stack credentials injection
  - name: STRIPE_SECRET_KEY
    prompt: "Stripe secret key (sk_test_... or sk_live_...)"
    required_for: Stripe Projects provisioning
---

# CHADD Deploy

## Trigger
This skill is invoked automatically by the `webhook-subscriptions` skill
when Stripe fires a `checkout.session.completed` event.
It can also be called manually for testing:
```
Deploy CHADD for customer cust-abc123, provider managed, ha_enabled 1, dep_id dep-99887766
```

## Inputs

| Variable | Example | Required |
|---|---|---|
| `customer_id` | `cust-abc123ef` | yes |
| `dep_id` | `dep-99887766` | yes |
| `provider` | `managed` or `own` | yes |
| `server_ip` | `1.2.3.4` | only if provider=own |
| `ha_enabled` | `1` or `0` | optional, default 1 |

## Procedure

### Step 1 — Verify environment
```bash
cd /opt/calypso && grep -E 'HETZNER|INFLUX|GRAFANA|CALYPSO_SSH|STRIPE' .env
```
All keys must be non-empty. If any is missing: stop and report which key.

### Step 2 — Run deploy script
```bash
cd /opt/calypso && python3 calypso_agent.py
```
Handles: Hetzner provisioning, SSH wait loop, volume init,
credential injection, `docker compose up -d`.
Expected runtime: 3-6 minutes.

### Step 3 — Confirm containers are running
Wait 60 seconds after Step 2, then:
```bash
bash /opt/calypso/chadd/scripts/check_containers.sh {server_ip}
```
All six must show `Up`: chadd_mosquitto, chadd_influxdb, chadd_nodered,
chadd_homeassistant, chadd_grafana, chadd_telegraf.

### Step 4 — Write result to DB
```python
import sqlite3
db = sqlite3.connect('/opt/calypso/calypso.db')
db.execute(
    'UPDATE deployments SET status=?, step=?, server_ip=?, ha_url=?,'
    ' grafana_url=?, nodered_url=?, mqtt_host=?, completed_at=datetime("now") WHERE id=?',
    ('ready','ready', ip, f'http://{ip}:8123', f'http://{ip}:3000',
     f'http://{ip}:1880', ip, dep_id))
db.commit()
```

Return this block:
```
DEPLOY_COMPLETE
customer_id: {customer_id}
dep_id:      {dep_id}
server_ip:   {ip}
ha_url:      http://{ip}:8123
grafana_url: http://{ip}:3000
nodered_url: http://{ip}:1880
mqtt_host:   {ip}
mqtt_port:   1883
```

## Pitfalls

| Symptom | Fix |
|---|---|
| `HETZNER_API_TOKEN missing` | Edit `/opt/calypso/.env`, restart calypso service |
| SSH refused after 10 retries | Server still booting — wait 30s and retry |
| `docker compose: command not found` | `apt install docker-compose-plugin` on target VPS |
| `chadd_influxdb` not Up | Healthcheck takes up to 60s — wait and recheck |
| `flows.json not found` | Check `/opt/calypso/logs/{dep_id}.log` |
| Wrong working dir errors | Always `cd /opt/calypso` before running scripts |

## Verification
1. All 6 containers `Up` on customer VPS
2. `http://{ip}:8123` HTTP 200 (Home Assistant onboarding)
3. `http://{ip}:3000` HTTP 200 (Grafana login)
4. DB row for `dep_id` has `status='ready'`