"""Zero-dependency Python stdio MCP server bridging Antigravity to local Codex."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable

from codex_mcp import CodexAppServerClient, __version__
from codex_mcp.agy_bridge import AgyBridge, RestartRelease
from codex_mcp.agy_sessions import detect_latest_viewed_conversation, resolve_session_titles
from codex_mcp.agy_tools import TOOLS as AGY_TOOLS, call_tool as call_agy_tool
from codex_mcp.client import DEFAULT_IMAGE_VARIANTS
from codex_mcp.prefs import PREFS_UPDATE_SCHEMA, REASONING_EFFORTS, validate_session_key
from codex_mcp.profiles import COLLABORATION_PATTERNS, REVIEWER_ROLES, RISK_LEVELS
from codex_mcp.routing import EXECUTION_TRACKS, MAX_WAVE_SUBTASKS, get_routing_policy
from codex_mcp.server.dispatch import (
    _record_sidebar_binding,
    _sidebar_telemetry as _dispatch_sidebar_telemetry,
    dispatch_tool_call,
)
from codex_mcp.server.formatting import (
    AGY_QUOTA_ALERT_TOOLS,
    MAX_STRUCTURED_BYTES,
    _bound_structured_content as _bound_structured_content_impl,
    _format_quota_disposition,
    _format_tool_output,
    _quota_choice_directive,
    _quota_window_label,
)
from codex_mcp.server.resources import (
    CARD_URI,
    DASHBOARD_URI,
    MIME_MCP_APP,
    SIDEBAR_URI,
    _UI_BUNDLE_CHUNK_CHARS,
    _UI_SCRIPT_RE,
    read_ui_bundle_chunk,
    read_ui_resource,
)
from codex_mcp.server.schemas import (
    RESOURCES,
    TOOLS,
    _CONTEXT_PACK_SCHEMA,
    _TOOL_SCHEMAS,
    _apply_default_tool_annotations,
    _build_tools,
    _default_open_world_hint,
)
from codex_mcp.server.validation import (
    _optional_bool,
    _optional_session_key,
    _optional_str,
    _optional_str_list,
    _optional_timeout,
    _require_str,
)
from codex_mcp.tool_registry import (
    AGY_INTERNAL_TOOLS,
    FAST_INTERNAL_TOOLS as FAST_TOOLS,
    HANDOFF_INTERNAL_TOOLS as HANDOFF_TOOLS,
    INTERNAL_TO_PUBLIC,
    TOOL_SPECS,
    LegacyToolNameError,
    public_name_for,
    require_public_tool_name,
    resolve_public_tool_name,
)
from codex_mcp.updater import apply_update, check_for_updates


SERVER_INFO = {"name": "agy-codex-hub", "version": __version__}
REPO_ROOT = Path(__file__).resolve().parent
UI_DIST_DIR = REPO_ROOT / "ui" / "dist"
_AGY_PROVIDER_LOCK = threading.Lock()
_STDOUT_LOCK = threading.Lock()


def _write_stdout(message: dict[str, Any]) -> None:
    payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
    with _STDOUT_LOCK:
        output = sys.stdout.buffer
        remaining = memoryview(payload)
        while remaining:
            written = output.write(remaining)
            if not written:
                raise BrokenPipeError("MCP stdout write made no progress.")
            remaining = remaining[written:]
        output.flush()


def _bound_structured_content(data: dict[str, Any]) -> dict[str, Any]:
    return _bound_structured_content_impl(data, max_bytes=MAX_STRUCTURED_BYTES)


def _cached_agy_quota_provider(
    bridge: AgyBridge, *, ttl_sec: float = 15.0,
) -> Callable[[], dict[str, Any] | None]:
    lock = threading.Lock()
    cached: dict[str, Any] | None = None
    expires_at = 0.0
    refreshing = False

    def refresh() -> None:
        nonlocal cached, expires_at, refreshing
        updated = False
        advice = None
        try:
            result, _ = call_agy_tool(public_name_for("codex_app_agy_overview"), {}, busy=False, bridge=bridge)
            overview = result["structuredContent"]
            if overview.get("viewerAvailable") is True and isinstance(overview.get("offloadAdvice"), dict):
                advice = overview["offloadAdvice"]
                updated = True
        except Exception:
            pass
        finally:
            with lock:
                if updated:
                    cached = advice
                expires_at = time.monotonic() + ttl_sec
                refreshing = False

    def read() -> dict[str, Any] | None:
        nonlocal cached, expires_at, refreshing
        with lock:
            if time.monotonic() < expires_at:
                return dict(cached) if cached is not None else None
            # Expired availability cannot authorize handback while refresh is pending or fails.
            if cached is not None and cached.get("status") != "exhausted_no_standby":
                cached = {"status": "unknown"}
            snapshot = dict(cached) if cached is not None else None
            if not refreshing:
                refreshing = True
                try:
                    threading.Thread(target=refresh, name="agy-quota-cache", daemon=True).start()
                except RuntimeError:
                    expires_at = time.monotonic() + ttl_sec
                    refreshing = False
            return snapshot

    return read


def _read_ui_resource(uri: str) -> str:
    return read_ui_resource(uri, ui_dist_dir=UI_DIST_DIR)


def _read_ui_bundle_chunk(bundle_name: str, chunk_index: int = 0) -> dict[str, Any]:
    return read_ui_bundle_chunk(bundle_name, chunk_index, ui_dist_dir=UI_DIST_DIR)


def _sidebar_telemetry(
    client: CodexAppServerClient,
    *,
    limit: int,
    session_key: str | None,
    session_only: bool,
    binding_mode: str,
    include_last_activation: bool = True,
    revision: str | None = None,
    extra_rev: Any = None,
) -> dict[str, Any]:
    return _dispatch_sidebar_telemetry(
        client,
        limit=limit,
        session_key=session_key,
        session_only=session_only,
        binding_mode=binding_mode,
        include_last_activation=include_last_activation,
        revision=revision,
        extra_rev=extra_rev,
        hooks=sys.modules[__name__],
    )


def _call_tool(
    client: CodexAppServerClient, name: str, args: dict[str, Any], *, request_received_at: float | None = None,
) -> dict[str, Any]:
    return dispatch_tool_call(
        client, name, args, request_received_at=request_received_at, hooks=sys.modules[__name__],
    )


def handle_message(
    client: CodexAppServerClient, message: dict[str, Any], *, request_received_at: float | None = None,
    agy_bridge: AgyBridge | None = None, restart_releases: list[RestartRelease] | None = None,
) -> dict[str, Any]:
    method = message.get("method")
    params = message.get("params") or {}

    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-03-26"),
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": SERVER_INFO,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "resources/list":
        return {"resources": RESOURCES}
    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise ValueError("Invalid resources/read uri.")
        html = _read_ui_resource(uri)
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": MIME_MCP_APP,
                    "text": html,
                    "_meta": {"ui": {"prefersBorder": False}},
                }
            ]
        }
    if method == "tools/call":
        public_name = params.get("name") if isinstance(params, dict) else None
        if not isinstance(public_name, str):
            raise ValueError("Invalid tools/call parameters.")
        try:
            name = require_public_tool_name(public_name)
        except LegacyToolNameError as exc:
            return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        if name in AGY_INTERNAL_TOOLS:
            try:
                result, release = call_agy_tool(
                    public_name, params.get("arguments", {}), busy=client.has_active_codex_work(), bridge=agy_bridge,
                )
            except ValueError:
                return {"isError": True, "content": [{"type": "text", "text": "Invalid AGY tool arguments."}]}
            except Exception:
                return {"isError": True, "content": [{"type": "text", "text": "AGY tool unavailable."}]}
            if release is not None:
                if restart_releases is None:
                    agy_bridge.finish_restart(release, go=False)
                    return {"isError": True, "content": [{"type": "text", "text": "AGY restart could not be delivered."}]}
                restart_releases.append(release)
            if "structuredContent" in result:
                result["structuredContent"] = _bound_structured_content(result["structuredContent"])
            return result
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            raise ValueError("Invalid tools/call parameters.")
        if agy_bridge is not None and (
            name not in {"codex_list_models", "codex_app_models"} or args.get("policy_only", False) is False
        ):
            with _AGY_PROVIDER_LOCK:
                if client.agy_quota_provider is None:
                    client.agy_quota_provider = _cached_agy_quota_provider(agy_bridge)
        try:
            if name in HANDOFF_TOOLS:
                sandbox = "read-only"
                if name == "codex_run_task":
                    sandbox = args.get("sandbox", "workspace-write")
                elif name == "codex_generate_image":
                    sandbox = "workspace-write"
                data = client.run_with_handoff(
                    name, lambda: _call_tool(client, public_name, args),
                    request_received_at=request_received_at,
                    metadata={
                        **{key: args.get(key) for key in (
                            "cwd", "model", "reasoning_effort", "thread_id",
                            "allowed_paths", "forbidden_paths",
                        )},
                        "session_key": _optional_session_key(args),
                        "prompt": args.get("prompt") or args.get("user_request") or args.get("acceptance_criteria"),
                        "sandbox": sandbox,
                        "resume_spec": {"tool": name, "args": dict(args)},
                    },
                )
            else:
                data = _call_tool(client, public_name, args, request_received_at=request_received_at)
            if name in AGY_QUOTA_ALERT_TOOLS and "agy_quota_disposition" not in data:
                disposition = client.agy_quota_disposition(_optional_session_key(args))
                if isinstance(disposition, dict):
                    data = {**data, "agy_quota_disposition": disposition}
            elif (
                name == "codex_task_status"
                and "agy_quota_disposition" not in data
                and (data.get("quota_disposition") or data.get("status") in {"failed", "withdrawn_to_antigravity"})
            ):
                disposition = client.agy_quota_disposition(data.get("session_key"))
                if isinstance(disposition, dict):
                    data = {**data, "agy_quota_disposition": disposition}
            return {
                "content": [{"type": "text", "text": _format_tool_output(name, data)}],
                "structuredContent": _bound_structured_content(data),
            }
        except (RuntimeError, ValueError, FileNotFoundError) as exc:
            error = str(exc)
            result = {"isError": True, "content": [{"type": "text", "text": error}]}
            structured: dict[str, Any] = {}
            extra_sections: list[str] = []
            if (disposition := getattr(exc, "quota_disposition", None)) is not None:
                structured["error"] = error
                structured["quota_disposition"] = disposition
                extra_sections.append(_format_quota_disposition(disposition))
            if name in AGY_QUOTA_ALERT_TOOLS and (disposition is not None or isinstance(exc, RuntimeError)):
                try:
                    agy_disp = client.agy_quota_disposition(_optional_session_key(args))
                except Exception:
                    agy_disp = None
                if isinstance(agy_disp, dict):
                    structured.setdefault("error", error)
                    structured["agy_quota_disposition"] = agy_disp
                    extra_sections.append(_format_quota_disposition(agy_disp))
            if structured:
                result["structuredContent"] = _bound_structured_content(structured)
            if extra_sections:
                result["content"][0]["text"] += "\n\n" + "\n\n".join(extra_sections)
            return result

    raise LookupError(f"Unknown MCP method: {method}")


def _dispatch_request(
    client: CodexAppServerClient, message: dict[str, Any], request_received_at: float | None = None,
    agy_bridge: AgyBridge | None = None,
) -> None:
    reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
    releases: list[RestartRelease] = []
    try:
        reply["result"] = handle_message(
            client, message, request_received_at=request_received_at,
            agy_bridge=agy_bridge, restart_releases=releases,
        )
    except LookupError as exc:
        reply["error"] = {"code": -32601, "message": str(exc)}
    except ValueError as exc:
        reply["error"] = {"code": -32602, "message": str(exc)}
    except Exception as exc:
        reply["error"] = {"code": -32603, "message": f"CodexMCP internal error: {exc}"}
    flushed = False
    try:
        _write_stdout(reply)
        flushed = "result" in reply
    finally:
        for release in releases:
            agy_bridge.finish_restart(release, go=flushed)


def _uses_fast_lane(message: dict[str, Any]) -> bool:
    params = message.get("params")
    if not isinstance(params, dict) or not isinstance(params.get("name"), str):
        return True
    name = resolve_public_tool_name(params["name"])
    if name in FAST_TOOLS:
        return True
    args = params.get("arguments")
    if not isinstance(args, dict):
        args = {}
    if name == "codex_task_status":
        wait_sec = args.get("wait_sec", 0)
        return isinstance(wait_sec, bool) or not isinstance(wait_sec, (int, float)) or not wait_sec > 0
    if name == "codex_wave_status":
        wait_sec = args.get("wait_sec", 0)
        cancel = args.get("cancel", False) is True
        return not cancel and (isinstance(wait_sec, bool) or not isinstance(wait_sec, (int, float)) or not wait_sec > 0)
    if name in {"codex_manage_threads", "codex_app_threads"}:
        return args.get("action") in ("list", "close")
    if name == "codex_app_health":
        return args.get("ui_bundle") is not None
    return False


def main(argv: list[str] | None = None) -> int:
    cli_args = sys.argv[1:] if argv is None else argv
    if "--check-update" in cli_args:
        report = check_for_updates(REPO_ROOT, fetch=True)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 1
    if "--update" in cli_args:
        report = apply_update(REPO_ROOT)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 1

    client = CodexAppServerClient()
    if "--doctor" in cli_args:
        report = client.run_doctor()
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1

    handoff_workers = 8
    handoff_slots = threading.BoundedSemaphore(handoff_workers)
    agy_workers = 2
    agy_slots = threading.BoundedSemaphore(agy_workers)
    agy_bridge = AgyBridge(
        client.has_active_codex_work,
        reserve_restart=client.reserve_agy_restart_window,
        release_restart=client.release_agy_restart_window,
        on_conversation_resumed=client.clone_session_override,
    )
    agy_quota_provider = _cached_agy_quota_provider(agy_bridge)
    client.agy_quota_provider = agy_quota_provider
    with (
        ThreadPoolExecutor(max_workers=6, thread_name_prefix="mcp-fast") as fast_pool,
        ThreadPoolExecutor(max_workers=8, thread_name_prefix="mcp-work") as work_pool,
        ThreadPoolExecutor(max_workers=handoff_workers, thread_name_prefix="mcp-handoff") as handoff_pool,
        ThreadPoolExecutor(max_workers=agy_workers, thread_name_prefix="mcp-agy") as agy_pool,
    ):
        try:
            agy_bridge.start_background()
            agy_quota_provider()
            client.start_recovery_watcher_if_needed()
            for raw_line in sys.stdin.buffer:
                request_received_at = time.monotonic()
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    _write_stdout(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": "Invalid JSON."},
                        }
                    )
                    continue

                if not isinstance(message, dict) or "id" not in message:
                    continue

                if message.get("method") == "tools/call":
                    params = message.get("params")
                    name = resolve_public_tool_name(params.get("name")) if isinstance(params, dict) else None
                    if name is None:
                        # Reject stale and unknown names even when execution lanes are saturated.
                        _dispatch_request(client, message, request_received_at)
                    elif name in AGY_INTERNAL_TOOLS:
                        if agy_slots.acquire(blocking=False):
                            future = agy_pool.submit(_dispatch_request, client, message, request_received_at, agy_bridge)
                            future.add_done_callback(lambda _: agy_slots.release())
                        else:
                            _write_stdout({
                                "jsonrpc": "2.0", "id": message["id"],
                                "result": {"isError": True, "content": [{
                                    "type": "text", "text": "AGY lane is full. Retry shortly.",
                                }]},
                            })
                    elif name in HANDOFF_TOOLS:
                        if not handoff_slots.acquire(blocking=False):
                            _write_stdout({
                                "jsonrpc": "2.0", "id": message["id"],
                                "result": {"isError": True, "content": [{
                                    "type": "text", "text": "Codex execution lane is full. Retry when a slot is available.",
                                }]},
                            })
                        else:
                            future = handoff_pool.submit(_dispatch_request, client, message, request_received_at)
                            future.add_done_callback(lambda _: handoff_slots.release())
                    else:
                        pool = fast_pool if _uses_fast_lane(message) else work_pool
                        pool.submit(_dispatch_request, client, message, request_received_at)
                else:
                    _dispatch_request(client, message, request_received_at)
        finally:
            try:
                agy_bridge.close()
            finally:
                client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
