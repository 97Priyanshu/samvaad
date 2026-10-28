import os
import uuid
from livekit.api import AccessToken, VideoGrants

from clinic.models import Call


class LiveKitConfigError(Exception):
    """Raised when LiveKit configuration is missing in environment."""
    pass


def create_livekit_room_token(
    participant_identity: str | None = None,
    participant_name: str | None = None,
) -> dict:
    """
    Creates a unique room name like call-<uuid>, creates a Call row for it,
    and returns a dict with token, url, and room using the livekit-api package.

    The token has a unique participant identity and grants to join only that room.
    """
    api_key = os.getenv("LIVEKIT_API_KEY")
    api_secret = os.getenv("LIVEKIT_API_SECRET")
    livekit_url = os.getenv("LIVEKIT_URL")

    if not api_key or not api_secret or not livekit_url:
        raise LiveKitConfigError(
            "LIVEKIT_API_KEY, LIVEKIT_API_SECRET, or LIVEKIT_URL is not set."
        )

    room_name = f"call-{uuid.uuid4()}"
    if not participant_identity:
        participant_identity = f"user-{uuid.uuid4()}"

    # Create Call row in database
    Call.objects.create(room_name=room_name)

    # Generate token using livekit-api
    token_builder = (
        AccessToken(api_key, api_secret)
        .with_identity(participant_identity)
        .with_grants(VideoGrants(room_join=True, room=room_name))
    )
    if participant_name:
        token_builder = token_builder.with_name(participant_name)

    token_jwt = token_builder.to_jwt()

    return {
        "token": token_jwt,
        "url": livekit_url,
        "room": room_name,
    }
