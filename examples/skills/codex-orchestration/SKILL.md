---
name: codex-orchestration
description: Playbook for Antigravity x local Codex per-conversation, two-track & stage-based workflow: session_key binding via updateModelContext, Codex enable/disable switch, Low-model short-circuit, Option A two-track complexity boundary (Track S simple local vs Track C dual-plan synthesis), Efficiency-First vs Codex-First execution, 3-stage effort orchestration (plan/execute/review), server track_audit escalation, and isolated read-only codex-review (max 2 rounds).
---

# codex-orchestration: Antigravity × Codex 对话级隔离、两轨分流与分阶段协作规范

本规范用于将 **「每对话独立配置 → 启停开关 & Low 短路 → 5 维两轨判界（简单本地直做 / 复杂双方案对撞） → 逐条合成拍板 → 转译派活与越界审计 → 读改动跑测试验收 → 独立隔离终审」** 闭环落地到 `AGY-Codex Hub` 底座。

---

## 1. 对话绑定与四级入口决策树（MUST）

1. **对话永久主键绑定（`session_key` = `Conversation ID`）**：
   - 每条对话无论是否自定义配置，都以 Antigravity 宿主提供的本对话永久 **`Conversation ID`** 作为唯一主键，并在调用以下 8 个支持会话键的工具时**必须始终透传 `session_key="<conversation-id>"`**（即使处于「跟随全局设置」也绝不省略，彻底消除 `session_key=null` 跨对话串台）：`codex-list-models`、`codex-ask`、`codex-run-task`、`codex-start-task`、`codex-review`、`codex-generate-image`、`agy-codex-open-status`、`agy-codex-resolve-quota-decision`（注意：`codex-task-status`、`codex-cancel-task`、`codex-manage-threads` 不接受 `session_key`，切勿传入）。
   - 若上下文中出现右侧栏附着的临时 `[Codex Session Config | session_key=<conv-xxx>]` 且与 `<conversation-id>` 不同：无论 `codex_enabled` 为 `true` 还是 `false`，均先调用一次 `agy-codex-open-status(session_key="<conversation-id>", adopt_session_key="<conv-xxx>")` 将覆写原子迁移到永久主键（`agy-codex-open-status` 不拉起 `codex.exe`、不执行 Codex，确保预先关闭 Codex 的配置永久落盘到 `<conversation-id>`）；若为 `codex_enabled=false`，随后直接本地完成任务，严禁调用任何 Codex 执行工具。
   - **右侧面板同步**（`agy-codex-open-status` 仅做轻量本地元数据同步，绝不拉起 `codex.exe`、消耗 0 Codex 额度，且优先于 Codex 执行工具短路限制）：
     - *零 Token `PreInvocation` 自动跟随（推荐）*：在 `~/.gemini/config/hooks.json` 安装 `examples/hooks/track_conversation.py`（`PreInvocation`），每次发消息（`invocationNum == 0`）本地记录活跃 `conversationId`，0 Token、0 工具调用、0 上下文胶囊，使右侧 **AGY-Codex Status** 自动跟随重载与跨对话切换。
     - *显式同步 / 临时键迁移*：当用户主动请求打开/同步 **AGY-Codex Status**（如点击侧栏「同步对话」）或需执行临时 `conv-*` 键的一次性迁移（带 `adopt_session_key`）时，直接调用 `agy-codex-open-status(session_key="<conversation-id>", ...)`（不受 `codex_enabled=false` 或反重力档位限制）。
     - *「跟随对话」重启自动重绑*：当上下文出现 `[Codex Sidebar Sync Required | view=session | unbound=true]`（开启「跟随对话」后重启反重力/插件或重开面板时由侧栏自动挂载），或 `codex-list-models` 返回 `user_prefs.sidebar_default_view == "session"` 且重启后本会话尚未调用 `agy-codex-open-status` 时，在本轮开始时并行调用一次 `agy-codex-open-status(session_key="<conversation-id>")`（即使 `codex_enabled=false`、Track S 或 Low 档也生效），无需用户手动点「同步对话」即可自动恢复跟踪。
     - *首次使用自动同步*：在未触发上述显式/迁移同步或两种「跟随对话」自动重绑条件时，仅在**经 `codex-list-models` 预检（或当前上下文）确认 `codex_enabled=true` 且未触发 Low 短路后**，在本对话首次发起实际 Codex 方案/执行调用时（如随 `codex-ask` 或用户显式点名直通 `codex-run-task(execution_track="direct")` 并行）调用一次 `agy-codex-open-status(session_key="<conversation-id>")` 完成自动绑定；除上述两种「跟随对话」自动重绑触发条件外，绝不在确认启用前自动同步，Track S 本地任务、关闭 Codex、Low 短路时绝不触发自动同步（若此前已执行 `adopt_session_key` 迁移，则视为已完成首次绑定）。
     - *按需挂载的侧栏上下文胶囊*：对话已绑定永久主键且处于稳态时，右侧栏会自动清空输入框胶囊（避免每轮重复附带）；仅在需要模型介入时按语义短时挂载并在工具调用/恢复后自动清除：临时 `conv-*` 迁移或刚在侧栏开启/修改路由策略与备注（`AGY-Codex 对话配置`）、以及活跃的 AGY/Codex 配额预警或侧栏离线决策（`AGY-Codex 配额提醒`）。输入框未挂载胶囊不代表本对话关闭了 Codex，始终以 `codex-list-models(session_key="<conversation-id>")` 与服务端持久化状态为唯一真源。
     - *可选 `PreToolUse` 兜底*：在 `~/.gemini/config/hooks.json` 安装 `examples/hooks/inject_session_key.py`（`PreToolUse`），当 8 个 Codex 会话工具的 `session_key` 缺失、`null` 或空白且宿主 `conversationId` 合法时自动补齐。
2. **第 1 级 · Codex 启停总开关（`codex_enabled`，默认全局关闭）与动态 5h 额度护栏 / 耗尽处置**：
   - **默认全局 `codex_enabled=false`**：新对话默认不调用 Codex，仅在当前对话通过侧栏顶端开关（仅对当前对话生效）或发送 `/codex`（调用 `agy-codex-open-status(session_key="<conversation-id>", enable_codex=true)` 开启本对话并自动打开右侧边栏跟随本对话记录）后才启用。
   - 若本对话或继承的全局配置为 `codex_enabled=false`（不使用 Codex），**严禁调用任何 Codex 执行工具**，工作由反重力本地完成（后端 5 个执行工具硬拦截返回 `CODEX_DISABLED`）；若同时触发下方 AGY 模型额度预警/耗尽，则优先遵循 `agy_quota_disposition` 提示或询问用户。
   - **动态 5h 额度护栏与双侧耗尽处置（`quota_disposition` / `agy_quota_disposition`）**：
     - 当 Codex 5h 剩余降至 **≤ 5%**（或配置的 `quota_guard_5h_min_remaining_percent`）、`quota_guard.paused == true`、或工具返回 `CODEX_QUOTA_PAUSED` / `CODEX_QUOTA_HANDBACK` / `CODEX_QUOTA_EXCEEDED`（以及 `codex-task-status` 失败返回含 `quota_disposition` —— 始终读取工具文本中内嵌的 `[Quota Disposition | ...]` 区块及 `structuredContent`）时：
       - **正在执行的任务保持完成**。
       - 若多账号轮换已同步切至健康备用号（`rotation_state == "rotated"`，`action_required == "retry_on_rotated_account"`）：直接在新备用账号上重试被中断的调用。
       - 若存在健康备用号等待在途任务清空或冷却结束（`rotation_state` 为 `waiting_drain` / `ready_to_rotate` / `waiting_cooldown`，`action_required == "wait_rotation"`）：**禁止反重力重复接管仍在 Codex 队列中的任务**，等待在途任务/冷却结束后自动切至备用号继续。
       - 仅当**无任何可用 Codex 备用号**（`rotation_state == "none"`）时，按 `quota_disposition.action_required` / `policy`（由模型调度中的仅限 Codex 三选一开关 `quota_exhausted_behavior` 控制：`auto_handback` / `wait_for_reset` / `ask_user`）执行：
         - **`action_required == "handback_local"`（`auto_handback` · 退回反重力执行 · 已确认反重力可用）**：排队中的 Codex 任务被撤回（`handback_to_antigravity=true`），未完成任务直接退回反重力单模型本地继续执行（遵循下方单向交接规则，执行策略切为反重力独立模式，**无需用户发送“继续”**），确认 Codex 额度恢复后才恢复原调度策略。（若 AGY Gemini 主池状态为 `exhausted_no_standby` 或 `unknown`，服务端会禁止自动退回并升级为 `ask_user_choice`，严禁盲目退回给未确认可用的反重力模型。）
         - **`action_required == "wait_for_reset"`（`wait_for_reset` · 等待额度重置 · 顺延 1 分钟自动续跑）**：服务端自动记录等待决策并启动恢复监控。当 `quota_disposition.resume_wait_sec` 为有效正整数（已自带 `resets_at + 60s` 额度更新缓冲）时，立即调用 `schedule(DurationSeconds=resume_wait_sec, Prompt=<包含剩余范围、文件路径、验收命令的自包含续跑指令>)` 并直接结束本轮（等待期间 0 Token，到期后由 Reactive Wakeup 自动唤醒并继续任务，**无需用户在对话窗口发送“继续”**；前提：桌面端持续运行未重启）。若重置时间未知（`resume_wait_sec` 为 `null`），服务端会自动降级为 `ask_user_choice`。
         - **`action_required == "ask_user_choice"`（`ask_user` · 对话中弹窗询问）**：排队任务暂停等待用户选择（`handback_to_antigravity=false`）。先核对 `[Codex Session Config]` 中的 `quota_decision(...)`——若用户已在 **AGY-Codex Status** 侧栏离线卡片提交选择，直接遵循该唯一生效结果，严禁重复弹窗；否则**必须立即调用 `ask_question`**（禁止擅自本地接管或静默重试），向用户展示额度来源（Codex）、当前阶段、重置时间 `resets_at` 与预计等待时长。仅提供 `available_choices` 中存在的选项：① 退回反重力执行（仅当 `"handback_local"` 在列时提供；`recommended_choice == "handback_local"` 时标 `(Recommended)`）；② 等待额度重置（顺延 1 分钟自动继续；**仅当 `resume_wait_sec >= 60` 且 `"wait_for_reset"` 在列时提供**；5h 重置 ≤ 2 小时时标 `(Recommended)`）；③ 取消本次任务 / 手动暂停（当 `"cancel_task"` 在列时提供）。用户选定后，若处置中包含 `decision_id`，立即调用 `agy-codex-resolve-quota-decision(decision_id=..., action=..., expected_revision=..., session_key="<conversation-id>")` 原子同步至服务端（侧栏卡片立即消除；若返回 `conflict` 则以已生效选择为准）。选定后两项均自动继续，无需用户再发送“继续”：选退回则立即切反重力单模型继续；选等待（且 `resume_wait_sec` 有效，未知时禁止调用 `schedule`）则同时调用 `schedule(DurationSeconds=resume_wait_sec, Prompt=<自包含续跑指令>)` 并直接结束本轮，到点自动唤醒续跑。
     - **单开关智能切号（AGY 与 Codex）**：两侧均仅提供一个「开启智能切号」总开关（AGY `enabled`、Codex `account_rotation_enabled`）与一个可编辑的 5h 预留缓冲阈值（AGY 默认 **10%** `lowQuotaThresholdPct`，Codex 默认 **5%** `quota_guard_5h_min_remaining_percent`），旧主动切号字段始终与总开关同步。正常池（Tier 0：原始浮点周额 ≥ 5% 且 5h 可用）严格按周重置时间最早升序排序：AGY 空闲时对周重置早至少 **1 小时**（`PROACTIVE_MIN_EARLIER_MS = 3600 * 1000`）的正常备用号主动切入；Codex 在冷却期与 `manual_pin_until` 之外对周重置严格早于当前号（`candidate_reset < active_reset`）的正常备用号热切。`0% < 周额 < 5%` 的尾额号（Tier 1）仅在当前号真正 0% 耗尽或被限流阻断且无 Tier 0 时应急兜底；`周额 <= 0%` 的账号在刷新拿到真实正余额前绝不切入。
     - **仅允许 Codex → 反重力单向交接**。当所有 Codex 账号的 5h 剩余额度均降至配置的护栏阈值（默认 **≤ 5%**）或因其他原因不可用、没有健康备用号且已确认反重力可用时，按上述策略交接。周额度大于 0% 且不足 5% 的备用号仅在额度真正耗尽或服务端阻断时应急使用，单纯触及 5h 护栏不得切入。
       - 当 `solo_antigravity_mode=true` 且已自动或经用户选择执行 `handback_local` 时，由反重力**全程独立完成剩余任务**，直至确认 Codex 恢复。此规则优先于下方两轨判界和两种执行策略。跳过盲测双方案对撞、所有 Codex 派活和 `codex-review`。
       - 方案阶段只输出一份方案并自查风险。执行前检查 `git status` 和 `git diff`，保留已有改动。审查阶段在本地检查差异并运行相关测试，说明未能验证的部分。
   - **反重力额度护栏**依据 `agy_quota_disposition` 独立执行（不受模型调度中仅限 Codex 的 `quota_exhausted_behavior` 开关影响）。长任务前先检查 `low_no_standby` 和 `exhausted_no_standby`。AGY 缓冲阈值默认为 10%，可通过 `lowQuotaThresholdPct` 调整。若 AGY 已耗尽且无备用号，严禁盲目退回。宿主完全阻断后可能无法再发起询问。
     - AGY 额度预警不得触发反向派活或修改委派策略。当 `action_required == "switch_secondary_pool"` 时，提示用户切换至同账号可用的 Claude / GPT 次级池。
     - 当 `action_required == "ask_user_choice"`（无可用次级池）时，调用 `ask_question` 展示余额和重置时间，只提供 `available_choices` 中列出的选项（等待重置或取消任务）。仅在用户选择等待且 `resume_wait_sec >= 30` 时安排定时续跑。
3. **第 2 级 · 开启 Codex 前提下的 Low 模型短路**：在 `codex_enabled=true` 前提下，当 Antigravity 当前使用 **Low 模型 / 低思考档位** 时，**自动短路不调用任何 Codex 执行工具**（`codex-ask`、`codex-run-task`、`codex-start-task`、`codex-review`、`codex-generate-image`），由反重力直接快速完成；仅当用户在本轮消息中**显式指名要求**调用 Codex 时才破例执行。第 1.1 条中显式同步、临时键迁移与「跟随对话」自动重绑所需的轻量 `agy-codex-open-status` 调用绝不拉起 `codex.exe`、不耗 Codex 额度，不受此执行工具短路限制。
4. **第 3 级 · 领域准入与任务分级判轨（方案 A 两轨边界 · 服务端策略 `v2`）**：
   - **`balanced`（效率优先）后端准入前置门控**：AGY 擅长且负责前端，Codex 擅长且负责后端。在 `balanced` 策略下，**任务涉及后端代码是触发调用 Codex 的必要前提**（除非用户显式要求调用 Codex）：
     - **纯前端 / UI / 样式 / 文案 / 文档（不涉及后端代码）**：无论涉及多少文件或多少行代码，均由反重力本地独立完成，**零 Codex 调用**（不启动 `codex.exe`、跳过盲测对撞、跳过 Codex 派活与 `codex-review`）。注意：仅调用既有 API、只读参考后端源码或需求中提及“接口”字样，均不构成后端代码修改。
     - **归属未明（如共享类型、根因未明的跨端报错）**：先由反重力本地排查，不预调用 Codex；待确认需要修改后端代码后，再按下方 Track S / Track C 判轨。
     - **中途发现涉及后端**：原判纯前端的任务在排查/实现过程中发现需修改后端或前后端接口契约时，立即暂停扩大改动，按后端准入 + Track S/C 重新判轨。
     - **前后端混合任务口径**：`balanced` 下 Track S 的文件/行数预算以**后端实际改动**计（纯前端文件数不放大独立的简单后端微调）；但凡涉及真实前后端 API/Schema 契约变更或后端高风险改动（哪怕 1 行），直接进 Track C。
     - **`codex_first`（Codex 优先）**：不设后端准入门控，沿用整任务（不区分前后端）的 Track S / Track C 判轨规则。
   - **Track S · 简单 / 小任务（以下 5 项必须全部满足 — AND 准入）**：
     1. **单目标**：仅 1 个可独立验收的交付目标（单点修复 + 其回归测试算 1 个目标）；
     2. **小规模**：单仓库、明确列出 **≤ 2 个具体文件**（含测试），实际新增 + 删除总行数 **≤ 80 行**（`balanced` 下按后端改动计，`codex_first` 下按整任务计）；
     3. **路径唯一清晰**：目标位置、根因与改法明确，无需架构权衡或多路线对比；
     4. **零架构 / 契约变更**：纯模块内部局部实现；不新增模块/大重构、不改公共 API / MCP Schema / 持久化 Schema / 数据库迁移、不删除或重命名文件；
     5. **低风险局部可逆**：不触及高风险区（鉴权/权限/安全边界、计费/额度/重置卡、不可逆数据操作、依赖/构建/部署配置）。
     - **默认执行（`balanced` 与 `codex_first` 统一）**：**跳过双方案对撞、跳过 `codex-list-models` 预检与例行 `codex-review`**，由反重力直接本地修改并局部自测交付，消除转译往返损耗并节省 Codex 5h 额度。
     - **中途越界升轨**：执行中一旦发现牵连超过 Track S 红线或自测异常失败，立即暂停扩大修改，升轨进入 **Track C**。
     - **用户显式点名直通 Codex**：若用户明确要求由 Codex 直接修改某个简单小任务，调用 `codex-run-task(session_key=..., execution_track="direct", allowed_paths=[...])`（服务端事前硬校验 ≤ 2 个具体文件且禁止通配符/目录，事后全量 `git_audit` 核验 ≤ 80 行且无删改/越界；若返回 `track_audit.exceeded == true`，必须补跑独立 `codex-review` 再本地交付）。
   - **Track C · 大 / 多 / 复杂任务（命中任意 1 条即升轨 — OR 兜底；`balanced` 下仅在确认涉及后端后触发）**：
     - 多任务（≥ 2 个独立子目标）、预计/实际 **≥ 3 个文件** 或变更 **> 80 行**、跨模块/前后端契约联动、根因未明或范围含糊、存在 ≥ 2 种可行技术方案需权衡、任何公共契约/Schema/架构变更、任何高风险敏感区改动（哪怕 1 行），或用户明确要求「先出方案 / 对撞 / 规划」。
5. **第 4 级 · Track C 强制前置预检**：
   - 进入任何需要调用 Codex 的 Track C 任务前，**必须先调用一次** `codex-list-models(session_key=...)` 加载最新生效 `user_prefs`、权威 `routing_policy` 与实时 `quota_guard`（若仅需确认当前策略是否为 `balanced` 以决定纯前端任务是否跳过 Codex，可传 `policy_only=true`，不拉起 `codex.exe`、不触发实时刷新）。

---

## 2. Track C 两层正交编排与 3 阶段强度矩阵（Schema v3）

1. **任务调度策略（`delegation_strategy` · 全局默认 + 对话独立覆盖）**：
   - **`balanced`（效率优先）**：
     - **前置前提**：仅当任务**涉及后端代码**（服务端业务逻辑/API/数据库/持久化/算法/CLI/MCP 服务端/后端测试）且达到 Track C 规模或风险时才进入以下 Codex 协作流程（用户显式点名调用除外）；纯前端/UI/样式/文案任务无论大小均由反重力本地独立完成。
     - **阶段 1 · 盲测双方案共创与对撞（`plan` · 服务端硬护栏）**：反重力查代码/查数据/查线上并独立出方案 A；同时并行调用 **`codex-ask(blind_plan=True, session_key=..., cwd=..., user_request=<用户原始需求原文>, context_paths=[...], constraints=[...])`** 让 Codex 独立出方案 B。**严禁**向 `blind_plan=True` 传入 `prompt`、`thread_id`、方案 A 草稿或引导性措辞（如 `Plan A` / `我建议采用` / `do you agree`），服务端硬护栏会直接拦截（`BLIND_PLAN_VIOLATION` / `BLIND_PLAN_ANCHORING_REJECTED`）并强制开全新只读隔离线程与中性第一性原理提示词。仅在双方独立方案均产出后，反重力再逐条对比合成一份（标清采纳了谁的、没采纳的为什么）交用户拍板。
     - **阶段 2 · 定接口与分工执行（`execute`）**：用户拍板后，反重力定接口与验收标准——**前端/交互/文案由反重力写，后端/核心逻辑/算法/单测派活给 Codex**（传 `execution_track="dual_plan"` 并用互斥 `allowed_paths`/`forbidden_paths` 安全并行）。
     - **阶段 3 · 验收与隔离审查（`review`）**：反重力读全部改动、跑测试验收，随后**必须**调用 `codex-review` 做独立隔离终审（最多 2 轮），通过则本地交付。
   - **`codex_first`（Codex 优先）**：
     - **阶段 1 · 盲测双方案共创与对撞（`plan` · 服务端硬护栏）**：反重力独立出方案 A，并行调用 `codex-ask(blind_plan=True, ...)` 产出独立方案 B → 逐条对比合成一份交用户拍板。
     - **阶段 2 · 全量执行交 Codex（`execute`）**：拍板后反重力**严禁直接修改业务代码**，将全部开发/重构/测试执行派给 Codex（传 `execution_track="dual_plan"`；预计 <2.5 分钟优先用 `codex-run-task`，长任务用 `codex-start-task`）。
     - **阶段 3 · 反重力严格验收与隔离终审（`review`）**：Codex 完成后，反重力读全部改动、跑测试验收；不通过则明确列问题让 Codex 同线程返工；测试通过且存在代码写入时**必须**调用独立只读 `codex-review`（最多 2 轮），通过则本地交付。
2. **模型与推理配置（`mode` · 保持 Schema v3 精简 3 阶段）**：
   - **`auto`（分级编排）**：常规调用省略 `reasoning_effort`，由服务端按 3 个工作阶段自动应用：`plan`（`codex-ask`）、`execute`（`codex-run-task`/`codex-start-task`）、`review`（`codex-review`）。若用户在对话中显式指定思考强度（`low`/`medium`/`high`/`xhigh`/`max`/`ultra`/`persistent`），直接透传 `reasoning_effort` 覆盖当前阶段默认值（`persistent` 仅用于 `codex-start-task` 长任务，且目标模型需支持该档位，如 `gpt-6.3-astra`）。
   - **`manual`（固定模型）**：由服务端自动强制使用用户指定的 `manual_model` 与 `manual_reasoning_effort`。

---

## 3. 五要素结构化 Task Brief（不要倾倒对话全文）

给 Codex 派工时，Prompt 必须精炼包含以下 5 项：
- **目标**：唯一核心交付物（做什么行为/修什么 Bug）。
- **范围**：允许读写的路径（与 `allowed_paths` 对齐）及禁止触碰区域（与 `forbidden_paths` 对齐）。
- **约束**：已锁定的接口契约、代码规范、不顺手加功能、**严禁自动 `git push` 或推送至 GitHub/远程仓库（必须先经用户人工验收确认）**。
- **验收**：可逐条检查的边界条件与交付前自测命令。
- **停止条件**：当任务事实与现有代码不符、关键信息缺失或必须越界修改时，**立即停止并回报缺失项，严禁擅自脑补**。

---

## 4. 人工验收与推送红线（MUST）

- 无论处于「效率优先」还是「Codex 优先」模式，在完成代码实现、本地自测与隔离终审后，**必须先停留在本地向用户汇报并等待人工验收**。
- **严禁自动执行 `git push` 或上传推送至 GitHub / 任何远程仓库**；只有在用户明确验收通过并指令推送后，才允许执行推送。

---

## 5. 强制模型与配额可见性汇报

每次调用 Codex 后，回复中必须明确标出工具返回的实际模型、思考强度与关键状态，例如：
- 方案：`已完成方案对撞（codex-ask，gpt-6.3-astra / xhigh，thread：<id>）`
- 编码：`已委派 Codex（gpt-6.3-astra / high，thread：<id>，track：dual_plan，scope：codex_mcp/）完成后端实现...`
- 越界：`直通审计触发升轨（track_audit：escalated，原因：EXCEEDED_MAX_LINES），已补充独立终审...`
- 终审：`已完成独立终审（codex-review，第 1/2 轮，gpt-6.3-astra / high，结论：PASS，挡上线 0 / 建议 2）`
- 若返回包含 `quota_warning`，主动提示用户当前 5h 额度剩余百分比。
