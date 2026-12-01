from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Callable

from .errors import MoMoError
from .models import Transaction


@dataclass(frozen=True)
class Reconciled:
    reference_id: str
    transaction: Transaction | None = None
    error: MoMoError | None = None

    @property
    def is_final(self) -> bool:
        return self.transaction is not None and self.transaction.status.is_final


def reconcile(
    reference_ids: Iterable[str], fetch: Callable[[str], Transaction]
) -> Iterator[Reconciled]:
    """Fetch each pending transaction. One failure never stops the batch."""
    for reference_id in reference_ids:
        try:
            yield Reconciled(reference_id, transaction=fetch(reference_id))
        except MoMoError as exc:
            yield Reconciled(reference_id, error=exc)
