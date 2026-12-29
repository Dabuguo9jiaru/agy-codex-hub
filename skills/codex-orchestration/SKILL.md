---
name: codex-orchestration
description: >-
  Playbook for Antigravity x local Codex Orchestration v3 (Schema v4): permanent
  session_key binding, codex-route deterministic capability router, 6 built-in +
  custom declarative Domain Profiles, Quota-Elastic effort scaling, Objective
  Context Pack, Blind Plan v2 + Red/Blue Cross-Exam, Contract-First Wave DAG
  parallel dispatch, Evidence-Backed code & non-code reviews, Decision Diff
  Cards, and Closed-Loop Playbooks.
---

# codex-orchestration: Antigravity × Codex Orchestration v3 全领域双脑协同规范

本规范取代旧版前后端二元切分（`balanced` / `codex_first`），落地 **「`codex-route` 能力画像路由 + 配额弹性预算 → 客观事实包消冷启动 → 盲测双案 + 红蓝互质 + 决策分歧卡 → 契约锁定与 Wave DAG 并行攻坚 → 实证全领域交叉终审 → 闭环 Playbook 进化」** 全栈闭环。

---

## 1. 会话隔离与入口门控（MUST）

1. **永久主键绑定（`session_key` = `Conversation ID`）**：
   - 必须向以下 **13 个会话工具**透传 `session_key="<conversation-id>"`：`codex-route`、`codex-list-models`、`codex-ask`、`codex-run-task`、`codex-start-task`、`codex-dispatch-wave`、`codex-review`、`codex-generate-image`、`agy-codex-open-status`、`agy-codex-resolve-quota-decision`、`agy-codex-build-decision-card`、`agy-codex-profiles`、`agy-codex-agents`。（严禁传给 `codex-task-status`、`codex-wave-status`、`codex-cancel-task`、`codex-manage-threads`。）
   - 若上下文存在临时 `conv-*` 会话键，优先调用一次 `agy-codex-open-status(session_key="<conversation-id>", adopt_session_key="<conv-...>")` 完成原子迁移。
2. **开关真源与四级优先级 / Low 短路**：
   - `codex_enabled` 以 `codex-mcp-dev-prefs.json`（全局开关 + 单对话覆写）为唯一真源，严格按以下 **四级优先级** 裁定：
     1. **本轮手动 `conv-*` 临时便利贴**：先调用 `agy-codex-open-status(session_key="<conversation-id>", adopt_session_key="<conv-...>")` 完成迁移，以返回的有效偏好为准（高于同轮 `source=hook` 提示）；
     2. **`PreInvocation` Hook（`source=hook`）**：`[Codex Session Config | source=hook | session_key=<conversation-id> | ...]` 代表本轮开始时的磁盘真源快照，**严格高于**同轮或更早的永久会话侧边栏贴片（保留侧边栏附带的配额告警行）；
     3. **侧边栏永久会话贴片**：未出现更优先的 `source=hook` 快照时，采用永久会话 `[Codex Session Config]`；
     4. **尚未出现任何配置标记**：非琐碎任务**严禁盲猜关闭**，先调一次 `<5ms`、零启动的 `codex-route(session_key="<conversation-id>", ...)` 查明真实 `codex_enabled` 与路由。
   - 确认有效 `codex_enabled=false`（或反重力处于 Low 档位且用户未显式点名调用）时严禁调用任何 Codex 执行工具。
   - 双侧配额护栏与耗尽处置严格遵循工具返回的 `quota_disposition` / `agy_quota_disposition`（`retry_on_rotated_account` / `wait_rotation` / `handback_local` / `wait_for_reset` / `ask_user_choice` / `switch_secondary_pool`）。

---

## 2. L1 · 确定性能力路由与领域画像（`codex-route`）

在任何非琐碎任务开工前，先调一次 **`codex-route`**（纯本地 Python `<5ms`，绝不拉起 `codex.exe`）：

```json
{
  "session_key": "<conversation-id>",
  "cwd": "<workspace>",
  "task_summary": "一句话概括目标任务",
  "target_paths": ["可选受影响路径"],
  "estimated_files": 4,
  "estimated_lines": 200,
  "subtask_count": 3,
  "risk_level": "medium",
  "risk_signals": ["public_contract"]
}
```

### 6 大内置领域画像 + 自定义 JSON 扩展
- `software_engineering`：全栈/重构/接口/MCP/插件（默认 `spec_split_parallel`，`code_diff` 审查）
- `deep_debugging`：疑难 Bug/竞态/性能瓶颈/根因分析（默认 `adversarial_codesign`，`repro_test` 审查）
- `research_writing`：双 AI 学术科研与论文写作（推荐 AGY `Gemini Carbon (High)` 负责「策划·写作·改稿」，下发实验工程书与验收标准并复核回执；Codex 负责「执行·核查·审稿」，按工程书执行实验与防泄露自检、技术审核/数据合规检验与 Reviewer #2 审稿；原生 MCP 自动传递 `contract_lock`/`evidence`/`artifact_paths` 无需手动复制提示词，严禁擅自加码防御性实验或把论文改成实验报告）
- `data_ai_automation`：数据流水线/AI 评测/自动化脚本（默认 `spec_split_parallel`，指标与边界实证）
- `security_audit`：安全审计/鉴权/计费/红蓝对抗（风险下限 `high`，`threat_model` 红队审查）
- `general_auto`：开放式规划/产品与策略分析（默认 `producer_critic`，`artifact_rubric`）
- **自定义领域画像（`/codex-profile`）**：通过 `/codex-profile` Skill 或面板「+ 自定义画像」基于 Neon+Astra 两阶段特性新增/编辑自定义领域画像，与内置 6 套画像享有同等自动匹配、两阶段模型面板微调（`profile_model_overrides`）与审查权重。
- **验收与协同深度（`collaboration_intensity`）**：正交控制省额与严苛度——`light`（轻量极速，仅 AGY 本地验收，跳过第二路 Codex 终审）、`standard`（标准协同，关键改动开两路验收）、`strict`（严苛双审，强制设计只读审核 + 两路并行终审）；绝不破坏各画像的 Neon 初稿定稿 / Astra 核心编码铁律。
- **双系统纪律与 AGY 混合模型策略**：`codex-run-task` / `codex-start-task` 自动附带「受定稿边界约束·防过度防御膨胀」纪律，`codex-review` 自动附带「无阻塞 Bug 即放行」纪律；画像配置的 AGY 模型在主对话作为推荐与低档偏离提示，在拉起子代理/新对话时按配置自动选用。

### 5 种协同范式与配额弹性
- **`solo_fast`**：简单低风险单目标，反重力本地极速直做（零 Codex 往返）。
- **`spec_split_parallel`**：先锁接口契约，再按双模型能力互补安全并行（AGY 负责多模态/浏览器/UI/集成，Codex 负责深度逻辑/算法/单测）。
- **`adversarial_codesign`**：无倾向事实包 + 盲测双案 A∥B + 可选 1 轮红蓝互质 + 决策分歧卡拍板 + 执行 + 交叉终审。
- **`producer_critic`**：异构“生成-对抗挑刺”闭环（A 产出，B 依据领域 Rubric 挑刺或写反例测试），天然适配论文/RFC/分析与轻量省额模式。
- **`wave_dag`**：多子任务（≥2 独立交付物）先锁 `contract_lock`，通过 `codex-dispatch-wave` 一次性扇出并发波次。
- **配额弹性**：默认关闭；开启后 `effort_budget.efforts` 结合实时 5h/周配额水位（Green/Amber/Red）与历史 Playbook 首轮通过率自动给出各阶段建议 Effort。

---

## 3. L2 · 事实包、盲测 v2、红蓝互质、波次并行与实证终审

1. **无倾向客观事实包（`context_pack`）**：
   - 调用 `codex-ask` / `codex-run-task` / `codex-start-task` / `codex-dispatch-wave` 前，用 `agy-fast` 预采集纯中性事实填入 `context_pack`：`repo_topology`、`symbol_signatures`、`failing_logs`、`existing_contracts`、`non_code_sources`、`measured_metrics`，切掉 60%+ Codex 冷启动探索耗时与额度。
2. **盲测双案 v2 + 1 轮红蓝互质（`cross_exam`）**：
   - 盲测：`codex-ask(mode="blind_plan", user_request=<用户原话>, context_paths=[...], context_pack=..., constraints=[...], profile_id=...)`。用户原话可自然包含技术词（不再误杀），但 `constraints` 与 `context_pack` 严禁夹带方案 A 倾向。
   - 若 Plan A 与 Plan B 存在实质分歧：只提取 1–6 个核心分歧点，调 `codex-ask(mode="cross_exam", dispute_points=[...], consensus_summary=...)` 产出结构化反方风险与混合建议，避免 AGY 选手兼裁判。
3. **契约并行波次（`codex-dispatch-wave` + `codex-wave-status`）**：
   - 传入冻结的 `contract_lock` 与 1–6 个带 `allowed_paths`（同波次写入路径必须互斥，服务端事前硬校验防冲突）和 `depends_on`（自动拓扑分层防环）的子任务；单次调用并发推进，单次 `codex-wave-status(wave_id=..., wait_sec=...)` 回收汇总改动与分片 `git_audit`（支持 `cancel=true` 一键取消整波）。
4. **实证全领域终审（`codex-review` v3）**：
   - 代码项目用 `review_mode="code_diff"`（服务端按核心源码 > 测试/文档 > 锁文件/构建产物智能分权配额，不再被 24KB 截断挤占）；
   - 非代码/非 Git 项目（论文、RFC、调研报告、数据产物）用 `review_mode="artifact_rubric"` + `artifact_paths` / `artifact_text`；
   - 必须附带 `profile_id`、`producer_model`（记录跨模型异源验证）与 `evidence` 实证包（`tests_run`、`test_output`、`typecheck`、`repro_log`、`metrics_summary`、`threat_checks`、`sources_or_citations`）。最多 2 轮。

---

## 4. L3 · 决策分歧卡与闭环记忆

- **前置歧义门控**：`needs_ambiguity_gate=true` 时，先用 `ask_question` 向用户收敛 1–3 个不可逆分叉再启动双模型。
- **决策分歧卡（`agy-codex-build-decision-card`）**：将双模型共识折叠为 1 行，把不可逆分歧排在最前，融合 `cross_exam` 反方风险，一键生成可读 Markdown 卡片与可直接喂给 `ask_question` 的精炼选项，让用户 10 秒拍板。
- **闭环进化**：每次终审的 `verdict`、`blocker_categories` 与 `first_pass_rate` 会自动反哺 `codex-route` 的 `playbook_hints`（首轮通过率偏低时自动抬升 Review Effort 并强制要求对抗验证测试）。

---

## 5. 人工验收与推送红线（MUST）

- 任何自主度档位（含 `autopilot`）下，完成本地实现、实证自测与终审后，**必须停留在本地向用户汇报并等待人工验收**；
- **严禁自动执行 `git push` 或推送至 GitHub / 任何远程仓库**，仅在用户明确指令后才可执行推送。
- 每次调用 Codex 后汇报实际 `profile_id`、`collaboration_pattern`、`model`、`reasoning_effort`、`thread_id`/`wave_id`、终审 `verdict` 与阻断数。
