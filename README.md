# gemini-web-mutiagent

面向 **Gemini Web 任务模式（Task Mode）** 的通用、轻量、解耦多 Agent 蜂巢协同框架（零第三方 Python 依赖）。

作为「Gemini Web 桥接自治范式」的第三块拼图，它在**不改动** [http_only-sandbox-bridge](https://github.com/winstern1998-commits/http_only-sandbox-bridge)（网络传输层）与 [gemini-web-auto-allow](https://github.com/winstern1998-commits/gemini-web-auto-allow)（交互放行层）的前提下，利用独立浏览器标签页实现职责隔离、`Explorer → Fixer → Oracle` 闭环协同与实时任务看板。

---

## 一、我需要用它吗？（项目背景与适用场景）

如果你已经用 `http_only-sandbox-bridge` + `gemini-web-auto-allow` 跑通了单会话远程干活，日常简单任务其实已经够用。但在复杂研发任务中，**单标签页自治**很快会撞到 3 个天花板：

1. **上下文迅速腐烂**：翻几十个文件、跑十几轮测试后，单会话上下文塞满历史日志，模型注意力漂移、修改质量明显下降。
2. **缺乏独立审查（既当运动员又当裁判）**：同一个会话自己写代码、自己做 Review，容易沿用错误的先验假设，漏掉边界与安全问题。
3. **调研与改动耦合**：长链路排查会污染实施阶段的上下文，且无法按角色分工。

**怎么判断自己要不要装？**

| 场景 | 建议方案 |
| :--- | :--- |
| 写小脚本、查单机日志、改 1–2 个文件的常规需求 | 只用 `http_only-sandbox-bridge` + `gemini-web-auto-allow` 即可，**不需要**本仓库 |
| 跨多文件重构、底层算子/核心算法调试、需要“调研 → 改动 → 独立审查打回返工”闭环的复杂工程 | **推荐接入本仓库**，用多标签页隔离上下文并强制独立审查 |

---

## 二、我能用吗？（部署前置条件）

在部署本仓库前，请确认以下 4 项前提已经就绪：

- [ ] **Gemini Web 账号具备任务模式（Task Mode）**：支持云端沙盒执行命令（Google Pro / Ultra 订阅）。
- [ ] **已跑通 [http_only-sandbox-bridge](https://github.com/winstern1998-commits/http_only-sandbox-bridge)**：你已经有一台带公网 HTTPS 域名的 VPS（例如通过 Caddy 反代在 `127.0.0.1:8765`），且你的目标工作机（本地 WSL / 开发机 / 内网 GPU 或 NPU 容器）已连上该桥接。
- [ ] **桌面浏览器已装 [gemini-web-auto-allow](https://github.com/winstern1998-commits/gemini-web-auto-allow)**：Chrome / Edge + Tampermonkey，且自动放行脚本工作正常。
- [ ] **运行环境**：VPS 与目标工作机具备 **Python 3.9+**（无需 `pip install` 任何第三方包）；日常跑任务时需保持一台桌面电脑的 Chrome/Edge 开启（因为浏览器子标签页就是子 Agent 的运行容器）。

---

## 三、怎么部署与上手？（4 步快速跑通）

整套部署横跨 **VPS、目标工作机（WSL/服务器）、桌面浏览器** 三个位置，全程约 5–10 分钟，**不会改动你现有的 `http_only-sandbox-bridge`（端口 `8765`）**。

### Step 1：在公网 VPS 上部署调度服务端（独立端口 `8766`）

1. 克隆仓库并准备默认桥接卡片（填入你现有的 `http_only-sandbox-bridge` 地址、Token 和常用节点 ID，方便所有子 Agent 开箱即连）：
   ```bash
   git clone https://github.com/winstern1998-commits/gemini-web-mutiagent.git /opt/gemini-web-mutiagent
   cd /opt/gemini-web-mutiagent
   mkdir -p data
   cp docs/bridge_card.example.md data/bridge_card.md
   vim data/bridge_card.md   # 填写真实的桥接域名、Bearer Token 与节点 ID
   chmod 600 data/bridge_card.md
   ```
2. 启动服务端（生产环境推荐使用 systemd 常驻，完整配置见 [docs/deployment.md](docs/deployment.md)）：
   ```bash
   python3 server/swarm_server.py \
     --host 127.0.0.1 \
     --port 8766 \
     --data-dir /opt/gemini-web-mutiagent/data \
     --public-url https://<YOUR_DOMAIN> \
     --bridge-card-file /opt/gemini-web-mutiagent/data/bridge_card.md
   ```
   > 首次启动时若未通过 `--token` 或环境变量 `SWARM_TOKEN` 指定密钥，服务端会自动在 `data/swarm_token` 生成一个 48 位随机十六进制 Token（权限 `600`）。记下它，后面两步都要用到：
   > ```bash
   > cat /opt/gemini-web-mutiagent/data/swarm_token
   > ```
3. 在 VPS 现有的 Caddy 配置中追加 `/swarm*` 与 `/board*` 反代规则（原桥接流量继续走 `8765`，互不干扰）：
   ```caddy
   <YOUR_DOMAIN> {
       handle /swarm* {
           reverse_proxy 127.0.0.1:8766 {
               flush_interval -1
           }
       }
       handle /board* {
           reverse_proxy 127.0.0.1:8766 {
               flush_interval -1
           }
       }
       handle {
           reverse_proxy 127.0.0.1:8765 {
               flush_interval -1
           }
       }
   }
   ```
   重载 Caddy 后验证公网连通性：
   ```bash
   curl -fsS https://<YOUR_DOMAIN>/swarm/health
   # 预期返回：{"ok": true, "service": "gemini-web-mutiagent", ...}
   ```

### Step 2：在目标工作机（WSL / 开发服务器）配置 CLI

1. 克隆同一份仓库并写入 CLI 配置文件（参考 [docs/config.example.json](docs/config.example.json)）：
   ```bash
   git clone https://github.com/winstern1998-commits/gemini-web-mutiagent.git ~/projects/gemini-web-mutiagent
   mkdir -p ~/.config/gemini-swarm
   cat > ~/.config/gemini-swarm/config.json << 'EOF'
   {
     "base_url": "https://<YOUR_DOMAIN>",
     "token": "<粘贴 VPS 的 data/swarm_token>"
   }
   EOF
   chmod 600 ~/.config/gemini-swarm/config.json
   ```
2. 验证 CLI 与 VPS 连通：
   ```bash
   python3 ~/projects/gemini-web-mutiagent/cli/swarm_status.py
   # 预期输出：Counts: {"PENDING_SPAWN": 0, ...}
   ```

### Step 3：在桌面浏览器安装油猴脚本

1. 浏览器直接打开 `https://<YOUR_DOMAIN>/swarm/userscript.user.js`，在 Tampermonkey 弹窗中点击**安装**（也可手动导入仓库内的 `userscript/gemini-swarm-runner.user.js`）。
2. 打开 `https://gemini.google.com/app`，左下角会出现 `SWARM MASTER` 浮窗，点击 **`Config`** 填入：
   - **Base URL**：`https://<YOUR_DOMAIN>`
   - **Swarm Token**：Step 1 中 VPS 的 `data/swarm_token`
3. 确认浮窗状态为 **`Poll: ON`** 与 **`Tab: BG (active:false)`**（纯后台拉起子标签页，不抢你当前工作焦点）。
4. **防休眠建议**：在浏览器设置中将 `gemini.google.com` 加入「永不休眠 / 始终保持活动」白名单，且不要折叠 Gemini 所在的标签页分组。

### Step 4：5 秒起盘第一个多 Agent 任务

1. 新开一个 `https://gemini.google.com/app` 标签页作为本次任务的 **Orchestrator（总控）主 Tab**。
2. 点击左下角 `SWARM MASTER` 浮窗的 **`+ Orchestrator`** 按钮：
   - 插件会自动从 VPS 拉取 `roles/orchestrator.md` + 你的默认桥接卡片 + CLI 速查，自动切换 `Task` 模式并将完整开场词填入输入框（**不会自动发送**）。
3. 在输入框底部的 `【本轮任务目标】：` 后面写下你的需求并按回车。
4. 随时可打开 `https://<YOUR_DOMAIN>/board` 查看实时任务看板。更多日常排障命令见 [docs/sop.md](docs/sop.md)。

---

## 四、为什么这样设计？（核心原理与心智模型）

理解下面 3 张图/表，就能完全掌握整个系统是如何运作的。

### 1. 三端协同心智模型

```text
  [大脑：Gemini 主 Tab (Orchestrator)]
        │  ① 拆解任务，调用 cli/swarm_dispatch.py 下单并 swarm_wait 阻塞等待
        ▼
  [调度中枢：VPS swarm_server.py (:8766)]  ◄─── 实时看板 /board (SSE)
        │  ② 组装首 Prompt 入队（PENDING_SPAWN），持久化至 data/board.jsonl
        ▼
  [执行手：桌面浏览器 gemini-swarm-runner.user.js]
        │  ③ 主 Tab 每 4s 轮询认领，后台 GM_openInTab 新开隔离的 Gemini 子 Tab
        │     自动切 Task、免抢焦点注入首 Prompt、严格单次发送
        ▼
  [子 Agent：Gemini 子 Tab (Explorer / Fixer / Oracle)]
        │  ④ 通过 http_only-sandbox-bridge (:8765) 操作 WSL / GPU / NPU 机器
        │  ⑤ 完工后调用 POST /swarm/complete 回传 ≤10 行摘要 + 产物路径
        ▼
  [VPS 收到终态 → 唤醒主 Tab 的 swarm_wait + 通知浏览器自动关闭子 Tab]
```

| 端 | 部署位置 | 一句话职责 |
| :--- | :--- | :--- |
| **调度中枢** | 公网 VPS（`127.0.0.1:8766`） | **记账 + 传话**：维护 `Task` 状态机、拼装首 Prompt、持久化 `board.jsonl`、推送 SSE 看板。 |
| **执行手** | 本地浏览器油猴脚本（`gemini-swarm-runner` + `auto-allow`） | **替人点鼠标**：主控轮询认领、后台开子 Tab、切 `Task`、防重发注入首 Prompt、终态自动关页。 |
| **大脑 & 干活机** | Gemini 云端沙盒 + WSL / GPU / NPU 容器 | **思考 + 执行**：主 Tab 只拆解与收敛摘要（保持上下文极薄）；子 Tab 在隔离上下文里执行并回传精炼结果。 |

### 2. 核心对象 `Task` 的 6 状态流转

系统内唯一的核心实体是 `Task`，所有状态变迁以事件追加写入 `data/board.jsonl`（VPS 重启自动回放恢复）：

| 状态 | 触发方 | 三端此时在做什么 |
| :--- | :--- | :--- |
| **`PENDING_SPAWN`** | 主 Tab 执行 `cli/swarm_dispatch.py` | **VPS** 生成全局 `task_id` 与角色编号会话名（如 `Fixer_3：...`），按「标题 + 角色模板 + 可选技能 + 桥接卡片 + 任务规格 + 回传协议」拼装首 Prompt 并入队。 |
| **`SPAWNING`** | 浏览器主 Tab 轮询 `GET /swarm/pending_spawns?claim=true` | **VPS** 原子认领防并发重复开页；**插件** 后台 `GM_openInTab(..., { active: false })` 拉起隔离的新子 Tab。 |
| **`RUNNING`** | 子 Tab 注入首 Prompt 并点击发送 | **子 Tab** 拉取首 Prompt、切 `Task`、写入输入框（无焦点时自动降级为 Quill `<p>` DOM 写入并派发输入事件）、单次点击 `Send` 后上报 `RUNNING`；`auto-allow` 接管 `Allow`，子 Agent 开始干活。 |
| **`DONE`** | 子 Agent 调用 `POST /swarm/complete`（或 `cli/swarm_complete.py`） | **VPS** 记录 `status`、≤10 行 `summary`、`artifacts` 及 `Oracle` 的 `verdict: PASS/FAIL`；**主 Tab** `swarm_wait.py` 立即唤醒拿到摘要；**插件** 双保险自动关闭子 Tab。 |
| **`FAILED`** | 子 Agent 上报 `status="error"` | 终态，触发自动关页并唤醒主 Tab 处理异常。 |
| **`CANCELLED`** | 人工或主 Tab 调用 `POST /swarm/task/<id>/cancel` | 终态，立即触发主/子 Tab 自动关页释放资源。 |

### 3. 三级审查门禁（避免小题大做）

在 `roles/orchestrator.md` 中内置了分级调度规则，并非所有改动都会重开一轮审查：

- **Tier 0（≤20 行低风险小改动）**：Orchestrator 直接改完并跑单测，不开子 Tab。
- **Tier 1（1–2 文件、无安全/核心算法风险）**：派发 `Fixer` 落地并跑通自动化测试，跳过 `Oracle`。
- **Tier 2（安全/鉴权/DOM 拼接、核心算法/NPU 算子、≥3 文件或 ≥80 行 diff）**：强制走完 `Explorer（只读定位） → Fixer（改动+导出 diff 与测试日志） → Oracle（仅看原始规格 + diff + 测试日志独立裁决 PASS/FAIL）`，若 `FAIL` 则循环返工直至 `PASS`。

---

## 五、当前能力边界与尚未实现的功能

本仓库借鉴了 `oh-my-opencode-slim` 的多 Agent 协同思路，目前聚焦于**最小可用闭环**，以下能力**尚未实现**（后续按需演进）：

1. **暂未实现 Session Reuse（会话复用）与 `task_revive`（断点续跑）**：当前坚持“一任务一新 Tab、完工即关”，用少量重复读文件的成本换取 100% 干净隔离的上下文。
2. **暂未引入扩展角色**：尚未引入 `librarian`（外部文档调研）、`designer`（UI 视觉）、`observer`（截图/PDF OCR）与 `council`（多模型合议），当前聚焦 `orchestrator` / `explorer` / `fixer` / `oracle` 四大核心研发角色。
3. **尚未建立完整的技能自动匹配清单**：暂无类似 `skills-manifest.json` 的自动路由机制，领域技能（如 `skills/ascend_op_dev.md`）目前需由 `Orchestrator` 派单时显式传 `--skill <name>` 挂载。
4. **权限隔离依赖 Prompt 软约束**：由于 Gemini Web 沙盒无法在工具层物理禁用写命令或编辑工具，`explorer` / `oracle` 的只读边界目前靠角色提示词软约束，依赖模型遵从性（尚未在桥接层按角色下发只读 Token）。

---

## 六、仓库目录结构与进阶文档

```text
gemini-web-mutiagent/
├── server/          # VPS 端零依赖 Python 3 状态机、首 Prompt 引擎、board.jsonl 持久化与 /board 看板
├── cli/             # 运行在 Gemini 沙盒与目标机器内的零依赖 Python 3 脚本（dispatch / wait / complete / status / bootstrap）
├── userscript/      # gemini-swarm-runner.user.js（主控轮询、后台开页、Task 切换、单次注入、自动关页与一键注入 Orchestrator）
├── roles/           # 角色提示词模板（orchestrator / explorer / fixer / oracle）
├── skills/          # 可拔插领域技能模板（如 ascend_op_dev.md）
├── tests/           # 服务端状态机与 HTTP 生命周期单测
└── docs/
    ├── deployment.md          # VPS Caddy 反代、systemd 开机自启与 curl 联调指南
    ├── sop.md                 # 日常实战 SOP 与排障命令速查
    ├── bridge_card.example.md # 默认桥接卡片模板
    └── config.example.json    # CLI 配置文件模板
```
