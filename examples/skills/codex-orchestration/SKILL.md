---
name: codex-orchestration
description: Playbook for Antigravity x local Codex per-conversation & stage-based workflow: session_key binding via updateModelContext, Codex enable/disable switch, Low-model short-circuit, dual-plan synthesis, Efficiency-First vs Codex-First execution, 3-stage effort orchestration (plan/execute/review), and isolated read-only codex_review (max 2 rounds).
---

# codex-orchestration: Antigravity × Codex 对话级隔离与分阶段协作执行规范

本规范用于将 **「每对话独立配置 → 启停开关 & Low 模型短路 → 双模型方案对撞 → 逐条合成拍板 → 转译派活执行 → 读改动跑测试验收 → 独立隔离终审」** 闭环落地到 `antigravity-codex-mcp` 底座。

---

## 1. 对话绑定与三级前置边界（MUST）

1. **识别本对话 `session_key`**：若当前对话上下文中出现右侧 **Codex Status** 附着的 `[Codex Session Config | session_key=<key>]`，则本对话后续调用以下 7 个支持会话键的工具时**必须透传 `session_key="<key>"`**：`codex_list_models`、`codex_ask`、`codex_run_task`、`codex_start_task`、`codex_review`、`codex_generate_image`、`codex_open_status`（注意：`codex_task_status`、`codex_cancel_task`、`codex_manage_threads` 不接受 `session_key`，切勿传入）；未出现则自动继承 **Codex Monitor** 的全局默认配置。
2. **第 1 级 · Codex 启停总开关（`codex_enabled`）**：若本对话或继承的全局配置为 `codex_enabled=false`（不使用 Codex），**严禁调用任何 Codex 执行工具**，全部工作由反重力本地完成（后端 5 个执行工具也会硬拦截返回 `CODEX_DISABLED`）。
3. **第 2 级 · 开启 Codex 前提下的 Low 模型短路**：在 `codex_enabled=true` 前提下，当 Antigravity 当前使用 **Low 模型 / 低思考档位** 时，**自动短路不调用 Codex**，由反重力直接快速完成；仅当用户在本轮消息中**显式指名要求**调用 Codex 时才破例执行。
4. **第 3 级 · 非 Low 档位的强制前置**：每次进入代码修改、功能开发、重构或 Bug 修复任务前，**必须先调用一次** `codex_list_models(session_key=...)` 读取最新生效配置（若已关闭不会拉起 `codex.exe`）。

---

## 2. 两层正交编排与 3 阶段强度矩阵

1. **任务调度策略（`delegation_strategy` · 全局默认 + 对话独立覆盖）**：
   - **`balanced`（效率优先）**：
     - **阶段 1 · 方案共创与对撞（`plan`）**：反重力查代码/查数据/查线上并独立出一份方案；同时调 `codex_ask(session_key=..., cwd=...)` 让 Codex 独立出一份方案；反重力逐条对比合成一份（标清采纳了谁的、没采纳的为什么）交用户拍板。（极简 1–2 行文案/样式微调可跳过双方案对撞。）
     - **阶段 2 · 定接口与分工执行（`execute`）**：用户拍板后，反重力定接口与验收标准——**前端/交互/文案由反重力写，后端/核心逻辑/算法/单测转译派活给 Codex**（可用 `allowed_paths`/`forbidden_paths` 安全并行）。
     - **阶段 3 · 验收与隔离审查（`review`）**：反重力读改动、自己跑测试验收，随后**必须**调用 `codex_review` 做独立隔离终审（最多 2 轮），通过则本地交付。
   - **`codex_first`（Codex 优先）**：
     - **阶段 1 · 方案共创与对撞（`plan`）**：反重力与 `codex_ask` 各自出方案 → 逐条对比合成一份交用户拍板。
     - **阶段 2 · 全量执行交 Codex（`execute`）**：拍板后反重力**严禁直接修改业务代码**，将全部开发/重构/测试执行派给 Codex（预计 <2.5 分钟优先用 `codex_run_task` 同步 1 轮拿回，长任务用 `codex_start_task`）。
     - **阶段 3 · 反重力严格验收与返工**：Codex 完成后，反重力读改动、跑测试验收；不通过则明确列问题让 Codex 同线程返工，通过（按需 `codex_review`）则本地交付。
2. **模型与推理配置（`mode` · 全局默认 + 对话独立覆盖）**：
   - **`auto`（分级编排）**：常规调用省略 `reasoning_effort`，由服务端自动按 3 个工作阶段应用配置：`plan`（`codex_ask`）、`execute`（`codex_run_task`/`start_task`）、`review`（`codex_review`）。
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
- 方案：`已完成方案对撞（codex_ask，gpt-6.2-sol / medium，thread：<id>）`
- 编码：`已委派 Codex（gpt-6.2-sol / high，thread：<id>，scope：codex_mcp/）完成后端实现...`
- 终审：`已完成独立终审（codex_review，第 1/2 轮，gpt-6.2-sol / medium，结论：PASS，挡上线 0 / 建议 2）`
- 若返回包含 `quota_warning`，主动提示用户当前 5h 额度剩余百分比。
