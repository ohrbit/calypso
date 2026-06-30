#!/usr/bin/env python3
"""
calypso_backend.py v2.1
Calypso Backend API — Flask + SQLite
Stripe webhook handled by Hermes webhook-subscriptions skill.
Endpoints: POST /api/register  POST /api/login  GET /api/status  GET /api/logs/<dep_id>
"""

import os, secrets, sqlite3, hashlib, hmac, subprocess
from pathlib import Path
from datetime import datetime, timedelta
from functools import wraps

import stripe
import jwt
from flask import Flask, request, jsonify, g
from flask_cors import CORS

ENV_PATH = Path("/opt/calypso/.env")
if ENV_PATH.exists():
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key, value)

# ── Config ────────────────────────────────────────────────────────
STRIPE_SECRET = os.environ["STRIPE_SECRET"]
STRIPE_PRICE  = os.environ["STRIPE_PRICE_ID"]
JWT_SECRET    = os.environ.get("JWT_SECRET") or secrets.token_hex(32)
DB_PATH       = os.environ.get("DB_PATH", "/opt/calypso/calypso.db")
FRONTEND_URL  = os.environ.get("FRONTEND_URL", "https://calypso-grow-magic.lovable.app")
DEFAULT_URL   = os.environ.get("CALYPSO_DEFAULT_FRONTEND_URL", FRONTEND_URL) or FRONTEND_URL
LOVABLE_URL   = "https://calypso-grow-magic.lovable.app"

def _frontend_url(origin):
    try:
        o = (origin or "").strip()
        if not o:
            return DEFAULT_URL
        if o.lower().startswith(("https://", "http://")):
            return o
    except Exception:
        pass
    return DEFAULT_URL

BASE_URL      = FRONTEND_URL
SERVER_IP     = os.environ.get("SERVER_IP", "")
_CORS_ORIGINS = [BASE_URL]
if SERVER_IP:
    _CORS_ORIGINS.append(f"http://{SERVER_IP}")
_CORS_ORIGINS.extend(["http://localhost", "http://localhost:80"])

stripe.api_key = STRIPE_SECRET
app = Flask(__name__)
CORS(app, origins=_CORS_ORIGINS)

def _trigger_deploy(customer_id: str, customer_email: str):
    try:
        subprocess.Popen(
            [
                "/opt/calypso/venv/bin/python3",
                "/opt/calypso/calypso_agent.py",
                "deploy",
                customer_id,
                customer_email,
            ],
            cwd="/opt/calypso",
            env={**os.environ, "PYTHONPATH": "/opt/calypso"},
        )
    except Exception as exc:
        print(f"[calypso] deploy trigger failed: {exc}", exc_info=True)

# ── DB ────────────────────────────────────────────────────────────
def get_db():
    if "db" not in g:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop("db", None)
    if db: db.close()

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS customers (
            id              TEXT PRIMARY KEY,
            email           TEXT UNIQUE NOT NULL,
            password_hash   TEXT NOT NULL,
            stripe_customer TEXT,
            stripe_session  TEXT,
            provider        TEXT DEFAULT 'managed',
            server_ip       TEXT,
            ssh_user        TEXT DEFAULT 'root',
            ha_enabled      INTEGER DEFAULT 1,
            created_at      TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS deployments (
            id              TEXT PRIMARY KEY,
            customer_id     TEXT NOT NULL,
            status          TEXT DEFAULT 'pending',
            step            TEXT DEFAULT 'payment_confirmed',
            server_ip       TEXT,
            ha_url          TEXT,
            grafana_url     TEXT,
            nodered_url     TEXT,
            mqtt_host       TEXT,
            mqtt_port       INTEGER DEFAULT 1883,
            server_provider TEXT,
            hermes_pid      INTEGER,
            started_at      TEXT DEFAULT (datetime('now')),
            completed_at    TEXT,
            error           TEXT,
            FOREIGN KEY(customer_id) REFERENCES customers(id)
        );
    """)
    conn.commit()
    conn.close()
    print("[calypso] DB initialized")

# ── Auth ──────────────────────────────────────────────────────────
def hash_password(pw):
    salt = secrets.token_hex(16)
    h = hashlib.sha256(f"{salt}{pw}".encode()).hexdigest()
    return f"{salt}:{h}"

def verify_password(pw, stored):
    salt, h = stored.split(":", 1)
    return hmac.compare_digest(hashlib.sha256(f"{salt}{pw}".encode()).hexdigest(), h)

def make_token(customer_id):
    return jwt.encode(
        {"sub": customer_id, "exp": datetime.utcnow() + timedelta(days=30)},
        JWT_SECRET, algorithm="HS256")

def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify({"error": "Unauthorized"}), 401
        try:
            payload = jwt.decode(auth[7:], JWT_SECRET, algorithms=["HS256"])
            g.customer_id = payload["sub"]
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Token expired"}), 401
        except jwt.InvalidTokenError:
            return jsonify({"error": "Invalid token"}), 401
        return f(*args, **kwargs)
    return decorated

# ── POST /api/register ────────────────────────────────────────────
@app.route("/api/register", methods=["POST"])
def register():
    data       = request.get_json() or {}
    email      = data.get("email", "").strip().lower()
    password   = data.get("password", "")
    provider   = data.get("provider", "managed")
    server_ip  = data.get("server_ip", "")
    ssh_user   = data.get("ssh_username", "root")
    ha_enabled = int(data.get("ha_enabled", True))
    session_id = data.get("session_id", "").strip()

    if not email or not password:
        return jsonify({"error": "Email and password required"}), 400

    db = get_db()
    existing = db.execute("SELECT id FROM customers WHERE email=?", (email,)).fetchone()
    if existing:
        return jsonify({"error": "Email already registered"}), 409

    customer_id = f"cust-{secrets.token_hex(8)}"

    # Always create the customer record first.
    db.execute(
        "INSERT INTO customers (id,email,password_hash,provider,server_ip,ssh_user,ha_enabled) VALUES (?,?,?,?,?,?,?)",
        (customer_id, email, hash_password(password), provider, server_ip, ssh_user, ha_enabled),
    )

    if session_id:
        try:
            stripe_session = stripe.checkout.Session.retrieve(
                session_id, expand=["customer"]
            )
        except Exception as e:
            return jsonify({"error": f"Invalid Stripe session: {e}"}), 400

        if getattr(stripe_session, "payment_status", None) != "paid" and getattr(stripe_session, "status", None) != "complete":
            return jsonify({"error": "Checkout session not completed"}), 400

        metadata = getattr(stripe_session, "metadata", None) or {}
        provider   = metadata.get("provider", provider)
        server_ip  = metadata.get("server_ip", server_ip)
        ssh_user   = metadata.get("ssh_user", ssh_user)
        ha_enabled = int(metadata.get("ha_enabled", ha_enabled))
        stripe_customer = getattr(getattr(stripe_session, "customer", None), "id", None)

        # Update with Stripe linkage on paid session
        db.execute(
            "UPDATE customers SET stripe_customer=?, stripe_session=? WHERE id=?",
            (stripe_customer, session_id, customer_id),
        )
        db.execute(
            "INSERT INTO deployments (id,customer_id,status,step,server_provider,server_ip,mqtt_port) VALUES (?,?,?,?,?,?,?)",
            (f"dep-{secrets.token_hex(8)}", customer_id, "pending", "payment_confirmed", provider, server_ip, 1883),
        )
        db.commit()
        _trigger_deploy(customer_id, email)
        return jsonify({"status": "provisioning", "customer_id": customer_id}), 202

    # No Stripe session: return checkout URL so user can pay.
    db.commit()
    try:
        session = stripe.checkout.Session.create(
            mode="subscription",
            payment_method_types=["card"],
            line_items=[{"price": STRIPE_PRICE, "quantity": 1}],
            client_reference_id=customer_id,
            customer_email=email,
            success_url=f"{_frontend_url(request.headers.get('Origin'))}/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{_frontend_url(request.headers.get('Origin'))}/register",
            metadata={
                "provider":   provider,
                "server_ip":  server_ip,
                "ssh_user":   ssh_user,
                "ha_enabled": str(ha_enabled),
            },
        )
    except Exception as e:
        return jsonify({"error": f"Stripe checkout failed: {e}"}), 502

    db.execute(
        "UPDATE customers SET stripe_session=? WHERE id=?",
        (session.id, customer_id),
    )
    db.commit()
    return jsonify({"checkout_url": session.url}), 201

# ── POST /api/login ───────────────────────────────────────────────
@app.route("/api/login", methods=["POST"])
def login():
    data  = request.get_json()
    email = data.get("email", "").strip().lower()
    pw    = data.get("password", "")
    db    = get_db()
    row   = db.execute("SELECT * FROM customers WHERE email=?", (email,)).fetchone()
    if not row or not verify_password(pw, row["password_hash"]):
        return jsonify({"error": "Invalid credentials"}), 401
    return jsonify({"token": make_token(row["id"])}), 200

# ── GET /api/status ───────────────────────────────────────────────
@app.route("/api/status", methods=["GET"])
def status():
    db = get_db()
    auth_header = request.headers.get("Authorization", "")

    customer_id = None
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
            customer_id = payload.get("sub")
        except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
            pass

    if not customer_id:
        return jsonify({"deployment_status": "pending", "services": {}}), 200

    row = db.execute(
        "SELECT id FROM customers WHERE id=? LIMIT 1", (customer_id,)
    ).fetchone()
    if not row:
        return jsonify({"deployment_status": "pending", "services": {}}), 200

    dep = db.execute(
        "SELECT * FROM deployments WHERE customer_id=? AND step NOT IN ('dryrun','registration_received') ORDER BY started_at DESC LIMIT 1",
        (customer_id,),
    ).fetchone()

    if not dep:
        return jsonify({"deployment_status": "pending", "services": {}}), 200

    step_map = {
        "payment_confirmed":   "provisioning",
        "provisioning_server": "provisioning",
        "deploying_stack":     "deploying",
        "starting_services":   "starting",
        "ready":               "ready",
    }

    return jsonify({
        "deployment_status": step_map.get(dep["step"], dep["step"]),
        "services": {
            "ha_url":      dep["ha_url"],
            "grafana_url": dep["grafana_url"],
            "nodered_url": dep["nodered_url"],
            "mqtt_host":   dep["mqtt_host"],
            "mqtt_port":   dep["mqtt_port"],
            "server_ip":   dep["server_ip"],
            "provider":    dep["server_provider"],
        }
    }), 200

# ── GET /api/logs/<dep_id> ────────────────────────────────────────
@app.route("/api/logs/<dep_id>", methods=["GET"])
@require_auth
def get_logs(dep_id):
    log_path = f"/opt/calypso/logs/{dep_id}.log"
    if not os.path.exists(log_path):
        return jsonify({"log": "No log yet"}), 200
    with open(log_path) as f:
        return jsonify({"log": f.read()}), 200

# ── Entrypoint ────────────────────────────────────────────────────
if __name__ == "__main__":
    os.makedirs("/opt/calypso/logs", exist_ok=True)
    init_db()
    print("[calypso v2.1] Backend starting on :5000")
    app.run(host="0.0.0.0", port=5000, debug=False)
