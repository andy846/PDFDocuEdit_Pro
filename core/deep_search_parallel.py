"""Coordinate cancellable PDF worker processes and stream their results to one writer."""
from __future__ import annotations

import ctypes
import json
import os
import signal
import subprocess
import sys
from collections import deque
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from queue import Empty, Full, Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic

from core.deep_search import (
    SearchBatch,
    SearchFile,
    SearchHit,
    SearchIssue,
    SearchRun,
    parse_keywords,
    search_folder_detailed,
)
from core.tools import ToolError

PARALLEL_MIN_FILES = 32
MAX_WORKERS = 4
NETWORK_READERS = 2
START_TIMEOUT = 15
WORKER_EVENTS = {
    'ready', 'discovered', 'discovery_error', 'buffered', 'paused', 'resumed', 'progress', 'hits', 'file', 'issue',
}


def is_network_folder(path):
    value = str(path).replace('\\', '/')
    if value.casefold().startswith('//?/unc/') or value.startswith('//') and not value.startswith(('//?/', '//./')):
        return True
    if os.name == 'nt':
        drive = PureWindowsPath(value.removeprefix('//?/')).drive
        if drive:
            get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
            get_drive_type.argtypes = [ctypes.c_wchar_p]
            get_drive_type.restype = ctypes.c_uint
            return get_drive_type(drive + '\\') == 4
    return False


class WorkerFailure(RuntimeError):
    pass


class SearchWorker:
    def __init__(self, directory, events):
        self.events = events
        self.ended = Event()
        self.pid = None
        self.job = None
        self.reading = self.paused = self.ready = False
        self.started = monotonic()
        args = ['--deep-search-worker'] if getattr(sys, 'frozen', False) else ['-m', 'core.deep_search_worker']
        try:
            self.process = subprocess.Popen(
                [sys.executable, *args, str(directory)], cwd=Path(__file__).resolve().parents[1],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            )
        except OSError as exc:
            raise WorkerFailure('Could not start a Deep Search worker.') from exc
        self.reader = Thread(target=self._read, name='deep-search-worker-output', daemon=True)
        self.reader.start()

    def _queue(self, message):
        while not self.ended.is_set():
            try:
                self.events.put((self, message), timeout=.05)
                return
            except Full:
                continue

    def _read(self):
        try:
            with self.process.stdout as stream:
                for line in stream:
                    if self.ended.is_set():
                        return
                    if not line.startswith(b'DEEP_SEARCH '):
                        continue
                    message = json.loads(line[len(b'DEEP_SEARCH '):])
                    if message['event'] not in WORKER_EVENTS:
                        break
                    if message['event'] == 'ready':
                        self.pid = message['pid']
                    self._queue(message)
        except (KeyError, OSError, TypeError, ValueError):
            pass
        self._queue({'event': 'failed'})

    def send(self, command, **fields):
        try:
            self.process.stdin.write((json.dumps({'command': command, **fields}) + '\n').encode('ascii'))
            self.process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise WorkerFailure('Deep Search worker stopped accepting requests.') from exc

    def close(self, *, force=False):
        self.ended.set()
        try:
            if self.process.poll() is None and not force:
                try:
                    self.send('close')
                    self.process.wait(timeout=.5)
                except (WorkerFailure, subprocess.TimeoutExpired):
                    force = True
            if force and self.reader.is_alive():
                if self.pid is not None and self.pid != self.process.pid:
                    try:
                        os.kill(self.pid, signal.SIGTERM)
                    except OSError:
                        pass
            if force and self.process.poll() is None:
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass
            try:
                self.process.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                # A redirected network read may still be unwinding after termination.
                pass
        finally:
            self.reader.join(timeout=1)
            self.process.stdin.close()


def _discovery(start, events, folder_path, subfolders, runtime):
    worker = start()
    while not runtime.search_control()[1]:
        try:
            _, message = events.get(timeout=.05)
        except Empty:
            if not worker.ready and monotonic() - worker.started > START_TIMEOUT:
                raise WorkerFailure('Deep Search discovery worker did not start.') from None
            continue
        event = message['event']
        if event == 'ready':
            worker.ready, worker.pid = True, message['pid']
            worker.send('discover', folder=str(folder_path), subfolders=subfolders)
        elif event == 'discovered':
            return Path(message['folder']), list(map(Path, message['files']))
        elif event == 'discovery_error':
            raise ToolError(message['message'])
        else:
            raise WorkerFailure('Deep Search discovery worker exited.')
    return None


def search_parallel(folder_path, query, subfolders, on_batch, progress, runtime, discard, *,
                    workers=None, network=False, buffer_network=True, discovered=None):
    """Scan an exact-text job using isolated processes, with bounded outstanding batches."""
    keywords = parse_keywords(query)
    limit = max(1, min(MAX_WORKERS, workers or max(1, (os.cpu_count() or 1) // 2)))
    events = Queue(maxsize=MAX_WORKERS * 4)
    live = []
    with TemporaryDirectory(prefix='pdfdocuedit-search-control-') as control:
        directory = Path(control)

        def start():
            worker = SearchWorker(directory, events)
            live.append(worker)
            return worker

        try:
            if discovered is None:
                progress(0, 0, 'Finding PDF files…')
                for attempt in range(2):
                    try:
                        discovered = _discovery(start, events, folder_path, subfolders, runtime)
                        break
                    except WorkerFailure:
                        for worker in live:
                            worker.close(force=True)
                        live.clear()
                        while not events.empty():
                            events.get_nowait()
                        if attempt:
                            raise
                        limit = 1
            if discovered is None:
                return SearchRun(str(folder_path), keywords, 0, 0, 0, 0, 0, 0)
            folder, files = discovered
            count = min(limit, len(files)) if len(files) >= PARALLEL_MIN_FILES or workers is not None else 1
            return _scan_files(folder, files, keywords, query, count, network, buffer_network, start, live, events,
                               directory / 'pause', on_batch, progress, runtime, discard)
        finally:
            for worker in live:
                worker.close(force=worker.job is not None or not worker.ready or runtime.search_control()[1])
            runtime.set_search_paused(False)


def _scan_files(folder, files, keywords, query, limit, network, buffered, start, live, events, pause,
                on_batch, progress, runtime, discard):
    remaining = deque(enumerate(files))
    retries = set()
    processed = matching = matches = errors = no_text = 0
    pausing = False

    def fail_worker(worker):
        nonlocal limit, processed, errors
        worker.close(force=True)
        live.remove(worker)
        limit = 1
        if worker.job is None:
            return
        index, path = worker.job
        discard(str(path))
        if index not in retries:
            retries.add(index)
            remaining.appendleft(worker.job)
        else:
            errors += 1
            processed += 1
            on_batch(SearchBatch(issue=SearchIssue(str(path), path.name,
                                                   'Deep Search worker stopped while reading this PDF.')))

    startup_failures = 0
    progress(0, len(files), 'Preparing PDF search…')
    while remaining or any(worker.job is not None for worker in live):
        requested, cancelled = runtime.search_control()
        if cancelled:
            break
        if requested != pausing:
            if requested:
                pause.touch()
            else:
                pause.unlink(missing_ok=True)
                for worker in live:
                    worker.paused = False
            pausing = requested
        active = sum(worker.job is not None for worker in live)
        runtime.set_search_paused(pausing and all(worker.paused or worker.job is None for worker in live))
        if not pausing and remaining:
            while len(live) < min(limit, active + len(remaining)) and startup_failures < 2:
                try:
                    start()
                except WorkerFailure:
                    startup_failures += 1
                    limit = 1
            if not live:
                if network:
                    raise WorkerFailure('Could not restart the isolated Deep Search worker for this network folder.')
                serial = _scan_remaining(folder, remaining, query, on_batch, progress, runtime, processed, len(files))
                processed += serial.files_processed
                matching += serial.matching_files
                matches += serial.matches
                errors += serial.errors
                no_text += serial.no_text_files
                break
            reads = sum(worker.reading for worker in live)
            for worker in tuple(live):
                if not remaining or active >= limit or network and reads >= NETWORK_READERS:
                    break
                if worker.ready and worker.job is None:
                    worker.job = remaining.popleft()
                    worker.paused, worker.reading = False, network
                    try:
                        worker.send('scan', path=str(worker.job[1]), keywords=keywords, buffered=network and buffered)
                    except WorkerFailure:
                        fail_worker(worker)
                        continue
                    active += 1
                    reads += network
        try:
            worker, message = events.get(timeout=.05)
        except Empty:
            for worker in tuple(live):
                if not worker.ready and monotonic() - worker.started > START_TIMEOUT:
                    startup_failures += 1
                    fail_worker(worker)
            continue
        if worker not in live:
            continue
        event = message['event']
        if event == 'ready':
            worker.ready, worker.pid = True, message['pid']
        elif event == 'failed':
            startup_failures += not worker.ready
            fail_worker(worker)
        elif worker.job is not None:
            index, path = worker.job
            if event == 'buffered':
                worker.reading = False
            elif event in ('paused', 'resumed'):
                worker.paused = event == 'paused'
            elif event == 'progress':
                progress(processed, len(files), f"{path.name} · page {message['page']}/{message['total']}")
            elif event == 'hits':
                hits = tuple(SearchHit(str(path), path.name, page, term, 'text', context, position)
                             for page, term, context, position in message['hits'])
                on_batch(SearchBatch(hits=hits, file_order=index, staged=True))
            elif event in ('file', 'issue'):
                if event == 'file':
                    summary = SearchFile(**message['file'])
                    matching += summary.matches > 0
                    matches += summary.matches
                    no_text += summary.no_text
                    on_batch(SearchBatch(file=summary, staged=True))
                else:
                    errors += 1
                    on_batch(SearchBatch(issue=SearchIssue(**message['issue']), staged=True))
                worker.job = None
                worker.reading = worker.paused = False
                processed += 1
                progress(processed, len(files), path.name)
            else:
                fail_worker(worker)
    return SearchRun(str(folder), keywords, len(files), processed, matching, matches, errors, no_text)


def _scan_remaining(folder, remaining, query, on_batch, progress, runtime, done, total):
    ordered = sorted(remaining)
    ranks = {str(path): rank for rank, path in ordered}

    def batch(value):
        order = ranks[value.hits[0].path] if value.hits else 0
        on_batch(replace(value, file_order=order, staged=True))

    return search_folder_detailed(folder, query, on_batch=batch, is_cancelled=runtime.checkpoint,
                                  progress=lambda current, _, label: progress(done + current, total, label),
                                  discovered=(folder, [path for _, path in ordered]))
