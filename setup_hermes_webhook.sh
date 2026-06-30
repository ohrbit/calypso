#!/bin/bash
# setup_hermes_webhook.sh v1.1
# Configures Hermes webhook for Stripe → chadd-deploy
set -e

source /opt/calypso/.env

HERMES_CONFIG="${HOME}/.hermes/config.yaml"

echo "=== [1/3] Enable Hermes gateway ==="
# Add webhook section to hermes config if not present
if grep -q "webhook:" "$HERMES_CONFIG" 2>/dev/null; then
  echo "Webhook already configured in $HERMES_CONFIG — skipping"
else
  cat >> "$HERMES_CONFIG" << EOF

platforms:
  webhook:
    enabled: true
    extra:
      port: 8644
      secret: "${STRIPE_WEBHOOK_SECRET}"
      routes:
        calypso-stripe:
          events: ["checkout.session.completed"]
          secret: "${STRIPE_WEBHOOK_SECRET}"
          prompt: |
            A new Calypso customer has paid. Deploy their CHADD Grow stack now.

            customer_id: {data.object.client_reference_id}
            provider:    {data.object.metadata.provider}
            server_ip:   {data.object.metadata.server_ip}
            ha_enabled:  {data.object.metadata.ha_enabled}
            dep_id:      dep-{data.object.id}

            Steps:
            1. Insert a new row into /opt/calypso/calypso.db deployments table with
               status='deploying', step='payment_confirmed'
            2. Run: cd /opt/calypso && python3 calypso_agent.py
            3. Write DEPLOY_COMPLETE result back to DB
          skills:
            - chadd-deploy
          deliver: log
EOF
  echo "Webhook config written to $HERMES_CONFIG"
fi

echo "=== [2/3] Open port 8644 ==="
ufw allow 8644
echo "Port 8644 open"

echo "=== [3/3] Start Hermes gateway ==="
echo "Run this in a tmux/screen session to keep it alive:"
echo ""
echo "  hermes --profile calypso gateway run"
echo ""
echo "=== Stripe webhook URL ==="
echo "  http://$(curl -s ifconfig.me):8644/webhooks/calypso-stripe"
echo ""
echo "Enter this URL in Stripe Dashboard:"
echo "  Developers → Webhooks → Add endpoint"
echo "  Event: checkout.session.completed"
