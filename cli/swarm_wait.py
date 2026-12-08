#!/usr/bin/env python3
"""Segmented blocking wait for a Gemini Swarm task (90-120s segments to avoid sandbox timeouts)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import api_call, fail, resolve_config

TERMINAL_STATES = {"DONE", "FAILED", "CANCELLED"}


def main() -> None:
    ap = argparse.ArgumentParser(description="Wait for a swarm task in segmented intervals")
    ap.add_argument("--task-id", required=True, help="Task ID to wait for")
    ap.add_argument("--timeout", type=int, default=100, help="Segment timeout in seconds (default: 100)")
    ap.add_argument("--interval", type=float, default=3.0, help="Polling interval in seconds (default: 3.0)")
    ap.add_argument("--url", default=None, help="Swarm server URL")
    ap.add_argument("--token", default=None, help="Swarm Bearer token")
    ap.add_argument("--strict-exit", action="store_true", help="Exit with code 2 on STILL_RUNNING")
    ap.add_argument("--json", action="store_true", help="Output raw JSON only")
    args = ap.parse_args()

    url, token = resolve_config(args.url, args.token)
    if not token:
        fail("Error: SWARM_TOKEN not set (pass --token or export SWARM_TOKEN)")

    deadline = time.monotonic() + max(1, args.timeout)
    last_task = None

    while True:
        status, resp = api_call("GET", f"/swarm/task/{args.task_id}", url=url, token=token)
        if status == 404:
            fail(f"Task not found: {args.task_id}")
        if status == 200:
            last_task = resp
            state = resp.get("state")
            if state in TERMINAL_STATES:
                if args.json:
                    print(json.dumps(resp, ensure_ascii=False, indent=2))
                else:
                    verdict = f" verdict={resp['verdict']}" if resp.get("verdict") else ""
                    print(f"COMPLETED task_id={args.task_id} state={state} status={resp.get('result_status')}{verdict}")
                    if resp.get("summary"):
                        print("--- SUMMARY ---")
                        print(resp["summary"])
                    if resp.get("artifacts"):
                        print("--- ARTIFACTS ---")
                        print(json.dumps(resp["artifacts"], ensure_ascii=False))
                return

        if time.monotonic() >= deadline:
            out = {
                "status": "STILL_RUNNING",
                "task_id": args.task_id,
                "current_state": last_task.get("state") if last_task else "UNKNOWN",
                "waited_sec": args.timeout,
            }
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print(f"STILL_RUNNING task_id={args.task_id} current_state={out['current_state']} waited={args.timeout}s")
                print("Run swarm_wait.py again to continue waiting.")
            sys.exit(2 if args.strict_exit else 0)

        time.sleep(max(0.5, args.interval))


if __name__ == "__main__":
    main()
