"""Development-only entry until the independent frozen runtime is validated."""
import os
import sys


def is_enabled():
    return os.name == "nt" and not getattr(sys, "frozen", False) and os.environ.get("PDFDOCUEDIT_ENABLE_AFP", "1") == "1"
