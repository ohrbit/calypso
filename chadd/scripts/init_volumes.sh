#!/bin/bash
# init_volumes.sh — Calypso runs this before docker compose up
# Creates all required directories and sets correct ownership

set -e

DATA_ROOT="${DATA_ROOT:-/opt/chadd}"

echo "[CHADD] Creating volume directories at $DATA_ROOT..."

mkdir -p "$DATA_ROOT/influxdb/data"
mkdir -p "$DATA_ROOT/influxdb/config"
mkdir -p "$DATA_ROOT/telegraf"
mkdir -p "$DATA_ROOT/homeassistant/config"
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
cp config/mosquitto.conf       "$DATA_ROOT/mosquitto/config/mosquitto.conf"
cp config/telegraf.conf        "$DATA_ROOT/telegraf/telegraf.conf"
cp -r config/homeassistant/    "$DATA_ROOT/homeassistant/config/"

chown root:root "$DATA_ROOT/telegraf/telegraf.conf"
chmod 644       "$DATA_ROOT/telegraf/telegraf.conf"

echo "[CHADD] Volume init complete. Ready for: docker compose up -d"
