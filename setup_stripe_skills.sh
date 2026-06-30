#!/bin/bash
# setup_stripe_skills.sh
# Installs and configures all three official Stripe skills for Calypso
# Run once on the Ionos server after Hermes is installed
set -e

echo "=== [1/4] Install Stripe CLI ==="
curl -fsSL https://packages.stripe.dev/api/security/keypair/stripe-cli-gpg/public | gpg --dearmor | tee /usr/share/keyrings/stripe.gpg > /dev/null
echo "deb [signed-by=/usr/share/keyrings/stripe.gpg] https://packages.stripe.dev/stripe-cli-debian-local stable main" | tee /etc/apt/sources.list.d/stripe.list
apt-get update -qq && apt-get install -y -qq stripe

echo "=== [2/4] Install Stripe Projects plugin ==="
stripe plugin install projects

echo "=== [3/4] Install Node.js (for stripe-link-cli) ==="
curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
apt-get install -y -qq nodejs
npm install -g @stripe/link-cli

echo "=== [4/4] Install Hermes Stripe skills ==="
hermes skills install official/payments/stripe-projects
hermes skills install official/payments/stripe-link-cli
hermes skills install official/payments/mpp-agent

echo ""
echo "=== Setup Webhook via Hermes ==="
echo "Now run this to register the Stripe webhook:"
echo ""
echo "  hermes --profile calypso"
echo "  > Subscribe to Stripe webhook for checkout.session.completed"
echo "    and trigger chadd-deploy skill on each event"
echo ""
echo "=== Stripe Projects Init for Calypso ==="
echo "Then run inside /opt/calypso:"
echo ""
echo "  cd /opt/calypso && stripe projects init"
echo "  stripe projects catalog"
echo ""
echo "Done! All Stripe skills installed."
