import json
import subprocess

from .contracts import EngineEvent, EngineSpec, TurnRequest, TurnResult


def build_command(spec: EngineSpec, request: TurnRequest) -> tuple[list[str], str | None]:
    readonly = request.sandbox == "read-only"
    prompt = request.prompt
    model = request.model or spec.default_model
    effort = request.reasoning_effort
    session = request.provider_session_id
    if spec.kind == "claude-code":
        args = ["-p", "--output-format", "stream-json", "--verbose", "--no-chrome", "--permission-prompts", "none"]
        if readonly:
            args += ["--permission-mode", "plan", "--disallowedTools", "Edit,Write,NotebookEdit,Bash,PowerShell"]
        else:
            args += ["--permission-mode", "acceptEdits"]
        flags = "--model", "--effort", "--resume"
        if effort in ("ultra", "persistent"):
            effort = "max"
        if effort and effort not in ("low", "medium", "high", "xhigh", "max"):
            raise ValueError(f"Unsupported Claude effort: {effort}")
    elif spec.kind == "gemini-cli":
        args = ["-p", "", "-o", "stream-json", "--skip-trust", "--approval-mode", "plan" if readonly else "auto_edit"]
        flags = "-m", None, "-r"
    elif spec.kind == "opencode":
        args = ["run", "--format", "json", "--dir", request.cwd]
        if readonly:
            args += ["--agent", "plan"]
        flags = "-m", "--variant", "-s"
    else:
        cfg = spec.custom_config
        args = cfg["args"] + cfg["readonly_args" if readonly else "write_args"]
        if cfg["prompt_transport"] == "arg":
            inline = any("{prompt}" in arg for arg in args)
            args = [arg.replace("{prompt}", prompt) for arg in args]
        flags = cfg["model_flag"], cfg["effort_flag"], cfg["resume_flag"]
    for flag, value in zip(flags, (model, effort, session)):
        if flag and value:
            args += [flag, value]
    if spec.kind == "custom" and cfg["prompt_transport"] == "arg":
        if not inline:
            args.append(cfg["prompt_arg_template"].replace("{prompt}", prompt))
        return args, None
    return args, prompt


def normalize_usage(raw: dict) -> dict[str, int]:
    inp = int(raw.get("input_tokens") or raw.get("input") or raw.get("prompt_tokens") or 0)
    out = int(raw.get("output_tokens") or raw.get("output") or raw.get("completion_tokens") or 0)
    cached = int(raw.get("cached_input_tokens") or raw.get("cached") or raw.get("cache_read_input_tokens")
                 or raw.get("cache", {}).get("read") or 0)
    thinking = int(raw.get("reasoning_output_tokens") or raw.get("reasoning") or raw.get("thoughts") or 0)
    total = raw.get("total_tokens") or raw.get("total") or (
        inp + out + int(raw.get("cache_read_input_tokens", 0)) + int(raw.get("cache_creation_input_tokens", 0))
    )
    return dict(input_tokens=inp, output_tokens=out, cached_input_tokens=cached,
                reasoning_output_tokens=thinking, total_tokens=int(total))


def _tool(block: dict) -> EngineEvent:
    kind = "tool_end" if block["type"] in ("tool_result", "tool_end") else "tool_start"
    name = block.get("name") or block.get("tool_name") or block.get("tool") or ("tool" if kind == "tool_start" else "")
    tid = block.get("tool_use_id") or block.get("tool_id") or block.get("callID") or block.get("id") or name
    return EngineEvent(kind, name, tid)


class StreamParser:
    def __init__(self, spec: EngineSpec, request: TurnRequest):
        self.kind = spec.kind
        self.format = (spec.custom_config or {}).get("output_format", "jsonl")
        self.session = request.provider_session_id
        self.model = (request.model or spec.default_model) if spec.capabilities.model_selection else None
        self.usage = None
        self.parts = []
        self.final = None
        self.done = False

    def parse(self, line: str) -> list[EngineEvent]:
        if self.format == "text":
            self.parts.append(line)
            return [EngineEvent("text", line)]
        data = json.loads(line)
        if not isinstance(data, dict):
            raise ValueError(f"{self.kind} expected a JSON object")
        kind = data.get("type") or data.get("event")
        self.session = data.get("sessionID") or data.get("session_id") or data.get("thread_id") or self.session
        self.model = data.get("model") or self.model
        if (kind == "error" or data.get("error") or data.get("is_error")
                or data.get("status") in ("error", "failed", "failure")):
            error = data.get("error") or data.get("errors") or data.get("result") or data.get("message") or "turn failed"
            raise RuntimeError(f"{self.kind}: {str(error)[:2048]}")
        self.done |= kind == "result"
        usage = data.get("usage") or data.get("stats")
        events = []
        if self.kind == "claude-code":
            if kind in ("assistant", "user"):
                for block in data["message"]["content"]:
                    if not isinstance(block, dict):
                        continue
                    if block["type"] == "text" and kind == "assistant":
                        events.append(EngineEvent("text", block["text"]))
                    elif block["type"] in ("tool_use", "tool_result"):
                        events.append(_tool(block))
            elif kind == "result":
                self.final = data.get("result")
        elif self.kind == "gemini-cli":
            if kind == "message" and data.get("role") == "assistant":
                value = data["content"]
                if data.get("delta") is False:
                    self.parts.clear()
                events.append(EngineEvent("text", value))
            elif kind in ("tool_use", "tool_result"):
                events.append(_tool(data))
        elif self.kind == "opencode":
            part = data.get("part", {})
            if part.get("type") == "text":
                events.append(EngineEvent("text", part["text"]))
            elif part.get("type") == "tool":
                event = _tool(part)
                events.append(event)
                if part.get("state", {}).get("status") in ("completed", "error"):
                    events.append(EngineEvent("tool_end", event.text, event.tool_id))
            elif part.get("type") == "step-finish":
                usage = part.get("tokens")
                self.done = True
        elif kind in ("tool", "tool_start", "tool_use", "tool_end", "tool_result"):
            events.append(_tool({**data, "type": kind}))
        else:
            value = next((data[k] for k in ("result", "text", "output", "content", "message", "delta")
                          if isinstance(data.get(k), str)), None)
            if kind == "result" or "result" in data:
                self.final = value
            elif value:
                events.append(EngineEvent("text", value))
        if usage:
            current = normalize_usage(usage)
            if self.kind == "opencode" and self.usage:
                current = {k: v + self.usage[k] for k, v in current.items()}
            self.usage = current
        for event in events:
            if event.kind == "text":
                self.parts.append(event.text)
        return events

    def finish(self) -> TurnResult:
        if self.kind in ("claude-code", "gemini-cli") and not self.done:
            raise RuntimeError(f"{self.kind} exited without a result event")
        text = self.final or "".join(self.parts)
        if not text and not self.done:
            raise RuntimeError(f"{self.kind} returned no output")
        return TurnResult(text, self.session, self.model, self.usage)
