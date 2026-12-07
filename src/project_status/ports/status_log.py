"""Where the weekly row is appended."""

from typing import Protocol

from project_status.domain.models import StatusLogRow


class StatusLog(Protocol):
    """A spreadsheet of status rows.

    `append` writes the row it is given. It does not recompute counts.
    """

    def destination_id(self) -> str:
        """Spreadsheet id this process writes to. Stable for the life of the process."""
        ...

    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        """Append `row` when `spreadsheet_id` matches `destination_id`.

        Raise `DestinationMismatch` before any write when the spreadsheet,
        tab, or header does not match. Raise `UpstreamError` when a request
        fails. Return a short receipt a person can read, with no secrets.
        """
        ...
