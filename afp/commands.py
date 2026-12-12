"""AFP shortcut metadata shared by Preferences and the lazy workspace."""
from PyQt6.QtGui import QKeySequence

from core.commands import Command, shortcut_conflict

AFP_COMMANDS = (
    ("open", "Open AFP…", "Ctrl+O"),
    ("print", "Direct Print AFP…", "Ctrl+P"),
    ("close", "Close AFP", "Ctrl+W"),
    ("previous", "Previous page", "Ctrl+Left"),
    ("next", "Next page", "Ctrl+Right"),
    ("first", "First Page", "Home"),
    ("last", "Last Page", "End"),
    ("goto", "Go to Page…", "Ctrl+G"),
    ("find", "Find in AFP", "Ctrl+F"),
    ("fit_width", "Fit Page Width", "Ctrl+0"),
    ("fit", "Fit Whole Page", "Ctrl+9"),
    ("actual_size", "Actual Size", "Ctrl+8"),
    ("zoom_out", "Zoom Out", "Ctrl+-"),
    ("zoom_in", "Zoom In", "Ctrl+="),
    ("page_media", "Show Page Media / CALL TRAY", "Ctrl+Shift+M"),
    ("preview_findings", "Show Preview Findings", "Ctrl+Shift+I"),
    ("capture", "Copy Preview Region…", ""),
    ("check", "Check again", "F5"),
    ("cancel", "Cancel document task", ""),
    ("profiles", "AFP media profiles…", ""),
    ("resource_manager", "Resource Manager…", ""),
    ("organizer", "AFP Organizer…", ""),
    ("csv", "Export CSV…", ""),
    ("xlsx", "Export Excel…", ""),
    ("batch_report", "Batch AFP Report…", ""),
    ("batch_pdf", "Convert AFP to PDF…", ""),
    ("cancel_batch_report", "Cancel batch report", ""),
    ("cancel_batch_pdf", "Cancel batch conversion", ""),
    ("pages", "Page list", ""),
    ("inspector", "Inspector", ""),
    ("results", "Results", ""),
    ("tab_next", "Next AFP tab", "Ctrl+Tab"),
    ("tab_previous", "Previous AFP tab", "Ctrl+Shift+Tab"),
)


def shortcut_values(overrides, reserved):
    """Application-wide shortcuts take precedence over stored AFP shortcuts."""
    bindings = {}
    occupied = set(reserved)
    # An explicit assignment takes priority over a built-in AFP binding that
    # was previously suppressed by an application-wide shortcut.
    for key, _, default in sorted(AFP_COMMANDS, key=lambda spec: "afp." + spec[0] not in overrides):
        value = overrides.get("afp." + key, default)
        sequence = QKeySequence(value).toString(QKeySequence.SequenceFormat.PortableText)
        if sequence and any(shortcut_conflict(sequence, other) for other in occupied):
            sequence = ""
        bindings[key] = sequence
        if sequence:
            occupied.add(sequence)
    return bindings


def preferences_commands(overrides, reserved):
    bindings = shortcut_values(overrides, reserved)
    return [Command("afp." + key, label, bindings[key], "AFP Studio", lambda: None,
                    default_shortcut=default, scope="afp") for key, label, default in AFP_COMMANDS]
