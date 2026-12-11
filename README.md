<div align="center">

# Antigravity Codex MCP (`antigravity-codex-mcp`)

**让 Google Antigravity 无缝调度本机官方 OpenAI Codex：融合 9 步协作治理、两层正交编排控制、独立隔离终审、官方 5h/周额度与重置券管理，内置 Frosted Graphite 侧栏与全局监控大盘。**

**简体中文** · [English](./README.en.md)

[![Forked From](https://img.shields.io/badge/Forked%20From-poliucode%2Fantigravity--codex--mcp-1f6feb?style=flat-square&logo=github)](https://github.com/poliucode/antigravity-codex-mcp)
[![CI](https://github.com/Dabuguo9jiaru/antigravity-codex-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Dabuguo9jiaru/antigravity-codex-mcp/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20(Zero%20Deps)-3776ab?style=flat-square)](https://www.python.org/)
[![Protocol](https://img.shields.io/badge/Protocol-Official%20codex%20app--server-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP Apps](https://img.shields.io/badge/MCP-Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> [!NOTE]
> **项目来源说明（Fork Attribution）**
> 本项目 Fork 并二次开发自 **[poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)**（MIT License）。在完整继承原项目官方直连协议与 Frosted Graphite UI 架构的基础上，重点扩展了 **Antigravity × Codex 9 步协作治理、两层正交编排控制、独立隔离终审、目录白名单并行写隔离与官方重置券管理** 等能力。

---

## 本分支核心增强（v2.3 协作治理与编排增强版）

### 1. 对话级原生隔离 + 启用/关闭开关 + 两层正交编排

彻底解耦 **全局默认（左侧 AGY-Codex 中控台）** 与 **当前对话独立配置（右侧 AGY-Codex 状态栏）**，基于 Antigravity 官方 MCP App 原生 `updateModelContext` 机制自动绑定当前对话，无需手动选项目或粘贴路径，同一项目内同时开多个对话也互不干扰：

- **新对话默认继承全局**：所有新开对话与处于「跟随全局设置」的对话实时继承 **AGY-Codex 中控台** 中的全局默认配置；
- **右侧栏一键独立覆盖（方案 A）**：在当前对话的右侧 **AGY-Codex 状态栏** 修改开关/策略/模型并点「应用到当前对话」后，服务端自动为当前对话创建独立快照（后续全局默认变更不再覆盖本对话），并通过 `updateModelContext` 原生透传给本对话；随时可一键「恢复跟随全局」；
- **启用 / 不使用 Codex 总开关（三级边界）**：全局与单对话均支持一键关闭 Codex（顶栏显示「已关闭 Codex」，后端 5 个执行工具硬拦截 `CODEX_DISABLED` 且不启动 `codex.exe`）；在开启 Codex 的前提下，Antigravity 处于 Low 思考档位时自动短路不调用 Codex。

| 控制层级 | 选项 | 适用场景与行为说明 |
| :--- | :--- | :--- |
| **Codex 模型开关** | **启用 / 不使用 Codex** | 关闭时彻底不调用 Codex（后端硬拦截）；开启后按下方边界与策略执行（反重力 Low 档位自动短路） |
| **任务分级边界（权威策略 `v1`）** | **Track S 简单小任务** / **Track C 大·多·复杂任务** | **全部满足**（单目标 · ≤ 2 个明确文件 · 新增+删除 ≤ 80 行 · 路径清晰 · 零架构/契约变更 · 低风险）→ 两策略均由反重力本地直做，跳过双方案对撞与转译损耗；**命中任一复杂条件**（多任务 / ≥3 文件 / >80 行 / 跨模块或架构契约变更 / 多方案权衡 / 权限·计费·迁移·部署高风险区）→ 进入双方案对撞合并，后端支持 `execution_track` 事前校验与全量 `git_audit` 事后越界审计 |
| **任务调度策略** | **效率优先**（默认） | 简单小任务反重力本地直做；大/多/复杂任务先反重力 + `codex_ask` 双方案对撞拍板 → 前端由反重力写，后端/逻辑/单测派 Codex 执行 → 反重力跑测验收后 `codex_review` 隔离终审 |
| **任务调度策略** | **Codex 优先** | 简单小任务反重力本地直做（避免转译往返损耗；显式点名可直通 Codex）；大/多/复杂任务双方案对撞拍板后，全部开发/重构/测试执行交 Codex → 反重力验收并经 `codex_review` 隔离终审交付 |
| **模型与推理配置** | **分级编排**（默认 · v3） | 按 3 个精准工作阶段自动匹配推理强度：**方案设计 `plan` (`codex_ask`)** / **代码执行 `execute` (`codex_run_task`/`start_task`)** / **独立终审 `review` (`codex_review`)**，支持独立终审模型、高耗模型护栏与自定义说明 |
| **模型与推理配置** | **固定模型** | 所有任务统一使用下方指定的固定模型与推理强度，不做分级切换 |

### 2. 独立隔离代码终审（`codex_review`）
- 每次审查自动创建**全新隔离只读线程**（不复用编码线程上下文，避免“既当运动员又当裁判”），默认上限 2 轮。
- 自动分别采集暂存区与工作区 diff（完整保留 `MM` 双改态与未追踪文件预览，自动跳过符号链接），并按 fail-closed 规则解析结构化 `verdict` / `blockers` / `suggestions`。

### 3. 目录白名单并行写隔离
- `codex_run_task` / `codex_start_task` 支持 `allowed_paths` 与 `forbidden_paths`，按 Git 根目录与跨平台大小写归一化加锁。
- 当目录互不相交时，允许 Antigravity（如前端/文案）与 Codex（如后端/测试）在同一仓库安全并行写入；发生路径重叠时自动拒绝。

### 4. 官方免费重置券管理（100% 原生 RPC）
- 直接调用 OpenAI 官方 `account/rateLimitResetCredit/consume` RPC（零逆向、零抓包）：
  - **手动用卡（`codex_app_consume_reset_credit`）**：在侧边栏抽屉与全局大盘「编排与策略」Tab 提供二次确认按钮与持久化幂等键保护，防止重复扣卡。
  - **策略自动用卡（`codex_use_reset_credit`）**：需同时满足 4 项 fail-closed 硬条件（已开启开关、5h 剩余阈值、周剩余阈值、距周重置小时数），支持 `dry_run` 预检。

### 5. 右侧 AGY-Codex 状态栏 与全局 AGY-Codex 中控台 UI 升级
- **右侧 AGY-Codex 状态栏**：顶栏新增 5h/7d 实时额度胶囊、重置卡余量与策略状态胶囊；支持内联展开「额度与重置卡」「模型与编排控制」抽屉；修复窄栏水平溢出并支持按「当前会话 / 全部项目 / 具体项目」筛选视图。
- **全局 AGY-Codex 中控台**：新增第 4 个 **「编排与策略」** 标签页（与右侧栏共享同一份后端配置与重置券通道），并在 **「系统与线程」** 新增 **「版本与插件更新」** 卡片，支持手动检查更新、二次确认一键快进更新（`git pull --ff-only`，工作区有未提交修改自动拦截保护）以及可选的「打开面板时自动检查更新」开关（默认关闭，不静默联网）。

---

## 官方协议直连 · 无风控与封号风险说明

> [!IMPORTANT]
> **本项目 100% 基于 OpenAI 官方本地客户端与官方 `codex app-server --stdio` 协议运行，绝非逆向网页版、抓包 Cookie、劫持 OAuth 或第三方中转反代。**

| 安全维度 | 本项目 (`antigravity-codex-mcp`) | 常见非官方反代 / Cookie 逆向工具 |
| :--- | :--- | :--- |
| **底层协议** | OpenAI 官方 `codex app-server --stdio` | 逆向网页接口 / 非公开私有 API |
| **凭证处理** | 不接触任何凭证，完全由官方 CLI 管理 | 提取并转发 ChatGPT Cookie / OAuth Token |
| **网络链路** | 本机官方 `codex` 进程直连 OpenAI | 经由第三方代理服务器 / 共享号池 |
| **遥测隐私** | 仅存本机 JSONL / 偏好 JSON 文件，零外传 | 常在远程中转端留存请求日志 |
| **账号安全性** | **无非官方接入封号 / 风控风险**（遵循官方正常配额） | 高风控，极易触发异常风控或封号 |

> 提示：如需切换为官方 API Key 按量计费模式，可设置环境变量 `CODEX_ALLOW_API_KEY=1`。

---

## 架构与协作工作流

在 Fork 原项目的基础上，本分支重点优化了 **人 × Antigravity (Gemini 4 Neon) × Codex (GPT)** 的 9 步分工调度与模型管理闭环：人负责提需求、拍板与验收，Antigravity 负责沟通转译、架构与前端交付，Codex 负责后端逻辑实现与独立隔离终审（最多 2 轮），并结合上方「任务调度策略 × 模型与推理配置」动态控制调用时机与推理强度：

![Antigravity x Codex 9-Step Workflow](./docs/images/antigravity-codex-workflow.jpg)

```mermaid
flowchart LR
    subgraph AGY["Google Antigravity"]
        P["主模型 / Orchestrator<br/>读取 codex-orchestrator Rule & Skill"]
        SB["右侧 AGY-Codex 状态栏<br/>7 态粒子球 · 额度/策略胶囊 · 内联配置抽屉"]
        DB["全局 AGY-Codex 中控台<br/>概览 · 历史 · 系统与线程 · 编排与策略"]
    end

    subgraph MCP["antigravity-codex-mcp (零依赖 Python)"]
        SRV["run_server.py<br/>21 MCP Tools + SEP-1865 Apps"]
        PKG["codex_mcp/ 核心模块<br/>client · prefs · git_audit · discovery · telemetry"]
    end

    CODEX["本机 OpenAI 官方 Codex<br/>codex app-server --stdio<br/>(rateLimits / resetCredit / turns)"]

    P -->|"按任务调度策略派发编码 / 隔离终审"| SRV
    SB <-->|"app-only 工具轮询与配置保存 (0 Token)"| SRV
    DB <-->|"app-only 工具轮询与用卡控制 (0 Token)"| SRV
    SRV <--> PKG
    PKG <-->|"官方本地 JSON-RPC"| CODEX
```

---

## 界面预览（v2.3 Frosted Graphite UI）

两套视图职责彻底分离，自动跟随宿主深/浅主题（零首帧白闪），支持一键 **`EN / 中文`** 切换。

### 1. 右侧辅助面板（AGY-Codex 状态栏 · 顶栏额度/策略胶囊 + 内联编排抽屉 + 项目筛选）
![AGY-Codex 状态栏 Orchestration Drawer](./docs/images/sidebar-orchestration-drawer.png)

### 2. 全局监控大盘 — 编排与策略（两层正交编排控制 + 官方重置券手动/自动策略）
![AGY-Codex 中控台 Orchestration and Policy](./docs/images/monitor-orchestration-policy.png)

### 3. 全局监控大盘 — 概览（官方 5h/周额度实时同步、KPI、7 天趋势与协议健康）
![AGY-Codex 中控台 Overview](./docs/images/monitor-overview.png)

### 4. 全局监控大盘 — 深色主题（Dark）
![AGY-Codex 中控台 Dark](./docs/images/dashboard-dark.png)

---

## 快速开始

### 1. 前置条件
- Python **3.11+**（推荐 Python 3.13，**零外部依赖**，无需 `pip install`）
- 本机已安装并登录 **OpenAI 官方 Codex**（桌面版或 CLI 均可，确认 `codex login` 状态正常）

### 2. 克隆仓库并注册 MCP

```powershell
git clone https://github.com/Dabuguo9jiaru/antigravity-codex-mcp.git
```

打开 Antigravity 全局 MCP 配置文件 `~/.gemini/config/mcp_config.json`，参考 [examples/mcp_config.json](./examples/mcp_config.json) 添加 `"codex"` 服务（将路径替换为你的实际克隆路径）：

```json
{
  "mcpServers": {
    "codex": {
      "command": "python",
      "args": [
        "C:/path/to/antigravity-codex-mcp/run_server.py"
      ],
      "env": {
        "CODEX_PRIMARY_MODEL": "gpt-6.2-sol",
        "CODEX_QUOTA_WARN_PERCENT": "80"
      },
      "enabled": true,
      "tools": {
        "codex_list_models": { "approval_mode": "approve" },
        "codex_ask": { "approval_mode": "approve" },
        "codex_run_task": { "approval_mode": "approve" },
        "codex_start_task": { "approval_mode": "approve" },
        "codex_review": { "approval_mode": "approve" },
        "codex_generate_image": { "approval_mode": "approve" },
        "codex_task_status": { "approval_mode": "approve" },
        "codex_cancel_task": { "approval_mode": "approve" },
        "codex_manage_threads": { "approval_mode": "approve" },
        "codex_open_monitor": { "approval_mode": "approve" },
        "codex_open_status": { "approval_mode": "approve" },
        "codex_use_reset_credit": { "approval_mode": "approve" },
        "codex_get_telemetry": { "approval_mode": "approve" },
        "codex_clear_telemetry": { "approval_mode": "approve" },
        "codex_app_health": { "approval_mode": "approve" },
        "codex_app_quota": { "approval_mode": "approve" },
        "codex_app_models": { "approval_mode": "approve" },
        "codex_app_threads": { "approval_mode": "approve" },
        "codex_app_get_prefs": { "approval_mode": "approve" },
        "codex_app_set_prefs": { "approval_mode": "approve" },
        "codex_app_consume_reset_credit": { "approval_mode": "approve" },
        "codex_app_check_update": { "approval_mode": "approve" },
        "codex_app_apply_update": { "approval_mode": "approve" }
      }
    }
  }
}
```

运行一键环境自检与后续版本同步：

```powershell
# 环境自检
python run_server.py --doctor

# 检查是否有新版本（默认不静默联网）
python run_server.py --check-update

# 一键安全快进更新（同步后端 + 预构建前端 UI，无需安装 Node.js）
python run_server.py --update
```

### 3. 开启 Orchestrator 协作规则与 Session Hook（推荐）
将仓库自带的规则与 Skill 模板复制到 Antigravity 全局配置目录：
- Rule：[examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- Skill：[examples/skills/codex-orchestration/SKILL.md](./examples/skills/codex-orchestration/SKILL.md) → `~/.gemini/config/skills/codex-orchestration/SKILL.md`
- PreToolUse Hook（可选，防漏传 `session_key` 兜底）：参考 [examples/hooks/hooks.json](./examples/hooks/hooks.json)，将 `codex-session-key` 合并至 `~/.gemini/config/hooks.json` 并将命令中的路径改为本机 `examples/hooks/inject_session_key.py` 绝对路径（仅针对 `codex` / `codex-dev` / `codex-mcp` 的 7 个会话工具在 `session_key` 缺失、`null` 或空白且宿主 `conversationId` 符合 `^[A-Za-z0-9][A-Za-z0-9._:-]{2,63}$` 时自动注入，不影响其他 MCP 服务）。

重启 Antigravity 后即可生效。

---

## MCP 工具与资源一览（共 23 个工具）

| 名称 | 类型 | 可见性 | 说明 |
| :--- | :--- | :--- | :--- |
| `codex_list_models` | 只读查询 | Model | 列出本机官方 Codex 可用模型、推理等级、默认配置与当前 `user_prefs` |
| `codex_ask` | 只读问答 | Model | 只读技术咨询、架构二审、根因分析与代码评审（聊天内零卡片干扰） |
| `codex_run_task` | 同步任务 | Model | 在指定 `cwd` 执行编码任务（支持 `task_tier` 与 `allowed_paths`/`forbidden_paths` 写隔离），返回精简 JSON、`changed_files` 与 `diff_stat` |
| `codex_start_task` | 异步任务 | Model | 后台启动长耗时任务并立即返回 `job_id`（支持 `task_tier` 与目录白名单隔离） |
| `codex_review` | 隔离终审 | Model | 在全新只读线程对指定目录/变更执行结构化代码终审，返回 `verdict`、`blockers`、`suggestions`（最多 2 轮） |
| `codex_generate_image` | 图像生成 | Model | 按需调用 Codex 生成参考图或插图（配额紧张时可优先使用 Antigravity 内置生图） |
| `codex_task_status` | 状态查询 | Model | 查询异步任务实时进度、模型、耗时与最终结果 |
| `codex_cancel_task` | 任务控制 | Model + App | 中断运行中的异步任务 |
| `codex_manage_threads` | 会话管理 | Model | 查看活跃 `thread_id`、关闭或重置 `app-server` 进程 |
| `codex_open_monitor` | Dashboard | Model + 全局 | 打开完整全局 **AGY-Codex 中控台**（额度、KPI、7 天趋势、历史、线程管控、编排与策略） |
| `codex_open_status` | Sidebar | Model + 右侧 | 在右侧辅助面板打开 **AGY-Codex 状态栏**（7 态粒子球、顶栏额度/策略胶囊、内联配置抽屉与项目筛选） |
| `codex_use_reset_credit` | 重置券策略 | Model | 满足 4 项 fail-closed 策略条件时调用官方 `account/rateLimitResetCredit/consume` 消耗重置券（支持 `dry_run`） |
| `codex_get_telemetry` | 数据拉取 | App-only | 供面板轮询实时在途调用、7 天趋势、统计与历史（零主模型 Token） |
| `codex_clear_telemetry` | 数据清理 | App-only | 清空本地持久化遥测记录 |
| `codex_app_health` | 健康诊断 | App-only | 供面板展示官方协议直连状态、认证模式、二进制路径与 UI 产物健康度 |
| `codex_app_quota` | 官方额度 | App-only | 通过官方 `account/rateLimits/read` 读取 5 小时额度与周额度（60s 缓存 + SWR 磁盘缓存，零主模型 Token） |
| `codex_app_models` | 模型列表 | App-only | 供「系统与线程」及编排面板读取本机 Codex 模型矩阵 |
| `codex_app_threads` | 线程管控 | App-only | 供「系统与线程」面板列出、关闭或重置 `app-server` 线程 |
| `codex_app_get_prefs` | 偏好读取 | App-only | 读取持久化的任务调度策略、5 档推理配置与自动用卡策略 |
| `codex_app_set_prefs` | 偏好保存 | App-only | 保存侧边栏或大盘修改的编排与重置券策略 |
| `codex_app_consume_reset_credit` | 手动用卡 | App-only | 经界面二次确认后调用官方 RPC 消耗免费重置券（携带幂等键） |
| `codex_app_check_update` | 检查更新 | App-only | 对比本地 Git 仓库与上游最新提交（默认由用户手动点击触发，不静默联网） |
| `codex_app_apply_update` | 一键更新 | App-only | 工作区干净时执行 `git pull --ff-only` 同步后端与预构建前端，并提示是否需重启 Antigravity |

---

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `CODEX_BIN` | 自动探测 | 显式指定官方 `codex.exe`（或 `codex`）可执行文件路径 |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol` | 默认主力 Codex 模型（同时用于高耗模型护栏基准） |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5 小时额度已用百分比告警阈值（达到阈值后在响应中附带提醒，不强制降档推理强度） |
| `CODEX_ALLOW_API_KEY` | 未开启 | 设为 `1` / `true` 时使用官方 `OPENAI_API_KEY` / `CODEX_API_KEY` 按量计费 |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | 自定义本机遥测历史文件路径 |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `ask=600` / `run=900` / `start=1800` | 全局覆盖默认空闲无响应超时（秒）；Codex 持续输出推理或工具事件时会自动续期 |

---

## 二次开发与测试

```powershell
# 运行 Python 单元测试（零依赖，49 项用例，重置券测试 100% Mock 不消耗真实额度）
python -m unittest discover -s tests -v

# 修改 ui/src/ 后重新打包单文件 UI
cd ui && npm install && npm run build
```

版本变更记录请参见 [CHANGELOG.md](./CHANGELOG.md)。

---

## 致谢与协议

- **Fork 来源（上游项目）**：[poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp) — 感谢原作者打造的零依赖官方协议 MCP 服务端与精美的 Frosted Graphite 监控面板。
- **开源协议**：本项目沿用原仓库的 [MIT License](./LICENSE)。
