# Codex 账号管理、重置卡中心与跨账号高质量任务接续 Day-1 架构设计规格

> 日期：2026-12-28  
> 范围：`agy-codex-hub` 后端与 MCP Apps 前端（Sidebar + Dashboard）  
> 回滚基线快照（零工作区污染）：`17c049896efa3076f861b1481c6b3d09ee078ab3`（由 `git stash create` 生成）

---

## 1. 目标与核心原则

1. **账号、线程、任务解耦**：
   - **账号（Account）**是执行资源（独立 `CODEX_HOME` 与 `AccountRuntime`）。
   - **线程（Thread）**是单账号协议上下文（官方 Codex `thread_id` 或 Pi `pi_*` 会话，不伪造/跨账号克隆协议签名）。
   - **逻辑任务（Logical Task）**是持续完成的主体，通过执行边界增量实证账本与 SQLite 统一恢复状态机跨账号接力。
2. **Codex 账号管理与智能切号对齐 AGY**：
   - 与 `ui/src/agy-accounts.ts` 保持一致的布局、状态胶囊、切号顺位、5H 缓冲（`0%` 表示用尽再切）、优先切向更早周重置、单账号「自动切号 / 仅手动」开关、手动切号优先与冷却保护，以及 **「额度耗尽切号后自动续跑任务」**（`account_auto_resume_after_switch`）。
   - 适配 Codex 特有能力：利用 `AccountRuntimeRegistry` 实现**无阻塞切换全局默认账号**（不因旧账号在途轮次阻塞池子切换）；保留 Sidebar 紧凑「本对话生效账号」选择条（明确标注固定会话不参与自动切号与跨号接续）。
3. **重置卡中心「账号独立资产 + 统一重置信息与策略」**：
   - 重置卡张数、明细列表、有效期与消费操作严格按账号独立管理（直接操作目标账号的隔离 `AccountRuntime`，绝不临时切换全局默认账号）。
   - 全球重置情报（Tibo 监控）与统一自动兑换规则面向全部账号共享，且永不因当前账号不可用或 API Key 模式而被隐藏。
   - Sidebar 与 Dashboard 复用同一套共享控制器与混合保存契约，彻底消除 470 行跨端复制。

---

## 2. 支柱一：跨账号高质量任务接续引擎

### 2.1 新增模块：`codex_mcp/task_continuity.py`

职责：增量实证账本、秘密脱敏、可回溯溢出存档、三方工作区核对、以及结构化跨账号交接 Prompt 构建。

- **`EvidenceEntry` 与 `TaskCheckpoint` 数据结构**：
  - `logical_task_id: str`（`lt_<12hex>`）
  - `attempt: int`（1-based）、`attempt_id: str`（`att_<12hex>`）
  - `job_id: str`、`session_key: str | None`、`tool: str`、`engine: str`、`account_id: str`、`thread_id: str | None`
  - `cwd: str`、`sandbox: str`、`allowed_paths: list[str]`、`forbidden_paths: list[str]`
  - `original_prompt: str`（截断上限 12000 chars，原始目标保真）
  - `files_read: list[dict]`（`path`, `summary`, `line_range`）
  - `searches_run: list[dict]`（`query`, `path`, `excerpt`, `negative_finding`）
  - `commands_run: list[dict]`（`command`, `exit_code`, `status`, `excerpt`, `side_effect_risk: bool`）
  - `files_modified: list[dict]`（`path`, `kind`）
  - `assistant_findings: list[str]`（最近可见助手分析结论，仅正文文本，不含加密 reasoning）
  - `failed_or_aborted_reason: str | None`
  - `overflow_ledger_path: str | None`（受控目录 `<state_dir>/continuity-evidence/<logical_task_id>.md`，带 TTL 自动清理，写入前经正则脱敏 Authorization / Bearer / JWT / API Key / OAuth token）
  - `baseline_status_map: dict[str, str]`（任务开始时工作区 git 状态快照）
  - `checkpoint_status_map: dict[str, str]`（中断时工作区 git 状态快照）
- **`EvidenceCollector`（事件边界实时捕获，零旧账号模型调用）**：
  - `on_tool_start(tool_call_id, tool_name, args)`：记录调用入参（文件读取路径/行段、搜索关键词、执行命令、写入路径）并标记潜在非幂等写命令（`side_effect_risk`）。
  - `on_tool_end(tool_call_id, tool_name, args, result_text, is_error, duration_ms)`：按 `tool_call_id` 关联结果，提取脱敏后的关键摘录、退出码与负向发现（空匹配 / 测试失败摘要），超长结果写入溢出账本并保留索引。
  - `on_assistant_text(text)`：记录最新可见分析结论（裁剪冗余，保留核心发现与已完成进度）。
  - `extract_from_pi_jsonl(jsonl_path)` / `extract_from_codex_rollout(rollout_path)`：只读兜底解析器，用于在崩溃恢复或补采时从本地会话 `.jsonl` 补齐未落内存的工具调用与助手文本（自动忽略 `thinking` / `encrypted_content` / `signature`）。
- **`reconcile_workspace(cwd, baseline_map, checkpoint_map, allowed_paths)`**：
  - 对比启动基线、检查点快照、当前磁盘状态，产出：
    - `task_changes`（本任务增量变更）
    - `external_conflicts`（被外部/用户在检查点后改动且与本任务修改路径重叠的文件）
    - `uncertain_commands`（中断时正在运行且未返回结果的写/外部命令）
  - 绝不执行 `git reset`、`git stash` 或自动提交。
- **`build_continuation_prompt(checkpoint, reconciliation, *, from_account, to_account, max_chars=12000)`**：
  - 生成严格控预算的结构化交接指令块：原始目标与约束 → 已完成修改（仅本任务增量）→ 已读取关键文件与实证发现/已排除假设 → 已执行测试与报错 → 溢出完整账本路径（按需读取）→ 未完成步骤与续跑要求（先核对最新文件，勿重复已完成修改，最终执行原验收验证）。

### 2.2 Pi 提前登记与事件透传：`codex_mcp/pi_runner.py`

- `run_pi_turn()` 新增可选回调参数 `evidence_cb: Callable[[dict[str, Any]], None] | None = None` 及 `on_thread_ready: Callable[[str, Path], None] | None = None`。
- **提前登记线程**：新线程确定 `tid` 与 `session_file` 后、启动子进程前立即调用 `thread_store.upsert(tid, {..., "status": "running"})` 并触发 `on_thread_ready(tid, session_file)`，彻底消除中途撞额度导致的孤儿 `.jsonl` 文件。
- **事件边界捕获**：在 `tool_execution_start`、`tool_execution_end`（从 `rec.get("result")` / `content` 提取实际文本输出）、`message_end` 同步通知 `evidence_cb`。
- 异常退出前在 `finally` / 异常分支确保将当前 `tid`、`partial_output` 附加到抛出的异常属性（`exc.pi_thread_id`、`exc.partial_output`），供 `client.py` 立即落盘检查点。

### 2.3 统一 SQLite 恢复状态机：`codex_mcp/quota_decisions.py`

在现有 `codex-mcp-quota-decisions.db` 中增量建表（向前兼容）：
- **`continuity_tasks`**（`logical_task_id` PK, `job_id`, `session_key`, `tool`, `engine`, `binding_mode`, `state`, `revision`, `owner_token`, `attempt_count`, `max_attempts`, `tried_accounts_json`, `current_account_id`, `last_error`, `checkpoint_json`, `resume_spec_json`, `created_at`, `updated_at`, `completed_at`）
- **`continuity_attempts`**（`attempt_id` PK, `logical_task_id`, `attempt_no`, `account_id`, `engine`, `thread_id`, `status`, `started_at`, `ended_at`, `error`, `summary_json`）
- 原子操作方法：
  - `create_or_update_task(...)`
  - `save_checkpoint(logical_task_id, checkpoint_dict, *, state=...)`
  - `claim_next_attempt(logical_task_id, *, expected_revision, owner_token, next_account_id)`（条件更新 + 唯一序列号 + 所有权栅栏，防止 inline 与 watcher 双发）
  - `mark_attempt_completed` / `mark_attempt_failed` / `mark_task_cancelled` / `mark_task_needs_confirmation`
  - `list_active_tasks(session_key=None)` / `get_task(logical_task_id)`
- 原有 `quota_decisions` 表保持完全兼容；且当全局切号/重置卡消费成功时主动 `self._recovery_wake.set()` 唤醒监听器。

### 2.4 无阻塞切号与同 Job 原子热接力：`codex_mcp/client.py`、`jobs.py`、`prefs.py`

1. **新增偏好配置（`prefs.py`）**：
   - `account_auto_resume_after_switch: bool = True`（全局账号池配置，纳入 `ACCOUNT_PREF_FIELDS` 与 `PREFS_UPDATE_SCHEMA`，对齐 AGY 的 `autoResumeAfterSwitch`）。
   - `reset_credit_policy.allow_background_auto_use: bool = False`（独立可选后台授权开关，默认关闭，绝不擅自扩大既有 `allow_model_auto_use` 权限）。
2. **无阻塞切换默认全局账号（`account_pool.py` + `client.py`）**：
   - `account_pool.py` 维护单调递增 `routing_revision`（每次 `set_active_account` 自增并持久化）。
   - `switch_account`、`rotate_next_account`、`_try_rotate_to_next_healthy_account` 不再因 `prev_rt.in_flight_turns > 0` 拒绝切换默认路由：
     - 切换立即将新账号设为全局默认，新任务与接续任务立刻路由到新账号；
     - 旧账号若仍有在途轮次（`prev_in_flight > 0`）或固定会话引用，其 `AccountRuntime` 保持运行直到在途轮次自然结束，结束后自动清理空闲进程；
     - `remove_account` 和同账号重置仍严格校验 `running_turns == 0`。
3. **同 Job 原子热接力闭环（`client.py`）**：
   - 在 `run_task` / `ask`（及 `start_task` 后台 worker）中，包裹跨账号接力循环：
     - 仅当 `binding_mode != "pinned"`、`account_policy == "codex_pool"`、`prefs.get("account_auto_resume_after_switch", True)` 为真、且未取消时启用；
     - 遇到 `_looks_like_quota_exhausted_error` 或启动前 `QuotaBlockedError(action_required="retry_on_rotated_account")` 时：
       1. 立即采集并持久化 `TaskCheckpoint`（含 `EvidenceCollector` + `compute_git_delta` + 溢出账本）；
       2. 标记旧账号配额耗尽，按 `account_pool` 规则排除 `tried_accounts` 选择健康备用号；
       3. 若存在健康备用号且 `attempt < max_attempts`（默认 `max_attempts = 3`，即最多自动跨号接力 2 次）：
          - 执行三方工作区核对；若有外部文件重叠冲突或高风险未确认写命令，停在 `needs_confirmation` 并返回带检查点的可操作提示；
          - 否则通过 SQLite `claim_next_attempt` 原子认领 Attempt N+1，更新同一个调用方可见 `job_id` 与 telemetry 的 `continuity` 字段（`logical_task_id`, `attempt`, `from_account_id`, `to_account_id`, `handoff_summary`, `status="resuming"`），构建结构化交接 Prompt，在新账号的隔离 `AccountRuntime` 上新开干净线程继续执行！
       4. 若无健康备用号：落盘 `waiting_reset` / `pending` 决策，附带已保存的 `logical_task_id` 与检查点摘要；一旦后续用户手动切号、等待重置恢复或兑换重置卡成功，监听器或手动续跑均直接复用该检查点续跑。
   - **手动切号后带旧 `thread_id` 继续调用**：
     - 当会话处于 `follow_global` 且显式传入的 `thread_id` 属于旧账号时：若 `account_auto_resume_after_switch` 开启，不再直接冷冰冰报错中断，而是只读提取旧线程本地 `.jsonl`/rollout 的实证摘要自动构建跨账号交接包在新账号起新线程接续，并在返回结构里显式标注 `continuity: { continued_from_thread_id, from_account_id, to_account_id, mode: "cross_account_handoff" }`（固定会话仍严格保持 `THREAD_ACCOUNT_MISMATCH` 隔离边界）。

---

## 3. 支柱三：多账号重置卡后端与统一情报边界

### 3.1 统一配额与卡片解析单一真源
- 在 `codex_mcp/client_reset_credits.py` 新增 `parse_rate_limit_reset_credits(raw: dict[str, Any]) -> dict[str, Any]`，统一解析 `availableCount`、`credits[]`（`id`, `status`, `reset_type`, `granted_at`, `expires_at`, `title`, `description`）与 `reset_eligible_hint`。
- `client.py` 的 `_fetch_rate_limits_live` 与 `warmup.py` 的 `_format_oneshot_rate_limits` 全部复用该函数，消除双实现。
- `account_pool.py` 的 `record_account_quota()` 与 `build_status()` 扩展持久化并输出每账号：
  - `reset_credits_available: int | None`
  - `reset_credits: list[dict]`
  - `reset_eligible_hint: bool | None`
  - `credits_checked_at: int | None`
  - `credits_status: "fresh" | "cached" | "unknown" | "unavailable"`

### 3.2 按账号独立消费与策略评估
- `consume_reset_credit(..., account_id: str | None = None, credit_id=None, idempotency_key=None, expected_account_id=None, session_key=None)`：
  - 若显式传入 `account_id`，直接通过 `resolve_account_by_id` 获取目标账号与隔离 `AccountRuntime`，在目标 Runtime 上调用 `account/rateLimitResetCredit/consume`，**绝不修改全局默认账号**；
  - 消费前校验目标账号存在、启用、已登录且 `expected_account_id`（若提供）与身份指纹一致；
  - 消费后仅刷新目标账号的实时额度并回写 `account_pool` 与 `tibo_monitor`（标记 `was_manual_reset_credit=True`），同时唤醒恢复监听器（若该账号有等待任务）；
  - 记录全局可查的消费审计日志（`reset_credit_history`，保留最近 30 条，记录 `account_id`, `account_label`, `credit_id`, `outcome`, `trigger`, `at`）。
- `use_reset_credit(..., account_id: str | None = None, ...)` 同样支持显式 `account_id`。
- `server/schemas.py` & `server/dispatch.py`：
  - `codex-app-consume-reset-credit` 与 `codex-use-reset-credit` 增量支持可选 `account_id`；
  - `codex-app-accounts` 返回的 `accounts[]` 自动包含完整 `reset_credits[]`、`credits_status`、`credits_checked_at` 以及顶层 `reset_credit_history` 和 `auto_resume_after_switch`。

---

## 4. 前端全面重构（对齐 AGY + 统一重置卡中心）

### 4.1 共享模块拆分
- **`ui/src/codex-accounts.ts`**：Codex 账号管理与智能切号共享组件/辅助模块，与 `ui/src/agy-accounts.ts` 共享同一视觉语言与设计 Token：
  - 智能切号折叠卡：状态胶囊 + 5H 缓冲胶囊 + `切后自动续跑` 胶囊 + `详情 ▾` + 主开关；详情内提供 `优先切向更早周重置`、`5H 缓冲阈值`（0%=用尽再切）、`额度耗尽切号后自动续跑任务` 开关（均即时落盘）及下一候选/降级/冷却/最近事件详情；
  - 每日预热折叠卡（沿用现有完善实现）；
  - 账号卡片：明确标注 **「全局默认」** 徽章、顺位胶囊、`✓ 自动切号 / 仅手动` 切换胶囊、运行中计数、重置卡数、5H/7D 进度条、`删除 / 刷新 / 切换(或强切)` 操作（允许在旧号运行中无阻塞切换全局默认）；
  - Sidebar 专用紧凑「本对话生效账号」条（仅多账号或已固定时显示）：清晰标注「本对话生效账号」及固定状态提示（含固定账号不可用时的一键恢复按钮）。
- **`ui/src/reset-credit-center.ts`**：重置卡中心共享渲染器与交互编排（Sidebar 与 Dashboard 唯一真源，取代 470 行重复代码）：
  - **区段 1 · 全球额度重置情报（Tibo 监控 · 面向所有账号）**：永远独立展示，不受任何单账号不可用或 API Key 模式遮蔽；开关即时生效；
  - **区段 2 · 全账号重置卡资产总览（按账号独立管理）**：顶部汇总（总账号 / 总可用卡 / 即将过期）；按账号列出 5H/7D 状态、可用张数/状态（区分「未获取」与「0 张」）、卡片列表与过期时间、不切全局直接单号刷新与二次确认兑换；
  - **区段 3 · 统一自动使用策略（面向所有账号）**：总开关即时生效，保留最低卡数与多场景规则编辑采用统一混合保存契约；
  - **区段 4 · 最近消费记录**（可折叠/精简展示）。
- **导航与清理**：
  - **Sidebar**：`Codex 账号` 抽屉双子 Tab：`账号与切号` | `重置卡中心`；主任务面板与活动调用卡展示实时任务接续进度（`Account A → Account B`、步骤进度、交接摘要展开、取消接续）。
  - **Dashboard**：`账号管理` Tab 三子标签：`AGY 账号` | `Codex 账号` | `重置卡中心`；删除 `tab-orchestration` 右栏重复的重置卡/Tibo 代码块，仅保留 1 枚轻量化只读跳转胶囊（`重置卡中心 →`）。

---

## 5. 验收与验证矩阵

1. **后端单元测试 & 对抗测试**：
   - 新增 `tests/test_task_continuity.py`（检查点/实证账本脱敏/溢出存档/三方工作区冲突检测/同 Job 热接力/崩溃恢复/防双发/固定会话隔离/手切后跨号续跑）；
   - 扩展 `tests/test_account_pool_switching.py`、`tests/test_per_session_codex_accounts.py`、`tests/test_prefs_and_reset_credit.py`、`tests/test_jobs_and_handoff.py`（无阻塞切号、`routing_revision`、按账号独立重置卡解析与直连消费、幂等与历史记录）。
2. **前端构建与静态门禁**：`cd ui && npm run typecheck && npm run build`（含 CSP Gate）。
3. **`/mcp-dev` 实机浏览器 E2E 与视觉验收**：使用 `D:\tmp\mcp_dev_e2e` 隔离环境变量，覆盖 `aux_pane`（420×820）与 `global`（1280×860）亮/暗主题、零 Console/CSP 报错、零横向溢出、真实后端 RPC 校验与截图目检。
4. **Stage 3 双路终审**：`codex-review(review_mode="code_diff")` + 完整 Diff 基线自审。
