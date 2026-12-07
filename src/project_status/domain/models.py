"""Types the rest of the program shares.

Vendor field names stop at the adapters. Timestamps are timezone-aware.
A plan stores the finished row and message; it does not store the approval token.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


NOTE_MAX_LENGTH = 500

STATUS_LOG_HEADERS: tuple[str, ...] = (
    "week_ending",
    "project_key",
    "project_name",
    "todo",
    "in_progress",
    "blocked",
    "done_in_period",
    "open_count",
    "blocker_summary",
    "note",
    "source_as_of",
)


def require_aware(value: datetime, field: str) -> datetime:
    """Reject a timestamp that has no timezone.

    Naive datetimes would make "this week" depend on the machine's local zone.
    """
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return value


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class WorkState(StrEnum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    DONE = "done"


class ConfirmOutcome(StrEnum):
    COMPLETED = "completed"
    PARTIAL = "partial"


class Project(FrozenModel):
    key: str = Field(min_length=1)
    name: str = Field(min_length=1)
    url: str | None = None


class WorkItem(FrozenModel):
    id: str = Field(min_length=1)
    key: str = Field(min_length=1)
    project_key: str = Field(min_length=1)
    title: str = Field(min_length=1)
    state: WorkState
    assignee: str | None = None
    updated_at: datetime
    due_on: date | None = None
    blocked_reason: str | None = None
    url: str | None = None

    @field_validator("updated_at")
    @classmethod
    def _updated_at_is_aware(cls, value: datetime) -> datetime:
        return require_aware(value, "updated_at")


class Period(FrozenModel):
    """Inclusive range of civil dates."""

    start: date
    end: date

    @model_validator(mode="after")
    def _end_on_or_after_start(self) -> "Period":
        if self.end < self.start:
            raise ValueError("end must be on or after start")
        return self

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end


class Counts(FrozenModel):
    """How many items sit in each state.

    `open_count` is todo + in progress + blocked. Omit it and it is filled in
    after the other numbers have been turned into integers. Pass a different
    number and construction fails, so the published total cannot drift.
    """

    todo: int = Field(ge=0)
    in_progress: int = Field(ge=0)
    blocked: int = Field(ge=0)
    done_in_period: int = Field(ge=0)
    open_count: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _fill_open_count(self) -> "Counts":
        expected = self.todo + self.in_progress + self.blocked
        if self.open_count is None:
            # Frozen to callers. This is the one place the total is written,
            # after the other fields have already been coerced to integers.
            object.__setattr__(self, "open_count", expected)
            return self
        if self.open_count != expected:
            raise ValueError("open_count must equal todo + in_progress + blocked")
        return self


class StatusSnapshot(FrozenModel):
    """The answer to "where are we?" for one project and one week."""

    project: Project
    period: Period
    as_of: datetime
    counts: Counts
    blockers: tuple[WorkItem, ...]
    completed: tuple[WorkItem, ...]
    due_or_overdue: tuple[WorkItem, ...]

    @field_validator("as_of")
    @classmethod
    def _as_of_is_aware(cls, value: datetime) -> datetime:
        return require_aware(value, "as_of")


class StatusLogRow(FrozenModel):
    """One finished spreadsheet row. Numbers are already decided."""

    week_ending: date
    project_key: str = Field(min_length=1)
    project_name: str = Field(min_length=1)
    todo: int = Field(ge=0)
    in_progress: int = Field(ge=0)
    blocked: int = Field(ge=0)
    done_in_period: int = Field(ge=0)
    open_count: int = Field(ge=0)
    blocker_summary: str
    note: str = Field(max_length=NOTE_MAX_LENGTH)
    source_as_of: datetime

    @field_validator("source_as_of")
    @classmethod
    def _source_as_of_is_aware(cls, value: datetime) -> datetime:
        return require_aware(value, "source_as_of")

    @field_validator("blocker_summary", "note")
    @classmethod
    def _single_line(cls, value: str, info: ValidationInfo) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError(f"{info.field_name} must be a single line")
        return value

    @model_validator(mode="after")
    def _open_count_matches_the_open_states(self) -> "StatusLogRow":
        expected = self.todo + self.in_progress + self.blocked
        if self.open_count != expected:
            raise ValueError("open_count must equal todo + in_progress + blocked")
        return self


def _sheet_text(value: str) -> str:
    """Keep a text cell from being read as a spreadsheet formula.

    A leading =, +, -, or @ is prefixed with a quote. Numbers and dates
    are not passed through here.
    """
    if value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def status_log_cells(row: StatusLogRow) -> tuple[str, ...]:
    """Cell values in `STATUS_LOG_HEADERS` order.

    This is the only place that turns a row into spreadsheet cells.
    """
    values = {
        "week_ending": row.week_ending.isoformat(),
        "project_key": _sheet_text(row.project_key),
        "project_name": _sheet_text(row.project_name),
        "todo": str(row.todo),
        "in_progress": str(row.in_progress),
        "blocked": str(row.blocked),
        "done_in_period": str(row.done_in_period),
        "open_count": str(row.open_count),
        "blocker_summary": _sheet_text(row.blocker_summary),
        "note": _sheet_text(row.note),
        "source_as_of": row.source_as_of.isoformat(),
    }
    return tuple(values[header] for header in STATUS_LOG_HEADERS)


class ChatMessage(FrozenModel):
    """Finished chat text and the channel it will be posted to."""

    channel_id: str = Field(min_length=1)
    text: str = Field(min_length=1)


class AppendStatusRow(FrozenModel):
    kind: Literal["append_status_row"] = "append_status_row"
    spreadsheet_id: str = Field(min_length=1)
    row: StatusLogRow


class PostChatMessage(FrozenModel):
    kind: Literal["post_chat_message"] = "post_chat_message"
    message: ChatMessage


PlannedAction = Annotated[
    AppendStatusRow | PostChatMessage,
    Field(discriminator="kind"),
]


class ActionPlan(FrozenModel):
    """Exactly what confirm will do. The token lives in the approval store, not here."""

    project_key: str = Field(min_length=1)
    snapshot: StatusSnapshot
    actions: tuple[PlannedAction, ...] = Field(min_length=1)
    created_at: datetime
    expires_at: datetime

    @field_validator("created_at", "expires_at")
    @classmethod
    def _deadlines_are_aware(cls, value: datetime, info: ValidationInfo) -> datetime:
        return require_aware(value, info.field_name or "timestamp")

    @model_validator(mode="after")
    def _plan_matches_its_snapshot(self) -> "ActionPlan":
        if self.project_key != self.snapshot.project.key:
            raise ValueError("project_key must match the snapshot")
        if self.expires_at <= self.created_at:
            raise ValueError("expires_at must be after created_at")
        return self


class Preview(FrozenModel):
    """What the preview tool returns. The token is the only way to run the plan."""

    approval_token: str = Field(min_length=1)
    expires_at: datetime
    plan: ActionPlan

    @field_validator("expires_at")
    @classmethod
    def _expires_at_is_aware(cls, value: datetime) -> datetime:
        return require_aware(value, "expires_at")


class ActionResult(FrozenModel):
    kind: str = Field(min_length=1)
    ok: bool
    detail: str


class ConfirmResult(FrozenModel):
    """What confirm returns. A repeat call returns this same object and does not write."""

    approval_token: str = Field(min_length=1)
    outcome: ConfirmOutcome
    results: tuple[ActionResult, ...]
