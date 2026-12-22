"""Failures we can explain without a stack trace.

`code` is a stable word. `message` is safe to show: no secrets, no approval
tokens, no upstream response bodies.
"""


class StatusError(Exception):
    """A problem the tool can hand back to the model."""

    code = "status_error"

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(f"{self.code}: {message}")


class ProjectNotFound(StatusError):
    """The project key is not one this server reports on."""

    code = "project_not_found"


class NoDestination(StatusError):
    """A preview was asked to log nowhere and post nowhere."""

    code = "no_destination"


class PlanNotFound(StatusError):
    """No plan is stored for this token."""

    code = "plan_not_found"


class PlanExpired(StatusError):
    """The preview's deadline passed before confirm."""

    code = "plan_expired"


class PlanInProgress(StatusError):
    """Confirm is already running for this token."""

    code = "plan_in_progress"


class PlanClosed(StatusError):
    """The plan is finished, or the operation does not match its state."""

    code = "plan_closed"


class DestinationMismatch(StatusError):
    """The plan names a spreadsheet or channel this process is not bound to."""

    code = "destination_mismatch"


class UpstreamError(StatusError):
    """The tracker, Sheets, or Slack failed.

    The message is only the service name and the HTTP status code.
    It never includes a response body or a token.
    """

    code = "upstream_error"

    def __init__(
        self,
        service: str,
        status_code: int,
        *,
        hint: str | None = None,
        before_write: bool = False,
    ) -> None:
        self.before_write = before_write
        message = f"{service} could not be reached (HTTP {status_code})."
        if hint:
            message = f"{message} {hint}"
        super().__init__(message)


class ConfigError(StatusError):
    """The environment is missing a required value or a value is invalid."""

    code = "config_error"
