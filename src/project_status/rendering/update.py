"""The only place that turns a snapshot into words.

The template, the note-flattening rule, and the column order are specified
in docs/ARCHITECTURE.md. This function is the owner of that text once it
is implemented. It is a stub in this step.
"""

from project_status.domain.models import FrozenModel, StatusLogRow, StatusSnapshot


class RenderedUpdate(FrozenModel):
    """The row and the chat text for one snapshot. Built together so they cannot diverge."""

    row: StatusLogRow
    chat_text: str


def render_status_update(snapshot: StatusSnapshot, *, note: str | None) -> RenderedUpdate:
    """Build the spreadsheet row and the chat text for `snapshot`.

    Numbers come from the snapshot. `note` is optional prose and is not a
    source of counts.
    """
    raise NotImplementedError("render_status_update is implemented in the rendering step.")
