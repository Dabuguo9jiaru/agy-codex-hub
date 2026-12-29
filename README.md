<div align="center">

# AGY-Codex Hub

**Google Antigravity × 本机官方 OpenAI Codex / Pi Agent 统一编排中控与双账号协同插件**

**简体中文** · [English](./README.en.md)

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/agy-codex-hub?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/agy-codex-hub/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Dabuguo9jiaru/agy-codex-hub/ci.yml?style=flat-square&label=CI)](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20Zero%20Deps-3776ab?style=flat-square)](https://www.python.org/)
[![Engines](https://img.shields.io/badge/Engines-Codex%20%2B%20Pi%20Agent-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP](https://img.shields.io/badge/MCP-50%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> **100% 零外部依赖 Python 3.11+ MCP 服务端**，原生直连本机官方 `codex app-server --stdio` 与 **Pi Agent** 双执行引擎（无逆向、无反代、无 Cookie 抓包），内置 Frosted Graphite 风格全局中控台（**AGY-Codex Hub**）与右侧状态栏（**AGY-Codex Status**）。

![AGY-Codex Hub 系统架构](./docs/images/architecture-zh.jpg)

---

## 核心特性

### 1. 按对话绑定 Codex 账号 & 多账号真并行隔离（v2.7.0）
- **单对话独立选号**：每个对话可在右侧状态栏自由选择 **`跟随全局（智能切号）`** 或 **严格锁定指定 Codex 账号**，互不干扰。
- **双引擎真并发运行时**：后端按账号懒初始化独立 `AccountRuntime`（支持 **Pi Agent** 与 **官方 Codex `app-server`**），多个对话绑定不同账号时可真正并行执行、互不阻塞。
- **严格隔离与 Fail-Loud 契约**：锁定账号不可用/耗尽时显式报错（`CODEX_PINNED_ACCOUNT_UNAVAILABLE`）或按耗尽策略处理，**绝不静默跨号回退、绝不泄露全局 API Key**；线程归属、异步任务、Wave DAG、配额守卫、SQLite 决策与免费重置券均按账号严格隔离，同仓库并发写入自动按 Git 根目录互斥保护。

### 2. Orchestration v3 能力路由与三阶段领域画像
- **确定性极速路由（`<5ms`）**：内置 `codex-route` 路由器，不拉起 `codex.exe` 即可解析领域画像、协作范式、配额弹性与项目 Playbook 闭环提示。
- **6 大内置 + 自定义三阶段领域画像**：对齐 Neon + Astra 优势（阶段 1 设计定稿 + 只读审核 → 阶段 2 受定稿约束开发 → 阶段 3 双路并行终审）。支持通过 `/codex-profile` 或侧边栏 **`+ 加画像`** 一键挂载极简 `/codex-profile` 对话草稿（不自动发送，可在原生输入框补充文字或贴图后再发）。
- **高杠杆协同原语**：盲测双方案规划（`blind_plan`）、红蓝对抗互质（`cross_exam`）、Wave DAG 契约锁定并行派发（`codex-dispatch-wave`）、决策分歧卡（`agy-codex-build-decision-card`）与隔离只读实证终审（`codex-review`）。

### 3. AGY × Codex 双账号池、智能切号与定时预热
- **双侧原生管控**：纯 Python 原生管理 **AGY（Google / Gemini）** 与 **Codex（OpenAI）** 账号池、浏览器 OAuth 登录、桌面/移动端切号与 **最快周重置优先** 智能自动切号，两侧凭据与策略完全解耦。
- **定时低耗预热（Daily Warmup）**：支持为 AGY 主账号与 Codex 账号池分别配置多时段极低 Token 定时预热，提前激活 5 小时重置窗口。

### 4. 配额韧性与状态闭环
- **无额度状态提示与开关解耦**：所有已启用 Codex 账号均无可用额度时，通过状态标签、提示文案与运行时配额护栏告知并按耗尽策略处理，**不会自动关闭对话级 Codex 开关或阻断会话配置同步**（不影响 AGY 独立切换）。
- **一等状态与收尾交接**：支持 `已收尾交接`（`handed_back`，可选 `反重力总结收尾` 或 `Codex 预留 5h 额度收尾`）与 `等待额度恢复`（`waiting_reset`，到点自动续跑）；周额/5h 耗尽未到重置点自动暂停后台轮询，并支持官方免费重置券与 Tibo 重置公告监控。

### 5. 零依赖模块化架构 & 0 Token 侧边栏
- **模块化服务端与严格 CSP 构建**：后端按 `codex_mcp/server/`、`account_runtime.py`、`account_routing.py`、`fs_utils.py` 清晰分层；前端单文件 Bundle 通过 Zod 语料裁剪、CSS 压缩与 `ui/csp-gate.mjs` 严格校验。
- **自动跟随与真源同步**：配合 `PreInvocation` Hook 自动同步侧边栏跟随当前对话，并在全局/单对话开关或编排策略变化时按需幂等同步配置（有效偏好未变化及新对话首次默认关闭时静默零注入）；支持 140s 软超时无损后台交接、最新任务动态置顶、深浅主题自适应与中英文即时切换。

---

## 协同工作流与编排矩阵

![双引擎协作与额度治理流程](./docs/images/workflow-zh.jpg)

| 控制维度 | 可选项 | 行为说明 |
| :--- | :--- | :--- |
| **执行引擎** | **Pi Agent** / **Codex 原生** | 双引擎共享账号池、按对话绑号与 5h/7d 配额监控（生图固定走 Codex 原生） |
| **账号绑定** | **跟随全局** / **锁定指定账号** | 跟随全局享受多账号智能自动切号；锁定账号享独立并行运行时与严格不跨号语义 |
| **任务分级** | **Track S（简单）** / **Track C（复杂）** | 单目标、≤ 2 文件、≤ 80 行改动、无契约变更且低风险 → 反重力本地直做；命中复杂/高风险条件 → 双方案对撞与隔离终审 |
| **领域画像** | **自动匹配** / 6 大内置 / 自定义画像 | 自动按关键词与文件后缀匹配三阶段模型与阻断红线，支持面板按阶段单独微调 |
| **额度耗尽** | **退回反重力** / **等待重置** / **对话询问** | 支持单模型无损收尾（可选预留 Codex 收尾 5h 额度）或持久化等待重置后自动续跑 |

---

## 快速开始

### 1. 环境要求
- **Python 3.11+**（零外部依赖，无需 `pip install`）
- 本机已安装并登录 **OpenAI 官方 Codex**（确认 `codex login` 可用）；如需使用 **Pi Agent** 引擎，可在面板一键安装配置（需本机 Node.js）

### 2. 安装方式（二选一）

#### 方式 A：作为 Antigravity 原生插件安装（推荐）
将仓库直接克隆（或软链接）到 `~/.gemini/config/plugins/agy-codex-hub/`（仓库根目录已自带 `plugin.json`），重启 Antigravity 即可自动发现：

```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git ~/.gemini/config/plugins/agy-codex-hub
```

> 推荐使用 `git clone`（而非下载 ZIP 解压或漏掉隐藏 `.git` 目录的手动复制），以便后续在中控台直接一键快进更新。

#### 方式 B：手动注册 MCP Server
```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git
```

在 `~/.gemini/config/mcp_config.json` 中注册（完整免确认白名单可直接参考 [examples/mcp_config.json](./examples/mcp_config.json)）：

```json
{
  "mcpServers": {
    "agy-codex-hub": {
      "command": "python",
      "args": ["C:/path/to/agy-codex-hub/run_server.py"],
      "env": {
        "CODEX_PRIMARY_MODEL": "gpt-6.3-astra"
      },
      "enabled": true
    }
  }
}
```

### 3. 配置协作规则、技能与零 Token 跟随 Hook（推荐）
- **Rule**：复制 [examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- **Skills**：将 `examples/skills/` 下的 `codex`、`codex-orchestration`、`codex-profile` 复制到 `~/.gemini/config/skills/`
- **Hooks（推荐）**：合并 [examples/hooks/hooks.json](./examples/hooks/hooks.json) 到 `~/.gemini/config/hooks.json`：
  - `PreInvocation`（`track_conversation.py`）：自动同步侧边栏跟随当前对话，并在有效开关或编排策略变化时幂等注入真源配置（有效偏好未变化及新对话首次默认关闭时静默零注入）
  - `PreToolUse`（`inject_session_key.py`）：自动补全工具调用的 `session_key`

### 4. 自检与更新命令
```powershell
python run_server.py --doctor        # 环境、凭据与配置自检
python run_server.py --check-update  # 检查 GitHub 新版本
python run_server.py --update        # 安全快进更新（含预构建 UI，无需 Node.js）
```

重启 Antigravity 即可使用。

---

## 参考文档

<details>
<summary><strong>MCP 工具一览（共 50 个：18 个模型工具 + 32 个 App-only 面板工具）</strong></summary>

#### 模型可用工具（18 个）
| 工具名 | 说明 |
| :--- | :--- |
| `codex-route` | `<5ms` 确定性 v3 能力路由器（解析领域画像、协作范式、配额弹性与闭环提示，零拉起 `codex.exe`） |
| `codex-list-models` | 查询本机模型、推理等级、有效偏好、账号绑定与额度守卫（支持 `policy_only=true` 零拉起） |
| `codex-ask` | 只读咨询、根因排查、盲测双方案规划（`mode="blind_plan"`）与红蓝互质（`mode="cross_exam"`） |
| `codex-run-task` | 同步执行编码任务（支持 `allowed_paths`/`forbidden_paths` 写隔离、按对话绑号与 140s 软交接） |
| `codex-start-task` | 异步启动后台长任务并立即返回 `job_id`（任务启动时冻结归属账号） |
| `codex-dispatch-wave` | 一次性扇出 1–6 个契约锁定、写入路径互斥的 Wave DAG 并行子任务 |
| `codex-wave-status` | 查询、等待或一键取消运行中的 Wave DAG 波次 |
| `codex-review` | 全新只读线程全领域实证终审（`code_diff` / `artifact_rubric`），返回结构化 `verdict` / `blockers` |
| `codex-generate-image` | 按需调用 Codex 生图（额度不足时提示回退） |
| `codex-task-status` | 事件驱动长轮询异步/交接任务进度与结果 |
| `codex-cancel-task` | 取消运行中的后台任务 |
| `codex-manage-threads` | 列出线程、清理已归档/已删除对话空闲线程、关闭单线程或重置指定账号运行时 |
| `codex-use-reset-credit` | 按策略条件调用官方 RPC 消耗免费重置券（支持 `dry_run` 与账号作用域隔离） |
| `agy-codex-open-monitor` | 打开全局中控台 **AGY-Codex Hub** |
| `agy-codex-open-status` | 打开右侧状态栏 **AGY-Codex Status** |
| `agy-codex-resolve-quota-decision` | 提交对话中的额度中断决策并原子同步至侧栏 |
| `agy-codex-build-decision-card` | 折叠双模型共识并生成高杠杆决策分歧卡与 `ask_question` 选项（`<5ms` 本地零额度） |
| `agy-codex-profiles` | 管理 6 大内置与自定义领域协同画像（`list` / `get` / `save` / `delete` / `activate`） |

#### App-only 面板工具（32 个，0 LLM Token）
- **遥测、诊断、Playbook 与更新**：`agy-codex-app-get-telemetry`、`agy-codex-app-clear-telemetry`、`agy-codex-app-health`、`agy-codex-app-playbook`、`agy-codex-app-launch-skill`、`agy-codex-app-check-update`、`agy-codex-app-apply-update`
- **偏好、会话与决策**：`agy-codex-app-get-prefs`、`agy-codex-app-set-prefs`、`agy-codex-app-adopt-session`、`agy-codex-app-quota-decisions`、`agy-codex-app-resolve-quota-decision`
- **Codex 额度、模型、线程、账号池、规则、Pi 与预热**：`codex-app-quota`、`codex-app-models`、`codex-app-threads`、`codex-app-consume-reset-credit`、`codex-app-tibo-status`、`codex-app-tibo-dismiss`、`codex-app-accounts-status`、`codex-app-accounts-import`、`codex-app-accounts-switch`、`codex-app-accounts-remove`、`codex-app-global-rules`、`codex-app-pi-agent`、`codex-app-warmup`
- **AGY 原生账号、OAuth 与预热**：`agy-app-overview`、`agy-app-refresh-quota`、`agy-app-switch-account`、`agy-app-set-auto-switch`、`agy-app-remove-account`、`agy-app-oauth-login`、`agy-app-warmup`

</details>

<details>
<summary><strong>常用环境变量</strong></summary>

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `CODEX_BIN` | 自动探测 | 显式指定官方 `codex` / `codex.exe` 路径 |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol`（仅当 `auto_primary_model` 为空时兜底） | 主力模型环境变量兜底；推荐在中控台偏好中直接选择 `gpt-6.3-astra` |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5h 额度已用百分比预警阈值 |
| `CODEX_ALLOW_API_KEY` | 未开启 | 设为 `1` 时允许全局非锁定会话使用官方 API Key（锁定特定订阅账号的会话不受影响） |
| `CODEX_AGY_SWITCHER` | 开启 | 设为 `off` 时禁用 AGY 账号切号桥接 |
| `CODEX_OPEN_WORLD_HINT` | `False` | 设为 `1` 时为 5 个执行工具恢复 `openWorldHint=True` |
| `CODEX_MCP_HANDOFF_SEC` | `140` | 同步调用软超时转后台任务的秒数阈值 |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `600/900/1800` | 覆盖 `ask` / `run` / `start` 默认空闲超时（秒） |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | 自定义本机遥测文件路径 |

</details>

<details>
<summary><strong>项目结构概览</strong></summary>

```text
agy-codex-hub/
├── run_server.py                 # MCP Server 入口与 CLI（--doctor / --check-update / --update）
├── plugin.json                   # Antigravity 原生插件清单
├── codex_mcp/
│   ├── client.py                 # 核心编排协调器（双引擎调度、写范围互斥、多账号协调）
│   ├── account_routing.py        # 会话账号绑定解析与严格锁定策略
│   ├── account_runtime.py        # 按账号隔离运行时与有界懒回收注册表
│   ├── account_pool.py           # Codex 多账号池、轮换策略与退休 ID 持久化
│   ├── pi_runner.py              # Pi Agent 原生执行引擎适配
│   ├── profiles.py / router.py   # Orchestration v3 确定性路由器与三阶段领域画像
│   ├── server/                   # 模块化 MCP 协议层（schemas / dispatch / formatting / resources）
│   ├── agy/                      # 纯 Python 原生 AGY 账号、OAuth 与智能切号引擎
│   └── fs_utils.py               # 原子写盘与文件锁公共原语
├── ui/
│   ├── src/                      # TypeScript 面板源码（sidebar / dashboard / card / context-sync）
│   ├── dist/                     # 预构建严格 CSP 单文件 HTML（免 Node.js 直接运行）
│   ├── build.mjs                 # esbuild 打包 + Zod 语料裁剪 + CSS 压缩 + 五向版本校验
│   └── csp-gate.mjs              # 独立严格 CSP 与完整性校验门禁
├── examples/                     # 推荐 mcp_config、Rules、Skills 与 zero-token Hooks
└── tests/                        # 660+ 项全量回归与性能测试
```

</details>

---

## 开发与测试

```powershell
# 运行全量单元测试（零依赖，660+ 项用例）
python -m pytest -q
# 或使用标准库 unittest
python -m unittest discover -s tests -p "test_*.py"

# 修改 ui/src/ 后执行类型检查、五向版本校验（含 plugin.json）、CSP 门禁并重新打包
npm --prefix ui ci
npm --prefix ui run build && node ui/csp-gate.mjs
```

完整版本记录见 [CHANGELOG.md](./CHANGELOG.md)。

---

## 致谢与协议

- 上游 Fork 来源：[poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)
- 开源协议：[MIT License](./LICENSE)
