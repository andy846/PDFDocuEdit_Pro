import re
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import pymupdf as fitz
import pytest

from core.deep_search import SearchBatch, SearchHit, _matches, search_folder_detailed
from core.search_results_store import SearchResultsStore


@pytest.mark.parametrize('value', ['AAaa AbC abc x-1', 'K K İ ı ſ ss ß 中文 ABC', '😀中文 轉abc ＡＢＣ'])
def test_exact_prefilter_preserves_regex_semantics(value):
    from core.deep_search import ExactTextMatcher

    terms = ('aa', 'abc', 'k', 'i', 's', 'ß', '中文', 'x-1', 'a', 'K')
    patterns = tuple((term, re.compile(re.escape(term), re.IGNORECASE)) for term in terms)
    expected = _matches(value, patterns, 'file.pdf', 'file.pdf', 1, 'text')
    assert ExactTextMatcher(patterns).match(value, 'file.pdf', 'file.pdf', 1) == expected


def test_parallel_stream_matches_serial_and_preserves_order(tmp_path):
    from core.deep_search_parallel import search_parallel
    from core.deep_search_runtime import SearchRuntime

    for name, text in [('a.pdf', ['A aa 中 ABC'] * 8), ('b.pdf', ['a A abc']), ('c.pdf', [''])]:
        with fitz.open() as doc:
            for value in text:
                doc.new_page().insert_text((30, 50), value)
            doc.save(tmp_path / name)
    (tmp_path / 'bad.pdf').write_bytes(b'Invalid test PDF')
    baseline, optimized = SearchResultsStore(), SearchResultsStore()
    try:
        terms = 'a, aa, ABC, zzz'
        expected = search_folder_detailed(tmp_path, terms, on_batch=baseline.add)
        result = search_parallel(tmp_path, terms, True, optimized.add, lambda *_: None,
                                 SearchRuntime(optimized.path), optimized.discard_incomplete_file,
                                 workers=2, network=True)
        assert result == expected, optimized.issues()
        assert optimized.files() == baseline.files()
        assert [(i.path, i.filename) for i in optimized.issues()] == [(i.path, i.filename) for i in baseline.issues()]
        for sort in ('path COLLATE NOCASE, page, position, id', 'page, position, id', 'page DESC, position DESC, id DESC'):
            assert list(optimized.iter_hits(order=sort)) == list(baseline.iter_hits(order=sort))
    finally:
        baseline.close()
        optimized.close()


def test_ties_sort_by_scan_order_and_retry_discards_only_unfinished():
    store = SearchResultsStore()
    first = SearchHit('a.pdf', 'a.pdf', 1, 'A', 'text', 'A', 0)
    second = SearchHit('b.pdf', 'b.pdf', 1, 'A', 'text', 'A', 0)
    try:
        store.add(SearchBatch(hits=(second,), file_order=1))
        store.add(SearchBatch(hits=(first,), file_order=0))
        assert list(store.iter_hits(order='page, position, id')) == [first, second]
        assert list(store.iter_hits(order='page DESC, position DESC, id DESC')) == [second, first]
        store.discard_incomplete_file(first.path)
        assert list(store.iter_hits()) == [second]
    finally:
        store.close()


def test_parallel_hits_become_visible_at_completion_with_a_new_cutoff():
    from core.deep_search import SearchFile

    store = SearchResultsStore()
    hit = SearchHit('a.pdf', 'a.pdf', 1, 'A', 'text', 'A', 0)
    summary = SearchFile(hit.path, hit.filename, 1, 1, 1, False)
    try:
        store.add(SearchBatch(hits=(hit,), staged=True))
        assert store.hit_count() == 0
        store.discard_incomplete_file(hit.path)
        store.add(SearchBatch(hits=(hit,), staged=True))
        store.add(SearchBatch(file=summary, staged=True))
        assert store.hit_count(cutoff=0) == 0
        assert list(store.iter_hits()) == [hit]
    finally:
        store.close()


def test_ram_buffer_detects_source_change_and_large_files_use_direct_read(tmp_path, monkeypatch):
    from core import deep_search_worker as worker

    path = tmp_path / 'source.pdf'
    with fitz.open() as doc:
        doc.new_page().insert_text((30, 50), 'original')
        doc.save(path)

    def replace_source():
        with path.open('ab') as source:
            source.write(b'\n% source changed during search')

    with pytest.raises(ValueError, match='changed during search'):
        with worker.open_source(path, True, replace_source) as doc:
            assert doc[0].get_text().strip() == 'original'
    monkeypatch.setattr(worker, 'BUFFER_LIMIT', 1)
    with worker.open_source(path, True, lambda: pytest.fail('large files must be read directly')) as doc:
        assert doc[0].get_text().strip() == 'original'


def test_network_pause_then_cancel_retires_worker_and_keeps_completed_files(tmp_path, monkeypatch):
    from core import deep_search_parallel as parallel
    from core.deep_search_runtime import SearchRuntime

    for name, pages in [('complete.pdf', 1), ('paused.pdf', 240)]:
        with fitz.open() as doc:
            for _ in range(pages):
                doc.new_page().insert_text((30, 50), 'needle ' * 60)
            doc.save(tmp_path / name)
    store = SearchResultsStore()
    runtime = SearchRuntime(store.path)
    owners = []

    class TrackedWorker(parallel.SearchWorker):
        def __init__(self, *args):
            super().__init__(*args)
            owners.append(self)

    monkeypatch.setattr(parallel, 'SearchWorker', TrackedWorker)

    def report(_done, _total, detail):
        if detail.startswith('paused.pdf · page 1/') and not runtime.search_control()[1]:
            runtime.pause()

    def search():
        writer = SearchResultsStore.open_writer(store.path)
        try:
            return parallel.search_parallel(tmp_path, 'needle', True, writer.add, report, runtime,
                                            writer.discard_incomplete_file, workers=1, network=True)
        finally:
            writer.remove_incomplete_files()
            writer.close()

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(search)
            try:
                deadline = monotonic() + 8
                while not (runtime.paused or future.done()) and monotonic() < deadline:
                    sleep(.01)
                assert runtime.paused
            finally:
                runtime.cancel()
            result = future.result(timeout=4)
        assert result.files_processed == 1
        assert [file.filename for file in store.files()] == ['complete.pdf']
        assert all(hit.filename == 'complete.pdf' for hit in store.iter_hits())
        assert owners and all(worker.process.poll() is not None and not worker.reader.is_alive() for worker in owners)
    finally:
        store.close()


def test_cancel_while_network_discovery_waits(tmp_path, monkeypatch):
    from core import deep_search_parallel as parallel
    from core.deep_search_runtime import SearchRuntime

    store = SearchResultsStore()
    runtime = SearchRuntime(store.path)
    terminated = []

    class UnavailableShare:
        ready, job = False, None

        def __init__(self, _directory, events):
            events.put((self, {'event': 'ready', 'pid': 1}))

        def send(self, command, **_fields):
            assert command == 'discover'
            runtime.cancel()

        def close(self, *, force):
            terminated.append(force)

    monkeypatch.setattr(parallel, 'SearchWorker', UnavailableShare)
    try:
        result = parallel.search_parallel(tmp_path, 'needle', True, store.add, lambda *_: None,
                                          runtime, store.discard_incomplete_file, network=True)
        assert runtime.cancelled and result.files_processed == 0
        assert terminated == [True]
    finally:
        store.close()


def test_retry_uses_only_unfinished_file(tmp_path, monkeypatch):
    from core import deep_search_parallel as parallel
    from core.deep_search_runtime import SearchRuntime

    for name in ('a.pdf', 'b.pdf'):
        with fitz.open() as doc:
            doc.new_page().insert_text((30, 50), 'needle')
            doc.save(tmp_path / name)
    real_worker = parallel.SearchWorker
    scans = []

    class WorkerWithFailure(real_worker):
        def send(self, command, **fields):
            if command == 'scan':
                name = self.job[1].name
                scans.append(name)
                if name == 'b.pdf' and scans.count(name) == 1:
                    raise parallel.WorkerFailure('Simulated transport failure')
            return super().send(command, **fields)

    monkeypatch.setattr(parallel, 'SearchWorker', WorkerWithFailure)
    store = SearchResultsStore()
    try:
        run = parallel.search_parallel(tmp_path, 'needle', True, store.add, lambda *_: None,
                                       SearchRuntime(store.path), store.discard_incomplete_file,
                                       workers=1, network=True)
        assert scans == ['a.pdf', 'b.pdf', 'b.pdf']
        assert run.matches == store.hit_count() == 2
        assert run.errors == 0
    finally:
        store.close()


def test_large_local_search_uses_parallel_runtime_from_dialog(qt_application, tmp_path, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    from core import deep_search_runtime as runtime
    from core.deep_search_parallel import PARALLEL_MIN_FILES
    from ui.deep_search_dialog import DeepSearchDialog

    with fitz.open() as doc:
        doc.new_page().insert_text((30, 50), 'Needle')
        data = doc.tobytes()
    for index in range(PARALLEL_MIN_FILES):
        (tmp_path / f'doc-{index:02d}.pdf').write_bytes(data)
    jobs = []
    actual_search = runtime.search_parallel

    def observed(*args, **kwargs):
        jobs.append(kwargs['discovered'])
        return actual_search(*args, **kwargs)

    monkeypatch.setattr(runtime, 'search_parallel', observed)
    dialog = DeepSearchDialog(str(tmp_path))
    dialog.show()
    try:
        dialog.query.setText('needle, absent')
        QTest.mouseClick(dialog.search_button, Qt.MouseButton.LeftButton)
        deadline = monotonic() + 15
        while dialog._task is not None and monotonic() < deadline:
            QTest.qWait(10)
        assert dialog._task is None and 'Completed' in dialog.status.text(), dialog.status.text()
        assert len(jobs) == 1 and len(jobs[0][1]) == PARALLEL_MIN_FILES
        assert dialog._store.hit_count() == dialog.table.rowCount() == PARALLEL_MIN_FILES
        assert dialog.export_button.isEnabled()
    finally:
        dialog.close()
