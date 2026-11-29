"""Drive a batch of individually verified AFP print packages."""
from dataclasses import dataclass
from pathlib import Path

from .artifacts import MAX_PDF_BYTES
from .batch_job import BatchJob, _Background, _BatchFile
from .batch_pdf import load_profile, publish_package, publish_standalone_pdf, resolve_plan
from .snapshot import no_reparse

BLOCKED_CODES = {"production_layout", "production_render_issue", "production_size_limit",
                 "unknown_geometry", "page_too_large", "incomplete_preview", "invalid_render_data",
                 "invalid_render_diagnostics", "invalid_svg", "image_decode_failed"}


@dataclass
class _PdfFile(_BatchFile):
    package: Path | None = None
    plan: dict | None = None


class BatchPdf(BatchJob):
    file_type = _PdfFile

    @property
    def parallelism(self):
        return 2 if self.profile_path is None else 1

    def start(self, folder, target, options, profile_path=None):
        if self.busy:
            raise ValueError("An AFP PDF batch is already running.")
        self.profile_path = Path(profile_path) if profile_path is not None else None
        self._start(folder, target, options)

    def _check_target(self):
        target = self.target
        if (not target.is_absolute() or str(target).startswith(("\\\\", "//")) or not no_reparse(target).is_dir()):
            raise ValueError("Choose an existing local output folder for the AFP conversion.")
        self.profile = load_profile(self.profile_path) if self.profile_path is not None else None

    def _can_start(self, path):
        # Preserve source order when file names would share an output destination.
        return all(file.path.stem.casefold() != path.stem.casefold() for file in self._active.values())

    def _before_file(self, file):
        name = file.path.stem
        if not name or name.endswith((".", " ")):
            raise ValueError("The AFP name cannot be safely used for output.")
        file.package = no_reparse(self.target / (name if self.profile is not None else name + ".pdf"))
        if file.package.exists():
            self._record(file, {"status": "Skipped", "note": "An output folder or file already has this name."})
            return False
        return True

    def _worker_progress(self, file, _fraction, message):
        self._show_file_progress(file, message)

    def _receive(self, file, operation, data):
        if self._stopping():
            self._close_file(file)
            return
        if operation == "error":
            note = data.get("message", "AFP conversion failed.")
            self._record(file, {"status": "Blocked" if data.get("code") in BLOCKED_CODES else "Failed", "note": note})
            return
        try:
            if operation == "open":
                if self.profile is None:
                    file.session.request("batch_pdf_render", {"max_bytes": MAX_PDF_BYTES, "pdf_only": True})
                else:
                    file.session.request("batch_pdf_plan", {})
                return
            snapshot = file.session.snapshot
            if snapshot.original_signatures != ((file.path, file.signature), *self.form_signatures):
                raise ValueError("Source or FormDef changed during snapshot preparation.")
            if operation == "batch_pdf_plan":
                file.phase = "verify_plan"
                self.supervisor.pool.start(_Background(
                    lambda: resolve_plan(snapshot, data["artifact"], self.profile, self._check),
                    lambda plan, error: self._planned(file, plan, error), self,
                ))
            elif operation == "batch_pdf_render":
                file.phase = "publish"
                self._publish(file, snapshot, data)
        except (KeyError, TypeError, ValueError, OSError) as error:
            file.phase = "scan"
            self._file_error(file, str(error))

    def _publish(self, file, snapshot, data):
        outputs = self.supervisor.outputs
        if self.profile is None:
            expected_count = file.session.handle["page_count"]
            self._show_file_progress(file, f"Checking PDF · {file.path.name}")

            def commit(action):
                with self._commit_lock:
                    self._check()
                    action()

            def publish():
                return publish_standalone_pdf(file.package, snapshot, data, expected_count, outputs, self._check, commit)
        else:
            self._show_file_progress(file, f"Checking PDF and JDF · {file.path.name}")

            def commit(stage, target):
                with self._commit_lock:
                    outputs.publish_directory(stage, target, check_cancelled=self._check, check_sources=snapshot.check_originals)

            def publish():
                return publish_package(file.package, snapshot, file.plan, self.profile, data, self._check, commit)

        self.supervisor.pool.start(_Background(publish, lambda report, error: self._published(file, report, error), self))

    def _planned(self, file, plan, error):
        file.phase = "scan"
        if self._stopping():
            self._close_file(file)
        elif error:
            self._record(file, {"status": "Blocked", "note": error})
        elif file.session is None or file.session.state != "ready":
            self._file_error(file, "The AFP worker stopped before rendering.")
        else:
            file.plan = plan
            try:
                file.session.request("batch_pdf_render", {"max_bytes": self.profile.max_bytes})
            except (ValueError, OSError) as error:
                self._file_error(file, str(error))

    def _published(self, file, report, error):
        file.phase = "scan"
        if report:
            row = {"status": "PDF exported", "pages": report["pdf_pages"], "note": str(file.package)}
            if mapping_pages := report.get("text_mapping_pages"):
                row["note"] += (f" · Embedded AFP glyphs rendered. Unicode mapping unavailable on {mapping_pages:,} "
                                f"{'page' if mapping_pages == 1 else 'pages'}.")
            if self.profile is not None:
                row.update(status="Profile qualified" if report["device_validation"] == "operator_qualified" else "Proof pending",
                           sheets=report["sheets"], stock_sheets=report["stock_sheets"])
            self._record(file, row)
        elif self._stopping():
            self._close_file(file)
        elif file.package.exists():
            self._record(file, {"status": "Skipped", "note": "The output appeared during conversion and was preserved."})
        else:
            self._file_error(file, error)

    def _save(self):
        exported = sum(row["status"] in {"PDF exported", "Profile qualified", "Proof pending"} for row in self.rows)
        deliverable = "PDF file(s)" if self.profile is None else "PDF and JDF package(s)"
        self._finish(True, f"{exported:,} of {len(self.rows):,} {deliverable} exported.")
