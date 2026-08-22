"""Error type that surfaces its message to the calling model.

fastmcp forwards ToolError messages to the client verbatim, while other
exceptions may be masked — so tools convert WorkspaceError/OSError into ToolError.
"""

try:  # fastmcp >= 2
    from fastmcp.exceptions import ToolError
except ImportError:  # pragma: no cover - very old fastmcp
    class ToolError(Exception):  # type: ignore[no-redef]
        """Fallback when fastmcp does not expose ToolError."""


__all__ = ["ToolError"]
