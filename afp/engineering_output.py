"""Verify and publish the three files of an AFP Engineering delivery."""
import json
import os
import re
import tempfile
from pathlib import Path

from .artifacts import MAX_ARTIFACT, MAX_NATIVE_AFP_BYTES, _discard_artifact, _path, pdf_digest
from .reports import Export
from .snapshot import is_network_source, no_reparse

ARTIFACTS = {
    "afp": ("Derived.afp", re.compile(r"[0-9a-f]{32}\.afp"), MAX_NATIVE_AFP_BYTES),
    "report": ("Engineering_Report.xlsx", re.compile(r"[0-9a-f]{32}\.xlsx"), MAX_ARTIFACT),
    "verification": ("Verification.json", re.compile(r"[0-9a-f]{32}\.json"), MAX_ARTIFACT),
}


def discard_engineering(snapshot, bundle):
    for key, (_, pattern, _) in ARTIFACTS.items():
        _discard_artifact(snapshot.directory, bundle.get(key), snapshot.sha256, pattern)


class EngineeringExport(Export):
    def __init__(self, pane, bundle, target, guard, plan_sha256, parent=None, *, peer=None):
        super().__init__(pane, bundle, target, guard, parent=parent)
        self.plan_sha256 = plan_sha256
        self.profile_request = None
        self.peer = peer

    def run(self):
        error = ""
        snapshot = self.pane.session.snapshot
        try:
            self.check()
            if is_network_source(self.target):
                raise ValueError("Select a local folder for the engineering output.")
            target = no_reparse(self.target)
            if target.exists():
                raise FileExistsError(target)
            with tempfile.TemporaryDirectory(prefix=".afp-engineering-", dir=target.parent) as folder:
                stage = Path(folder)
                stem = None
                for key, (name, pattern, limit) in ARTIFACTS.items():
                    ref = self.reference.get(key)
                    if (not isinstance(ref, dict) or ref.get("source_sha256") != snapshot.sha256
                            or not pattern.fullmatch(str(ref.get("path", "")))
                            or type(ref.get("bytes")) is not int or not 0 < ref["bytes"] <= limit):
                        raise ValueError("The engineering bundle contains an invalid file reference.")
                    path_stem = Path(ref["path"]).stem
                    if stem is not None and path_stem != stem:
                        raise ValueError("The engineering bundle files belong to different requests.")
                    stem = path_stem
                    source = _path(snapshot.directory, ref["path"])
                    with source.open("rb") as stream, (stage / name).open("xb") as output:
                        size, digest = pdf_digest(stream, self.check, limit, output)
                        output.flush()
                        os.fsync(output.fileno())
                    if (size, digest) != (ref["bytes"], ref.get("sha256")):
                        raise ValueError("The engineering bundle failed its integrity check.")
                if self.reference["verification"]["bytes"] > 65_536:
                    raise ValueError("The verification record is larger than expected.")
                evidence = json.loads((stage / "Verification.json").read_bytes())
                if (not isinstance(evidence, dict) or evidence.get("plan_sha256") != self.plan_sha256
                        or evidence.get("source_sha256") != snapshot.sha256
                        or evidence.get("peer_sha256") != (self.peer.sha256 if self.peer else None)
                        or evidence.get("sha256") != self.reference["afp"]["sha256"]
                        or evidence.get("bytes") != self.reference["afp"]["bytes"]):
                    raise ValueError("The verification record does not match the approved AFP plan.")
                # A same-size replacement with a preserved timestamp must not
                # be associated with a reviewed plan for the original bytes.
                inputs = (snapshot, self.peer) if self.peer else (snapshot,)

                def check_sources():
                    for item in inputs:
                        item.check_originals()

                check_sources()
                for item in inputs:
                    with item.original_path.open("rb") as stream:
                        size, digest = pdf_digest(stream, self.check, item.size)
                    if (size, digest) != (item.size, item.sha256):
                        raise ValueError("An original AFP changed. Reopen it before exporting.")
                self.guard.publish_directory(stage, target, check_cancelled=self.check,
                                             check_sources=check_sources, publish=self.publish)
        except FileExistsError:
            error = "The output folder already exists. Choose a new folder name."
        except InterruptedError:
            error = "AFP engineering export cancelled."
        except ValueError as failure:
            error = str(failure)
        except OSError:
            error = "Unable to save the AFP bundle. Check local storage and folder permissions."
        finally:
            discard_engineering(snapshot, self.reference)
            self.signals.done.emit(self, error)
