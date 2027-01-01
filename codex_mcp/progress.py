"""Bounded, display-safe progress for one app-server turn."""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from datetime import datetime
import hashlib
from pathlib import PurePosixPath, PureWindowsPath
import re
from typing import Any


_SECRET = re.compile(
    r"""(?i)(\bbearer\s+|\bbasic\s+|"""
    r"""\b(?:x-api-key|api-key|authorization|x-auth-token)\s*:\s*(?:bearer\s+|basic\s+)?|"""
    r"""--(?:[\w-]*(?:token|api[-_]?key|secret|password|passwd|auth|credential))(?:\s*=\s*|\s+)|"""
    r"""\b\w*(?:key|secret|token|password|passwd)\s*=\s*)("[^"]*"?|'[^']*'?|[^\s;&|]+)"""
)
_JSON_SECRET = re.compile(
    r"""(?i)("(?:[^"]*(?:key|secret|token|password|passwd|auth|credential)[^"]*)"\s*:\s*")([^"]*"?)"""
)
_CURL_USER = re.compile(
    r"""(?i)((?:^|\s)(?:-u|--user)(?:\s*=\s*|\s+))("[^"]*:[^"]*"?|'[^']*:[^']*'?|[^\s;&|'"]+:[^\s;&|'"]+)"""
)
_URL = re.compile(r"(?i)(https?://)[^/\s@]+:[^/\s@]*(@|$)")
_ROUTER_TOKEN_PATH = re.compile(r"(/r/)[A-Za-z0-9_-]{8,128}(?=/|\s|$|[\"'])")
_BOLD_PROSE = re.compile(r"\*\*([^\s*/](?:[^*\n]*[^\s*/])?)\*\*")
_COMPOUND_OP = re.compile(r"(?:&&|\|\||[;|\n])")
_MAX_ACTIVE_ITEMS = 128
_MAX_BUFFERS = 64
_MAX_BUFFER_INDEXES = 8
_MAX_TRACKED_FILES = 512


def _redact(text: str) -> str:
    def mask(match: re.Match) -> str:
        prefix, value = match.groups()
        # Keep quote boundaries so subsequent deltas are still part of a secret.
        if value and value[0] in ("'", '"'):
            quote = value[0]
            return prefix + quote + "[REDACTED]" + (quote if len(value) > 1 and value.endswith(quote) else "")
        return prefix + "[REDACTED]"

    def mask_json(match: re.Match) -> str:
        prefix, value = match.groups()
        return prefix + "[REDACTED]" + ('"' if value.endswith('"') else "")

    # Retain the colon on an unfinished URL so the next chunk is redacted too.
    text = _URL.sub(lambda m: m[1] + ("[REDACTED]@" if m[2] else "[REDACTED]:"), text)
    text = _ROUTER_TOKEN_PATH.sub(r"\1[REDACTED]", text)
    text = _JSON_SECRET.sub(mask_json, text)
    text = _CURL_USER.sub(mask, text)
    return _SECRET.sub(mask, text)


_AUTH_HEADER = re.compile(
    r"""(?i)((?:\b|_)authorization["']?\s*[:=]\s*["']?(?:[A-Za-z0-9._-]+\s+)?)[^\r\n"'}]+"""
)
_EXTENDED_SECRET = re.compile(
    r"""(?i)((?:\b|_)(?:authorization|(?:x[-_])?api[-_ ]?key|(?:(?:oauth|access|refresh|id)[-_ ]?)?token)"""
    r"""["']?\s*[:=]\s*["']?(?:(?:bearer|basic|token|oauth)\s+)?)[^\s"',;&}]+"""
)
_RAW_TOKEN = re.compile(r"\b(?:sk-[\w-]+|ya29\.[\w.-]+|eyJ[\w-]+\.[\w-]+\.[\w-]+)")


def redact_sensitive_text(text: str) -> str:
    redacted = _AUTH_HEADER.sub(r"\1[REDACTED]", text)
    redacted = _EXTENDED_SECRET.sub(r"\1[REDACTED]", redacted)
    redacted = _RAW_TOKEN.sub("[REDACTED]", redacted)
    redacted = _ROUTER_TOKEN_PATH.sub(r"\1[REDACTED]", redacted)
    return _redact(redacted)


def sanitize(text: str, limit: int = 240) -> str:
    return _redact(text).strip()[:limit]


def _bound_item_id(uid: str) -> str:
    clean = sanitize(uid, 128)
    if len(uid) > 128:
        digest = hashlib.sha256(uid.encode("utf-8", errors="ignore")).hexdigest()[:16]
        return f"{clean[:96]}#{digest}"
    return clean


def _headline(text: str, *, strip_markdown_bold: bool = False) -> str:
    line = text.strip().partition("\n")[0]
    if strip_markdown_bold:
        line = _BOLD_PROSE.sub(r"\1", line)
    return sanitize(line, 160)


def _is_compound_command(command: str) -> bool:
    in_quote: str | None = None
    escaped = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if in_quote:
            if ch == "\\" and in_quote == '"':
                escaped = True
            elif ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_quote = ch
        elif ch in (";", "|", "\n"):
            return True
        elif ch == "&" and i + 1 < n and command[i + 1] == "&":
            return True
        i += 1
    return False


def _relative(path: str, cwd: str) -> str:
    cls = PureWindowsPath if "\\" in path or "\\" in cwd or re.match(r"^\w:", path) else PurePosixPath
    value = cls(_redact(path))
    if cwd and value.is_relative_to(cls(cwd)):
        value = value.relative_to(cls(cwd))
    return sanitize(value.as_posix()) if path else ""


_WORD = re.compile(r'''"[^"]*"|'[^']*'|[^\s|;&]+''')
_SHELL_FLAGS = {
    "powershell": ("-command", "-c"), "pwsh": ("-command", "-c"),
    "cmd": ("/c",), "bash": ("-lc", "-c"), "sh": ("-lc", "-c"),
}


def _unwrap_shell(command: str) -> str:
    unwrapped = _redact(command or "").strip()
    while True:
        tokens = list(_WORD.finditer(unwrapped))
        if not tokens:
            return ""
        words = [t.group().strip("\"'") for t in tokens]
        exe = PureWindowsPath(words[0]).name.lower().removesuffix(".exe").removesuffix(".cmd")
        flags = _SHELL_FLAGS.get(exe)
        if not flags:
            return unwrapped
        flag = next((t for t in tokens[1:] if t.group().lower() in flags), None)
        if not flag:
            return unwrapped
        unwrapped = unwrapped[flag.end():].strip()
        if len(unwrapped) >= 2 and unwrapped[0] == unwrapped[-1] and unwrapped[0] in "\"'":
            unwrapped = unwrapped[1:-1].strip()


def _command_action(item: dict, cwd: str) -> tuple[str, str, bool]:
    unwrapped = _unwrap_shell(item.get("command") or "")
    compound = _is_compound_command(unwrapped)
    for part in item.get("commandActions") or []:
        kind = part.get("type")
        if kind == "read":
            return "read_file", _relative(part.get("path") or part.get("name") or "", cwd), compound
        if kind == "listFiles":
            return "list_files", _relative(part.get("path") or ".", cwd), compound
        if kind == "search":
            return "search_code", part.get("query") or _relative(part.get("path") or "", cwd), compound

    command = unwrapped
    tokens = list(_WORD.finditer(command))
    if not tokens:
        return "run_command", "", compound
    words = [t.group().strip("\"'") for t in tokens]
    exe = PureWindowsPath(words[0]).name.lower().removesuffix(".exe").removesuffix(".cmd")

    args = [word.lower() for word in words[1:]]
    if exe in ("python", "python3", "py") and args[:1] == ["-m"] and len(args) > 1:
        exe, args = args[1], args[2:]
    elif exe == "npx" and args:
        exe, args = args[0], args[1:]
    if exe in ("pytest", "unittest", "vitest", "jest") or (
        exe in ("npm", "cargo", "go") and args[:1] == ["test"]
    ):
        return "run_tests", command, compound
    if (exe in ("tsc", "vite", "eslint", "ruff", "mypy", "flake8")
            or (exe == "npm" and args[:2] == ["run", "build"])
            or (exe == "cargo" and args[:1] == ["build"])):
        return "run_build", command, compound
    if exe == "git" and args and args[0] in ("status", "diff", "log", "show", "blame", "branch", "rev-parse"):
        return "git_op", command, compound
    # Ignore later pipeline stages when selecting the primary file or query.
    operands = []
    for i, token in enumerate(tokens[1:], 1):
        if command[tokens[i - 1].end():token.start()].strip():
            break
        if not words[i].startswith("-"):
            operands.append(words[i])
    if exe in ("rg", "grep", "select-string"):
        return "search_code", operands[0] if operands else command, compound
    if exe in ("get-content", "cat", "head", "tail", "sed"):
        if not operands:
            return "read_file", command, compound
        path = operands[0] if exe in ("get-content", "cat") else operands[-1]
        return "read_file", _relative(path, cwd), compound
    if exe in ("get-childitem", "ls", "dir", "find"):
        return "list_files", _relative(operands[0], cwd) if operands else ".", compound
    return "run_command", command, compound


def _normalize_token_usage(raw: dict | None) -> dict[str, int] | None:
    if not isinstance(raw, dict) or not raw:
        return None
    usage = {}
    for key in ("inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens", "totalTokens"):
        name = re.sub(r"[A-Z]", lambda m: "_" + m[0].lower(), key)
        value = raw.get(key, raw.get(name))
        if value is not None:
            usage[name] = max(0, int(value))
    if not usage:
        return None
    for key in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens"):
        usage.setdefault(key, 0)
    usage.setdefault("total_tokens", usage["input_tokens"] + usage["output_tokens"])
    return usage


def initial_progress() -> dict:
    return {
        "progress_revision": 0, "progress_note": "running", "steps": [], "step_count": 0,
        "plan": [], "plan_explanation": None, "plan_done": 0, "plan_total": 0, "plan_truncated": False,
        "current_stage": "preparing", "stages_seen": ["preparing"],
        "activity_stats": dict.fromkeys((
            "total_actions", "completed_actions", "failed_actions", "reads", "searches", "commands",
            "edits", "files_touched", "mcp_tools", "web_searches", "reasoning",
        ), 0),
        "token_usage": None, "token_usage_scope": None,
    }


PROGRESS_FIELDS = tuple(initial_progress())


def copy_progress(snap: dict) -> dict:
    return deepcopy({k: snap[k] for k in PROGRESS_FIELDS if k in snap})


_COUNTERS = {
    "read_file": "reads", "list_files": "reads", "search_code": "searches",
    "run_command": "commands", "git_op": "commands", "run_tests": "commands", "run_build": "commands",
    "edit_file": "edits", "create_file": "edits", "delete_file": "edits",
    "mcp_tool": "mcp_tools", "web_search": "web_searches", "reasoning": "reasoning",
}
_STAGES = {
    "git_op": "exploring", "view_image": "exploring",
    "reads": "exploring", "searches": "exploring", "web_searches": "exploring",
    "edits": "editing", "run_tests": "verifying", "run_build": "verifying",
    "final_answer": "responding",
}


class TurnProgressTracker:
    """Single writer (the turn loop). Only detached snapshots cross thread boundaries."""

    def __init__(self, cwd: str = "", active_window: int = 20, history_window: int = 10,
                 max_plan_steps: int = 24):
        self.cwd = cwd
        self.active_window = active_window
        self.history_window = history_window
        self.max_plan_steps = max_plan_steps
        self._state = initial_progress()
        self._active: dict[str, dict] = {}
        self._active_compound: dict[str, bool] = {}
        self._terminal_ids: set[str] = set()
        self._terminal_order: deque[str] = deque(maxlen=1024)
        self._files: set[str] = set()
        self._buffers: dict[str, dict[int, str]] = {}
        self._silent: dict | None = None
        self._baseline = None
        self.thread_total = None
        self._reset = False

    def snapshot(self, for_history: bool = False) -> dict:
        window = self.history_window if for_history else self.active_window
        rows = self._state["steps"]
        if self._silent:
            rows = [*rows, self._silent]
        return deepcopy({**self._state, "steps": rows[-window:]})

    def _update(self, **fields: Any) -> bool:
        if any(self._state[k] != v for k, v in fields.items()):
            self._state.update(fields)
            self._state["progress_revision"] += 1
            return True
        return False

    def on_plan_updated(self, plan_items: list, explanation: str | None = None) -> None:
        normalized = []
        for part in plan_items:
            status = part.get("status")
            normalized.append({
                "step": sanitize(part["step"], 200),
                "status": {"inProgress": "in_progress", "completed": "completed"}.get(status, "pending"),
            })
        self._update(
            plan=normalized[:self.max_plan_steps], plan_explanation=sanitize(explanation or "") or None,
            plan_done=sum(p["status"] == "completed" for p in normalized),
            plan_total=len(normalized), plan_truncated=len(normalized) > self.max_plan_steps,
        )

    def set_token_baseline(self, prior_total: dict | None) -> None:
        self._baseline = _normalize_token_usage(prior_total)

    def on_token_usage(self, raw_token_usage: dict, thread_reused: bool) -> bool:
        total = _normalize_token_usage(raw_token_usage.get("total"))
        last = _normalize_token_usage(raw_token_usage.get("last"))
        if not total and not last:
            return False
        previous = self.thread_total or self._baseline
        if total and previous and any(total[k] < previous[k] for k in total):
            self._reset = True
        self.thread_total = total
        if total and not self._reset and (not thread_reused or self._baseline):
            usage = {k: v - self._baseline[k] for k, v in total.items()} if thread_reused else total
            scope = "turn"
        else:
            usage, scope = (last, "last") if last else (total, "thread")
        return self._update(token_usage=usage, token_usage_scope=scope)

    def on_item_started(self, item: dict) -> None:
        self._item(item, False)

    def on_item_completed(self, item: dict) -> None:
        self._item(item, True)

    def on_thread_compacted(self) -> None:
        rows = self._state["steps"]
        if rows and rows[-1]["action"] == "compact":
            if rows[-1]["status"] == "in_progress":
                self.on_item_completed({"type": "contextCompaction", "id": rows[-1]["item_id"]})
            return
        self.on_item_completed({"type": "contextCompaction"})

    def _item(self, item: dict, completed: bool) -> None:
        kind = item["type"]
        raw_uid = item.get("id") or None
        if raw_uid is not None and not isinstance(raw_uid, str):
            return
        uid = _bound_item_id(raw_uid) if raw_uid else None
        if uid in self._terminal_ids or (uid in self._active and not completed):
            return
        old = self._active.get(uid)
        rows = self._state["steps"]
        step = dict(old) if old else {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "kind": kind, "item_id": uid, "detail": None, "target": None,
        }
        action, target = step.get("action"), None
        declined = item.get("status") == "declined"
        failed = item.get("status") in ("failed", "declined")
        duration = item.get("durationMs")
        if isinstance(duration, int):
            step["duration_ms"] = duration
        applied_paths: list[str] = []
        if kind == "commandExecution":
            compound = self._active_compound.get(uid, False) if uid else False
            if not old or item.get("commandActions") or item.get("command"):
                action, target, compound = _command_action(item, self.cwd)
                if uid and not completed:
                    self._active_compound[uid] = compound
                raw_cmd = sanitize(item.get("command") or "")
                if raw_cmd and raw_cmd != sanitize(target or "", 160):
                    step["detail"] = raw_cmd
            code = item.get("exitCode")
            if isinstance(code, int):
                step["exit_code"] = code
                if action == "search_code" and code == 1 and not compound:
                    failed = declined
                else:
                    failed |= code != 0
        elif kind == "fileChange":
            changes = item.get("changes") or []
            if changes or not old:
                paths = [_relative(c["path"], self.cwd) for c in changes]
                kinds = {
                    str(raw.get("type") or "") if isinstance((raw := c.get("kind")), dict) else str(raw or "")
                    for c in changes
                }
                action = (
                    "create_file"
                    if kinds and kinds <= {"add", "create"}
                    else "delete_file"
                    if kinds == {"delete"}
                    else "edit_file"
                )
                target = paths[0] if paths else None
                added = removed = 0
                for change in changes:
                    for line in change.get("diff", "").splitlines():
                        if line.startswith(("+++ ", "--- ", "+++\t", "---\t")):
                            continue
                        added += line.startswith("+")
                        removed += line.startswith("-")
                step.update(files_count=len(changes), lines_added=added, lines_removed=removed,
                            detail=sanitize(", ".join(paths)))
                if completed and not failed and not declined:
                    applied_paths = paths
        elif kind in ("mcpToolCall", "dynamicToolCall"):
            mcp = kind == "mcpToolCall"
            action = "mcp_tool" if mcp else "dynamic_tool"
            server = item.get("server" if mcp else "namespace")
            tool = item.get("tool")
            if tool:
                step["tool_name"] = sanitize(f"{server}/{tool}" if server else tool, 160)
                target = f"{server} · {tool}" if server else tool
            failed |= item.get("success") is False
            if item.get("error"):
                step["detail"] = sanitize(item["error"]["message"])
        elif kind in ("collabAgentToolCall", "subAgentActivity"):
            action = "subagent"
            target = item.get("tool") or item.get("kind") or step.get("tool_name") or kind
            step["tool_name"] = sanitize(target, 160)
        elif kind == "webSearch":
            action, target = "web_search", item.get("query")
        elif kind == "imageView":
            action, target = "view_image", _relative(item.get("path") or "", self.cwd)
        elif kind == "reasoning":
            summary = item.get("summary") or []
            action, target = "reasoning", _headline(
                summary if isinstance(summary, str) else "\n".join(summary),
                strip_markdown_bold=True,
            )
        elif kind in ("agentMessage", "plan"):
            if kind == "plan":
                action = "plan"
            elif not old or item.get("phase"):
                action = "final_answer" if item.get("phase") == "final_answer" else "commentary"
            target = _headline(item.get("text") or "", strip_markdown_bold=False)
        elif kind in ("enteredReviewMode", "exitedReviewMode"):
            action, target = "review_mode", item.get("review")
        elif kind == "contextCompaction":
            if not old and rows and rows[-1]["action"] == "compact" and rows[-1]["item_id"] is None:
                return
            self._reset = True
            self.thread_total = None
            action = "compact"
        else:
            return

        step["action"] = action
        step["status"] = ("declined" if declined else "failed" if failed else "completed") if completed else "in_progress"
        if target:
            step["target"] = sanitize(target, 160) or step["target"]
        if applied_paths:
            for p in applied_paths:
                if len(self._files) < _MAX_TRACKED_FILES:
                    self._files.add(p)
        self._label(step)
        self._record(step, old, completed)

    def _record(self, step: dict, old: dict | None, completed: bool) -> None:
        uid, action = step["item_id"], step["action"]
        rows = self._state["steps"]
        stats = self._state["activity_stats"]
        counter = _COUNTERS.get(action)
        is_action = action not in ("reasoning", "commentary", "final_answer", "plan", "compact", "review_mode")
        if not old:
            self._state["step_count"] += 1
            if is_action:
                stats["total_actions"] += 1
        prior = _COUNTERS.get(old["action"]) if old else None
        # Only count fileChange in `edits` when not failed/declined.
        eff_counter = None if (counter == "edits" and completed and step["status"] in ("failed", "declined")) else counter
        if eff_counter != prior:
            if prior:
                stats[prior] = max(0, stats[prior] - 1)
            if eff_counter:
                stats[eff_counter] += 1
        if completed and is_action:
            stats["failed_actions" if step["status"] in ("failed", "declined") else "completed_actions"] += 1
        stats["files_touched"] = len(self._files)
        stage = _STAGES.get(action) or _STAGES.get(eff_counter)
        if stage:
            self._state["current_stage"] = stage
            if stage not in self._state["stages_seen"]:
                self._state["stages_seen"].append(stage)

        if uid and completed:
            self._active.pop(uid, None)
            self._active_compound.pop(uid, None)
            self._buffers.pop(uid, None)
            if len(self._terminal_order) == self._terminal_order.maxlen:
                self._terminal_ids.remove(self._terminal_order.popleft())
            self._terminal_ids.add(uid)
            self._terminal_order.append(uid)
        elif uid:
            if uid not in self._active and len(self._active) >= _MAX_ACTIVE_ITEMS:
                oldest = next(iter(self._active))
                self._active.pop(oldest, None)
                self._active_compound.pop(oldest, None)
                self._buffers.pop(oldest, None)
            self._active[uid] = step

        # Empty reasoning is a live overlay, never an eviction from the durable window.
        self._silent = None
        if action == "reasoning" and not step["target"]:
            if not completed:
                self._silent = step
        elif old and any(row is old for row in rows):
            old.update(step)
        else:
            rows.append(step)
            del rows[:-self.active_window]
        self._state["progress_note"] = step["label"]
        self._state["progress_revision"] += 1

    @staticmethod
    def _label(step: dict) -> None:
        action, target = step["action"], step["target"]
        if target:
            label = target if action in ("final_answer", "commentary", "reasoning", "plan") else (
                f"{action.replace('_', ' ').capitalize()} · {target}"
            )
        else:
            verb = {"in_progress": "Started", "completed": "Completed", "failed": "Failed", "declined": "Declined"}[step["status"]]
            label = f"{verb} {'command execution' if action == 'run_command' else action.replace('_', ' ')}"
        step["label"] = label[:200]

    def on_mcp_progress(self, item_id: str, message: str) -> None:
        if not isinstance(item_id, str) or not item_id:
            return
        step = self._active.get(_bound_item_id(item_id))
        if step and step["action"] == "mcp_tool":
            detail = sanitize(message)
            if detail != step["detail"]:
                step["detail"] = detail
                self._state["progress_revision"] += 1

    def on_reasoning_summary_delta(self, item_id: str, summary_index: int, delta: str) -> None:
        self._preview(item_id, summary_index, delta, "reasoning")

    def on_agent_message_delta(self, item_id: str, delta: str) -> None:
        self._preview(item_id, 0, delta, "agentMessage")

    def _preview(self, raw_uid: str, index: int, delta: str, kind: str) -> None:
        if not isinstance(raw_uid, str) or not raw_uid:
            return
        uid = _bound_item_id(raw_uid)
        step = self._active.get(uid)
        if not step or step["kind"] != kind or not delta:
            return
        if not isinstance(index, int) or isinstance(index, bool):
            return
        if uid not in self._buffers and len(self._buffers) >= _MAX_BUFFERS:
            self._buffers.pop(next(iter(self._buffers)), None)
        parts = self._buffers.setdefault(uid, {})
        if index not in parts and len(parts) >= _MAX_BUFFER_INDEXES:
            return
        parts[index] = _redact(parts.get(index, "") + delta)[:512]
        headline = _headline(
            "\n".join(parts[i] for i in sorted(parts)),
            strip_markdown_bold=(kind == "reasoning"),
        )
        if not headline or headline == step["target"]:
            return
        if kind == "reasoning" and not step["target"]:
            if self._silent is step:
                self._silent = None
            rows = self._state["steps"]
            rows.append(step)
            del rows[:-self.active_window]
        step["target"] = headline
        self._label(step)
        self._state["progress_note"] = step["label"]
        self._state["progress_revision"] += 1
