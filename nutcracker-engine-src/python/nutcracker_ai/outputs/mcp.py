"""Explicit, session-scoped tool-output capture and retrieval over MCP stdio."""
from __future__ import annotations

from .runtime import NutcrackerRuntime
from .store import env_int


def serve(runtime: NutcrackerRuntime) -> None:
    from mcp.server.fastmcp import FastMCP

    runtime.prune()
    server = FastMCP("nutcracker")
    max_chars = max(1, env_int("NUTCRACKER_RESTORE_MAX_CHARS", 20_000))

    @server.tool()
    def store_context(text: str, tool: str = "manual") -> dict:
        """Save existing tool output and return a reference and optional gist."""
        result = runtime.capture(tool, text)
        return {"ref": result.ref, "replacement": result.replacement}

    @server.tool()
    def restore_context(ref: str, start_line: int = 1, end_line: int | None = None) -> str:
        """Restore a bounded range of lines from a captured output."""
        lines = runtime.restore(ref).splitlines()
        start = max(1, start_line)
        end = len(lines) if end_line is None else min(len(lines), end_line)
        result = "\n".join(f"{number}: {lines[number - 1]}" for number in range(start, end + 1))
        return result[:max_chars]

    @server.tool()
    def grep_context(ref: str, pattern: str, max_matches: int = 40) -> str:
        """Find matching lines in a captured output."""
        return "\n".join(
            f"{number}: {line}" for number, line in runtime.grep(ref, pattern, limit=min(200, max_matches))
        )[:max_chars]

    @server.tool()
    def search_context(query: str, limit: int = 5) -> list[dict[str, str]]:
        """Search outputs captured in this configured session."""
        return [{"ref": ref, "snippet": snippet[:200]}
                for ref, snippet in runtime.search(query, limit=max(1, min(limit, 40)))]

    server.run(transport="stdio")
