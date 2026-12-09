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
            hb_age = last_task.get("heartbeat_age_sec") if last_task else None
            hb_note = last_task.get("last_heartbeat_note") if last_task else None
            hb_src = last_task.get("last_heartbeat_source") if last_task else None
            hb_cnt = last_task.get("heartbeat_count") if last_task else 0
            elapsed = last_task.get("elapsed_sec") if last_task else None
            is_gen = last_task.get("is_generating") if last_task else None
            out = {
                "status": "STILL_RUNNING",
                "task_id": args.task_id,
                "current_state": last_task.get("state") if last_task else "UNKNOWN",
                "waited_sec": args.timeout,
                "elapsed_sec": elapsed,
                "heartbeat_age_sec": hb_age,
                "heartbeat_count": hb_cnt,
                "last_heartbeat_source": hb_src,
                "last_heartbeat_note": hb_note,
                "is_generating": is_gen,
            }
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                hb_desc = (
                    f"{hb_age}s_ago (source={hb_src}, count={hb_cnt}, note={hb_note!r})"
                    if hb_age is not None
                    else "none"
                )
                print(
                    f"STILL_RUNNING task_id={args.task_id} current_state={out['current_state']} "
                    f"waited={args.timeout}s elapsed={elapsed}s last_heartbeat={hb_desc}"
                )
                if hb_age is not None and hb_age <= 180:
                    print("Heartbeat is FRESH — sub-agent is actively working; run swarm_wait.py again and do NOT cancel.")
                else:
                    print("Run swarm_wait.py again to continue waiting (verify target machine activity before cancelling).")
            sys.exit(2 if args.strict_exit else 0)

        time.sleep(max(0.5, args.interval))


if __name__ == "__main__":
    main()
