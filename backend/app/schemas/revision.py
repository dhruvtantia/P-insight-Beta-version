"""Owner-scoped revision read responses."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ActiveRevisionResponse(BaseModel):
    portfolio_id: int
    revision_id: int
    number: int
    accepted_at: datetime
    holdings: list[dict[str, Any]]
