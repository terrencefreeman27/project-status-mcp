"""MCP server process.

No tools are registered yet. Read tools and the preview/confirm pair are
added in later steps. See docs/ARCHITECTURE.md.
"""

from mcp.server import MCPServer

SERVER_NAME = "project-status"


def create_server() -> MCPServer:
    """Build the server object. It has no tools yet."""
    return MCPServer(name=SERVER_NAME, title="Project status")


def main() -> None:
    """Entry point. Serving starts only after the tools exist."""
    raise SystemExit(
        "Project status is not serving tools yet. "
        "The package currently provides the domain model, the adapter interfaces, "
        "and configuration loading. See docs/ARCHITECTURE.md for the build plan."
    )
