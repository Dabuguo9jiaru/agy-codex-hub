"""Safe git-based plugin update checker and fast-forward updater (zero external deps)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any
import urllib.error
import urllib.request

from .__version__ import __version__
from .proc import NON_INTERACTIVE_GIT_ENV, run_noninteractive

DEFAULT_REPO_URL = "https://github.com/Dabuguo9jiaru/agy-codex-hub"
DEFAULT_RELEASES_URL = f"{DEFAULT_REPO_URL}/releases"
GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/Dabuguo9jiaru/agy-codex-hub/releases/latest"
GITHUB_LATEST_RELEASE_WEB = f"{DEFAULT_RELEASES_URL}/latest"
_VERSION_ASSIGN_RE = re.compile(r"""^\s*__version__\s*=\s*["']([^"']+)["']""", re.MULTILINE)
_UPDATE_CACHE_LOCK = threading.Lock()
_UPDATE_CHECK_CACHE: dict[tuple[str, bool], tuple[float, dict[str, Any]]] = {}
_UPDATE_CACHE_GENERATION = 0
_DEFAULT_UPDATE_CACHE_TTL_SEC = 1800.0


def clear_update_cache() -> None:
    """Clear in-process update check cache and advance generation to reject in-flight stale writes."""
    global _UPDATE_CACHE_GENERATION
    with _UPDATE_CACHE_LOCK:
        _UPDATE_CACHE_GENERATION += 1
        _UPDATE_CHECK_CACHE.clear()


def _compute_update_key(
    *,
    has_update: bool,
    current_version: str,
    latest_version: str = "",
    remote_commit: str = "",
) -> str:
    if not has_update:
        return ""
    lv = latest_version.strip().lstrip("vV")
    cv = current_version.strip().lstrip("vV")
    rc = remote_commit.strip()
    if rc:
        if lv and lv != cv:
            return f"v{lv}@{rc}"
        return f"git:{rc}"
    if lv:
        return f"v{lv}"
    return ""


def _read_git_ref_version(repo_root: Path, ref: str) -> str:
    """Read codex_mcp/__version__.py from a local git ref (zero network)."""
    rc, text, _ = _run_git(repo_root, ["show", f"{ref}:codex_mcp/__version__.py"], timeout_sec=5)
    if rc == 0 and text:
        match = _VERSION_ASSIGN_RE.search(text)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return ""


def _read_disk_version(repo_root: Path) -> str:
    """Read version from disk so version stays in sync with HEAD before server restart."""
    ver_file = repo_root / "codex_mcp" / "__version__.py"
    try:
        text = ver_file.read_text(encoding="utf-8")
        match = _VERSION_ASSIGN_RE.search(text)
        if match and match.group(1).strip():
            return match.group(1).strip()
    except OSError:
        pass
    return __version__


def _find_fallback_git_executable() -> str | None:
    """Locate git in standard install paths when GUI app PATH omits it."""
    candidates: list[Path] = []
    if os.name == "nt":
        for env_key, rel in (
            ("ProgramFiles", Path("Git") / "cmd" / "git.exe"),
            ("ProgramFiles", Path("Git") / "bin" / "git.exe"),
            ("ProgramFiles(x86)", Path("Git") / "cmd" / "git.exe"),
            ("LOCALAPPDATA", Path("Programs") / "Git" / "cmd" / "git.exe"),
        ):
            base = os.environ.get(env_key)
            if base:
                candidates.append(Path(base) / rel)
    else:
        candidates.extend([
            Path("/opt/homebrew/bin/git"),
            Path("/usr/local/bin/git"),
            Path("/usr/bin/git"),
        ])
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _run_git(
    repo_root: Path,
    args: list[str],
    *,
    timeout_sec: int = 20,
) -> tuple[int, str, str]:
    effective_timeout = max(3, int(timeout_sec))
    try:
        proc = run_noninteractive(
            ["git", "-c", "core.askPass=", *args],
            cwd=str(repo_root),
            timeout=effective_timeout,
            extra_env=NON_INTERACTIVE_GIT_ENV,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        fallback = _find_fallback_git_executable()
        if not fallback:
            return 127, "", "git executable not found in PATH"
        try:
            proc = run_noninteractive(
                [fallback, "-c", "core.askPass=", *args],
                cwd=str(repo_root),
                timeout=effective_timeout,
                extra_env=NON_INTERACTIVE_GIT_ENV,
            )
            return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
        except FileNotFoundError:
            return 127, "", "git executable not found in PATH"
        except subprocess.TimeoutExpired:
            return 124, "", f"git {' '.join(args)} timed out after {timeout_sec}s"
        except Exception as exc:
            return 1, "", str(exc)
    except subprocess.TimeoutExpired:
        return 124, "", f"git {' '.join(args)} timed out after {timeout_sec}s"
    except Exception as exc:
        return 1, "", str(exc)


def _resolve_upstream(repo_root: Path) -> tuple[str, str, str]:
    """Return (remote_name, remote_branch, upstream_ref) for the current branch."""
    rc, upstream, _ = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
    if rc == 0 and "/" in upstream:
        remote, branch = upstream.split("/", 1)
        return remote, branch, upstream
    rc_b, branch, _ = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    target_branch = branch if rc_b == 0 and branch and branch != "HEAD" else "main"
    rc_r, remotes, _ = _run_git(repo_root, ["remote"])
    remote_list = [r.strip() for r in remotes.splitlines() if r.strip()] if rc_r == 0 else []
    remote = "origin" if "origin" in remote_list else (remote_list[0] if remote_list else "origin")
    return remote, target_branch, f"{remote}/{target_branch}"


def _parse_semver(version: str) -> tuple[int, ...] | None:
    cleaned = version.strip().lstrip("vV")
    if not cleaned:
        return None
    parts = re.split(r"[.+-]", cleaned, maxsplit=3)
    nums: list[int] = []
    for part in parts[:3]:
        if not part.isdigit():
            return None
        nums.append(int(part))
    if not nums:
        return None
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _is_newer_version(latest_ver: str, current_ver: str) -> bool:
    cur_tuple = _parse_semver(current_ver)
    latest_tuple = _parse_semver(latest_ver)
    if cur_tuple is not None and latest_tuple is not None:
        return latest_tuple > cur_tuple
    return latest_ver != current_ver


def _check_github_release_redirect(*, current_version: str = __version__, timeout_sec: int = 10) -> dict[str, Any]:
    """Fallback without REST API rate limits by resolving /releases/latest redirect."""
    req = urllib.request.Request(
        GITHUB_LATEST_RELEASE_WEB,
        headers={"User-Agent": f"AGYCodexHub/{current_version} (+{DEFAULT_REPO_URL})"},
        method="HEAD",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(3, min(int(timeout_sec), 20))) as resp:
            final_url = str(resp.geturl() or "").strip()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    match = re.search(r"/releases/tag/([^/?#]+)", final_url)
    if not match:
        return {"ok": False, "error": "Could not resolve latest release tag from GitHub"}
    latest_ver = match.group(1).strip().lstrip("vV")
    if not latest_ver:
        return {"ok": False, "error": "Latest release tag is empty"}
    return {
        "ok": True,
        "latest_version": latest_ver,
        "release_url": final_url,
        "published_at": "",
        "has_update": _is_newer_version(latest_ver, current_version),
    }


def _check_github_release(*, current_version: str = __version__, timeout_sec: int = 10) -> dict[str, Any]:
    req = urllib.request.Request(
        GITHUB_LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"AGYCodexHub/{current_version} (+{DEFAULT_REPO_URL})",
        },
        method="GET",
    )
    api_err = ""
    try:
        with urllib.request.urlopen(req, timeout=max(3, min(int(timeout_sec), 20))) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        api_err = f"GitHub API HTTP {exc.code}"
        fallback = _check_github_release_redirect(current_version=current_version, timeout_sec=timeout_sec)
        if fallback.get("ok"):
            return fallback
        return {"ok": False, "error": api_err}
    except Exception as exc:
        api_err = str(exc)
        fallback = _check_github_release_redirect(current_version=current_version, timeout_sec=timeout_sec)
        if fallback.get("ok"):
            return fallback
        return {"ok": False, "error": api_err}

    tag = str(payload.get("tag_name") or "").strip()
    latest_ver = tag.lstrip("vV")
    html_url = str(payload.get("html_url") or DEFAULT_RELEASES_URL).strip() or DEFAULT_RELEASES_URL
    published_at = str(payload.get("published_at") or "").strip()
    if not latest_ver:
        return {"ok": False, "error": "Latest release tag is empty"}

    return {
        "ok": True,
        "latest_version": latest_ver,
        "release_url": html_url,
        "published_at": published_at[:10] if published_at else "",
        "has_update": _is_newer_version(latest_ver, current_version),
    }


def _read_repo_status(repo_root: Path) -> dict[str, Any]:
    rc_top, top, err_top = _run_git(repo_root, ["rev-parse", "--show-toplevel"])
    if rc_top != 0 or not top:
        err_lower = (err_top or "").lower()
        if rc_top == 127:
            reason = "git_not_found"
        elif "dubious ownership" in err_lower or "safe.directory" in err_lower:
            reason = "git_error"
        elif "not a git repository" in err_lower or not (repo_root / ".git").exists():
            reason = "not_git_repo"
        else:
            reason = "git_error"
        return {
            "supported": False,
            "reason": reason,
            "error": err_top or "Not a git repository",
        }

    # Prevent git rev-parse from walking up into an unrelated parent git repo
    # when the plugin was extracted from a ZIP inside another repository.
    try:
        if Path(top).resolve() != repo_root.resolve():
            return {
                "supported": False,
                "reason": "not_git_repo",
                "error": "Plugin directory is not a standalone git repository (found unrelated parent repository).",
            }
    except OSError:
        pass

    rc_b, branch, _ = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    rc_h, head_short, _ = _run_git(repo_root, ["rev-parse", "--short", "HEAD"])
    rc_hf, head_full, _ = _run_git(repo_root, ["rev-parse", "HEAD"])
    rc_st, porcelain, _ = _run_git(repo_root, ["status", "--porcelain"])
    dirty_lines = [line for line in porcelain.splitlines() if line.strip()] if rc_st == 0 else []
    remote, remote_branch, upstream_ref = _resolve_upstream(repo_root)
    rc_url, remote_url, _ = _run_git(repo_root, ["remote", "get-url", remote])

    return {
        "supported": True,
        "repo_root": top,
        "branch": branch if rc_b == 0 else "",
        "local_commit": head_short if rc_h == 0 else "",
        "local_commit_full": head_full if rc_hf == 0 else "",
        "remote": remote,
        "remote_branch": remote_branch,
        "upstream": upstream_ref,
        "remote_url": remote_url if rc_url == 0 else "",
        "dirty": bool(dirty_lines),
        "dirty_count": len(dirty_lines),
    }


def check_for_updates(
    repo_root: Path,
    *,
    fetch: bool = True,
    timeout_sec: int = 20,
    force: bool = True,
    cache_ttl_sec: float = _DEFAULT_UPDATE_CACHE_TTL_SEC,
) -> dict[str, Any]:
    """Check whether upstream has newer commits without modifying the working tree."""
    cache_key = (str(repo_root.resolve()), bool(fetch))
    with _UPDATE_CACHE_LOCK:
        cache_gen = _UPDATE_CACHE_GENERATION
        if not force and cache_ttl_sec > 0:
            now = time.monotonic()
            cached = _UPDATE_CHECK_CACHE.get(cache_key)
            if cached and (now - cached[0]) < cache_ttl_sec:
                return dict(cached[1])

    current_version = _read_disk_version(repo_root)
    info = _read_repo_status(repo_root)
    base: dict[str, Any] = {
        "ok": False,
        "current_version": current_version,
        "supported": info.get("supported", False),
        "has_update": False,
        "update_key": "",
        "behind_count": 0,
        "ahead_count": 0,
        "commits": [],
    }
    base.update(info)
    if not info.get("supported"):
        base["repo_url"] = DEFAULT_REPO_URL
        base["release_url"] = DEFAULT_RELEASES_URL
        base["can_fast_forward"] = False
        if info.get("reason") in ("not_git_repo", "git_not_found"):
            base["update_mode"] = "release"
            if fetch:
                rel = _check_github_release(
                    current_version=current_version,
                    timeout_sec=min(timeout_sec, 10),
                )
                if rel.get("ok"):
                    has_upd = bool(rel["has_update"])
                    base.update(
                        {
                            "ok": True,
                            "latest_version": rel["latest_version"],
                            "release_url": rel["release_url"],
                            "published_at": rel.get("published_at", ""),
                            "has_update": has_upd,
                            "update_key": _compute_update_key(
                                has_update=has_upd,
                                current_version=current_version,
                                latest_version=str(rel["latest_version"]),
                            ),
                            "error": "",
                        }
                    )
                    with _UPDATE_CACHE_LOCK:
                        if _UPDATE_CACHE_GENERATION == cache_gen:
                            _UPDATE_CHECK_CACHE[cache_key] = (time.monotonic(), dict(base))
                else:
                    base["error"] = str(rel.get("error") or base.get("error") or "")
        return base

    remote = info["remote"]
    remote_branch = info["remote_branch"]
    upstream_ref = info["upstream"]

    if fetch:
        rc_f, _, err_f = _run_git(
            repo_root,
            ["fetch", "--quiet", remote, f"refs/heads/{remote_branch}:refs/remotes/{remote}/{remote_branch}"],
            timeout_sec=timeout_sec,
        )
        if rc_f != 0:
            rc_f, _, err_f = _run_git(
                repo_root,
                ["fetch", "--quiet", remote],
                timeout_sec=timeout_sec,
            )
        if rc_f != 0:
            base["error"] = err_f or f"Failed to fetch from {remote}/{remote_branch}"
            base["reason"] = "fetch_failed"
            return base

    # Re-resolve upstream ref or fall back to FETCH_HEAD when no tracking branch exists.
    rc_u, remote_short, _ = _run_git(repo_root, ["rev-parse", "--short", upstream_ref])
    compare_ref = upstream_ref
    if rc_u != 0:
        rc_fh, remote_short, _ = _run_git(repo_root, ["rev-parse", "--short", "FETCH_HEAD"])
        if rc_fh != 0:
            base["error"] = f"Upstream ref '{upstream_ref}' not found."
            base["reason"] = "upstream_missing"
            return base
        compare_ref = "FETCH_HEAD"

    rc_cnt, counts, err_cnt = _run_git(
        repo_root,
        ["rev-list", "--left-right", "--count", f"HEAD...{compare_ref}"],
    )
    if rc_cnt != 0:
        base["error"] = err_cnt or "Failed to compare local HEAD with upstream."
        base["reason"] = "compare_failed"
        return base

    parts = counts.split()
    ahead = int(parts[0]) if len(parts) >= 1 and parts[0].isdigit() else 0
    behind = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0

    commits: list[dict[str, str]] = []
    latest_version = ""
    if behind > 0:
        latest_version = _read_git_ref_version(repo_root, compare_ref)
        rc_log, log_out, _ = _run_git(
            repo_root,
            ["log", "--max-count=8", "--format=%h%x1f%cs%x1f%s", f"HEAD..{compare_ref}"],
        )
        if rc_log == 0 and log_out:
            for line in log_out.splitlines():
                segs = line.split("\x1f", 2)
                if len(segs) == 3:
                    commits.append({"sha": segs[0], "date": segs[1], "subject": segs[2]})

    has_upd = behind > 0
    base.update(
        {
            "ok": True,
            "remote_commit": remote_short,
            "ahead_count": ahead,
            "behind_count": behind,
            "has_update": has_upd,
            "latest_version": latest_version or current_version,
            "update_key": _compute_update_key(
                has_update=has_upd,
                current_version=current_version,
                latest_version=latest_version,
                remote_commit=remote_short,
            ),
            "can_fast_forward": has_upd and ahead == 0 and not info["dirty"],
            "commits": commits,
        }
    )
    with _UPDATE_CACHE_LOCK:
        if _UPDATE_CACHE_GENERATION == cache_gen:
            _UPDATE_CHECK_CACHE[cache_key] = (time.monotonic(), dict(base))
    return base


def apply_update(repo_root: Path, *, timeout_sec: int = 30) -> dict[str, Any]:
    """Safely fast-forward the repository when the worktree is completely clean."""
    clear_update_cache()
    check = check_for_updates(repo_root, fetch=True, timeout_sec=timeout_sec, force=True)
    if not check.get("supported"):
        return {
            **check,
            "ok": False,
            "updated": False,
            "error": check.get("error") or "One-click update requires a git clone installation.",
        }
    if not check.get("ok"):
        return {
            **check,
            "updated": False,
        }

    if check.get("dirty"):
        return {
            **check,
            "ok": False,
            "updated": False,
            "reason": "dirty_worktree",
            "error": f"Local working tree has {check.get('dirty_count', 0)} uncommitted change(s). Commit or stash them before updating.",
        }

    if not check.get("has_update"):
        return {
            **check,
            "ok": True,
            "updated": False,
            "reason": "up_to_date",
            "changed_files": [],
            "ui_updated": False,
            "backend_updated": False,
            "examples_updated": False,
            "restart_required": False,
        }

    old_head = check.get("local_commit_full") or ""
    remote = check["remote"]
    remote_branch = check["remote_branch"]

    rc_pull, pull_out, pull_err = _run_git(
        repo_root,
        ["pull", "--ff-only", remote, remote_branch],
        timeout_sec=timeout_sec,
    )
    if rc_pull != 0:
        return {
            **check,
            "ok": False,
            "updated": False,
            "reason": "ff_only_failed",
            "error": pull_err or pull_out or "Fast-forward pull failed (branch may have diverged).",
        }

    rc_new, new_head_full, _ = _run_git(repo_root, ["rev-parse", "HEAD"])
    rc_ns, new_head_short, _ = _run_git(repo_root, ["rev-parse", "--short", "HEAD"])

    changed_files: list[str] = []
    if old_head and rc_new == 0 and new_head_full and new_head_full != old_head:
        rc_diff, diff_out, _ = _run_git(repo_root, ["diff", "--name-only", f"{old_head}..{new_head_full}"])
        if rc_diff == 0 and diff_out:
            changed_files = [line.strip() for line in diff_out.splitlines() if line.strip()]

    ui_updated = any(f.startswith("ui/dist/") for f in changed_files)
    backend_updated = any(f.endswith(".py") for f in changed_files)
    examples_updated = any(f.startswith("examples/") for f in changed_files)

    clear_update_cache()
    return {
        "ok": True,
        "updated": True,
        "reason": "updated",
        "current_version": _read_disk_version(repo_root),
        "branch": check.get("branch", ""),
        "remote": remote,
        "remote_branch": remote_branch,
        "previous_commit": check.get("local_commit", ""),
        "local_commit": new_head_short if rc_ns == 0 else check.get("remote_commit", ""),
        "remote_commit": new_head_short if rc_ns == 0 else check.get("remote_commit", ""),
        "has_update": False,
        "update_key": "",
        "behind_count": 0,
        "ahead_count": 0,
        "dirty": False,
        "dirty_count": 0,
        "changed_files": changed_files,
        "ui_updated": ui_updated,
        "backend_updated": backend_updated,
        "examples_updated": examples_updated,
        "restart_required": backend_updated,
        "commits": check.get("commits", []),
    }
