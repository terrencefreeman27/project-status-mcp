"""Slack chat.

Posts go to `chat.postMessage` with the bot token. Tests pass an httpx
client, so nothing calls Slack. The token is not logged and is not put
in errors.

Slack treats `<...>` as a mention or a link. `&`, `<`, and `>` in the
stored text are escaped before the request. The stored plan is unchanged.
"""

import time
from collections.abc import Callable

import httpx

from project_status.config import Settings
from project_status.domain.models import ChatMessage
from project_status.errors import ConfigError, DestinationMismatch, UpstreamError

_TIMEOUT_SECONDS = 20.0
_MAX_WAIT_SECONDS = 5.0
_URL = "https://slack.com/api/chat.postMessage"

# These Slack errors mean the message was refused before it was accepted.
_REJECTED = {
    "not_in_channel": "Invite the app to the channel, then confirm again.",
    "channel_not_found": "Check SLACK_CHANNEL_ID.",
    "invalid_auth": "Check SLACK_BOT_TOKEN.",
    "not_authed": "Check SLACK_BOT_TOKEN.",
    "token_revoked": "Check SLACK_BOT_TOKEN.",
    "missing_scope": "The Slack app needs the chat:write scope.",
}


class SlackChat:
    """Chat port backed by one Slack channel."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        token = settings.slack_bot_token
        channel = settings.slack_channel_id
        if not token or not channel:
            raise ConfigError(
                "Live mode cannot start. SLACK_BOT_TOKEN and SLACK_CHANNEL_ID are missing."
            )
        self._token = token
        self._channel = channel
        self._timeout = httpx.Timeout(_TIMEOUT_SECONDS)
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=self._timeout)
        self._sleep = sleep or time.sleep

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def destination_id(self) -> str:
        return self._channel

    def post(self, message: ChatMessage) -> str:
        """Post the stored text when the channel matches.

        A different channel raises before any request. Slack errors that
        mean the message was never accepted raise `DestinationMismatch`
        after the response, so confirm can release a plan that has not
        written anything yet. Timeouts and other unclear results raise
        `UpstreamError` and are not retried.
        """
        if message.channel_id != self._channel:
            raise DestinationMismatch(
                f"This plan names channel {message.channel_id}, "
                f"but this server posts to {self._channel}."
            )
        response = self._send(_body(self._channel, message.text))
        payload = _payload(response)
        if payload.get("ok") is True:
            ts = payload.get("ts")
            if not isinstance(ts, str) or not ts:
                raise UpstreamError("Slack", response.status_code)
            return f"posted {ts} in {self._channel}"
        if payload.get("ok") is False:
            error = payload.get("error")
            hint = _REJECTED.get(error) if isinstance(error, str) else None
            if hint:
                raise DestinationMismatch(f"Slack did not post the message. {hint}")
        raise UpstreamError("Slack", response.status_code)

    def _send(self, body: dict) -> httpx.Response:
        response = self._once(body)
        if response.status_code != 429:
            return response
        # A finished 429 is a refusal. Slack did not accept the message,
        # so one wait-and-retry cannot create a second post. A timeout
        # never reaches this branch.
        self._sleep(_retry_after_seconds(response))
        return self._once(body)

    def _once(self, body: dict) -> httpx.Response:
        try:
            return self._client.post(
                _URL,
                json=body,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self._token}",
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise UpstreamError("Slack", 408) from None
        except httpx.HTTPError:
            raise UpstreamError("Slack", 503) from None


def _body(channel: str, text: str) -> dict:
    return {
        "channel": channel,
        "text": _escape(text),
        "unfurl_links": False,
        "unfurl_media": False,
        "mrkdwn": True,
    }


def _escape(text: str) -> str:
    """Stop Slack from reading the text as a mention, a broadcast, or a link.

    `&` goes first so the replacements are not escaped again.
    """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _payload(response: httpx.Response) -> dict:
    if response.status_code != 200:
        raise UpstreamError("Slack", response.status_code) from None
    try:
        payload = response.json()
    except ValueError:
        raise UpstreamError("Slack", response.status_code) from None
    if not isinstance(payload, dict):
        raise UpstreamError("Slack", response.status_code)
    return payload


def _retry_after_seconds(response: httpx.Response) -> float:
    raw = response.headers.get("Retry-After", "")
    try:
        seconds = float(raw)
    except ValueError:
        return 1.0
    if seconds < 0:
        return 0.0
    if seconds > _MAX_WAIT_SECONDS:
        return _MAX_WAIT_SECONDS
    return seconds
