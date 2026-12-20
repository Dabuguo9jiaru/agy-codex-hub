"""L3 High-Leverage Human Decision Diff Card & ask_question formatter."""

from __future__ import annotations

from copy import deepcopy
from typing import Any


def build_decision_card(
    *,
    goal: str,
    profile_id: str = "general_auto",
    consensus_points: list[str] | None = None,
    forks: list[dict[str, Any]] | None = None,
    ambiguity_questions: list[dict[str, Any] | str] | None = None,
    cross_exam_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fold consensus and highlight only irreversible/high-leverage forks for rapid human sign-off."""
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("Parameter 'goal' must be a non-empty string.")
    goal_text = goal.strip()[:400]

    consensus = [
        item.strip() for item in (consensus_points or [])
        if isinstance(item, str) and item.strip()
    ][:12]

    verdicts_by_id: dict[str, dict[str, Any]] = {}
    hidden_risks: list[str] = []
    if isinstance(cross_exam_result, dict):
        for v in cross_exam_result.get("fork_verdicts") or []:
            if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"].strip():
                verdicts_by_id[v["id"].strip()] = v
        hidden_risks = [
            str(r).strip() for r in (cross_exam_result.get("hidden_risks") or [])
            if str(r).strip()
        ][:8]

    normalized_forks: list[dict[str, Any]] = []
    for idx, raw in enumerate(forks or [], start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"forks[{idx - 1}] must be an object.")
        fid = str(raw.get("id") or f"fork_{idx}").strip()
        dimension = str(raw.get("dimension") or "").strip()
        option_a = str(raw.get("option_a") or "").strip()
        option_b = str(raw.get("option_b") or "").strip()
        if not dimension or not option_a or not option_b:
            raise ValueError(f"Fork {fid!r} requires non-empty dimension, option_a, and option_b.")

        ce = verdicts_by_id.get(fid)
        rec = str(raw.get("recommendation") or (ce.get("chosen") if ce else "option_a")).strip().lower()
        if rec not in ("option_a", "option_b", "hybrid"):
            rec = "option_a"
        reversible = bool(raw.get("reversible", ce.get("reversible", True) if ce else True))
        hybrid = str(raw.get("hybrid_proposal") or (ce.get("hybrid_proposal") if ce else "") or "").strip()
        trade_offs = str(raw.get("trade_offs") or "").strip()
        counterargument = str(
            raw.get("strongest_counterargument") or (ce.get("strongest_counterargument") if ce else "") or ""
        ).strip()
        failure_mode = str(
            raw.get("failure_mode_if_wrong") or (ce.get("failure_mode_if_wrong") if ce else "") or ""
        ).strip()

        normalized_forks.append({
            "id": fid,
            "dimension": dimension[:160],
            "option_a": option_a[:400],
            "option_b": option_b[:400],
            "hybrid_proposal": hybrid[:400],
            "trade_offs": trade_offs[:400],
            "recommendation": rec,
            "reversible": reversible,
            "cross_exam_verdict": ce.get("chosen") if ce else None,
            "strongest_counterargument": counterargument[:300],
            "failure_mode_if_wrong": failure_mode[:300],
        })

    # Prioritize irreversible forks first so high-blast-radius decisions surface immediately.
    normalized_forks.sort(key=lambda item: (1 if item["reversible"] else 0))

    # Build ready-to-use ask_question payloads (max 4 high-leverage questions).
    ask_questions: list[dict[str, Any]] = []
    for raw_q in (ambiguity_questions or [])[:2]:
        if isinstance(raw_q, str) and raw_q.strip():
            ask_questions.append({
                "question": raw_q.strip()[:240],
                "is_multi_select": False,
                "options": ["(Recommended) Proceed with sensible default", "Specify custom requirement"],
            })
        elif isinstance(raw_q, dict) and isinstance(raw_q.get("question"), str) and raw_q["question"].strip():
            opts = [str(o).strip() for o in (raw_q.get("options") or []) if str(o).strip()]
            if len(opts) >= 2:
                ask_questions.append({
                    "question": raw_q["question"].strip()[:240],
                    "is_multi_select": bool(raw_q.get("is_multi_select", False)),
                    "options": opts[:4],
                })

    for fork in normalized_forks:
        if len(ask_questions) >= 4:
            break
        rec = fork["recommendation"]
        options: list[str] = []
        opt_a = f"方案 A：{fork['option_a']}"
        opt_b = f"方案 B：{fork['option_b']}"
        opt_h = f"融合方案：{fork['hybrid_proposal']}" if fork["hybrid_proposal"] else ""

        if rec == "hybrid" and opt_h:
            options.append(f"(Recommended) {opt_h}")
            options.append(opt_a)
            options.append(opt_b)
        elif rec == "option_b":
            options.append(f"(Recommended) {opt_b}")
            options.append(opt_a)
            if opt_h:
                options.append(opt_h)
        else:
            options.append(f"(Recommended) {opt_a}")
            options.append(opt_b)
            if opt_h:
                options.append(opt_h)

        tag = "[不可逆关键决策]" if not fork["reversible"] else "[可逆权衡]"
        ask_questions.append({
            "question": f"{tag} {fork['dimension']}",
            "is_multi_select": False,
            "options": options,
        })

    # Render concise Markdown Decision Diff Card.
    md_lines = [
        f"### 决策分歧卡（Decision Diff Card · `{profile_id}`）",
        f"**目标**：{goal_text}",
        "",
    ]
    if consensus:
        md_lines.append(f"**已折叠共识（{len(consensus)} 项，双模型一致默认采纳）**：" + "；".join(consensus))
        md_lines.append("")
    if normalized_forks:
        md_lines.append("| 关键分歧 | 性质 | 方案 A | 方案 B | 推荐与反方风险 |")
        md_lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for fork in normalized_forks:
            rev = "不可逆" if not fork["reversible"] else "可逆"
            rec_label = {
                "option_a": "推荐 A",
                "option_b": "推荐 B",
                "hybrid": "推荐融合",
            }[fork["recommendation"]]
            risk_note = fork["strongest_counterargument"] or fork["failure_mode_if_wrong"] or fork["trade_offs"] or "-"
            md_lines.append(
                f"| {fork['dimension']} | {rev} | {fork['option_a']} | {fork['option_b']} | **{rec_label}**（{risk_note}） |"
            )
        md_lines.append("")
    if hidden_risks:
        md_lines.append("**红蓝互质发现的隐藏风险**：")
        for r in hidden_risks:
            md_lines.append(f"- {r}")

    return {
        "goal": goal_text,
        "profile_id": profile_id,
        "consensus_count": len(consensus),
        "consensus_points": consensus,
        "fork_count": len(normalized_forks),
        "irreversible_fork_count": sum(1 for f in normalized_forks if not f["reversible"]),
        "forks": deepcopy(normalized_forks),
        "hidden_risks": hidden_risks,
        "ask_question_payload": ask_questions,
        "markdown": "\n".join(md_lines).strip(),
    }
