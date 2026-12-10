from pathlib import Path

import pymupdf as fitz
import pytest

from core import pdf_engine
from core.page_plan import PagePlanEntry
from core.pdf_engine import PdfEngine, PdfEngineError
from core.undo import UndoStack


@pytest.fixture
def document(tmp_path):
    source = tmp_path / "source.pdf"
    with fitz.open() as doc:
        for number in range(3):
            doc.new_page().insert_text((72, 72), f"Page {number}")
        doc.save(source)
    stack = UndoStack()
    engine = PdfEngine(on_commit=stack.push_bytes)
    engine.open(source)
    yield engine, stack, source
    engine.close()
    stack.clear()


def test_nested_action_commits_once_with_live_unsaved_state(document):
    engine, stack, _ = document
    engine.rotate_pages([0], 90)
    revision = engine.revision
    with engine.mutation_transaction("Combined"):
        engine.rotate_pages([1], 90)
        with engine.mutation_transaction("Inner"):
            engine.delete_pages([2])
    assert engine.page_count == 2
    assert engine.revision == revision + 1
    assert stack.undo_descriptions() == ["Combined"]
    path = stack.pop_undo()
    try:
        with fitz.open(path) as before:
            assert before.page_count == 3
            assert [page.rotation for page in before] == [90, 0, 0]
        assert stack.restored_modified
    finally:
        path.unlink()


@pytest.mark.parametrize("swallow", [False, True])
def test_failure_restores_content_context_and_history(document, swallow):
    engine, stack, source = document
    stack.push_redo(str(source), "Existing redo")
    engine.rotate_pages([0], 90)
    state = (engine.revision, engine.document_id, engine.original_path,
             engine.temp_path, engine.is_modified, engine._requires_full_save)
    with pytest.raises(PdfEngineError, match="restored"):
        with engine.mutation_transaction("Failed"):
            engine.delete_pages([2])
            try:
                with engine.mutation_transaction("Nested"):
                    engine.rotate_pages([1], 90)
                    raise ValueError("injected")
            except ValueError:
                if not swallow:
                    raise
    assert engine.page_count == 3
    assert [page.rotation for page in engine.document] == [90, 0, 0]
    assert state == (engine.revision, engine.document_id, engine.original_path,
                     engine.temp_path, engine.is_modified, engine._requires_full_save)
    assert stack.undo_count == 0
    assert stack.redo_descriptions() == ["Existing redo"]
    with engine.mutation_transaction("Retry"):
        engine.rotate_pages([1], 90)
    assert stack.undo_descriptions() == ["Retry"]
    assert not stack.can_redo


def test_caught_engine_failure_poisons_transaction(document):
    engine, stack, _ = document
    with pytest.raises(PdfEngineError, match="restored"):
        with engine.mutation_transaction("Failed"):
            engine.rotate_pages([0], 90)
            try:
                engine.delete_pages([0, 1, 2])
            except PdfEngineError:
                pass
    assert engine.document[0].rotation == 0
    assert not engine.is_modified
    assert not stack.can_undo


@pytest.mark.parametrize("structural,expected", [(False, 1), (True, 2)])
def test_page_plan_reuses_transaction_rollback_snapshot(document, monkeypatch, structural, expected):
    engine, stack, _ = document
    live = engine.document
    tobytes = fitz.Document.tobytes
    serializations = []

    def count(doc, *args, **kwargs):
        if doc is live:
            serializations.append(doc.page_count)
        return tobytes(doc, *args, **kwargs)

    monkeypatch.setattr(fitz.Document, "tobytes", count)
    entries = [PagePlanEntry(str(i), "current", i, final_rotation=90 if i == 0 else 0) for i in range(3)]
    if structural:
        entries.insert(1, PagePlanEntry("copy", "current", 0))
    with engine.mutation_transaction("Page plan"):
        engine.apply_page_plan(entries)
    assert len(serializations) == expected
    assert stack.undo_descriptions() == ["Page plan"]
    assert engine.revision == 1
    assert engine.document[0].rotation == 90
    if structural:
        assert engine.document[1].get_text() == engine.document[0].get_text() == "Page 0\n"
        assert engine.document[1].rotation == 0


@pytest.mark.parametrize("mode", ["direct", "transaction", "caught"])
def test_page_plan_partial_failure_preserves_page_state_and_history(document, monkeypatch, mode):
    engine, stack, _ = document
    engine.rotate_pages([0], 90)
    state = (engine.revision, engine.is_modified, engine.document_id, engine._requires_full_save)
    before = [(page.get_text(), page.rotation, page.cropbox) for page in engine.document]
    plan = [PagePlanEntry("first", "current", 1)]

    def fail(doc, _plan):
        doc.delete_page(0)
        doc[0].set_rotation(270)
        raise RuntimeError("failure after page tree change")

    monkeypatch.setattr(pdf_engine, "apply_plan_to_document", fail)
    with pytest.raises(PdfEngineError, match="restored"):
        if mode == "direct":
            engine.apply_page_plan(plan)
        else:
            with engine.mutation_transaction("Failed page plan"):
                if mode == "caught":
                    with pytest.raises(RuntimeError, match="failure after"):
                        engine.apply_page_plan(plan)
                else:
                    engine.apply_page_plan(plan)
    assert [(page.get_text(), page.rotation, page.cropbox) for page in engine.document] == before
    assert (engine.revision, engine.is_modified, engine.document_id, engine._requires_full_save) == state
    assert not stack.can_undo


def test_snapshot_storage_failure_rolls_back_and_keeps_redo(document, monkeypatch):
    engine, stack, source = document
    stack.push_redo(str(source), "Existing")
    write = Path.write_bytes
    def fail(path, data):
        if path.name.startswith(".undo-"):
            raise OSError("disk full")
        return write(path, data)
    monkeypatch.setattr(Path, "write_bytes", fail)
    with pytest.raises(PdfEngineError, match="restored"):
        with engine.mutation_transaction("Rotate"):
            engine.rotate_pages([0], 90)
    assert engine.document[0].rotation == 0
    assert not engine.is_modified
    assert engine.revision == 0
    assert not stack.can_undo
    assert stack.redo_descriptions() == ["Existing"]


def test_noop_keeps_history_and_revision(document):
    engine, stack, source = document
    stack.push_redo(str(source), "Existing")
    with engine.mutation_transaction("No change"):
        engine.rotate_pages([0], 360)
        engine.delete_pages([])
        engine.reorder_pages([0, 1, 2])
    assert not stack.can_undo
    assert stack.can_redo
    assert not engine.is_modified
    assert engine.revision == 0


@pytest.mark.parametrize("operation", ["save", "open", "close"])
def test_document_lifecycle_is_excluded(document, operation):
    engine, stack, source = document
    with pytest.raises(PdfEngineError, match="restored"):
        with engine.mutation_transaction("Invalid"):
            engine.rotate_pages([0], 90)
            if operation == "open":
                engine.open(source)
            else:
                getattr(engine, operation)()
    assert engine.document[0].rotation == 0
    assert not stack.can_undo
    with fitz.open(source) as disk:
        assert disk[0].rotation == 0


def test_repeat_insert_partial_failure_rolls_back(document, monkeypatch):
    engine, stack, source = document
    insert = fitz.Document.insert_pdf
    calls = 0
    def fail(doc, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("insert failed")
        return insert(doc, *args, **kwargs)
    monkeypatch.setattr(fitz.Document, "insert_pdf", fail)
    with pytest.raises(PdfEngineError, match="restored"):
        with engine.mutation_transaction("Repeat"):
            engine.repeat_insert_pages(str(source), [0], 1)
    assert engine.page_count == 3
    assert not stack.can_undo
    assert not engine.is_modified


@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("encrypted", [False, True])
def test_rollback_remains_saveable_and_editable(tmp_path, full, encrypted):
    source = tmp_path / "encrypted.pdf"
    with fitz.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Preserved content")
        options = dict(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="test-user", owner_pw="test-owner") if encrypted else {}
        pdf.save(source, **options)
    stack = UndoStack()
    engine = PdfEngine(on_commit=stack.push_bytes)
    engine.open(source, password="test-user" if encrypted else None)
    engine._requires_full_save = full
    identity = engine.document_id
    try:
        with pytest.raises(PdfEngineError, match="restored"):
            with engine.mutation_transaction("Injected failure"):
                engine.rotate_pages([0], 90)
                raise RuntimeError("failure")
        assert engine.is_loaded() and engine.document_id == identity
        assert engine.revision == 0 and not engine.is_modified
        assert engine._requires_full_save is full
        assert not engine._can_save_working_incrementally()
        for target in (engine.save(), engine.save_as(tmp_path / "saved-copy.pdf")):
            with fitz.open(target) as pdf:
                assert bool(pdf.needs_pass) is encrypted
                if encrypted:
                    assert pdf.authenticate("test-user")
                assert pdf.page_count == 1 and pdf[0].rotation == 0
                assert "Preserved content" in pdf[0].get_text()
        with engine.mutation_transaction("Edit after restore"):
            engine.rotate_pages([0], 90)
        assert engine.revision == 1 and stack.undo_count == 1
        engine.save()
    finally:
        engine.close()
        stack.clear()


def test_rollback_close_failure_keeps_restored_document(document, monkeypatch):
    engine, _, _ = document
    damaged = engine.document
    close = fitz.Document.close
    def fail(doc):
        if doc is damaged:
            raise OSError("injected close failure")
        return close(doc)
    monkeypatch.setattr(fitz.Document, "close", fail)
    try:
        with pytest.raises(PdfEngineError, match="restored"):
            with engine.mutation_transaction("Failed"):
                engine.rotate_pages([0], 90)
                raise RuntimeError("failure")
        assert engine.document is not damaged and engine.document[0].rotation == 0
        engine.save()
    finally:
        close(damaged)


@pytest.mark.parametrize("fail_at", [1, 2, 3])
@pytest.mark.parametrize("scaling", [False, True])
def test_direct_repeat_failure_is_atomic_and_saveable(document, monkeypatch, fail_at, scaling):
    engine, stack, source = document
    import core.pdf_engine as module
    target = module if scaling else fitz.Document
    name = "copy_page_scale" if scaling else "insert_pdf"
    original = getattr(target, name)
    calls = 0
    def fail(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise RuntimeError("injected repeat failure")
        return original(*args, **kwargs)
    monkeypatch.setattr(target, name, fail)
    before = [p.get_text() for p in engine.document]
    with pytest.raises(PdfEngineError, match="restored"):
        engine.repeat_insert_pages(str(source), [0], 1)
    assert [p.get_text() for p in engine.document] == before
    assert engine.page_count == 3 and engine.revision == 0 and not engine.is_modified
    assert stack.undo_count == 0
    engine.save()
    engine.save_as(source.with_name("after-failure.pdf"))


@pytest.mark.parametrize("nested", [False, True])
def test_repeat_success_commits_once_with_duplicate_pages(document, nested):
    from contextlib import nullcontext
    engine, stack, source = document
    with engine.mutation_transaction("Outer") if nested else nullcontext():
        engine.repeat_insert_pages(str(source), [1, 1], 2)
    assert [p.get_text().strip() for p in engine.document] == ["Page 0", "Page 1", "Page 1", "Page 1", "Page 2"]
    assert engine.revision == 1 and stack.undo_count == 1 and engine.is_modified


def test_failed_restore_is_explicit_and_never_keeps_damaged_document(document, monkeypatch):
    engine, _, source = document
    original = fitz.open
    def fail(*args, **kwargs):
        if kwargs.get("stream") is not None:
            raise OSError("injected restore failure")
        return original(*args, **kwargs)
    monkeypatch.setattr(fitz, "open", fail)
    with pytest.raises(PdfEngineError):
        with engine.mutation_transaction("Failed restore"):
            engine.delete_pages([2])
            raise RuntimeError("injected mutation failure")
    assert not engine.is_loaded()
    with pytest.raises(PdfEngineError, match="No PDF"):
        engine.save()
    with original(source) as pdf:
        assert pdf.page_count == 3
