#!/usr/bin/env python3
"""Read-only inspection of a frozen Night Watch v3.8.5 release archive.

Never extracts, imports or executes code from ZIPs and never invokes provider tools.
This is not a trusted runner invocation adapter or approval to call a model.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile

OUTER_SHA256 = "6adbcabac444c393cb40b7f4cb495b6a78d410c2adefe2ce81cbd74aad3dbd5d"
INNER_SHA256 = "16e11736e5241e310b56f84acdd3a71e1d95b9a27f3a29d9ee26f221b45e371c"
EXACT_BASE = "a3c172f5d60113876f0c103010de411fc30b8c38"
PREFIX = "NightWatch-v3.8.5-installer/"
INNER_PATH = PREFIX + "NightWatch-Sealed-Release-v3.8.5.zip"
MAX_OUTER = 2_000_000
MAX_INNER = 2_000_000
MAX_EXPANDED = 12_000_000
MAX_MEMBERS = 100
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class VerificationError(ValueError):
    pass


def require(truth: bool, code: str) -> None:
    if not truth:
        raise VerificationError(code)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def load_json(raw: bytes, limit: int = 100_000) -> dict:
    require(len(raw) <= limit, "JSON_TOO_BIG")
    try:
        obj = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda _: (_ for _ in ()).throw(ValueError("NON_FINITE_JSON")))
    except (UnicodeError, ValueError) as err:
        raise VerificationError("MALFORMED_PACKAGE_JSON") from err
    require(type(obj) is dict, "JSON_OBJECT_REQUIRED")
    return obj


def secure_members(z: zipfile.ZipFile, maximum: int) -> dict[str, zipfile.ZipInfo]:
    infos = z.infolist()
    require(0 < len(infos) <= MAX_MEMBERS, "UNEXPECTED_MEMBER_COUNT")
    result: dict[str, zipfile.ZipInfo] = {}
    size = 0
    for info in infos:
        name = info.filename
        require(not info.is_dir(), "UNEXPECTED_DIRECTORY")
        require(name not in result, "DUPLICATE_MEMBER")
        require(not name.startswith("/") and "\\" not in name and not any(p in ("", ".", "..") for p in name.split("/")), "UNSAFE_MEMBER_PATH")
        require(info.file_size <= maximum and info.file_size >= 0, "MEMBER_SIZE_LIMIT")
        size += info.file_size
        require(size <= MAX_EXPANDED, "PACKAGE_EXPANDED_SIZE_LIMIT")
        result[name] = info
    return result


def inspect_bytes(blob: bytes) -> dict:
    """Can be called on fixture bytes but always validates pinned production hashes."""
    require(len(blob) <= MAX_OUTER, "OUTER_SIZE_LIMIT")
    require(sha(blob) == OUTER_SHA256, "OUTER_SHA_MISMATCH")
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as outer:
            outer_members = secure_members(outer, MAX_OUTER)
            require(INNER_PATH in outer_members, "SEALED_INNER_MISSING")
            inner_bytes = outer.read(INNER_PATH)
            require(len(inner_bytes) <= MAX_INNER and sha(inner_bytes) == INNER_SHA256, "INNER_SHA_MISMATCH")
            installer = load_json(outer.read(PREFIX + "INSTALLER_MANIFEST.json"))
            require(installer.get("apiVersion") == "noemaforge.night-watch-installer/v1", "INSTALLER_API")
            require(installer.get("exactBase") == EXACT_BASE, "INSTALLER_BASE")
            require(installer.get("sealedReleaseSha256") == INNER_SHA256, "INSTALLER_INNER_BINDING")
            with zipfile.ZipFile(io.BytesIO(inner_bytes)) as inner:
                members = secure_members(inner, MAX_INNER)
                manifest = load_json(inner.read("SHA256SUMS.json"))
                require(manifest.get("apiVersion") == "noemaforge.package-sha256/v1", "CLOSURE_API")
                rows = manifest.get("files")
                require(type(rows) is list and len(rows) == len(members) - 1, "CLOSURE_LENGTH")
                names = set()
                for row in rows:
                    require(type(row) is dict, "CLOSURE_ROW")
                    name, checksum, size = row.get("path"), row.get("sha256"), row.get("size")
                    require(type(name) is str and name in members and name != "SHA256SUMS.json", "CLOSURE_NAME")
                    require(name not in names and type(checksum) is str and HEX64.fullmatch(checksum) is not None, "CLOSURE_DUPLICATE_OR_SHA")
                    require(type(size) is int and size == members[name].file_size, "CLOSURE_SIZE")
                    require(sha(inner.read(name)) == checksum, "CLOSURE_SHA_MISMATCH")
                    names.add(name)
                require(names == set(members) - {"SHA256SUMS.json"}, "CLOSURE_INCOMPLETE")
                policy = load_json(inner.read("SELF_HEAL_POLICY.json"))
                require(policy.get("apiVersion") == "noemaforge.night-watch-self-heal-policy/v1", "SELF_HEAL_POLICY_API")
                require(policy.get("stagnation_limit_per_task") == 2, "NATIVE_STAGNATION_POLICY_DRIFT")
                require(policy.get("traversal_depth_limit") == 0, "NATIVE_TRAVERSAL_POLICY_DRIFT")
                runner = inner.read("RUN_AGENT_SELF_HEAL.ps1").decode("utf-8-sig")
                require(runner.startswith("param(") and "$ExpectedBase = \"" + EXACT_BASE + "\"" in runner, "RUNNER_INTERFACE_DRIFT")
                require("[int]$StagnationLimitPerTask = -1" in runner and "[int]$TraversalDepthLimit = -1" in runner, "RUNNER_PARAMS_DRIFT")
                require("[string]$TranscriptPath = \"\"" in runner, "RUNNER_PARAMS_DRIFT")
                return {
                    "apiVersion": "noemaforge.nw-sealed-runner-inventory/v1",
                    "status": "SEALED_BYTES_VERIFIED_READ_ONLY",
                    "package_version": "v3.8.5",
                    "outer_sha256": OUTER_SHA256,
                    "inner_sha256": INNER_SHA256,
                    "exact_base": EXACT_BASE,
                    "inner_members_verified": len(names),
                    "native_product_stagnation_limit": 2,
                    "native_control_retries": 4,
                    "runner_parameters": ["StagnationLimitPerTask", "TraversalDepthLimit", "TranscriptPath"],
                    "safe_to_dispatch_on_windows_ipc_work_item": False,
                    "native_target_host_installation_verified": False,
                    "model_calls_executed": 0,
                    "release": "BLOCKED",
                }
    except (zipfile.BadZipFile, KeyError, OSError, UnicodeError) as err:
        raise VerificationError("ARCHIVE_BAD_OR_INCOMPLETE") from err


def inspect(path: Path) -> dict:
    require(path.is_file() and not path.is_symlink(), "SOURCE_NOT_PLAIN_FILE")
    require(path.stat().st_size <= MAX_OUTER, "OUTER_SIZE_LIMIT")
    return inspect_bytes(path.read_bytes())


def main(argv=None):
    parser = argparse.ArgumentParser(description="READ ONLY: Verify frozen Night Watch sealed release and runner contract")
    parser.add_argument("--archive", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(inspect(args.archive), sort_keys=True))
        return 0
    except (VerificationError, OSError) as exc:
        print("FAIL_CLOSED=" + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
