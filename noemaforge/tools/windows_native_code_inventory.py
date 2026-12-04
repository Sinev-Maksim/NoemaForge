#!/usr/bin/env python3
"""Read-only, deterministic inventory of tracked NF code for Windows native agents.

Enumerates Git-tracked source/config/workflows, not private run state. The output
is a code navigation index, never a security, test, or release attestation.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from collections import Counter

API = "noemaforge.windows-native-code-inventory/v1"
TAGS = {
    "win32_ipc": re.compile(r"AF_PIPE|AF_UNIX|named.?pipe|multiprocessing\.connection|socketserver", re.I),
    "posix_paths": re.compile(r"/(?:run|opt|var/lib)/noemaforge|/var/lib/modelstore|/workspace", re.I),
    "shell_or_process": re.compile(r"\bsubprocess\b|os\.system|Popen\(|Start-Process"),
    "sandbox": re.compile(r"\bbwrap\b|\bpodman\b|\bAppContainer\b|JobObject|restricted.token", re.I),
    "auth_epoch": re.compile(r"verify_token|capability|epoch_id|Contract Epoch|tokens_dir", re.I),
    "worker_lease": re.compile(r"exclusive.lease|semaphore|resource.broker|worktree", re.I),
    "agent_routing": re.compile(r"Claude|Codex|CodeRabbit|independent.review", re.I),
}
CORE_NAMES = {
    "toolproxy", "caps", "epoch", "sandbox", "platform_paths",
    "worktree_manager", "dev_team_runtime", "evolution_execution_contracts_runtime",
    "night_watch_routing_runtime", "nwev21_prestart_runtime",
    "windows_native_toolproxy_transport",
}


def in_scope(relative: str) -> bool:
    if relative in ("AGENTS.md", "CLAUDE.md", "NW_CONTEXT.md", "Claude_stats.md"):
        return True
    if relative.startswith("noemaforge/src/") and relative.endswith(".py"):
        return True
    if relative.startswith("noemaforge/tests/") and relative.endswith(".py"):
        return True
    if relative.startswith("noemaforge/configs/") and relative.endswith((".yaml", ".yml", ".json")):
        return True
    if relative.startswith(".github/workflows/") and relative.endswith((".yaml", ".yml")):
        return True
    return False


def tracked(root: Path) -> list[str]:
    cp = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=30,
    )
    if cp.returncode:
        raise RuntimeError("git_ls_files_failed")
    return sorted(p.decode("utf-8", "surrogateescape").replace("\\", "/")
                  for p in cp.stdout.split(b"\0") if p)


def index_content(relative: str, text: str, size: int, sha256: str) -> dict:
    item: dict = {
        "path": relative, "bytes": size, "sha256": sha256,
        "tags": sorted(tag for tag, pattern in TAGS.items() if pattern.search(text)),
    }
    if relative.endswith(".py"):
        try:
            tree = ast.parse(text, filename=relative)
        except SyntaxError:
            item["parse_status"] = "SYNTAX_ERROR"
            return item
        names = [node.name for node in tree.body
                 if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
        modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(x.name for x in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
        item["symbols"] = sorted(names)[:150]
        item["imports"] = sorted(modules)
        item["parse_status"] = "OK"
    return item


def inventory(root: Path, max_files: int = 4500, max_file_bytes: int = 2_000_000) -> dict:
    repo = root.resolve()
    if not repo.is_dir():
        raise ValueError("repository_missing")
    cp = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
        text=True, timeout=15, check=False,
    )
    if cp.returncode or not re.fullmatch(r"[a-f0-9]{40}", cp.stdout.strip()):
        raise ValueError("git_head_unavailable")
    all_files = tracked(repo)
    selected = [p for p in all_files if in_scope(p)]
    if not selected or len(selected) > max_files:
        raise ValueError("invalid_scope_file_count")
    rows = []
    skipped = []
    for relative in selected:
        path = repo / relative
        if path.is_symlink() or not path.is_file():
            skipped.append({"path": relative, "reason": "missing_or_symlink"})
            continue
        size = path.stat().st_size
        if size > max_file_bytes:
            skipped.append({"path": relative, "reason": "size_limit"})
            continue
        raw = path.read_bytes()
        try:
            value = raw.decode("utf-8")
        except UnicodeDecodeError:
            skipped.append({"path": relative, "reason": "not_utf8"})
            continue
        rows.append(index_content(relative, value, size, hashlib.sha256(raw).hexdigest()))
    known_modules = {
        p["path"].removeprefix("noemaforge/src/").removesuffix(".py").replace("/", "."):
        p["path"] for p in rows
        if p["path"].startswith("noemaforge/src/") and p["path"].endswith(".py")
    }
    for item in rows:
        if "imports" in item:
            item["internal_dependencies"] = sorted({
                known_modules[mod] for mod in item["imports"] if mod in known_modules
            })
            del item["imports"]  # avoid unbounded external import inventory
    return {
        "apiVersion": API,
        "kind": "ReadOnlyTrackedCodeInventory",
        "source_sha": cp.stdout.strip(),
        "scope": "tracked Python source/tests, configuration, CI, agent instructions",
        "limitations": [
            "does not inspect untracked, private or generated files",
            "does not prove call-graph coverage or runtime compatibility",
            "risk tags are lexical leads and must be reviewed by agents",
        ],
        "stats": {
            "tracked_total": len(all_files), "scoped": len(selected),
            "indexed": len(rows), "skipped": len(skipped),
            "tags": dict(sorted(Counter(t for row in rows for t in row["tags"]).items())),
        },
        "critical_module_paths": sorted(
            item["path"] for item in rows if item["path"].startswith("noemaforge/src/")
            and Path(item["path"]).stem in CORE_NAMES
        ),
        "files": rows,
        "skipped": skipped,
        "status": "INVENTORY_ONLY_NO_MODEL_AUTHORITY",
    }


def main() -> int:
    p = argparse.ArgumentParser(description="Index tracked NF paths without editing the repo")
    p.add_argument("--repo-root", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    root = args.repo_root.resolve()
    out = args.output.resolve()
    if out == root or root in out.parents:
        p.error("output must be outside the Git worktree")
    if not out.parent.is_dir():
        p.error("output parent does not exist")
    report = inventory(root)
    out.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"sha": report["source_sha"], **report["stats"], "output": str(out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
