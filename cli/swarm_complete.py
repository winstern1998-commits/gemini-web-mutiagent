#!/usr/bin/env python3
"""Report task completion back to the Gemini Swarm server."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import api_call, fail, resolve_config


def main() -> None:
    ap = argparse.ArgumentParser(description="Submit task completion payload to gemini-web-mutiagent")
    ap.add_argument("--task-id", required=True, help="Task ID being completed")
    ap.add_argument("--status", default="success", help="Result status (success, failed, error)")
    ap.add_argument("--summary", default=None, help="Concise summary (<= 10 lines)")
    ap.add_argument("--summary-file", default=None, help="Read summary text from file")
    ap.add_argument("--artifact", action="append", default=[], dest="artifacts", help="Artifact path or URL (repeatable)")
    ap.add_argument("--verdict", default=None, choices=["PASS", "FAIL", "pass", "fail"], help="Oracle verdict (PASS/FAIL)")
    ap.add_argument("--url", default=None, help="Swarm server URL")
    ap.add_argument("--token", default=None, help="Swarm Bearer token")
    ap.add_argument("--json", action="store_true", help="Output raw JSON")
    args = ap.parse_args()

    summary = args.summary
    if args.summary_file:
        summary = Path(args.summary_file).read_text(encoding="utf-8")
    if summary is None:
        fail("Error: --summary or --summary-file is required")

    url, token = resolve_config(args.url, args.token)
    if not token:
        fail("Error: SWARM_TOKEN not set (pass --token or export SWARM_TOKEN)")

    payload = {
        "task_id": args.task_id,
        "status": args.status,
        "summary": summary.strip(),
        "artifacts": args.artifacts,
    }
    if args.verdict:
        payload["verdict"] = args.verdict.upper()

    status, resp = api_call("POST", "/swarm/complete", url=url, token=token, body=payload)
    if status != 200:
        fail(f"Complete failed (HTTP {status}): {json.dumps(resp, ensure_ascii=False)}")

    if args.json:
        print(json.dumps(resp, ensure_ascii=False, indent=2))
    else:
        print(f"REPORTED task_id={resp['task_id']} state={resp['state']} status={resp.get('result_status')}")


if __name__ == "__main__":
    main()
