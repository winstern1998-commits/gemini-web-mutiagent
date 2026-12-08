# gemini-web-mutiagent

Lightweight, decoupled multi-agent swarm orchestration built on top of **Gemini Web Task Mode**, designed to work alongside `http_only-sandbox-bridge` and `gemini-web-auto-allow` without modifying either repository.

## Architecture

- **`server/`**: Zero-dependency Python 3 HTTP state machine (`/swarm/*`), `board.jsonl` event log persistence, SSE stream (`/swarm/events`), and real-time dashboard (`/board`).
- **`userscript/`**: `gemini-swarm-runner.user.js` for polling `/swarm/pending_spawns`, opening isolated Gemini Task tabs, injecting synthesized prompts, and closing tabs on completion.
- **`cli/`**: Zero-dependency Python scripts (`swarm_dispatch.py`, `swarm_wait.py`, `swarm_complete.py`, `swarm_status.py`) run inside Gemini sandboxes.
- **`roles/`**: Role prompt templates (`orchestrator.md`, `explorer.md`, `fixer.md`, `oracle.md`).
- **`skills/`**: Pluggable domain-specific skill templates.
- **`docs/`**: Deployment guide, Caddy reverse proxy setup, and operational SOP.

## Quick Start (Server)

```bash
python3 server/swarm_server.py \
  --host 127.0.0.1 \
  --port 8766 \
  --data-dir ./data \
  --public-url https://bridge.winstern.uk:2087
```

See [docs/deployment.md](docs/deployment.md) for systemd and Caddy reverse proxy configuration.
