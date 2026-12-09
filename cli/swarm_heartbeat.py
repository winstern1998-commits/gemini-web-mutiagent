#!/usr/bin/env python3
"""Report a liveness/progress heartbeat for a running Gemini Swarm sub-agent task."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import api_call, fail, resolve_config


def main() -> None:
    ap = argparse.ArgumentParser(description="Send a heartbeat/progress note for a running swarm task")
    ap.add_argument("--task-id", required=True, help="Task ID")
    ap.add_argument("--note", default="working", help="Short progress note (e.g. 'compiling op_kernel')")
    ap.add_argument("--source", default="agent", help="Heartbeat source (default: agent)")
    ap.add_argument("--url", default=None, help="Swarm server URL")
    ap.add_argument("--token", default=None, help="Swarm Bearer token")
    ap.add_argument("--json", action="store_true", help="Output raw JSON only")
    args = ap.parse_args()

    url, token = resolve_config(args.url, args.token)
    if not token:
        fail("Error: SWARM_TOKEN not set (pass --token or export SWARM_TOKEN)")

    payload = {
        "note": args.note,
        "source": args.source,
    }
    status, resp = api_call("POST", f"/swarm/task/{args.task_id}/heartbeat", payload=payload, url=url, token=token)
    if status != 200:
        fail(f"Heartbeat failed (HTTP {status}): {json.dumps(resp, ensure_ascii=False)}")

    if args.json:
        print(json.dumps(resp, ensure_ascii=False, indent=2))
    else:
        print(
            f"HEARTBEAT_OK task_id={resp.get('task_id')} state={resp.get('state')} "
            f"count={resp.get('heartbeat_count')} note={resp.get('last_heartbeat_note')!r}"
        )


if __name__ == "__main__":
    main()
