---
name: codex-profile
description: >-
  Create, customize, edit, activate, or delete three-stage Domain Profiles in
  AGY-Codex Hub aligned with Neon + Astra model strengths (Stage 1: Design &
  Architecture — AGY drafts/locks spec + Codex read-only audit; Stage 2: Core
  Development — spec-constrained coding; Stage 3: Verification & Review —
  dual-track review with silent non-blocking pass). Supports 2 default creation
  modes (adapt an existing 3-stage profile template, or distill from
  methodology/notes). Triggered via `/codex-profile` (from chat or from the
  AGY-Codex Dashboard / Status sidebar "+ Custom Profile" button).
---

# `/codex-profile`：自定义领域协同画像创建与管理工具

本技能是 `AGY-Codex Hub` 统一的 **「领域协同画像（Domain Profile）」** 工作台，基于经过实战验证的 **Neon + Astra 三阶段协同框架**，帮助你创建、微调、切换和管理自定义领域画像：
- **阶段 01 · 设计与架构**：`AGY` 推荐模型负责大局观初稿与定稿锁边界 + `Codex` 只读审核堵漏洞（绝不让 Astra 写冗长初稿）；
- **阶段 02 · 核心开发**：按领域归属独立实施（代码/脚本交 `Codex` 受定稿约束防膨胀；长文/综合方案由 `AGY` 主笔、`Codex` 辅助核验）；
- **阶段 03 · 验收与审查**：`AGY` ∥ `Codex` 双路并行全局验收（后台默认强制「无阻塞 Bug 即放行」，无需在 UI 额外声明）。

---

## 0. 入口路由判断

根据用户输入自动分流：
- **分支 A · 列表 / 管理指令**：
  - `/codex-profile list` → 调用 `agy-codex-profiles(action="list", session_key="<conversation-id>")`，以简洁表格列出所有内置与自定义画像（名称、ID、阶段一/二模型档位、是否当前默认）。
  - `/codex-profile auto` → 调用 `agy-codex-profiles(action="activate", profile_id="auto", session_key="<conversation-id>")` 恢复自动匹配。
  - `/codex-profile delete <名称或ID>` → 先确认名称，再调用 `agy-codex-profiles(action="delete", query="<名称或ID>", session_key="<conversation-id>")`（内置 6 套不可删）。
  - `/codex-profile edit <名称或ID> [修改要求]` → 先调用 `agy-codex-profiles(action="get", query="<名称或ID>")` 读取原自定义画像，按修改要求更新并经用户确认后保存。
- **分支 B · 切换激活已有画像（`/codex-profile <已有画像名或ID> [可选任务]`）**：
  - 当参数很短且不包含创建/方法论描述时，先调用 `agy-codex-profiles(action="list", session_key="<conversation-id>")` 检查是否命中已有画像。
  - 若命中：调用 `agy-codex-open-status(session_key="<conversation-id>", enable_codex=true)` + `agy-codex-profiles(action="activate", query="<名称或ID>", scope="session", enable_codex=true, session_key="<conversation-id>")`；若附带任务则立即调用 `codex-route` 按该画像两阶段推进。
- **分支 C · 创建新自定义领域画像（默认分支）**：
  - 当用户发送空 `/codex-profile`、通过侧边栏「+ 加画像」在消息上下文中附带了 `/codex-profile` 胶囊，或粘贴了场景描述、方法论、规范时，执行下方 **第 1 节「两选一创建流程」**。
  - 若用户在 `/codex-profile` 后（或随侧边栏 `/codex-profile` 胶囊一起）直接附带了目标领域、参考蓝本、方法论、截图或定制要求，**直接吸收用户补充内容**，调用 `agy-codex-profiles(action="list", session_key="<conversation-id>")` 后跳过多余的 2 选 1 追问，直接生成对齐三阶段契约的画像草案供用户一次性确认保存；仅当用户未提供具体方向时，再弹出 2 选 1 引导。

---

## 1. 创建自定义领域画像（默认 2 种生成方式）

### 步骤 1.0：轻量探现状 & 选择生成方式（2 选 1）
1. 调用 `agy-codex-profiles(action="list", session_key="<conversation-id>")` 获取当前 6 套内置画像及已有自定义画像。
2. 若用户（或中控台面板传来的指令）尚未指明生成方式，调用 `ask_question` 提供以下 **2 种默认生成方式**：
   1. **方式 1 · 基于标准两阶段画像模板微调（Recommended）**：从内置 6 套两阶段画像（如 `software_engineering` 一波流基准、`deep_debugging`、`research_writing`、`data_ai_automation`、`security_audit`、`general_auto`）选一套最接近的蓝本，直接微调名称、匹配关键词/文件后缀、阶段一/二模型档位与阻断红线。
   2. **方式 2 · 从方法论 / 场景描述自动提炼创建**：粘贴一段行业工作流、规范或口述场景，自动按 **Neon + Astra 模型特性** 提炼并严格对齐插件原生两阶段画像 Schema。

### 步骤 1.1：按 Neon + Astra 模型特性构建画像草案（MUST 对齐插件契约）
无论方式 1 还是方式 2，生成的自定义画像必须满足以下统一规范：
1. **标识与自动匹配信号**：
   - `id`（`^[a-z0-9][a-z0-9_-]{1,47}$`，不得与内置 6 套重名）、`name`、`name_zh`、`description`、`description_zh`；
   - `match_signals`：`keywords`（中英文高区分度关键词）与 `file_patterns`（如 `*.tsx`, `*.sql`, `*.ipynb`），让「自动匹配（推荐）」能准确命中该画像。
2. **三阶段模型与任务配置（`two_stage_workflow`）**：
   - **推荐 AGY 模型与思考强度**：通过 `design.agy_model`（如 `"Gemini Neon (High)"` 或 `"Gemini Neon (Medium)"`）统一表达推荐模型与思考强度（主对话在前端顶部作单一推荐提示；子代理/新对话自动沿用）。
   - **阶段 01 · 设计与架构（`design`）**：
     - `title_zh`/`title_en`、`draft_task_zh`/`draft_task_en`（AGY 职责定位）、`audit_task_zh`/`audit_task_en`、`codex_model`（默认 `"gpt-6.3-astra"`）、`codex_effort`（常规 `"high"`，高风险安全类 `"xhigh"`，轻量分析 `"medium"`）。
   - **阶段 02 · 核心开发（`delivery` 开发段）**：
     - `develop_title_zh`/`develop_title_en`、`execute_task_zh`/`execute_task_en`、`execute_owner`（核心编码/脚本/修复选 `"codex"`；长文写作/开放分析选 `"antigravity"`；混合选 `"hybrid"`）；
     - `codex_model`（默认 `"gpt-6.3-astra"`）、`codex_effort`（**编码默认 `"high"`，避免上 `xhigh/max` 导致过慢与代码膨胀**）。
   - **阶段 03 · 验收与审查（`delivery` 验收段）**：
     - `verify_title_zh`/`verify_title_en`、`review_task_zh`/`review_task_en`、`review_agy_model`、`review_codex_model`（默认 `"gpt-6.3-astra"`）、`review_codex_effort`（关键功能/重构默认 `"xhigh"`，常规数据/通用用 `"high"`）、`non_blocking_pass: true`。
   - **后台静默双纪律**：填写贴合该领域的 `anti_bloat_directive` 与 `review_gate_directive`，由后台默认注入，保持前端简洁无干扰。
3. **能力分工、风控与阻断标准**：
   - `capability_split`（`antigravity_owns` / `codex_owns`）、`default_pattern`（`spec_split_parallel` | `adversarial_codesign` | `producer_critic` | `wave_dag`）、`risk_floor`（`low` | `medium` | `high`）、`risk_rules`（`always_escalate_signals`、`simple_max_files`、`simple_max_lines`）；
   - `verification`：`mode`（`code_diff` | `repro_test` | `artifact_rubric` | `threat_model`）、`reviewer_role`（`skeptic` | `security_redteam` | `peer_reviewer` | `verifier_test_author` | `architecture_critic`）、`required_evidence`、`blocker_rubric`（3–6 条具体可判定的阻断红线）。

### 步骤 1.2：展示清晰预览并一次性确认
在落盘前向用户展示简洁清晰的预览：
- 画像名 / `id` / 自动匹配信号（关键词 + 文件后缀）
- 两阶段任务与模型表（阶段一 AGY 初稿定稿 + Codex 只读审核；阶段二 实施主体与模型 + AGY ∥ Codex 两路验收）
- 领域阻断红线（`blocker_rubric`）与反膨胀/放行纪律

随后用 `ask_question` 一次性确认保存与生效范围：
- `保存并保持「自动匹配」开启 (Recommended)`（新画像会自动参与关键词/文件匹配）
- `保存并在当前对话锁定启用该画像`
- `保存并设为全局默认画像`
- `继续微调配置`

### 步骤 1.3：落盘保存
调用 `agy-codex-profiles(action="save", profile={...}, session_key="<conversation-id>")` 落盘；如用户选择锁定启用，则再调用 `agy-codex-profiles(action="activate", profile_id="<id>", scope="session"|"global", ...)`。
保存后提示用户：新画像已同步出现在 **AGY-Codex 中控台「编排与策略」** 与 **右侧边栏「模型调度」** 的领域协同画像下拉与两阶段模型面板中，可随时微调模型或删除。

---

## 2. 边界约束
- 禁止自动 `git push` / 远程发布由全局规则统一强制兜底，画像内无需重复声明。
- 不可覆盖内置 6 套画像 ID；若要微调内置画像的模型/档位，直接通过面板下拉覆盖（`profile_model_overrides`）或另存为新自定义画像 ID。
