---
name: codex-orchestration
description: Playbook for Antigravity x local Codex stage-based & per-project workflow: mandatory codex_list_models(cwd) preflight, dual-plan synthesis, Efficiency-First vs Codex-First execution, 3-stage effort orchestration (plan/execute/review), directory-whitelist parallelism, and isolated read-only codex_review (max 2 rounds).
---

# codex-orchestration: Antigravity × Codex 分阶段与按项目协作执行规范

本规范用于将 **「双模型方案对撞 → 逐条合成拍板 → 转译派活执行 → 读改动跑测试验收 → 独立隔离终审」** 闭环落地到 `antigravity-codex-mcp` 底座，支持每个项目窗口独立配置策略与推理强度。

---

## 1. 强制前置检查（MUST）

每次进入代码修改、功能开发、重构或 Bug 修复任务前，**必须先调用一次**：
`codex_list_models(cwd="<当前项目根目录>")`
读取该项目的生效 `user_prefs`（含 `prefs_scope`、`delegation_strategy`、`mode`、`auto_effort_by_stage`、`orchestration_note`）。切换不同项目时必须重新读取，严禁沿用上一个项目的策略。

---

## 2. 两层正交编排与 3 阶段强度矩阵

1. **任务调度策略（`delegation_strategy` · 按项目独立）**：
   - **`balanced`（效率优先）**：
     - **阶段 1 · 方案共创与对撞（`plan`）**：反重力理解需求、查代码/查数据/查线上并独立出一份方案；同时调 `codex_ask(cwd=...)` 让 Codex 独立出一份方案；反重力逐条对比合成一份（标清采纳了谁的、没采纳的为什么）交用户拍板。（极简 1–2 行文案/样式微调可跳过双方案对撞。）
     - **阶段 2 · 定接口与分工执行（`execute`）**：用户拍板后，反重力定接口与验收标准——**前端/交互/文案由反重力写，后端/核心逻辑/算法/单测转译派活给 Codex**（可用 `allowed_paths`/`forbidden_paths` 安全并行）。
     - **阶段 3 · 验收与隔离审查（`review`）**：反重力读改动、自己跑测试验收，随后**必须**调用 `codex_review` 做独立隔离终审（最多 2 轮），通过则交付。
   - **`codex_first`（Codex 优先）**：
     - **阶段 1 · 方案共创与对撞（`plan`）**：反重力查代码/查数据/查线上出方案 + 调 `codex_ask(cwd=...)` 让 Codex 出方案 → 逐条对比合成一份交用户拍板。
     - **阶段 2 · 全量执行交 Codex（`execute`）**：拍板后反重力**严禁直接修改业务代码**，将全部开发/重构/测试执行派给 Codex（预计 <2.5 分钟优先用 `codex_run_task` 同步 1 轮拿回，长任务用 `codex_start_task`）。
     - **阶段 3 · 反重力严格验收与返工**：Codex 完成后，反重力读改动、跑测试验收；不通过则明确列问题让 Codex 同线程返工，通过（按需 `codex_review`）则交付。
2. **模型与推理配置（`mode` · 按项目独立）**：
   - **`auto`（分级编排）**：常规调用省略 `reasoning_effort`，由服务端自动按 3 个工作阶段应用项目配置：
     - `plan`（方案设计）→ `codex_ask`（默认 `medium`）
     - `execute`（代码执行）→ `codex_run_task` / `codex_start_task`（默认 `high`）
     - `review`（独立终审）→ `codex_review`（默认 `medium`，优先使用 `auto_review_model`）
   - **`manual`（固定模型）**：由服务端自动强制使用用户指定的 `manual_model` 与 `manual_reasoning_effort`。

---

## 3. 五要素结构化 Task Brief（不要倾倒对话全文）

给 Codex 派工时，Prompt 必须精炼包含以下 5 项：
- **目标**：唯一核心交付物（做什么行为/修什么 Bug）。
- **范围**：允许读写的路径（与 `allowed_paths` 对齐）及禁止触碰区域（与 `forbidden_paths` 对齐）。
- **约束**：已锁定的接口契约、代码规范、不顺手加功能、不提交推送。
- **验收**：可逐条检查的边界条件与交付前自测命令。
- **停止条件**：当任务事实与现有代码不符、关键信息缺失或必须越界修改时，**立即停止并回报缺失项，严禁擅自脑补**。

---

## 4. 强制模型与配额可见性汇报

每次调用 Codex 后，回复中必须明确标出工具返回的实际模型、思考强度与关键状态，例如：
- 方案：`已完成方案对撞（codex_ask，gpt-6.2-sol / medium，thread：<id>）`
- 编码：`已委派 Codex（gpt-6.2-sol / high，thread：<id>，scope：codex_mcp/）完成后端实现...`
- 终审：`已完成独立终审（codex_review，第 1/2 轮，gpt-6.2-sol / medium，结论：PASS，挡上线 0 / 建议 2）`
- 若返回包含 `quota_warning`，主动提示用户当前 5h 额度剩余百分比。
