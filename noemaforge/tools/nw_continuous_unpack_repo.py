#!/usr/bin/env python3
"""Verify/expand pinned 24/7 Night Watch source+tests; no code execution."""
from __future__ import annotations
import argparse
import base64
import binascii
import hashlib
import json
from pathlib import Path
import os
import sys
import uuid
import zlib

DELTA_SHA = 'ea3de59e96f6ebc4ba1dcaff974596b691c3ff95236c632fa47d530831b77a19'
MANIFEST = 'noemaforge/tools/nw_continuous_v2_delta.json'
ALLOW = ('nw_continuous_supervisor.py', 'test_nw_continuous_supervisor.py')


def verify_and_extract(repo_root: Path, dest: Path | None = None):
    root = Path(repo_root).absolute()
    if root.is_symlink() or not root.is_dir():
        raise ValueError('REPO_ROOT_INVALID')
    delta_path = root / MANIFEST
    if delta_path.is_symlink() or not delta_path.is_file() or delta_path.stat().st_size > 20000:
        raise ValueError('MANIFEST_MISSING')
    raw_delta = delta_path.read_bytes()
    if hashlib.sha256(raw_delta).hexdigest() != DELTA_SHA:
        raise ValueError('MANIFEST_SHA_MISMATCH')
    config = json.loads(raw_delta)
    if config.get('apiVersion') != 'noemaforge.nw-continuous-source-delta/v1' or set(config['files']) != set(ALLOW):
        raise ValueError('MANIFEST_SCHEMA')
    result = {}
    for name in ALLOW:
        item = config['files'][name]
        if set(item) != {'base_length','base_sha256','compressed','final_length','final_sha256','old','new'}:
            raise ValueError('FILE_MANIFEST_SCHEMA')
        compressed = item['compressed']
        if compressed != 'noemaforge/' + ('tools/' if name == ALLOW[0] else 'tests/') + name + '.zlib.b64':
            raise ValueError('BUNDLE_PATH_NOT_ALLOWED')
        src = root / compressed
        if src.is_symlink() or not src.is_file() or src.stat().st_size > 30000:
            raise ValueError('SOURCE_BUNDLE_MISSING')
        try:
            binary = base64.b64decode(src.read_bytes().strip(), validate=True)
            decoder = zlib.decompressobj()
            data = decoder.decompress(binary, item['base_length'] + 1)
            data += decoder.flush()
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise ValueError('BAD_COMPRESSED_FRAME')
        except (binascii.Error, zlib.error, ValueError) as err:
            raise ValueError('SOURCE_BUNDLE_CORRUPT') from err
        if len(data) != item['base_length'] or hashlib.sha256(data).hexdigest() != item['base_sha256']:
            raise ValueError('SOURCE_BASE_SHA_MISMATCH')
        text = data.decode('ascii')
        if text.count(item['old']) != 1:
            raise ValueError('SOURCE_PATCH_AMBIGUOUS')
        final = text.replace(item['old'], item['new'], 1).encode('ascii')
        if len(final) != item['final_length'] or hashlib.sha256(final).hexdigest() != item['final_sha256']:
            raise ValueError('FINAL_SOURCE_SHA_MISMATCH')
        result[name] = (final, item['final_sha256'])
    if dest is not None:
        out = Path(dest).absolute()
        if out.is_symlink():
            raise ValueError('DESTINATION_SYMLINK')
        out.mkdir(parents=True, exist_ok=True)
        for name, (raw, _) in result.items():
            target = out / name
            if target.is_symlink():
                raise ValueError('TARGET_SYMLINK')
            if target.exists():
                if target.read_bytes() != raw:
                    raise ValueError('TARGET_DIFFERS')
                continue
            tmp = target.with_name(name + '.' + uuid.uuid4().hex + '.tmp')
            try:
                with tmp.open('xb') as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                if target.exists():
                    raise ValueError('TARGET_RACE')
                os.replace(tmp, target)
            finally:
                if tmp.exists():
                    tmp.unlink()
    return {name: sha for name, (raw, sha) in result.items()}


def main(argv=None):
    p = argparse.ArgumentParser(description='Verify and optionally extract, NEVER execute NW source bundle')
    p.add_argument('--repo-root', type=Path, required=True)
    p.add_argument('--dest', type=Path)
    args = p.parse_args(argv)
    try:
        for name, sha in verify_and_extract(args.repo_root, args.dest).items():
            print('SOURCE_VERIFIED=' + name + ';SHA256=' + sha)
        print('MODE=' + ('EXTRACTED_NO_EXECUTION' if args.dest else 'READ_ONLY_VERIFIED'))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as err:
        print('FAIL_CLOSED=' + str(err), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
