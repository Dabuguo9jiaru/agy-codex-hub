<div align="center">

# AGY-Codex Hub

**Google Antigravity × 本机多引擎（OpenAI Codex / Pi Agent / 自定义 CLI）统一编排中控与双账号池协同插件**

**简体中文** · [English](./README.en.md)

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/agy-codex-hub?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/agy-codex-hub/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Dabuguo9jiaru/agy-codex-hub/ci.yml?style=flat-square&label=CI)](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20Zero%20Deps-3776ab?style=flat-square)](https://www.python.org/)
[![Engines](https://img.shields.io/badge/Engines-Codex%20%7C%20Pi%20%7C%20Claude%20%7C%20Gemini%20%7C%20OpenCode-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP](https://img.shields.io/badge/MCP-53%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> **100% 零外部依赖 Python 3.11+ MCP 服务端**，原生直连本机官方 `codex app-server --stdio`、**Pi Agent** 及 Claude Code / Gemini CLI / OpenCode / 自定义 CLI 与自定义 API Provider（无逆向、无第三方云反代、无 Cookie 抓包），内置 Frosted Graphite 风格全局中控台（**AGY-Codex Hub**）与右侧状态栏（**AGY-Codex Status**），全面适配**桌面端悬停 + 手机/平板触控**。

![AGY-Codex Hub 系统架构](./docs/images/architecture-zh.jpg)

---

## 核心特性

### 1. 本地 HTTP/SSE 账号池路由器 & 按对话并行隔离
- **内置本地账号池路由器（`local_router.py`）**：将 Pi Agent 与官方 Codex CLI 请求透明路由至本机回环地址（`127.0.0.1`），自动注入实时 OAuth / API Key 凭据、原子刷新临期 OAuth Token、保持黏性亲和命中 Prompt 缓存，并在到达红线前主动切号或通过 SSE 提交前缓冲在 429 / 用量限制 / 401 / 5xx / 529 场景下**任务中途透明无感切换账号**（跨号重放自动清洗账号绑定字段）。
- **单对话独立选号与真并发运行时**：每个对话可在右侧状态栏自由选择 **`跟随全局（智能切号）`** 或 **严格锁定指定 Codex 账号**；后端按账号懒初始化独立 `AccountRuntime`，多对话绑定不同账号时真正并行执行、互不阻塞。
- **严格隔离与 Fail-Loud 契约**：锁定账号不可用/耗尽时显式报错（`CODEX_PINNED_ACCOUNT_UNAVAILABLE`）或按耗尽策略处理，**绝不静默跨号回退、绝不泄露全局 API Key**；线程归属、异步任务、Wave DAG、配额守卫、SQLite 决策与免费重置券均按账号严格隔离，同仓库并发写入自动按 Git 根目录互斥保护。

### 2. 多智能体执行引擎 & 自定义 API Provider 发现
- **5 大内置引擎 + 自定义 CLI 智能体**：支持 **Codex 原生**、**Pi Agent**、**Claude Code**、**Gemini CLI**、**OpenCode** 及任意自定义 CLI；在中控台「智能体」中心统一管理运行时、控制侧边栏显隐、勾选已识别模型、一键冒烟试跑与 JSON 导入导出，配套 `/codex-agent` 向导。
- **自定义 API Provider 自动发现**：自动读取 `~/.codex/config.toml` 与 `~/.pi/agent/models.json`（兼容 cc-switch 等配置），自定义 API 模型在三阶段模型下拉中独立分组并自动跳过 Codex 账号池配额护栏。

### 3. Orchestration v3 能力路由与三阶段领域画像
- **确定性极速路由（`<5ms`）**：内置 `codex-route` 路由器，不拉起 `codex.exe` 即可解析领域画像、协作范式、验收与协同深度、人机自主度、配额弹性与项目 Playbook 闭环提示。
- **6 大内置 + 自定义画像 + 无画像通用模式**：对齐 Neon + Astra 优势（阶段 1 设计定稿 + 只读审核 → 阶段 2 受定稿约束开发 → 阶段 3 双路并行终审），支持通过 `/codex-profile` 或侧边栏 **`+ 加画像`** 挂载草稿，也支持切换至「不使用领域画像」按通用双模型协同执行。
- **高杠杆协同原语**：盲测双方案规划（`blind_plan`）、红蓝对抗互质（`cross_exam`）、Wave DAG 契约锁定并行派发（`codex-dispatch-wave`）、决策分歧卡（`agy-codex-build-decision-card`）与隔离只读实证终审（`codex-review`）。

### 4. AGY × Codex 双账号池、三档切号续跑与接力预热
- **双侧原生管控 & 智能切号队列**：纯 Python 原生管理 **AGY（Google / Gemini）** 与 **Codex（OpenAI）** 账号池、浏览器 OAuth 登录、**最快周重置 / 余量优先**智能切号，并支持按账号一键切换 **`✓ 自动切号 / 仅手动`**，两侧凭据与策略完全解耦；配套 **`/agy-remote`** 远程工具，可在手机端/Web 远程安全查额与二步确认切号。
- **AGY 切号三档续跑策略**：支持 **`notify_in_place`（原对话无损提示，不新开对话）**、**`structured_handoff`（自动生成 ≤5KB 脱敏结构化内联交接包 v2 并自动克隆原会话配置）** 与 **`off`（关闭）**。
- **每日定时预热 & 顺位 #1 接力预热（Standby Relay Warmup）**：AGY 与 Codex 双侧支持多时段极低 Token 定时预热、休眠窗口识别与重置后顺延补跑；当活跃 Codex 账号 5h 余量降至设定阈值（如 30% / 50% / 70%）时，每个活跃 5h 窗口自动提前预热一次顺位 #1 备用账号，确保切号前备用窗口已提前开始计时。

### 5. 配额韧性、重置卡中心与 Tibo 重置时间线可视化
- **多策略耗尽闭环**：支持 `退回反重力执行`（`handed_back`，可选 `反重力总结收尾` 或 `Codex 预留 5h 额度收尾`）、`等待额度重置`（`waiting_reset`，按全账号池最早可恢复时间计时并在顺位账号先重置时自动切号续跑）以及 **`暂停，手动回复继续`（`manual_resume`）**；无可用额度时保持对话级 Codex 开关与配置同步解耦。
- **重置卡中心与 Tibo 重置时间线**：支持按账号独立管理免费重置卡资产与自动兑换策略；整合 `@thsottiaux` 多源公告抓取（含 Bluesky 镜像 / FxEmbed）、OpenAI Status 故障研判、**跨账号静默重置波次聚类（锁定最早发现时间）**，并在面板内提供**比例横轴最近重置时间线与详细历史记录**。

### 6. 全端触控与桌面双适配 UI & 0 Token 侧边栏
- **统一跨端浮层与触控体验（`popover-ui.ts`）**：所有 `?` 帮助按钮与时间线节点均采用语义化 `<button>` 与扩展触控热区，桌面端支持悬停预览 + 点击固定，**手机与平板端支持单击弹出、再点/点空白/滚动/Esc 关闭**，并全面适配侧边栏可复制详情浮层（`#sb-step-tip`）与仪表盘 7 日用量柱状图；关键 `:hover` 样式收进 `@media (hover: hover)` 消除触控粘滞高亮。
- **品牌化 0 Token 状态栏与双栏更新提醒**：内置多轮切换栏、正序垂直执行时间轴、Markdown 执行结果卡、双展示栏可关闭版本更新提醒、140s 软超时后台交接、深浅主题自适应与中英文即时切换；单文件 HTML 通过 Zod 语料裁剪、CSS 压缩与 `ui/csp-gate.mjs` 严格 CSP 门禁。

---

## 协同工作流与编排矩阵

![双引擎协作与额度治理流程](./docs/images/workflow-zh.jpg)

| 控制维度 | 可选项 | 行为说明 |
| :--- | :--- | :--- |
| **执行引擎** | **Codex 原生** / **Pi Agent** / **Claude Code** / **Gemini CLI** / **OpenCode** / **自定义 CLI** | Codex 与 Pi 共享账号池、本地 HTTP/SSE 路由切号与 5h/7d 配额护栏；其余引擎与自定义 API Provider 使用独立认证与独立模型目录 |
| **账号绑定** | **跟随全局** / **锁定指定账号** | 跟随全局享受多账号智能自动切号与中途无感路由切换；锁定账号享独立并行运行时与严格不跨号语义 |
| **任务分级** | **Track S（直通）** / **Track C（协同）** | 单目标、低风险、无契约变更 → 反重力本地直做；命中复杂/高风险条件 → 盲测双方案对撞、Wave DAG 并行与隔离实证终审 |
| **领域画像** | **自动匹配** / 6 大内置 / 自定义画像 / **不使用画像** | 自动按关键词与文件后缀匹配三阶段模型与阻断红线，支持按阶段单独微调 |
| **额度耗尽** | **退回反重力** / **等待重置** / **对话询问** / **手动回复继续** | 支持单模型无损收尾、按全池最早可恢复重置点自动等待切号续跑，或安全暂停等待手动回复 |

---

## 快速开始

### 1. 环境要求
- **Python 3.11+**（零外部依赖，无需 `pip install`）
- 本机已安装并登录 **OpenAI 官方 Codex**（确认 `codex login` 可用）；如需使用 **Pi Agent** 或一键安装 Codex CLI，可在面板内直接引导配置（需本机 Node.js）

### 2. 安装方式（二选一）

#### 方式 A：作为 Antigravity 原生插件安装（推荐）
将仓库直接克隆（或软链接）到 `~/.gemini/config/plugins/agy-codex-hub/`（仓库根目录已自带 `plugin.json`、`hooks.json`、`rules/` 与 `skills/`），重启 Antigravity 即可开箱即用：

```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git ~/.gemini/config/plugins/agy-codex-hub
```

> 推荐使用 `git clone`（而非下载 ZIP 解压或漏掉隐藏 `.git` 目录的手动复制），以便后续在中控台与侧边栏直接一键快进更新（非 Git 安装也支持自动检测 GitHub Releases 新版本）。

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

### 3. 配置协作规则、技能与零 Token 跟随 Hook（手动安装方式需要）
- **Rule**：复制 [examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- **Skills**：将 `examples/skills/` 下的 5 个技能（`codex`、`codex-orchestration`、`codex-profile`、`codex-agent`、`agy-remote`）复制到 `~/.gemini/config/skills/`
- **Hooks（推荐）**：合并 [examples/hooks/hooks.json](./examples/hooks/hooks.json) 到 `~/.gemini/config/hooks.json`：
  - `PreInvocation`（`track_conversation.py`）：自动同步侧边栏跟随当前对话，并在有效开关或编排策略变化时幂等注入真源配置（有效偏好未变化及新对话首次默认关闭时静默零注入）
  - `PreToolUse`（`inject_session_key.py`）：自动补全工具调用的 `session_key` 并支持子代理继承主会话上下文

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
<summary><strong>MCP 工具一览（共 53 个：21 个模型工具 + 32 个 App-only 面板工具）</strong></summary>

#### 模型可用工具（21 个）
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
| `agy-codex-resolve-quota-decision` | 提交对话中的额度中断决策（含 `manual_resume`）并原子同步至侧栏 |
| `agy-codex-build-decision-card` | 折叠双模型共识并生成高杠杆决策分歧卡与 `ask_question` 选项（`<5ms` 本地零额度） |
| `agy-codex-agents` | 管理内置与自定义 CLI 执行引擎、模型发现、自定义模型目录与侧边栏显隐（配合 `/codex-agent`） |
| `agy-codex-profiles` | 管理 6 大内置与自定义领域协同画像（`list` / `get` / `save` / `delete` / `activate`） |
| `agy-remote-status` | 在手机端 / Web 远程控制 / CLI 对话中免侧栏只读查看 AGY 账号额度与推荐切号目标（配合 `/agy-remote`） |
| `agy-remote-switch` | 在手机端 / Web / CLI 对话中安全执行两步确认式 AGY 桌面账号切换（`confirm=false` 预览 → `confirm=true` 执行） |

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
├── plugin.json / hooks.json      # Antigravity 原生插件清单与零 Token Hook 配置
├── rules/ & skills/              # 原生插件内置编排规则与 5 大技能
├── codex_mcp/
│   ├── client.py                 # 核心编排协调器（多引擎调度、写范围互斥、多账号协调）
│   ├── local_router.py           # 内置本地 HTTP/SSE 账号池路由器（中途无感切号与 OAuth 原子刷新）
│   ├── account_routing.py        # 会话账号绑定解析与严格锁定策略
│   ├── account_runtime.py        # 按账号隔离运行时与有界懒回收注册表
│   ├── account_pool.py           # Codex 多账号池、轮换策略、队列开关与最早重置计算
│   ├── warmup*.py                # 双侧每日预热、探针、公共原语与顺位 #1 接力预热（relay）
│   ├── tibo_monitor.py           # Tibo 多源重置公告监控、OpenAI 故障研判与跨账号波次聚类
│   ├── engines/ & pi_runner.py   # 多引擎注册表、自定义 API Provider 发现与 Pi Agent 适配
│   ├── profiles.py / router.py   # Orchestration v3 确定性路由器与三阶段领域画像
│   ├── server/                   # 模块化 MCP 协议层（schemas / dispatch / formatting / resources）
│   ├── agy/                      # 纯 Python 原生 AGY 账号、OAuth、智能切号与结构化交接包 v2
│   └── fs_utils.py               # 原子写盘与文件锁公共原语
├── ui/
│   ├── src/                      # TypeScript 面板源码（sidebar / dashboard / card / popover-ui / warmup-ui / agents-ui / reset-credit-center）
│   ├── dist/                     # 预构建严格 CSP 单文件 HTML（免 Node.js 直接运行）
│   ├── build.mjs                 # esbuild 打包 + Zod 语料裁剪 + CSS 压缩 + 五向版本校验
│   └── csp-gate.mjs              # 独立严格 CSP 与完整性校验门禁
├── examples/                     # 手动安装参考 mcp_config、Rules、Skills 与 Hooks
└── tests/                        # 910+ 项全量回归与跨端交互行为测试
```

</details>

---

## 开发与测试

```powershell
# 运行全量单元测试（零依赖，910+ 项用例）
python -m unittest discover -s tests -p "test_*.py"
# 或使用 pytest
python -m pytest -q

# 修改 ui/src/ 后执行类型检查、五向版本校验（含 plugin.json）、CSP 门禁并重新打包
npm --prefix ui ci
npm --prefix ui run build && node ui/csp-gate.mjs
```

完整版本记录见 [CHANGELOG.md](./CHANGELOG.md)。

---

## 致谢与协议

- 上游 Fork 来源：[poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)
- 开源协议：[MIT License](./LICENSE)
