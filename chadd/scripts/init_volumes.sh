#!/bin/bash
# init_volumes.sh — Calypso runs this before docker compose up
set -e

DATA_ROOT="${DATA_ROOT:-/opt/chadd}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${REPO_ROOT:-/opt/chadd}"

echo "[CHADD] Creating volume directories at $DATA_ROOT..."

mkdir -p "$DATA_ROOT/influxdb/data"
mkdir -p "$DATA_ROOT/influxdb/config"
mkdir -p "$DATA_ROOT/telegraf"
mkdir -p "$DATA_ROOT/homeassistant/config/packages"
mkdir -p "$DATA_ROOT/nodered/data"
mkdir -p "$DATA_ROOT/mosquitto/config"
mkdir -p "$DATA_ROOT/mosquitto/data"
mkdir -p "$DATA_ROOT/mosquitto/log"
mkdir -p "$DATA_ROOT/grafana/data"
mkdir -p "$DATA_ROOT/grafana/provisioning"

echo "[CHADD] Setting ownership..."
chown -R 1000:1000 "$DATA_ROOT/influxdb"
chown -R 1000:1000 "$DATA_ROOT/nodered/data"
chown -R 1883:1883 "$DATA_ROOT/mosquitto/config"
chown -R 1883:1883 "$DATA_ROOT/mosquitto/data"
chown -R 1883:1883 "$DATA_ROOT/mosquitto/log"
chown -R 472:472   "$DATA_ROOT/grafana"

echo "[CHADD] Copying config files..."

# Mosquitto
cp "$REPO_ROOT/config/mosquitto.conf" "$DATA_ROOT/mosquitto/config/mosquitto.conf"
chown root:root "$DATA_ROOT/mosquitto/config/mosquitto.conf"

# Telegraf
cp "$REPO_ROOT/config/telegraf.conf" "$DATA_ROOT/telegraf/telegraf.conf"
chown root:root "$DATA_ROOT/telegraf/telegraf.conf"
chmod 644       "$DATA_ROOT/telegraf/telegraf.conf"

# Home Assistant
cp "$REPO_ROOT/config/homeassistant/ha_configuration.yaml" "$DATA_ROOT/homeassistant/config/configuration.yaml"
cp -r "$REPO_ROOT/config/homeassistant/packages/." "$DATA_ROOT/homeassistant/config/packages/"

# Lovelace dashboard
cp "$REPO_ROOT/config/homeassistant/ui-lovelace.yaml" "$DATA_ROOT/homeassistant/config/ui-lovelace.yaml"

# Node-RED package.json (triggers auto-install of addons on first start)
cp "$REPO_ROOT/config/nodered/package.json" "$DATA_ROOT/nodered/data/package.json"
chown -R 1000:1000 "$DATA_ROOT/nodered/data"

echo "[CHADD] Volume init complete. Ready for: python3 scripts/inject_credentials.py"
