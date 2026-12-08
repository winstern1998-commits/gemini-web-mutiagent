# VPS Deployment & Caddy Reverse Proxy Guide

## Port Allocation
- `127.0.0.1:8765`: existing `http_only-sandbox-bridge` (untouched)
- `127.0.0.1:8766`: `gemini-web-mutiagent` (`/swarm/*` and `/board`)

## Caddy Configuration (`/etc/caddy/Caddyfile`)

Mount `/swarm*` and `/board*` inside the existing `bridge.winstern.uk:2087` site block while keeping all other paths proxied to `127.0.0.1:8765`:

```caddy
bridge.winstern.uk:2087 {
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

## Systemd Service (`/etc/systemd/system/gemini-swarm.service`)

```ini
[Unit]
Description=gemini-web-mutiagent Swarm State Machine Server
After=network.target

[Service]
Type=simple
WorkingDirectory=/home/2-tools/gemini-web-mutiagent
ExecStart=/usr/bin/python3 /home/2-tools/gemini-web-mutiagent/server/swarm_server.py \
  --host 127.0.0.1 \
  --port 8766 \
  --data-dir /home/2-tools/gemini-web-mutiagent/data \
  --public-url https://bridge.winstern.uk:2087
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
`/home/2-tools/gemini-web-mutiagent/data/swarm_token` (`chmod 600`).

## Phase 1 Quick Verification (`curl`)

```bash
BASE="https://bridge.winstern.uk:2087"
TOKEN="$(cat /home/2-tools/gemini-web-mutiagent/data/swarm_token)"

# 1. Public health check
curl -sS "$BASE/swarm/health"

# 2. Dispatch a task
curl -sS -X POST "$BASE/swarm/dispatch" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"role":"explorer","spec":"Verify Phase 1 state machine"}'

# 3. Poll pending spawns
curl -sS "$BASE/swarm/pending_spawns" -H "Authorization: Bearer $TOKEN"
```
