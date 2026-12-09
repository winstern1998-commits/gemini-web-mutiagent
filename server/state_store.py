"""Event-sourced task state store backed by board.jsonl."""

from __future__ import annotations

import json
import queue
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


VALID_STATES = {
    "PENDING_SPAWN",
    "SPAWNING",
    "RUNNING",
    "DONE",
    "FAILED",
    "CANCELLED",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def generate_task_id() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"t_{ts}_{secrets.token_hex(3)}"


class SwarmStateStore:
    """Thread-safe, append-only JSONL backed state machine for swarm tasks."""

    def __init__(self, board_path: Path) -> None:
        self.board_path = Path(board_path)
        self.board_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._events_count = 0
        self._subscribers: List[queue.Queue] = []
        self._load_from_jsonl()

    def _load_from_jsonl(self) -> None:
        if not self.board_path.exists():
            self.board_path.touch()
            return
        with self.board_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self._apply_event_unlocked(event)
                self._events_count += 1

    def _append_event_unlocked(self, event: Dict[str, Any]) -> Dict[str, Any]:
        event.setdefault("ts", utc_now_iso())
        self._events_count += 1
        event["seq"] = self._events_count
        line = json.dumps(event, ensure_ascii=False)
        with self.board_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
        self._apply_event_unlocked(event)
        self._broadcast_unlocked(event)
        return event

    def _broadcast_unlocked(self, event: Dict[str, Any]) -> None:
        dead: List[queue.Queue] = []
        for q in self._subscribers:
            try:
                q.put_nowait(event)
            except queue.Full:
                dead.append(q)
        for q in dead:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def subscribe(self, maxsize: int = 200) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=maxsize)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _apply_event_unlocked(self, event: Dict[str, Any]) -> None:
        etype = event.get("event")
        task_id = event.get("task_id")
        ts = event.get("ts") or utc_now_iso()

        if etype == "task_dispatched" and task_id:
            self._tasks[task_id] = {
                "task_id": task_id,
                "role": event.get("role", "worker"),
                "skill": event.get("skill") or None,
                "parent_task_id": event.get("parent_task_id") or None,
                "spec": event.get("spec", ""),
                "session_title": event.get("session_title") or None,
                "prompt": event.get("prompt", ""),
                "meta": event.get("meta") or {},
                "state": "PENDING_SPAWN",
                "runner_id": None,
                "tab_url": None,
                "result_status": None,
                "verdict": None,
                "summary": None,
                "artifacts": [],
                "steer_messages": [],
                "created_at": ts,
                "updated_at": ts,
                "spawned_at": None,
                "running_at": None,
                "completed_at": None,
                "last_heartbeat_at": None,
                "last_heartbeat_note": None,
                "last_heartbeat_source": None,
                "heartbeat_count": 0,
                "is_generating": None,
                "dom_chars": None,
            }
            return

        if not task_id or task_id not in self._tasks:
            return

        task = self._tasks[task_id]
        task["updated_at"] = ts

        if etype == "task_claimed":
            task["state"] = "SPAWNING"
            task["spawned_at"] = ts
            if event.get("runner_id"):
                task["runner_id"] = event["runner_id"]
        elif etype == "task_running":
            task["state"] = "RUNNING"
            task["running_at"] = ts
            if event.get("runner_id"):
                task["runner_id"] = event["runner_id"]
            if event.get("tab_url"):
                task["tab_url"] = event["tab_url"]
        elif etype == "task_completed":
            result_status = str(event.get("status", "success"))
            task["result_status"] = result_status
            task["state"] = "FAILED" if result_status.lower() == "error" else "DONE"
            task["summary"] = event.get("summary", "")
            task["artifacts"] = event.get("artifacts", [])
            if event.get("verdict") is not None:
                task["verdict"] = event["verdict"]
            task["completed_at"] = ts
        elif etype == "task_cancelled":
            task["state"] = "CANCELLED"
            task["summary"] = event.get("reason") or task.get("summary")
            task["completed_at"] = ts
        elif etype == "human_steer":
            task["steer_messages"].append(
                {
                    "ts": ts,
                    "author": event.get("author", "human"),
                    "message": event.get("message", ""),
                }
            )
        elif etype == "task_heartbeat":
            task["last_heartbeat_at"] = ts
            if event.get("note") is not None:
                task["last_heartbeat_note"] = str(event.get("note"))[:200]
            if event.get("source"):
                task["last_heartbeat_source"] = str(event.get("source"))
            task["heartbeat_count"] = int(task.get("heartbeat_count") or 0) + 1
            if event.get("is_generating") is not None:
                task["is_generating"] = bool(event.get("is_generating"))
            if event.get("dom_chars") is not None:
                try:
                    task["dom_chars"] = int(event.get("dom_chars"))
                except (TypeError, ValueError):
                    pass

    def next_role_seq(self, role: str) -> int:
        with self._lock:
            target = (role or "worker").strip().lower()
            return sum(1 for t in self._tasks.values() if str(t.get("role", "")).lower() == target) + 1

    def dispatch_task(
        self,
        *,
        role: str,
        spec: str,
        prompt: str,
        skill: Optional[str] = None,
        parent_task_id: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
        session_title: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            tid = task_id or generate_task_id()
            while tid in self._tasks:
                tid = generate_task_id()
            self._append_event_unlocked(
                {
                    "event": "task_dispatched",
                    "task_id": tid,
                    "role": role,
                    "skill": skill,
                    "parent_task_id": parent_task_id,
                    "spec": spec,
                    "session_title": session_title,
                    "prompt": prompt,
                    "meta": meta or {},
                }
            )
            return self._public_task_view(self._tasks[tid], include_prompt=False)

    def list_pending_spawns(
        self, *, claim: bool = False, runner_id: Optional[str] = None, limit: int = 10
    ) -> List[Dict[str, Any]]:
        with self._lock:
            pending = [
                t for t in self._tasks.values() if t["state"] == "PENDING_SPAWN"
            ]
            pending.sort(key=lambda t: t["created_at"])
            selected = pending[:limit]
            result: List[Dict[str, Any]] = []
            for t in selected:
                if claim:
                    self._append_event_unlocked(
                        {
                            "event": "task_claimed",
                            "task_id": t["task_id"],
                            "runner_id": runner_id,
                        }
                    )
                result.append(self._public_task_view(self._tasks[t["task_id"]], include_prompt=False))
            return result

    def claim_task(self, task_id: str, runner_id: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None, "not_found"
            if task["state"] != "PENDING_SPAWN":
                return self._public_task_view(task, include_prompt=False), f"invalid_state:{task['state']}"
            self._append_event_unlocked(
                {
                    "event": "task_claimed",
                    "task_id": task_id,
                    "runner_id": runner_id,
                }
            )
            return self._public_task_view(self._tasks[task_id], include_prompt=False), None

    def mark_running(
        self, task_id: str, *, runner_id: Optional[str] = None, tab_url: Optional[str] = None
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None, "not_found"
            if task["state"] in {"DONE", "FAILED", "CANCELLED"}:
                return self._public_task_view(task, include_prompt=False), f"already_terminal:{task['state']}"
            self._append_event_unlocked(
                {
                    "event": "task_running",
                    "task_id": task_id,
                    "runner_id": runner_id,
                    "tab_url": tab_url,
                }
            )
            return self._public_task_view(self._tasks[task_id], include_prompt=False), None

    def complete_task(
        self,
        task_id: str,
        *,
        status: str,
        summary: str,
        artifacts: Any = None,
        verdict: Optional[str] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None, "not_found"
            self._append_event_unlocked(
                {
                    "event": "task_completed",
                    "task_id": task_id,
                    "status": status,
                    "summary": summary,
                    "artifacts": artifacts if artifacts is not None else [],
                    "verdict": verdict,
                }
            )
            return self._public_task_view(self._tasks[task_id], include_prompt=False), None

    def cancel_task(self, task_id: str, reason: str = "") -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None, "not_found"
            self._append_event_unlocked(
                {
                    "event": "task_cancelled",
                    "task_id": task_id,
                    "reason": reason,
                }
            )
            return self._public_task_view(self._tasks[task_id], include_prompt=False), None

    def record_heartbeat(
        self,
        task_id: str,
        *,
        note: str = "",
        source: str = "agent",
        runner_id: Optional[str] = None,
        is_generating: Optional[bool] = None,
        dom_chars: Optional[int] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None, "not_found"
            if task["state"] in {"DONE", "FAILED", "CANCELLED"}:
                return self._public_task_view(task, include_prompt=False), f"already_terminal:{task['state']}"
            ev: Dict[str, Any] = {
                "event": "task_heartbeat",
                "task_id": task_id,
                "source": (source or "agent").strip() or "agent",
                "note": (note or "").strip()[:200],
                "ts": utc_now_iso(),
            }
            if runner_id:
                ev["runner_id"] = runner_id
            if is_generating is not None:
                ev["is_generating"] = bool(is_generating)
            if dom_chars is not None:
                ev["dom_chars"] = int(dom_chars)
            # Persist explicit agent milestones to board.jsonl; keep high-freq tab pings in-memory + SSE
            if ev["source"] == "tab":
                self._apply_event_unlocked(ev)
                self._broadcast_unlocked(ev)
            else:
                self._append_event_unlocked(ev)
            return self._public_task_view(self._tasks[task_id], include_prompt=False), None

    def add_steer(
        self, task_id: str, *, message: str, author: str = "human"
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None, "not_found"
            self._append_event_unlocked(
                {
                    "event": "human_steer",
                    "task_id": task_id,
                    "author": author,
                    "message": message,
                }
            )
            return self._public_task_view(self._tasks[task_id], include_prompt=False), None

    def get_task(self, task_id: str, *, include_prompt: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None
            return self._public_task_view(task, include_prompt=include_prompt)

    def get_prompt(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None
            return {
                "task_id": task["task_id"],
                "role": task["role"],
                "skill": task["skill"],
                "state": task["state"],
                "prompt": task["prompt"],
            }

    def list_tasks(
        self,
        *,
        state: Optional[str] = None,
        role: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._tasks.values())
            if state:
                items = [t for t in items if t["state"] == state.upper()]
            if role:
                items = [t for t in items if t["role"] == role]
            items.sort(key=lambda t: t["created_at"], reverse=True)
            return [self._public_task_view(t, include_prompt=False) for t in items[:limit]]

    def read_recent_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            if not self.board_path.exists():
                return []
            lines = self.board_path.read_text(encoding="utf-8").splitlines()
            events: List[Dict[str, Any]] = []
            for line in lines[-limit:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                    # Strip full prompt text from log listing to keep payload light
                    if "prompt" in ev:
                        ev = {k: v for k, v in ev.items() if k != "prompt"}
                        ev["prompt_len"] = len(self._tasks.get(ev.get("task_id", ""), {}).get("prompt", ""))
                    events.append(ev)
                except json.JSONDecodeError:
                    continue
            return events

    def state_counts(self) -> Dict[str, int]:
        with self._lock:
            counts: Dict[str, int] = {s: 0 for s in VALID_STATES}
            for t in self._tasks.values():
                s = t["state"]
                counts[s] = counts.get(s, 0) + 1
            counts["TOTAL"] = len(self._tasks)
            return counts

    @staticmethod
    def _public_task_view(task: Dict[str, Any], *, include_prompt: bool) -> Dict[str, Any]:
        view = {k: v for k, v in task.items() if k != "prompt"}
        view["prompt_len"] = len(task.get("prompt", ""))
        now_dt = datetime.now(timezone.utc)
        start_dt = _parse_iso(task.get("running_at")) or _parse_iso(task.get("created_at"))
        end_dt = _parse_iso(task.get("completed_at")) or now_dt
        view["elapsed_sec"] = max(0, int((end_dt - start_dt).total_seconds())) if start_dt else None
        hb_dt = _parse_iso(task.get("last_heartbeat_at"))
        view["heartbeat_age_sec"] = max(0, int((now_dt - hb_dt).total_seconds())) if hb_dt else None
        if include_prompt:
            view["prompt"] = task.get("prompt", "")
        return view
