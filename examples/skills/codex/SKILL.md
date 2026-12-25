---
name: codex
description: >-
  Enable Codex collaboration for the current conversation, automatically open the
  AGY-Codex Status right sidebar in Follow-Conversation mode, and execute the
  user's task with local Codex. Triggered via `/codex` (with or without an inline
  task prompt).
---

# `/codex`: 开启本对话 Codex 协作并自动跟随侧栏

当用户输入 `/codex`（可附带任务描述，也可单独发送 `/codex`）时，严格按以下步骤执行：

## 1. 立即开启当前对话 Codex 并打开右侧跟随边栏（MUST · 首步执行）

1. 从 `<user_information>` 读取当前对话永久主键 `<conversation-id>`。
2. 若当前上下文中存在右侧栏附着的临时 `[Codex Session Config | session_key=<conv-xxx>]` 键，同步带上 `adopt_session_key="<conv-xxx>"`。
3. 立即调用一次：
   ```json
   agy-codex-open-status({
     "session_key": "<conversation-id>",
     "enable_codex": true
   })
   ```
   这一步会原子完成三件事：
   - 仅为当前对话写入 `session_overrides["<conversation-id>"].codex_enabled = true`（**绝不修改全局开关设置**）。
   - 自动弹出/聚焦右侧 **AGY-Codex Status** 边栏（`aux_pane`）。
   - 自动切换侧栏至 **「本对话」跟随模式** 并实时绑定当前对话记录（侧栏顶端 Codex 开关同步亮起）。

## 2. 遵循四级配置优先级并调用 `codex-route` 零启动路由

- **严格遵循四级配置优先级**（与 `codex-orchestrator.md` 一致）：
  1. 本轮手动 `conv-*` 临时便利贴（迁移后以返回的有效偏好为准，高于同轮 `source=hook`）；
  2. `PreInvocation` Hook 注入的 `[Codex Session Config | source=hook | ...]`（本轮磁盘真源，严格高于冲突的永久会话侧边栏贴片，保留配额告警）；
  3. 侧边栏永久会话 `[Codex Session Config]`；
  4. 若尚无任何配置标记，对非琐碎任务绝不盲猜关闭，直接调一次零启动 `<5ms` 的 `codex-route(session_key="<conversation-id>", ...)` 查明真实 `codex_enabled` 与路由。
- **路由与执行**：
  - 若 `/codex` 附带了任务，调用 `codex-route(session_key="<conversation-id>", cwd=..., task_summary=...)`（纯本地 Python `<5ms`，绝不启动 `codex.exe`）获取领域画像、协作模式（`solo_fast` / `spec_split_parallel` / `adversarial_codesign` / `producer_critic` / `wave_dag`）与三阶段引擎/模型计划；若返回 `require_codex=false` 则由反重力本地完成。
  - 若单独发送 `/codex` 需回报实时额度概览，可再调用一次 `codex-list-models(session_key="<conversation-id>")` 刷新模型与实时 5h 额度护栏（`quota_guard` / `quota_disposition`）。
- 若 `quota_guard.paused == true` 且 `quota_disposition.action_required == "ask_user_choice"`，按 `codex-orchestrator.md` 调用 `ask_question` 交由用户决定处置方式，严禁静默绕过。

## 3. 执行当前对话任务

- **若 `/codex` 后附带了具体任务**：
  - 始终在 13 个会话型 Codex 工具中透传 `session_key="<conversation-id>"`。
  - 按 `codex-route` 返回的领域画像与协作模式（`solo_fast` / `spec_split_parallel` / `adversarial_codesign` / `producer_critic` / `wave_dag`）推进分工：若 `require_codex=false` 则由反重力本地独立完成；需要双模型协同时遵循 `codex-orchestrator.md` 与 `codex-orchestration`（Stage 1 架构定稿/只读审稿 → Stage 2 受定稿约束并行编码或 Wave DAG → Stage 3 实证双路终审 `codex-review`，最多 2 轮）。
  - 明确要求 Codex 直接执行的单点小改动（≤ 2 文件且 ≤ 80 行）：可使用 `codex-run-task(session_key="<conversation-id>", execution_track="direct", allowed_paths=[...])`；若 `track_audit.exceeded == true` 则补跑独立 `codex-review`。
- **若用户仅单独发送 `/codex` 未附带任务**：
  - 向用户确认当前对话已开启 Codex 调用（不影响全局默认设置），右侧边栏已打开并跟随本对话记录，简报当前生效策略、主模型与额度概览，并请用户输入需要交由 Codex 协作的任务。

## 4. 红线约束

- 仅开启当前对话，**不得修改全局 `codex_enabled`**。
- 严禁自动执行 `git push` 或推送至远程仓库，所有代码改动均先停留在本地等待用户验收。
- 每次调用 Codex 后必须明确汇报实际返回的 `model`、`reasoning_effort`、`thread_id` 与审查 `verdict`。
