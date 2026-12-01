from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Union

Amount = Union[str, int, Decimal]


class Status(str, Enum):
    PENDING = "PENDING"
    SUCCESSFUL = "SUCCESSFUL"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"

    @property
    def is_final(self) -> bool:
        return self in (Status.SUCCESSFUL, Status.FAILED)

    @classmethod
    def parse(cls, value: Any) -> Status:
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).upper())
        except ValueError:
            return cls.UNKNOWN


def to_decimal(value: Amount) -> Decimal:
    if isinstance(value, (float, bool)):
        raise TypeError("amount must be a str, int or Decimal, not float or bool")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"invalid amount: {value!r}") from exc
    if not amount.is_finite() or amount <= 0:
        raise ValueError("amount must be positive")
    return amount


def format_amount(value: Amount) -> str:
    return format(to_decimal(value), "f")


def parse_reason(value: Any) -> str | None:
    if isinstance(value, Mapping):
        value = value.get("code") or value.get("message")
    return None if value is None else str(value)


@dataclass(frozen=True)
class Transaction:
    reference_id: str
    status: Status
    amount: str | None = None
    currency: str | None = None
    external_id: str | None = None
    financial_transaction_id: str | None = None
    reason: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, reference_id: str, data: Mapping[str, Any]) -> Transaction:
        def text(key: str) -> str | None:
            return None if data.get(key) is None else str(data[key])

        return cls(
            reference_id=reference_id,
            status=Status.parse(data.get("status")),
            amount=text("amount"),
            currency=text("currency"),
            external_id=text("externalId"),
            financial_transaction_id=text("financialTransactionId"),
            reason=parse_reason(data.get("reason")),
            raw=data,
        )
