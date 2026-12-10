"""Headless, single-threaded MuPDF scanning process for Deep Search."""
from __future__ import annotations

import json
import os
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from functools import partial
from pathlib import Path
from time import monotonic, sleep

import pymupdf as fitz

from core.deep_search import ExactTextMatcher, compile_patterns, discover_files, scan_file

BUFFER_LIMIT = 64 * 1024 * 1024


def _fingerprint(status):
    return status.st_size, status.st_mtime_ns, status.st_ctime_ns, status.st_ino, status.st_dev


@contextmanager
def open_source(path, buffered, loaded):
    before = _fingerprint(path.stat())
    if buffered and 0 < before[0] <= BUFFER_LIMIT:
        with path.open('rb') as source:
            opened = _fingerprint(os.fstat(source.fileno()))
            data = source.read(before[0])
            # Windows can report different identity fields for path and handle stats.
            if len(data) != before[0] or opened[0] != before[0] or _fingerprint(os.fstat(source.fileno())) != opened:
                raise ValueError('Source PDF changed while reading.')
        loaded()
        with fitz.open(stream=data, filetype='pdf') as document:
            yield document
    else:
        with fitz.open(path) as document:
            yield document
    if _fingerprint(path.stat()) != before:
        raise ValueError('Source PDF changed during search.')


def serve(directory, stdin, stdout):
    pause = directory / 'pause'
    keywords, matcher = None, None

    def send(event, **fields):
        print('DEEP_SEARCH ' + json.dumps({'event': event, **fields}, separators=(',', ':')), file=stdout, flush=True)

    send('ready', pid=os.getpid())
    for line in stdin:
        request = json.loads(line)
        command = request['command']
        if command == 'close':
            return
        if command == 'discover':
            try:
                folder, paths = discover_files(request['folder'], request['subfolders'])
                send('discovered', folder=str(folder), files=[str(path) for path in paths])
            except Exception as exc:
                send('discovery_error', message=str(exc) or type(exc).__name__)
            continue
        if command != 'scan':
            raise ValueError('Unknown Deep Search worker command.')

        terms = tuple(request['keywords'])
        if terms != keywords:
            keywords, matcher = terms, ExactTextMatcher(compile_patterns(terms))
        path = Path(request['path'])
        next_pause_check = next_progress = 0.0

        def checkpoint():
            nonlocal next_pause_check
            now = monotonic()
            if now >= next_pause_check:
                if pause.exists():
                    send('paused')
                    while pause.exists():
                        sleep(.05)
                    send('resumed')
                next_pause_check = monotonic() + .03
            return False

        def progress(page, total):
            nonlocal next_progress
            now = monotonic()
            if now >= next_progress:
                send('progress', page=page, total=total)
                next_progress = now + .15

        checkpoint()
        open_document = partial(open_source, buffered=request['buffered'], loaded=partial(send, 'buffered'))
        for batch in scan_file(path, matcher, progress=progress, is_cancelled=checkpoint, open_document=open_document):
            if batch.hits:
                send('hits', hits=[(hit.page, hit.keyword, hit.context, hit.position) for hit in batch.hits])
            elif batch.file:
                send('file', file=asdict(batch.file))
            else:
                send('issue', issue=asdict(batch.issue))


def main(argv=None):
    from auth.guard import require_worker_access
    from core.print_worker import _windows_pipe_stream

    require_worker_access()
    with ExitStack() as stack:
        stdin = sys.stdin if sys.stdin is not None else stack.enter_context(_windows_pipe_stream(-10, 'r'))
        stdout = sys.stdout if sys.stdout is not None else stack.enter_context(_windows_pipe_stream(-11, 'w'))
        serve(Path((sys.argv[1:] if argv is None else argv)[0]), stdin, stdout)


if __name__ == '__main__':
    main()
