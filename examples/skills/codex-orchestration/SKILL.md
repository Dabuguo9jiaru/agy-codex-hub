---
name: codex-orchestration
description: Playbook for Antigravity (Gemini 4 Neon) x local Codex (gpt-6.2-sol) 9-step workflow: 3-tier Plus-quota routing, directory-whitelist parallelism, 5-part Task Brief, isolated read-only codex_review (max 2 rounds), and on-demand image generation.
---

# codex-orchestration: Antigravity × Codex 9 步分工与额度保护执行规范

本规范用于将「需求澄清 → 框架拍板 → 分工实现 → 独立终审 → 人话交付」9 步流程落地到 `antigravity-codex-mcp` 底座，在保护 **Codex Plus 5 小时额度** 的前提下实现高质量协同。

---

## 1. 两层正交编排与五档思考强度矩阵

先通过 `codex_list_models` 读取 `user_prefs`，严格遵守用户的两层配置：
1. **父级 · 派工策略（`delegation_strategy`）**：
   - **`balanced`（均衡省额，默认）**：简单任务纯 Gemini，中等任务 Gemini 实现 + 按需 `codex_review`，复杂任务走 9 步分工 + 独立终审。
   - **`codex_first`（Codex 优先，清闲置额度）**：反重力专注把口语需求转译成结构化方案、与用户确认后，**无论简单/中等/复杂代码任务全部交给 Codex 执行**（传 `task_tier="simple"|"medium"|"complex"` 走五档编排；预计 <2.5 分钟优先用 `codex_run_task` 同步 1 轮拿回以省反重力额度，超长任务才用 `codex_start_task` 并 60–90 秒低频轮询）。
2. **子级 · 模型与思考强度控制（`mode`）**：
   - **`auto`（自动编排）**：遵循用户自定义的 `auto_primary_model`、`auto_review_model`、五档 `auto_effort_by_tier`（`simple_task` / `medium_task` / `complex_task` / `medium_review` / `complex_review`）、`block_high_cost_models` 与 `orchestration_note`。
   - **`manual`（手动锁定）**：由服务端自动强制使用用户锁定的 `manual_model` 与 `manual_reasoning_effort`。

| 任务级别 | 判定标准 | 主导执行方 | Codex 介入方式 | 模型与 `reasoning_effort` |
| :--- | :--- | :--- | :--- | :--- |
| **简单任务** | 1–2 文件小改、文案/配置调整、依赖浏览器/IDE 调试 | **Gemini 4 Neon** | **不调用 Codex**（0 额度消耗） | — |
| **中等任务** | 单模块功能、中等复杂度前端/脚本、局部重构 | **Gemini 4 Neon** | 完成后按需调用 `codex_review`（传 `paths` 聚焦改动模块） | `gpt-6.2-sol` + `low` / `medium` |
| **复杂任务** | 跨前后端、复杂业务/算法/并发、多文件重构、完整单测套件 | **9 步完整分工** | `codex_run_task` / `codex_start_task` 实现后端/核心 + `codex_review` 全量独立终审 | `gpt-6.2-sol` + 按难度选 `medium` / `high` / `xhigh` |

---

## 2. 复杂任务 9 步闭环（对照流程图）

1. **步骤 1–2（提需求 → 理需求）**：把用户大白话整理为「必做项 / 以后做 / 待确认」。
2. **步骤 3（按需出参考图，虚线支路）**：需要视觉参考时，优先用 Antigravity 内置 `image-generator`（不占 Codex 5h 额度），或按需调 `codex_generate_image(purpose="reference")`。
3. **步骤 4–5（搭框架·定验收标准 → 拍板后开工）**：明确模块边界、锁定接口契约（输入/输出/错误码）、写清可逐条核验的验收标准，**等用户拍板后再开工**。
4. **步骤 6（分工实现 + 目录白名单隔离并行）**：
   - Gemini 4 Neon 负责文案、前端与集成；Codex 负责后端逻辑、数据、算法与测试。
   - **有限并行条件**：使用 `codex_start_task` 在后台跑后端时，**必须**显式传入互不重叠的 `allowed_paths`（如 `["backend/"]`）与 `forbidden_paths`（如 `["frontend/"]`），此时 Gemini 可同步修改 `frontend/`；`git_audit` 会按白名单精准统计 Codex 改动并拦截越界。
   - 若无法划清独立目录，则使用 `codex_run_task` 串行执行。
   - **本地验收与同线程返工（最多 2 轮）**：Codex 完成后检查 `changed_files` / `scope_violations` / `diff_stat` 并跑本地测试；失败时用**同一个 `thread_id`** 传回报错修复，最多 2 轮。
5. **步骤 7（独立终审·最多两轮 + 按需配图）**：
   - 本地测试通过后，调用 **`codex_review`**（强制新会话 + `read-only` + 自动收集 diff 与未跟踪文件），将步骤 4 锁定的验收标准传入 `acceptance_criteria`。
   - 复杂任务不传 `paths` 统一终审前后端全量改动；中等任务可传 `paths` 仅审对应模块。
   - **只修 `blockers`（【挡上线】）**，`suggestions`（【建议】）单列不扩范围；最多 **2 轮**（`review_round=1, 2`），仍不通过则停止自动重试，交回用户决策。
   - 如需正式配图，按需走 Antigravity `image-generator` 或 `codex_generate_image(purpose="illustration")`。
6. **步骤 8–9（交付·用人话汇报 → 人工验收）**：用通俗中文汇报可见变化、实跑测试结果、终审结论（含模型/思考强度）、剩余风险与建议项，交由人工最终验收。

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
- 编码：`已委派 Codex（gpt-6.2-sol / high，thread：<id>，scope：backend/）完成后端实现...`
- 终审：`已完成独立终审（codex_review，第 1/2 轮，gpt-6.2-sol / medium，结论：PASS，挡上线 0 / 建议 2）`
- 若返回包含 `quota_warning`，主动提示用户当前 5h 额度剩余百分比。
