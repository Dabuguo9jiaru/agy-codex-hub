"""Declarative domain profiles for universal and specialized AGY x Codex orchestration."""

from __future__ import annotations

from copy import deepcopy
import fnmatch
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any

from codex_mcp.git_audit import _git_root


PROFILE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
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
    },
    {
        "id": "research_writing",
        "name": "Research & Technical Writing",
        "name_zh": "学术科研与技术写作",
        "description": "Research papers, peer review/rebuttal, literature synthesis, technical RFCs, and structured reports.",
        "description_zh": "论文构思与写作、审稿与 Rebuttal、文献综述、技术 RFC 与深度研究报告。",
        "builtin": True,
        "source": "builtin",
        "risk_floor": "low",
        "match_signals": {
            "keywords": [
                "paper", "manuscript", "abstract", "rebuttal", "reviewer", "literature", "survey",
                "citation", "bibtex", "latex", "rfc", "design doc", "thesis", "experiment design",
                "论文", "科研", "审稿", "综述", "文献", "实验设计", "引言", "润色", "技术文档", "报告",
            ],
            "file_patterns": ["*.tex", "*.bib", "*.md", "*.rst", "*.docx", "*.pdf"],
            "requires_git": False,
        },
        "capability_split": {
            "antigravity_owns": [
                "literature_search_and_grounding",
                "narrative_structure_and_drafting",
                "figure_and_visual_synthesis",
                "citation_and_evidence_mapping",
            ],
            "codex_owns": [
                "adversarial_reviewer_2_critique",
                "mathematical_and_logical_verification",
                "experimental_control_and_ablation_audit",
                "counterexample_generation",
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
                "Unsupported factual/quantitative claims or fabricated/mismatched citations",
                "Logical gap between problem statement, method mechanism, and evaluation evidence",
                "Overclaiming beyond experimental evidence or missing critical baselines/ablations",
            ],
        },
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
    },
)

BUILTIN_PROFILE_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in BUILTIN_PROFILES}
BUILTIN_PROFILE_IDS: frozenset[str] = frozenset(BUILTIN_PROFILE_MAP.keys())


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
    if pid == "auto":
        raise ValueError("profile.id 'auto' is reserved.")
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
        for profile in self.list_profiles(cwd=cwd):
            if profile["id"] == pid:
                return profile
        return None

    def save_profile(self, raw_profile: dict[str, Any]) -> dict[str, Any]:
        profile = validate_profile(raw_profile, allow_builtin_id=False, source="user")
        target = self.user_dir / f"{profile['id']}.json"
        to_write = {k: v for k, v in profile.items() if k not in {"builtin", "source"}}
        with self._lock:
            self.user_dir.mkdir(parents=True, exist_ok=True)
            temp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.user_dir, prefix=target.name + ".", delete=False
                ) as fh:
                    temp_path = Path(fh.name)
                    json.dump(to_write, fh, ensure_ascii=False, indent=2)
                    fh.write("\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(temp_path, target)
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)
        return profile

    def delete_profile(self, profile_id: str) -> dict[str, Any]:
        if not isinstance(profile_id, str) or not PROFILE_ID_PATTERN.fullmatch(profile_id.strip()):
            raise ValueError("profile_id must match ^[a-z0-9][a-z0-9_-]{1,47}$.")
        pid = profile_id.strip()
        if pid in BUILTIN_PROFILE_IDS:
            raise ValueError(f"Built-in profile '{pid}' cannot be deleted.")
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
            if hint and hint != "auto":
                chosen = by_id.get(hint)
                if chosen is None:
                    raise ValueError(
                        f"Unknown profile_hint '{hint}'. Available: {', '.join(sorted(by_id))}."
                    )
                return chosen, {"source": "explicit_hint", "confidence": 1.0, "matched_signals": [f"hint:{hint}"]}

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
