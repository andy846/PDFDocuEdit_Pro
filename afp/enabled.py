"""Select the isolated AFP runtime for Windows source and frozen builds."""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from .snapshot import local_file


def worker_in(runtime, *, verify=False):
    """Resolve an AFP worker and its build record in a local runtime folder."""
    try:
        executable = local_file(runtime / "AFPWorker.exe")
        marker = local_file(runtime / "BUNDLE_INFO.json")
        if marker.stat().st_size > 65536:
            return None
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1:
        return None
    commit, digest = data.get("engine_commit"), data.get("worker_sha256")
    if (not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        return None
    if verify:
        with executable.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("The bundled AFP worker failed its integrity check.")
    return executable


def bundled_worker(*, verify=False):
    return worker_in(Path(sys.executable).parent / "afp-runtime", verify=verify)


def is_enabled():
    return (os.name == "nt" and os.environ.get("PDFDOCUEDIT_ENABLE_AFP", "1") == "1"
            and (not getattr(sys, "frozen", False) or bundled_worker() is not None))
