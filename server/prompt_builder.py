"""First-prompt synthesizer combining role, skill, bridge card, spec, and completion protocol."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional


SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class PromptBuilder:
    """Assembles the bootstrap prompt injected into newly spawned Gemini Task tabs."""

    def __init__(
        self,
        roles_dir: Path,
        skills_dir: Path,
        public_url: str,
        default_bridge_card: str = "",
    ) -> None:
        self.roles_dir = Path(roles_dir)
        self.skills_dir = Path(skills_dir)
        self.public_url = public_url.rstrip("/")
        self.default_bridge_card = default_bridge_card.strip()

    def _read_template(self, base_dir: Path, name: str) -> Optional[str]:
        if not name or not SAFE_NAME_RE.match(name):
            return None
        fname = name if name.endswith(".md") else f"{name}.md"
        path = (base_dir / fname).resolve()
        if not str(path).startswith(str(base_dir.resolve())):
            return None
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
        return None

    def build(
        self,
        *,
        task_id: str,
        role: str,
        spec: str,
        skill: Optional[str] = None,
        parent_task_id: Optional[str] = None,
        bridge_card: Optional[str] = None,
        swarm_token: Optional[str] = None,
        session_title: Optional[str] = None,
    ) -> str:
        sections = []

        header_lines = []
        if session_title:
            clean_title = session_title.strip()
            header_lines.append(f"# {clean_title}")
            header_lines.append(f"请将本会话标题命名为：{clean_title}")
            header_lines.append("")
            header_lines.append(f"- **Task ID**: `{task_id}`")
            header_lines.append(f"- **Role**: `{role}`")
        else:
            header_lines.extend([
                f"# Swarm Task Assignment (`{task_id}`)",
                f"- **Role**: `{role}`",
            ])
        if skill:
            header_lines.append(f"- **Skill**: `{skill}`")
        if parent_task_id:
            header_lines.append(f"- **Parent Task**: `{parent_task_id}`")
        sections.append("\n".join(header_lines))

        role_tpl = self._read_template(self.roles_dir, role)
        if role_tpl:
            sections.append(f"## Role Guidelines\n\n{role_tpl}")
        else:
            sections.append(
                f"## Role Guidelines\n\nAct as the `{role}` sub-agent. "
                "Focus strictly on the assigned specification and report a concise structured result."
            )

        if skill:
            skill_tpl = self._read_template(self.skills_dir, skill)
            if skill_tpl:
                sections.append(f"## Domain Skill (`{skill}`)\n\n{skill_tpl}")

        effective_bridge = (bridge_card if bridge_card is not None else self.default_bridge_card).strip()
        if effective_bridge:
            sections.append(f"## Environment & Bridge Card\n\n{effective_bridge}")

        sections.append(f"## Task Specification\n\n{spec.strip()}")

        complete_url = f"{self.public_url}/swarm/complete"
        heartbeat_url = f"{self.public_url}/swarm/task/{task_id}/heartbeat"
        token_hint = swarm_token or "<SWARM_TOKEN>"
        verdict_line = (
            '- For `oracle` role, you MUST include `"verdict": "PASS"` or `"verdict": "FAIL"`.\n'
            if role.lower() == "oracle"
            else ""
        )
        protocol = (
            "## Completion Protocol (MANDATORY)\n\n"
            "When you finish the task (whether succeeded or failed), report completion back to the swarm server "
            "using `swarm_complete.py` (if available) or a direct `curl` POST to:\n"
            f"- Endpoint: `POST {complete_url}`\n"
            f"- Header: `Authorization: Bearer {token_hint}`\n"
            "- JSON payload:\n"
            "```json\n"
            "{\n"
            f'  "task_id": "{task_id}",\n'
            '  "status": "success",\n'
            '  "summary": "Concise summary in <= 10 lines",\n'
            '  "artifacts": ["path/or/url"]\n'
            "}\n"
            "```\n"
            f"{verdict_line}"
            "- Keep `summary` strictly within 10 lines.\n"
            "- Do NOT exit without submitting the completion payload.\n\n"
            "### Progress Heartbeat (Recommended for tasks > 3 min)\n"
            f"At major milestones (e.g. build started, running test suite, debugging error), report a brief heartbeat via `POST {heartbeat_url}` "
            f'(same Bearer token) with `{{"note": "<short progress>", "source": "agent"}}` or `python3 cli/swarm_heartbeat.py --task-id {task_id} --note "..."` '
            "so the Orchestrator knows you are actively working."
        )
        sections.append(protocol)

        return "\n\n---\n\n".join(sections) + "\n"

    def build_orchestrator_bootstrap(self, *, swarm_token: Optional[str] = None) -> str:
        sections = []
        role_tpl = self._read_template(self.roles_dir, "orchestrator")
        if role_tpl:
            sections.append(role_tpl)
        else:
            sections.append("You are the Orchestrator for Gemini Web Swarm.")

        if self.default_bridge_card:
            sections.append(f"## Environment & Bridge Card\n\n{self.default_bridge_card}")

        token_hint = swarm_token or "<SWARM_TOKEN>"
        cli_guide = (
            "## Swarm Control Cheatsheet\n\n"
            f"- Swarm URL: `{self.public_url}`\n"
            f"- Swarm Token: `{token_hint}`\n"
            "- CLI config file: `~/.config/gemini-swarm/config.json` (or `SWARM_URL` / `SWARM_TOKEN` env vars).\n"
            "- Dispatch sub-agent: `python3 cli/swarm_dispatch.py --role <explorer|fixer|oracle> --title \"简短标题\" [--skill ascend_op_dev] --spec \"...\"`\n"
            "- Wait (90-120s segments): `python3 cli/swarm_wait.py --task-id <id> --timeout 100`\n"
            "- Inspect / Cancel: `python3 cli/swarm_status.py [--task-id <id>] [--cancel <id>]`"
        )
        sections.append(cli_guide)
        sections.append("## 【本轮任务目标】\n\n")
        return "\n\n---\n\n".join(sections)
