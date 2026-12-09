# VPS Deployment & Reverse Proxy Guide

## Port Allocation
- `127.0.0.1:8765`: existing `http_only-sandbox-bridge` (untouched)
- `127.0.0.1:8766`: `gemini-web-mutiagent` (`/swarm/*` and `/board`)

## 1. Prepare Bridge Card (Optional but Recommended)
Copy `docs/bridge_card.example.md` to `<REPO_DIR>/data/bridge_card.md`, fill in your `http_only-sandbox-bridge` URL, Bearer token, and target node IDs, then lock permissions:
```bash
mkdir -p /opt/gemini-web-mutiagent/data
cp docs/bridge_card.example.md /opt/gemini-web-mutiagent/data/bridge_card.md
chmod 600 /opt/gemini-web-mutiagent/data/bridge_card.md
```

## 2. Caddy Configuration (`/etc/caddy/Caddyfile`)

Mount `/swarm*` and `/board*` inside your existing bridge site block while keeping all other paths proxied to `127.0.0.1:8765`:

```caddy
bridge.example.com:2087 {
    tls /etc/caddy/caddy.crt /etc/caddy/caddy.key

    handle /swarm* {
        reverse_proxy 127.0.0.1:8766 {
            flush_interval -1
        }
    }

    handle /board* {
        reverse_proxy 127.0.0.1:8766 {
            flush_interval -1
        }
    }

    handle {
        reverse_proxy 127.0.0.1:8765 {
            flush_interval -1
        }
    }
}
```

Validate and reload:
```bash
caddy validate --config /etc/caddy/Caddyfile
systemctl reload caddy
```

## 3. Systemd Service (`/etc/systemd/system/gemini-swarm.service`)

```ini
[Unit]
Description=gemini-web-mutiagent Swarm State Machine Server
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/gemini-web-mutiagent
ExecStart=/usr/bin/python3 /opt/gemini-web-mutiagent/server/swarm_server.py \
  --host 127.0.0.1 \
  --port 8766 \
  --data-dir /opt/gemini-web-mutiagent/data \
  --public-url https://bridge.example.com:2087 \
  --bridge-card-file /opt/gemini-web-mutiagent/data/bridge_card.md
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Enable and start:
```bash
systemctl daemon-reload
systemctl enable --now gemini-swarm
systemctl status gemini-swarm --no-pager
```

## Token Location
If `--token` / `SWARM_TOKEN` is not explicitly set, a 48-char hex token is auto-generated on first boot at:
`<REPO_DIR>/data/swarm_token` (`chmod 600`).

## Quick Verification (`curl`)

```bash
BASE="https://bridge.example.com:2087"
TOKEN="$(cat /opt/gemini-web-mutiagent/data/swarm_token)"

# 1. Public health check
curl -sS "$BASE/swarm/health"

# 2. Dispatch a task
curl -sS -X POST "$BASE/swarm/dispatch" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"role":"explorer","spec":"Verify state machine"}'

# 3. Poll pending spawns
curl -sS "$BASE/swarm/pending_spawns" -H "Authorization: Bearer $TOKEN"
```
