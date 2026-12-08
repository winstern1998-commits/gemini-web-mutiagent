"""Shared zero-dependency HTTP and config helpers for Gemini Swarm CLI tools."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

DEFAULT_SWARM_URL = "https://bridge.winstern.uk:2087"
DEFAULT_UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"


def resolve_config(url_arg: Optional[str] = None, token_arg: Optional[str] = None) -> Tuple[str, str]:
    cfg_url = ""
    cfg_token = ""
    cfg_path = Path.home() / ".config" / "gemini-swarm" / "config.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            cfg_url = str(data.get("url", "")).strip()
            cfg_token = str(data.get("token", "")).strip()
        except Exception:
            pass

    url = (url_arg or os.environ.get("SWARM_URL") or cfg_url or DEFAULT_SWARM_URL).strip().rstrip("/")
    token = (token_arg or os.environ.get("SWARM_TOKEN") or cfg_token or "").strip()
    if not token:
        # Also check local repo data/swarm_token if running on VPS
        local_token = Path(__file__).resolve().parent.parent / "data" / "swarm_token"
        if local_token.is_file():
            token = local_token.read_text(encoding="utf-8").strip()
    return url, token


def api_call(
    method: str,
    path: str,
    *,
    url: str,
    token: str,
    body: Optional[Dict[str, Any]] = None,
    timeout: int = 30,
) -> Tuple[int, Dict[str, Any]]:
    headers = {
        "User-Agent": DEFAULT_UA,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"error": raw or f"HTTP {e.code}"}
    except urllib.error.URLError as e:
        return 0, {"error": f"network_error: {e.reason}"}


def fail(msg: str, code: int = 1) -> None:
    print(msg, file=sys.stderr)
    sys.exit(code)
