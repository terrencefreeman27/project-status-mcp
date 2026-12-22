"""Which project keys are valid, and which are safe to repeat in an error or a log line."""

import re

# Jira project keys are uppercase. Anything else is not echoed.
_KEY = re.compile(r"^[A-Z][A-Z0-9_]{0,19}$")


# owner/repo, with nothing that could change the path of a request.
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}/(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}")


def is_github_repo(value: str) -> bool:
    return _REPO.fullmatch(value) is not None


def is_project_key(value: str) -> bool:
    return _KEY.fullmatch(value) is not None


def unknown_project_message(key: str) -> str:
    """Name a missing project without repeating a key that could be a payload."""
    if is_project_key(key):
        return f"No project {key}. Use list_projects to see the keys."
    return "No project with that key. Use list_projects to see the keys."
