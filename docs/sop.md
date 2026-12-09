# gemini-web-mutiagent 实战 SOP（标准操作流程）

## 1. 日常使用前置条件（一次性确认）
1. 浏览器（Edge/Chrome）已安装以下两个独立油猴脚本：
   - [gemini-web-auto-allow](https://github.com/winstern1998-commits/gemini-web-auto-allow)（自动点 `Allow` 与防休眠）
   - `gemini-swarm-runner.user.js`（打开 `https://<YOUR_DOMAIN>/swarm/userscript.user.js` 一键安装/更新）
2. 至少保持 **1 个 Gemini 主 Tab 处于打开状态**，且：
   - 左下角 `SWARM MASTER` 浮窗已点击 `Config` 填入你的公网地址与 Swarm Token（位于 VPS `data/swarm_token` 或本机 `~/.config/gemini-swarm/config.json`）；
   - 保持 `Poll: ON` 与 `Tab: BG (active:false)`（纯后台不抢焦点）；
   - **不要折叠** Gemini 所在的浏览器标签页分组，并建议在浏览器节能设置中将 `gemini.google.com` 加入「永不休眠」白名单。

## 2. 5 秒起盘一个新项目（推荐方式：浏览器一键注入）
1. 打开一个新的 `https://gemini.google.com/app` 标签页作为本次项目的 **Orchestrator 主 Tab**。
2. 点击左下角 `SWARM MASTER` 浮窗里的 **`+ Orchestrator`** 按钮：
   - 插件会自动从 VPS 拉取最新的 `roles/orchestrator.md` + 默认桥接卡片 + Swarm CLI 速查；
   - 自动切换 `Task` 模式并将完整总控开场词填入输入框（**不会自动发送**）。
3. 在输入框最底部的 `【本轮任务目标】：` 后面直接写下你的需求，按回车发送即可开始多 Agent 协同！

> 备选（终端方式）：在本地机器运行 `python3 <REPO_DIR>/cli/swarm_bootstrap.py` 即可打印相同的开场词。

## 3. 典型多 Agent 闭环节奏
- **Tier 0（≤20 行低风险小改动）**：Orchestrator 直接改完并跑单测，不开子 Tab。
- **Tier 1（1–2 文件、无安全/核心算法风险）**：Orchestrator 派发 `Fixer` 完成改动并跑通自动化测试，跳过 `Oracle`。
- **Tier 2（安全/鉴权/DOM 拼接、核心算法/NPU 算子、≥3 文件或 ≥80 行 diff）**：
  1. `Explorer`（只读）定位根因、行号与修改方案；
  2. `Fixer`（按需挂载 `--skill <skill_name>`）落地修改、跑测并导出 `git diff` 补丁与测试日志；
  3. `Oracle`（强隔离，仅看原始规格 + `git diff` + 测试日志）独立裁决 `PASS` 或 `FAIL`；
  4. 若 `FAIL`，Orchestrator 提取阻塞项派发新一轮 `Fixer` 返工，直到 `Oracle` 返回 `PASS`。

## 4. 常用排查命令
```bash
cd <REPO_DIR>

# 查看所有任务与统计
python3 cli/swarm_status.py --limit 15

# 查看单个任务详情（含完整首 Prompt）
python3 cli/swarm_status.py --task-id <task_id> --include-prompt

# 查看最近事件流水（board.jsonl）
python3 cli/swarm_status.py --events --limit 20

# 取消卡住的任务（会自动触发浏览器关闭对应子 Tab）
python3 cli/swarm_status.py --cancel <task_id> --reason "manual cancel"
```
