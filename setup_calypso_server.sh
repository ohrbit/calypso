#!/bin/bash
# setup_calypso_server.sh
# Run this ONCE on a fresh Ubuntu 24.04 server as root
set -e

echo "=== [1/6] System update ==="
apt-get update -qq && apt-get install -y -qq python3-pip python3-venv git ufw

echo "=== [2/6] Create calypso user & dirs ==="
mkdir -p /opt/calypso
cd /opt/calypso

echo "=== [3/6] Python venv ==="
python3 -m venv venv
source venv/bin/activate
pip install -q -r requirements.txt

echo "=== [4/6] SSH key for Hetzner deployments ==="
if [ ! -f /root/.ssh/calypso_rsa ]; then
  ssh-keygen -t ed25519 -f /root/.ssh/calypso_rsa -N ""
  echo ""
  echo ">>> Upload this public key to Hetzner Cloud Console as 'calypso-deploy':"
  echo ">>> https://console.hetzner.cloud → Security → SSH Keys"
  echo ""
  cat /root/.ssh/calypso_rsa.pub
  echo ""
  read -p "Press ENTER once you've added the key to Hetzner..."
fi

echo "=== [5/6] Firewall ==="
ufw allow 22
ufw allow 5000
ufw --force enable

echo "=== [6/6] Systemd service ==="
cat > /etc/systemd/system/calypso.service << EOF
[Unit]
Description=Calypso Backend API
After=network.target

[Service]
WorkingDirectory=/opt/calypso
EnvironmentFile=/opt/calypso/.env
ExecStart=/opt/calypso/venv/bin/python3 calypso_backend.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable calypso
systemctl start calypso

echo ""
echo "=== Calypso is running! ==="
echo "Backend: http://$(curl -s ifconfig.me):5000"
echo ""
echo "Next: set VITE_API_URL in Lovable to http://$(curl -s ifconfig.me):5000"
