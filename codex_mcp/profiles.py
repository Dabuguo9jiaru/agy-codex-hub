"""Declarative domain profiles for universal and specialized AGY x Codex orchestration."""

from __future__ import annotations

from copy import deepcopy
import fnmatch
import json
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any


PROFILE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
NO_PROFILE_ID = "none"
RESERVED_PROFILE_IDS = frozenset({"auto", NO_PROFILE_ID})
COLLABORATION_PATTERNS = (
    "solo_fast",
    "spec_split_parallel",
    "adversarial_codesign",
    "producer_critic",
    "wave_dag",
)
VERIFICATION_MODES = ("code_diff", "repro_test", "artifact_rubric", "threat_model")
REVIEWER_ROLES = (
    "skeptic",
    "security_redteam",
    "peer_reviewer",
    "verifier_test_author",
    "architecture_critic",
)
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")
RISK_LEVELS = ("low", "medium", "high")
EXECUTE_OWNERS = ("codex", "antigravity", "hybrid")
AGY_RECOMMENDED_MODELS = (
    "Gemini Neon (XHigh)",
    "Gemini Neon (High)",
    "Gemini Neon (Medium)",
    "Gemini Neon (Low)",
    "Gemini Helium (High)",
    "Gemini Helium (Medium)",
    "Gemini Helium (Low)",
    "Gemini Carbon (High)",
    "Orchestrator (Neon)",
    "Claude Opus 5.5",
)
DEFAULT_AGY_MODEL = "Gemini Neon (High)"
DEFAULT_CODEX_STAGE_MODEL = "gpt-6.3-astra"
DEFAULT_ANTI_BLOAT_DIRECTIVE = (
    "严格遵守已锁定定稿边界，拒绝画蛇添足的防御性样板代码、冗余兜底分支与未请求的抽象封装，保持改动极简聚焦。"
)
DEFAULT_REVIEW_GATE_DIRECTIVE = (
    "无阻塞 Bug 即放行——仅对阻塞级 Bug、契约破坏、数据/安全风险判 Fail，禁止因无关紧要的边界条件或风格偏好阻断放行。"
)
PROFILE_MODEL_OVERRIDE_KEYS = (
    "design_agy_model",
    "design_codex_model",
    "design_codex_effort",
    "execute_codex_model",
    "execute_codex_effort",
    "review_agy_model",
    "review_codex_model",
    "review_codex_effort",
)


def parse_agy_recommendation(agy_model: str | None) -> dict[str, str]:
    """Split a recommended AGY model string like 'Gemini Neon (High)' into model + thinking effort."""
    raw = (agy_model or DEFAULT_AGY_MODEL).strip() or DEFAULT_AGY_MODEL
    match = re.match(r"^(.*?)\s*\((High|Medium|Low|XHigh|Max|Minimal)\)\s*$", raw, re.IGNORECASE)
    if match:
        effort_norm = match.group(2).capitalize()
        if effort_norm.lower() == "xhigh":
            effort_norm = "XHigh"
        return {"raw": raw, "model": match.group(1).strip(), "effort": effort_norm}
    return {"raw": raw, "model": raw, "effort": "High"}


SUBAGENT_SUPPORTED_AGY_MODELS: tuple[str, ...] = (
    "flash_lite",
    "flash",
    "pro",
    "Gemini Neon (XHigh)",
    "Gemini Neon (High)",
    "Gemini Neon (Medium)",
    "Gemini Neon (Low)",
    "Gemini Carbon (High)",
    "Gemini Carbon (Medium)",
    "Gemini Carbon (Low)",
    "Gemini Helium (XHigh)",
    "Gemini Helium (High)",
    "Gemini Helium (Medium)",
    "Gemini Helium (Low)",
    "Gemini Hydrogen (XHigh)",
    "Gemini Hydrogen (High)",
    "Gemini Hydrogen (Medium)",
    "Gemini Hydrogen (Low)",
    "Orchestrator (Neon)",
    "Orchestrator (Carbon)",
)
_SUBAGENT_MODEL_CANONICAL: dict[str, str] = {
    re.sub(r"\s+", " ", item).strip().lower(): item for item in SUBAGENT_SUPPORTED_AGY_MODELS
}


def resolve_subagent_agy_model(agy_model: str | None) -> str | None:
    """Return canonical invoke_subagent Model enum value if supported, else None."""
    if not isinstance(agy_model, str):
        return None
    norm = re.sub(r"\s+", " ", agy_model).strip().lower()
    if not norm:
        return None
    return _SUBAGENT_MODEL_CANONICAL.get(norm)


def classify_agy_model_family(raw_model: str | None) -> str | None:
    """Classify a recognizable AGY model display name or ID into its coarse model family."""
    if not isinstance(raw_model, str):
        return None
    norm = raw_model.strip().lower()
    if not norm or norm == "auto":
        return None
    for family, token in (
        ("carbon", "carbon"),
        ("neon", "neon"),
        ("helium", "helium"),
        ("hydrogen", "hydrogen"),
        ("claude", "claude"),
        ("claude", "opus"),
        ("claude", "sonnet"),
        ("claude", "haiku"),
        ("flash", "flash"),
    ):
        if re.search(rf"(?<![a-z0-9]){token}(?![a-z0-9])", norm):
            return family
    if norm == "pro":
        return "pro"
    return None


def resolve_profile_agy_recommendation(
    profile_id: str | None,
    profile_model_overrides: dict[str, Any] | None = None,
    *,
    user_dir: str | Path | None = None,
) -> dict[str, str] | None:
    """Fast O(1) lookup of an explicit profile's recommended AGY model (builtin + single user JSON)."""
    if not isinstance(profile_id, str):
        return None
    pid = profile_id.strip()
    if not pid or pid in RESERVED_PROFILE_IDS or not PROFILE_ID_PATTERN.fullmatch(pid):
        return None

    profile: dict[str, Any] | None = BUILTIN_PROFILE_MAP.get(pid)
    if profile is None:
        if user_dir is not None:
            base_dir = Path(user_dir)
        else:
            env_dir = os.environ.get("CODEX_PROFILES_DIR", "").strip()
            base_dir = Path(env_dir) if env_dir else (Path.home() / ".agy-codex-hub" / "profiles")
        candidate = base_dir / f"{pid}.json"
        if candidate.is_file():
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("id"), str) and raw["id"].strip() == pid:
                    profile = raw
            except (OSError, ValueError, RecursionError):
                return None
    if not isinstance(profile, dict):
        return None

    wf = profile.get("two_stage_workflow") if isinstance(profile.get("two_stage_workflow"), dict) else {}
    design = wf.get("design") if isinstance(wf.get("design"), dict) else {}
    raw_agy = design.get("agy_model")
    agy_model = raw_agy.strip() if isinstance(raw_agy, str) and raw_agy.strip() else DEFAULT_AGY_MODEL

    if isinstance(profile_model_overrides, dict):
        ov = profile_model_overrides.get(pid)
        if isinstance(ov, dict):
            ov_agy = ov.get("design_agy_model")
            if isinstance(ov_agy, str) and ov_agy.strip():
                agy_model = ov_agy.strip()

    name = str(profile.get("name") or pid).strip() or pid
    name_zh = str(profile.get("name_zh") or name).strip() or name
    return {
        "profile_id": pid,
        "name": name,
        "name_zh": name_zh,
        "agy_model": agy_model,
        "subagent_model": resolve_subagent_agy_model(agy_model) or "",
    }


def _make_two_stage_workflow(
    *,
    design_title_zh: str,
    design_title_en: str,
    draft_task_zh: str,
    draft_task_en: str,
    design_agy_model: str = DEFAULT_AGY_MODEL,
    audit_task_zh: str,
    audit_task_en: str,
    design_codex_model: str = DEFAULT_CODEX_STAGE_MODEL,
    design_codex_effort: str = "high",
    delivery_title_zh: str,
    delivery_title_en: str,
    develop_title_zh: str = "核心开发",
    develop_title_en: str = "Core Development",
    verify_title_zh: str = "验收与审查",
    verify_title_en: str = "Verification & Review",
    execute_task_zh: str,
    execute_task_en: str,
    execute_owner: str = "codex",
    execute_codex_model: str = DEFAULT_CODEX_STAGE_MODEL,
    execute_codex_effort: str = "high",
    review_task_zh: str,
    review_task_en: str,
    review_agy_model: str = DEFAULT_AGY_MODEL,
    review_codex_model: str = DEFAULT_CODEX_STAGE_MODEL,
    review_codex_effort: str = "xhigh",
    non_blocking_pass: bool = True,
    anti_bloat_directive: str = DEFAULT_ANTI_BLOAT_DIRECTIVE,
    review_gate_directive: str = DEFAULT_REVIEW_GATE_DIRECTIVE,
) -> dict[str, Any]:
    return {
        "design": {
            "title_zh": design_title_zh,
            "title_en": design_title_en,
            "draft_task_zh": draft_task_zh,
            "draft_task_en": draft_task_en,
            "agy_model": design_agy_model,
            "audit_task_zh": audit_task_zh,
            "audit_task_en": audit_task_en,
            "codex_model": design_codex_model,
            "codex_effort": design_codex_effort,
        },
        "delivery": {
            "title_zh": delivery_title_zh,
            "title_en": delivery_title_en,
            "develop_title_zh": develop_title_zh,
            "develop_title_en": develop_title_en,
            "verify_title_zh": verify_title_zh,
            "verify_title_en": verify_title_en,
            "execute_task_zh": execute_task_zh,
            "execute_task_en": execute_task_en,
            "execute_owner": execute_owner,
            "codex_model": execute_codex_model,
            "codex_effort": execute_codex_effort,
            "review_task_zh": review_task_zh,
            "review_task_en": review_task_en,
            "review_agy_model": review_agy_model,
            "review_codex_model": review_codex_model,
            "review_codex_effort": review_codex_effort,
            "non_blocking_pass": non_blocking_pass,
        },
        "anti_bloat_directive": anti_bloat_directive,
        "review_gate_directive": review_gate_directive,
    }


DEFAULT_TWO_STAGE_WORKFLOW: dict[str, Any] = _make_two_stage_workflow(
    design_title_zh="设计与架构",
    design_title_en="Design & Architecture",
    draft_task_zh="架构初稿定稿与全局整合",
    draft_task_en="Architecture Draft, Spec Lock & Integration",
    design_agy_model=DEFAULT_AGY_MODEL,
    audit_task_zh="只读审核设计漏洞",
    audit_task_en="Read-Only Design Audit",
    design_codex_model=DEFAULT_CODEX_STAGE_MODEL,
    design_codex_effort="high",
    delivery_title_zh="核心开发与验收",
    delivery_title_en="Development & Verification",
    develop_title_zh="核心开发",
    develop_title_en="Core Development",
    verify_title_zh="验收与审查",
    verify_title_en="Verification & Review",
    execute_task_zh="受定稿约束核心编码",
    execute_task_en="Spec-Constrained Core Implementation",
    execute_owner="codex",
    execute_codex_model=DEFAULT_CODEX_STAGE_MODEL,
    execute_codex_effort="high",
    review_task_zh="双路并行全局验收",
    review_task_en="Dual-Track Global Verification",
    review_agy_model=DEFAULT_AGY_MODEL,
    review_codex_model=DEFAULT_CODEX_STAGE_MODEL,
    review_codex_effort="xhigh",
)

_DEFAULT_EFFORT_CURVE: dict[str, dict[str, str]] = {
    "low": {"plan": "low", "execute": "medium", "review": "low"},
    "medium": {"plan": "medium", "execute": "high", "review": "medium"},
    "high": {"plan": "xhigh", "execute": "xhigh", "review": "high"},
}

BUILTIN_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "id": "software_engineering",
        "name": "Software Engineering",
        "name_zh": "全栈与复杂软件工程",
        "description": "Full-stack features, refactors, APIs, MCP/plugins, state machines, and multi-module engineering.",
        "description_zh": "前后端开发、架构重构、接口契约、MCP/插件与多模块复杂软件工程。",
        "builtin": True,
        "source": "builtin",
        "risk_floor": "low",
        "match_signals": {
            "keywords": [
                "refactor", "feature", "endpoint", "api", "frontend", "backend", "component",
                "typescript", "python", "react", "vue", "mcp", "plugin", "schema", "migration",
                "重构", "功能", "接口", "前端", "后端", "组件", "架构", "插件", "模块",
            ],
            "file_patterns": [
                "*.py", "*.ts", "*.tsx", "*.js", "*.jsx", "*.go", "*.rs", "*.java",
                "*.vue", "*.svelte", "*.css", "*.html", "*.sql",
            ],
            "requires_git": False,
        },
        "capability_split": {
            "antigravity_owns": [
                "ui_visual_interaction",
                "browser_e2e_verification",
                "fast_repo_discovery",
                "contract_synthesis",
                "human_decision_gates",
            ],
            "codex_owns": [
                "core_logic_and_algorithms",
                "backend_and_persistence",
                "concurrency_and_state_machines",
                "adversarial_unit_tests",
                "independent_second_opinion",
            ],
        },
        "default_pattern": "spec_split_parallel",
        "supported_patterns": list(COLLABORATION_PATTERNS),
        "risk_rules": {
            "always_escalate_signals": [
                "auth_security",
                "billing_quota",
                "schema_migration",
                "irreversible_data",
                "public_contract",
            ],
            "simple_max_files": 2,
            "simple_max_lines": 80,
        },
        "effort_curve": deepcopy(_DEFAULT_EFFORT_CURVE),
        "verification": {
            "mode": "code_diff",
            "required_evidence": ["tests_run"],
            "cross_model_preferred": True,
            "reviewer_role": "skeptic",
            "blocker_rubric": [
                "Breaks locked public interface, schema, or downstream callers",
                "Introduces wrong calculation, data loss, race condition, or auth/permission bypass",
                "Fails explicit acceptance criteria or lacks tests for critical error paths",
            ],
        },
        "two_stage_workflow": deepcopy(DEFAULT_TWO_STAGE_WORKFLOW),
    },
    {
        "id": "deep_debugging",
        "name": "Deep Debugging & RCA",
        "name_zh": "深度排错与根因分析",
        "description": "Hard bugs, race conditions, flaky tests, performance regressions, and environment diagnostics.",
        "description_zh": "疑难 Bug、并发竞态、性能瓶颈、随机失败测试与环境根因诊断。",
        "builtin": True,
        "source": "builtin",
        "risk_floor": "medium",
        "match_signals": {
            "keywords": [
                "bug", "crash", "traceback", "exception", "race condition", "deadlock", "flaky",
                "memory leak", "latency", "root cause", "rca", "debug", "diagnose", "regression",
                "排查", "排错", "根因", "死锁", "竞态", "内存泄漏", "报错", "崩溃", "性能瓶颈", "定位",
            ],
            "file_patterns": ["*.log", "*.trace", "test_*.py", "*.spec.ts", "*.test.ts"],
            "requires_git": False,
        },
        "capability_split": {
            "antigravity_owns": [
                "live_repro_and_log_collection",
                "browser_devtools_inspection",
                "objective_evidence_packaging",
                "hypothesis_triage",
            ],
            "codex_owns": [
                "independent_root_cause_modeling",
                "minimal_repro_and_regression_test",
                "deep_concurrency_and_state_fix",
                "edge_case_verification",
            ],
        },
        "default_pattern": "adversarial_codesign",
        "supported_patterns": list(COLLABORATION_PATTERNS),
        "risk_rules": {
            "always_escalate_signals": [
                "race_condition",
                "data_corruption",
                "auth_security",
                "production_incident",
            ],
            "simple_max_files": 2,
            "simple_max_lines": 60,
        },
        "effort_curve": {
            "low": {"plan": "medium", "execute": "medium", "review": "medium"},
            "medium": {"plan": "high", "execute": "high", "review": "high"},
            "high": {"plan": "xhigh", "execute": "xhigh", "review": "high"},
        },
        "verification": {
            "mode": "repro_test",
            "required_evidence": ["repro_log", "tests_run"],
            "cross_model_preferred": True,
            "reviewer_role": "verifier_test_author",
            "blocker_rubric": [
                "Only masks symptoms without eliminating verified root cause",
                "Missing automated regression test that fails before the fix and passes after",
                "Introduces new edge-case regressions or breaks invariants under concurrency",
            ],
        },
        "two_stage_workflow": _make_two_stage_workflow(
            design_title_zh="复现与根因定位",
            design_title_en="Repro & Root Cause",
            draft_task_zh="现场复现取证与修复定稿",
            draft_task_en="Live Repro, Triage & Fix Spec",
            design_agy_model=DEFAULT_AGY_MODEL,
            audit_task_zh="独立根因建模与边界推演",
            audit_task_en="Independent RCA & Edge-Case Audit",
            design_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            design_codex_effort="high",
            delivery_title_zh="根因修复与回归验收",
            delivery_title_en="Root Fix & Regression Verify",
            develop_title_zh="根因修复开发",
            develop_title_en="Root Fix & Regression Test",
            verify_title_zh="并发与回归验收",
            verify_title_en="Concurrency & Regression Review",
            execute_task_zh="编写回归测试与最小根因修复",
            execute_task_en="Regression Test & Minimal Root Fix",
            execute_owner="codex",
            execute_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            execute_codex_effort="high",
            review_task_zh="双路根因与并发回归验收",
            review_task_en="Dual-Track RCA & Concurrency Audit",
            review_agy_model=DEFAULT_AGY_MODEL,
            review_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            review_codex_effort="xhigh",
        ),
    },
    {
        "id": "research_writing",
        "name": "Research & Technical Writing",
        "name_zh": "学术科研与技术写作",
        "description": "Dual-AI academic papers (AGY Carbon plans/writes/revises; Codex runs work-order experiments, data-compliance & peer review), rebuttals, surveys, and RFCs.",
        "description_zh": "双 AI 科研与论文协作（AGY Carbon 策划/写作/改稿与工程书下发；Codex 按书执行实验、数据合规核查与审稿），覆盖返修 Rebuttal、综述与技术 RFC。",
        "builtin": True,
        "source": "builtin",
        "risk_floor": "low",
        "match_signals": {
            "keywords": [
                "paper", "manuscript", "abstract", "rebuttal", "reviewer", "literature", "survey",
                "citation", "bibtex", "latex", "rfc", "design doc", "thesis", "experiment design",
                "ablation", "sci", "journal", "submission", "methodology", "patent",
                "论文", "科研", "审稿", "综述", "文献", "实验设计", "引言", "润色", "技术文档", "报告",
                "改稿", "投稿", "返修", "消融", "选题", "开题", "专利", "工程书", "回执",
            ],
            "file_patterns": ["*.tex", "*.bib", "*.md", "*.rst", "*.docx", "*.pdf"],
            "requires_git": False,
        },
        "capability_split": {
            "antigravity_owns": [
                "research_planning_and_thesis_guard",
                "work_order_and_acceptance_spec",
                "manuscript_drafting_and_revision",
                "receipt_review_and_citation_recheck",
                "figure_and_visual_synthesis",
            ],
            "codex_owns": [
                "spec_bound_experiment_and_code_execution",
                "pre_run_leakage_and_unit_self_check",
                "data_compliance_and_math_audit",
                "adversarial_reviewer_2_and_prior_art_check",
            ],
        },
        "default_pattern": "producer_critic",
        "supported_patterns": list(COLLABORATION_PATTERNS),
        "risk_rules": {
            "always_escalate_signals": [
                "unverified_claims",
                "statistical_validity",
                "novelty_overlap",
                "submission_deadline",
                "data_leakage_or_test_seal",
                "defensive_scope_creep",
            ],
            "simple_max_files": 2,
            "simple_max_lines": 120,
        },
        "effort_curve": {
            "low": {"plan": "low", "execute": "medium", "review": "medium"},
            "medium": {"plan": "medium", "execute": "high", "review": "high"},
            "high": {"plan": "xhigh", "execute": "xhigh", "review": "xhigh"},
        },
        "verification": {
            "mode": "artifact_rubric",
            "required_evidence": ["sources_or_citations"],
            "cross_model_preferred": True,
            "reviewer_role": "peer_reviewer",
            "blocker_rubric": [
                "Unsupported factual/quantitative claims, fabricated or mismatched citations/DOIs, or unverified execution receipts",
                "Data leakage, unsealed test/val splits, shortcut evaluation, or non-reproducible experiment runs",
                "Logical gap between thesis claim, method mechanism, and ablation evidence, or overclaiming beyond measured results",
                "Deviates from locked experiment work-order scope or rewrites academic prose into a dry lab report",
            ],
        },
        "two_stage_workflow": _make_two_stage_workflow(
            design_title_zh="科研策划与方案审校",
            design_title_en="Research Plan & Audit",
            draft_task_zh="策划 · 写作 · 改稿 — 主线把关、工程书下发与回执复核",
            draft_task_en="Plan · Write · Revise — Thesis Guard, Work-Order & Receipt Review",
            design_agy_model="Gemini Carbon (High)",
            audit_task_zh="撞车排查、假设漏洞与工程书边界审校",
            audit_task_en="Prior-Art, Math/Assumption & Work-Order Audit",
            design_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            design_codex_effort="high",
            delivery_title_zh="实验执行、成文与双路审稿",
            delivery_title_en="Execution, Drafting & Cross-Review",
            develop_title_zh="实验执行与主笔成文",
            develop_title_en="Experiment Exec & Drafting",
            verify_title_zh="回执复核与技术审稿",
            verify_title_en="Receipt Audit & Peer Review",
            execute_task_zh="AGY 主笔成文改稿 · Codex 按工程书执行实验与自检",
            execute_task_en="AGY Drafts/Revises Prose · Codex Runs Work-Order Experiments",
            execute_owner="antigravity",
            execute_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            execute_codex_effort="high",
            review_task_zh="Codex 技术与数据合规审稿 · AGY 回执复核改稿",
            review_task_en="Codex Tech/Data-Compliance Audit · AGY Receipt Signoff",
            review_agy_model="Gemini Carbon (High)",
            review_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            review_codex_effort="xhigh",
            anti_bloat_directive=(
                "严格按 AGY 下发的工程书与验收标准执行，每个实验必须服务于证明论文核心结论，"
                "严禁擅自加码防御性实验或防御性收缩；训练/评测前先做防泄露、切分封存与确定性自检并输出结构化回执；"
                "成文与改稿严格归 AGY 主笔，禁止将论文改写成实验报告。"
            ),
            review_gate_directive=(
                "聚焦真危险与数据合规红线——仅对事实/引用失真、数据泄露/测试集污染、公式统计硬伤、"
                "声明与证据断裂判 Fail；只提可验证的技术审核与数据合规意见，"
                "严禁因风格偏好把论文改写成实验报告或强加无关防御性实验。"
            ),
        ),
    },
    {
        "id": "data_ai_automation",
        "name": "Data, AI & Automation",
        "name_zh": "数据/算法/AI实验与自动化",
        "description": "Data pipelines, ML/LLM eval benchmarks, quantitative analysis, automation & media workflows.",
        "description_zh": "数据处理流水线、算法与大模型评测实验、量化分析、自动化脚本与多媒体工作流。",
        "builtin": True,
        "source": "builtin",
        "risk_floor": "low",
        "match_signals": {
            "keywords": [
                "dataset", "benchmark", "eval", "training", "inference", "pipeline", "etl",
                "pandas", "numpy", "pytorch", "metrics", "ffmpeg", "automation", "scraper", "batch",
                "数据", "评测", "实验", "训练", "算法", "脚本", "流水线", "自动化", "视频", "指标",
            ],
            "file_patterns": ["*.ipynb", "*.csv", "*.parquet", "*.yaml", "*.yml", "*.sh", "*.ps1"],
            "requires_git": False,
        },
        "capability_split": {
            "antigravity_owns": [
                "multimodal_visual_qa",
                "workflow_planning_and_orchestration",
                "result_visualization_and_reporting",
                "external_source_gathering",
            ],
            "codex_owns": [
                "deterministic_pipeline_and_cli_code",
                "numerical_and_statistical_correctness",
                "performance_and_memory_optimization",
                "edge_case_data_validation",
            ],
        },
        "default_pattern": "spec_split_parallel",
        "supported_patterns": list(COLLABORATION_PATTERNS),
        "risk_rules": {
            "always_escalate_signals": [
                "data_leakage",
                "irreversible_data",
                "cost_runaway",
                "metric_integrity",
            ],
            "simple_max_files": 2,
            "simple_max_lines": 100,
        },
        "effort_curve": deepcopy(_DEFAULT_EFFORT_CURVE),
        "verification": {
            "mode": "code_diff",
            "required_evidence": ["metrics_summary"],
            "cross_model_preferred": True,
            "reviewer_role": "verifier_test_author",
            "blocker_rubric": [
                "Data leakage, silent NaN/null corruption, or non-reproducible random seeds",
                "Incorrect aggregation/metric formulas or silent partial-failure drops",
                "Unbounded API/compute cost loops or unsafe destructive file/data overwrites",
            ],
        },
        "two_stage_workflow": _make_two_stage_workflow(
            design_title_zh="管线与口径设计",
            design_title_en="Pipeline & Metric Design",
            draft_task_zh="实验统筹、指标口径定稿与多模态质检",
            draft_task_en="Workflow Orchestration & Visual QA",
            design_agy_model=DEFAULT_AGY_MODEL,
            audit_task_zh="数据泄露、口径漏洞与成本审核",
            audit_task_en="Leakage, Metric & Cost Audit",
            design_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            design_codex_effort="high",
            delivery_title_zh="确定性实现与结果质检",
            delivery_title_en="Deterministic Code & QA",
            develop_title_zh="确定性脚本开发",
            develop_title_en="Deterministic Pipeline Code",
            verify_title_zh="数值与结果质检",
            verify_title_en="Numerical & Output QA",
            execute_task_zh="确定性数据处理与评测脚本实现",
            execute_task_en="Deterministic Pipeline & Eval Code",
            execute_owner="codex",
            execute_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            execute_codex_effort="high",
            review_task_zh="数值精度、随机种子与多模态质检",
            review_task_en="Numerical, Seed & Visual QA Audit",
            review_agy_model=DEFAULT_AGY_MODEL,
            review_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            review_codex_effort="high",
        ),
    },
    {
        "id": "security_audit",
        "name": "Security & High-Risk Audit",
        "name_zh": "安全/代码审计与高风险评审",
        "description": "Auth/permission boundaries, billing/quota invariants, supply-chain checks, and red-team audits.",
        "description_zh": "鉴权与权限边界、计费/配额不变量、输入校验、供应链与上线前红蓝对抗审计。",
        "builtin": True,
        "source": "builtin",
        "risk_floor": "high",
        "match_signals": {
            "keywords": [
                "security", "audit", "vulnerability", "cve", "xss", "sqli", "csrf", "ssrf",
                "oauth", "jwt", "auth", "permission", "sandbox", "privilege", "red team", "threat",
                "billing", "payment", "quota", "encryption", "secret",
                "安全", "审计", "漏洞", "越权", "鉴权", "权限", "注入", "沙箱", "红蓝对抗", "风控", "合规",
            ],
            "file_patterns": ["*auth*", "*security*", "*oauth*", "*crypto*", "*policy*", "*acl*"],
            "requires_git": False,
        },
        "capability_split": {
            "antigravity_owns": [
                "attack_surface_mapping",
                "threat_model_synthesis",
                "live_browser_and_ui_boundary_checks",
                "human_risk_signoff",
            ],
            "codex_owns": [
                "red_team_exploit_and_bypass_analysis",
                "formal_invariant_and_path_traversal_audit",
                "adversarial_security_regression_tests",
                "hardening_patch_verification",
            ],
        },
        "default_pattern": "adversarial_codesign",
        "supported_patterns": list(COLLABORATION_PATTERNS),
        "risk_rules": {
            "always_escalate_signals": [
                "auth_security",
                "billing_quota",
                "irreversible_data",
                "sandbox_escape",
                "secret_exposure",
            ],
            "simple_max_files": 0,
            "simple_max_lines": 0,
        },
        "effort_curve": {
            "low": {"plan": "high", "execute": "high", "review": "high"},
            "medium": {"plan": "xhigh", "execute": "xhigh", "review": "xhigh"},
            "high": {"plan": "xhigh", "execute": "xhigh", "review": "xhigh"},
        },
        "verification": {
            "mode": "threat_model",
            "required_evidence": ["threat_checks", "tests_run"],
            "cross_model_preferred": True,
            "reviewer_role": "security_redteam",
            "blocker_rubric": [
                "Any privilege escalation, auth bypass, path traversal, injection, or secret leak",
                "Fail-open error handling on security/quota/billing guards",
                "Missing negative/adversarial tests proving attack vectors are blocked",
            ],
        },
        "two_stage_workflow": _make_two_stage_workflow(
            design_title_zh="攻击面与红队推演",
            design_title_en="Threat Model & Red-Team",
            draft_task_zh="攻击面梳理、加固定稿与风险签核",
            draft_task_en="Attack Surface Mapping & Risk Signoff",
            design_agy_model=DEFAULT_AGY_MODEL,
            audit_task_zh="红队绕过与不变量漏洞深挖",
            audit_task_en="Red-Team Bypass & Invariant Audit",
            design_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            design_codex_effort="xhigh",
            delivery_title_zh="精准加固与红蓝终审",
            delivery_title_en="Hardening & Red/Blue Signoff",
            develop_title_zh="安全加固开发",
            develop_title_en="Hardening & Adversarial Tests",
            verify_title_zh="红蓝对抗终审",
            verify_title_en="Red/Blue Final Audit",
            execute_task_zh="精准加固补丁与反向对抗测试",
            execute_task_en="Hardening Patch & Adversarial Tests",
            execute_owner="codex",
            execute_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            execute_codex_effort="high",
            review_task_zh="双路红蓝对抗安全终审",
            review_task_en="Dual-Track Red/Blue Final Audit",
            review_agy_model=DEFAULT_AGY_MODEL,
            review_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            review_codex_effort="xhigh",
        ),
    },
    {
        "id": "general_auto",
        "name": "General Collaborative",
        "name_zh": "通用全场景协作",
        "description": "Open-ended planning, product/strategy analysis, synthesis, and cross-domain problem solving.",
        "description_zh": "开放式方案规划、产品与策略分析、跨领域综合研判与通用目标协作。",
        "builtin": True,
        "source": "builtin",
        "risk_floor": "low",
        "match_signals": {
            "keywords": [
                "strategy", "plan", "proposal", "compare", "tradeoff", "brainstorm", "product",
                "方案", "规划", "对比", "权衡", "产品", "策略", "决策", "分析", "通用",
            ],
            "file_patterns": [],
            "requires_git": False,
        },
        "capability_split": {
            "antigravity_owns": [
                "user_intent_clarification",
                "breadth_research_and_synthesis",
                "structured_decision_framing",
                "multimodal_artifacts",
            ],
            "codex_owns": [
                "first_principles_alternative_generation",
                "rigorous_logic_and_assumption_stress_test",
                "quantitative_sanity_checks",
                "independent_critic_review",
            ],
        },
        "default_pattern": "producer_critic",
        "supported_patterns": list(COLLABORATION_PATTERNS),
        "risk_rules": {
            "always_escalate_signals": ["irreversible_decision", "high_stakes_tradeoff"],
            "simple_max_files": 2,
            "simple_max_lines": 80,
        },
        "effort_curve": deepcopy(_DEFAULT_EFFORT_CURVE),
        "verification": {
            "mode": "artifact_rubric",
            "required_evidence": [],
            "cross_model_preferred": True,
            "reviewer_role": "skeptic",
            "blocker_rubric": [
                "Misses explicit user constraints or leaves critical ambiguities unresolved",
                "Contains internal contradictions, unexamined fatal failure modes, or ungrounded numbers",
            ],
        },
        "two_stage_workflow": _make_two_stage_workflow(
            design_title_zh="问题拆解与方案定稿",
            design_title_en="Framing & Proposal Lock",
            draft_task_zh="结构化方案拆解与综合研判",
            draft_task_en="Structured Framing & Synthesis",
            design_agy_model="Gemini Neon (Medium)",
            audit_task_zh="假设压力测试与反例审校",
            audit_task_en="Assumption Stress-Test & Critique",
            design_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            design_codex_effort="medium",
            delivery_title_zh="产物整合与自洽复核",
            delivery_title_en="Delivery & Consistency Check",
            develop_title_zh="方案产物整理",
            develop_title_en="Artifact Synthesis",
            verify_title_zh="逻辑与约束复核",
            verify_title_en="Constraint & Logic Review",
            execute_task_zh="AGY 产物整理 · 按需 Codex 量化校验",
            execute_task_en="AGY Synthesis · Optional Codex Check",
            execute_owner="antigravity",
            execute_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            execute_codex_effort="high",
            review_task_zh="双路复核约束完整性与逻辑自洽",
            review_task_en="Dual-Track Constraint & Logic Review",
            review_agy_model="Gemini Neon (Medium)",
            review_codex_model=DEFAULT_CODEX_STAGE_MODEL,
            review_codex_effort="high",
        ),
    },
)

BUILTIN_PROFILE_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in BUILTIN_PROFILES}
BUILTIN_PROFILE_IDS: frozenset[str] = frozenset(BUILTIN_PROFILE_MAP.keys())

UNIVERSAL_COLLAB_PROFILE: dict[str, Any] = {
    "id": NO_PROFILE_ID,
    "name": "No Profile (Default Dual-Model)",
    "name_zh": "不使用画像（默认双模型）",
    "description": "Domain profiles disabled; standard neutral dual-model collaboration without domain bias.",
    "description_zh": "不使用特定领域画像，默认按通用双模型三阶段协同方式完成任务。",
    "builtin": True,
    "source": "builtin",
    "risk_floor": "low",
    "match_signals": {"keywords": [], "file_patterns": [], "requires_git": False},
    "capability_split": {
        "antigravity_owns": [
            "discovery_and_synthesis",
            "spec_drafting_and_integration",
            "human_decision_gates",
        ],
        "codex_owns": [
            "independent_design_audit",
            "spec_constrained_execution",
            "independent_final_review",
        ],
    },
    "default_pattern": "spec_split_parallel",
    "supported_patterns": list(COLLABORATION_PATTERNS),
    "risk_rules": {
        "always_escalate_signals": [],
        "simple_max_files": 2,
        "simple_max_lines": 80,
    },
    "effort_curve": deepcopy(_DEFAULT_EFFORT_CURVE),
    "verification": {
        "mode": "code_diff",
        "required_evidence": ["tests_run"],
        "cross_model_preferred": True,
        "reviewer_role": "skeptic",
        "blocker_rubric": [],
    },
    "two_stage_workflow": deepcopy(DEFAULT_TWO_STAGE_WORKFLOW),
}


def _require_str_list(raw: Any, field: str, *, max_items: int = 32, max_len: int = 240) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > max_items:
        raise ValueError(f"{field} must be a list of at most {max_items} strings.")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip() or len(item) > max_len:
            raise ValueError(f"{field} items must be non-empty strings (<= {max_len} chars).")
        out.append(item.strip())
    return out


def _clean_short_str(raw: Any, field: str, default: str, *, max_len: int = 120) -> str:
    if raw is None:
        return default
    if not isinstance(raw, str):
        raise ValueError(f"{field} must be a string.")
    cleaned = raw.strip()
    if not cleaned:
        return default
    if len(cleaned) > max_len:
        raise ValueError(f"{field} must be at most {max_len} characters.")
    return cleaned


def validate_two_stage_workflow(raw: Any) -> dict[str, Any]:
    """Validate and normalize a profile's Neon + Astra two-stage workflow specification."""
    base = deepcopy(DEFAULT_TWO_STAGE_WORKFLOW)
    if raw is None:
        return base
    if not isinstance(raw, dict):
        raise ValueError("profile.two_stage_workflow must be an object.")
    design_raw = raw.get("design")
    if design_raw is not None:
        if not isinstance(design_raw, dict):
            raise ValueError("profile.two_stage_workflow.design must be an object.")
        d = base["design"]
        d["title_zh"] = _clean_short_str(design_raw.get("title_zh"), "two_stage_workflow.design.title_zh", d["title_zh"], max_len=64)
        d["title_en"] = _clean_short_str(design_raw.get("title_en"), "two_stage_workflow.design.title_en", d["title_en"], max_len=64)
        d["draft_task_zh"] = _clean_short_str(design_raw.get("draft_task_zh"), "two_stage_workflow.design.draft_task_zh", d["draft_task_zh"], max_len=80)
        d["draft_task_en"] = _clean_short_str(design_raw.get("draft_task_en"), "two_stage_workflow.design.draft_task_en", d["draft_task_en"], max_len=80)
        d["agy_model"] = _clean_short_str(design_raw.get("agy_model"), "two_stage_workflow.design.agy_model", d["agy_model"], max_len=64)
        d["audit_task_zh"] = _clean_short_str(design_raw.get("audit_task_zh"), "two_stage_workflow.design.audit_task_zh", d["audit_task_zh"], max_len=80)
        d["audit_task_en"] = _clean_short_str(design_raw.get("audit_task_en"), "two_stage_workflow.design.audit_task_en", d["audit_task_en"], max_len=80)
        d["codex_model"] = _clean_short_str(design_raw.get("codex_model"), "two_stage_workflow.design.codex_model", d["codex_model"], max_len=80)
        eff = _clean_short_str(design_raw.get("codex_effort"), "two_stage_workflow.design.codex_effort", d["codex_effort"], max_len=24)
        if eff not in EFFORT_LEVELS:
            raise ValueError(f"two_stage_workflow.design.codex_effort must be one of {', '.join(EFFORT_LEVELS)}.")
        d["codex_effort"] = eff

    delivery_raw = raw.get("delivery")
    if delivery_raw is not None:
        if not isinstance(delivery_raw, dict):
            raise ValueError("profile.two_stage_workflow.delivery must be an object.")
        dl = base["delivery"]
        dl["title_zh"] = _clean_short_str(delivery_raw.get("title_zh"), "two_stage_workflow.delivery.title_zh", dl["title_zh"], max_len=64)
        dl["title_en"] = _clean_short_str(delivery_raw.get("title_en"), "two_stage_workflow.delivery.title_en", dl["title_en"], max_len=64)
        dl["develop_title_zh"] = _clean_short_str(delivery_raw.get("develop_title_zh"), "two_stage_workflow.delivery.develop_title_zh", dl["develop_title_zh"], max_len=64)
        dl["develop_title_en"] = _clean_short_str(delivery_raw.get("develop_title_en"), "two_stage_workflow.delivery.develop_title_en", dl["develop_title_en"], max_len=64)
        dl["verify_title_zh"] = _clean_short_str(delivery_raw.get("verify_title_zh"), "two_stage_workflow.delivery.verify_title_zh", dl["verify_title_zh"], max_len=64)
        dl["verify_title_en"] = _clean_short_str(delivery_raw.get("verify_title_en"), "two_stage_workflow.delivery.verify_title_en", dl["verify_title_en"], max_len=64)
        dl["execute_task_zh"] = _clean_short_str(delivery_raw.get("execute_task_zh"), "two_stage_workflow.delivery.execute_task_zh", dl["execute_task_zh"], max_len=80)
        dl["execute_task_en"] = _clean_short_str(delivery_raw.get("execute_task_en"), "two_stage_workflow.delivery.execute_task_en", dl["execute_task_en"], max_len=80)
        owner = _clean_short_str(delivery_raw.get("execute_owner"), "two_stage_workflow.delivery.execute_owner", dl["execute_owner"], max_len=24)
        if owner not in EXECUTE_OWNERS:
            raise ValueError(f"two_stage_workflow.delivery.execute_owner must be one of {', '.join(EXECUTE_OWNERS)}.")
        dl["execute_owner"] = owner
        dl["codex_model"] = _clean_short_str(delivery_raw.get("codex_model"), "two_stage_workflow.delivery.codex_model", dl["codex_model"], max_len=80)
        exec_eff = _clean_short_str(delivery_raw.get("codex_effort"), "two_stage_workflow.delivery.codex_effort", dl["codex_effort"], max_len=24)
        if exec_eff not in EFFORT_LEVELS:
            raise ValueError(f"two_stage_workflow.delivery.codex_effort must be one of {', '.join(EFFORT_LEVELS)}.")
        dl["codex_effort"] = exec_eff
        dl["review_task_zh"] = _clean_short_str(delivery_raw.get("review_task_zh"), "two_stage_workflow.delivery.review_task_zh", dl["review_task_zh"], max_len=80)
        dl["review_task_en"] = _clean_short_str(delivery_raw.get("review_task_en"), "two_stage_workflow.delivery.review_task_en", dl["review_task_en"], max_len=80)
        dl["review_agy_model"] = _clean_short_str(delivery_raw.get("review_agy_model"), "two_stage_workflow.delivery.review_agy_model", dl["review_agy_model"], max_len=64)
        dl["review_codex_model"] = _clean_short_str(delivery_raw.get("review_codex_model"), "two_stage_workflow.delivery.review_codex_model", dl["review_codex_model"], max_len=80)
        rev_eff = _clean_short_str(delivery_raw.get("review_codex_effort"), "two_stage_workflow.delivery.review_codex_effort", dl["review_codex_effort"], max_len=24)
        if rev_eff not in EFFORT_LEVELS:
            raise ValueError(f"two_stage_workflow.delivery.review_codex_effort must be one of {', '.join(EFFORT_LEVELS)}.")
        dl["review_codex_effort"] = rev_eff
        nbp = delivery_raw.get("non_blocking_pass", dl["non_blocking_pass"])
        if not isinstance(nbp, bool):
            raise ValueError("two_stage_workflow.delivery.non_blocking_pass must be a boolean.")
        dl["non_blocking_pass"] = nbp

    base["anti_bloat_directive"] = _clean_short_str(
        raw.get("anti_bloat_directive"), "two_stage_workflow.anti_bloat_directive", base["anti_bloat_directive"], max_len=320
    )
    base["review_gate_directive"] = _clean_short_str(
        raw.get("review_gate_directive"), "two_stage_workflow.review_gate_directive", base["review_gate_directive"], max_len=320
    )
    return base


def resolve_profile_two_stage(
    profile: dict[str, Any] | None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return effective two-stage workflow for a profile merged with optional user overrides."""
    wf = deepcopy((profile or {}).get("two_stage_workflow") or DEFAULT_TWO_STAGE_WORKFLOW)
    if not isinstance(overrides, dict):
        return wf
    d = wf["design"]
    dl = wf["delivery"]
    mapping = (
        ("design_agy_model", d, "agy_model"),
        ("design_codex_model", d, "codex_model"),
        ("design_codex_effort", d, "codex_effort"),
        ("execute_codex_model", dl, "codex_model"),
        ("execute_codex_effort", dl, "codex_effort"),
        ("review_agy_model", dl, "review_agy_model"),
        ("review_codex_model", dl, "review_codex_model"),
        ("review_codex_effort", dl, "review_codex_effort"),
    )
    for ov_key, section, target_key in mapping:
        val = overrides.get(ov_key)
        if isinstance(val, str) and val.strip():
            section[target_key] = val.strip()
    return wf


def validate_profile(
    raw: Any,
    *,
    allow_builtin_id: bool = False,
    source: str = "user",
) -> dict[str, Any]:
    """Validate and normalize a declarative Domain Profile JSON object."""
    if not isinstance(raw, dict):
        raise ValueError("Profile must be a JSON object.")

    raw_id = raw.get("id")
    if not isinstance(raw_id, str) or not PROFILE_ID_PATTERN.fullmatch(raw_id.strip()):
        raise ValueError("profile.id must match ^[a-z0-9][a-z0-9_-]{1,47}$.")
    pid = raw_id.strip()
    if pid in RESERVED_PROFILE_IDS:
        raise ValueError(f"profile.id '{pid}' is reserved.")
    if not allow_builtin_id and pid in BUILTIN_PROFILE_IDS:
        raise ValueError(f"profile.id '{pid}' conflicts with a built-in profile.")

    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
        raise ValueError("profile.name must be a non-empty string (<= 80 chars).")
    name = name.strip()

    name_zh = raw.get("name_zh")
    if name_zh is None:
        name_zh = name
    elif not isinstance(name_zh, str) or len(name_zh.strip()) > 80:
        raise ValueError("profile.name_zh must be a string (<= 80 chars).")
    else:
        name_zh = name_zh.strip() or name

    description = raw.get("description", "")
    if not isinstance(description, str) or len(description) > 400:
        raise ValueError("profile.description must be a string (<= 400 chars).")
    description = description.strip()

    description_zh = raw.get("description_zh")
    if description_zh is None:
        description_zh = description
    elif not isinstance(description_zh, str) or len(description_zh) > 400:
        raise ValueError("profile.description_zh must be a string (<= 400 chars).")
    else:
        description_zh = description_zh.strip() or description

    risk_floor = raw.get("risk_floor", "low")
    if risk_floor not in RISK_LEVELS:
        raise ValueError(f"profile.risk_floor must be one of {', '.join(RISK_LEVELS)}.")

    default_pattern = raw.get("default_pattern", "spec_split_parallel")
    if default_pattern not in COLLABORATION_PATTERNS:
        raise ValueError(f"profile.default_pattern must be one of {', '.join(COLLABORATION_PATTERNS)}.")

    raw_supported = raw.get("supported_patterns")
    if raw_supported is None:
        supported_patterns = list(COLLABORATION_PATTERNS)
    else:
        if not isinstance(raw_supported, list) or not raw_supported:
            raise ValueError("profile.supported_patterns must be a non-empty list.")
        for pat in raw_supported:
            if pat not in COLLABORATION_PATTERNS:
                raise ValueError(f"Unsupported collaboration pattern in profile: {pat!r}")
        supported_patterns = list(dict.fromkeys(raw_supported))
        if default_pattern not in supported_patterns:
            supported_patterns.insert(0, default_pattern)

    signals_raw = raw.get("match_signals") or {}
    if not isinstance(signals_raw, dict):
        raise ValueError("profile.match_signals must be an object.")
    requires_git = signals_raw.get("requires_git", False)
    if not isinstance(requires_git, bool):
        raise ValueError("profile.match_signals.requires_git must be a boolean.")
    match_signals = {
        "keywords": _require_str_list(signals_raw.get("keywords"), "match_signals.keywords", max_items=48, max_len=64),
        "file_patterns": _require_str_list(
            signals_raw.get("file_patterns"), "match_signals.file_patterns", max_items=32, max_len=64
        ),
        "requires_git": requires_git,
    }

    split_raw = raw.get("capability_split") or {}
    if not isinstance(split_raw, dict):
        raise ValueError("profile.capability_split must be an object.")
    capability_split = {
        "antigravity_owns": _require_str_list(
            split_raw.get("antigravity_owns"), "capability_split.antigravity_owns", max_items=16, max_len=120
        ) or ["discovery_and_synthesis", "human_decision_gates"],
        "codex_owns": _require_str_list(
            split_raw.get("codex_owns"), "capability_split.codex_owns", max_items=16, max_len=120
        ) or ["independent_reasoning", "adversarial_verification"],
    }

    risk_raw = raw.get("risk_rules") or {}
    if not isinstance(risk_raw, dict):
        raise ValueError("profile.risk_rules must be an object.")
    simple_max_files = risk_raw.get("simple_max_files", 2)
    simple_max_lines = risk_raw.get("simple_max_lines", 80)
    for field_name, val in (("simple_max_files", simple_max_files), ("simple_max_lines", simple_max_lines)):
        if type(val) is not int or val < 0 or val > 10000:
            raise ValueError(f"profile.risk_rules.{field_name} must be an integer between 0 and 10000.")
    risk_rules = {
        "always_escalate_signals": _require_str_list(
            risk_raw.get("always_escalate_signals"), "risk_rules.always_escalate_signals", max_items=24, max_len=64
        ),
        "simple_max_files": simple_max_files,
        "simple_max_lines": simple_max_lines,
    }

    effort_raw = raw.get("effort_curve")
    effort_curve = deepcopy(_DEFAULT_EFFORT_CURVE)
    if effort_raw is not None:
        if not isinstance(effort_raw, dict):
            raise ValueError("profile.effort_curve must be an object.")
        for risk_key, stage_map in effort_raw.items():
            if risk_key not in RISK_LEVELS:
                raise ValueError(f"profile.effort_curve has invalid risk key: {risk_key!r}")
            if not isinstance(stage_map, dict):
                raise ValueError(f"profile.effort_curve.{risk_key} must be an object.")
            for stage_key, eff in stage_map.items():
                if stage_key not in ("plan", "execute", "review"):
                    raise ValueError(f"profile.effort_curve.{risk_key} has invalid stage: {stage_key!r}")
                if eff not in EFFORT_LEVELS:
                    raise ValueError(f"profile.effort_curve.{risk_key}.{stage_key} has invalid effort: {eff!r}")
                effort_curve[risk_key][stage_key] = eff

    ver_raw = raw.get("verification") or {}
    if not isinstance(ver_raw, dict):
        raise ValueError("profile.verification must be an object.")
    ver_mode = ver_raw.get("mode", "artifact_rubric")
    if ver_mode not in VERIFICATION_MODES:
        raise ValueError(f"profile.verification.mode must be one of {', '.join(VERIFICATION_MODES)}.")
    reviewer_role = ver_raw.get("reviewer_role", "skeptic")
    if reviewer_role not in REVIEWER_ROLES:
        raise ValueError(f"profile.verification.reviewer_role must be one of {', '.join(REVIEWER_ROLES)}.")
    cross_model_preferred = ver_raw.get("cross_model_preferred", True)
    if not isinstance(cross_model_preferred, bool):
        raise ValueError("profile.verification.cross_model_preferred must be a boolean.")
    verification = {
        "mode": ver_mode,
        "required_evidence": _require_str_list(
            ver_raw.get("required_evidence"), "verification.required_evidence", max_items=12, max_len=64
        ),
        "cross_model_preferred": cross_model_preferred,
        "reviewer_role": reviewer_role,
        "blocker_rubric": _require_str_list(
            ver_raw.get("blocker_rubric"), "verification.blocker_rubric", max_items=12, max_len=240
        ),
    }

    two_stage_workflow = validate_two_stage_workflow(raw.get("two_stage_workflow"))

    return {
        "id": pid,
        "name": name,
        "name_zh": name_zh,
        "description": description,
        "description_zh": description_zh,
        "builtin": bool(allow_builtin_id and pid in BUILTIN_PROFILE_IDS),
        "source": "builtin" if (allow_builtin_id and pid in BUILTIN_PROFILE_IDS) else source,
        "risk_floor": risk_floor,
        "match_signals": match_signals,
        "capability_split": capability_split,
        "default_pattern": default_pattern,
        "supported_patterns": supported_patterns,
        "risk_rules": risk_rules,
        "effort_curve": effort_curve,
        "verification": verification,
        "two_stage_workflow": two_stage_workflow,
    }


def _load_dir_profiles(directory: Path, *, source: str) -> list[dict[str, Any]]:
    if not directory.is_dir():
        return []
    loaded: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            profile = validate_profile(raw, allow_builtin_id=False, source=source)
            loaded.append(profile)
        except (OSError, ValueError) as exc:
            logging.warning("Skipping invalid %s profile %s: %s", source, path, exc)
    return loaded


class ProfileStore:
    """Registry of built-in, user-defined, and repo-local declarative Domain Profiles."""

    def __init__(self, user_dir: Path | None = None) -> None:
        env_dir = os.environ.get("CODEX_PROFILES_DIR", "").strip()
        if user_dir is not None:
            self.user_dir = Path(user_dir)
        elif env_dir:
            self.user_dir = Path(env_dir)
        else:
            self.user_dir = Path.home() / ".agy-codex-hub" / "profiles"
        self._lock = threading.Lock()

    def list_profiles(self, *, cwd: str | None = None) -> list[dict[str, Any]]:
        profiles: dict[str, dict[str, Any]] = {
            p["id"]: deepcopy(p) for p in BUILTIN_PROFILES
        }
        with self._lock:
            for item in _load_dir_profiles(self.user_dir, source="user"):
                if item["id"] not in BUILTIN_PROFILE_IDS:
                    profiles[item["id"]] = item
        if cwd:
            from codex_mcp.git_audit import _git_root

            root = _git_root(cwd) or cwd
            repo_dir = Path(root) / ".agy-codex" / "profiles"
            for item in _load_dir_profiles(repo_dir, source="repo"):
                if item["id"] not in BUILTIN_PROFILE_IDS and item["id"] not in profiles:
                    profiles[item["id"]] = item
        return list(profiles.values())

    def get_profile(self, profile_id: str, *, cwd: str | None = None) -> dict[str, Any] | None:
        if not isinstance(profile_id, str) or not profile_id.strip():
            return None
        pid = profile_id.strip()
        if pid == NO_PROFILE_ID:
            return deepcopy(UNIVERSAL_COLLAB_PROFILE)
        for profile in self.list_profiles(cwd=cwd):
            if profile["id"] == pid:
                return profile
        return None

    def save_profile(self, raw_profile: dict[str, Any]) -> dict[str, Any]:
        profile = validate_profile(raw_profile, allow_builtin_id=False, source="user")
        target = self.user_dir / f"{profile['id']}.json"
        to_write = {k: v for k, v in profile.items() if k not in {"builtin", "source"}}
        with self._lock:
            from .fs_utils import atomic_write_json

            atomic_write_json(target, to_write, indent=2, ensure_ascii=False, trailing_newline=True, fsync=True)
        return profile

    def delete_profile(self, profile_id: str) -> dict[str, Any]:
        if not isinstance(profile_id, str) or not PROFILE_ID_PATTERN.fullmatch(profile_id.strip()):
            raise ValueError("profile_id must match ^[a-z0-9][a-z0-9_-]{1,47}$.")
        pid = profile_id.strip()
        if pid in BUILTIN_PROFILE_IDS or pid in RESERVED_PROFILE_IDS:
            raise ValueError(f"Built-in or reserved profile '{pid}' cannot be deleted.")
        target = self.user_dir / f"{pid}.json"
        with self._lock:
            existed = target.is_file()
            target.unlink(missing_ok=True)
        return {"deleted": existed, "profile_id": pid}

    def resolve_profile(
        self,
        *,
        task_summary: str = "",
        profile_hint: str | None = None,
        default_profile: str = "auto",
        target_paths: list[str] | None = None,
        cwd: str | None = None,
        has_git_repo: bool | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Deterministically resolve the active Domain Profile and matching metadata."""
        all_profiles = self.list_profiles(cwd=cwd)
        by_id = {p["id"]: p for p in all_profiles}

        if profile_hint is not None:
            hint = profile_hint.strip() if isinstance(profile_hint, str) else ""
            if hint == NO_PROFILE_ID:
                return deepcopy(UNIVERSAL_COLLAB_PROFILE), {
                    "source": "profile_disabled",
                    "confidence": 1.0,
                    "matched_signals": [f"hint:{NO_PROFILE_ID}"],
                }
            if hint and hint != "auto":
                chosen = by_id.get(hint)
                if chosen is None:
                    raise ValueError(
                        f"Unknown profile_hint '{hint}'. Available: {', '.join(sorted(by_id))}."
                    )
                return chosen, {"source": "explicit_hint", "confidence": 1.0, "matched_signals": [f"hint:{hint}"]}

        if isinstance(default_profile, str) and default_profile.strip() == NO_PROFILE_ID:
            return deepcopy(UNIVERSAL_COLLAB_PROFILE), {
                "source": "profile_disabled",
                "confidence": 1.0,
                "matched_signals": [f"default_profile:{NO_PROFILE_ID}"],
            }

        if isinstance(default_profile, str) and default_profile.strip() and default_profile.strip() != "auto":
            chosen = by_id.get(default_profile.strip())
            if chosen is not None:
                return chosen, {
                    "source": "default_pref",
                    "confidence": 1.0,
                    "matched_signals": [f"default_profile:{chosen['id']}"],
                }

        summary_lower = (task_summary or "").lower()
        norm_paths = [p.replace("\\", "/").strip() for p in (target_paths or []) if isinstance(p, str) and p.strip()]

        best_profile: dict[str, Any] | None = None
        best_score = 0.0
        best_signals: list[str] = []

        # Deterministic tie-breaking: specialized profiles checked before general_auto,
        # and custom user/repo profiles get a tiny tie bonus if they match equally strongly.
        priority_order = [
            p for p in all_profiles if p["id"] != "general_auto"
        ] + [by_id["general_auto"]]

        for profile in priority_order:
            signals = profile.get("match_signals") or {}
            if signals.get("requires_git") and has_git_repo is False:
                continue
            score = 0.0
            matched: list[str] = []
            for kw in signals.get("keywords") or []:
                kw_lower = kw.lower()
                if kw_lower in summary_lower:
                    weight = 3.0 if len(kw_lower) >= 4 else 2.0
                    score += weight
                    matched.append(f"kw:{kw}")
            for path in norm_paths:
                base = Path(path).name.lower()
                path_lower = path.lower()
                for pat in signals.get("file_patterns") or []:
                    pat_lower = pat.lower()
                    if fnmatch.fnmatch(base, pat_lower) or fnmatch.fnmatch(path_lower, pat_lower):
                        score += 2.5
                        matched.append(f"path:{pat}")
                        break
            if score > 0 and not profile.get("builtin"):
                score += 0.25
            if score > best_score:
                best_score = score
                best_profile = profile
                best_signals = matched[:8]

        if best_profile is not None and best_score > 0:
            confidence = round(min(0.98, 0.45 + best_score / 12.0), 2)
            return best_profile, {
                "source": "auto_matched",
                "confidence": confidence,
                "matched_signals": best_signals,
            }

        fallback_id = "software_engineering" if (has_git_repo or norm_paths) else "general_auto"
        return by_id[fallback_id], {
            "source": "fallback",
            "confidence": 0.4,
            "matched_signals": [f"fallback:{fallback_id}"],
        }
