"""Zero-dependency official OpenAI Codex MCP server package."""

from importlib import import_module

from codex_mcp.__version__ import __version__


_LAZY_EXPORTS = {
    "CodexAppServerClient": "client",
    "_PendingRequest": "client",
    "_extract_windowsapps_root_from_config": "discovery",
    "_parse_version_tuple": "discovery",
    "_query_appx_install_location": "discovery",
    "find_codex_exe": "discovery",
    "read_codex_defaults": "discovery",
    "_file_fingerprint": "git_audit",
    "_git_root": "git_audit",
    "_run_git": "git_audit",
    "compute_git_delta": "git_audit",
    "get_git_status_map": "git_audit",
    "TelemetryStore": "telemetry",
    "_normalize_token_usage": "telemetry",
}


def __getattr__(name: str):
    module = _LAZY_EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{module}", __name__), name)
    globals()[name] = value
    return value


__all__ = [
    "__version__",
    "CodexAppServerClient",
    "TelemetryStore",
    "find_codex_exe",
    "read_codex_defaults",
    "get_git_status_map",
    "compute_git_delta",
]
