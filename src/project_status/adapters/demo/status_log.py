"""In-memory status log. It stores the row it is given and does not recompute it."""

from project_status.adapters.demo.sample import DEMO_SPREADSHEET_ID
from project_status.domain.models import StatusLogRow
from project_status.errors import DestinationMismatch


class DemoStatusLog:
    """Rows appended during this process. The list is theirs alone."""

    def __init__(self, rows: tuple[StatusLogRow, ...] = ()) -> None:
        self._rows: list[StatusLogRow] = list(rows)

    def destination_id(self) -> str:
        return DEMO_SPREADSHEET_ID

    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        """Append `row` when the spreadsheet id matches. Check the id first."""
        if spreadsheet_id != DEMO_SPREADSHEET_ID:
            raise DestinationMismatch(
                f"This plan names spreadsheet {spreadsheet_id}, "
                f"but this demo log writes to {DEMO_SPREADSHEET_ID}."
            )
        self._rows.append(row)
        return f"appended row {len(self._rows)} on sheet {DEMO_SPREADSHEET_ID}"

    def rows(self) -> tuple[StatusLogRow, ...]:
        """Rows written so far, oldest first."""
        return tuple(self._rows)
