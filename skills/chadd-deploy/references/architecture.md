# CHADD Architecture Reference

## Stack Services

```
Customer VPS (Hetzner CX22 — 2 vCPU, 4GB RAM)
├── chadd_mosquitto      :1883  MQTT broker
├── chadd_influxdb       :8086  Time-series DB
├── chadd_telegraf              System metrics collector
├── chadd_nodered        :1880  Automation flows
├── chadd_homeassistant  :8123  Dashboard (host network)
└── chadd_grafana        :3000  Analytics
```

## Calypso Server Layout

```
/opt/calypso/
├── calypso_backend_v1.2.py
├── calypso_agent.py
├── .env                         server secrets
├── calypso.db                   SQLite
├── logs/dep-xxxxxxxx.log
└── chadd/
    ├── docker-compose.yml
    ├── .env                     per-customer, written at deploy
    ├── scripts/
    │   ├── init_volumes.sh
    │   └── inject_credentials.py
    └── config/
        ├── mosquitto.conf
        ├── telegraf.conf
        ├── homeassistant/
        └── nodered/
```

## Deployment States

| step | API status | Meaning |
|---|---|---|
| payment_confirmed | provisioning | Stripe webhook received |
| provisioning_server | provisioning | Hetzner API in progress |
| deploying_stack | deploying | Docker compose running |
| starting_services | starting | Containers starting |
| ready | ready | All services up |
