from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .models import Status


@dataclass(frozen=True)
class Callback:
    """An UNTRUSTED hint that a transaction changed. Always verify it with MTN."""

    external_id: str
    claimed_status: Status
    claimed_financial_transaction_id: str | None = None


def parse_callback(body: str | bytes | Mapping[str, Any]) -> Callback:
    """Parse a callback body. Raises ValueError if it is malformed."""
    data = json.loads(body) if isinstance(body, (str, bytes)) else body
    if not isinstance(data, Mapping):
        raise ValueError("callback body must be a JSON object")
    external_id = data.get("externalId")
    if not isinstance(external_id, str) or not external_id:
        raise ValueError("callback has no externalId")
    financial_id = data.get("financialTransactionId")
    return Callback(
        external_id=external_id,
        claimed_status=Status.parse(data.get("status")),
        claimed_financial_transaction_id=None if financial_id is None else str(financial_id),
    )
