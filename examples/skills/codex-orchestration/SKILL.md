---
name: codex-orchestration
description: Playbook for Antigravity x local Codex per-conversation, two-track & stage-based workflow: session_key binding via updateModelContext, Codex enable/disable switch, Low-model short-circuit, Option A two-track complexity boundary (Track S simple local vs Track C dual-plan synthesis), Efficiency-First vs Codex-First execution, 3-stage effort orchestration (plan/execute/review), server track_audit escalation, and isolated read-only codex_review (max 2 rounds).
---

# codex-orchestration: Antigravity × Codex 对话级隔离、两轨分流与分阶段协作规范

本规范用于将 **「每对话独立配置 → 启停开关 & Low 短路 → 5 维两轨判界（简单本地直做 / 复杂双方案对撞） → 逐条合成拍板 → 转译派活与越界审计 → 读改动跑测试验收 → 独立隔离终审」** 闭环落地到 `antigravity-codex-mcp` 底座。

---

## 1. 对话绑定与四级入口决策树（MUST）

1. **对话永久主键绑定（`session_key` = `Conversation ID`）**：
   - 每条对话无论是否自定义配置，都以 Antigravity 宿主提供的本对话永久 **`Conversation ID`** 作为唯一主键，并在调用以下 7 个支持会话键的工具时**必须始终透传 `session_key="<conversation-id>"`**（即使处于「跟随全局设置」也绝不省略，彻底消除 `session_key=null` 跨对话串台）：`codex_list_models`、`codex_ask`、`codex_run_task`、`codex_start_task`、`codex_review`、`codex_generate_image`、`codex_open_status`（注意：`codex_task_status`、`codex_cancel_task`、`codex_manage_threads` 不接受 `session_key`，切勿传入）。
   - 若上下文中出现右侧栏附着的临时 `[Codex Session Config | session_key=<conv-xxx>]` 且与 `<conversation-id>` 不同：无论 `codex_enabled` 为 `true` 还是 `false`，均先调用一次 `codex_open_status(session_key="<conversation-id>", adopt_session_key="<conv-xxx>")` 将覆写原子迁移到永久主键（`codex_open_status` 不拉起 `codex.exe`、不执行 Codex，确保预先关闭 Codex 的配置永久落盘到 `<conversation-id>`）；若为 `codex_enabled=false`，随后直接本地完成任务，严禁调用任何 Codex 执行工具。
   - **右侧面板同步**：
     - *显式同步 / 临时键迁移*：当用户主动请求打开/同步 **AGY-Codex Status**（如点击侧栏「同步本对话记录」）或需执行临时 `conv-*` 键的一次性迁移（带 `adopt_session_key`）时，直接调用 `codex_open_status(session_key="<conversation-id>", ...)`（不拉起 `codex.exe`，不受 `codex_enabled=false` 限制）。
     - *首次使用自动同步*：仅在**经 `codex_list_models` 预检（或当前上下文）确认 `codex_enabled=true` 且未触发 Low 短路后**，在本对话首次发起实际 Codex 方案/执行调用时（如随 `codex_ask` 或用户显式点名直通 `codex_run_task(execution_track="direct")` 并行）调用一次 `codex_open_status(session_key="<conversation-id>")` 完成自动绑定；绝不在确认启用前自动同步，Track S 本地任务、关闭 Codex、Low 短路时绝不触发自动同步（若此前已执行 `adopt_session_key` 迁移，则视为已完成首次绑定）。
     - *可选兜底*：在 `~/.gemini/config/hooks.json` 安装 `examples/hooks/inject_session_key.py`（`PreToolUse`），当 7 个 Codex 会话工具的 `session_key` 缺失、`null` 或空白且宿主 `conversationId` 合法时自动补齐。
2. **第 1 级 · Codex 启停总开关（`codex_enabled`）与动态 5h 额度护栏 / 耗尽处置**：
   - 若本对话或继承的全局配置为 `codex_enabled=false`（不使用 Codex），**严禁调用任何 Codex 执行工具**，全部工作由反重力本地完成（后端 5 个执行工具硬拦截返回 `CODEX_DISABLED`）。
   - **动态 5h 额度护栏与无可用账号处置（`quota_exhausted_behavior`）**：
     - 当 5h 剩余降至 **≤ 5%**（或配置的 `quota_guard_5h_min_remaining_percent`）、`quota_guard.paused == true` 或工具返回 `CODEX_QUOTA_PAUSED` / `CODEX_QUOTA_HANDBACK` / `CODEX_QUOTA_EXCEEDED`（读取结构化 `quota_disposition`）时：
       - **正在执行的任务保持完成**。
       - 若多账号轮换已同步切至健康备用号（`rotation_state == "rotated"`，`action_required == "retry_on_rotated_account"`）：直接在新备用账号上重试被中断的调用。
       - 若存在健康备用号等待在途任务清空（`rotation_state` 为 `waiting_drain` / `ready_to_rotate`，`action_required == "wait_rotation"`）：**禁止反重力重复接管仍在 Codex 队列中的任务**，等待在途任务结束后自动切至备用号继续。
       - 仅当**无任何可用 Codex 备用号**（`rotation_state == "none"`）时，按本对话生效的 `quota_disposition.policy`（`quota_exhausted_behavior`）执行：
         - **`auto_handback`（默认 · 不阻塞）**：排队任务被撤回（`handback_to_antigravity=true`），直接将剩余工作退回反重力本地执行（遵循下方「分阶段退回降级规则」），在 `resets_at` 到期前不再调用 Codex。
         - **`ask_user`（弹窗询问）**：排队任务暂停等待选择（`handback_to_antigravity=false`），调用 `ask_question` 向用户展示当前阶段、重置时间 `resets_at` 与预计等待时长。提供选项 ① 退回反重力本地继续（始终可用；等待 > 2 小时 / 重置时间未知 / 周额度耗尽时标记 `(Recommended)`）；**仅当 `quota_disposition.resume_wait_sec` 为有效正整数（≥ 30）且 `available_choices` 包含 `"wait_for_reset"` 时**，提供选项 ② 等待额度恢复后自动继续任务（5h 重置 ≤ 2 小时时标记 `(Recommended)`）。若重置时间未知（`resume_wait_sec` 为 `null`），**禁止调用 `schedule`**，仅提供退回本地或手动暂停。当用户选择有效等待选项时，调用 `schedule(DurationSeconds=resume_wait_sec, Prompt=<包含剩余范围、文件路径、验收命令的自包含续跑指令>)` 并直接结束本轮（等待期间 0 Token，到期由 Reactive Wakeup 自动唤醒续跑，无需用户手动回复“继续”；前提：桌面端持续运行未重启）。
     - **分阶段退回降级规则（消除重复工作）**：
       - `plan`（方案阶段）：**跳过双方案对撞**（禁止“反重力自己和自己对撞”），直接输出单一完整方案 + 显式自查/风险/备选否决表交用户确认。
       - `execute`（执行阶段）：**先检查 `git status` 与 `git diff`** 核对 Codex 已落盘的部分改动，再仅补完剩余未完成范围，避免重复修改或覆盖。
       - `review`（审查阶段）：**禁止在同上下文里自己审自己**，必须委派隔离只读子代理（`invoke_subagent(TypeName="research", ...)`）审计全部 Diff 后再本地交付。
   - **AGY 低额度提前卸流（Early Offload）**：
     - Codex 作为 MCP Server 依赖反重力主对话发起调用；一旦 AGY Gemini 100% 耗尽且无备用 Google 账号，主对话将无法再调 Codex。
     - 当 `codex_app_agy_overview` 返回 `offloadAdvice.status == "low_no_standby"`（Gemini ≤ 15% 且无可用 AGY 备用号）且 Codex 额度充裕时，应提前提示或切至 `codex_first` + `codex_start_task` 将重活外包给 Codex 省流（若 `secondaryPoolUsable == true`，也可提示切换同账号下的 `Claude / GPT` 额度池继续）。
3. **第 2 级 · 开启 Codex 前提下的 Low 模型短路**：在 `codex_enabled=true` 前提下，当 Antigravity 当前使用 **Low 模型 / 低思考档位** 时，**自动短路不调用 Codex**，由反重力直接快速完成；仅当用户在本轮消息中**显式指名要求**调用 Codex 时才破例执行。
4. **第 3 级 · 任务分级判轨（方案 A 两轨边界 · 服务端策略 `v1`）**：
   - **Track S · 简单 / 小任务（以下 5 项必须全部满足 — AND 准入）**：
     1. **单目标**：仅 1 个可独立验收的交付目标（单点修复 + 其回归测试算 1 个目标）；
     2. **小规模**：单仓库、明确列出 **≤ 2 个具体文件**（含测试），实际新增 + 删除总行数 **≤ 80 行**；
     3. **路径唯一清晰**：目标位置、根因与改法明确，无需架构权衡或多路线对比；
     4. **零架构 / 契约变更**：纯模块内部局部实现；不新增模块/大重构、不改公共 API / MCP Schema / 持久化 Schema / 数据库迁移、不删除或重命名文件；
     5. **低风险局部可逆**：不触及高风险区（鉴权/权限/安全边界、计费/额度/重置卡、不可逆数据操作、依赖/构建/部署配置）。
     - **默认执行（`balanced` 与 `codex_first` 统一）**：**跳过双方案对撞、跳过 `codex_list_models` 预检与例行 `codex_review`**，由反重力直接本地修改并局部自测交付，消除转译往返损耗并节省 Codex 5h 额度。
     - **中途越界升轨**：执行中一旦发现牵连超过 Track S 红线或自测异常失败，立即暂停扩大修改，升轨进入 **Track C**。
     - **用户显式点名直通 Codex**：若用户明确要求由 Codex 直接修改某个简单小任务，调用 `codex_run_task(session_key=..., execution_track="direct", allowed_paths=[...])`（服务端事前硬校验 ≤ 2 个具体文件且禁止通配符/目录，事后全量 `git_audit` 核验 ≤ 80 行且无删改/越界；若返回 `track_audit.exceeded == true`，必须补跑独立 `codex_review` 再本地交付）。
   - **Track C · 大 / 多 / 复杂任务（命中任意 1 条即升轨 — OR 兜底）**：
     - 多任务（≥ 2 个独立子目标）、预计/实际 **≥ 3 个文件** 或变更 **> 80 行**、跨模块/前后端联动、根因未明或范围含糊、存在 ≥ 2 种可行技术方案需权衡、任何公共契约/Schema/架构变更、任何高风险敏感区改动（哪怕 1 行），或用户明确要求「先出方案 / 对撞 / 规划」。
5. **第 4 级 · Track C 强制前置预检**：
   - 进入任何 Track C 任务前，**必须先调用一次** `codex_list_models(session_key=...)` 加载最新生效 `user_prefs` 与服务端权威 `routing_policy`（若已关闭不会拉起 `codex.exe`）。

---

## 2. Track C 两层正交编排与 3 阶段强度矩阵（Schema v3）

1. **任务调度策略（`delegation_strategy` · 全局默认 + 对话独立覆盖）**：
   - **`balanced`（效率优先）**：
     - **阶段 1 · 盲测双方案共创与对撞（`plan` · 服务端硬护栏）**：反重力查代码/查数据/查线上并独立出方案 A；同时并行调用 **`codex_ask(blind_plan=True, session_key=..., cwd=..., user_request=<用户原始需求原文>, context_paths=[...], constraints=[...])`** 让 Codex 独立出方案 B。**严禁**向 `blind_plan=True` 传入 `prompt`、`thread_id`、方案 A 草稿或引导性措辞（如 `Plan A` / `我建议采用` / `do you agree`），服务端硬护栏会直接拦截（`BLIND_PLAN_VIOLATION` / `BLIND_PLAN_ANCHORING_REJECTED`）并强制开全新只读隔离线程与中性第一性原理提示词。仅在双方独立方案均产出后，反重力再逐条对比合成一份（标清采纳了谁的、没采纳的为什么）交用户拍板。
     - **阶段 2 · 定接口与分工执行（`execute`）**：用户拍板后，反重力定接口与验收标准——**前端/交互/文案由反重力写，后端/核心逻辑/算法/单测派活给 Codex**（传 `execution_track="dual_plan"` 并用互斥 `allowed_paths`/`forbidden_paths` 安全并行）。
     - **阶段 3 · 验收与隔离审查（`review`）**：反重力读全部改动、跑测试验收，随后**必须**调用 `codex_review` 做独立隔离终审（最多 2 轮），通过则本地交付。
   - **`codex_first`（Codex 优先）**：
     - **阶段 1 · 盲测双方案共创与对撞（`plan` · 服务端硬护栏）**：反重力独立出方案 A，并行调用 `codex_ask(blind_plan=True, ...)` 产出独立方案 B → 逐条对比合成一份交用户拍板。
     - **阶段 2 · 全量执行交 Codex（`execute`）**：拍板后反重力**严禁直接修改业务代码**，将全部开发/重构/测试执行派给 Codex（传 `execution_track="dual_plan"`；预计 <2.5 分钟优先用 `codex_run_task`，长任务用 `codex_start_task`）。
     - **阶段 3 · 反重力严格验收与隔离终审（`review`）**：Codex 完成后，反重力读全部改动、跑测试验收；不通过则明确列问题让 Codex 同线程返工；测试通过且存在代码写入时**必须**调用独立只读 `codex_review`（最多 2 轮），通过则本地交付。
2. **模型与推理配置（`mode` · 保持 Schema v3 精简 3 阶段）**：
   - **`auto`（分级编排）**：常规调用省略 `reasoning_effort`，由服务端按 3 个工作阶段自动应用：`plan`（`codex_ask`）、`execute`（`codex_run_task`/`start_task`）、`review`（`codex_review`）。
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
- 方案：`已完成方案对撞（codex_ask，gpt-6.2-sol / high，thread：<id>）`
- 编码：`已委派 Codex（gpt-6.2-sol / low，thread：<id>，track：dual_plan，scope：codex_mcp/）完成后端实现...`
- 越界：`直通审计触发升轨（track_audit：escalated，原因：EXCEEDED_MAX_LINES），已补充独立终审...`
- 终审：`已完成独立终审（codex_review，第 1/2 轮，gpt-6.2-sol / medium，结论：PASS，挡上线 0 / 建议 2）`
- 若返回包含 `quota_warning`，主动提示用户当前 5h 额度剩余百分比。
