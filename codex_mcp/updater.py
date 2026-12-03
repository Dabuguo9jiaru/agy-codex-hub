"""Safe git-based plugin update checker and fast-forward updater (zero external deps)."""

from __future__ import annotations

from pathlib import Path
import subprocess
from typing import Any

from .__version__ import __version__


def _run_git(
    repo_root: Path,
    args: list[str],
    *,
    timeout_sec: int = 20,
) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(3, int(timeout_sec)),
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return 127, "", "git executable not found in PATH"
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


def _read_repo_status(repo_root: Path) -> dict[str, Any]:
    rc_top, top, err_top = _run_git(repo_root, ["rev-parse", "--show-toplevel"])
    if rc_top != 0 or not top:
        return {
            "supported": False,
            "reason": "not_git_repo",
            "error": err_top or "Not a git repository",
        }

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
) -> dict[str, Any]:
    """Check whether upstream has newer commits without modifying the working tree."""
    info = _read_repo_status(repo_root)
    base: dict[str, Any] = {
        "ok": False,
        "current_version": __version__,
        "supported": info.get("supported", False),
        "has_update": False,
        "behind_count": 0,
        "ahead_count": 0,
        "commits": [],
    }
    base.update(info)
    if not info.get("supported"):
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
    if behind > 0:
        rc_log, log_out, _ = _run_git(
            repo_root,
            ["log", "--max-count=8", "--format=%h%x1f%cs%x1f%s", f"HEAD..{compare_ref}"],
        )
        if rc_log == 0 and log_out:
            for line in log_out.splitlines():
                segs = line.split("\x1f", 2)
                if len(segs) == 3:
                    commits.append({"sha": segs[0], "date": segs[1], "subject": segs[2]})

    base.update(
        {
            "ok": True,
            "remote_commit": remote_short,
            "ahead_count": ahead,
            "behind_count": behind,
            "has_update": behind > 0,
            "can_fast_forward": behind > 0 and ahead == 0 and not info["dirty"],
            "commits": commits,
        }
    )
    return base


def apply_update(repo_root: Path, *, timeout_sec: int = 30) -> dict[str, Any]:
    """Safely fast-forward the repository when the worktree is completely clean."""
    check = check_for_updates(repo_root, fetch=True, timeout_sec=timeout_sec)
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

    return {
        "ok": True,
        "updated": True,
        "reason": "updated",
        "current_version": __version__,
        "branch": check.get("branch", ""),
        "remote": remote,
        "remote_branch": remote_branch,
        "previous_commit": check.get("local_commit", ""),
        "local_commit": new_head_short if rc_ns == 0 else check.get("remote_commit", ""),
        "remote_commit": new_head_short if rc_ns == 0 else check.get("remote_commit", ""),
        "has_update": False,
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
