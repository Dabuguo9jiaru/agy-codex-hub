<div align="center">

# AGY-Codex Hub

**Google Antigravity × 本机官方 OpenAI Codex 统一编排中控与双账号管理插件：融合 AGY / Codex 双账号智能自动切号、收起态低额度预警、对话级原生隔离编排、盲测双方案硬护栏、独立隔离终审、官方 5h/周额度与免费重置券管理，内置 Frosted Graphite 风格全局中控台（AGY-Codex Hub）与右侧状态栏（AGY-Codex Status）。**

**简体中文** · [English](./README.en.md)

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/agy-codex-hub?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/agy-codex-hub/releases)
[![CI](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20(Zero%20Deps)-3776ab?style=flat-square)](https://www.python.org/)
[![Protocol](https://img.shields.io/badge/Protocol-Official%20codex%20app--server-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP Apps](https://img.shields.io/badge/MCP-37%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> [!NOTE]
> **项目定位与命名统一（v2.5.0）**
> - **统一品牌名**：仓库与全局中控台为 **AGY-Codex Hub（`agy-codex-hub`）**，右侧辅助栏为 **AGY-Codex Status（AGY-Codex 状态栏）**。
> - **工具名已更新。** 请同步更新 `agy-codex-hub` 的工具列表、规则、技能和 Hook，再重新加载 Antigravity。调用旧名称时，服务端会提示对应的新名称。已有任务、遥测记录、额度决策与 `ui://codex/*` 资源保持兼容。

---

## 核心特性（v2.5.0）

### 1. AGY × Codex 双账号统一管理与智能自动切号
- **桌面端 + 手机端远程可用**：在中控台「账号管理」（双子页切换：`AGY 账号切换` | `Codex 账号切换`）与侧边栏顶部统一管理 **AGY（Google / Gemini）** 与 **Codex（OpenAI）** 双账号体系，手机端远程连接 Antigravity 时也能可视化查看额度并切换电脑端账号。
- **双侧智能自动切号**：
  - **AGY 智能切号**（可选本地 Node 22.4+ 桥接）：任务因 Gemini 额度阻塞且备用号有周额度时自动切换；支持「空闲时优先切至最快周重置账号」开关以最大化利用额度、减少浪费；采用 `codex-mcp-owner.lock` + `codex-dev-owner.lock` 双锁互斥，平滑兼容新旧版本滚动升级。
  - **Codex 多账号轮换池**：支持浏览器 OAuth 登录或从本地 `auth.json` / `CODEX_HOME` 导入多账号；支持按优先级与「最早周重置优先」自动轮换、按账号独立追踪 5h/周重置倒计时与重置卡归属校验。
  - **严格凭证隔离**：AGY 切号仅操作 Antigravity Google 凭据，Codex 切号仅切换本地 Codex Profile，互不干扰。

### 2. 收起态额度不足常驻提醒与一键省流卸流
- **详情未展开也能第一时间感知风险**：
  - **侧边栏收起态**：AGY 与 Codex 摘要条直接显示 `额度偏低` / `额度耗尽` / `5h 保护暂停` 标签与琥珀/红色高亮边框；当 AGY 抽屉未展开且无可用备用号时，账号栏下方自动出现紧凑预警条（显示 `5H / 7D` 剩余百分比 + 一键「切至 Codex 优先」+「查看详情」），展开详情后自动收敛不重复展示。
  - **中控台非详情页**：停留在「概览 / 调用历史 / 系统与线程」等页面时，顶部自动展示 AGY / Codex 紧凑风险提醒条，并在「账号管理」导航标签显示警示圆点；概览页保持专注 Codex 统计，不与 `context-viewer` 重复造轮子。
  - **防误报边界保护**：严格校验真实重置时间戳与快照新鲜度，切号重启中（`restart_pending`）、账号切换瞬间或已跨过重置点的旧缓存不会误报 `0%`。

### 3. 对话级原生隔离 + 两层正交编排 + 统一「保存后生效」保护
- **全局默认 vs 单对话覆写彻底解耦**：基于 Antigravity 原生 MCP App `updateModelContext` 机制自动绑定当前对话，同一项目多对话互不干扰；侧栏可一键覆盖当前对话或「恢复跟随全局」。
- **2×2 均匀开关网格 & 统一草稿防漏保存**：
  - 中控台「编排与策略」与侧边栏「模型调度 / 额度」抽屉内，**所有带保存/应用按钮的设置**均采用统一草稿态：点击调整不会提前写入生效，改动项立即呈现琥珀色边框与 `待保存` 标签，附带 `撤销修改` 按钮与切页/关闭抽屉确认拦截；支持跨卡草稿保留与保存失败就地重试。
  - 默认右侧栏视图支持 `全部实时`（0 Token 本地轮询）与 `跟随对话`。

| 控制层级 | 选项 | 适用场景与行为说明 |
| :--- | :--- | :--- |
| **Codex 模型开关** | **启用 / 停用** | 停用时后端 5 个执行工具硬拦截 `CODEX_DISABLED` 且不启动 `codex.exe`；启用后若 Antigravity 处于 Low 思考档位自动短路不调用 Codex |
| **任务分级边界（服务端权威策略 `v2`）** | **Track S 简单小任务** / **Track C 大·多·复杂任务** | **`balanced` 先判后端准入**（纯前端任务无论大小均由反重力本地完成，归属未明先本地排查，仅涉及后端时按后端改动与契约风险进入判轨）；**全部满足 Track S**（单目标 · ≤ 2 个明确文件 · 新增+删除 ≤ 80 行 · 路径清晰 · 零架构/契约变更 · 低风险）→ 反重力本地直做；**命中任一复杂条件** → 进入双方案对撞合并，后端支持 `execution_track` 事前校验、`git_audit` 事后越界审计与 `policy_only` 零拉起策略查询 |
| **任务调度策略** | **效率优先**（默认） | 纯前端任务（不涉及后端）全程由反重力本地完成（零 Codex 调用）；仅当涉及后端时再按任务大小判轨：简单后端本地直做，复杂后端/契约任务先盲测双方案对撞拍板 → Antigravity 写前端/文案，Codex 写后端/逻辑/单测 → 反重力验收后 `codex-review` 隔离终审 |
| **任务调度策略** | **Codex 优先** | 不区分前后端按整任务判轨：简单任务本地直做（显式点名可直通 Codex）；复杂任务对撞拍板后全部开发/重构/测试交 Codex → 反重力验收并经 `codex-review` 隔离终审交付 |
| **Codex 额度耗尽时** | **退回反重力执行**（默认） / **等待额度重置** / **对话中弹窗询问** | 仅针对 Codex 账号（位于模型调度详情与中控台编排页，不影响 AGY 自身额度处理）：「退回反重力执行」将未完成任务直接退回反重力单模型继续执行（跳过对撞与终审）；「等待额度重置」按重置时间顺延 1 分钟等待额度更新后自动继续任务，无需手动发送“继续”；「对话中弹窗询问」在对话中二选一，确认后满足条件同样自动继续 |
| **模型与推理配置** | **分级编排**（默认 · v3） / **固定模型** | 分级编排按 **方案设计 `plan` (`codex-ask`)** / **代码执行 `execute` (`codex-run-task`/`codex-start-task`)** / **独立终审 `review` (`codex-review`)** 自动匹配思考强度，支持独立终审模型、高耗模型护栏与自定义说明；固定模型则全流程统一锁定模型与强度 |

### 4. 盲测双方案硬护栏、独立隔离终审与 140s 无损软交接
- **盲测双方案硬护栏（`codex-ask(blind_plan=True)`）**：服务端拦截 Plan A 泄露、引导性锚定与跨会话记录读取，确保 Antigravity 与 Codex 产出真正独立的方案后再进行逐项对撞合并。
- **独立隔离代码终审（`codex-review`）**：每次审查创建全新只读线程（最多 2 轮），自动采集暂存区 + 工作区 diff 与未追踪文件预览，fail-closed 输出结构化 `verdict` / `blockers` / `suggestions`。
- **目录白名单并行写隔离**：`codex-run-task` / `codex-start-task` 支持 `allowed_paths` 与 `forbidden_paths`（跨平台大小写归一化路径锁），支持前后端在互不相交目录下安全并行写入。
- **统一任务运行时与 140s 软超时交接**：同步调用超过 140s 自动无损交接为后台任务返回 `job_id`，配合 `codex-task-status` 事件驱动长轮询，彻底避免 Antigravity 宿主 180s 硬超时丢结果。

### 5. 官方免费重置券管理与 Tibo 公告监控
- 100% 直连 OpenAI 官方 `account/rateLimitResetCredit/consume` RPC（零逆向、零抓包）：
  - **手动用卡（`codex-app-consume-reset-credit`）**：二次确认 + UUID 幂等键 + 目标账号绑定校验，防误扣与重复扣卡。
  - **策略自动用卡（`codex-use-reset-credit`）**：支持多场景 OR 组合与 `P1..P9` 优先级自动排序，fail-closed 校验开关、保留张数、5h/周剩余与重置时间，支持 `dry_run` 预检。
  - **Tibo（`@thsottiaux`）监控**：可选监控官方重置公告并在面板提醒刷新额度。

### 6. 实时对话映射、线程生命周期与自适应分页
- **简洁实时会话筛选**：纯标准库只读模块 `codex_mcp/agy_sessions.py` 解析本地 Antigravity 会话标题，概览实时筛选条显示 `文件夹名 · 对话名`；累积 `step_count` 真实呈现任务总步骤数。
- **线程生命周期管理**：列表自动清理已确认删除对话的空闲线程，已归档会话保留 `已归档` 标记并支持一键 `清理已归档`（`prune_archived`）。
- **自适应零滚动历史分页**：中控台「调用历史」按当前屏幕高度动态计算每页条数，分页栏贴底、折叠态无上下滑动条；活跃线程同样支持分页浏览。
- **内建诊断与一键更新**：支持 `--doctor` 配置/Hook 诊断、健康卡片告警展示与 `git pull --ff-only` 一键安全更新（工作区有未提交改动自动保护拦截）。

---

## 官方协议直连 · 无风控与封号风险说明

> [!IMPORTANT]
> **本项目 100% 基于 OpenAI 官方本地客户端与官方 `codex app-server --stdio` 协议运行，绝非逆向网页版、抓包 Cookie、劫持 OAuth 或第三方中转反代。**

| 安全维度 | 本项目 (`AGY-Codex Hub`) | 常见非官方反代 / Cookie 逆向工具 |
| :--- | :--- | :--- |
| **底层协议** | OpenAI 官方 `codex app-server --stdio` | 逆向网页接口 / 非公开私有 API |
| **凭证处理** | 不接触任何远程凭证，完全由官方 CLI 与本机隔离目录管理 | 提取并转发 ChatGPT Cookie / OAuth Token |
| **网络链路** | 本机官方 `codex` 进程直连 OpenAI | 经由第三方代理服务器 / 共享号池 |
| **遥测隐私** | 仅存本机 JSONL / 偏好 JSON 文件，零外传 | 常在远程中转端留存请求日志 |
| **账号安全性** | **无非官方接入封号 / 风控风险**（遵循官方正常配额） | 高风控，极易触发异常风控或封号 |

> 提示：如需切换为官方 API Key 按量计费模式，可设置环境变量 `CODEX_ALLOW_API_KEY=1`。

---

## 架构与协作工作流

![Antigravity x Codex 9-Step Workflow](./docs/images/antigravity-codex-workflow.jpg)

```mermaid
flowchart LR
    subgraph AGY["Google Antigravity (Desktop & Mobile)"]
        P["主模型 / Orchestrator<br/>读取 codex-orchestrator Rule & Skill"]
        SB["AGY-Codex Status (右侧状态栏)<br/>7 态粒子球 · AGY/Codex 摘要与预警 · 内联抽屉"]
        DB["AGY-Codex Hub (全局中控台)<br/>概览 · 账号管理 · 编排与策略 · 调用历史 · 系统与线程"]
    end

    subgraph MCP["AGY-Codex Hub / agy-codex-hub (零依赖 Python)"]
        SRV["run_server.py<br/>37 MCP Tools + SEP-1865 Apps"]
        PKG["codex_mcp/ 核心模块<br/>client · jobs · routing · prefs · account_pool<br/>agy_bridge · agy_sessions · git_audit · doctor · telemetry"]
    end

    CODEX["本机 OpenAI 官方 Codex<br/>codex app-server --stdio"]
    VIEWER["可选 Node 桥接 (codex_mcp/agy/)<br/>联动 antigravity-context-viewer"]

    P -->|"按 Track S/C 与编排策略派发 / 盲测 / 终审"| SRV
    SB <-->|"App-only 轮询与草稿保存 (0 Token)"| SRV
    DB <-->|"App-only 轮询与双账号管控 (0 Token)"| SRV
    SRV <--> PKG
    PKG <-->|"官方本地 JSON-RPC"| CODEX
    PKG -.->|"可选本地 stdio 桥接"| VIEWER
```

---

## 界面预览（Frosted Graphite UI）

自动跟随宿主深/浅主题（零首帧白闪），支持一键 **`EN / 中文`** 切换。

### 1. 右侧辅助面板（AGY-Codex Status · 双账号摘要与预警 + 内联模型调度抽屉）
![AGY-Codex Status Orchestration Drawer](./docs/images/sidebar-orchestration-drawer.png)

### 2. 全局中控台 — 编排与策略（2×2 开关网格、待保存防漏保护 + 官方重置券策略）
![AGY-Codex Hub Orchestration and Policy](./docs/images/monitor-orchestration-policy.png)

### 3. 全局中控台 — 概览（实时会话筛选、官方 5h/周额度、KPI、7 天趋势与协议健康）
![AGY-Codex Hub Overview](./docs/images/monitor-overview.png)

### 4. 全局中控台 — 深色主题（Dark）
![AGY-Codex Hub Dark](./docs/images/dashboard-dark.png)

---

## 快速开始

### 1. 前置条件
- **Python 3.11+**（推荐 Python 3.13，**零外部依赖**，无需 `pip install`）
- 本机已安装并登录 **OpenAI 官方 Codex**（桌面版或 CLI 均可，确认 `codex login` 状态正常）
- **（可选）Node.js 22.4+ & `antigravity-context-viewer`**：仅在需要启用「AGY 账号切换与自动切号」时用到；未安装时 Codex 全部功能仍完全独立运行。

### 2. 克隆仓库并注册 MCP

```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git
```

打开 Antigravity 全局 MCP 配置文件 `~/.gemini/config/mcp_config.json`，参考 [examples/mcp_config.json](./examples/mcp_config.json) 添加 `"agy-codex-hub"` 服务（包含完整 37 个工具白名单，将路径替换为你的实际克隆路径）：

```json
{
  "mcpServers": {
    "agy-codex-hub": {
      "command": "python",
      "args": [
        "C:/path/to/agy-codex-hub/run_server.py"
      ],
      "env": {
        "CODEX_PRIMARY_MODEL": "gpt-6.2-sol",
        "CODEX_QUOTA_WARN_PERCENT": "80"
      },
      "enabled": true
    }
  }
}
```

> 完整工具免确认审批列表请直接复制 [examples/mcp_config.json](./examples/mcp_config.json)。

运行一键环境自检与后续版本同步：

```powershell
# 环境与配置诊断（含 mcp_config.json 与 hooks.json 检查）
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
- PreToolUse Hook（可选，防漏传 `session_key` 兜底）：参考 [examples/hooks/hooks.json](./examples/hooks/hooks.json)，将 `codex-session-key` 合并至 `~/.gemini/config/hooks.json` 并将命令中的路径改为本机 `examples/hooks/inject_session_key.py` 绝对路径（仅针对 `agy-codex-hub` / `agy_codex_hub` / `codex` / `codex-dev` / `codex-mcp` 的 8 个会话工具在 `session_key` 缺失、`null` 或空白时自动注入宿主 `conversationId`，不影响其他 MCP 服务）。

重启 Antigravity 后即可生效。

---

## MCP 工具一览（共 37 个工具）

| 名称 | 分类 | 可见性 | 说明 |
| :--- | :--- | :--- | :--- |
| `codex-list-models` | 只读查询 | Model | 列出本机官方 Codex 可用模型、推理等级、默认配置、`user_prefs`、`routing_policy` 与 `quota_guard` 状态（支持 `policy_only=true` 纯缓存只读策略查询，不启动 `codex.exe` 且无外部刷新副作用） |
| `codex-ask` | 只读问答 / 盲测 | Model | 只读技术咨询、根因分析与独立双方案规划（`blind_plan=True` 启用服务端防锚定硬护栏） |
| `codex-run-task` | 同步任务 | Model | 在指定 `cwd` 执行编码任务（支持 `execution_track`、`allowed_paths`/`forbidden_paths` 写隔离与 140s 软交接） |
| `codex-start-task` | 异步任务 | Model | 后台启动长耗时任务并立即返回 `job_id`（支持目录白名单隔离） |
| `codex-review` | 隔离终审 | Model | 在全新只读线程执行结构化代码终审，返回 `verdict`、`blockers`、`suggestions`（最多 2 轮） |
| `codex-generate-image` | 图像生成 | Model | 按需调用 Codex 生成参考图或插图（额度紧张时提示回退 Antigravity 生图） |
| `codex-task-status` | 状态查询 | Model | 事件驱动轮询异步/交接任务进度、模型、耗时与最终结果 |
| `codex-cancel-task` | 任务控制 | Model + App | 中断运行中的异步任务 |
| `codex-manage-threads` | 线程管理 | Model | 列出活跃线程、清理已归档/已删除对话空闲线程（`prune_archived`）、关闭线程或重置 `app-server` |
| `agy-codex-open-monitor` | Dashboard | Model + 全局 | 打开全局 **AGY-Codex Hub（中控台）** |
| `agy-codex-open-status` | Sidebar | Model + 右侧 | 打开右侧 **AGY-Codex Status（状态栏）** |
| `agy-codex-resolve-quota-decision` | 额度决策 | Model | 提交对话中的额度中断处理选择，并同步到侧栏 |
| `codex-use-reset-credit` | 重置券策略 | Model | 按 fail-closed 策略条件调用官方 RPC 消耗免费重置券（支持 `dry_run`） |
| `agy-codex-app-get-telemetry` | 遥测拉取 | App-only | 供面板轮询在途调用、7 天趋势、统计、历史与会话标题（0 Token） |
| `agy-codex-app-clear-telemetry` | 遥测清理 | App-only | 清空本地持久化遥测记录 |
| `agy-codex-app-health` | 健康诊断 | App-only | 展示官方协议直连状态、配置/Hook 告警与 UI 产物热重载支持 |
| `codex-app-quota` | 官方额度 | App-only | 读取官方 5 小时/周额度与 `quota_guard` 状态（60s + SWR 缓存） |
| `agy-codex-app-quota-decisions` | 额度决策 | App-only | 列出已保存的额度决策及侧栏可用操作 |
| `agy-codex-app-resolve-quota-decision` | 额度决策 | App-only | 提交侧栏中的额度中断处理选择，并同步到对话 |
| `codex-app-models` | 模型列表 | App-only | 供面板下拉框读取本机 Codex 模型矩阵与支持思考档位 |
| `codex-app-threads` | 线程管控 | App-only | 供「系统与线程」分页展示、清理已归档、关闭或重置线程 |
| `agy-codex-app-get-prefs` | 偏好读取 | App-only | 读取全局或单对话编排策略、模型与重置券配置 |
| `agy-codex-app-set-prefs` | 偏好保存 | App-only | 保存全局或单对话编排、自动轮换与重置券配置 |
| `codex-app-consume-reset-credit` | 手动用卡 | App-only | 经界面二次确认后调用官方 RPC 消耗免费重置券（幂等键 + 账号绑定校验） |
| `codex-app-tibo-status` | 公告监控 | App-only | 拉取 Tibo（`@thsottiaux`）近期 Codex 额度重置公告状态 |
| `codex-app-tibo-dismiss` | 公告忽略 | App-only | 忽略指定 Tibo 重置公告提醒 |
| `agy-codex-app-adopt-session` | 会话迁移 | App-only | 将临时 `conv-*` 侧栏会话覆写迁移至永久 Antigravity `conversationId` |
| `codex-app-accounts-status` | Codex 账号池 | App-only | 查询 Codex 多账号轮换池、单账号额度与智能切号状态 |
| `codex-app-accounts-import` | 导入账号 | App-only | 通过浏览器 OAuth（`codex login`）添加或从本地配置导入 Codex 账号 |
| `codex-app-accounts-switch` | 切换 Codex 账号 | App-only | 切换当前活跃 Codex 账号或轮换至下一个健康账号（`__next__`） |
| `codex-app-accounts-remove` | 管理 Codex 账号 | App-only | 移除、启停或调整 Codex 账号轮换优先级 |
| `agy-codex-app-check-update` | 检查更新 | App-only | 对比本地 Git 仓库与上游最新提交（默认手动触发） |
| `agy-codex-app-apply-update` | 一键更新 | App-only | 工作区干净时执行 `git pull --ff-only` 安全快进更新 |
| `agy-app-overview` | AGY 账号概览 | App-only | 读取当前桌面端 AGY 账号、脱敏额度池、自动切号与低额度卸流建议 |
| `agy-app-refresh-quota` | AGY 刷新额度 | App-only | 刷新单个 AGY 账号额度（遵守直连策略与退避保护） |
| `agy-app-switch-account` | AGY 切号 | App-only | 切换桌面端 Antigravity 凭据并在响应送达后安全触发重启 |
| `agy-app-set-auto-switch` | AGY 自动切号配置 | App-only | 启停 AGY 阻塞自动切号与空闲最快周重置优先切号 |

---

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `CODEX_BIN` | 自动探测 | 显式指定官方 `codex.exe`（或 `codex`）可执行文件路径 |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol` | 默认主力 Codex 模型（同时用于高耗模型护栏基准） |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5 小时额度已用百分比告警阈值 |
| `CODEX_ALLOW_API_KEY` | 未开启 | 设为 `1` / `true` 时允许使用官方 `OPENAI_API_KEY` / `CODEX_API_KEY` 按量计费 |
| `CODEX_OPEN_WORLD_HINT` | 未开启（默认 `False`） | 设为 `1` 时为 5 个核心执行工具恢复 `openWorldHint=True` |
| `CODEX_MCP_HANDOFF_SEC` | `140` | 同步调用软超时无损交接为后台任务的秒数阈值 |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `ask=600` / `run=900` / `start=1800` | 全局覆盖默认空闲无响应超时（秒）；持续输出进度时自动续期 |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | 自定义本机遥测历史文件路径 |
| `CODEX_AGY_SWITCHER` | 自动探测 | 设为 `off` 可禁用可选 AGY Node 桥接；设为 `on` 强制启用 |
| `CODEX_AGY_VIEWER_DIR` | 自动探测 | 显式指定本机 `antigravity-context-viewer` 目录路径 |

---

## 二次开发与测试

```powershell
# 1. 运行完整 Python 单元测试（零外部依赖，250 项用例）
python -m unittest discover -s tests -p "test_*.py"

# 2. 运行 AGY Node 桥接与自动切号测试（53 项用例，需 Node 22.4+）
node --test tests/agy/viewer-adapter.test.cjs tests/agy/auto-switch.test.cjs tests/agy/stdio-protocol.test.cjs

# 3. 修改 ui/src/ 后重新打包单文件 UI（生成 sidebar.html / dashboard.html / card.html）
npm --prefix ui ci
npm --prefix ui run build
```

完整版本变更记录请参见 [CHANGELOG.md](./CHANGELOG.md)。

---

## 致谢与许可证

- **上游项目（Fork 来源）**：[poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp) — 感谢原作者打造的零依赖官方协议 MCP 服务端与 Frosted Graphite UI 基础架构。
- **可选联动项目**：[elviscjn-cjn/antigravity-context-viewer](https://github.com/elviscjn-cjn/antigravity-context-viewer) — 为 AGY 账号池与共享额度读取提供本地生态联动能力。
- **开源协议**：[MIT License](./LICENSE)。
