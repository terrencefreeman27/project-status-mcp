"""The words of the MCP prompts. These functions do not read a project or write anything."""


def weekly_status_brief(project_key: str, week_of: str | None = None) -> str:
    key, arguments = _target(project_key, week_of)
    return f"""Prepare the weekly status brief for project {key}.

1. Call get_project_status with {arguments}.
2. Summarize the counts, the blockers, and the items that are due or overdue. \
Use only numbers and names from that result. Do not invent or estimate any. \
If something is missing, say so.
3. Call preview_status_update with {arguments}. This stores a plan and writes nothing.
4. Show me the exact plan: the spreadsheet row, the chat text, and where each will go.
5. Stop and wait. Call confirm_action with the approval token only after I explicitly \
approve this plan. If I ask for a change, make a new preview and wait for approval again."""


def blocker_escalation(project_key: str, week_of: str | None = None) -> str:
    key, arguments = _target(project_key, week_of)
    return f"""Draft a blocker escalation for project {key}.

1. Call get_project_status with {arguments}.
2. List every item in blockers with its key, title, owner, and blocked reason. \
Write "no owner" or "no reason given" when the field is empty. Do not guess.
3. From due_or_overdue, list the items whose due date is before the as_of date, \
with their owners and due dates.
4. Draft a short escalation message that says what is stuck, who owns it, and what \
decision or help is needed. Use only facts from that result. \
If nothing is blocked or overdue, say that instead of drafting a message.
5. Show me the draft for human review and stop. Do not post it, and do not call \
preview_status_update or confirm_action."""


def _target(project_key: str, week_of: str | None) -> tuple[str, str]:
    """The key and the tool arguments, each on one line. A blank week is this week."""
    key = " ".join(project_key.split())
    week = " ".join((week_of or "").split())
    arguments = f'project_key="{key}"'
    if week:
        arguments += f' and week_of="{week}"'
    return key, arguments
