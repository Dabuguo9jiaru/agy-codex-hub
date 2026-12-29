import codecs
from pathlib import Path
from queue import Empty, Full, Queue
import secrets
import threading
import time

from ..progress import TurnProgressTracker
from .contracts import EngineSpec, TurnRequest
from .processes import WinJobObject, launch, resolve_cli_command, stop_tree
from .protocols import build_command, StreamParser
from .threads import ExternalThreadStore


class ExternalActiveTurn:
    def __init__(self, spec: EngineSpec):
        self.engine_id = spec.id
        self.config = spec.custom_config
        self.aborted = threading.Event()
        self.lock = threading.Lock()
        self.proc = None

    def request_abort(self):
        self.aborted.set()
        self.shutdown_process()

    def shutdown_process(self):
        with self.lock:
            if self.proc is not None:
                stop_tree(self.proc, self.job)
                self.proc = None

    def execute(self, argv, cwd, stdin, consume, timeout, idle_timeout, check_cancelled=None, *, env=None):
        started = last = time.monotonic()
        chunks = Queue(maxsize=64)
        stopped = threading.Event()
        stderr = bytearray()
        workers = []

        def publish(message):
            while not stopped.is_set():
                try:
                    chunks.put(message, timeout=0.1)
                    return
                except Full:
                    continue

        def read(stream, name, limit):
            try:
                while chunk := stream.read1(65536):
                    limit -= len(chunk)
                    if limit < 0:
                        publish(("error", RuntimeError(f"{self.engine_id} exceeded {name} limit")))
                        return
                    publish((name, chunk))
            except OSError as exc:
                publish(("error", exc))
            finally:
                publish(("eof", name))

        def write():
            try:
                with proc.stdin:
                    if stdin is not None:
                        proc.stdin.write(stdin.encode("utf-8"))
            except BrokenPipeError:
                # Some CLIs reject a request before reading stdin. Report their exit status.
                return
            except OSError as exc:
                publish(("error", exc))

        def check():
            if self.aborted.is_set() or (check_cancelled and check_cancelled()):
                raise RuntimeError("EXTERNAL_TURN_CANCELLED: execution cancelled")
            now = time.monotonic()
            if now - started >= timeout or now - last >= idle_timeout:
                raise TimeoutError(f"{self.engine_id} CLI timed out")

        with self.lock:
            check()
            self.job = WinJobObject()
            try:
                proc = self.proc = launch(argv, cwd, self.config, self.job, env=env)
            except (OSError, ValueError):
                self.job.terminate_and_close()
                raise
        try:
            for target, args in ((read, (proc.stdout, "stdout", 8 << 20)),
                                 (read, (proc.stderr, "stderr", 1 << 20)), (write, ())):
                worker = threading.Thread(target=target, args=args, daemon=True)
                worker.start()
                workers.append(worker)
            streams = 2
            while streams or proc.poll() is None:
                check()
                if proc.poll() is not None:
                    self.shutdown_process()  # descendants may still hold pipe handles
                try:
                    name, value = chunks.get(timeout=0.05)
                except Empty:
                    continue
                last = time.monotonic()
                if name == "error":
                    raise value
                if name == "eof":
                    streams -= 1
                elif name == "stdout":
                    consume(value)
                else:
                    stderr.extend(value)
            check()
            if proc.returncode:
                detail = stderr[-1024:].decode("utf-8", "replace")
                raise RuntimeError(f"{self.engine_id} exited with code {proc.returncode}: {detail}")
            return stderr.decode("utf-8", "replace")
        finally:
            stopped.set()
            self.shutdown_process()
            proc.wait()
            for worker in workers:
                worker.join()
            proc.stdout.close()
            proc.stderr.close()


def check_capability(spec: EngineSpec, sandbox: str):
    if sandbox not in ("read-only", "workspace-write"):
        raise ValueError(f"Invalid sandbox: {sandbox}")
    supported = spec.capabilities.read_only if sandbox == "read-only" else spec.capabilities.workspace_write
    if not supported:
        raise ValueError(f"Engine '{spec.id}' does not declare {sandbox} support; refusing {sandbox} execution.")


def resume_metadata(spec, thread_store, thread_id, session_key):
    meta = thread_store.get(thread_id)
    if not meta or meta["engine_id"] != spec.id or meta["session_key"] != session_key:
        raise ValueError(f"THREAD_SCOPE_MISMATCH: thread '{thread_id}' not found for this engine and session")
    if meta["engine_revision"] != spec.revision:
        raise ValueError(f"Engine '{spec.id}' configuration changed. Start a new thread.")
    if not spec.capabilities.resume or not meta["provider_session_id"]:
        raise ValueError(f"Engine '{spec.id}' cannot resume this thread. Start a new thread.")
    return meta


def run_external_cli_turn(
    *, spec: EngineSpec, prompt: str, cwd: str, sandbox: str, thread_store: ExternalThreadStore | None,
    model=None, reasoning_effort=None, thread_id=None, session_key=None, timeout_sec=600.0, idle_timeout_sec=None,
    progress_cb=None, milestone_cb=None, progress_snapshot_cb=None, check_cancelled=None,
    on_register_active=None, on_unregister_active=None,
) -> dict:
    if not spec.enabled:
        raise ValueError(f"Engine '{spec.id}' is disabled. Enable it before running.")
    check_capability(spec, sandbox)
    meta = resume_metadata(spec, thread_store, thread_id, session_key) if thread_id else {}
    if meta and Path(meta["cwd"]).resolve() != Path(cwd).resolve():
        raise ValueError("Thread workspace mismatch")
    request = TurnRequest(prompt, cwd, sandbox, model, reasoning_effort, meta.get("provider_session_id"))
    args, stdin = build_command(spec, request)
    argv = resolve_cli_command(spec.executable) + args
    parser = StreamParser(spec, request)
    tid = thread_id or "ext_" + secrets.token_hex(8)
    turn_id = "ext_turn_" + secrets.token_hex(8)
    active = ExternalActiveTurn(spec)
    started = time.monotonic()
    tracker = TurnProgressTracker(cwd)
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    pending = bytearray()
    message_id = None

    def progress(note):
        if progress_cb:
            progress_cb(tid, turn_id, parser.model, reasoning_effort, "running", f"{spec.id}:{note}")

    def parse(value):
        nonlocal message_id
        for event in parser.parse(value):
            if event.kind == "text":
                if message_id is None:
                    message_id = secrets.token_hex(8)
                    tracker.on_item_started({"id": message_id, "type": "agentMessage"})
                tracker.on_agent_message_delta(message_id, event.text)
            else:
                item = dict(type="mcpToolCall", server=spec.id, id=event.tool_id, tool=event.text)
                if event.kind == "tool_start":
                    if message_id:
                        tracker.on_item_completed({"id": message_id, "type": "agentMessage"})
                        message_id = None
                    tracker.on_item_started(item)
                    progress(event.text)
                else:
                    tracker.on_item_completed(item)
                if milestone_cb:
                    milestone_cb(event.kind, event.text)
        if parser.usage:
            tracker.on_token_usage({"total": parser.usage, "last": parser.usage}, thread_reused=False)

    def consume(chunk):
        if parser.format == "text":
            parse(decoder.decode(chunk))
        else:
            pending.extend(chunk)
            if parser.format == "jsonl" and b"\n" in chunk:
                lines = pending.split(b"\n")
                pending[:] = lines.pop()
                for line in lines:
                    if line.strip():
                        parse(line.decode("utf-8-sig"))
        if progress_snapshot_cb:
            progress_snapshot_cb(tracker.snapshot())

    try:
        if on_register_active:
            on_register_active(turn_id, active)
        progress("starting")
        timeout = min(timeout_sec, (spec.custom_config or {}).get("timeout_sec", timeout_sec))
        active.execute(argv, cwd, stdin, consume, timeout, idle_timeout_sec or timeout, check_cancelled)
        if parser.format == "text":
            parse(decoder.decode(b"", final=True))
        elif pending.strip():
            parse(pending.decode("utf-8-sig"))
        result = parser.finish()
        tracker.on_item_completed({"id": message_id or turn_id, "type": "agentMessage", "phase": "final_answer",
                                   "text": result.text[:512]})
        if progress_snapshot_cb:
            progress_snapshot_cb(tracker.snapshot())
        now = time.time()
        details = dict(thread_id=tid, provider_session_id=result.provider_session_id, model=result.model,
                       reasoning_effort=reasoning_effort, sandbox=sandbox, cwd=cwd)
        if thread_store is not None:
            thread_store.upsert(tid, dict(
                **details, engine_id=spec.id, engine_revision=spec.revision, session_key=session_key,
                created_at=meta.get("created_at", now), last_used=now, turn_count=meta.get("turn_count", 0) + 1,
            ))
        return dict(
            **details, status="completed", engine=spec.id, engine_label=spec.name, account_policy="independent",
            account_id=None, engine_revision=spec.revision, turn_id=turn_id, duration_ms=int((time.monotonic() - started) * 1000),
            token_usage=result.token_usage, token_usage_scope="turn" if result.token_usage else None, text=result.text,
        )
    finally:
        if on_unregister_active:
            on_unregister_active(turn_id)
