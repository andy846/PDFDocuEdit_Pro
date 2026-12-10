"""Shared errors for document tools and their headless callers."""


class ToolError(RuntimeError):
    """A document tool could not complete the requested operation."""
