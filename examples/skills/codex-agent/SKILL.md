---
name: codex-agent
description: >-
  Guided natural-language wizard to connect, configure, and auto-discover models
  for execution engine agents (built-in Codex, Pi Agent, Claude Code, Gemini CLI,
  OpenCode, or user-developed custom CLI agents) in AGY-Codex Hub. Automatically
  detects installed CLIs and connected models without storing API keys inside the
  plugin, lets the user choose which discovered models to include in plugin
  recognition, and configures Sidebar visibility. Triggered via `/codex-agent`
  (from chat, Sidebar "+ Add Agent" capsule, or Dashboard Agents tab).
---

# `/codex-agent`：智能体接入与已接入模型自动识别向导

本技能是 `AGY-Codex Hub` 的极简 **「执行智能体接入与模型识别」** 胶囊向导。用户只需用一句话描述想要接入或整理的智能体，你负责：
1. **自动侦测本机已安装的 CLI 与已接入模型**（绝不在插件内配置或保存任何 API Key / Token）；
2. **智能补全配置草案**（优先复用已有内置智能体，避免重复创建）；
3. **让用户勾选哪些识别到的模型加入插件识别目录**，并可选设置是否在侧边栏显示；
4. **经用户明确确认后调用 `agy-codex-agents` 落盘生效**，主控台「智能体」页与侧边栏「模型调度」即时同步。

---

## 0. 核心边界与安全纪律（MUST）

- **零密钥原则**：API Key、OAuth、Base URL 等认证信息完全由各实际智能体 CLI 自行管理；**严禁**将任何密钥、Token、敏感环境变量值写入 `engine` 配置或对话输出。自定义 CLI 的 `env_names` 字段仅填写环境变量**名称**（如 `OPENAI_API_KEY`），绝不填值。
- **账号池边界诚实声明**：只有 `Codex` 和 `Pi Agent` 共享插件的 Codex 多账号池并支持按对话绑定不同 Codex 账号；`Claude Code`、`Gemini CLI`、`OpenCode` 及所有自定义 CLI 均为 `independent` 独立认证，即使导入了 GPT 模型也走各自 CLI 的认证与额度。
- **确认后落盘与安全禁用默认**：在调用 `agy-codex-agents(action="save_agent" | "set_models" | "set_sidebar_visibility")` 之前，**必须**先向用户展示清晰预览并通过 `ask_question` 确认。出于安全边界，通过 `agy-codex-agents(action="save_agent")` 新建或修改命令参数的自定义 CLI 智能体**服务端强制默认为禁用状态（`enabled=false`）**，需用户在主控台「智能体」页人工核对命令并点击启用后才可执行探测或任务。

---

## 1. 标准执行流程

### 步骤 1：读取现状并吸收用户描述
1. 调用 `agy-codex-agents(action="list", session_key="<conversation-id>")` 读取当前所有内置与自定义智能体、已发现/已选模型、版本号 `engines_revision` 以及 `sidebar_engine_visibility`。
2. 解析用户在 `/codex-agent` 后（或随侧边栏 `/codex-agent` 胶囊一起）补充的描述：
   - **场景 A · 整理/识别已有内置智能体的模型**（如 `Claude Code`、`Gemini CLI`、`OpenCode`）：
     - 不要新建重复的自定义智能体！直接调用 `agy-codex-agents(action="discover_models", engine_id="<id>", refresh=true, session_key="<conversation-id>")` 自动识别该智能体在本机已接入的模型。
   - **场景 B · 接入新的自定义 CLI 智能体**（如 `aider`、`cursor-agent`、`goose`、用户自研 CLI 等）：
     - 若用户只说了名称或简短描述，先在本机用只读方式探查 CLI（如 `where <cmd>` / `command -v <cmd>`、`<cmd> --help`、`<cmd> --version`）以自动补全：
       - `executable`、基础 `args`、`readonly_args` / `write_args`
       - `prompt_transport`（`stdin` 或 `arg` + `{prompt}`）与 `output_format`（`text` / `json` / `jsonl`）
       - `model_flag`（如 `--model`）、`effort_flag`、`resume_flag`
       - `models_args`（若该 CLI 支持列出模型的子命令/参数，如 `["models"]` 或 `["--list-models"]`）
     - 如果 CLI 有公开的模型列表命令且用户已提及该 CLI，可用只读命令获取本机已接入的模型列表作为候选；仅在实在无法自动推断关键参数时，才精简追问用户。
   - **场景 C · 用户未补充任何内容（仅发了 `/codex-agent`）**：
     - 直接调用 `ask_question` 询问用户想做什么：
       1. `自动识别已有内置智能体（Claude Code / Gemini CLI / OpenCode）的模型并筛选导入 (Recommended)`
       2. `接入一个新的自定义 CLI 智能体（告诉我工具名或命令，我自动补全配置并识别模型）`
       3. `调整哪些智能体显示在侧边栏「模型调度」中`

### 步骤 2：展示预览并让用户勾选要纳入插件识别的模型
向用户呈现简洁、结构化的预览：
- **目标智能体**：名称、ID、可执行路径、认证来源（`共享 Codex 账号池` / `独立认证`）、核心能力标签（只读 / 写入 / 指定模型 / 思考强度）。
- **自动识别到的候选模型清单**：明确区分 `已发现（本机真实接入）`、`手动补充`、`内置预设`。

随后调用 `ask_question` 让用户确认：
1. 若存在多个候选模型，提供多选（`is_multi_select: true`）或清晰快捷项，让用户**自定义勾选哪些模型加入到插件的识别当中**（`model_selection_mode="selected"` + `selected_models=[...]`），或选择保留“自动全部识别”（`model_selection_mode="auto"`）。
2. 同时确认是否将该智能体加入侧边栏显示（若当前 `sidebar_engine_visibility.mode == "selected"`）。

### 步骤 3：调用 `agy-codex-agents` 落盘
根据用户确认结果，使用最新 `expected_revision`（从 `list` 或前一次返回值读取）依次调用：
1. 新增/更新自定义智能体：`agy-codex-agents(action="save_agent", engine={...}, create_only=..., expected_revision=..., session_key="<conversation-id>")`
2. 写入自定义筛选的模型目录：`agy-codex-agents(action="set_models", engine_id="<id>", model_selection_mode="selected"|"auto", selected_models=[...], models=[...], default_model="...", expected_revision=..., session_key="<conversation-id>")`
3. 若需更新侧边栏显示：`agy-codex-agents(action="set_sidebar_visibility", sidebar_engine_visibility={"mode": "selected"|"all", "ids": [...]}, session_key="<conversation-id>")`

### 步骤 4：交付提示
落盘成功后，用 2–3 句话告知用户：
- 已保存的智能体 ID、已纳入插件识别的模型列表（数量及默认模型）、认证来源说明；
- 提示用户可在 **主控台「智能体」页** 随时做真机连接测试 / 试跑对话 / 勾选侧边栏显示，并在 **侧边栏或主控台「模型调度」** 中按设计 / 执行 / 审核三阶段直接选用这些模型。
