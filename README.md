# gemini-web-mutiagent

面向 **Gemini Web 任务模式（Task Mode）** 的通用、轻量、解耦多 Agent 蜂巢协同框架。作为「Gemini Web 桥接自治范式」的第三块拼图，它在**不改动** [http_only-sandbox-bridge](https://github.com/winstern1998-commits/http_only-sandbox-bridge)（纯网络传输层）与 [gemini-web-auto-allow](https://github.com/winstern1998-commits/gemini-web-auto-allow)（纯交互防阻塞层）的前提下，通过独立浏览器标签页实现职责隔离、`Explorer → Fixer → Oracle` 闭环协同与实时状态追踪。

## 核心原理：三端协同心智模型

整套系统由 **3 个端** 配合完成，各自职责边界清晰：

| 端 | 部署位置 | 核心职责 |
| :--- | :--- | :--- |
| **调度中枢（VPS）** | 公网 VPS（与 `http_only-sandbox-bridge` 同机反代） | **记账 + 传话**。通过 Caddy/Nginx 将 `/swarm*` 与 `/board*` 反代至独立本地端口（如 `127.0.0.1:8766`，与桥接服务 `8765` 完全解耦），负责任务状态机、首 Prompt 组装、`board.jsonl` 事件持久化与 `/board` 看板。 |
| **执行手（浏览器插件）** | 本地 Edge/Chrome 中的 `gemini-swarm-runner.user.js` + `gemini-web-auto-allow` | **替人点鼠标**。主 Tab 通过单主控锁每 4 秒轮询待派发任务，后台调用 `GM_openInTab` 新开子 Tab、切换 `Task` 模式、免抢焦点注入首 Prompt 并严格单次发送；任务到达终态后自动回收关闭子 Tab。 |
| **大脑 & 干活机** | Gemini 云端沙盒 + 本地 WSL / 内网 GPU / NPU 容器 | **思考 + 执行**。主 Tab（`Orchestrator`）只做拆解、派单、收敛摘要，保持上下文极薄；子 Tab（`Explorer` / `Fixer` / `Oracle`）通过 `http_only-sandbox-bridge` 操作目标环境，完工后回调 `POST /swarm/complete` 提交 ≤10 行摘要与产物路径。 |

## 核心对象 `Task` 的 6 状态流转（状态机 ↔ 真实动作）

系统内唯一的核心对象是 `Task`，每次状态变更都以事件形式追加写入 `data/board.jsonl`（服务端重启自动回放恢复）：

| 状态 | 触发方 | 三端此时在做什么 |
| :--- | :--- | :--- |
| **`PENDING_SPAWN`** | `Orchestrator` 执行 `cli/swarm_dispatch.py` | **VPS** 生成全局 `task_id` 与角色编号会话名（如 `Fixer_3：...`），按「首行标题 + `roles/<role>.md` + 可选 `skills/<skill>.md` + 默认桥接卡片 + 任务规格 + 回传协议」拼装首 Prompt 并入队。 |
| **`SPAWNING`** | 浏览器主 Tab 轮询 `GET /swarm/pending_spawns?claim=true` | **VPS** 原子认领防止并发重复开页；**浏览器插件** 调用 `GM_openInTab('https://gemini.google.com/app#swarm_task_id=<id>&role=<role>', { active: false })` 在后台创建隔离的新子 Tab。 |
| **`RUNNING`** | 新子 Tab 注入首 Prompt 并点击发送 | **子 Tab** 拉取首 Prompt、切 `Task`、写入输入框（无焦点时自动降级为 Quill `<p>` DOM 写入并派发输入事件）、单次点击 `Send message` 后上报 `POST /swarm/task/<id>/running`；随后由 `gemini-web-auto-allow` 接管 `Allow` 确认，**子 Agent** 在沙盒内通过桥接操作目标机器。 |
| **`DONE`** | 子 Agent 调用 `POST /swarm/complete`（或 `cli/swarm_complete.py`） | **VPS** 记录 `status`、≤10 行 `summary`、`artifacts` 及（`Oracle` 专属的）`verdict: PASS/FAIL` 并推送 SSE；**主 Tab** 的 `swarm_wait.py` 立即解除分段阻塞拿到结果；**浏览器插件** 经 `@grant window.close` 与主 Tab `handle.close()` 双保险自动关闭子 Tab。 |
| **`FAILED`** | 子 Agent 上报 `status="error"` | 终态，触发自动关页并通知 `swarm_wait.py` 结束等待。 |
| **`CANCELLED`** | 人工或 `Orchestrator` 调用 `POST /swarm/task/<id>/cancel` | 终态，立即触发主/子 Tab 自动关页并释放资源。 |

## 当前局限与尚未实现的功能

本仓库借鉴了 `oh-my-opencode-slim` 的多 Agent 协同思路，目前聚焦于**最小可用闭环**，以下能力**尚未实现**（后续按需演进）：

1. **暂未实现 Session Reuse（会话复用）与 `task_revive`（断点续跑）**：当前坚持“一任务一新 Tab、完工即关”，用一点重复读文件的成本换取 100% 干净隔离的上下文。
2. **暂未引入扩展角色**：尚未引入 `librarian`（外部文档调研）、`designer`（UI 视觉）、`observer`（截图/PDF OCR）与 `council`（多模型合议），当前聚焦 `orchestrator` / `explorer` / `fixer` / `oracle` 四大核心研发角色。
3. **尚未建立完整的技能自动匹配清单**：暂无类似 `skills-manifest.json` 的自动路由机制，领域技能（如 `skills/ascend_op_dev.md`）目前需由 `Orchestrator` 派单时显式传 `--skill <name>` 挂载。
4. **权限隔离依赖 Prompt 软约束**：由于 Gemini Web 沙盒无法在工具层物理禁用写命令或编辑工具，`explorer` / `oracle` 的只读边界目前靠角色提示词软约束，依赖模型遵从性（尚未在桥接层按角色下发只读 Token）。

## 仓库目录结构

```text
gemini-web-mutiagent/
├── server/          # VPS 端零依赖 Python 3 状态机、首 Prompt 引擎、board.jsonl 持久化与 /board 看板
├── cli/             # 运行在 Gemini 沙盒与目标机器内的零依赖 Python 3 脚本（dispatch / wait / complete / status / bootstrap）
├── userscript/      # gemini-swarm-runner.user.js（主控轮询、后台开页、Task 切换、单次注入、自动关页与一键注入 Orchestrator）
├── roles/           # 角色提示词模板（orchestrator / explorer / fixer / oracle）
├── skills/          # 可拔插领域技能模板（如 ascend_op_dev.md）
├── tests/           # 服务端状态机与 HTTP 生命周期单测
└── docs/            # 部署指南（deployment.md）、实战 SOP（sop.md）与配置示例（bridge_card.example.md / config.example.json）
```

## 快速上手

1. **部署服务端（VPS）**：参考 [docs/deployment.md](docs/deployment.md) 在独立端口启动 `server/swarm_server.py`，按 [docs/bridge_card.example.md](docs/bridge_card.example.md) 配置 `data/bridge_card.md`，并在 Caddy/Nginx 中将 `/swarm*` 与 `/board*` 反代至该端口。
2. **配置 CLI（目标机器 / WSL）**：参考 [docs/config.example.json](docs/config.example.json) 创建 `~/.config/gemini-swarm/config.json`（填入你的公网地址与 VPS 生成的 `data/swarm_token`）。
3. **安装油猴脚本**：浏览器打开 `https://<YOUR_DOMAIN>/swarm/userscript.user.js` 安装，在主 Gemini Tab 左下角 `SWARM MASTER` 浮窗点 `Config` 填入公网地址与 Swarm Token。
4. **5 秒起盘 Orchestrator**：新开一个 Gemini Tab，点击左下角浮窗的 **`+ Orchestrator`** 按钮（自动切 `Task` 并注入总控开场词），在末尾写下任务目标直接回车即可。详见 [docs/sop.md](docs/sop.md)。
