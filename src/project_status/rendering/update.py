"""The only place that turns a snapshot into words.

Numbers are copied from the snapshot. This function does not count, and it
does not read the clock, the environment, or the network.
"""

from project_status.domain.models import (
    NOTE_MAX_LENGTH,
    FrozenModel,
    StatusLogRow,
    StatusSnapshot,
    WorkItem,
)


class RenderedUpdate(FrozenModel):
    """The row and the chat text for one snapshot. Built together so they cannot diverge."""

    row: StatusLogRow
    chat_text: str


def render_status_update(snapshot: StatusSnapshot, *, note: str | None) -> RenderedUpdate:
    """Build the spreadsheet row and the chat text for `snapshot`.

    `note` is optional prose. It is not a source of counts. A note longer
    than 500 characters, after whitespace is flattened, raises `ValueError`.
    """
    flat_note = _one_line(note)
    if len(flat_note) > NOTE_MAX_LENGTH:
        raise ValueError(
            f"The note is {len(flat_note)} characters after flattening. "
            f"The maximum is {NOTE_MAX_LENGTH}."
        )
    summary = _blocker_summary(snapshot)
    name = _one_line(snapshot.project.name) or "(no name)"
    key = _one_line(snapshot.project.key) or "(no key)"
    row = _row(snapshot, summary, flat_note, name, key)
    return RenderedUpdate(row=row, chat_text=_chat_text(snapshot, summary, flat_note, name, key))


def _one_line(text: str | None) -> str:
    """Collapse whitespace into single spaces, and turn a blank value into ""."""
    if text is None:
        return ""
    return " ".join(text.split())


def _blocker_summary(snapshot: StatusSnapshot) -> str:
    """One line naming each blocker, in key order. `none` when there are none."""
    ordered = sorted(snapshot.blockers, key=lambda item: item.key)
    if not ordered:
        return "none"
    return "; ".join(_blocker_label(item) for item in ordered)


def _blocker_label(item: WorkItem) -> str:
    reason = _one_line(item.blocked_reason)
    if not reason:
        reason = _one_line(item.title)
    return f"{item.key}: {reason}"


def _row(
    snapshot: StatusSnapshot, summary: str, note: str, name: str, key: str
) -> StatusLogRow:
    counts = snapshot.counts
    return StatusLogRow(
        week_ending=snapshot.period.end,
        project_key=key,
        project_name=name,
        todo=counts.todo,
        in_progress=counts.in_progress,
        blocked=counts.blocked,
        done_in_period=counts.done_in_period,
        open_count=counts.open_count,
        blocker_summary=summary,
        note=note,
        source_as_of=snapshot.as_of,
    )


def _chat_text(
    snapshot: StatusSnapshot, summary: str, note: str, name: str, key: str
) -> str:
    counts = snapshot.counts
    shown_note = note if note else "—"
    counts_line = (
        f"To do: {counts.todo} | In progress: {counts.in_progress} | "
        f"Blocked: {counts.blocked} | Done this week: {counts.done_in_period} | "
        f"Open: {counts.open_count}"
    )
    return "\n".join(
        (
            f"Status for {name} ({key})",
            f"Week ending {snapshot.period.end.isoformat()}",
            counts_line,
            f"Blockers: {summary}",
            f"Note: {shown_note}",
        )
    )
