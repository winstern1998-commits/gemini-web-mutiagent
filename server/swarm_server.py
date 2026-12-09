#!/usr/bin/env python3
"""Zero-dependency HTTP server for gemini-web-mutiagent (/swarm/* and /board)."""

from __future__ import annotations

import argparse
import html
import json
import os
import queue
import secrets
import signal
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

# Support running as `python3 server/swarm_server.py` or `python3 -m server.swarm_server`
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.prompt_builder import PromptBuilder
from server.state_store import SwarmStateStore

VERSION = "0.3.0"


def load_or_create_token(data_dir: Path, explicit_token: Optional[str]) -> Tuple[str, Path]:
    token_path = data_dir / "swarm_token"
    if explicit_token:
        return explicit_token.strip(), token_path
    env_token = os.environ.get("SWARM_TOKEN", "").strip()
    if env_token:
        return env_token, token_path
    if token_path.exists():
        saved = token_path.read_text(encoding="utf-8").strip()
        if saved:
            return saved, token_path
    data_dir.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_hex(24)
    token_path.write_text(generated + "\n", encoding="utf-8")
    try:
        os.chmod(token_path, 0o600)
    except OSError:
        pass
    return generated, token_path


class SwarmHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        store: SwarmStateStore,
        prompt_builder: PromptBuilder,
        token: str,
        public_url: str,
    ) -> None:
        super().__init__(server_address, SwarmRequestHandler)
        self.store = store
        self.prompt_builder = prompt_builder
        self.token = token
        self.public_url = public_url.rstrip("/")


class SwarmRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"[swarm] {self.address_string()} - {fmt % args}\n")
        sys.stderr.flush()

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status: int, content: str) -> None:
        body = content.encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        length_raw = self.headers.get("Content-Length", "0").strip()
        try:
            length = int(length_raw)
        except ValueError:
            return None, "invalid Content-Length"
        if length == 0:
            return {}, None
        if length > 4 * 1024 * 1024:
            return None, "payload too large"
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"invalid JSON: {exc}"
        if not isinstance(data, dict):
            return None, "JSON body must be an object"
        return data, None

    def _check_auth(self, query: Dict[str, list]) -> bool:
        expected = self.server.token  # type: ignore[attr-defined]
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            candidate = auth[7:].strip()
            if secrets.compare_digest(candidate, expected):
                return True
        q_tokens = query.get("token")
        if q_tokens and secrets.compare_digest(q_tokens[0].strip(), expected):
            return True
        return False

    def _require_auth(self, query: Dict[str, list]) -> bool:
        if not self._check_auth(query):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return False
        return True

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        store: SwarmStateStore = self.server.store  # type: ignore[attr-defined]

        # Public health check
        if path in ("/swarm/health", "/health"):
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "service": "gemini-web-mutiagent",
                    "version": VERSION,
                    "task_counts": store.state_counts(),
                },
            )
            return

        # Phase 4 real-time SSE dashboard (/board)
        if path == "/board":
            board_html = Path(__file__).resolve().parent / "board.html"
            if board_html.is_file():
                self._send_html(HTTPStatus.OK, board_html.read_text(encoding="utf-8"))
            else:
                self._send_html(HTTPStatus.OK, f"<h1>gemini-web-mutiagent /board v{VERSION}</h1>")
            return

        # Direct 1-click Tampermonkey userscript download
        if path == "/swarm/userscript.user.js":
            us_path = Path(__file__).resolve().parent.parent / "userscript" / "gemini-swarm-runner.user.js"
            if not us_path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "userscript_not_found"})
                return
            body = us_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if not self._require_auth(query):
            return

        if path == "/swarm/orchestrator_prompt":
            builder: PromptBuilder = self.server.prompt_builder  # type: ignore[attr-defined]
            prompt = builder.build_orchestrator_bootstrap(
                swarm_token=self.server.token,  # type: ignore[attr-defined]
            )
            self._send_json(HTTPStatus.OK, {"role": "orchestrator", "prompt": prompt})
            return

        if path == "/swarm/pending_spawns":
            claim = query.get("claim", ["0"])[0].lower() in ("1", "true", "yes")
            runner_id = query.get("runner_id", [None])[0]
            limit = int(query.get("limit", ["10"])[0])
            tasks = store.list_pending_spawns(claim=claim, runner_id=runner_id, limit=limit)
            self._send_json(HTTPStatus.OK, {"tasks": tasks, "count": len(tasks)})
            return

        if path == "/swarm/tasks":
            state = query.get("state", [None])[0]
            role = query.get("role", [None])[0]
            limit = int(query.get("limit", ["100"])[0])
            tasks = store.list_tasks(state=state, role=role, limit=limit)
            self._send_json(
                HTTPStatus.OK,
                {"tasks": tasks, "count": len(tasks), "task_counts": store.state_counts()},
            )
            return

        if path in ("/swarm/board.jsonl", "/swarm/events_log"):
            limit = int(query.get("limit", ["100"])[0])
            events = store.read_recent_events(limit=limit)
            self._send_json(HTTPStatus.OK, {"events": events, "count": len(events)})
            return

        if path == "/swarm/events":
            self._handle_sse()
            return

        # /swarm/task/<task_id> or /swarm/task/<task_id>/prompt
        parts = [p for p in path.split("/") if p]
        if len(parts) == 3 and parts[0] == "swarm" and parts[1] == "task":
            task_id = parts[2]
            include_prompt = query.get("include_prompt", ["0"])[0].lower() in ("1", "true", "yes")
            task = store.get_task(task_id, include_prompt=include_prompt)
            if not task:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
                return
            self._send_json(HTTPStatus.OK, task)
            return

        if len(parts) == 4 and parts[0] == "swarm" and parts[1] == "task" and parts[3] == "prompt":
            task_id = parts[2]
            data = store.get_prompt(task_id)
            if not data:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
                return
            self._send_json(HTTPStatus.OK, data)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        if not self._require_auth(query):
            return

        body, err = self._read_json_body()
        if err is not None or body is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "bad_request"})
            return

        store: SwarmStateStore = self.server.store  # type: ignore[attr-defined]
        builder: PromptBuilder = self.server.prompt_builder  # type: ignore[attr-defined]

        if path == "/swarm/dispatch":
            role = str(body.get("role", "")).strip()
            spec = str(body.get("spec", "")).strip()
            if not role or not spec:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "role and spec are required"})
                return
            skill = body.get("skill")
            skill = str(skill).strip() if skill else None
            parent_task_id = body.get("parent_task_id")
            parent_task_id = str(parent_task_id).strip() if parent_task_id else None
            bridge_card = body.get("bridge_card")
            meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
            custom_prompt = body.get("prompt")

            from server.state_store import generate_task_id

            task_id = str(body.get("task_id")).strip() if body.get("task_id") else generate_task_id()
            role_seq = store.next_role_seq(role)
            role_label = role[:1].upper() + role[1:] if role else "Worker"
            raw_title = str(body.get("title", "")).strip()
            if not raw_title:
                first_line = next((ln.strip() for ln in spec.splitlines() if ln.strip()), "任务")
                raw_title = first_line[:28]
            session_title = f"{role_label}_{role_seq}：{raw_title}"

            if custom_prompt and isinstance(custom_prompt, str):
                prompt = custom_prompt
            else:
                prompt = builder.build(
                    task_id=task_id,
                    role=role,
                    spec=spec,
                    skill=skill,
                    parent_task_id=parent_task_id,
                    bridge_card=bridge_card if isinstance(bridge_card, str) else None,
                    swarm_token=self.server.token,  # type: ignore[attr-defined]
                    session_title=session_title,
                )

            task = store.dispatch_task(
                task_id=task_id,
                role=role,
                spec=spec,
                prompt=prompt,
                skill=skill,
                parent_task_id=parent_task_id,
                meta=meta,
                session_title=session_title,
            )
            self._send_json(HTTPStatus.CREATED, task)
            return

        if path == "/swarm/complete":
            task_id = str(body.get("task_id", "")).strip()
            if not task_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "task_id is required"})
                return
            self._handle_complete(task_id, body)
            return

        if path == "/swarm/heartbeat":
            task_id = str(body.get("task_id", "")).strip()
            if not task_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "task_id is required"})
                return
            self._handle_heartbeat(task_id, body)
            return

        if path == "/swarm/human_steer":
            task_id = str(body.get("task_id", "")).strip()
            message = str(body.get("message", "")).strip()
            author = str(body.get("author", "human")).strip() or "human"
            if not task_id or not message:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "task_id and message are required"})
                return
            task, serr = store.add_steer(task_id, message=message, author=author)
            if serr == "not_found":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
                return
            self._send_json(HTTPStatus.OK, task or {})
            return

        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "swarm" and parts[1] == "task":
            task_id = parts[2]
            action = parts[3]

            if action == "claim":
                runner_id = body.get("runner_id")
                task, cerr = store.claim_task(task_id, runner_id=str(runner_id) if runner_id else None)
                if cerr == "not_found":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
                    return
                if cerr:
                    self._send_json(HTTPStatus.CONFLICT, {"error": cerr, "task": task})
                    return
                self._send_json(HTTPStatus.OK, task or {})
                return

            if action == "running":
                runner_id = body.get("runner_id")
                tab_url = body.get("tab_url")
                task, rerr = store.mark_running(
                    task_id,
                    runner_id=str(runner_id) if runner_id else None,
                    tab_url=str(tab_url) if tab_url else None,
                )
                if rerr == "not_found":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
                    return
                if rerr:
                    self._send_json(HTTPStatus.CONFLICT, {"error": rerr, "task": task})
                    return
                self._send_json(HTTPStatus.OK, task or {})
                return

            if action == "heartbeat":
                self._handle_heartbeat(task_id, body)
                return

            if action == "complete":
                self._handle_complete(task_id, body)
                return

            if action == "cancel":
                reason = str(body.get("reason", "")).strip()
                task, cerr = store.cancel_task(task_id, reason=reason)
                if cerr == "not_found":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
                    return
                self._send_json(HTTPStatus.OK, task or {})
                return

            if action == "steer":
                message = str(body.get("message", "")).strip()
                author = str(body.get("author", "human")).strip() or "human"
                if not message:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "message is required"})
                    return
                task, serr = store.add_steer(task_id, message=message, author=author)
                if serr == "not_found":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
                    return
                self._send_json(HTTPStatus.OK, task or {})
                return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})

    def _handle_heartbeat(self, task_id: str, body: Dict[str, Any]) -> None:
        store: SwarmStateStore = self.server.store  # type: ignore[attr-defined]
        note = str(body.get("note", "")).strip()
        source = str(body.get("source", "agent")).strip() or "agent"
        runner_id = body.get("runner_id")
        is_generating = body.get("is_generating")
        dom_chars = body.get("dom_chars")
        if dom_chars is not None:
            try:
                dom_chars = int(dom_chars)
            except (TypeError, ValueError):
                dom_chars = None
        task, err = store.record_heartbeat(
            task_id,
            note=note,
            source=source,
            runner_id=str(runner_id) if runner_id else None,
            is_generating=bool(is_generating) if is_generating is not None else None,
            dom_chars=dom_chars,
        )
        if err == "not_found":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
            return
        if err:
            self._send_json(HTTPStatus.CONFLICT, {"error": err, "task": task})
            return
        self._send_json(HTTPStatus.OK, task or {})

    def _handle_complete(self, task_id: str, body: Dict[str, Any]) -> None:
        store: SwarmStateStore = self.server.store  # type: ignore[attr-defined]
        status = str(body.get("status", "success")).strip() or "success"
        summary = str(body.get("summary", "")).strip()
        artifacts = body.get("artifacts", [])
        verdict = body.get("verdict")
        verdict_str = str(verdict).strip().upper() if verdict is not None else None
        task, err = store.complete_task(
            task_id,
            status=status,
            summary=summary,
            artifacts=artifacts,
            verdict=verdict_str,
        )
        if err == "not_found":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "task_not_found", "task_id": task_id})
            return
        self._send_json(HTTPStatus.OK, task or {})

    def _handle_sse(self) -> None:
        store: SwarmStateStore = self.server.store  # type: ignore[attr-defined]
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q = store.subscribe()
        try:
            init_payload = json.dumps(
                {"event": "connected", "task_counts": store.state_counts()},
                ensure_ascii=False,
            )
            self.wfile.write(f"event: connected\ndata: {init_payload}\n\n".encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    ev = q.get(timeout=20.0)
                    ev_safe = {k: v for k, v in ev.items() if k != "prompt"}
                    data = json.dumps(ev_safe, ensure_ascii=False)
                    self.wfile.write(
                        f"event: {ev_safe.get('event', 'message')}\ndata: {data}\n\n".encode("utf-8")
                    )
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            store.unsubscribe(q)


def parse_args() -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="gemini-web-mutiagent state machine server")
    ap.add_argument("--host", default=os.environ.get("SWARM_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("SWARM_PORT", "8766")))
    ap.add_argument("--data-dir", default=os.environ.get("SWARM_DATA_DIR", str(repo_root / "data")))
    ap.add_argument("--roles-dir", default=os.environ.get("SWARM_ROLES_DIR", str(repo_root / "roles")))
    ap.add_argument("--skills-dir", default=os.environ.get("SWARM_SKILLS_DIR", str(repo_root / "skills")))
    ap.add_argument("--token", default=None)
    ap.add_argument(
        "--public-url",
        default=os.environ.get("SWARM_PUBLIC_URL", "http://127.0.0.1:8766"),
    )
    ap.add_argument("--bridge-card-file", default=os.environ.get("SWARM_BRIDGE_CARD_FILE", ""))
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    token, token_path = load_or_create_token(data_dir, args.token)

    default_bridge_card = ""
    if args.bridge_card_file:
        p = Path(args.bridge_card_file)
        if p.is_file():
            default_bridge_card = p.read_text(encoding="utf-8")

    store = SwarmStateStore(data_dir / "board.jsonl")
    builder = PromptBuilder(
        roles_dir=Path(args.roles_dir),
        skills_dir=Path(args.skills_dir),
        public_url=args.public_url,
        default_bridge_card=default_bridge_card,
    )
    server = SwarmHTTPServer((args.host, args.port), store, builder, token, args.public_url)

    def _shutdown(signum: int, _frame: Any) -> None:
        sys.stderr.write(f"[swarm] received signal {signum}, shutting down...\n")
        sys.stderr.flush()
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(
        f"[swarm] gemini-web-mutiagent v{VERSION} listening on http://{args.host}:{args.port}\n"
        f"[swarm] board.jsonl: {data_dir / 'board.jsonl'}\n"
        f"[swarm] token file: {token_path}\n"
    )
    sys.stderr.flush()
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
