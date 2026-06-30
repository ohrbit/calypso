#!/usr/bin/env python3
"""
inject_credentials.py
Calypso runs this after cloning the repo and before docker compose up.
Patches flows.json and ha configuration with per-customer credentials.
Usage: python3 inject_credentials.py
Reads from environment variables (set in .env)
"""

import json, os, re, sys

DATA_ROOT    = os.environ.get("DATA_ROOT", "/opt/calypso/chadd")
INFLUX_TOKEN = os.environ.get("INFLUX_TOKEN", "")
INFLUX_ORG   = os.environ.get("INFLUX_ORG", "chadd-org")
INFLUX_BUCKET= os.environ.get("INFLUX_BUCKET", "metrics")
HA_TOKEN     = os.environ.get("HA_LONG_LIVED_TOKEN", "")   # generated post HA-onboarding
TG_TOKEN     = os.environ.get("TELEGRAM_TOKEN", "")

FLOWS_SRC  = "/opt/calypso/chadd/config/nodered/flows.json"
FLOWS_DEST = f"{DATA_ROOT}/nodered/data/flows.json"

print(f"[inject] Patching Node-RED flows: {FLOWS_SRC} → {FLOWS_DEST}")

with open(FLOWS_SRC) as f:
    flows = json.load(f)

for node in flows:
    ntype = node.get("type", "")

    # 1. MQTT broker: replace hardcoded Pi IP with container name
    if ntype == "mqtt-broker":
        old = node.get("broker")
        node["broker"] = "chadd_mosquitto"
        print(f"  [mqtt-broker] {old} → chadd_mosquitto")

    # 2. Home Assistant server node: point to localhost (HA uses host network)
    if ntype == "server":   # node-red-contrib-home-assistant-websocket
        old = node.get("baseUrl", node.get("name"))
        node["baseUrl"] = "http://localhost:8123"
        node["name"]    = "CHADD Home Assistant"
        if HA_TOKEN:
            node["access_token"] = HA_TOKEN
        print(f"  [ha-server] {old} → http://localhost:8123")

    # 3. InfluxDB nodes: patch server/url
    if ntype == "influxdb":
        old = node.get("url", node.get("host"))
        node["url"]  = "http://chadd_influxdb:8086"
        node["token"] = INFLUX_TOKEN
        node["org"]   = INFLUX_ORG
        print(f"  [influxdb] {old} → http://chadd_influxdb:8086")

    # 4. Telegram bot token
    if ntype == "telegram-credentials" and TG_TOKEN:
        node["token"] = TG_TOKEN
        print(f"  [telegram] token injected")

with open(FLOWS_DEST, "w") as f:
    json.dump(flows, f, indent=2)

print(f"[inject] flows.json written to {FLOWS_DEST}")
print("[inject] Done. Run: docker compose up -d")
