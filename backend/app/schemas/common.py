"""Common API response schemas."""

from typing import Literal

from pydantic import BaseModel

ComponentState = Literal["ok", "degraded", "unavailable", "not_configured"]


class MessageResponse(BaseModel):
    message: str
