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
   - 仅为当前对话写入 `session_overrides["<conversation-id>"].codex_enabled = true`（**绝不修改全局默认的 `codex_enabled=false`**）。
   - 自动弹出/聚焦右侧 **AGY-Codex Status** 边栏（`aux_pane`）。
   - 自动切换侧栏至 **「本对话」跟随模式** 并实时绑定当前对话记录（侧栏顶端 Codex 开关同步亮起）。

## 2. 读取生效策略并按门控决定是否拉起 Codex

- **优先读取零启动策略**：若上下文尚未附着当前生效策略，先调用 `codex-list-models(session_key="<conversation-id>", policy_only=true)`（仅读本地偏好、`routing_policy` 与缓存护栏快照，**不启动 `codex.exe`、不触发实时刷新或 RPC**）获取本对话生效的调度策略（`delegation_strategy`）与模型配置。
- **按策略门控决策**：
  - 若 `/codex` 附带了任务且生效策略为 `balanced`（效率优先），且用户未显式指定由 Codex 修改前端：**先判断是否涉及后端代码**——纯前端/UI/样式/文案任务无论大小均由反重力本地独立完成，直接结束 Codex 链路（不调用实时 `codex-list-models`、不启动 `codex.exe`）；归属未明时先由反重力本地排查。
  - 仅在确认任务需要调用 Codex（如 `balanced` 涉及后端且达到 Track C、`codex_first` 达到 Track C、用户显式要求 Codex 执行，或单独发送 `/codex` 需回报实时额度概览）时，再调用一次实时 `codex-list-models(session_key="<conversation-id>")` 刷新模型与实时 5h 额度护栏（`quota_guard` / `quota_disposition`）。
- 若 `quota_guard.paused == true` 且 `quota_disposition.action_required == "ask_user_choice"`，按 `codex-orchestrator.md` 调用 `ask_question` 交由用户决定处置方式，严禁静默绕过。

## 3. 执行当前对话任务

- **若 `/codex` 后附带了具体任务**：
  - 始终在 8 个会话型 Codex 工具中透传 `session_key="<conversation-id>"`。
  - 注意区分「开启本对话 Codex 协作能力」与「实际触发 Codex 调用」：当生效策略为 `balanced`（效率优先）且用户未明确要求 Codex 改动前端时，**仅当任务涉及后端代码**才进入 Track S/C 判轨；纯前端/UI/样式任务由反重力本地独立完成，不消耗 Codex 额度。前后端混合任务下，Track S 文件/行数预算仅按**后端改动**计，但凡涉及真实前后端 API/Schema 契约变更或后端高风险改动（哪怕 1 行）直接进入 Track C。
  - 复杂 / 多文件 / 架构或需求待权衡任务（Track C；`balanced` 下需涉及后端）：遵循 `codex-orchestrator.md` 与 `codex-orchestration`（盲测双方案对撞 `codex-ask(blind_plan=True, ...)` → 合成确认 → 按 `balanced` / `codex_first` 分工派活 → 本地验收测试 → 独立只读 `codex-review`，最多 2 轮）。
  - 明确要求 Codex 直接执行的单点小改动（≤ 2 文件且 ≤ 80 行）：可使用 `codex-run-task(session_key="<conversation-id>", execution_track="direct", allowed_paths=[...])`；若 `track_audit.exceeded == true` 则补跑独立 `codex-review`。
- **若用户仅单独发送 `/codex` 未附带任务**：
  - 向用户确认当前对话已开启 Codex 调用（不影响全局默认关闭状态），右侧边栏已打开并跟随本对话记录，简报当前生效策略、主模型与额度概览，并请用户输入需要交由 Codex 协作的任务。

## 4. 红线约束

- 仅开启当前对话，**不得修改全局 `codex_enabled`**。
- 严禁自动执行 `git push` 或推送至远程仓库，所有代码改动均先停留在本地等待用户验收。
- 每次调用 Codex 后必须明确汇报实际返回的 `model`、`reasoning_effort`、`thread_id` 与审查 `verdict`。
