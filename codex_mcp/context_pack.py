"""Objective Context Pack validation, Blind Plan v2 anti-anchoring, and Red/Blue Cross-Exam prompts."""

from __future__ import annotations

import json
import os
from pathlib import Path, PureWindowsPath
import re
from typing import Any

from codex_mcp.prefs import validate_session_key


MAX_CONTEXT_PACK_CHARS = 16_384
MAX_DISPUTE_POINTS = 6

# Explicit orchestrator meta-leakage (Plan A drafts, recommendations, leading questions).
# Intentionally DOES NOT match legitimate user engineering phrasing like "新增字段", "第一步",
# "重构为", or "use SQLite instead of Redis" so verbatim user requests are never falsely rejected.
_BLIND_PLAN_META_ANCHORING = re.compile(
    r"\bplan\s*a\b|方案\s*[AB]|方案草稿|"
    r"\b(?:my\s+plan|i\s+propose|i\s+drafted|i\s+recommend|"
    r"we\s+recommend|we\s+decided|preferred\s+approach|do\s+you\s+agree|confirm\s+whether)\b|"
    r"我建议采用|推荐方案|请按以下方案|基于我的方案",
    re.IGNORECASE,
)

# Stricter steering detector applied ONLY to orchestrator-authored `constraints` (not verbatim user_request).
_BLIND_PLAN_CONSTRAINT_STEERING = re.compile(
    r"方案\s*[一二三123]|新增字段|重构为|改为使用|采用.*?实现|第一步|"
    r"\b(?:step\s*1|implement\s+(?:via|with|using)|use\s+\S+\s+instead\s+of|"
    r"use\s+(?:\S+\s+){1,4}(?:as|for|to)\b|"
    r"(?:always\s+)?(?:store|persist|save|cache|route|queue|build)\s+(?:\S+\s+){0,4}(?:in|with|using|via|on)\b|"
    r"add\s+(?:a\s+)?field|create\s+(?:a\s+)?module|architecture\s+should\s+be)\b",
    re.IGNORECASE,
)

_CONTEXT_PACK_ALLOWED_KEYS = frozenset({
    "repo_topology",
    "symbol_signatures",
    "failing_logs",
    "existing_contracts",
    "non_code_sources",
    "measured_metrics",
})


def _latest_host_user_request(session_key: str | None) -> str | None:
    bound_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or os.environ.get("AGY_CONVERSATION_ID")
    if not bound_id or session_key != bound_id:
        raise ValueError(
            "BLIND_PLAN_VIOLATION: blind_plan requires explicit verbatim user_request "
            "(host transcript fallback is only allowed for the verified active host conversation)."
        )
    try:
        key = validate_session_key(session_key)
        brain = Path(os.environ.get("AGY_APP_DATA_DIR") or Path.home() / ".gemini" / "antigravity") / "brain"
        expected = brain.resolve() / key / ".system_generated" / "logs" / "transcript.jsonl"
        transcript = expected.resolve()
        if key != bound_id or transcript != expected or not transcript.is_file():
            return None
        with transcript.open("rb") as stream:
            start = max(0, stream.seek(0, os.SEEK_END) - 262_144)
            stream.seek(start)
            if start:
                stream.readline()
            lines = stream.read(262_144).splitlines()
    except (OSError, ValueError, RuntimeError):
        return None
    for line in reversed(lines):
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(record, dict):
            continue
        message = record.get("message")
        turn = message if isinstance(message, dict) else record
        if turn.get("role", record.get("role")) != "user":
            continue
        content = turn.get("content", turn.get("text", message))
        if isinstance(content, list):
            content = "\n".join(
                part["text"] for part in content if isinstance(part, dict)
                and part.get("type") == "text" and isinstance(part.get("text"), str)
            )
        if isinstance(content, str) and content.strip():
            return content
    return None


def validate_context_paths(context_paths: list[str] | None, *, cwd: str | None = None) -> list[str]:
    if context_paths is None:
        return []
    if not isinstance(context_paths, list) or len(context_paths) > 32 or any(
        not isinstance(value, str) for value in context_paths
    ):
        raise ValueError("BLIND_PLAN_VIOLATION: context_paths must be an array of at most 32 strings.")
    paths: list[str] = []
    base = Path(cwd or os.getcwd()).resolve()
    for raw in context_paths:
        relative = raw.replace("\\", "/")
        windows_path = PureWindowsPath(relative)
        if (
            not raw or len(raw) > 260 or raw != raw.strip() or windows_path.anchor or ".." in windows_path.parts
            or not re.fullmatch(r"[\w./ -]+", relative) or _BLIND_PLAN_META_ANCHORING.search(raw)
        ):
            raise ValueError("BLIND_PLAN_VIOLATION: context_paths must contain safe repo-relative paths.")
        try:
            target = (base / relative).resolve()
            valid = target.is_relative_to(base) and (" " not in raw or target.exists())
        except (OSError, RuntimeError, ValueError):
            valid = False
        if not valid:
            raise ValueError("BLIND_PLAN_VIOLATION: context_paths must contain safe repo-relative paths.")
        paths.append(relative)
    return paths


def validate_context_pack(
    context_pack: Any,
    *,
    blind_mode: bool = False,
) -> dict[str, Any] | None:
    """Validate and bound a neutral factual Objective Context Pack."""
    if context_pack is None:
        return None
    if not isinstance(context_pack, dict):
        raise ValueError("CONTEXT_PACK_INVALID: context_pack must be a JSON object.")
    unknown = set(context_pack.keys()) - _CONTEXT_PACK_ALLOWED_KEYS
    if unknown:
        raise ValueError(
            f"CONTEXT_PACK_INVALID: unsupported keys {', '.join(sorted(unknown))}. "
            f"Allowed: {', '.join(sorted(_CONTEXT_PACK_ALLOWED_KEYS))}."
        )

    cleaned: dict[str, Any] = {}
    for str_key, limit in (("repo_topology", 4000), ("failing_logs", 4000)):
        if str_key in context_pack and context_pack[str_key] is not None:
            val = context_pack[str_key]
            if not isinstance(val, str):
                raise ValueError(f"CONTEXT_PACK_INVALID: {str_key} must be a string.")
            val = val.strip()
            if val:
                if blind_mode and _BLIND_PLAN_META_ANCHORING.search(val):
                    raise ValueError(
                        f"BLIND_PLAN_ANCHORING_REJECTED: detected orchestrator proposal framing in context_pack.{str_key}."
                    )
                cleaned[str_key] = val[:limit]

    for list_key, max_items, max_chars in (
        ("symbol_signatures", 40, 300),
        ("existing_contracts", 20, 400),
        ("non_code_sources", 20, 500),
    ):
        if list_key in context_pack and context_pack[list_key] is not None:
            raw_list = context_pack[list_key]
            if not isinstance(raw_list, list) or len(raw_list) > max_items:
                raise ValueError(f"CONTEXT_PACK_INVALID: {list_key} must be an array of at most {max_items} strings.")
            items: list[str] = []
            for entry in raw_list:
                if not isinstance(entry, str) or not entry.strip():
                    raise ValueError(f"CONTEXT_PACK_INVALID: {list_key} items must be non-empty strings.")
                text = entry.strip()[:max_chars]
                if blind_mode and _BLIND_PLAN_META_ANCHORING.search(text):
                    raise ValueError(
                        f"BLIND_PLAN_ANCHORING_REJECTED: detected orchestrator proposal framing in context_pack.{list_key}."
                    )
                items.append(text)
            if items:
                cleaned[list_key] = items

    if "measured_metrics" in context_pack and context_pack["measured_metrics"] is not None:
        metrics = context_pack["measured_metrics"]
        if not isinstance(metrics, dict) or len(metrics) > 30:
            raise ValueError("CONTEXT_PACK_INVALID: measured_metrics must be an object with at most 30 entries.")
        norm_metrics: dict[str, Any] = {}
        for key, value in metrics.items():
            if not isinstance(key, str) or not key.strip() or len(key) > 80:
                raise ValueError("CONTEXT_PACK_INVALID: measured_metrics keys must be short non-empty strings.")
            if value is not None and not isinstance(value, (str, int, float, bool)):
                raise ValueError(f"CONTEXT_PACK_INVALID: measured_metrics[{key!r}] must be a scalar value.")
            if isinstance(value, str):
                value = value.strip()[:240]
                if blind_mode and _BLIND_PLAN_META_ANCHORING.search(value):
                    raise ValueError(
                        "BLIND_PLAN_ANCHORING_REJECTED: detected orchestrator proposal framing in context_pack.measured_metrics."
                    )
            norm_metrics[key.strip()] = value
        if norm_metrics:
            cleaned["measured_metrics"] = norm_metrics

    if not cleaned:
        return None
    serialized = json.dumps(cleaned, ensure_ascii=False)
    if len(serialized) > MAX_CONTEXT_PACK_CHARS:
        raise ValueError(
            f"CONTEXT_PACK_INVALID: serialized context_pack exceeds {MAX_CONTEXT_PACK_CHARS} characters."
        )
    return cleaned


def format_context_pack_block(context_pack: dict[str, Any] | None) -> str:
    if not context_pack:
        return ""
    return (
        "\n\n[Objective Context Pack — Pre-Verified Neutral Facts]\n"
        + json.dumps(context_pack, ensure_ascii=False, indent=2)
    )


def validate_and_build_blind_plan_prompt(
    *,
    prompt: str | None = None,
    thread_id: str | None = None,
    user_request: str | None = None,
    context_paths: list[str] | None = None,
    constraints: list[str] | None = None,
    context_pack: dict[str, Any] | None = None,
    profile: dict[str, Any] | None = None,
    session_key: str | None = None,
    cwd: str | None = None,
) -> tuple[str, str]:
    """Validate blind Plan B inputs and build a neutral first-principles prompt.

    V2 anti-anchoring keeps `user_request` safe for genuine user technical phrasing
    (rejecting only explicit orchestrator meta-leakage such as 'Plan A' / 'I propose'),
    while strictly checking orchestrator-authored `constraints` and `context_pack`.
    """
    if thread_id:
        raise ValueError("BLIND_PLAN_VIOLATION: blind_plan requires a brand-new isolated read-only thread; thread_id is forbidden.")
    if prompt is not None:
        raise ValueError("BLIND_PLAN_VIOLATION: blind_plan forbids free-form prompt; pass verbatim user_request, context_paths, context_pack, and objective constraints.")
    if constraints is not None and (
        not isinstance(constraints, list) or len(constraints) > 20 or any(not isinstance(value, str) for value in constraints)
    ):
        raise ValueError("BLIND_PLAN_VIOLATION: constraints must be an array of at most 20 strings.")

    source = "verbatim_input"
    if user_request is None:
        user_request = _latest_host_user_request(session_key)
        source = "host_transcript"
    if not isinstance(user_request, str) or not user_request.strip():
        raise ValueError("BLIND_PLAN_VIOLATION: blind_plan requires a non-empty user_request or a host transcript user turn.")

    constraints = constraints or []
    if _BLIND_PLAN_META_ANCHORING.search(user_request):
        raise ValueError(
            "BLIND_PLAN_ANCHORING_REJECTED: detected orchestrator proposal/meta-leakage in user_request; "
            "pass only the verbatim user request."
        )
    if any(
        len(value.splitlines()) > 1
        or _BLIND_PLAN_META_ANCHORING.search(value)
        or _BLIND_PLAN_CONSTRAINT_STEERING.search(value)
        for value in constraints
    ):
        raise ValueError(
            "BLIND_PLAN_ANCHORING_REJECTED: detected orchestrator proposal/leading framing in constraints; "
            "pass only single-line objective external constraints."
        )

    paths = validate_context_paths(context_paths, cwd=cwd)
    validated_pack = validate_context_pack(context_pack, blind_mode=True)

    inputs: dict[str, Any] = {
        "user_request": user_request,
        "context_paths": paths,
        "constraints": constraints,
    }
    if validated_pack is not None:
        inputs["context_pack"] = validated_pack
    if isinstance(profile, dict) and profile.get("id"):
        inputs["domain_profile"] = {
            "id": profile["id"],
            "name": profile.get("name", profile["id"]),
            "verification_mode": (profile.get("verification") or {}).get("mode", "code_diff"),
        }

    return (
        "Develop an independent architecture or solution plan (Plan B) from first principles for the user request below. "
        "Use the pre-verified neutral facts in context_pack (when provided) to skip redundant discovery, and inspect "
        "listed repo-relative context_paths read-only as needed. Keep the workspace read-only. "
        "Present your own concrete proposal, list at least one rejected alternative with rationale, "
        "call out top edge-case risks, and explicitly note any irreversible decisions.\n\n"
        + json.dumps(inputs, ensure_ascii=False),
        source,
    )


def validate_and_build_cross_exam_prompt(
    *,
    dispute_points: Any,
    consensus_summary: str | None = None,
    context_pack: dict[str, Any] | None = None,
    context_paths: list[str] | None = None,
    profile: dict[str, Any] | None = None,
    cwd: str | None = None,
) -> tuple[str, int]:
    """Validate Red/Blue Cross-Exam inputs and construct a concise structured JSON prompt."""
    if not isinstance(dispute_points, list) or not (1 <= len(dispute_points) <= MAX_DISPUTE_POINTS):
        raise ValueError(f"CROSS_EXAM_INVALID: dispute_points must contain 1..{MAX_DISPUTE_POINTS} items.")
    normalized_disputes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(dispute_points, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"CROSS_EXAM_INVALID: dispute_points[{idx - 1}] must be an object.")
        fid = str(item.get("id") or f"fork_{idx}").strip()
        if not fid or fid in seen_ids or len(fid) > 40:
            raise ValueError(f"CROSS_EXAM_INVALID: duplicate or invalid fork id {fid!r}.")
        seen_ids.add(fid)
        dimension = item.get("dimension")
        option_a = item.get("option_a")
        option_b = item.get("option_b")
        for fname, fval in (("dimension", dimension), ("option_a", option_a), ("option_b", option_b)):
            if not isinstance(fval, str) or not fval.strip():
                raise ValueError(f"CROSS_EXAM_INVALID: dispute_points[{fid}].{fname} must be a non-empty string.")
        entry: dict[str, Any] = {
            "id": fid,
            "dimension": dimension.strip()[:160],
            "option_a": option_a.strip()[:600],
            "option_b": option_b.strip()[:600],
        }
        question = item.get("question")
        if isinstance(question, str) and question.strip():
            entry["question"] = question.strip()[:300]
        normalized_disputes.append(entry)

    paths = validate_context_paths(context_paths, cwd=cwd)
    validated_pack = validate_context_pack(context_pack, blind_mode=False)

    payload: dict[str, Any] = {
        "dispute_points": normalized_disputes,
    }
    if isinstance(consensus_summary, str) and consensus_summary.strip():
        payload["consensus_summary"] = consensus_summary.strip()[:1200]
    if paths:
        payload["context_paths"] = paths
    if validated_pack is not None:
        payload["context_pack"] = validated_pack
    if isinstance(profile, dict) and profile.get("id"):
        payload["domain_profile"] = {
            "id": profile["id"],
            "blocker_rubric": (profile.get("verification") or {}).get("blocker_rubric", []),
        }

    prompt = (
        "You are conducting a concise, high-signal Red/Blue adversarial cross-examination (read-only). "
        "Do NOT re-litigate items in consensus_summary. Evaluate ONLY the listed dispute_points objectively from "
        "first principles and concrete failure modes—do not blindly favor Option A or Option B.\n\n"
        "Output a valid JSON code block (```json ... ```) with exact schema:\n"
        "{\n"
        '  "fork_verdicts": [\n'
        "    {\n"
        '      "id": "<fork id>",\n'
        '      "chosen": "option_a" | "option_b" | "hybrid",\n'
        '      "strongest_counterargument": "Best argument AGAINST the chosen option",\n'
        '      "failure_mode_if_wrong": "Concrete blast radius if this decision proves wrong",\n'
        '      "hybrid_proposal": "Optional synthesis if hybrid, else empty string",\n'
        '      "reversible": true | false\n'
        "    }\n"
        "  ],\n"
        '  "hidden_risks": ["Unmentioned cross-cutting risk 1"]\n'
        "}\n\n"
        + json.dumps(payload, ensure_ascii=False)
    )
    return prompt, len(normalized_disputes)


def parse_cross_exam_response(text: str) -> dict[str, Any]:
    """Parse structured Red/Blue Cross-Exam JSON output safely."""
    stripped = (text or "").strip()
    candidates = [stripped]
    fence_start = stripped.find("```json")
    if fence_start != -1:
        body_start = fence_start + len("```json")
        fence_end = stripped.find("```", body_start)
        if fence_end != -1:
            candidates.append(stripped[body_start:fence_end].strip())
    elif not stripped.startswith(("{", "[")):
        first_brace = stripped.find("{")
        last_brace = stripped.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            candidates.append(stripped[first_brace : last_brace + 1])

    def reject_json_constant(value: str) -> Any:
        raise ValueError(f"Invalid JSON constant: {value}")

    for candidate in candidates:
        try:
            parsed = json.loads(candidate, parse_constant=reject_json_constant)
        except (ValueError, RecursionError):
            continue
        if not isinstance(parsed, dict):
            break
        verdicts = parsed.get("fork_verdicts")
        hidden_risks = parsed.get("hidden_risks", [])
        if not isinstance(verdicts, list) or not isinstance(hidden_risks, list):
            break
        clean_verdicts: list[dict[str, Any]] = []
        valid = True
        for item in verdicts:
            if not isinstance(item, dict):
                valid = False
                break
            chosen = item.get("chosen")
            fid = item.get("id")
            if not isinstance(fid, str) or not fid.strip() or chosen not in ("option_a", "option_b", "hybrid"):
                valid = False
                break
            clean_verdicts.append({
                "id": fid.strip(),
                "chosen": chosen,
                "strongest_counterargument": str(item.get("strongest_counterargument") or "").strip(),
                "failure_mode_if_wrong": str(item.get("failure_mode_if_wrong") or "").strip(),
                "hybrid_proposal": str(item.get("hybrid_proposal") or "").strip(),
                "reversible": bool(item.get("reversible", True)),
            })
        if valid and clean_verdicts:
            return {
                "structured": True,
                "fork_verdicts": clean_verdicts,
                "hidden_risks": [str(r).strip() for r in hidden_risks if str(r).strip()],
            }

    return {
        "structured": False,
        "fork_verdicts": [],
        "hidden_risks": [],
        "raw_summary": stripped[:600],
    }
