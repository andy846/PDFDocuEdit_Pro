import fitz
import pytest

from core import comparison
from core.comparison import Feature, align_pages, compare_snapshots, manual_pair, snapshot_file, unpair
from core.tasks import TaskCancelled


def pdf(pages):
    with fitz.open() as doc:
        for text in pages:
            page = doc.new_page()
            page.insert_text((50, 60), text)
        return doc.tobytes()


def test_same_and_inserted_pages():
    a = pdf(['First original page', 'Second unique page', 'Third page'])
    assert all(p.status == 'Same' for p in compare_snapshots(a, a))
    b = pdf(['First original page', 'An inserted page', 'Second unique page', 'Third page'])
    result = compare_snapshots(a, b)
    assert [(p.a, p.b) for p in result] == [(0, 0), (None, 1), (1, 2), (2, 3)]
    assert result[1].status == 'Added'
    assert compare_snapshots(b, a)[1].status == 'Deleted'


def test_text_changes_regions_and_sizes():
    result = compare_snapshots(pdf(['The amount is 100']), pdf(['The amount is 200']))[0]
    assert result.status == 'Modified'
    assert result.text[0].before == '100'
    assert result.text[0].after == '200'
    assert result.a_regions and result.b_regions
    with fitz.open(stream=pdf(['']), filetype='pdf') as a, fitz.open() as b:
        b.new_page(width=300, height=300)
        result = compare_snapshots(a.tobytes(), b.tobytes())[0]
        assert result.status == 'Modified'
        assert not result.has_text


def test_scans_rotation_and_cancellation():
    with fitz.open() as a, fitz.open() as b:
        a.new_page().draw_rect(fitz.Rect(20, 20, 70, 70), fill=(0, 0, 0))
        b.new_page().draw_rect(fitz.Rect(25, 20, 70, 70), fill=(0, 0, 0))
        result = compare_snapshots(a.tobytes(), b.tobytes())[0]
        assert not result.has_text
        assert result.status == 'Modified'
        b[0].set_rotation(90)
        assert compare_snapshots(a.tobytes(), b.tobytes())[0].status == 'Modified'
        with pytest.raises(TaskCancelled):
            compare_snapshots(a.tobytes(), b.tobytes(), cancelled=lambda: True)


def test_manual_pairing_preserves_pages():
    pairs = [(0, 0), (1, 1), (2, 2)]
    split = unpair(pairs, 1)
    assert split == [(0, 0), (1, None), (None, 1), (2, 2)]
    assert manual_pair(split, 1, 1) == pairs
    with pytest.raises(ValueError, match='cross'):
        manual_pair(pairs, 0, 2)


def test_encrypted_snapshot_is_independent(tmp_path):
    path = tmp_path / 'secret.pdf'
    with fitz.open(stream=pdf(['Private page']), filetype='pdf') as doc:
        doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw='test', owner_pw='owner')
    with pytest.raises(ValueError):
        snapshot_file(path)
    snapshot = snapshot_file(path, 'test')
    path.write_bytes(pdf(['Changed source']))
    assert compare_snapshots(snapshot, snapshot)[0].status == 'Same'
    assert compare_snapshots(snapshot, snapshot_file(path))[0].status != 'Same'


def test_workspace_async_and_stale():
    from PyQt6.QtCore import QEventLoop, QTimer
    from PyQt6.QtWidgets import QApplication

    from dialogs.comparison_dialog import ComparisonDialog
    app = QApplication.instance() or QApplication([])
    a, b = pdf(['Amount 10']), pdf(['Amount 20'])
    revision = [1]
    dialog = ComparisonDialog(('A', lambda: a, lambda: revision[0]), [('B', lambda: b, lambda: 1)])
    try:
        dialog.start_comparison()
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if dialog._task is None else None)
        timer.start(20)
        QTimer.singleShot(10000, loop.quit)
        loop.exec()
        timer.stop()
        assert dialog._task is None
        assert dialog.results[0].status == 'Modified'
        revision[0] += 1
        dialog.check_stale()
        assert 'out of date' in dialog.status.text()
        app.processEvents()
    finally:
        dialog.close()


def test_manual_pair_across_unpaired_pages():
    result = manual_pair([(0, None), (1, None), (None, 0), (None, 1)], 0, 1)
    assert result == [(None, 0), (0, 1), (1, None)]


def test_small_changed_run_uses_python_page_indices():
    a = pdf(["Record one original", "Record two original", "Exact last page"])
    b = pdf(["Record one revised", "Record two revised", "Exact last page"])
    assert [(row.a, row.b, row.status) for row in compare_snapshots(a, b)] == [
        (0, 0, "Modified"), (1, 1, "Modified"), (2, 2, "Same"),
    ]


def test_large_changed_run_aligns_mid_document_insertion_and_deletion(monkeypatch):
    left = [f"Record {i:05d}\nOriginal revision" for i in range(510)]
    right = [f"Record {i:05d}\nRevised content" for i in range(510)]
    right.insert(270, "Inserted page")
    a, b = pdf(left), pdf(right)
    monkeypatch.setattr(comparison, "text_differences", lambda *_: ((), False))
    monkeypatch.setattr(comparison, "visual_differences", lambda *_: ((), ()))

    for old, new, side, status in ((a, b, "b", "Added"), (b, a, "a", "Deleted")):
        results = compare_snapshots(old, new)
        assert [(getattr(row, side), row.status) for row in results if row.a is None or row.b is None] == [(270, status)]
        assert [(row.a, row.b) for row in results[271:274]] == (
            [(270, 271), (271, 272), (272, 273)] if side == "b" else [(271, 270), (272, 271), (273, 272)]
        )


def test_repetitive_large_documents_skip_quadratic_exact_matching(monkeypatch):
    blank = Feature("", "blank", b"", (595, 842))
    anchor = Feature("", "separator", b"", (595, 842))
    inserted = Feature("", "inserted", b"", (595, 842))
    a = [blank] * 5000 + [anchor] + [blank] * 4999
    b = a[:7500] + [inserted] + a[7500:]

    def unexpected_matcher(*_args, **_kwargs):
        pytest.fail("Repeated digests must bypass SequenceMatcher.")

    monkeypatch.setattr(comparison.difflib, "SequenceMatcher", unexpected_matcher)
    assert align_pages(a, a).pairs == [(i, i) for i in range(len(a))]
    result = align_pages(a, b)
    assert result.pairs[:5001] == [(i, i) for i in range(5001)]
    assert sorted(i for i, _ in result.pairs if i is not None) == list(range(len(a)))
    assert sorted(j for _, j in result.pairs if j is not None) == list(range(len(b)))
    assert result.review == set(result.pairs[5001:])
    assert all((i is None) != (j is None) for i, j in result.review)


def test_long_ordered_unique_anchors_avoid_repeated_exact_matching(monkeypatch):
    a, b = [], []
    for i in range(6000):
        anchor = Feature("", f"same-{i}", b"", ())
        a.extend((anchor, Feature("", f"left-{i}", b"", ())))
        b.extend((anchor, Feature("", f"right-{i}", b"", ())))

    def unexpected_matcher(*_args, **_kwargs):
        pytest.fail("Ordered unique matches should not rescan the exact candidates.")

    monkeypatch.setattr(comparison.difflib, "SequenceMatcher", unexpected_matcher)
    monkeypatch.setattr(comparison, "similarity", lambda *_: 0.95)
    result = align_pages(a, b)
    assert result.pairs == [(i, i) for i in range(12_000)]
    assert not result.review


def test_repetition_outside_a_small_bounded_gap_keeps_normal_pairing(monkeypatch):
    monkeypatch.setattr(comparison, "ALIGNMENT_CELL_LIMIT", 4)
    image = bytes(1024)
    blank = Feature("", "blank", image, ())
    first = Feature("", "exact-a", image, ())
    last = Feature("", "exact-b", image, ())
    left = [blank] * 3 + [first, Feature("Record amount 100", "old", image, ()), last]
    right = [blank] * 3 + [first, Feature("Record amount 200", "new", image, ()), last]
    result = align_pages(left, right)
    assert result.pairs == [(i, i) for i in range(len(left))]
    assert not result.review


def test_large_changed_run_rejects_crossing_and_single_line_matches(monkeypatch):
    def feature(digest, *lines):
        return Feature("", digest, b"", (), lines)

    monkeypatch.setattr(comparison, "ALIGNMENT_CELL_LIMIT", 2)
    left = [
        feature("a", "Document first", "First code"),
        feature("b", "Document second", "Second code"),
        feature("c", "An isolated match"),
        feature("d", "Common boilerplate"),
        feature("e", "Common boilerplate"),
    ]
    right = [
        feature("x", "Document second", "Second code"),
        feature("y", "Document first", "First code"),
        feature("z", "An isolated match"),
        feature("w", "Common boilerplate"),
        feature("v", "Common boilerplate"),
    ]
    result = align_pages(left, right)
    assert len(result.pairs) == len(result.review) == 10
    assert all((i is None) != (j is None) for i, j in result.review)


def test_cancellation_stops_large_alignment_inside_line_index(monkeypatch):
    monkeypatch.setattr(comparison, "ALIGNMENT_CELL_LIMIT", 2)
    left = [Feature("", f"left-{i}", b"", (), (f"Record {i:05d}",)) for i in range(30)]
    right = [Feature("", f"right-{i}", b"", (), (f"Record {i:05d}",)) for i in range(30)]
    checkpoints = iter([False] * 7 + [True])
    with pytest.raises(TaskCancelled):
        align_pages(left, right, cancelled=lambda: next(checkpoints))


def test_large_scan_without_anchors_leaves_both_sides_available_for_review(monkeypatch):
    monkeypatch.setattr(comparison, "ALIGNMENT_CELL_LIMIT", 2)
    with fitz.open() as a, fitz.open() as b:
        for i in range(3):
            a.new_page().draw_rect(fitz.Rect(20, 20, 80, 50 + i * 20), fill=(0, 0, 0))
            b.new_page().draw_circle(fitz.Point(120, 120), 15 + i * 20, fill=(0, 0, 0))
        result = compare_snapshots(a.tobytes(), b.tobytes())
    assert [(row.a, row.b) for row in result] == [
        (0, None), (1, None), (2, None), (None, 0), (None, 1), (None, 2),
    ]
    assert all(row.status == "Needs review" and not (row.text or row.a_regions or row.b_regions) for row in result)


def test_compare_dialog_keeps_unresolved_pages_after_manual_pairing(qt_application, monkeypatch):
    import time

    from PyQt6.QtTest import QTest

    from dialogs.comparison_dialog import ComparisonDialog

    a = pdf(["Original content", "Original content", "Exact last page"])
    b = pdf(["Different content", "Different content", "Exact last page"])
    monkeypatch.setattr(comparison, "ALIGNMENT_CELL_LIMIT", 2, raising=False)
    dialog = ComparisonDialog(("A", lambda: a, lambda: 1), [("B", lambda: b, lambda: 1)])

    def wait():
        deadline = time.monotonic() + 8
        while dialog._task is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        assert dialog._task is None

    try:
        dialog.start_comparison()
        wait()
        assert [row.status for row in dialog.results] == ["Needs review"] * 4 + ["Same"]
        assert "4 pages need review" in dialog.status.text()
        assert dialog.table.item(0, 2).text() == "Needs review"
        assert "Pair" in dialog.details.toPlainText()
        assert "not established" in dialog.empty_labels[1].text()
        dialog.next_difference(1)
        assert dialog.table.currentRow() == 1

        dialog.pair_pages()
        wait()
        assert [(row.a, row.b, row.status) for row in dialog.results] == [
            (0, 0, "Modified"), (1, None, "Needs review"), (None, 1, "Needs review"), (2, 2, "Same"),
        ]
        dialog.b_page.setValue(2)
        dialog.pair_pages()
        wait()
        assert [(row.a, row.b, row.status) for row in dialog.results] == [
            (None, 0, "Needs review"), (0, 1, "Modified"), (1, None, "Needs review"), (2, 2, "Same"),
        ]
        dialog.table.selectRow(1)
        dialog.unpair_selected()
        wait()
        assert [row.status for row in dialog.results] == ["Needs review", "Deleted", "Added", "Needs review", "Same"]
    finally:
        dialog.close()
        wait()
        dialog.close()
