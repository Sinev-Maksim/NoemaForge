#!/usr/bin/env python3
"""Read-only provider CLI inventory. Never execute CLIs, read auth files, or grant dispatch."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys

MAX_BYTES = 200_000_000
MAX_DIRS = 256
MAX_RESULTS = 32
ROLES = ('claude', 'codex')
SUFFIXES = ('.exe', '.com', '.cmd', '.bat', '.ps1', '')


def inspect_file(path):
    """Observed identity only; not a trusted launch permit or TOCTOU defense."""
    try:
        for p in reversed((path, *path.parents)):
            info = p.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                return {'classification': 'REPARSE_PATH_UNSUPPORTED'}
        before = path.stat()
        if not stat.S_ISREG(before.st_mode):
            return {'classification': 'NOT_REGULAR_FILE'}
        if not 0 < before.st_size <= MAX_BYTES:
            return {'classification': 'SIZE_OUTSIDE_DRIVER_LIMIT', 'bytes': before.st_size}
        h = hashlib.sha256()
        with path.open('rb') as f:
            header = f.read(64)
            pe = False
            machine = None
            if len(header) == 64 and header[:2] == b'MZ':
                offset = struct.unpack_from('<I', header, 60)[0]
                if 64 <= offset <= min(before.st_size - 6, 1_000_000):
                    f.seek(offset)
                    sig = f.read(6)
                    if len(sig) == 6 and sig[:4] == b'PE\0\0':
                        pe = True
                        machine = hex(struct.unpack_from('<H', sig, 4)[0])
            f.seek(0)
            total = 0
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    return {'classification': 'SIZE_OUTSIDE_DRIVER_LIMIT'}
                h.update(chunk)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino) or total != before.st_size:
            return {'classification': 'FILE_CHANGED_DURING_READ'}
        kind = 'PE_EXE_CANDIDATE' if pe and path.suffix.lower() == '.exe' else 'WRAPPER_OR_NON_PE'
        return {'classification': kind, 'bytes': total, 'sha256': h.hexdigest(), 'pe_machine': machine}
    except FileNotFoundError:
        return None
    except OSError:
        return {'classification': 'FILE_NOT_READABLE'}


def local_fixed_dir(raw, drive_type):
    # Reject relative paths, UNC, device namespace and non-fixed volumes.
    raw = raw.strip().strip('"')
    if not re.match(r'^[A-Za-z]:[\\/]', raw):
        return None
    if any(part in ('.', '..') or ':' in part for part in re.split(r'[\\/]', raw[3:])):
        return None
    if drive_type(raw[:2] + '\\') != 3:
        return None
    return Path(raw)


def main():
    if os.name != 'nt':
        print('FAIL_CLOSED=NATIVE_WINDOWS_REQUIRED', file=sys.stderr)
        return 2
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    get_drive = kernel.GetDriveTypeW
    get_drive.argtypes = [ctypes.c_wchar_p]
    get_drive.restype = ctypes.c_uint
    dirs = os.environ.get('PATH', '').split(os.pathsep)
    if len(dirs) > MAX_DIRS:
        print('FAIL_CLOSED=PATH_DIRECTORY_LIMIT', file=sys.stderr)
        return 2
    results = {role: [] for role in ROLES}
    seen = set()
    skipped = 0
    inaccessible = 0
    home = Path.home()
    for index, raw in enumerate(dirs):
        directory = local_fixed_dir(raw, get_drive)
        if directory is None:
            skipped += 1
            continue
        try:
            for parent in reversed((directory, *directory.parents)):
                info = parent.lstat()
                if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                        or getattr(info, 'st_file_attributes', 0) & 0x400):
                    raise OSError('UNSAFE_DIRECTORY')
        except OSError:
            inaccessible += 1
            continue
        for role in ROLES:
            for ext in SUFFIXES:
                path = directory / (role + ext)
                key = str(path).lower()
                if key in seen:
                    continue
                seen.add(key)
                # Avoid reporting a reparse directory for nonexistent filenames.
                try:
                    path.lstat()
                except FileNotFoundError:
                    continue
                except OSError:
                    continue
                result = inspect_file(path)
                if result is None:
                    continue
                try:
                    display = '$HOME\\' + str(path.relative_to(home))
                except ValueError:
                    display = str(path)
                results[role].append({'path': display, 'path_index': index, **result})
                if sum(map(len, results.values())) > MAX_RESULTS:
                    print('FAIL_CLOSED=PROVIDER_CANDIDATE_LIMIT', file=sys.stderr)
                    return 2
    print(json.dumps({'status': 'WINDOWS_PROVIDER_INVENTORY_ONLY', 'candidates': results,
                      'skipped_path_entries': skipped, 'inaccessible_path_entries': inaccessible,
                      'provider_calls': 0,
                      'credentials_read': False, 'launch_identity_attested': False,
                      'sandbox_attested': False, 'release': 'BLOCKED'}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
