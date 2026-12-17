"""In-memory chat. It posts the text it is given and does not rewrite it."""

from project_status.adapters.demo.sample import DEMO_CHANNEL_ID
from project_status.domain.models import ChatMessage
from project_status.errors import DestinationMismatch


class DemoChat:
    """Messages posted during this process. The list is theirs alone."""

    def __init__(self, messages: tuple[ChatMessage, ...] = ()) -> None:
        self._messages: list[ChatMessage] = list(messages)

    def destination_id(self) -> str:
        return DEMO_CHANNEL_ID

    def post(self, message: ChatMessage) -> str:
        """Post `message` when the channel matches. Check the channel first."""
        if message.channel_id != DEMO_CHANNEL_ID:
            raise DestinationMismatch(
                f"This plan names channel {message.channel_id}, "
                f"but this demo chat posts to {DEMO_CHANNEL_ID}."
            )
        self._messages.append(message)
        return f"posted message {len(self._messages)} to {DEMO_CHANNEL_ID}"

    def messages(self) -> tuple[ChatMessage, ...]:
        """Messages posted so far, oldest first."""
        return tuple(self._messages)
