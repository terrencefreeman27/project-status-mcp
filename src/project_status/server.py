"""MCP server process.

Read tools answer where a project stands. Preview stores a plan.
Confirm runs that plan and no other. Resources only read. Prompts are text.
"""

import json
from datetime import date
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ResourceNotFoundError, ToolError
from mcp.types import ToolAnnotations
from pydantic import ConfigDict, Field, ValidationError, create_model
from pydantic_core import to_jsonable_python

from project_status import prompts
from project_status.domain.models import ConfirmResult, Preview, Project, StatusSnapshot
from project_status.errors import PlanNotFound, StatusError
from project_status.services import read as read_services
from project_status.services import update as update_services
from project_status.wiring import App, build_app

SERVER_NAME = "project-status"
_JSON = "application/json"

INSTRUCTIONS = (
    "Answers where a project stands, and prepares the weekly status update. "
    "list_projects and get_project_status only read. "
    "To log or post an update, call preview_status_update, show the returned plan "
    "to the person, and call confirm_action only after they approve that token. "
    "Never invent counts. Never post or log without confirm_action. "
    "If confirm says the preview is already being applied, call confirm_action again "
    "with the same token. Do not start a second preview. "
    "The status:// resources only read. A pending token listed there is not an approval."
)

_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)
_PREVIEW = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)
_CONFIRM = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)


def create_server(app: App | None = None) -> MCPServer:
    """Build the server and register its tools, resources, and prompts.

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
        except (StatusError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(title="Preview status update", annotations=_PREVIEW)
    def preview_status_update(
        project_key: Annotated[
            str,
            Field(description="Project key, such as PORTAL.", min_length=1),
        ],
        post_to_log: Annotated[
            bool,
            Field(description="Include the spreadsheet row in the plan."),
        ] = True,
        post_to_chat: Annotated[
            bool,
            Field(description="Include the chat message in the plan."),
        ] = True,
        week_of: Annotated[
            date | None,
            Field(
                description=(
                    "Any calendar date in the week you want. "
                    "Omit it for the current week."
                )
            ),
        ] = None,
        note: Annotated[
            str | None,
            Field(
                description=(
                    "Optional sentence shown after the counts. "
                    "It cannot change the numbers. "
                    "At most 500 characters after extra spaces and line breaks are flattened."
                )
            ),
        ] = None,
    ) -> Preview:
        """Prepare a weekly update and store it for approval.

        Does not write the spreadsheet or post to chat.
        Show the returned plan to the person. Pass approval_token to
        confirm_action only after they approve it.
        """
        try:
            return update_services.preview_status_update(
                resolved.tracker,
                resolved.status_log,
                resolved.chat,
                resolved.approvals,
                project_key=project_key,
                post_to_log=post_to_log,
                post_to_chat=post_to_chat,
                note=note,
                as_of=resolved.now(),
                zone=resolved.settings.timezone,
                ttl_seconds=resolved.settings.approval_ttl_seconds,
                week_of=week_of,
            )
        except (StatusError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(title="Confirm status update", annotations=_CONFIRM)
    def confirm_action(
        approval_token: Annotated[
            str,
            Field(
                description="Token returned by preview_status_update. This is the only input.",
                min_length=1,
            ),
        ],
    ) -> ConfirmResult:
        """Run the stored preview exactly, or return the result already stored.

        Does not read the tracker again. Does not accept a new note, channel,
        or counts. A second call with the same token does not write again.
        """
        try:
            return update_services.confirm_action(
                resolved.approvals,
                resolved.status_log,
                resolved.chat,
                approval_token,
                as_of=resolved.now(),
            )
        except StatusError as exc:
            raise ToolError(str(exc)) from exc

    _forbid_unknown_arguments(mcp, "confirm_action")
    _register_resources(mcp, resolved)
    _register_prompts(mcp)
    return mcp


def _register_resources(mcp: MCPServer, app: App) -> None:
    @mcp.resource("status://projects", name="projects", title="Projects", mime_type=_JSON)
    def projects_resource() -> str:
        """The projects this server can report on, sorted by key."""
        try:
            projects = read_services.list_projects(app.tracker)
        except (StatusError, ValueError) as exc:
            raise ResourceError(str(exc)) from exc
        return _to_json(sorted(projects, key=lambda project: project.key))

    @mcp.resource("status://approvals", name="approvals", title="Approvals", mime_type=_JSON)
    def approvals_resource() -> str:
        """Every stored preview and its phase, oldest first.

        A pending token is waiting for a person. Listing it does not approve it.
        """
        return _to_json(read_services.list_approvals(app.approvals))

    @mcp.resource(
        "status://audit/{token}", name="audit", title="Approval audit", mime_type=_JSON
    )
    def audit_resource(token: str) -> str:
        """The stored plan and result for one token. Reading it does not run the plan."""
        try:
            return _to_json(read_services.get_approval(app.approvals, token))
        except PlanNotFound as exc:
            raise ResourceNotFoundError(str(exc)) from exc
        except StatusError as exc:
            raise ResourceError(str(exc)) from exc


def _register_prompts(mcp: MCPServer) -> None:
    @mcp.prompt(name="weekly-status-brief", title="Weekly status brief")
    def weekly_status_brief(
        project_key: Annotated[str, Field(description="Project key, such as PORTAL.")],
        week_of: Annotated[
            str | None,
            Field(description="Any date in the week, as YYYY-MM-DD. Omit for this week."),
        ] = None,
    ) -> str:
        """Summarize the week, preview the update, and wait for a person to approve it."""
        return prompts.weekly_status_brief(project_key, week_of)

    @mcp.prompt(name="blocker-escalation", title="Blocker escalation")
    def blocker_escalation(
        project_key: Annotated[str, Field(description="Project key, such as PORTAL.")],
        week_of: Annotated[
            str | None,
            Field(description="Any date in the week, as YYYY-MM-DD. Omit for this week."),
        ] = None,
    ) -> str:
        """Draft an escalation about blocked and overdue work. Nothing is posted."""
        return prompts.blocker_escalation(project_key, week_of)


def _to_json(value: object) -> str:
    """The same value always gives the same text."""
    return json.dumps(
        to_jsonable_python(value), ensure_ascii=False, indent=2, sort_keys=True
    )


def _forbid_unknown_arguments(mcp: MCPServer, name: str) -> None:
    """Reject arguments the tool does not declare.

    The SDK's argument model ignores extra keys. Confirm must not quietly
    drop a note or a channel the model tried to change.
    """
    tool = mcp._tool_manager.get_tool(name)
    if tool is None:
        raise RuntimeError(f"Tool {name} was not registered.")
    model = tool.fn_metadata.arg_model
    strict = create_model(
        model.__name__,
        __base__=model,
        __config__=ConfigDict(extra="forbid", arbitrary_types_allowed=True),
    )
    tool.fn_metadata.arg_model = strict
    tool.parameters = strict.model_json_schema(by_alias=True)
    original = tool.run

    async def run(arguments, context, convert_result=False):
        try:
            return await original(arguments, context, convert_result=convert_result)
        except ToolError as exc:
            if isinstance(exc.__cause__, ValidationError):
                raise ToolError("confirm_action accepts only approval_token.") from None
            raise

    # Tool is a pydantic model. `run` is a method, not a field.
    object.__setattr__(tool, "run", run)


def main() -> None:
    """Serve the tools over stdin and stdout."""
    create_server().run(transport="stdio")
