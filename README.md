<div align="center">

# AGY-Codex Hub

**Google Antigravity × 本机官方 OpenAI Codex 统一编排中控与双账号管理插件**

**简体中文** · [English](./README.en.md)

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/agy-codex-hub?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/agy-codex-hub/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Dabuguo9jiaru/agy-codex-hub/ci.yml?style=flat-square&label=CI)](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20Zero%20Deps-3776ab?style=flat-square)](https://www.python.org/)
[![Protocol](https://img.shields.io/badge/Protocol-Official%20codex%20app--server-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP](https://img.shields.io/badge/MCP-38%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> 100% 零外部依赖 Python MCP 服务端，直连本机官方 `codex app-server --stdio`（无逆向、无反代、无 Cookie 抓包），内置 Frosted Graphite 风格全局中控台（**AGY-Codex Hub**）与右侧状态栏（**AGY-Codex Status**）。

![AGY-Codex Hub 系统架构](./docs/images/architecture-zh.jpg)

---

## 核心能力

- **双引擎智能编排与隔离终审**：基于服务端权威分级策略（Track S / Track C），简单任务由 Antigravity 本地直做；复杂任务先经 `codex-ask(blind_plan=True)` 盲测双方案对撞，再按目录白名单并行或委派执行，最后由全新只读线程 `codex-review` 隔离终审。
- **AGY × Codex 双账号独立管控**：纯 Python 原生支持 **AGY（Google / Gemini）** 与 **Codex（OpenAI）** 双账号池、桌面/移动端远程切号与「最快周重置优先」智能自动切号；两侧凭据与自动切号策略完全独立、互不干扰。
- **额度韧性与状态闭环**：
  - **全局无额度边界**：当所有已启用 Codex 账号均无可用额度时，插件自动全局锁定 Codex 调用并清空对话附着，直至添加有额度账号或重置窗口到达。
  - **退回收尾与自动恢复**：额度耗尽支持一键/自动选择 **退回反重力**（进入 `已收尾交接` 状态，支持 `反重力总结收尾` 或 `Codex 预留收尾`）或 **等待额度重置**（进入 `等待额度恢复` 状态，到点自动续跑）。
  - **耗尽免轮询**：周额或 5h 额度耗尽且未到重置时间前自动停止后台刷新，到达记录重置点后再自动触发刷新；同时支持官方免费重置券与 Tibo 公告监控。
- **对话级原生隔离与 0 Token 面板**：基于 MCP App `updateModelContext` 实现全局默认与单对话覆写解耦；支持 140s 软超时无损后台交接、草稿待保存防误触保护、深浅主题自适应与中英文切换。

---

## 协作工作流与编排策略

![双引擎协作与额度治理流程](./docs/images/workflow-zh.jpg)

| 控制维度 | 选项 | 行为说明 |
| :--- | :--- | :--- |
| **任务分级** | **Track S（简单）** / **Track C（复杂）** | 满足单目标、≤ 2 文件、≤ 80 行改动、无架构/契约变更且低风险 → 反重力本地直做；命中任一复杂条件 → 进入双方案对撞与隔离终审 |
| **调度策略** | **效率优先（默认）** / **Codex 优先** | **效率优先**：纯前端任务全程本地完成，仅涉及后端时按轨道拆分（前端反重力、后端 Codex）；**Codex 优先**：复杂任务全量委派 Codex 执行 |
| **模型编排** | **分级编排（默认）** / **固定模型** | 分级编排按 `plan` / `execute` / `review` 三阶段自动匹配推理强度，内置高耗模型护栏；固定模型全局锁定 |
| **Codex 耗尽** | **退回反重力** / **等待重置** / **对话询问** | 支持切换为反重力单模型收尾（可选预留 Codex 收尾 5h 额度）或持久化等待重置后自动恢复 |

---

## 快速开始

### 1. 环境要求
- **Python 3.11+**（零外部依赖，无需 `pip install`）
- 本机已安装并登录 **OpenAI 官方 Codex**（确认 `codex login` 可用）

### 2. 克隆并注册 MCP

```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git
```

将服务添加到 `~/.gemini/config/mcp_config.json`（完整免确认工具白名单可直接复制 [examples/mcp_config.json](./examples/mcp_config.json)）：

```json
{
  "mcpServers": {
    "agy-codex-hub": {
      "command": "python",
      "args": ["C:/path/to/agy-codex-hub/run_server.py"],
      "env": {
        "CODEX_PRIMARY_MODEL": "gpt-6.2-sol"
      },
      "enabled": true
    }
  }
}
```

### 3. 配置协作规则与自检（推荐）
- **Rule**：复制 [examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- **Skill**：复制 [examples/skills/codex-orchestration/SKILL.md](./examples/skills/codex-orchestration/SKILL.md) → `~/.gemini/config/skills/codex-orchestration/SKILL.md`
- **Hook（推荐）**：参考 [examples/hooks/hooks.json](./examples/hooks/hooks.json) 合并到 `~/.gemini/config/hooks.json`——`PreInvocation`（`track_conversation.py`）在每次发消息时 0 Token 自动同步侧栏跟随当前对话，`PreToolUse`（`inject_session_key.py`）自动补全工具调用的 `session_key`

```powershell
python run_server.py --doctor        # 环境与配置自检
python run_server.py --check-update  # 检查新版本
python run_server.py --update        # 安全快进更新（含预构建 UI，无需 Node.js）
```

重启 Antigravity 即可使用。

---

## 工具与配置参考

<details>
<summary><strong>MCP 工具一览（共 38 个：13 个模型工具 + 25 个 App-only 面板工具）</strong></summary>

#### 模型可用工具（13 个）
| 工具名 | 说明 |
| :--- | :--- |
| `codex-list-models` | 查询本机模型、推理等级、有效偏好、分级策略与额度守卫（支持 `policy_only=true` 零拉起） |
| `codex-ask` | 只读咨询、根因排查与盲测双方案规划（`blind_plan=True` 服务端防锚定） |
| `codex-run-task` | 同步执行编码任务（支持 `allowed_paths`/`forbidden_paths` 写隔离与 140s 软交接） |
| `codex-start-task` | 异步启动后台长任务并立即返回 `job_id` |
| `codex-review` | 全新只读线程代码终审，返回结构化 `verdict` / `blockers` / `suggestions` |
| `codex-generate-image` | 按需调用 Codex 生图（额度不足时提示回退） |
| `codex-task-status` | 事件驱动长轮询异步/交接任务进度与结果 |
| `codex-cancel-task` | 取消运行中的后台任务 |
| `codex-manage-threads` | 列出线程、清理已归档/已删除对话空闲线程或重置 `app-server` |
| `codex-use-reset-credit` | 按策略条件调用官方 RPC 消耗免费重置券（支持 `dry_run`） |
| `agy-codex-open-monitor` | 打开全局中控台 **AGY-Codex Hub** |
| `agy-codex-open-status` | 打开右侧状态栏 **AGY-Codex Status** |
| `agy-codex-resolve-quota-decision` | 提交对话中的额度中断决策并同步至侧栏 |

#### App-only 面板工具（25 个，0 LLM Token）
- **遥测、诊断与更新**：`agy-codex-app-get-telemetry`、`agy-codex-app-clear-telemetry`、`agy-codex-app-health`、`agy-codex-app-check-update`、`agy-codex-app-apply-update`
- **偏好、会话与决策**：`agy-codex-app-get-prefs`、`agy-codex-app-set-prefs`、`agy-codex-app-adopt-session`、`agy-codex-app-quota-decisions`、`agy-codex-app-resolve-quota-decision`
- **Codex 额度、模型、线程与账号池**：`codex-app-quota`、`codex-app-models`、`codex-app-threads`、`codex-app-consume-reset-credit`、`codex-app-tibo-status`、`codex-app-tibo-dismiss`、`codex-app-accounts-status`、`codex-app-accounts-import`、`codex-app-accounts-switch`、`codex-app-accounts-remove`
- **AGY 原生账号管理**：`agy-app-overview`、`agy-app-refresh-quota`、`agy-app-switch-account`、`agy-app-set-auto-switch`、`agy-app-remove-account`

</details>

<details>
<summary><strong>常用环境变量</strong></summary>

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `CODEX_BIN` | 自动探测 | 显式指定官方 `codex` / `codex.exe` 路径 |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol` | 默认主力 Codex 模型与高耗模型护栏基准 |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5h 额度已用百分比预警阈值 |
| `CODEX_ALLOW_API_KEY` | 未开启 | 设为 `1` 时切换为官方 API Key 按量计费 |
| `CODEX_OPEN_WORLD_HINT` | `False` | 设为 `1` 时为 5 个执行工具恢复 `openWorldHint=True` |
| `CODEX_MCP_HANDOFF_SEC` | `140` | 同步调用软超时转后台任务的秒数阈值 |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `600/900/1800` | 覆盖 `ask` / `run` / `start` 默认空闲超时（秒） |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | 自定义本机遥测文件路径 |

</details>

---

## 开发与测试

```powershell
# 运行全量 Python 单元测试（零依赖，435 项用例）
python -m unittest discover -s tests -p "test_*.py"

# 修改 ui/src/ 后执行类型检查、四向版本校验并重新打包单文件 UI
npm --prefix ui ci
npm --prefix ui run build
```

完整变更历史见 [CHANGELOG.md](./CHANGELOG.md)。

---

## 致谢与协议

- 上游 Fork 来源：[poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)
- 开源协议：[MIT License](./LICENSE)
