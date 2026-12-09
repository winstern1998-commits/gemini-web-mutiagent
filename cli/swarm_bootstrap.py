#!/usr/bin/env python3
"""Print a ready-to-paste Orchestrator bootstrap prompt fetched from the Swarm server."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import api_call, fail, resolve_config


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch the Orchestrator bootstrap prompt")
    ap.add_argument("--goal", default="", help="Optional initial project goal appended at the end")
    ap.add_argument("--url", default=None, help="Swarm server URL")
    ap.add_argument("--token", default=None, help="Swarm Bearer token")
    args = ap.parse_args()

    url, token = resolve_config(args.url, args.token)
    if not token:
        fail("Error: SWARM_TOKEN not set (pass --token or export SWARM_TOKEN)")

    status, resp = api_call("GET", "/swarm/orchestrator_prompt", url=url, token=token)
    if status != 200 or not resp.get("prompt"):
        fail(f"Failed to fetch orchestrator prompt (HTTP {status}): {resp}")

    prompt = resp["prompt"]
    if args.goal.strip():
        prompt = prompt.rstrip() + "\n" + args.goal.strip() + "\n"
    print(prompt)


if __name__ == "__main__":
    main()
