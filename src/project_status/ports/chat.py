"""Where the weekly announcement is posted."""

from typing import Protocol

from project_status.domain.models import ChatMessage


class Chat(Protocol):
    """A team chat channel.

    `post` sends the text it is given. It does not rewrite the message.
    """

    def destination_id(self) -> str:
        """Channel id this process posts to. Stable for the life of the process."""
        ...

    def post(self, message: ChatMessage) -> str:
        """Post `message.text` when `message.channel_id` matches `destination_id`.

        Raise `DestinationMismatch` before any request when the channel does
        not match, and when the service refuses the message before accepting
        it. Raise `UpstreamError` when the post may have landed.
        Return a short receipt a person can read, with no secrets.
        """
        ...
