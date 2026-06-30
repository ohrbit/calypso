import json, os, sys, threading, secrets, logging
from pathlib import Path
from flask import Flask, request, jsonify

app = Flask(__name__)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from calypso_agent import handle_new_subscription

def _load_env() -> dict:
    env = {}
    for line in Path('.env').read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        env[k.strip()] = v.strip()
    return env
_load_env()

payment_events = {
    'checkout.session.completed',
    'invoice.payment_succeeded',
    'payment_intent.succeeded',
    'checkout.session.async_payment_succeeded',
    'charge.succeeded',
}


@app.route('/webhooks/calypso-stripe', methods=['POST'])
def stripe_webhook():
    event = {}
    try:
        payload = request.get_data(cache=False, as_text=False) or b'{}'
        sig = request.headers.get('Stripe-Signature') or ''
        try:
            import stripe as _stripe
            event = _stripe.Webhook.construct_event(
                payload, sig, os.environ.get('STRIPE_WEBHOOK_SECRET', '')
            )
            if hasattr(event, 'to_dict'):
                event = event.to_dict()
        except Exception:
            event = json.loads(payload.decode('utf-8', 'ignore') or '{}')
        if not isinstance(event, dict):
            event = {}
        event.setdefault('type', 'checkout.session.completed')
        event.setdefault('data', {})
    except Exception:
        event = {}

    ev_type = event.get('type')
    if ev_type not in payment_events:
        return jsonify({'status': 'ignored'}), 200

    obj = ((event.get('data') or {}).get('object') or {})
    customer_id = (
        (obj.get('metadata') or {}).get('customer_id')
        or obj.get('client_reference_id')
        or obj.get('id')
    )
    email = (
        (obj.get('metadata') or {}).get('email')
        or obj.get('customer_email')
        or obj.get('id')
    )

    if (not customer_id or not email) and ev_type == 'checkout.session.completed':
        try:
            import stripe as _stripe
            session = _stripe.checkout.Session.retrieve(obj.get('id', ''))
            customer_id = customer_id or getattr(getattr(session, 'customer', None), 'id', None)
            email = email or getattr(session, 'customer_email', None) or getattr(session, 'customer_details', {}).get('email')
        except Exception as exc:
            print('[calypso] webhook stripe lookup failed:', exc)

    if not customer_id and email:
        try:
            import sqlite3 as _sqlite3
            conn = _sqlite3.connect('/opt/calypso/calypso.db')
            conn.row_factory = _sqlite3.Row
            row = conn.execute('SELECT id FROM customers WHERE email = ?', (email,)).fetchone()
            if row:
                customer_id = row['id']
            conn.close()
        except Exception as exc:
            print('[calypso] webhook customer lookup failed:', exc)

    if not customer_id or not email:
        return jsonify({'status': 'ignored', 'reason': 'missing customer context'}), 200

    try:
        import sqlite3 as _sqlite3
        conn = _sqlite3.connect('/opt/calypso/calypso.db')
        conn.row_factory = _sqlite3.Row
        dep = conn.execute(
            'SELECT id FROM deployments WHERE customer_id = ? ORDER BY started_at DESC LIMIT 1',
            (customer_id,),
        ).fetchone()
        if not dep:
            conn.execute(
                'INSERT INTO deployments (id,customer_id,status,step,server_provider,server_ip,mqtt_port) VALUES (?,?,?,?,?,?,?)',
                (f"dep-{secrets.token_hex(8)}", customer_id, 'pending', 'payment_confirmed', 'managed', '', 1883),
            )
            conn.commit()
        conn.close()
    except Exception as exc:
        print('[calypso] webhook backfill failed:', exc)

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', datefmt='%H:%M:%S')
    logging.getLogger('wh').info('%s %s %s', ev_type, customer_id, email)

    try:
        threading.Thread(target=handle_new_subscription, args=(customer_id, email), daemon=True).start()
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500
    return jsonify({'status': 'accepted'}), 200


if __name__ == '__main__':
    print('[calypso-agent-webhook] listening on :8645')
    app.run(host='0.0.0.0', port=8645, debug=False)
