"""MCP server process.

Two read tools are registered. Preview and confirm come in a later step.
"""

from datetime import date
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from project_status.domain.models import Project, StatusSnapshot
from project_status.errors import StatusError
from project_status.services import read as read_services
from project_status.wiring import App, build_app

SERVER_NAME = "project-status"

INSTRUCTIONS = (
    "Answers where a project stands. "
    "list_projects and get_project_status only read. "
    "Counts come from the tracker. Do not invent counts. "
    "Logging and posting an update are not available on this server yet."
)

_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)


def create_server(app: App | None = None) -> MCPServer:
    """Build the server and register the two read tools.

    Pass `app` in tests so the clock stays fixed. With no argument, the
    demo app is built from the environment.
    """
    resolved = build_app() if app is None else app
    mcp = MCPServer(
        name=SERVER_NAME,
        title="Project status",
        instructions=INSTRUCTIONS,
    )

    @mcp.tool(title="List projects", annotations=_READ_ONLY)
    def list_projects() -> list[Project]:
        """List the projects this server can report on.

        Each project has a key, a name, and sometimes a url.
        Pass a key to get_project_status.
        """
        return read_services.list_projects(resolved.tracker)

    @mcp.tool(title="Get project status", annotations=_READ_ONLY)
    def get_project_status(
        project_key: Annotated[
            str,
            Field(description="Project key, such as PORTAL.", min_length=1),
        ],
        week_of: Annotated[
            date | None,
            Field(
                description=(
                    "Any calendar date in the week you want. "
                    "Omit it for the current week. "
                    "The server uses the Monday-to-Sunday week that contains this date."
                )
            ),
        ] = None,
    ) -> StatusSnapshot:
        """Say where one project stands for one Monday-to-Sunday week.

        Counts, blockers, finished work, and items that are due or overdue
        come from the tracker. A blank title is counted with the other to-do
        items. A blocker with no reason is still listed, under its title.
        """
        try:
            return read_services.get_project_status(
                resolved.tracker,
                project_key,
                as_of=resolved.now(),
                zone=resolved.settings.timezone,
                week_of=week_of,
            )
        except StatusError as exc:
            raise ToolError(str(exc)) from exc

    return mcp


def main() -> None:
    """Serve the read tools over stdin and stdout."""
    create_server().run(transport="stdio")
