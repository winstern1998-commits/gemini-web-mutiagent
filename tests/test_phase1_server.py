"""Unit and HTTP integration tests for Phase 1 swarm_server."""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from server.prompt_builder import PromptBuilder
from server.state_store import SwarmStateStore
from server.swarm_server import SwarmHTTPServer


class TestPhase1SwarmServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmpdir.name) / "data"
        self.roles_dir = Path(__file__).resolve().parent.parent / "roles"
        self.skills_dir = Path(__file__).resolve().parent.parent / "skills"
        self.token = "test-secret-token-123"
        self.store = SwarmStateStore(self.data_dir / "board.jsonl")
        self.builder = PromptBuilder(
            roles_dir=self.roles_dir,
            skills_dir=self.skills_dir,
            public_url="https://bridge.example.com:2087",
        )
        self.server = SwarmHTTPServer(
            ("127.0.0.1", 0),
            self.store,
            self.builder,
            self.token,
            "https://bridge.example.com:2087",
        )
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmpdir.cleanup()

    def _req(self, method: str, path: str, body=None, auth: bool = True):
        headers = {}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_full_lifecycle_and_jsonl_replay(self) -> None:
        # 1. Public health
        st, body = self._req("GET", "/swarm/health", auth=False)
        self.assertEqual(st, 200)
        self.assertTrue(body["ok"])

        # 2. Unauthorized rejected
        st, _ = self._req("GET", "/swarm/pending_spawns", auth=False)
        self.assertEqual(st, 401)

        # 3. Dispatch
        st, task = self._req(
            "POST",
            "/swarm/dispatch",
            {"role": "oracle", "spec": "Audit diff X"},
        )
        self.assertEqual(st, 201)
        tid = task["task_id"]
        self.assertEqual(task["state"], "PENDING_SPAWN")

        # 4. Pending spawns & atomic claim
        st, pend = self._req("GET", "/swarm/pending_spawns")
        self.assertEqual(st, 200)
        self.assertEqual(pend["count"], 1)

        st, claimed = self._req("POST", f"/swarm/task/{tid}/claim", {"runner_id": "runner-1"})
        self.assertEqual(st, 200)
        self.assertEqual(claimed["state"], "SPAWNING")

        # Double claim returns 409
        st, _ = self._req("POST", f"/swarm/task/{tid}/claim", {"runner_id": "runner-2"})
        self.assertEqual(st, 409)

        # 5. Fetch synthesized prompt
        st, pdata = self._req("GET", f"/swarm/task/{tid}/prompt")
        self.assertEqual(st, 200)
        self.assertIn("Audit diff X", pdata["prompt"])
        self.assertIn("verdict", pdata["prompt"])

        # 6. Mark running
        st, running = self._req(
            "POST",
            f"/swarm/task/{tid}/running",
            {"runner_id": "runner-1", "tab_url": "https://gemini.google.com/app#swarm_task_id=" + tid},
        )
        self.assertEqual(st, 200)
        self.assertEqual(running["state"], "RUNNING")

        # 6b. Sub-agent & tab heartbeat
        code, hb_tab = self._req(
            "POST",
            f"/swarm/task/{tid}/heartbeat",
            {"source": "tab", "note": "generating (dom_chars=1200)", "is_generating": True, "dom_chars": 1200},
            auth=True,
        )
        self.assertEqual(code, 200)
        self.assertEqual(hb_tab["heartbeat_count"], 1)
        self.assertEqual(hb_tab["last_heartbeat_source"], "tab")
        self.assertTrue(hb_tab["is_generating"])
        self.assertIsNotNone(hb_tab["heartbeat_age_sec"])

        code, hb_agent = self._req(
            "POST",
            "/swarm/heartbeat",
            {"task_id": tid, "source": "agent", "note": "compiling op_kernel"},
            auth=True,
        )
        self.assertEqual(code, 200)
        self.assertEqual(hb_agent["heartbeat_count"], 2)
        self.assertEqual(hb_agent["last_heartbeat_source"], "agent")
        self.assertEqual(hb_agent["last_heartbeat_note"], "compiling op_kernel")

        # 7. Human steer
        st, steered = self._req("POST", "/swarm/human_steer", {"task_id": tid, "message": "Check edge case"})
        self.assertEqual(st, 200)
        self.assertEqual(len(steered["steer_messages"]), 1)

        # 8. Complete
        st, done = self._req(
            "POST",
            "/swarm/complete",
            {"task_id": tid, "status": "success", "verdict": "PASS", "summary": "All checks passed", "artifacts": ["/tmp/diff.patch"]},
        )
        self.assertEqual(st, 200)
        self.assertEqual(done["state"], "DONE")
        self.assertEqual(done["verdict"], "PASS")

        # 9. Reload from board.jsonl preserves full state
        reloaded = SwarmStateStore(self.data_dir / "board.jsonl")
        t2 = reloaded.get_task(tid)
        self.assertIsNotNone(t2)
        self.assertEqual(t2["state"], "DONE")
        self.assertEqual(t2["verdict"], "PASS")
        self.assertEqual(len(t2["steer_messages"]), 1)


if __name__ == "__main__":
    unittest.main()
