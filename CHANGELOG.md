# Changelog

All notable changes to `agy-codex-hub` will be documented in this file.

> Forked from [poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp) (MIT License).

## [2.12.0] - 2027-01-02

### 本地 HTTP/SSE 账号池路由器、接力预热、重置时间线可视化与全端触控浮层重构
- **内置本地账号池 HTTP/SSE 路由器，任务中途透明无感切号 (`codex_mcp/local_router.py`, `codex_mcp/client.py`, `codex_mcp/pi_runner.py`, `codex_mcp/account_pool.py`, `tests/test_local_router.py`)**：
  - 新增纯 Python 本地路由器（`http://127.0.0.1:<port>/r/<route_token>/...`），将 Pi Agent 与官方 Codex CLI 进程与单个 ChatGPT/OpenAI 账号解耦，取代原 `task_continuity.py` 跨号重放链路。
  - 支持真实 OAuth / API Key 凭据注入、受限权限原子刷新过期 OAuth Token、会话黏性亲和保缓存、到达硬红线前主动切号、SSE 提交前缓冲（跳过心跳与非内容生命周期前导）以在 429 / 用量限制 / 401 / 5xx / 529 时透明无损切号，并在跨号重放时自动清洗账号绑定字段；锁定单号会话仍保持严格不跨号隔离。
- **每日预热模块化重构与顺位 #1 备用账号接力预热 (`codex_mcp/warmup.py`, `codex_mcp/warmup_common.py`, `codex_mcp/warmup_probe.py`, `codex_mcp/warmup_relay.py`, `codex_mcp/agy/warmup.py`, `ui/src/warmup-ui.ts`, `tests/test_warmup.py`)**：
  - 新增 **接力预热（Standby Relay Warmup）**：当当前活跃 Codex 账号 5h 剩余额度降至可配置阈值（如 30% / 50% / 70%）时，每个活跃 5h 窗口最多自动提前预热 1 次顺位 #1 备用账号，确保切号前备用窗口已提前激活计时。
  - 统一 AGY 与 Codex 双侧定时预热原语（`warmup_common.py`），精准区分运行中 5h 窗口与休眠未计时窗口，支持顺延至重置后自动补跑、优先切入已预热账号及统一预热面板 UI（`ui/src/warmup-ui.ts`）。
- **Tibo 重置监控全面修复与最近重置时间线可视化 (`codex_mcp/tibo_monitor.py`, `ui/src/shared.ts`, `ui/src/reset-credit-center.ts`, `ui/src/sidebar.ts`, `tests/test_prefs_and_reset_credit.py`)**：
  - 扩展官方公告解析（识别 `"Enjoy a full usage reset..."`、`"Tomorrow = Reset"` 等表达并屏蔽将来时与非额度语境），引入 `PARSER_REVISION = 2` 离线无损缓存迁移与规范化 `official_reset_history`（上限 20 条 / 30 天，支持 X 优先去重与晚到取消覆写）。
  - 新增跨账号静默重置波次聚类：记录 `prev_observed_at`，将多账号非周期回满归并为同一波次并始终锁定**最早发现时间**（修复闲置账号晚轮询导致重置时间漂移的根因），实现到序无关的官方覆盖抑制与波次级忽略。
  - 输出统一 `recent_resets` 序列，在重置卡中心与洞察卡片中新增**比例横轴重置时间线**（区分官方公告 / 估算截止 / 静默重置 / 预计计划 / 当前时刻节点与间隔胶囊）及详细历史列表，并引入 `createTiboSyncCoordinator` 收敛状态刷新与忽略并发。
- **桌面端 × 手机/平板跨端提示与浮层 Day-1 架构重构 (`ui/src/popover-ui.ts`, `ui/src/shared.ts`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`, `ui/src/orchestration-ui.ts`, `ui/src/agents-ui.ts`, `ui/src/card.ts`, `ui/src/i18n.ts`, `tests/test_ui_context_sync.py`)**：
  - 抽离单一真源模块 `ui/src/popover-ui.ts`，收拢共享 `renderHelpTip()` 原语、`POPOVER_UI_CSS`、`bindOverlayDismissal()` 公共互斥/外点/Esc 底座，以及 `createFloatingTooltipController`、`createStepTipController`、`createChartTooltipController` 三大控制器，消除跨文件 860+ 行分散实现与重复 `helpTip` 定义。
  - 全面补齐手机/平板触控支持：所有 `?` 按钮与重置时间线节点升级为语义化 `<button>` 并带不可见触控热区扩展，支持单击弹出固定、再点/点空白/滚动/Esc 关闭、内部滚动、SVG 子元素防闪烁、脱离锚点自动回收及热重载安全注销；侧边栏可复制详情浮层与仪表盘 7 日柱状图全面支持触控切换与键盘操作；关键 `:hover` 样式收进 `@media (hover: hover)` 消除移动端粘滞高亮。
- **AGY 显式配额报错误恢复修复 (`codex_mcp/agy/auto_switch.py`, `tests/test_agy_accounts_and_auto_switch.py`)**：
  - 修复在显式配额错误且残余额度非零时误触发 `quota_block_recovered` 的边界问题。

<details>
<summary>English Release Notes</summary>

### Built-In Local HTTP/SSE Account Router, Standby Relay Warmup, Reset Timeline Visualization & Cross-Platform Touch Popover Refactor
- **Built-In Local Account-Pool HTTP/SSE Router (`codex_mcp/local_router.py`, `codex_mcp/client.py`, `codex_mcp/pi_runner.py`, `codex_mcp/account_pool.py`, `tests/test_local_router.py`)**:
  - Added a pure-Python local HTTP/SSE router (`http://127.0.0.1:<port>/r/<route_token>/...`) that decouples Pi Agent and official Codex CLI processes from individual ChatGPT/OpenAI accounts, replacing legacy `task_continuity.py` replay plumbing.
  - Injects real OAuth / API-key credentials, refreshes expiring OAuth tokens atomically with restrictive permissions, preserves prompt cache via sticky account affinity, switches preemptively before hard quota walls, buffers pre-commit SSE preambles to fail over transparently on 429 / usage-limit / 401 / 5xx / 529 errors, and sanitizes account-scoped payload fields on cross-account replay while preserving strict pinned-account isolation.
- **Modular Daily Warmup & Rank-1 Standby Pre-Warmup Relay (`codex_mcp/warmup.py`, `codex_mcp/warmup_common.py`, `codex_mcp/warmup_probe.py`, `codex_mcp/warmup_relay.py`, `codex_mcp/agy/warmup.py`, `ui/src/warmup-ui.ts`, `tests/test_warmup.py`)**:
  - Added **Standby Relay Warmup**: pre-warms the Rank-1 eligible standby Codex account at most once per active 5h window when the active account drops to a configurable threshold (e.g., 30% / 50% / 70%) so the standby 5h window is already ticking before failover.
  - Unified AGY and Codex warmup scheduling primitives (`warmup_common.py`), active-vs-dormant 5h window detection, post-reset deferral, prefer-warmed-account switching, and the shared warmup panel UI (`ui/src/warmup-ui.ts`).
- **Tibo Reset Monitor Fixes & Recent Reset Timeline Visualization (`codex_mcp/tibo_monitor.py`, `ui/src/shared.ts`, `ui/src/reset-credit-center.ts`, `ui/src/sidebar.ts`, `tests/test_prefs_and_reset_credit.py`)**:
  - Expanded official post parsing (`"Enjoy a full usage reset..."`, `"Tomorrow = Reset"`, with future-tense and non-quota exclusions), added offline `PARSER_REVISION = 2` cache migration, and maintained canonical `official_reset_history` (max 20 / 30 days) with X-over-mirror deduplication and late-cancellation supersession.
  - Added cross-account silent-reset wave clustering using `prev_observed_at` that locks wave `detected_at` to the **earliest** detection (fixing timestamp drift caused by delayed idle-account polling), arrival-order-independent official coverage suppression, and wave-level dismissal.
  - Exposed unified `recent_resets` and rendered a proportional horizontal reset timeline strip (Official / Estimated / Silent / Planned / Now nodes with interval badges) plus detailed history list and `createTiboSyncCoordinator` for converging concurrent status/dismiss requests.
- **Cross-Platform Desktop + Mobile/Tablet Popover & Tooltip Day-1 Refactor (`ui/src/popover-ui.ts`, `ui/src/shared.ts`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`, `ui/src/orchestration-ui.ts`, `ui/src/agents-ui.ts`, `ui/src/card.ts`, `ui/src/i18n.ts`, `tests/test_ui_context_sync.py`)**:
  - Extracted a single-source leaf module `ui/src/popover-ui.ts` unifying `renderHelpTip()`, `POPOVER_UI_CSS`, `bindOverlayDismissal()` (outside-tap, first-Escape consumption, `fg-overlay-open` mutual exclusion), and testable `createFloatingTooltipController`, `createStepTipController`, and `createChartTooltipController`—removing 860+ lines of fragmented inline code and duplicate `helpTip` definitions.
  - Upgraded all `?` help icons and timeline nodes to semantic `<button>` elements with expanded touch hit targets, single-tap pin/toggle on phone & tablet, desktop hover + click-to-pin, SVG-safe delegation, detached-anchor cleanup, hot-reload disposal, touch-friendly copyable step popovers and 7-day chart tooltips, and `@media (hover: hover)` guards against sticky mobile hover states.
- **AGY Explicit Quota Block Recovery Fix (`codex_mcp/agy/auto_switch.py`, `tests/test_agy_accounts_and_auto_switch.py`)**:
  - Prevented false `quota_block_recovered` transitions on explicit quota errors with non-zero residual percentages.

</details>

## [2.11.1] - 2026-12-30

### 额度耗尽手动回复续跑选项、全账号池最早重置切号与双侧账号卡视觉统一
- **额度耗尽新增「暂停，手动回复继续（`manual_resume`）」决策项 (`codex_mcp/client.py`, `codex_mcp/quota_decisions.py`, `codex_mcp/server/schemas.py`, `codex_mcp/server/formatting.py`, `ui/src/quota-decisions.ts`, `ui/src/sidebar.ts`, `ui/src/i18n.ts`, `rules/AGENTS.md`, `examples/rules/codex-orchestrator.md`)**：
  - 在 Codex 与 AGY 额度耗尽决策弹窗（`ask_question`）及侧栏离线决策卡中新增 `manual_resume` 选项；选择后原子提交决策、撤销后台自动续跑并关闭关联 `continuity_task`，保留现有工作区改动、不触发定时等待也不回退本地接管，安静等待用户在切号、兑换重置卡或额度恢复后手动回复继续。
- **按全账号池最早可恢复时间计算重置点与到点自动切号续跑 (`codex_mcp/account_pool.py`, `codex_mcp/client.py`, `codex_mcp/server/formatting.py`, `ui/src/sidebar.ts`)**：
  - 新增 `AccountPoolStore.earliest_recoverable_reset()` 与 `Client._apply_pool_recovery_reset()`：在全局自动切号（`follow_global`）模式下，当所有账号均受限时优先取全池最早可恢复的自动切号顺位账号重置时间（忽略仅手动与未知/耗尽周额账号），驱动弹窗文案、推荐策略、`schedule` 定时与侧栏守卫横幅；固定绑定单号（`pinned`）或当前账号自身持久化暂停状态仍严格隔离不串号。
  - 增强 `check_waiting_decisions()`：当顺位账号先于当前默认账号重置时，自动校准并切换至已恢复的顺位账号续跑等待中的任务。
- **Codex 与 AGY 账号卡用户名展示与全标签配色统一 (`codex_mcp/account_pool.py`, `ui/src/shared.ts`, `ui/src/agy-accounts.ts`, `ui/src/reset-credit-center.ts`)**：
  - 扩展 `_read_auth_identity()` 从 Codex `auth.json` 的 `id_token` / `access_token` 提取账号真实用户名（`name`），通过共享 `formatAccountDisplayName()` 让 Codex 与 AGY 卡片主标题统一展示真实用户名、副标题保留完整邮箱。
  - 新增共享 `resolveRankPillTone()` 统一双侧「顺位」标签语义配色，并补齐「无可用备用」「已关闭」「重置卡 ×0」「已锁定会话数」及阻塞原因等无色灰底标签，同时统一 Codex 与 AGY 卡片徽章排序与额度盒顶栏结构。

<details>
<summary>English Release Notes</summary>

### Manual-Reply Quota Pause Option, Pool-Earliest Reset Recovery & Unified Account Card UI
- **New `manual_resume` Option on Quota Exhaustion (`codex_mcp/client.py`, `codex_mcp/quota_decisions.py`, `codex_mcp/server/schemas.py`, `codex_mcp/server/formatting.py`, `ui/src/quota-decisions.ts`, `ui/src/sidebar.ts`, `ui/src/i18n.ts`, `rules/AGENTS.md`, `examples/rules/codex-orchestrator.md`)**:
  - Added `manual_resume` ("Pause & Reply to Resume") across Codex/AGY exhaustion prompts (`ask_question`) and sidebar quota decision cards; commits cleanly, revokes background auto-resume and linked `continuity_task` records, preserves workspace edits, and waits for the user's manual reply without calling `schedule` or falling back locally.
- **Pool-Earliest Recoverable Reset & Standby Auto-Rotation on Recovery (`codex_mcp/account_pool.py`, `codex_mcp/client.py`, `codex_mcp/server/formatting.py`, `ui/src/sidebar.ts`)**:
  - Added `AccountPoolStore.earliest_recoverable_reset()` and `_apply_pool_recovery_reset()` so `follow_global` sessions with auto-rotation enabled compute exhaustion reset times, recommendations, timers, and sidebar banners from the earliest recoverable auto-switchable account across the pool (excluding manual-only and weekly-exhausted accounts) while preserving per-account pause state and `pinned` session isolation.
  - Enhanced `check_waiting_decisions()` to calibrate and rotate onto the newly recovered standby account when it resets earlier than the active account.
- **Unified Codex & AGY Account Display Names and Semantic Badge Styling (`codex_mcp/account_pool.py`, `ui/src/shared.ts`, `ui/src/agy-accounts.ts`, `ui/src/reset-credit-center.ts`)**:
  - Extended `_read_auth_identity()` to extract real account display names (`name`) from Codex `auth.json` JWTs and unified primary titles via `formatAccountDisplayName()`, matching AGY cards (real username on top, full email underneath).
  - Added shared `resolveRankPillTone()` and semantic color tones for previously unstyled gray badges (rank pills in cooldown, "No Candidates", "Off", reset credit counts, pinned session counts, and switch-blocked tags), aligning badge order and quota box headers across Codex and AGY panels.

</details>

## [2.11.0] - 2026-12-29

### AGY 自动切号三档续跑策略、结构化内联交接包 v2 与会话配置自动继承
- **三档切号后续跑策略 (`codex_mcp/agy/auto_switch.py`, `codex_mcp/agy/service.py`, `codex_mcp/agy/contracts/v1.json`, `codex_mcp/agy_tools.py`, `codex_mcp/agy/mobile_panel.py`, `ui/src/agy-accounts.ts`, `ui/src/i18n.ts`)**：
  - 将二元开关 `autoResumeAfterSwitch` 重构升级为三档 `autoResumeMode`：**`notify_in_place`（原对话无损提示，不新开对话）**、**`structured_handoff`（自动结构化续跑）** 与 **`off`（关闭）**；保留派生 `autoResumeAfterSwitch` 字段向后兼容，并在写操作之前对矛盾双字段执行原子 Fail-Loud 校验（`ValueError` / HTTP 400），避免部分配置写入。
  - 在 `notify_in_place` 模式下切号验证生效后记录 `lastAutoResume.status = "notified"`（零 `CreateConversation` 调用），并在中控台与移动端面板展示带 15 分钟新鲜度校验的原对话无损续跑提示横幅。
  - 中控台 5H 缓冲阈值为 `0%` 时新增醒目引导提示，建议设为 `5%–10%`（空闲提前无感预切），减少任务中途撞墙；同时修复桥接不可用与运行态监控异常场景下的保存结果 Toast 误判。
- **结构化内联交接包 v2 与安全精确模型回退 (`codex_mcp/agy/handoff.py`, `codex_mcp/agy/host_api.py`)**：
  - 新增纯 Python 模块 `codex_mcp/agy/handoff.py`：采用严格 UUID 校验、自顶向下逐级防符号链接遍历、UNC/网络共享路径拒绝、有界 512KB 尾部读取与 `redact_sensitive_text` 脱敏，将原对话的完整用户请求、有效本地附件（严格清洗 `mime_type`）、最新 `update_steps` 清单、已读写文件及多轮 `/holistic-fix`·`/plan`·`/grill-me` 流程门禁提醒打包为严格 `≤ 5120B`（UTF-8）的内联 Markdown 交接包（零额外 C 盘临时文件）。
  - 区分本轮与上一轮模型，精确继承当前轮 `PLANNER_RESPONSE.model` / 观测模型 slug（过滤内部全大写 proto 枚举，避免切模型后首包撞墙误沿用上轮旧模型）；`create_conversation_with_prompt` 仅在明确 `HTTP 400` 校验错误时安全回退档位别名，绝不对超时、5xx 或非 400 异常重试，杜绝重复建会话。
- **续跑对话自动继承会话配置 (`codex_mcp/prefs.py`, `codex_mcp/client.py`, `codex_mcp/agy_bridge.py`, `run_server.py`, `codex_mcp/agy/service.py`)**：
  - 新增原子 `clone_session_override`：在 `CreateConversation` 返回后同步将原会话的 `session_overrides`（`codex_enabled`、执行引擎、领域画像等）克隆至续跑对话；不覆盖已有目标配置、满额时安全跳过绝不删除无关会话配置，并对异常记录脱敏告警日志。

<details>
<summary>English Release Notes</summary>

### Three-Mode AGY Post-Switch Resume, Structured Inline Handoff v2 & Session Override Cloning
- **Three-Mode Post-Switch Resume Strategy (`codex_mcp/agy/auto_switch.py`, `codex_mcp/agy/service.py`, `codex_mcp/agy/contracts/v1.json`, `codex_mcp/agy_tools.py`, `codex_mcp/agy/mobile_panel.py`, `ui/src/agy-accounts.ts`, `ui/src/i18n.ts`)**:
  - Upgraded binary `autoResumeAfterSwitch` into 3-mode `autoResumeMode`: **`notify_in_place`** (no new chat; prompts in-place reply with 100% intact context), **`structured_handoff`** (unattended structured continuation chat), and **`off`**, while preserving backward-compatible `autoResumeAfterSwitch` projection and atomic pre-write fail-loud conflict validation (`ValueError` / HTTP 400).
  - Added `lastAutoResume.status = "notified"` with zero `CreateConversation` calls and 15-minute freshness-gated in-place resume banners across Desktop Dashboard and Mobile Panel.
  - Added inline guidance when `lowQuotaThresholdPct == 0` recommending `5%–10%` idle pre-switching, and fixed save-confirmation toast handling across unavailable bridges vs. runtime monitor warnings.
- **Structured Inline Handoff Packet v2 & Safe Exact-Model Fallback (`codex_mcp/agy/handoff.py`, `codex_mcp/agy/host_api.py`)**:
  - Added pure-Python `codex_mcp/agy/handoff.py` with strict UUID validation, top-down ancestor symlink rejection, UNC/network-share path rejection, bounded 512KB tail reading, MIME sanitization, and secret redaction to build a strict `<= 5120B` UTF-8 inline Markdown handoff packet (full user request, validated attachments, `update_steps` checklist, touched files, and multi-turn `/holistic-fix` / `/plan` / `/grill-me` gate reminders) with zero extra temporary files.
  - Separated current-turn vs. previous-turn model resolution (filtering ALL_CAPS proto enums) and restricted `create_conversation_with_prompt` fallback retry strictly to explicit `HTTP 400` responses so timeouts and 5xx errors never double-create conversations.
- **Atomic Session Override Inheritance (`codex_mcp/prefs.py`, `codex_mcp/client.py`, `codex_mcp/agy_bridge.py`, `run_server.py`, `codex_mcp/agy/service.py`)**:
  - Added `clone_session_override` wired synchronously after `CreateConversation` succeeds so resumed conversations inherit `session_overrides` before Turn 1's `PreInvocation` hook fires—never overwriting existing target overrides and safely skipping at capacity without evicting unrelated user sessions.

</details>

## [2.10.0] - 2026-12-29

### 跨账号任务无缝接续、Codex/Pi 自定义 API 接入、官方品牌智能体图标与编排体验全面升级
- **跨账号高质量任务接续引擎与重置卡中心 (`codex_mcp/task_continuity.py`, `codex_mcp/quota_decisions.py`, `codex_mcp/account_pool.py`, `codex_mcp/account_runtime.py`, `ui/src/reset-credit-center.ts`)**：
  - 新增增量实证账本与 SQLite 统一恢复状态机（`continuity_tasks` / `continuity_attempts`），在单账号撞 5h/周额度时零额外模型开销捕获工具调用、文件改动、三方工作区核对与脱敏溢出账本，支持无阻塞切号与同 Job 原子热接力续跑（`account_auto_resume_after_switch`）。
  - 对齐 AGY 账号管理体验：支持无感热重载默认模式、余量优先排序、按账号独立重置卡资产管理与共享 Tibo 重置情报/统一自动兑换策略中心。
- **Codex & Pi 自定义 API Provider 发现与模型选择 (`codex_mcp/engines/providers.py`, `codex_mcp/engines/registry.py`, `codex_mcp/pi_runner.py`, `ui/src/agents-ui.ts`, `ui/src/orchestration-ui.ts`)**：
  - 自动发现 `~/.codex/config.toml` 与 `~/.pi/agent/models.json`（兼容 cc-switch 等工具）配置的自定义 Provider 与模型，支持在智能体中心自动识别/手动增删、三阶段模型下拉分组选择，并在使用自定义 API 时自动跳过账号池额度护栏。
- **科研论文写作画像升级、混合 AGY 推荐与无画像通用模式 (`codex_mcp/profiles.py`, `codex_mcp/routing.py`, `hooks.json`, `rules/AGENTS.md`, `ui/src/orchestration-ui.ts`)**：
  - 优化内置「科研与写作」领域画像与三阶段分工；新增 `PreInvocation` Hook 对 `codex_enabled` 单一真源同步及混合 AGY 模型推荐提示；新增「不使用领域画像（通用双模型协同）」模式，并将额度耗尽策略上移、模型与阶段推理默认展开。
- **引擎选择器 Day-1 重构与全端官方品牌自适应图标 (`ui/src/icons.ts`, `ui/src/engine-ui.ts`, `ui/src/agents-ui.ts`, `ui/src/orchestration-ui.ts`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`)**：
  - 新增统一零依赖 CSP 安全 `renderAgentIcon` 原语（`xs`/`sm`/`md`/`lg` 四档尺寸 + 带框底板 + 右下角就绪状态微点），内置 **Codex（OpenAI 花结）、Pi Agent（三色像素块）、Claude Code（Anthropic 十二芒星）、Gemini CLI（Google 四色星芒）、OpenCode（双层竖框）** 官方品牌矢量图标及自定义智能体首字母回退。
  - 重构 `.engine-grid` 为数量感知等分轨道（`is-cols-1`/`2`/`3`/`auto`），消除 2 引擎时的第 3 空轨道，并与顶部芯片、折叠就绪卡、三阶段流水线卡头及智能体管理中心全端统一。

<details>
<summary>English Release Notes</summary>

### Seamless Cross-Account Task Continuity, Codex/Pi Custom API Providers, Official Brand Agent Icons & Orchestration Upgrades
- **Cross-Account Task Continuity Engine & Reset Credit Center (`codex_mcp/task_continuity.py`, `codex_mcp/quota_decisions.py`, `codex_mcp/account_pool.py`, `codex_mcp/account_runtime.py`, `ui/src/reset-credit-center.ts`)**:
  - Added an incremental evidence ledger and unified SQLite recovery state machine (`continuity_tasks` / `continuity_attempts`) with workspace reconciliation, secret-redacted overflow ledgers, non-blocking default account switching, and atomic in-job hot handoff (`account_auto_resume_after_switch`).
  - Aligned Codex account management and Reset Credit Center with AGY: seamless hot-reload default, surplus priority ranking, per-account isolated reset credit inventory, and shared Tibo reset alerts / auto-redemption rules.
- **Codex & Pi Custom API Provider Discovery (`codex_mcp/engines/providers.py`, `codex_mcp/engines/registry.py`, `codex_mcp/pi_runner.py`, `ui/src/agents-ui.ts`, `ui/src/orchestration-ui.ts`)**:
  - Automatically discovers custom API providers and models configured in `~/.codex/config.toml` and `~/.pi/agent/models.json` (compatible with cc-switch), supports discovery/manual edits in Agents Hub and grouped selection across 3-stage routing, and bypasses account-pool quota guards for custom API models.
- **Research Writing Profile Upgrade, Hybrid AGY Recommendations & Profile-Free Mode (`codex_mcp/profiles.py`, `codex_mcp/routing.py`, `hooks.json`, `rules/AGENTS.md`, `ui/src/orchestration-ui.ts`)**:
  - Upgraded the built-in `research_writing` profile, synced `codex_enabled` SSOT via `PreInvocation` hook with hybrid AGY model recommendations, added profile-free (`none`) collaboration mode, promoted quota-exhausted policy controls, and expanded the 3-stage model panel by default.
- **Refactored Count-Aware Engine Selector & Official Multi-Size Agent Brand Icons (`ui/src/icons.ts`, `ui/src/engine-ui.ts`, `ui/src/agents-ui.ts`, `ui/src/orchestration-ui.ts`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`)**:
  - Added a unified, zero-dependency, CSP-safe `renderAgentIcon` primitive (`xs`/`sm`/`md`/`lg` + framed badge + corner readiness dot) with official brand SVGs for **Codex (OpenAI), Pi Agent (3-color pixel mark), Claude Code (Anthropic starburst), Gemini CLI (Google 4-color sparkle), and OpenCode**, plus deterministic monogram fallback for custom CLI agents.
  - Replaced `auto-fill` with a count-aware segmented grid (`is-cols-1`/`2`/`3`/`auto`) that eliminates orphan empty columns for 2 engines and unifies icons across engine selectors, sidebar chips, ready cards, 3-stage headers, and Agents Hub.

</details>

## [2.9.5] - 2026-12-25

### 双栏可关闭版本更新提醒、品牌统一任务执行面板与全局门控侧栏自动开启
- **双展示栏版本更新提醒与跨面板持久化关闭 (`codex_mcp/updater.py`, `codex_mcp/prefs.py`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`)**：
  - 在 **AGY-Codex 状态栏** 与 **AGY-Codex 中控台** 顶部新增品牌渐变风格的版本更新提醒条：Git 安装支持栏内一键更新（`git pull --ff-only`），非 Git 安装直达 GitHub Releases；中控台「系统」导航角标与提醒条通过 `#nav-system-update-badge` 实时联动。
  - 新增账号级偏好 `dismissed_update_version`（同时默认开启 `auto_check_update`），任一面板点击 `×` 关闭后双侧同步静默且重启持久生效，保存失败自动回滚乐观隐藏状态且不覆盖未保存的编排策略草稿；Git 模式采用提交级更新键（`v{ver}@{sha}` / `git:{sha}`），同版本号下推送新提交可准确重新提醒。
  - 后端更新检测引入 30 分钟进程内缓存与单调代际号（`_UPDATE_CACHE_GENERATION`），避免双面板重复联网拉取并彻底消除并发检测与一键更新交错导致的过期缓存反写；偏好读取失败时严格禁止静默联网检测。
- **Codex 任务执行面板品牌视觉统一 (`ui/src/session-wave.ts`, `ui/src/particle-orb.ts`, `ui/src/progress-ui.ts`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`)**：
  - 基于插件 Logo（`assets/logo.svg`）的宝石蓝 `#2563EB` → 暮光紫 `#7C3AED` 渐变、四芒星 `✦`、代码尖括号 `›` 与右上翡翠绿信号点 `#10B981` 重构执行面板视觉体系：替换原纯绿正弦波为品牌几何信号纹样，完成态保留通透蓝紫磨砂底面与翡翠绿状态焦点，统一粒子球、多轮切换胶囊、任务摘要竖条、蓝紫渐进时间线、执行结果卡及中控台总览执行卡的深浅主题配色。
- **中控台门控的「打开侧边栏自动开启本对话 Codex」(`ui/src/context-sync.ts`, `ui/src/sidebar.ts`, `codex_mcp/prefs.py`)**：
  - 中控台全局开关 `global_codex_enabled` 现精确控制打开侧边栏的自动行为：全局开启时，冷启动并行拉取偏好/额度/账号池后自动为当前对话开启 Codex 并向输入框挂载上下文胶囊（未绑定会话创建 `conv-auto-*` 临时键防旧对话抢焦点；仅按 `session_override_keys` 识别显式 `codex_enabled` 覆盖，不覆盖既有显式关闭且支持热重载隔离）；全局关闭时，打开侧边栏保持只看状态，不自动开启或消耗额度。

<details>
<summary>English Release Notes</summary>

### Dismissible Update Reminders, Logo-Unified Task Panel & Global-Gated Sidebar Auto-Enable
- **Cross-Panel Dismissible Version Update Reminders (`codex_mcp/updater.py`, `codex_mcp/prefs.py`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`)**:
  - Added brand-styled update reminder banners to both **AGY-Codex Status** (Sidebar) and **AGY-Codex Hub** (Dashboard) with inline one-click fast-forward updates for git installs, GitHub Release links for non-git installs, and live `#nav-system-update-badge` synchronization.
  - Added account-level `dismissed_update_version` persistence (with `auto_check_update` enabled by default): dismissing in either panel silences both panels across restarts without clobbering unsaved Orchestration drafts (rolling back on save failure), while commit-scoped keys (`v{ver}@{sha}` / `git:{sha}`) re-surface reminders on newer commits even under the same version tag.
  - Added a 30-minute in-process update check cache guarded by a monotonic `_UPDATE_CACHE_GENERATION` counter to prevent stale cache writes during concurrent check/apply operations, and blocked background update fetches whenever preference reads fail.
- **Logo-Unified Codex Task Execution Panel (`ui/src/session-wave.ts`, `ui/src/particle-orb.ts`, `ui/src/progress-ui.ts`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`)**:
  - Redesigned the task execution panel artwork and palette around `assets/logo.svg` (Royal Blue `#2563EB` → Violet `#7C3AED`, 4-point AI spark `✦`, code chevrons `›`, and Emerald status node `#10B981`), unifying the Hero signal wave, particle orb, multi-turn strip, prompt accent rail, vertical timeline, result card, and Dashboard `#orb-hero` across light and dark themes.
- **Dashboard-Gated Auto-Enable Codex on Sidebar Open (`ui/src/context-sync.ts`, `ui/src/sidebar.ts`, `codex_mcp/prefs.py`)**:
  - Wired `decideSidebarAutoEnableOnOpen` to the Dashboard master switch (`global_codex_enabled`): when enabled, opening the sidebar waits for parallel prefs/quota/account-pool bootstrap, auto-enables Codex for the current chat, and attaches model context using synthetic `conv-auto-*` keys that never overwrite explicit per-session `codex_enabled=false` overrides on adoption, respect `session_override_keys`, and stay isolated across hot reloads. When disabled, opening the sidebar remains view-only.

</details>

## [2.9.4] - 2026-12-25

### Codex 任务细节执行前端重构与全链路缓存命中率口径统一
- **极简双焦点任务执行面板 (`ui/src/sidebar.ts`, `ui/src/session-wave.ts`)**：
  - 全新升级侧边栏任务执行面板：顶部压缩为单行「项目 / 会话」面包屑与角色/引擎标签；引入按阶段着色的 Hero 信号卡 + 动态波纹 SVG（运行中柔和飘动）+ 模型/推理强度胶囊，移除与顶部固定栏重复的 5h 配额条及运行期轮播提示，建立「Hero 状态卡 + 执行结果卡」双焦点极简层次。
  - 新增会话级多轮切换栏（`#sb-turn-strip`），展示最近轮次汇总耗时与去重总 Token（排除 `thread` 级重复计入），支持一键回看历史轮次、跨并发轮询稳定锚定已选轮次，以及查看历史时保持 1s 实时轮询并提供 `● 返回进行中` 快捷跳回。
  - 新增侧边栏「✦ 执行结果」Markdown 卡片（星标标题、一键复制、靛紫色行内代码/文件胶囊、超长渐变折叠与展开）并置于「执行过程」时间轴下方；将底部指标区重构为清爽的发丝线三列指标底栏（总 Token / 缓存命中 / 输出）。
- **去噪垂直时间轴与可复制详情浮层 (`ui/src/progress-ui.ts`, `ui/src/dashboard.ts`, `ui/src/sidebar.ts`)**：
  - 将共享步骤列表升级为按时间正序、带 1px 垂直连线与圆形状态节点的「执行过程」时间轴，已完成非计划任务将操作统计（读/搜/改/失败）收纳至标题栏右侧，紧凑行动词改为无底色语义排版；已停止任务的未完成步骤改为中性历史图标与「已中止」标识。
  - 新增支持鼠标悬停与键盘聚焦的可复制详情浮层（`#sb-step-tip`），以 `item_id` + 目标/详情确保重绘后唯一安全重挂，并在热重载时完整清理监听与 DOM；中控台同步启用正序时间轴并保留原生 `title` 提示。
- **状态机稳健性与 Pi / Codex 缓存命中率统一 (`codex_mcp/telemetry.py`, `ui/src/shared.ts`, `ui/src/card.ts`, `ui/src/sidebar.ts`)**：
  - 修复同会话 `ontoolresult` 递增请求序号未释放 `telemetryInFlightKey` 导致的自动轮询停滞、视图切换绕过 WeakMap 缓存导致的轮次栏空白，以及「复位」未清选轮状态的问题。
  - 统一侧栏、内联卡片（含 Token 分布条）与后端 Dashboard 聚合统计对 Pi/Claude（独立输入）与 Codex（包含缓存输入）的缓存命中率分母口径，彻底消除 `>100%` 显示异常。

<details>
<summary>English Release Notes</summary>

### Refined Codex Task Execution Panel & Unified Provider Cache-Hit Accounting
- **Refined Dual-Focus Task Execution UI (`ui/src/sidebar.ts`, `ui/src/session-wave.ts`)**:
  - Redesigned the sidebar task execution panel with a single-line session/project breadcrumb, a phase-tinted Hero Signal Card with animated SVG wave artwork and model/effort pills, and removed duplicate 5h quota bars and rotating running tips so Hero and Execution Result serve as the two clean focal surfaces.
  - Added a flat multi-turn switcher strip (`#sb-turn-strip`) with accurate non-double-counted turn token totals, stable explicit turn pinning across concurrent polls, continuous 1s background polling while inspecting history, and a one-click `● Live` return control.
  - Added a Markdown **Result** card (`#sb-summary`) beneath the **Activity** timeline with copy feedback, indigo-tinted inline code/file pills, gradient fade collapse/expand, and a quiet 3-column metrics footer (Total / Cached / Output).
- **De-Noised Vertical Timeline & Copyable Popover (`ui/src/progress-ui.ts`, `ui/src/dashboard.ts`, `ui/src/sidebar.ts`)**:
  - Upgraded shared execution steps into a chronological vertical connected timeline with circular status nodes, borderless semantic verbs on compact rows, inline header activity stats on completed non-plan runs, and muted `Interrupted` badges/tooltips for unfinished steps on stopped runs.
  - Added a hover/keyboard-accessible copyable detail popover (`#sb-step-tip`) with unique `item_id`-based reattachment and hot-reload cleanup, while keeping native `title` tooltips on Dashboard.
- **State-Machine & Cache-Hit Accounting Fixes (`codex_mcp/telemetry.py`, `ui/src/shared.ts`, `ui/src/card.ts`, `ui/src/sidebar.ts`)**:
  - Fixed polling stalls when same-session `ontoolresult` bumps `telemetryReqSeq` without clearing `telemetryInFlightKey`, blank turn strip recovery across `session ↔ all` view toggles via `setElementHtmlIfChanged`, and clearing pinned turn state on dismiss.
  - Unified provider-aware cache hit rate and token vial accounting across Sidebar, Card, and backend Dashboard aggregation for exclusive-input (Pi/Claude) vs. inclusive-input (Codex) engines, eliminating `>100%` cache hit displays.

</details>

## [2.9.3] - 2026-12-25

### Tibo 重置信号分级、多源抓取与 OpenAI Status 多源研判
- **Tibo (`@thsottiaux`) 重置信号分级识别与防误判状态机 (`codex_mcp/tibo_monitor.py`)**：
  - 新增软信号层级 `kind="tease"`，准确识别 `@thsottiaux` 标志性的 `reset button` 暗示语境（如 `generating one for my reset button right now`），避免被句中 `right now` 误判为已完成重置；区分明确排期（`scheduled`）、已按下（`completed`）与暗示（`tease`），严格排除硬件/UI/游戏语境、否定句（含复数）与引用推文污染，并在逗号/连词混合句中保留前置时间修饰语。
  - 将 `tease_signal` 与 `unconfirmed_plan` 的前端展示窗口统一对齐至 **48 小时**（与 `_TEASE_TTL_SEC`、`Back to 100%.` 48h 跟进收口及 OpenAI Status 48h 故障窗口一致），同时保持 `has_alert` 与静默重置检测不受软信号屏蔽。
- **免登录多源抓取通道与跨源一致去重 (`codex_mcp/tibo_monitor.py`)**：
  - 优先接入两个白名单校验的 Bluesky AT Protocol 公开镜像（`selfhosted.social` 与 `eurosky.social`）及 FxEmbed JSON 时间线作为默认抓取源（原 `r.jina.ai`/Nitter/Syndication 保留为后备）。
  - 新增 `dismissed_fingerprints` 跨源指纹持久化（兼容旧 v2 缓存迁移与跨实例迟到忽略）及集中式 `_cmp_revision` 混合 ID 比较，防止跨源重放复活已取消计划。
- **OpenAI Status 故障上下文与多源信号研判 (`tibo_monitor.py`, UI)**：
  - 新增 `status.openai.com/api/v2/incidents.json` 故障抓取（与推文源故障隔离）及透明 `reset_advisory` 五级研判（`confirmed / high / medium / low / none`），自动过滤无关工单及早于最近一次重置的已补偿故障。
  - 侧栏与中控台升级为三部分洞察卡片（新增「③ 多源重置信号研判」区块）、琥珀色信号胶囊（`.is-signal`）、顶栏可忽略的琥珀色轻提示卡、命中词居中摘要截断、`dismiss` 与刷新双向并发保护，以及统一的外部 URL 域名白名单校验。
- **插件用语与更新器同步修复 (`codex_mcp/updater.py`, `ui/src/`)**：
  - 修复更新器从磁盘读取当前版本以始终与 `HEAD` 同步（`fc4b9af`）；将界面中旧版「重启 Codex MCP Server」提示统一更新为「停用并重新启用 `AGY-Codex Hub` 插件」。

<details>
<summary>English Release Notes</summary>

### Tibo Reset-Signal Tiering, Multi-Source Feeds & OpenAI Status Multi-Signal Advisory
- **Reset-Button Tease Detection & Guarded State Machine (`codex_mcp/tibo_monitor.py`)**:
  - Added a dedicated `kind="tease"` soft-signal tier to capture `@thsottiaux` reset-button hints without letting phrases like `"right now"` misfire as completed resets; separated explicit schedules (`scheduled`), presses (`completed`), and teases (`tease`) while excluding non-quota/UI/game contexts, negated button statements, and quoted tweets, and preserving leading time modifiers in mixed clauses.
  - Aligned `tease_signal` and `unconfirmed_plan` UI visibility to **48 hours** (matching `_TEASE_TTL_SEC`, 48h `"Back to 100%."` follow-up confirmation, and the 48h incident window) without suppressing silent-reset detection or altering `has_alert`.
- **Unauthenticated Multi-Source Feeds & Cross-Source Safety (`codex_mcp/tibo_monitor.py`)**:
  - Added allowlisted Bluesky AT Protocol mirrors (`selfhosted.social`, `eurosky.social`) and FxEmbed JSON timeline parsing ahead of legacy fallbacks.
  - Added `dismissed_fingerprints` (with v2 cache backfill and cross-instance late-dismiss handling) and centralized `_cmp_revision` mixed-ID ordering so cross-source replays cannot resurrect cancelled plans.
- **OpenAI Status Incident Context & Multi-Signal Advisory (`tibo_monitor.py`, UI)**:
  - Integrated failure-isolated OpenAI Status incident fetching (`status.openai.com/api/v2/incidents.json`) and a transparent 5-level `reset_advisory` (`confirmed / high / medium / low / none`) that filters unrelated tickets and suppresses pre-reset incidents.
  - Upgraded the Insights card to 3 sections (adding Multi-Signal Reset Advisory), added amber `.is-signal` pills, dismissible soft-signal sidebar banners with match-centered excerpts, bidirectional dismiss/refresh concurrency guards, and HTTPS allowlisting for external links.
- **Plugin Wording & Updater Sync (`codex_mcp/updater.py`, `ui/src/`)**:
  - Read current version from disk in `updater.py` to stay in sync with `HEAD`, and updated legacy `"restart Codex MCP Server"` UI notices to reference disabling and re-enabling the `AGY-Codex Hub` plugin.

</details>

## [2.9.2] - 2026-12-24

### 插件更新诊断与非 Git 回退检测、原生插件打包及 AGY 分级增强
- **插件更新器加固与非 Git / ZIP 安装支持 (`codex_mcp/updater.py`, `dispatch.py`, Dashboard UI)**：
  - 精确区分 `git_not_found`（未检测到 `git`）、`not_git_repo`（确实非 Git 目录）与 `git_error`（如 `safe.directory` / `dubious ownership`），并在 GUI 进程 `PATH` 缺少 `git` 时自动回退探测常见安装路径。
  - 校验 `git rev-parse --show-toplevel` 与插件根目录严格一致，防止 ZIP 解压在父 Git 仓库内时误绑或误拉取父仓库。
  - 非 Git 安装与缺少 Git 场景支持零依赖回退检查 GitHub Releases 最新版本（含 REST API 403 限流时的 `/releases/latest` 重定向回退），同时 `apply_update()` 保持安全拒绝自动覆盖；修复 `codex_app_check_update` 省略 `fetch` 参数时的默认值。
  - 中控台更新卡片在非 Git / 异常状态下完整展示当前版本号、简洁状态徽章、准确提示及沙盒可用的 `data-open-url` Release 跳转按钮；在 `README.md` / `README.en.md` 方式 A 补充可直接复制的 `git clone` 安装命令。
- **Antigravity 原生插件根结构与 Hook 增强 (`hooks.json`, `rules/`, `skills/`, `doctor.py`)**：
  - 在仓库根目录内置完整原生插件资产（`hooks.json`、`rules/AGENTS.md`、`skills/*`），支持克隆至 `~/.gemini/config/plugins/agy-codex-hub` 开箱即用。
  - 扩展 `PreToolUse` 钩子匹配与 `sidebar_state` 服务名识别至 `agy-codex-hub_hub` / `agy_codex_hub_hub`，支持子代理自动继承 `rootConversationId`（同时隔离写状态工具），并由 `doctor.py` 校验 `PreToolUse` matcher 配置。
- **AGY 订阅分级、模型池合并与推荐模型更新 (`cloudcode.py`, `quota_parser.py`, `profiles.py`, UI)**：
  - 新增 `Team Premium`、`Team Standard`、`Gemini Enterprise`、`Google Workspace` 订阅分级识别及 `Helium` / `Neon` / `Carbon` / `Orchestrator` 模型池与推荐模型列表支持，完善同池多窗口配额合并逻辑。

<details>
<summary>English Release Notes</summary>

### Non-Git Update Fallback & Diagnostics, Native Plugin Bundle & AGY Tier Recognition
- **Hardened Plugin Updater & Non-Git Release Checking (`codex_mcp/updater.py`, `dispatch.py`, Dashboard UI)**:
  - Separated `git_not_found`, `not_git_repo`, and `git_error` (including `safe.directory` / `dubious ownership`) diagnostics, and added fallback lookup for standard Git install paths when GUI app `PATH` omits `git`.
  - Enforced exact `git rev-parse --show-toplevel` matching against `repo_root` so ZIP extractions inside an unrelated parent Git repo never bind to or pull the parent repository.
  - Added zero-dependency GitHub Releases fallback checks for non-git / missing-git installs (with `/releases/latest` redirect fallback on REST API 403 rate limits) while keeping `apply_update()` safely blocked on non-git installs; fixed `codex_app_check_update` default `fetch=True`.
  - Improved the Hub update card with version display, concise status pills, actionable guidance, and sandbox-safe `data-open-url` Release links; added copy-paste `git clone` plugin install instructions to `README.md` and `README.en.md`.
- **Native Antigravity Plugin Layout & Hook Enhancements (`hooks.json`, `rules/`, `skills/`, `doctor.py`)**:
  - Added root-level native plugin bundle assets (`hooks.json`, `rules/AGENTS.md`, `skills/*`) for drop-in installation under `~/.gemini/config/plugins/agy-codex-hub`.
  - Added `agy-codex-hub_hub` / `agy_codex_hub_hub` matching across `PreToolUse` hooks, `sidebar_state`, and `doctor.py` matcher checks, plus `rootConversationId` inheritance for read/execution subagent tool calls.
- **AGY Subscription Tiers, Pool Merging & Recommended Models (`cloudcode.py`, `quota_parser.py`, `profiles.py`, UI)**:
  - Added tier normalization for `Team Premium`, `Team Standard`, `Gemini Enterprise`, and `Google Workspace`, updated AGY recommended models (`Gemini Neon (XHigh)`, `Gemini Helium`, `Gemini Carbon`, `Orchestrator (Neon)`), and tightened multi-bucket quota pool merging.

</details>

## [2.9.1] - 2026-12-24

### CI / Release 自动化流水线与跨平台测试修复
- **GitHub Actions CI & Release 流水线修复**：
  - 调整 `.github/workflows/release.yml` 与 `.github/workflows/ci.yml` 执行顺序，在运行 Python 单元测试前先执行 `npm --prefix ui ci`（并统一升级至 Node 22），彻底解决依赖 `esbuild` 的 UI 测试报错与自动发布流水线中断问题。
- **跨平台（Linux / macOS / Windows）零依赖测试加固**：
  - 修复 `codex_mcp/pi_runtime.py` 中 `_is_wsl_bash()` 在非 Windows 环境下未统一大小写与路径分隔符的边界问题。
  - 将 `tests/test_progress.py` 迁移为纯标准库 `unittest.TestCase`（移除 `pytest` 外部依赖），兼容 `python -m unittest discover` 与 `pytest` 双入口。
  - 为 `tests/test_codex_mcp.py`、`tests/test_jobs_and_handoff.py`、`tests/test_quota_decisions.py`、`tests/test_agy_sessions_and_threads.py` 补齐隔离 `CODEX_HOME` 夹具，消除洁净 CI 环境下因缺少宿主 `~/.codex/auth.json` 导致的假失败；为 `tests/test_agy_seamless_reload.py` 补充平台模拟。

<details>
<summary>English Release Notes</summary>

### CI / Release Workflow & Cross-Platform Test Hardening
- **GitHub Actions CI & Release Pipeline Fixes**:
  - Updated `.github/workflows/release.yml` and `.github/workflows/ci.yml` to install `ui/node_modules` (`npm --prefix ui ci` on Node 22) prior to running Python unit tests, fixing `esbuild` module resolution failures and restoring automated tag-triggered GitHub Releases.
- **Cross-Platform Stdlib Test Reliability**:
  - Fixed `_is_wsl_bash()` in `codex_mcp/pi_runtime.py` to normalize path separators and case consistently across Linux, macOS, and Windows.
  - Migrated `tests/test_progress.py` from `pytest` to pure stdlib `unittest.TestCase` so `python -m unittest discover` runs with zero external test dependencies.
  - Isolated `CODEX_HOME` with a fixture `auth.json` across `test_codex_mcp.py`, `test_jobs_and_handoff.py`, `test_quota_decisions.py`, and `test_agy_sessions_and_threads.py`, and mocked `sys.platform` for the Windows seamless-reload test in `test_agy_seamless_reload.py`.

</details>

## [2.9.0] - 2026-12-24

### 按账号加入 / 排除智能切号队列（仅手动切入）
- **AGY（Antigravity）账号池队列控制**：
  - 新增账号级 `autoSwitchEnabled` 字段（默认 `true`，老配置向后兼容，重登录自动保留）及 `switchGroup: "manual_only"` 排序分组；扩展 `agy-app-set-auto-switch` 契约（`autoSwitchAccountId` / `autoSwitchEnabled` / `updatedAccountAutoSwitch`）与手机远程面板 `/api/settings`。
  - 被排除账号永不自动切入（覆盖常规、推算重置、尾量兜底、`upcoming_weekly_reset`、`offloadAdvice`、后台校准与远程默认推荐），且不占 `#1 / #2` 队列序号；保留手动切换与远程显式指定切入。处于仅手动账号时抑制“更早重置”主动抢占，额度耗尽后仍自动切出到队列内健康账号。
- **Codex 账号池队列控制**：
  - 新增独立 `auto_switch_enabled` 字段（默认 `true`，不与彻底禁用的 `enabled` 混用），扩展 `codex-app-accounts-remove`（账号配置更新）接口与 telemetry 变更指纹。
  - `_switch_candidates` 与非在线备选 `earliest_reset_timestamp` 自动跳过已排除账号；手动切入与按对话绑定（Session Pin）完全可用；当前处于已排除账号时抑制 `proactive_earliest_reset` 主动抢占，5H 低额度/耗尽仍自动切出到队列内健康账号。
- **Dashboard / Sidebar / Mobile 统一交互**：
  - AGY、Codex 账号卡片及 AGY 手机远程面板均新增 `✓ 自动切号 / 仅手动`（`✓ Auto Queue / Manual Only`）一键切换标签与中英文提示文案。

<details>
<summary>English Release Notes</summary>

### Per-Account Smart-Switch Queue Opt-In / Exclusion (Manual-Only Accounts)
- **AGY Account Pool Queue Control**:
  - Added per-account `autoSwitchEnabled` (default `true`, backward-compatible, preserved across re-auth) and `switchGroup: "manual_only"`, extending `agy-app-set-auto-switch` (`autoSwitchAccountId` / `autoSwitchEnabled` / `updatedAccountAutoSwitch`) and the mobile panel `/api/settings`.
  - Excluded accounts are never auto-selected (normal, assumed-reset, tail fallback, `upcoming_weekly_reset`, `offloadAdvice`, background calibration, or default remote recommendation) and do not occupy `#1 / #2` queue slots; manual switch and explicit remote switch remain allowed. While active on an excluded account, proactive earliest-reset preemption is suppressed while quota exhaustion still auto-switches out to queued healthy accounts.
- **Codex Account Pool Queue Control**:
  - Added dedicated `auto_switch_enabled` (default `true`, decoupled from `enabled` which blocks manual use and pinning), extending `codex-app-accounts-remove` and the telemetry revision fingerprint.
  - `_switch_candidates` and standby `earliest_reset_timestamp` skip excluded accounts; manual switch and per-session account pinning remain enabled; proactive earliest-reset preemption is suppressed on excluded active accounts while low-quota/exhaustion auto-rotation still exits to queued accounts.
- **Unified UI Toggles (Dashboard, Sidebar & Mobile Panel)**:
  - Added one-click `✓ 自动切号 / 仅手动` (`✓ Auto Queue / Manual Only`) toggle pills with bilingual tooltips and toasts across AGY cards, Codex cards, and the AGY mobile remote panel.

</details>

## [2.8.0] - 2026-12-23

### 多智能体引擎、智能体中心与一键 Codex 托管安装
- **多执行智能体引擎与三阶段模型编排（零独立 API 密钥存储）**：
  - 新增 `codex_mcp/engines/` 模块（内置 **Codex 原生**、**Pi Agent**、**Claude Code**、**Gemini CLI**、**OpenCode** 及自定义 CLI 智能体适配器），API 与密钥完全留在各 CLI 内部管理，插件专注执行引擎选择、已接入模型识别与三阶段（设计 / 执行 / 审核）独立绑定。
  - 明确区隔认证归属：`Codex` 与 `Pi Agent` 共享 Codex 账号池与按对话独立绑号；其余外部/自定义 CLI 使用各自独立认证，导入 GPT 模型也不占用 Codex 账号池。
  - 新增 `agy-codex-agents` 公开 MCP 工具与 `/codex-agent` 技能模板（`examples/skills/codex-agent/SKILL.md`），支持自然语言一键接入智能体与自动扫描本机已接入模型；自定义智能体默认禁用以防未经确认执行。
- **「智能体中心」Day-1 整体重构与全页即时保存**：
  - 独立 Dashboard **智能体中心**（`ui/src/agents-ui.ts`），侧边栏收敛为纯选择与轻量 `+ 加智能体` `/codex-agent` 胶囊，并通过全局 `sidebar_engine_visibility` 精细控制哪些智能体出现在侧边栏。
  - 升级一体式 `/codex-agent` 对话式输入盒（支持 `扫描本机已有智能体` 一键触发与 `Ctrl+Enter` 快捷发送）、2 列模型卡片网格（整卡点击勾选 + ★ 一键设默认 + 实时搜索 + 回车批量添加 + 350ms 防抖自动落盘与切页 Flush）、以及模型调度页失效阶段模型提醒与一键重置。
- **Codex CLI 隔离托管一键安装（插件零膨胀）**：
  - 新增 `codex_mcp/codex_runtime.py`，在保持所有本机已有安装最高优先级前提下，支持一键通过隔离 `npm --prefix ~/.codex/codex-runtime --ignore-scripts` 安装官方 `@openai/codex` 原生二进制（原子暂存校验提升、父目录与目标符号链接防护、Windows 自动跳过 `.cmd`/`.ps1` 包装器、零账号依赖、支持一键卸载托管副本与复制安装命令）。
  - Codex 与 Pi Agent 详情页均常驻 `导入 / 管理 Codex 凭证` 直达入口。
- **AGY 远程移动端账号控制（`agy-remote-status` / `agy-remote-switch`）**：
  - 新增 `codex_mcp/agy/mobile_panel.py` 与 `/agy-remote` 技能模板，支持在 Antigravity Mobile / Web Remote Control 中安全查看 AGY 配额并执行两步确认切号（公开 MCP 工具数同步更新为 **53** 个）。

<details>
<summary>English Release Notes</summary>

### Multi-Agent Execution Engines, Agents Hub & One-Click Managed Codex CLI
- **Multi-Engine Execution & Per-Stage Model Routing (Zero Standalone API Key Storage)**:
  - Added `codex_mcp/engines/` with built-in adapters for **Codex Native**, **Pi Agent**, **Claude Code**, **Gemini CLI**, **OpenCode**, and user-defined custom CLI agents; credentials stay inside each CLI while the plugin handles engine selection, connected model discovery, and independent Design/Execute/Review stage bindings.
  - Clearly separates auth policies: `Codex` and `Pi Agent` share the Codex account pool and per-conversation binding; all external/custom CLIs use independent auth (even with GPT models).
  - Added the `agy-codex-agents` tool and `/codex-agent` skill (`examples/skills/codex-agent/SKILL.md`) for natural-language onboarding and model discovery, defaulting newly saved custom agents to disabled until reviewed.
- **Day-1 Agents Hub Redesign & Instant Auto-Save**:
  - Dedicated Dashboard Agents Hub (`ui/src/agents-ui.ts`) with global `sidebar_engine_visibility` controls, keeping the Sidebar focused on selection plus a lightweight `/codex-agent` capsule.
  - Upgraded the `/codex-agent` sheet with an integrated full-width AI prompt composer (`Ctrl+Enter` send, one-click local CLI scan), 2-column clickable model cards with ★ default toggle, live search, Enter batch-add, 350ms debounced auto-save with flush-on-switch, and stale stage-binding reset warnings in Model Routing.
- **One-Click Isolated Managed Codex CLI Install**:
  - Added `codex_mcp/codex_runtime.py` supporting isolated `~/.codex/codex-runtime` installs via `npm --ignore-scripts` with atomic staging & strict `--version` verification, parent/target symlink protection, Windows native binary resolution (skipping `.cmd`/`.ps1` wrappers), complete auth decoupling, one-click managed uninstall, and copy-command fallback.
- **AGY Mobile Remote Controls (`agy-remote-status` / `agy-remote-switch`)**:
  - Added `codex_mcp/agy/mobile_panel.py` and `/agy-remote` skill for safe mobile/web AGY quota inspection and two-step confirmed account switching (public MCP tool count updated to **53**).

</details>

## [2.7.0] - 2026-12-22

### 架构重构与核心新能力
- **按对话绑定 Codex 账号 & 多账号双引擎真并行隔离**：
  - 新增 `codex_mcp/account_routing.py` 与 `codex_mcp/account_runtime.py`，引入按账号懒初始化的 `AccountRuntime` 与有界 `AccountRuntimeRegistry`，同时支持 **Pi Agent** 与 **官方 Codex `app-server`** 多账号真并发执行。
  - 每个对话可在侧边栏独立选择 `跟随全局（自动切号）` 或严格锁定特定 Codex 账号；锁定账号遵循严格 Fail-Loud 语义（`CODEX_PINNED_ACCOUNT_UNAVAILABLE`），绝不静默回退、绝不跨号误切、绝不泄露全局 API Key。
  - 按账号与会话隔离线程归属（持久化 `codex-mcp-thread-owners.json`）、异步任务冻结、Wave DAG 准入、额度守卫、SQLite 额度决策、免费重置券兑换与遥测视图；同仓库写路径统一归一化至 Git 根目录互斥保护，账号删除支持在途任务防护与 ID 退休防复用。
- **服务端模块化重构与性能加固**：
  - 将巨型入口 `run_server.py` 拆分为 `codex_mcp/server/`（`schemas.py`、`dispatch.py`、`formatting.py`、`resources.py` 等），抽取 `codex_mcp/fs_utils.py`、`client_browser_login.py`、`client_orchestration.py`、`client_reset_credits.py`，完整保持 **50 个公开 MCP 工具**契约不变。
  - 新增 `tests/test_per_session_codex_accounts.py`、`tests/test_public_contract_and_perf.py`、`tests/test_telemetry_performance.py`、`tests/test_server_resources.py`、`tests/test_fs_utils.py`，全量单元测试突破 660+ 项。
- **Orchestration v3、Pi Agent 双引擎、插件封装与侧栏交互优化**：
  - 完整打包 Antigravity 原生插件（`plugin.json`），集成 **Pi Agent** / **Codex** 双执行引擎切换、AGY OAuth 登录、双侧定时低耗预热（Daily Warmup）、`<5ms` `codex-route` 能力路由、6 大内置 + `/codex-profile` 自定义三阶段领域画像、Wave DAG、决策分歧卡与闭环 Playbook。
  - 侧边栏 `+ 加画像` 优化为挂载极简 `/codex-profile` 对话草稿胶囊（表面仅显示 `/codex-profile`，正文单行中英技能触发指令），不自动发送、支持直接在输入框补充需求/贴图后再发、与系统胶囊共存且发送/切会话自动清理；任务进度动态条按最新步骤置顶展示。
  - 前端构建器 `ui/build.mjs` 集成 Zod 63 套冗余语料裁剪、CSS 模板压缩、五向版本校验（含 `plugin.json`）与独立严格 `ui/csp-gate.mjs` 门禁，显著缩减单文件 Bundle 体积。

<details>
<summary>English Release Notes</summary>

### Architecture & Major New Features
- **Per-Conversation Codex Account Binding & Isolated Parallel Multi-Account Execution**:
  - Added `codex_mcp/account_routing.py` and `codex_mcp/account_runtime.py` (`AccountRuntime` + bounded lazy `AccountRuntimeRegistry`) enabling true concurrent multi-account execution for both **Pi Agent** and **Official Codex `app-server`**.
  - Each conversation can follow the global smart-rotating pool or strictly pin a specific Codex account with fail-loud semantics (`CODEX_PINNED_ACCOUNT_UNAVAILABLE` — zero silent fallback, zero cross-account rotation, zero global API-key leakage).
  - Isolated per-account/per-session thread ownership (`codex-mcp-thread-owners.json`), async job account freezing, Wave DAG admission, quota guard, SQLite quota decisions, reset-credit redemption, and telemetry; normalized concurrent write-scope locking to git repo root and added in-flight deletion guard + retired account ID tracking.
- **Modular Server Refactor & Performance Hardening**:
  - Decomposed `run_server.py` into `codex_mcp/server/`, plus `fs_utils.py`, `client_browser_login.py`, `client_orchestration.py`, and `client_reset_credits.py`, preserving the exact **50 public MCP tools** contract.
  - Added comprehensive test suites (`test_per_session_codex_accounts.py`, `test_public_contract_and_perf.py`, `test_telemetry_performance.py`, `test_server_resources.py`, `test_fs_utils.py`) bringing coverage to 660+ tests.
- **Orchestration v3, Dual Execution Engines, Plugin Packaging & UX Refinements**:
  - Added native Antigravity plugin metadata (`plugin.json`), Pi Agent + Codex dual-engine support, AGY OAuth login, daily warmup, `<5ms` `codex-route`, 6 built-in + custom 3-stage `/codex-profile` Domain Profiles, Wave DAG, Decision Cards, and closed-loop Playbooks.
  - Upgraded sidebar `+ Profile` to attach a minimal `/codex-profile` draft context pill (clean `/codex-profile` label + single-line localized skill directive) instead of auto-sending, coexisting with Session/Quota pills and auto-clearing on send/session switch; newest progress step now renders at top.
  - Enhanced `ui/build.mjs` with Zod locale pruning, build-time CSS template minification, 5-way version sync verification, and standalone `ui/csp-gate.mjs` verification.

</details>

## [2.6.0] - 2026-12-16

### 架构升级与新能力
- **原生 Python AGY 桥接、离线额度决策与统一工具注册表**：
  - 内置纯 Python AGY 账号与切号管理，减少外部进程依赖；新增持久化 SQLite 额度决策存储（支持离线 CLI 审批/取消与重启后自动恢复）。
  - 统一 MCP 工具注册表与按需上下文同步，避免侧边栏无关会话注入多余上下文。
- **全局无额度 Codex 工具调用边界**：
  - 当所有已启用 Codex 账号已知无可用额度时，在插件层面全局锁定 Codex 开关并清空对话中的 Codex 上下文附着，直到添加有额度账号或重置窗口到来；AGY 账号自动切换完全独立不受影响。
- **新增「已收尾交接」与「等待额度恢复」双一等状态及退回收尾机制**：
  - 退回反重力或等待额度重置时，后端 `TelemetryStore` / `QuotaDecisionStore` 历史投影、`ParticleOrb`、侧边栏与中控台统一呈现 **`已收尾交接`**（`handed_back`）与 **`等待额度恢复`**（`waiting_reset`），不再误显示为红色执行异常。
  - 新增 `handback_wrapup_owner`（`antigravity` 反重力总结收尾 / `codex` Codex 预留收尾）与 `codex_wrapup_reserve_percent`（0–20%，默认 3%），支持按需为 Codex 收尾预留 5h 额度并在周额耗尽时自动降级为本地总结。
- **额度耗尽免轮询与到点自动重启刷新**：
  - 周额度（或 5h 额度）耗尽且未到已记录重置时间前，前后端自动暂停后台轮询与 SWR 刷新，不再无效拉起 `codex.exe`；到达重置时间后自动触发实时刷新（手动点刷新仍可随时触发）。
  - 优化账号卡片同步文案为 `当前账号 · {time}前同步`，避免误解为任务运行时长。

### 稳定性、安全与构建加固
- **并发与事务安全加固**：
  - 解耦 `_recovery_thread_lock` 与 `_decision_store_lock` 消除锁序反转死锁；`_run_turn` 异常退出前通过 `_drain_or_reset_turn` 排空/中断远端 turn 后再释放写锁；为恢复中任务增加 `resume_active` 保护防止被决策表清理。
  - `_bound_structured_content` 改为类型与字段保留式体积裁剪（≤ 512 KB）；AGY `finish_restart` 统一 `_compensate_restart` 回滚补偿。
- **前端体验、严格 CSP 与四向版本校验**：
  - 修复右下角 `#fg-toast` 错误提示常驻不消失问题，全部改为定时自动消失 + 点击立即关闭；为 `card.html` 补齐严格 CSP 入口；优化移动端图表浮层防裁切与热更新分片校验。
  - `npm --prefix ui run build` 内置 `tsc --noEmit` 静态类型检查与四向版本一致性校验（`pyproject.toml`、`codex_mcp/__version__.py`、`ui/package.json`、`APP_VERSION`）。

<details>
<summary>English Release Notes</summary>

### Architecture & New Features
- **Native Python AGY Bridge, Offline Quota Decisions & Unified Tool Registry**:
  - Migrated AGY account management and smart switching to a native Python module, added SQLite-backed quota decisions with offline CLI reconciliation, and unified MCP tool registration with selective sidebar context sync.
- **Global No-Quota Codex Boundary**:
  - Automatically locks Codex activation and suppresses Codex model-context pills whenever all enabled Codex accounts are known to have no usable quota, until a funded account is added or reset arrives (leaving AGY auto-switching completely independent).
- **First-Class `Handed Back` & `Awaiting Reset` States + Wrap-Up Reserve**:
  - Added `handed_back` and `waiting_reset` states across telemetry, SQLite decision projection, `ParticleOrb`, Sidebar, and Dashboard.
  - Added `handback_wrapup_owner` (`antigravity` | `codex`) and `codex_wrapup_reserve_percent` (0–20%, default 3%) with automatic fallback to local Antigravity summary on hard weekly exhaustion.
- **Exhausted-Quota Auto-Refresh Suppression**:
  - Suppresses background/SWR quota polling when weekly (or 5h) quota is exhausted until the recorded reset timestamp arrives, while keeping manual `force=True` refresh available. Clarified sync age label to `Active account · synced {time} ago`.

### Reliability, Security & Build Hardening
- **Concurrency & Turn Safety**:
  - Eliminated lock-order deadlock between `_decision_store_lock` and `JobManager._lock`, added `_drain_or_reset_turn` cleanup in `_run_turn`, protected active resumed decisions via `resume_active`, unified AGY `_compensate_restart`, and made `_bound_structured_content` schema-preserving.
- **UI, Strict CSP & Build Gates**:
  - Fixed persistent `#fg-toast` error notifications (now auto-dismiss + click-to-dismiss), added strict CSP bootstrap to `card.ts`, verified hot-reload chunks before teardown, and integrated `tsc --noEmit` plus 4-way version sync verification into `npm --prefix ui run build`.

</details>

## [2.5.0] - 2026-12-11

### 重大融合与新能力
- **融合 `AGY-Codex Hub`（中控台）与 `AGY-Codex Status`（右侧状态栏）**：
  - 集成可选本地 Node 桥接（`codex_mcp/agy/`、`codex_mcp/agy_bridge.py`、`codex_mcp/agy_tools.py`），在手机端与桌面端同一插件内统一管理 **AGY（Google / Gemini）** 与 **Codex（OpenAI）** 双账号体系，并采用主/旧双锁文件兼容升级平滑互斥。
  - 侧边栏与中控台全面统一命名为 `AGY-Codex Hub` / `AGY-Codex Status`，清除残留旧名称与硬编码 `codex-dev` 提示文案。
- **AGY + Codex 智能自动切号与低额度预警**：
  - 支持 AGY 与 Codex 双侧智能自动切号（含「空闲时优先切至最快周重置账号」开关、原子重启窗口预留、重置卡账号归属校验）。
  - 面板详情未展开时，在侧边栏收起态账号条、紧凑预警条及中控台非详情页顶部自动展示 AGY / Codex 额度偏低或耗尽提醒（带一键「切至 Codex 优先」与详情直达入口），并校验真实时间戳与重置点防过期误报。
- **额度耗尽治理与盲测双方案硬护栏**：
  - 新增 `quota_exhausted_behavior`（`auto_handback` 自动退回反重力 / `ask_user` 对话弹窗询问）与结构化 `quota_disposition` 返回，支持分阶段去重退回与按剩余重置时间自动恢复。
  - `codex_ask(blind_plan=True)` 服务端硬护栏阻止 Plan A 泄露、引导锚定及跨会话记录读取，保障独立双方案对撞质量。

### 交互与稳定性升级
- **统一「保存后生效 + 待保存高亮 + 防漏保存」体验**：
  - 中控台「编排与策略」（2×2 均匀开关网格、模型与推理配置、右侧额度/用卡/Tibo 策略）与侧边栏「模型调度 / 额度」抽屉全部改为草稿修改态：改动即标琥珀色 `待保存`，附带 `撤销修改` 与切页/关闭抽屉确认拦截；支持跨卡/跨抽屉与失败重试草稿保留。
- **实时对话映射、线程生命周期与自适应分页**：
  - 新增纯标准库只读会话标题解析（`codex_mcp/agy_sessions.py`），概览实时筛选条展示简洁 `文件夹名 · 对话名`；累积 `step_count` 修复任务步骤显示上限截断在 12 步的问题。
  - 线程列表支持自动清理已确认删除对话的空闲线程与一键「清理已归档」；活跃线程与调用历史引入分页栏，其中调用历史面板自适应屏幕高度、纯分页无上下滑动。
- **排版与文案统一**：
  - 统一侧边栏账号管理与模型调度栏字号/字重与 `text-size-adjust: 100%`；中控台账号管理改为双按钮切换视图、编排双栏等高对齐、固定「右侧状态栏默认视图」位置并将 `跟随本对话` 精简为 `跟随对话`。

<details>
<summary>English Release Notes</summary>

### Unified AGY-Codex Hub & Smart Account Orchestration
- **Merged AGY & Codex Management (`AGY-Codex Hub` & `AGY-Codex Status`)**:
  - Bundled optional local Node bridge (`codex_mcp/agy/`, `codex_mcp/agy_bridge.py`, `codex_mcp/agy_tools.py`) to manage both Antigravity (Google/Gemini) and Codex (OpenAI) accounts from desktop and mobile with dual-lock rolling-upgrade safety.
  - Unified naming across UI, backend headers, tests, and bilingual docs, removing legacy `Codex Monitor` and hardcoded `codex-dev` strings.
- **Smart Auto-Switch & Collapsed Quota Alerts**:
  - Added proactive earliest-weekly-reset auto-switch toggles for both AGY and Codex, plus collapsed low/exhausted quota alert chips, compact banners, and one-click `Codex First` offload guarded by real reset/freshness timestamps.
- **Quota Exhaustion Governance & Blind Dual-Plan Guardrails**:
  - Added per-session/global `quota_exhausted_behavior` (`auto_handback` | `ask_user`), structured `quota_disposition`, and server-side `codex_ask(blind_plan=True)` anti-anchoring guardrails.

### UX & Reliability Polish
- **Consistent Save-to-Apply & Unsaved-Draft Protection**:
  - All saveable settings in Hub (`2x2` toggle grid, model/reasoning, quota/credit/Tibo) and Sidebar (`Model` & `Quota` drawers) highlight pending edits in amber with `Discard` buttons, leave-tab/close-drawer confirmation guards, and cross-card/retry draft preservation.
- **Session Titles, Thread Lifecycle & Viewport-Adaptive Pagination**:
  - Added read-only `codex_mcp/agy_sessions.py` for concise `folder · chat` chips, cumulative `step_count` reporting, safe deleted-chat thread auto-pruning + `prune_archived`, and zero-scroll viewport-adaptive pagination on the History tab.

</details>

## [2.4.3] - 2026-12-11

### 修复与新增
- **全量 MCP 工具统一默认 `openWorldHint=False`（`run_server.py`）**：
  - 通过统一注解规范化机制，使全部已注册 MCP 工具默认显式声明 `"openWorldHint": False`（保留 `CODEX_OPEN_WORLD_HINT=1` 环境变量按需为 5 个核心执行工具恢复 `True`），避免 Antigravity 默认/受限沙箱策略误拦截工具导致报 `not enabled`，同时杜绝未来新增工具遗漏注解。
- **独立只读配置诊断模块与 Monitor 健康卡告警展示（`codex_mcp/doctor.py`、`codex_mcp/client.py`、`ui/src/dashboard.ts`）**：
  - 新增纯只读、零密钥接触的 `collect_config_warnings()`，按 Server 名称或 `args` 中的 `run_server.py` 精准识别 `mcp_config.json` 中的 Codex 配置（兼容 `codex` / `codex-dev` / 自定义名），检测 `disabled: true`、`enabled: false`、`disabledTools` 屏蔽及 `enabledTools` 遗漏核心工具；同时校验 `hooks.json` 中 `inject_session_key.py` 路径是否存在（支持环境变量展开防误报）。
  - 诊断告警写入 `run_doctor()["warnings"]`（不改变 `ok` 健康判定），并在 **Codex Monitor → 系统与线程** 健康卡片中直接可视化展示。

<details>
<summary>English Release Notes</summary>

### Fixes & Diagnostics
- **Unified Default `openWorldHint=False` Across All MCP Tools (`run_server.py`)**:
  - Normalized tool annotations centrally so every registered MCP tool explicitly declares `"openWorldHint": False` by default (with `CODEX_OPEN_WORLD_HINT=1` opt-in for the 5 execution tools), preventing Antigravity sandbox policies from blocking enabled tools while ensuring future tools cannot omit the annotation.
- **Standalone Read-Only Config Diagnostics & Monitor Health Card Warnings (`codex_mcp/doctor.py`, `codex_mcp/client.py`, `ui/src/dashboard.ts`)**:
  - Added zero-secret `collect_config_warnings()` to inspect global and workspace `mcp_config.json` (matching Codex servers by name or `run_server.py` in `args`) for `disabled: true`, `enabled: false`, `disabledTools` blocks, and `enabledTools` omissions, plus `hooks.json` verification for missing `inject_session_key.py` scripts (with environment variable expansion).
  - Surfaced `warnings` directly inside the **Codex Monitor** Health card alongside CLI `--doctor` output.

</details>

## [2.4.2] - 2026-12-10

### 新增与架构加固
- **统一任务运行时与 140s MCP 软超时交接（`codex_mcp/jobs.py`、`codex_mcp/client.py`、`run_server.py`）**：
  - 将 `codex_ask`、`codex_run_task`、`codex_review`、`codex_generate_image` 与 `codex_start_task` 全部收敛至有界 `JobManager`，同步调用超过 140s（支持 `CODEX_MCP_HANDOFF_SEC` 覆写）自动无损软交接为后台任务，彻底避免 Antigravity 宿主 180s 硬超时丢结果。
  - `codex_task_status(job_id, wait_sec=0)` 支持事件驱动零忙等长轮询（上限 140s），并扩展 `_bound_structured_content` 对嵌套 `result.text` / `result.diff_stat` 进行体积裁剪。
  - 修复 5h 额度守卫、账号自动轮换与迟到 `turn/start` 响应的并发竞态；`run_server.py` 拆分快通道 / 软交接通道 / 工作通道，防止长任务或长轮询饿死侧边栏与监控面板，stdin EOF 时优雅唤醒等待者。
- **统一非交互子进程封装与静态门禁（`codex_mcp/proc.py`、`tests/test_proc_and_hygiene.py`）**：
  - `git_audit.py`、`updater.py`、`discovery.py` 全量迁移至 `run_noninteractive()`（强制 `stdin=DEVNULL`、Windows `CREATE_NO_WINDOW`、Git 禁用终端/GCM/AskPass 交互提示、Windows PowerShell AppX 探测强制 UTF-8 输出），并通过静态 AST 门禁防止未来绕过。
- **自动 GitHub Release 工作流（`.github/workflows/release.yml`）**：
  - 推送 `v*` 标签或手动触发时，自动执行全量单测与 UI 产物一致性校验，从 `CHANGELOG.md` 提取对应版本说明（兼容双语及缺失回退）自动发布 GitHub Release。

### 体验优化
- **沙箱安全 `<dialog>` 确认弹窗（`ui/src/shared.ts`、`ui/src/dashboard.ts`）**：替换「清空历史」与「重置服务」两处原生 `window.confirm()`，补充跨重绘持久操作锁、取消后键盘焦点恢复、`aria-labelledby`/`aria-describedby` 无障碍属性，以及禁止原生浏览器弹窗的静态测试门禁。
- **自适应轮询、活跃排序与多任务粘性跟随（`codex_mcp/telemetry.py`、`ui/src/sidebar.ts`、`ui/src/dashboard.ts`）**：活跃任务按最新步骤活动时间排序；侧栏与大盘运行中 `1000ms` 高刷、空闲 `3500ms` 节能、隐藏/卸载自动停表；侧栏多任务并发锁定当前视角防跳动，支持 `并行 i/n ⇄` 稳定循环切换。
- **概览主卡直达中断、动态配额窗口标签与优先级自动排序**：Monitor 概览 Hero 卡片新增主任务直达「中断」按钮与子容器溢出防护；实时配额展示位按官方 `window_minutes` 动态推导窗口标签；修改自动用卡情况/条件优先级（`P1..P9`）时从上到下自动稳定排序。

<details>
<summary>English Release Notes</summary>

### Architecture & Reliability
- **Unified `JobManager` & 140s MCP Soft Timeout Handoff (`codex_mcp/jobs.py`, `codex_mcp/client.py`, `run_server.py`)**:
  - Unified all long-running tools (`codex_ask`, `codex_run_task`, `codex_review`, `codex_generate_image`, `codex_start_task`) under a bounded `JobManager`. Sync calls exceeding 140s (`CODEX_MCP_HANDOFF_SEC`) cleanly hand off to background polling instead of hitting the 180s host MCP timeout.
  - Added event-driven long polling (`wait_sec`, clamped ≤ 140s) to `codex_task_status`, nested `result` size bounding in `_bound_structured_content`, atomic turn admission against 5h quota withdrawal / account rotation / late `turn/start` responses, and separated fast/handoff/work dispatch pools with clean stdin EOF wakeup.
- **Unified Non-Interactive Subprocess Layer & Hygiene Guards (`codex_mcp/proc.py`, `tests/test_proc_and_hygiene.py`)**:
  - Migrated `git_audit.py`, `updater.py`, and `discovery.py` to `run_noninteractive()` (`stdin=DEVNULL`, Windows `CREATE_NO_WINDOW`, non-interactive Git/AskPass env + `-c core.askPass=`, UTF-8 PowerShell AppX output) backed by static AST regression guards.
- **Automated GitHub Release Workflow (`.github/workflows/release.yml`)**:
  - Runs unit tests and UI bundle checks on `v*` tags or manual dispatch, then extracts matching `CHANGELOG.md` notes (with automatic fallback) to create or update the GitHub Release.

### UX & UI Polish
- **Sandboxed `<dialog>` Confirmations (`ui/src/shared.ts`, `ui/src/dashboard.ts`)**: Replaced native `window.confirm()` calls for Clear History and Reset Server with an accessible shared `<dialog>` modal, persistent re-render-safe locks, focus restoration, and a static ban on native modals.
- **Adaptive Polling, Activity Sorting & Sticky Multi-Task Tracking (`codex_mcp/telemetry.py`, `ui/src/sidebar.ts`, `ui/src/dashboard.ts`)**: Sorted `active_calls` by latest activity (`last_activity_mono`), switched polling to adaptive `1000ms` active / `3500ms` idle with teardown/hidden pause, and added sticky tracking plus deterministic `Live i/n ⇄` cycling.
- **Hero Cancel Button, Dynamic Quota Window Labels & Priority Auto-Sort**: Added direct Cancel + overflow hardening to the Monitor Overview hero card, dynamic `window_minutes` labels on live quota displays, and automatic top-to-bottom sorting when editing scenario/condition priorities.

</details>

## [2.4.1] - 2026-12-10

### Improved
- **Eye-Friendly Unified Typography & Palette (`ui/src/shared.ts`, `sidebar.ts`, `dashboard.ts`, `card.ts`)**:
  - Consolidated all panel typography into 6 clean size tokens (`11.5px` floor, eliminating sub-11px micro text) and 4 standard weights (`400`/`500`/`600`/`700`, removing fractional `550`/`650` weights that caused uneven Windows font rendering).
  - Tuned light mode to a warm low-glare neutral paper palette (`#f3f4f0` / `#fbfbfa` / `#1f2933`) and dark mode to low-halation slate (`#12151a` / `#181c23` / `#dce3ec`) with WCAG AA contrast on muted/subtle labels.
  - Upgraded CJK/Latin font stacks (`Segoe UI Variable Text` / `Microsoft YaHei UI` + `Cascadia Code` / `JetBrains Mono`) and fixed mixed monospace CJK rendering on the `思考: <effort>` chip.
- **Cleaner Sidebar Execution Tags & Compact Quota Inputs**:
  - Removed redundant track chips (`对撞`/`直连`) from the sidebar execution sub-panel.
  - Replaced generic `来自其他对话` with the concrete project folder name (`项目: <workspace>`, full path on hover).
  - Placed numeric inputs for **5h Pause Threshold** and **Min Credits Reserve** inline to the right of their labels in both Sidebar and Dashboard for better vertical space efficiency.

## [2.4.0] - 2026-12-09

### Added
- **Multi-Account Pool & Official Browser OAuth (`codex_mcp/account_pool.py`, `codex_mcp/client.py`)**:
  - Top-mounted minimalist **Account Manager** in both **Codex Status** and **Codex Monitor**, displaying per-account 5h/7d quota bars, read-only JWT email/plan badges (zero token exposure), and passive `≈ 已重置` estimation without background polling of inactive accounts.
  - One-click **Add Account** via official `codex login` browser OAuth flow with email deduplication, live authorization status, and clean cancel/timeout handling.
  - Custom `P1..P9` account priority (ties allowed), smart `__best__` picker, and automatic account rotation (60s anti-flap cooldown) when an active account hits the 5h quota guardrail.
- **5h Quota Dynamic Guardrail**: Automatically pauses new Codex invocations when 5h remaining quota reaches `≤ 5%` (configurable), records the official 5h reset timestamp, withdraws queued arrangements back to Antigravity, and resumes automatically once the 5h window resets.
- **Multi-Scenario / Custom-Priority Auto-Use Reset Credit Builder**: Upgraded reset-credit automation to support multiple OR scenarios with multiple AND conditions, custom `P1..P9` priorities (ties allowed), and moved `min_credits_keep` into the auto-use policy section.
- **Tibo (`@thsottiaux`) Reset Monitor (`codex_mcp/tibo_monitor.py`)**: Scans the past 24h of `@thsottiaux` posts every 3 hours for official Codex reset announcements, surfaces a playful `Tibo 说` status pill in the reset-credit bar, and displays last-reset / next-reset insights in the quota drawer.
- **True Live Inline-Module Hot-Reload (`codex_app_health` + `ui/build.mjs`)**: Top-right reload button fetches updated `sidebar.html` chunks via MCP tool calls with `<meta name="codex-ui-hash">` verification and hot-swaps the sidebar in place under Antigravity CSP.
- **Sidebar Console + Execution Sub-Panel Refactor**: Separated top-level `Codex 控制台` header and compact summary bars (`账号` / `额度` / `配置`) from the dedicated **Codex 状态** execution sub-panel with explicit `本对话任务` / `来自其他对话` badges, per-task model & reasoning-effort pills, 12-step numeric progress (`X/12 · Y%`), refined phase copy (`深度推理` / `编辑文件` / `执行命令`), and automatic recovery + manual `复位` for stale `usageLimitExceeded` failures.
- **GitHub Direct Entry**: Added a GitHub icon shortcut in the sidebar header.

### Fixed
- Fixed official `account/rateLimitResetCredit/consume` credit-selection and error-reporting issues.
- Fixed per-conversation `codex_enabled=false` override display and immediate sync via `updateModelContext` + `codex_app_adopt_session`.
- Fixed sidebar full-height layout to eliminate bottom whitespace and double scrollbars.
- Expanded unit test suite to 149 tests (`tests/test_codex_mcp.py`, `tests/test_prefs_and_reset_credit.py`, `tests/test_routing.py`, `tests/test_updater.py`).

## [2.3.1] - 2026-12-04

### Added
- **Two-Track Complexity Routing Architecture (`codex_mcp/routing.py`, Policy `v1`)**: Decoupled **Task Complexity Triage (Track S Simple vs Track C Complex)** from **Execution Strategy (`balanced` vs `codex_first`)** and **Effort Control (Schema v3 3-stage `plan`/`execute`/`review`)** with a single server-side source of truth (`ROUTING_POLICY`) exposed via `codex_list_models`, `codex_app_get_prefs`, and `codex_open_status`:
  - **Option A Unified Simple Fast-Track**: Under both `balanced` and `codex_first`, tasks meeting all 5 Track S gates (single goal, ≤ 2 concrete files, ≤ 80 total insertions+deletions, clear single path, zero contract/architecture changes, low risk) run directly locally on Antigravity with zero dual-plan collision or translation overhead; any complex/multi-goal/high-risk trigger escalates to Track C dual-plan synthesis.
  - **Pre-Execution Scope Gate & Unfiltered Post-Execution `git_audit`**: Added optional `execution_track` (`"direct"` | `"dual_plan"`) to `codex_run_task` / `codex_start_task`, strict concrete-file pre-checks for `"direct"`, unfiltered file/line/delete/rename counting in `codex_mcp/git_audit.py`, and structured `track_audit` escalation (`effective_track="escalated"`, `requires_review=True`) recorded into `codex_mcp/telemetry.py`.
  - **Synced UI, Context Bridge & Governance**: Surfaced live server-driven **Task Complexity Boundary** rules in **Codex Monitor**, track badges (`Direct` / `Dual-Plan` / `Escalated · Review`) in history & **Codex Status**, updated `updateModelContext` payloads, and aligned `examples/rules/codex-orchestrator.md` and `examples/skills/codex-orchestration/SKILL.md`.

## [2.3.0] - 2026-12-03

### Added
- **Per-Conversation Native Isolation & Codex Enable/Disable Switch (`codex_mcp/prefs.py`, `schema_version=3`)**: Cleanly separated **Global Defaults** (Codex Monitor) from **Per-Conversation Overrides** (`session_overrides[session_key]`, snapshotted atomically on first edit and pushed to the owning conversation via Antigravity's native `app.updateModelContext()` + `codex_open_status` `ontoolresult` sync, removing manual project-path pickers). Added `codex_enabled` toggle with backend hard-gating (`CODEX_DISABLED`) across all 5 execution tools and zero-process `list_models` when disabled, plus 3-stage `auto_effort_by_stage` (`plan`/`execute`/`review`) with automatic v1/v2 migration and cross-process file locking.
- **Isolated Read-Only Code Review (`codex_review`)**: Spawns a brand-new read-only Codex thread per review (max 2 rounds), captures both staged and unstaged diffs (preserving `MM` states and untracked previews while skipping symlinks), and parses structured `verdict` / `blockers` / `suggestions` fail-closed.
- **Directory-Whitelist Parallel Write Isolation**: Added `allowed_paths`, `forbidden_paths`, and `task_tier` support to `codex_run_task` / `codex_start_task` with git-root normalized, Windows case-insensitive write locks so Antigravity and Codex can safely edit disjoint directories in parallel.
- **Official Free Reset-Credit Governance**: Integrated OpenAI's official `account/rateLimitResetCredit/consume` RPC via `codex_app_consume_reset_credit` (manual UI 2-step confirm with persisted UUID idempotency key) and `codex_use_reset_credit` (fail-closed 4-condition auto-use policy with `dry_run` preview).
- **Upgraded Sidebar & Monitor UI**:
  - Added compact header pills (5h/7d quota, reset credits, active strategy), inline Quota/Reset-Credit and Model/Orchestration drawers, narrow-pane full text wrapping, and per-project (`cwd`) scope filtering in **Codex Status** (`ui/src/sidebar.ts`).
  - Added a dedicated **Orchestration & Policy** 4th tab to **Codex Monitor** (`ui/src/dashboard.ts`) synced with the same backend preferences and reset-credit RPC.
- **Codex Image Generation Wrapper (`codex_generate_image`)**: Added optional image generation tool with quota-aware fallback hints.
- **Governance Rule & Skill Templates**: Updated `examples/rules/codex-orchestrator.md`, `examples/skills/codex-orchestration/SKILL.md`, and `examples/mcp_config.json` to match the 9-step collaboration workflow and 21-tool surface.
- **Safe Plugin Update Checker & One-Click Fast-Forward Updater (`codex_mcp/updater.py`)**: Added CLI commands (`--check-update`, `--update`), app-only MCP tools (`codex_app_check_update`, `codex_app_apply_update`), a **Plugin Version & Updates** card in **Codex Monitor → System & Threads**, and an opt-in `auto_check_update` toggle (off by default). Automatically blocks overwrites when local uncommitted changes exist and classifies UI vs backend changes to advise when an Antigravity restart is needed.
- **Expanded Test Suite**: Added `tests/test_prefs_and_reset_credit.py`, `tests/test_updater.py`, and governance tests in `tests/test_codex_mcp.py` (53 tests total; all reset-credit tests 100% mocked).

## [2.2.0] - 2026-12-02

### Added
- **7-State Phase-Aware Morphing Particle Orb (36px / 40px)**: Compacted orb dimensions and added distinct physics per execution stage—`idle` (quiet breathing ring), `connecting` (sonar radar ripples), `thinking` (3D neural sphere + synapse pulses), `coding` (dual orbital helix streams), `executing` (kinetic core + amber sparks), `completed` (elastic burst → dotted ring + animated `✓`), and `failed` (damped tremor → coral ring + `×`), with automatic `visibilitychange` background sleep.
- **Unified Linear Icon Library & Micro-Interactions (`ui/src/icons.ts`)**: Added crisp 1.5px linear SVG icons across tabs, KPIs, buttons, and per-`step.kind` checklist items, plus 360° refresh spin, copy-to-checkmark pop-in feedback, glass shimmer progress bars, and hover lift transitions.
- **Upgraded Quota & Chart Visuals**: Added 28px SVG Mini Ring Gauges to the official 5h/weekly quota cards, plus subtle horizontal gridlines and custom frosted-glass hover tooltips to the 7-day activity chart.
- **Activity-Based Idle Timeout Renewal**: Raised default timeouts (`ask=600s`, `run=900s`, `start=1800s`, `CODEX_DEFAULT_TIMEOUT_SEC` override) and automatically extend idle deadlines while Codex emits active events so long-thinking runs are never cut short.

### Improved
- **Zero-Flicker DOM Diffing & Skeletons**: Added signature-based DOM updates to prevent 3s polling from interrupting hover states or animations, plus skeleton loading states and zero-flash dark theme initialization.
- **Input Validation Hardening**: Added strict parameter validation for strings, `timeout_sec`, and `limit` in `run_server.py`.

## [2.1.0] - 2026-11-30

### Added
- **Dedicated Execution-Only Right Sidebar (`codex_open_status` / `ui://codex/sidebar.html`)**: Cleanly separated from the global dashboard—shows only live/recent task progress, 4-state morphing particle orb, step checklist, and changed-file chips with zero clutter.
- **Official 5-Hour & Weekly Codex Quota (`codex_app_quota`)**: Reads live subscription rate limits directly from OpenAI's official `account/rateLimits/read` RPC (60s cache, zero reverse-engineering) and renders remaining percentages, reset countdowns, and free reset credits in the global dashboard.
- **4-State Morphing Particle Orb**: Smoothly transitions between `running` (3D rotating Fibonacci constellation sphere), `completed` (dotted circle ring + animated center checkmark `✓`), `idle` (quiet dotted ring), and `failed` (coral ring + `×`), automatically pausing animation frames when settled.

## [2.0.0] - 2026-11-30

### Added
- **Frosted Graphite UI v2.0**: Clean, Apple/Raycast-inspired minimalist redesign for both the inline Call Card and Codex Monitor dashboard, with automatic Dark/Light host theme sync and CSS Container Query adaptation for narrow Antigravity sidebars (`< 560px`) and wide Bento layouts.
- **Full ZH / EN Bilingual UI Switching**: Instant language toggle in both Call Card and Monitor persisted via `localStorage` with automatic locale detection.
- **Official Protocol Health (`codex_app_health`)**: New app-only MCP tool surfacing live official `codex app-server --stdio` transport verification, auth mode (`ChatGPT Official Session` / `Official API Key`), binary path, zero external proxy guarantee, and UI bundle health directly in the Monitor UI.
- **Modular `codex_mcp/` Package**: Split `codex_client.py` into `discovery.py`, `git_audit.py`, `telemetry.py`, `client.py`, and `__version__.py` while preserving backward-compatible imports and zero external Python dependencies.
- **Enhanced Card & Timeline UX**: Fixed file-chip status badges (`M`/`A`/`D`) with directory/filename separation, added lightweight Markdown rendering for summaries, live step strips in running async cards, single-metric `Calls / Tokens` 7-day chart switcher, "With Files" filter, and JSON export.
- **GitHub Engineering Polish**: Bilingual `README.md` (English) + `README.zh-CN.md` (Chinese), GitHub Actions cross-platform CI matrix, `pyproject.toml`, and issue templates.

### Improved
- **Telemetry Caching & Capacity**: Added `(mtime_ns, size)` in-memory cache to `TelemetryStore` and raised retention capacity to 2,000 records.
- **Unified Versioning**: Single `__version__` source shared across MCP `serverInfo`, Codex `clientInfo`, and `--doctor`.
- **Clean Shutdown**: Automatic cleanup of temporary `codex-mcp-ask-*` directories on exit.

## [1.2.0] - 2026-11-29
- Backend hardening (non-blocking stdio thread pool, per-thread turn locks, 60-line stderr ring buffer, dirty-worktree Git fingerprint audit) and `--doctor` CLI self-check.
- Initial MCP App Call Card and Monitor Dashboard release.
