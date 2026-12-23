import json
from pathlib import Path
import re

from ..fs_utils import atomic_write_json, interprocess_lock


def is_external_thread_id(tid: str | None) -> bool:
    return isinstance(tid, str) and tid.startswith("ext_")


def validate_external_thread_id(tid: str) -> str:
    if not is_external_thread_id(tid) or not re.fullmatch("ext_[a-f0-9]{16}", tid):
        raise ValueError(f"Invalid external thread id: {tid!r}")
    return tid


class ExternalThreadStore:
    def __init__(self, path: Path):
        self.path = path

    def list_all(self) -> dict[str, dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def get(self, thread_id: str) -> dict | None:
        return self.list_all().get(validate_external_thread_id(thread_id))

    def upsert(self, thread_id: str, meta: dict) -> dict:
        validate_external_thread_id(thread_id)
        with interprocess_lock(self.path):
            threads = self.list_all()
            threads[thread_id] = {**meta, "thread_id": thread_id}
            atomic_write_json(self.path, threads)
            return threads[thread_id]

    def remove(self, thread_id: str) -> bool:
        with interprocess_lock(self.path):
            threads = self.list_all()
            if threads.pop(validate_external_thread_id(thread_id), None) is None:
                return False
            atomic_write_json(self.path, threads)
            return True

    def clear_all(self) -> int:
        with interprocess_lock(self.path):
            count = len(self.list_all())
            if count:
                atomic_write_json(self.path, {})
            return count
