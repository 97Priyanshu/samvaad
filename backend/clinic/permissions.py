import os
from rest_framework.permissions import BasePermission


class HasAgentKey(BasePermission):
    """
    Permission class that checks an X-Agent-Key header against AGENT_API_KEY from env.
    """
    message = "Invalid or missing X-Agent-Key header."

    def has_permission(self, request, view):
        expected_key = os.getenv("AGENT_API_KEY")
        if not expected_key:
            return False
        agent_key = request.headers.get("X-Agent-Key")
        return bool(agent_key and agent_key == expected_key)
