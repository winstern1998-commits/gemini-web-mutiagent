#!/usr/bin/env python3
"""Dispatch a sub-agent task to the Gemini Swarm server."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import api_call, fail, resolve_config


def main() -> None:
    ap = argparse.ArgumentParser(description="Dispatch a task to gemini-web-mutiagent")
    ap.add_argument("--role", required=True, help="Target role (explorer, fixer, oracle, or custom)")
    ap.add_argument("--spec", default=None, help="Task specification text")
    ap.add_argument("--spec-file", default=None, help="Read task specification from file")
    ap.add_argument("--title", default=None, help="Optional short session title (formatted as <Role>_<N>：<title>)")
    ap.add_argument("--skill", default=None, help="Optional domain skill name (e.g. ascend_op_dev)")
    ap.add_argument("--parent-task-id", default=None, help="Optional parent task ID")
    ap.add_argument("--bridge-card-file", default=None, help="Optional bridge connection card markdown file")
    ap.add_argument("--url", default=None, help="Swarm server URL (default: SWARM_URL env)")
    ap.add_argument("--token", default=None, help="Swarm Bearer token (default: SWARM_TOKEN env)")
    ap.add_argument("--json", action="store_true", help="Output raw JSON")
    args = ap.parse_args()

    spec = args.spec
    if args.spec_file:
        spec = Path(args.spec_file).read_text(encoding="utf-8")
    if not spec or not spec.strip():
        fail("Error: --spec or --spec-file is required")

    url, token = resolve_config(args.url, args.token)
    if not token:
        fail("Error: SWARM_TOKEN not set (pass --token or export SWARM_TOKEN)")

    payload = {
        "role": args.role,
        "spec": spec.strip(),
    }
    if args.title:
        payload["title"] = args.title
    if args.skill:
        payload["skill"] = args.skill
    if args.parent_task_id:
        payload["parent_task_id"] = args.parent_task_id
    if args.bridge_card_file:
        payload["bridge_card"] = Path(args.bridge_card_file).read_text(encoding="utf-8")

    status, resp = api_call("POST", "/swarm/dispatch", url=url, token=token, body=payload)
    if status not in (200, 201):
        fail(f"Dispatch failed (HTTP {status}): {json.dumps(resp, ensure_ascii=False)}")

    if args.json:
        print(json.dumps(resp, ensure_ascii=False, indent=2))
    else:
        print(f"DISPATCHED task_id={resp['task_id']} role={resp['role']} state={resp['state']}")
        print(json.dumps(resp, ensure_ascii=False))


if __name__ == "__main__":
    main()
