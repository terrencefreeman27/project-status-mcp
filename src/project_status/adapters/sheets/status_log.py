"""Google Sheets status log.

Writes go to the Sheets v4 REST API. The token comes from a service-account
JSON file through google-auth. Tests pass an httpx client and a token so
nothing calls Google.

Append uses valueInputOption=RAW and insertDataOption=INSERT_ROWS, so the
sheet does not parse text as formulas. Cell text is still quote-prefixed.
"""

import json
from pathlib import Path
from urllib.parse import quote

import httpx

from project_status.config import Settings
from project_status.domain.models import STATUS_LOG_HEADERS, StatusLogRow, status_log_cells
from project_status.errors import ConfigError, DestinationMismatch, UpstreamError

_TIMEOUT_SECONDS = 20.0
_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
_SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"

_HTTP_HINTS = {
    403: "Share the sheet with the service account in GOOGLE_SERVICE_ACCOUNT_FILE.",
    404: "Check SHEETS_SPREADSHEET_ID.",
}


class SheetsStatusLog:
    """Status-log port backed by one spreadsheet tab."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        access_token: str | None = None,
    ) -> None:
        spreadsheet_id = settings.sheets_spreadsheet_id
        credentials_path = settings.google_service_account_file
        if not spreadsheet_id or not credentials_path:
            raise ConfigError(
                "Live mode cannot start. "
                "SHEETS_SPREADSHEET_ID and GOOGLE_SERVICE_ACCOUNT_FILE are missing."
            )
        self._spreadsheet_id = spreadsheet_id
        self._credentials_path = credentials_path
        self._tab = settings.sheets_tab_name
        self._access_token = access_token
        self._timeout = httpx.Timeout(_TIMEOUT_SECONDS)
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=self._timeout)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def destination_id(self) -> str:
        return self._spreadsheet_id

    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        """Append one finished row. Check the tab header before writing."""
        if spreadsheet_id != self._spreadsheet_id:
            raise DestinationMismatch(
                f"This plan names spreadsheet {spreadsheet_id}, "
                f"but this server writes to {self._spreadsheet_id}."
            )
        header = self._read_header()
        expected = list(STATUS_LOG_HEADERS)
        if header is None:
            raise DestinationMismatch(
                f"The tab {self._tab!r} is missing. Expected header {expected}."
            )
        if header == []:
            self._append_values([expected])
        elif header != expected:
            raise DestinationMismatch(
                f"The tab {self._tab!r} header does not match. Expected header {expected}."
            )
        payload = self._append_values([list(status_log_cells(row))])
        updated = payload.get("updates") if isinstance(payload, dict) else None
        updated_range = ""
        if isinstance(updated, dict) and isinstance(updated.get("updatedRange"), str):
            updated_range = updated["updatedRange"]
        where = updated_range or self._tab
        return f"appended {where} on sheet {spreadsheet_id} tab {self._tab}"

    def _read_header(self) -> list[str] | None:
        response = self._send("GET", self._range("1:1"), before_write=True)
        if response.status_code == 400:
            return None
        self._raise_for_status(response, before_write=True)
        try:
            payload = response.json()
        except ValueError:
            raise UpstreamError("Sheets", response.status_code, before_write=True) from None
        if not isinstance(payload, dict):
            raise UpstreamError("Sheets", response.status_code, before_write=True)
        values = payload.get("values")
        if not isinstance(values, list) or not values or not isinstance(values[0], list):
            return []
        cells = [cell if isinstance(cell, str) else str(cell) for cell in values[0]]
        if not any(cell.strip() for cell in cells):
            return []
        return cells

    def _append_values(self, rows: list[list[str]]) -> dict:
        response = self._send(
            "POST",
            f"{self._range('A1')}:append",
            params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
            json_body={"values": rows},
            before_write=False,
        )
        self._raise_for_status(response, before_write=False)
        try:
            payload = response.json()
        except ValueError:
            raise UpstreamError("Sheets", response.status_code) from None
        if not isinstance(payload, dict):
            raise UpstreamError("Sheets", response.status_code)
        return payload

    def _range(self, cells: str) -> str:
        escaped = self._tab.replace("'", "''")
        return quote(f"'{escaped}'!{cells}", safe="")

    def _send(
        self,
        method: str,
        value_range: str,
        *,
        params: dict | None = None,
        json_body: dict | None = None,
        before_write: bool = False,
    ) -> httpx.Response:
        url = f"{_SHEETS}/{quote(self._spreadsheet_id, safe='')}/values/{value_range}"
        try:
            return self._client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self._bearer()}",
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise UpstreamError("Sheets", 408, before_write=before_write) from None
        except httpx.HTTPError:
            raise UpstreamError("Sheets", 503, before_write=before_write) from None

    def _bearer(self) -> str:
        if self._access_token:
            return self._access_token
        info = _read_service_account(self._credentials_path)
        from google.oauth2 import service_account

        try:
            credentials = service_account.Credentials.from_service_account_info(
                info,
                scopes=[_SCOPE],
            )
            # google-auth signs the token request. The same httpx client
            # sends it, so tests can stand in for Google and we do not
            # pull in the requests library.
            credentials.refresh(_TokenRequest(self._client, self._timeout))
        except UpstreamError:
            raise
        except Exception:
            raise ConfigError(
                "Live mode cannot start. "
                "GOOGLE_SERVICE_ACCOUNT_FILE could not be used to sign in."
            ) from None
        token = credentials.token
        if not isinstance(token, str) or not token:
            raise UpstreamError(
                "Sheets", 401, hint="Check GOOGLE_SERVICE_ACCOUNT_FILE.", before_write=True
            )
        self._access_token = token
        return token

    def _raise_for_status(self, response: httpx.Response, *, before_write: bool) -> None:
        code = response.status_code
        if code < 400:
            return
        raise UpstreamError(
            "Sheets", code, hint=_HTTP_HINTS.get(code), before_write=before_write
        ) from None


class _TokenResponse:
    """The small response shape google-auth reads after a token request."""

    def __init__(self, response: httpx.Response) -> None:
        self.status = response.status_code
        self.headers = response.headers
        self.data = response.content


class _TokenRequest:
    """Sends the token request google-auth builds, through httpx."""

    def __init__(self, client: httpx.Client, timeout: httpx.Timeout) -> None:
        self._client = client
        self._timeout = timeout

    def __call__(
        self,
        url: str,
        method: str = "POST",
        body: bytes | None = None,
        headers: dict | None = None,
        timeout: float | None = None,
        **kwargs: object,
    ) -> _TokenResponse:
        # `timeout` is google-auth's suggestion. Every call uses our own limit.
        del timeout, kwargs
        try:
            response = self._client.request(
                method,
                url,
                content=body,
                headers=headers,
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise UpstreamError("Sheets", 408, before_write=True) from None
        except httpx.HTTPError:
            raise UpstreamError("Sheets", 503, before_write=True) from None
        return _TokenResponse(response)


def _read_service_account(path: str) -> dict:
    try:
        parsed = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ConfigError(
            "Live mode cannot start. GOOGLE_SERVICE_ACCOUNT_FILE is not readable JSON."
        ) from None
    email = parsed.get("client_email") if isinstance(parsed, dict) else None
    key = parsed.get("private_key") if isinstance(parsed, dict) else None
    if not isinstance(email, str) or not email or not isinstance(key, str) or not key:
        raise ConfigError(
            "Live mode cannot start. "
            "GOOGLE_SERVICE_ACCOUNT_FILE must contain client_email and private_key."
        )
    return parsed
