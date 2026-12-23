from dataclasses import dataclass, field
import re
from typing import Any

BUILTIN_ENGINE_IDS = ("codex", "pi", "claude-code", "gemini-cli", "opencode")
ENGINE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")


@dataclass(frozen=True)
class EngineCapabilities:
    streaming: bool
    resume: bool
    tools: bool
    read_only: bool
    workspace_write: bool
    model_selection: bool
    reasoning_effort: bool
    image_generation: bool = False


@dataclass(frozen=True)
class EngineSpec:
    id: str
    name: str
    kind: str
    executable: str
    account_policy: str
    capabilities: EngineCapabilities
    enabled: bool = True
    revision: int = 0
    default_model: str | None = None
    custom_config: dict[str, Any] | None = None
    models: tuple[str, ...] = ()


@dataclass
class EngineStatus:
    installed: bool = False
    ready: bool = False
    version: str | None = None
    resolved_command: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class EngineEvent:
    kind: str
    text: str = ""
    tool_id: str = ""


@dataclass
class TurnRequest:
    prompt: str
    cwd: str
    sandbox: str
    model: str | None = None
    reasoning_effort: str | None = None
    provider_session_id: str | None = None


@dataclass
class TurnResult:
    text: str
    provider_session_id: str | None
    model: str | None
    token_usage: dict[str, int] | None
