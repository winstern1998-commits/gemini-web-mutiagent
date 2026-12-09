# gemini-web-mutiagent

面向 **Gemini Web 任务模式（Task Mode）** 的轻量、解耦多 Agent 蜂巢协同系统。在绝对不改动 `http_only-sandbox-bridge`（纯网络传输层）与 `gemini-web-auto-allow`（纯交互防阻塞层）的前提下，通过独立浏览器标签页实现职责隔离、`Explorer → Fixer → Oracle` 闭环协同与实时可观测。

## 核心原理：三端协同心智模型

整套系统由 **3 个端** 配合完成，各自职责边界清晰：

| 端 | 物理位置 | 核心职责 |
| :--- | :--- | :--- |
| **调度中枢（VPS）** | `ser867858595636`（`bridge.winstern.uk:2087`） | **记账 + 传话**。通过 Caddy 将 `/swarm*` 与 `/board*` 反代至独立端口 `127.0.0.1:8766`（与原 `8765` 桥接服务完全解耦），负责任务状态机、首 Prompt 组装、`board.jsonl` 事件持久化与 `/board` 看板。 |
| **执行手（浏览器插件）** | 本地 Edge/Chrome 中的 `gemini-swarm-runner.user.js` + `gemini-web-auto-allow` | **替人点鼠标**。主 Tab 通过单主控锁每 4 秒轮询待派发任务，后台调用 `GM_openInTab` 新开子 Tab、切换 `Task` 模式、免抢焦点注入首 Prompt 并严格单次发送；任务到达终态后自动回收关闭子 Tab。 |
| **大脑 & 干活机** | Gemini 云端沙盒 + 本地 WSL / 远端 NPU 容器 | **思考 + 执行**。主 Tab（`Orchestrator`）只做拆解、派单、收敛摘要，保持上下文极薄；子 Tab（`Explorer` / `Fixer` / `Oracle`）通过 `http_only-sandbox-bridge` 操作目标环境，完工后回调 `POST /swarm/complete` 提交 ≤10 行摘要与产物路径。 |

## 核心对象 `Task` 的 6 状态流转（状态机 ↔ 真实动作）

系统内唯一的核心对象是 `Task`，每次状态变更都会以事件形式追加写入 `data/board.jsonl`（服务端重启自动回放恢复）：

| 状态 | 触发方 | 三端此时在做什么 |
| :--- | :--- | :--- |
| **`PENDING_SPAWN`** | `Orchestrator` 执行 `cli/swarm_dispatch.py` | **VPS** 生成全局 `task_id` 与角色编号会话名（如 `Fixer_3：...`），按「首行标题 + `roles/<role>.md` + 可选 `skills/<skill>.md` + 默认桥接卡片 + 任务规格 + 回传协议」拼装首 Prompt 并入队。 |
| **`SPAWNING`** | 浏览器主 Tab 轮询 `GET /swarm/pending_spawns?claim=true` | **VPS** 原子认领防止并发重复开页；**浏览器插件** 调用 `GM_openInTab('https://gemini.google.com/app#swarm_task_id=<id>&role=<role>', { active: false })` 在后台创建隔离的新子 Tab。 |
| **`RUNNING`** | 新子 Tab 注入首 Prompt 并点击发送 | **子 Tab** 拉取首 Prompt、切 `Task`、写入输入框（无焦点时自动降级为 Quill `<p>` DOM 写入并派发输入事件）、单次点击 `Send message` 后上报 `POST /swarm/task/<id>/running`；随后由 `gemini-web-auto-allow` 接管 `Allow` 确认，**子 Agent** 在沙盒内通过桥接操作 WSL/NPU。 |
| **`DONE`** | 子 Agent 调用 `POST /swarm/complete`（或 `cli/swarm_complete.py`） | **VPS** 记录 `status`、≤10 行 `summary`、`artifacts` 及（`Oracle` 专属的）`verdict: PASS/FAIL` 并推送 SSE；**主 Tab** 的 `swarm_wait.py` 立即解除分段阻塞拿到结果；**浏览器插件** 经 `@grant window.close` 与主 Tab `handle.close()` 双保险自动关闭子 Tab。 |
| **`FAILED`** | 子 Agent 上报 `status="error"` | 终态，触发自动关页并通知 `swarm_wait.py` 结束等待。 |
| **`CANCELLED`** | 人工或 `Orchestrator` 调用 `POST /swarm/task/<id>/cancel` | 终态，立即触发主/子 Tab 自动关页并释放资源。 |

## 仓库目录结构

```text
gemini-web-mutiagent/
├── server/          # VPS 端零依赖 Python 3 状态机、首 Prompt 引擎、board.jsonl 持久化与 /board 看板
├── cli/             # 运行在 Gemini 沙盒与 WSL 内的零依赖 Python 3 脚本（dispatch / wait / complete / status / bootstrap）
├── userscript/      # gemini-swarm-runner.user.js（主控轮询、后台开页、Task 切换、单次注入、自动关页与一键注入 Orchestrator）
├── roles/           # 移植并适配自 oh-my-opencode-slim 的角色提示词（orchestrator / explorer / fixer / oracle）
├── skills/          # 可拔插领域技能模板（如 ascend_op_dev.md）
├── tests/           # 服务端状态机与 HTTP 生命周期单测
└── docs/            # 部署指南（deployment.md）与日常实战 SOP（sop.md）
```

## 快速上手

1. **安装油猴脚本**：浏览器打开 `https://bridge.winstern.uk:2087/swarm/userscript.user.js` 安装，并在主 Gemini Tab 左下角 `SWARM MASTER` 浮窗点 `Config` 填入 Swarm Token。
2. **5 秒起盘 Orchestrator**：新开一个 Gemini Tab，点击左下角浮窗的 **`+ Orchestrator`** 按钮（自动切 `Task` 并注入总控开场词），在末尾写下你的任务目标直接回车即可。
3. **详细文档**：
   - VPS 部署与 Caddy 反代：[docs/deployment.md](docs/deployment.md)
   - 日常使用与实战 SOP：[docs/sop.md](docs/sop.md)
