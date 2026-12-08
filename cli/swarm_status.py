#!/usr/bin/env python3
"""Inspect swarm tasks, board.jsonl events, cancel tasks, or send human_steer notes."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import api_call, fail, resolve_config


def main() -> None:
    ap = argparse.ArgumentParser(description="Inspect and manage gemini-web-mutiagent tasks")
    ap.add_argument("--task-id", default=None, help="Show a single task")
    ap.add_argument("--include-prompt", action="store_true", help="Include full prompt when using --task-id")
    ap.add_argument("--state", default=None, help="Filter list by state")
    ap.add_argument("--role", default=None, help="Filter list by role")
    ap.add_argument("--limit", type=int, default=30, help="Max items to return")
    ap.add_argument("--events", action="store_true", help="Show recent board.jsonl events")
    ap.add_argument("--cancel", default=None, metavar="TASK_ID", help="Cancel a task")
    ap.add_argument("--reason", default="", help="Cancel reason")
    ap.add_argument("--steer", default=None, metavar="TASK_ID", help="Send human_steer message to task")
    ap.add_argument("--message", default="", help="Steering message text")
    ap.add_argument("--url", default=None, help="Swarm server URL")
    ap.add_argument("--token", default=None, help="Swarm Bearer token")
    ap.add_argument("--json", action="store_true", help="Output raw JSON")
    args = ap.parse_args()

    url, token = resolve_config(args.url, args.token)
    if not token:
        fail("Error: SWARM_TOKEN not set (pass --token or export SWARM_TOKEN)")

    if args.cancel:
        st, resp = api_call("POST", f"/swarm/task/{args.cancel}/cancel", url=url, token=token, body={"reason": args.reason})
        if st != 200:
            fail(f"Cancel failed (HTTP {st}): {json.dumps(resp, ensure_ascii=False)}")
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        return

    if args.steer:
        if not args.message.strip():
            fail("Error: --message is required with --steer")
        st, resp = api_call("POST", "/swarm/human_steer", url=url, token=token, body={"task_id": args.steer, "message": args.message.strip()})
        if st != 200:
            fail(f"Steer failed (HTTP {st}): {json.dumps(resp, ensure_ascii=False)}")
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        return

    if args.events:
        st, resp = api_call("GET", f"/swarm/board.jsonl?limit={args.limit}", url=url, token=token)
        if st != 200:
            fail(f"Events fetch failed (HTTP {st}): {json.dumps(resp, ensure_ascii=False)}")
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        return

    if args.task_id:
        q = "?include_prompt=1" if args.include_prompt else ""
        st, resp = api_call("GET", f"/swarm/task/{args.task_id}{q}", url=url, token=token)
        if st != 200:
            fail(f"Fetch failed (HTTP {st}): {json.dumps(resp, ensure_ascii=False)}")
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        return

    params = {"limit": str(args.limit)}
    if args.state:
        params["state"] = args.state
    if args.role:
        params["role"] = args.role
    qs = urllib.parse.urlencode(params)
    st, resp = api_call("GET", f"/swarm/tasks?{qs}", url=url, token=token)
    if st != 200:
        fail(f"List failed (HTTP {st}): {json.dumps(resp, ensure_ascii=False)}")

    if args.json:
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        return

    counts = resp.get("task_counts", {})
    print(f"Counts: {json.dumps(counts, ensure_ascii=False)}")
    for t in resp.get("tasks", []):
        verdict = f" [{t['verdict']}]" if t.get("verdict") else ""
        skill = f" ({t['skill']})" if t.get("skill") else ""
        print(f"- {t['task_id']} | {t['role']}{skill} | {t['state']}{verdict} | {t['created_at']}")


if __name__ == "__main__":
    main()
