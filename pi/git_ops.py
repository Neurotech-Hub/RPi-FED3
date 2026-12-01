"""Git helpers for the web UI (pull on a trusted lab network only)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, List

from rules_loader import REPO_ROOT


def _run_git(args: List[str], timeout_s: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )


def git_status_summary() -> Dict[str, Any]:
    head = _run_git(["rev-parse", "--short", "HEAD"])
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    dirty = _run_git(["status", "--porcelain"])
    return {
        "repo": str(REPO_ROOT),
        "branch": branch.stdout.strip() if branch.returncode == 0 else "?",
        "head": head.stdout.strip() if head.returncode == 0 else "?",
        "dirty": bool(dirty.stdout.strip()) if dirty.returncode == 0 else True,
    }


def git_pull() -> Dict[str, Any]:
    """
    Fast-forward only pull. Returns ok, output, and whether an app restart is advised.
    """
    before = _run_git(["rev-parse", "HEAD"])
    before_sha = before.stdout.strip() if before.returncode == 0 else ""

    # Fetch + ff-only pull keeps local experiment files (active.yaml, devices.yaml) alone.
    fetch = _run_git(["fetch", "--prune", "origin"])
    if fetch.returncode != 0:
        return {
            "ok": False,
            "output": (fetch.stdout or "") + (fetch.stderr or ""),
            "restart_required": False,
            "changed": False,
        }

    pull = _run_git(["pull", "--ff-only"])
    output = ((fetch.stdout or "") + (fetch.stderr or "") + (pull.stdout or "") + (pull.stderr or "")).strip()
    if pull.returncode != 0:
        return {
            "ok": False,
            "output": output or "git pull --ff-only failed",
            "restart_required": False,
            "changed": False,
        }

    after = _run_git(["rev-parse", "HEAD"])
    after_sha = after.stdout.strip() if after.returncode == 0 else ""
    changed = bool(before_sha and after_sha and before_sha != after_sha)

    restart_required = False
    if changed and before_sha and after_sha:
        diff = _run_git(["diff", "--name-only", before_sha, after_sha])
        files = [ln.strip() for ln in (diff.stdout or "").splitlines() if ln.strip()]
        # Python modules need a process restart; static HTML can soft-reload.
        restart_required = any(f.startswith("pi/") and f.endswith(".py") for f in files)

    return {
        "ok": True,
        "output": output or ("Already up to date." if not changed else "Updated."),
        "changed": changed,
        "before": before_sha[:7] if before_sha else "",
        "after": after_sha[:7] if after_sha else "",
        "restart_required": restart_required,
        **git_status_summary(),
    }
