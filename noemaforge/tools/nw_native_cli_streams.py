"""Bounded simultaneous stdout/stderr pump, independent of OS handles.

The native engine owns the process and supplies nonblocking read callbacks.
No process launch, network, credential reads or file mutation in this module.
"""
import time
from nw_native_cli_accounting import require


def collect_streams(*, read_chunk, poll_exit, close_job, timeout_sec, per_stream_limit,
                    now=time.monotonic, sleep=time.sleep):
    """read_chunk(stream, n) -> bytes, b'' for EOF, None if no data yet."""
    require(type(timeout_sec) is int and 1 <= timeout_sec <= 3600, 'LAB_STREAM_TIMEOUT')
    require(type(per_stream_limit) is int and 1 <= per_stream_limit <= 4_000_000, 'LAB_STREAM_LIMIT')
    data = {'stdout': bytearray(), 'stderr': bytearray()}; eof = set()
    deadline = now() + timeout_sec; exited = False; exit_code = None
    try:
        while not (exited and len(eof) == 2):
            require(now() < deadline, 'LAB_PROCESS_TIMEOUT')
            if not exited:
                code = poll_exit()
                if code is not None:
                    require(type(code) is int, 'LAB_EXIT_CODE_INVALID')
                    exit_code = code; exited = True
                    close_job()  # terminate any still-running descendants, then drain pipes
            progress = False
            for name in data:
                if name in eof:
                    continue
                n = min(65536, per_stream_limit + 1 - len(data[name]))
                chunk = read_chunk(name, n)
                if chunk is None:
                    continue
                require(type(chunk) is bytes and len(chunk) <= n, 'LAB_STREAM_READ_INVALID')
                if not chunk:
                    eof.add(name)
                    continue
                data[name].extend(chunk); progress = True
                require(len(data[name]) <= per_stream_limit, 'LAB_PROCESS_OUTPUT_LIMIT')
            if not progress and not (exited and len(eof) == 2):
                sleep(0.01)
    finally:
        if not exited:
            close_job()
    return exit_code, bytes(data['stdout']), bytes(data['stderr'])
