#!/usr/bin/env python3
"""
calypso_agent.py
Calypso — Autonomous CHADD Deployment Agent
Triggered by Stripe webhook: payment.succeeded
Flow: Stripe payment → Hetzner VPS → SSH deploy → Customer gets URL
"""

import os, time, secrets, textwrap, paramiko, stripe, io, tarfile, json
from pathlib import Path
from hcloud import Client as HetznerClient
from hcloud.server_types import ServerType
from hcloud.images import Image
from hcloud.ssh_keys import SSHKey

_ENV_PATH = Path("/opt/calypso/.env")
if _ENV_PATH.exists():
    for line in _ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key, value)

# ── Config from environment ──────────────────────────────────────
HETZNER_TOKEN       = os.environ["HETZNER_API_TOKEN"]
STRIPE_SECRET       = os.environ["STRIPE_SECRET"]
STRIPE_WEBHOOK_SECRET = os.environ["STRIPE_WEBHOOK_SECRET"]
DEPLOY_SSH_KEY      = os.environ["CALYPSO_SSH_KEY_NAME"]   # name in Hetzner
REPO_URL            = os.environ.get("CHADD_REPO_URL", "https://github.com/multiply-a1/CHADD_PxPICS")
SERVER_TYPE         = os.environ.get("HETZNER_SERVER_TYPE", "cpx22")
DATACENTER          = os.environ.get("HETZNER_LOCATION", "nbg1")   # Nuremberg

stripe.api_key = STRIPE_SECRET

# ── Credential Generator ─────────────────────────────────────────
def generate_credentials(customer_id: str) -> dict:
    return {
        "DATA_ROOT":         "/opt/chadd",
        "TIMEZONE":          "Europe/Berlin",
        "INFLUX_USER":       "admin",
        "INFLUX_PASSWORD":   secrets.token_urlsafe(24),
        "INFLUX_ORG":        f"chadd-{customer_id}",
        "INFLUX_BUCKET":     "metrics",
        "INFLUX_TOKEN":      secrets.token_urlsafe(48),
        "GRAFANA_USER":      "admin",
        "GRAFANA_PASSWORD":  secrets.token_urlsafe(16),
        "TELEGRAM_TOKEN":    "",   # optional, customer can set later
        "HA_LONG_LIVED_TOKEN": "",  # injected post HA-onboarding
    }

def creds_to_env(creds: dict) -> str:
    return "\n".join(f"{k}={v}" for k, v in creds.items())

# ── Step 1: Provision Hetzner VPS ───────────────────────────────
def provision_vps(customer_id: str) -> tuple[str, str]:
    """Creates VPS, returns (server_ip, server_name)"""
    h = HetznerClient(token=HETZNER_TOKEN)

    server_name = f"chadd-{customer_id[:8]}-{int(time.time())}"
    print(f"[calypso] Provisioning VPS: {server_name} ({SERVER_TYPE} @ {DATACENTER})")

    server_type = h.server_types.get_by_name(SERVER_TYPE)
    if server_type is None:
        raise RuntimeError(
            f"Hetzner server type not found: {SERVER_TYPE!r}; check HETZNER_SERVER_TYPE/.env"
        )
    image = h.images.get_by_name("ubuntu-24.04")
    if image is None:
        raise RuntimeError("Hetzner image not found: ubuntu-24.04")
    location = h.locations.get_by_name(DATACENTER)
    if location is None:
        raise RuntimeError(f"Hetzner location not found: {DATACENTER}")
    ssh_key = h.ssh_keys.get_by_name(DEPLOY_SSH_KEY)
    if ssh_key is None:
        raise RuntimeError(f"Hetzner SSH key not found: {DEPLOY_SSH_KEY}")

    try:
        response = h.servers.create(
            name=server_name,
            server_type=server_type,
            image=image,
            location=location,
            ssh_keys=[ssh_key],
        )
    except Exception as exc:
        raise RuntimeError(f"Hetzner server creation failed: {exc}") from exc

    server = response.server
    # Wait for server to be running, with a hard timeout
    timeout_seconds = int(os.environ.get("PROVISION_TIMEOUT_SECONDS", "1800"))
    deadline = time.time() + timeout_seconds
    while server.status != "running":
        if time.time() > deadline:
            raise TimeoutError(
                f"Server {server.id} did not reach running state within {timeout_seconds}s (last status: {server.status})"
            )
        time.sleep(3)
        server = h.servers.get_by_id(server.id)
        print(f"[calypso] Server status: {server.status}")

    ip = server.public_net.ipv4.ip
    print(f"[calypso] VPS ready: {ip}")
    return ip, server_name

# ── Step 2: Wait for SSH ─────────────────────────────────────────
def wait_for_ssh(ip: str, retries: int = 20, delay: int = 10):
    import socket
    print(f"[calypso] Waiting for SSH on {ip}...")
    for i in range(retries):
        try:
            sock = socket.create_connection((ip, 22), timeout=5)
            sock.close()
            print(f"[calypso] SSH ready after {i * delay}s")
            return
        except (socket.timeout, ConnectionRefusedError):
            time.sleep(delay)
    raise TimeoutError(f"SSH not available on {ip} after {retries * delay}s")
# ── Step 3: Deploy CHADD via SSH upload ───────────────────────────
def deploy_chadd(ip: str, creds: dict):
    """Upload the local chadd package, write .env, init volumes,
    credentials block, then remote-init, then `docker compose up -d`.
    No git clone required.
    """
    print(f"[calypso] Deploying CHADD to {ip}...")

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(ip, username="root", key_filename=os.environ["CALYPSO_SSH_KEY_PATH"])

    env_block = creds_to_env(creds)

    def run(cmd: str, timeout: int = 180):
        print(f"  $ {cmd[:96]}...")
        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode(errors="ignore")
        err = stderr.read().decode(errors="ignore")
        code = stdout.channel.recv_exit_status()
        if code != 0:
            raise RuntimeError(f"Command failed (exit {code}): {cmd}\n{err[-4000:]}")
        return out

    # Upload CHADD package as tar.gz
    run("mkdir -p /opt/chadd && rm -rf /opt/chadd/chadd && mkdir -p /opt/chadd/chadd")
    sftp = ssh.open_sftp()
    remote_tar = "/opt/chadd/chadd.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        base = Path(os.environ.get("CHADD_UPLOAD_SRC", "/opt/calypso/chadd"))
        for path in sorted(base.rglob("*")):
            rel = path.relative_to(base)
            if path.is_dir():
                continue
            data = path.read_bytes()
            info = tarfile.TarInfo(name=str(rel))
            info.size = len(data)
            info.mtime = int(path.stat().st_mtime)
            tar.addfile(info, io.BytesIO(data))
    sftp.putfo(io.BytesIO(buf.getvalue()), remote_tar)
    sftp.close()
    run("tar -C /opt/chadd -xzf /opt/chadd/chadd.tar.gz && mv /opt/chadd/chadd/chadd /opt/chadd/chadd_contents || true")
    run("rm -f /opt/chadd/chadd.tar.gz")

    # Detect compose command: prefer compose plugin, fallback to docker-compose
    compose_bin = run("docker compose version >/dev/null 2>&1 && echo compose || (command -v docker-compose >/dev/null 2>&1 && echo docker-compose || echo missing)").strip()
    if compose_bin == "compose":
        up_cmd = "docker compose up -d"
        down_cmd = "docker compose down || true"
    elif compose_bin == "docker-compose":
        up_cmd = "docker-compose up -d"
        down_cmd = "docker-compose down || true"
    else:
        up_cmd = "docker compose up -d || docker-compose up -d"
        down_cmd = "docker compose down || docker-compose down || true"

    commands = [
        "set -e",
        # System prep
        "export DEBIAN_FRONTEND=noninteractive",
        "apt-get update -qq",
        "apt-get install -y -qq ca-certificates curl gnupg lsb-release docker.io",
        "systemctl enable --now docker",
        # Ensure compose is available: prefer plugin, fallback to static binary
        "docker compose version >/dev/null 2>&1 || (curl -fsSL https://github.com/docker/compose/releases/download/v2.24.7/docker-compose-linux-x86_64 -o /usr/local/bin/docker-compose && chmod +x /usr/local/bin/docker-compose)",
        # Uploaded package path
        "PKG=[ -d /opt/chadd/chadd_contents ] && echo /opt/chadd/chadd_contents || echo /opt/chadd/chadd",
        # Init volumes + patch flows
        "test -d $PKG/scripts && bash $PKG/scripts/init_volumes.sh || true",
        # Write .env
        f"cat > /opt/chadd/.env << 'CALYPSO_EOF'\n{env_block}\nCALYPSO_EOF",
        f"test -f /opt/chadd/chadd/scripts/inject_credentials.py && DATA_ROOT=/opt/chadd python3 /opt/chadd/chadd/scripts/inject_credentials.py || true",
        # Fire it up
        f"cd /opt/chadd && {down_cmd}",
        f"cd /opt/chadd && {up_cmd}",
        # Post-deploy: ensure service volumes + mosquitto config survive compose up
        "docker ps --format '{{.Names}}' | grep -q '^chadd_nodered$' || true",
        "docker ps --format '{{.Names}}' | grep -q '^chadd_grafana$' || true",
        "docker ps --format '{{.Names}}' | grep -q '^chadd_mosquitto$' || true",
        "install -d -m 777 /opt/chadd/nodered/data || true",
        "install -d -m 777 /opt/chadd/grafana/data || true",
        "install -d -m 777 /opt/chadd/mosquitto/config /opt/chadd/mosquitto/data /opt/chadd/mosquitto/log || true",
        "test -f /opt/chadd/mosquitto/config/mosquitto.conf || cat > /opt/chadd/mosquitto/config/mosquitto.conf <<'EOF'\nlistener 1883\nallow_anonymous true\npersistence true\npersistence_location /mosquitto/data\nlog_dest file /mosquitto/log/mosquitto.log\nEOF",
        "chown -R 1000:1000 /opt/chadd/nodered/data",
        "chown -R 472:472 /opt/chadd/grafana/data",
        "docker restart chadd_nodered chadd_grafana chadd_mosquitto >/dev/null 2>&1 || true",
    ]

    for cmd in commands:
        print(f"  $ {cmd[:72]}...")
        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=180)
        exit_code = stdout.channel.recv_exit_status()
        if exit_code != 0:
            err = stderr.read().decode()
            raise RuntimeError(f"Command failed (exit {exit_code}): {cmd}\n{err[-4000:]}")

    ssh.close()
    print(f"[calypso] Deploy complete on {ip}")

# ── Step 4: Notify customer ──────────────────────────────────────
def build_welcome_message(ip: str, creds: dict, customer_email: str) -> dict:
    return {
        "to": customer_email,
        "subject": "Your CHADD Grow instance is ready 🌱",
        "body": textwrap.dedent(f"""
            Your CHADD Grow instance has been deployed!

            🌐 Home Assistant:  http://{ip}:8123
            📊 Grafana:         http://{ip}:3000
            🔧 Node-RED:        http://{ip}:1880
            📡 MQTT Broker:     {ip}:1883

            Grafana login:
              User:     {creds["GRAFANA_USER"]}
              Password: {creds["GRAFANA_PASSWORD"]}

            Please complete Home Assistant onboarding at:
              http://{ip}:8123

            Your MQTT broker is open on port 1883.
            Point your ESP32 sensors to: {ip}

            — Calypso / OHRBIT
        """).strip()
    }

def save_deployment_result(customer_id: str, ip: str, creds: dict):
    import sqlite3
    from pathlib import Path
    DB_PATH = Path("/opt/calypso/calypso.db")
    con = sqlite3.connect(DB_PATH)
    try:
        con.execute(
            """
            INSERT INTO deployments (
                id, customer_id, status, step, server_ip,
                ha_url, grafana_url, nodered_url, mqtt_host, mqtt_port,
                server_provider, hermes_pid, started_at, completed_at, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"dep-{secrets.token_hex(8)}",
                customer_id,
                "pending",
                "ready",
                ip,
                f"http://{ip}:8123",
                f"http://{ip}:3000",
                f"http://{ip}:1880",
                ip,
                1883,
                "hetzner",
                None,
                time.strftime("%Y-%m-%d %H:%M:%S"),
                time.strftime("%Y-%m-%d %H:%M:%S"),
                None,
            ),
        )
        con.commit()
        con.execute(
            "UPDATE customers SET server_ip=? WHERE id=?",
            (ip, customer_id),
        )
        con.commit()
    finally:
        con.close()


# ── Main orchestration ───────────────────────────────────────────
def handle_new_subscription(customer_id: str, customer_email: str):
    """Full autonomous deploy flow triggered by Stripe webhook"""
    print(f"\n[calypso] === New customer: {customer_id} ({customer_email}) ===")

    creds = generate_credentials(customer_id)
    ip, server_name = provision_vps(customer_id)

    wait_for_ssh(ip)
    deploy_chadd(ip, creds)

    welcome = build_welcome_message(ip, creds, customer_email)
    print(f"\n[calypso] === Deploy complete ===")
    print(f"  Server:  {server_name} @ {ip}")
    print(f"  HA:      http://{ip}:8123")
    print(f"  Grafana: http://{ip}:3000  (pw: {creds['GRAFANA_PASSWORD']})")
    print(f"  Email:   {welcome['subject']} → {customer_email}")

    save_deployment_result(customer_id, ip, creds)

    return {"ip": ip, "server": server_name, "credentials": creds, "email": welcome}


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "test":
        handle_new_subscription("test-001", "lee@ohrbit.dev")
    elif len(sys.argv) > 1 and sys.argv[1] == "deploy" and len(sys.argv) >= 4:
        _, _, customer_id, customer_email, *rest = sys.argv
        result = handle_new_subscription(customer_id, customer_email)
        sys.exit(0 if result.get("ip") else 1)
    else:
        print(
            "Usage: python3 calypso_agent.py deploy <customer_id> <customer_email>",
            file=sys.stderr,
        )
        sys.exit(2)
