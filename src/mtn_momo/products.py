from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import requests

from .client import MoMoClient
from .config import Config
from .errors import VerificationError
from .models import Amount, Status, Transaction, format_amount, to_decimal


def new_reference_id() -> str:
    return str(uuid.uuid4())


def _msisdn(value: str) -> str:
    if not (value.isascii() and value.isdigit()):
        raise ValueError("msisdn must be digits only, with country code and no '+'")
    return value


def _reference(value: str) -> str:
    return str(uuid.UUID(value))


class _Product:
    name = ""

    def __init__(self, config: Config, session: requests.Session | None = None) -> None:
        self.client = MoMoClient(config, self.name, session)

    def balance(self) -> Mapping[str, Any]:
        data = self.client.request("GET", "/v1_0/account/balance")
        return data if isinstance(data, Mapping) else {}

    def is_active(self, msisdn: str) -> bool:
        data = self.client.request(
            "GET", f"/v1_0/accountholder/msisdn/{quote(_msisdn(msisdn))}/active"
        )
        return isinstance(data, dict) and data.get("result") is True

    def _create(
        self, path: str, body: Mapping[str, Any], reference_id: str, callback_url: str | None
    ) -> str:
        reference = _reference(reference_id)
        headers: dict[str, str] = {}
        url = callback_url or self.client.config.callback_url
        if url:
            headers["X-Callback-Url"] = url
        self.client.request("POST", path, json=body, headers=headers, reference_id=reference)
        return reference

    def _get(self, path: str, reference_id: str) -> Transaction:
        reference = _reference(reference_id)
        data = self.client.request("GET", f"{path}/{reference}")
        return Transaction.from_api(reference, data if isinstance(data, dict) else {})


def _money(
    amount: Amount, currency: str, external_id: str, payer_message: str, payee_note: str
) -> dict[str, Any]:
    return {
        "amount": format_amount(amount),
        "currency": currency,
        "externalId": external_id,
        "payerMessage": payer_message,
        "payeeNote": payee_note,
    }


def _party(msisdn: str) -> dict[str, str]:
    return {"partyIdType": "MSISDN", "partyId": _msisdn(msisdn)}


def _verify_transaction(
    transaction: Transaction, *, external_id: str, amount: Amount, currency: str
) -> None:
    if transaction.status is not Status.SUCCESSFUL:
        return
    try:
        same_amount = to_decimal(transaction.amount or "") == to_decimal(amount)
    except ValueError:
        same_amount = False
    if not same_amount:
        raise VerificationError("amount mismatch")
    if transaction.currency != currency:
        raise VerificationError("currency mismatch")
    if transaction.external_id != external_id:
        raise VerificationError("external_id mismatch")


class Collections(_Product):
    name = "collection"

    def request_to_pay(
        self,
        *,
        reference_id: str,
        amount: Amount,
        currency: str,
        external_id: str,
        msisdn: str,
        payer_message: str = "",
        payee_note: str = "",
        callback_url: str | None = None,
    ) -> str:
        """Ask a customer to pay. Persist reference_id before calling this."""
        body = _money(amount, currency, external_id, payer_message, payee_note)
        body["payer"] = _party(msisdn)
        return self._create("/v1_0/requesttopay", body, reference_id, callback_url)

    def get_payment(self, reference_id: str) -> Transaction:
        return self._get("/v1_0/requesttopay", reference_id)

    def verify(
        self, reference_id: str, *, external_id: str, amount: Amount, currency: str
    ) -> Transaction:
        """Fetch MTN's record and, if successful, check it against your own order."""
        transaction = self.get_payment(reference_id)
        _verify_transaction(
            transaction, external_id=external_id, amount=amount, currency=currency
        )
        return transaction

    def notify(self, reference_id: str, message: str) -> None:
        """Send a delivery notification. Not retried, to avoid duplicate messages."""
        if not 0 < len(message) <= 160:
            raise ValueError("message must contain 1 to 160 characters")
        if not message.isascii() or not message.isprintable():
            raise ValueError("message must be printable ASCII: MTN also reads it from a header")
        self.client.request(
            "POST",
            f"/v1_0/requesttopay/{_reference(reference_id)}/deliverynotification",
            json={"notificationMessage": message},
            headers={"notificationMessage": message},
            retry=False,
        )


class _Transfers(_Product):
    def transfer(
        self,
        *,
        reference_id: str,
        amount: Amount,
        currency: str,
        external_id: str,
        msisdn: str,
        payer_message: str = "",
        payee_note: str = "",
        callback_url: str | None = None,
    ) -> str:
        """Send money. Persist reference_id before calling this."""
        body = _money(amount, currency, external_id, payer_message, payee_note)
        body["payee"] = _party(msisdn)
        return self._create("/v1_0/transfer", body, reference_id, callback_url)

    def get_transfer(self, reference_id: str) -> Transaction:
        return self._get("/v1_0/transfer", reference_id)

    def verify(
        self, reference_id: str, *, external_id: str, amount: Amount, currency: str
    ) -> Transaction:
        """Fetch MTN's transfer record and verify it against your own order."""
        transaction = self.get_transfer(reference_id)
        _verify_transaction(
            transaction, external_id=external_id, amount=amount, currency=currency
        )
        return transaction


class Disbursements(_Transfers):
    name = "disbursement"

    def refund(
        self,
        *,
        reference_id: str,
        original_reference_id: str,
        amount: Amount,
        currency: str,
        external_id: str,
        payer_message: str = "",
        payee_note: str = "",
        callback_url: str | None = None,
    ) -> str:
        """Refund a collection. Persist reference_id before calling this."""
        body = _money(amount, currency, external_id, payer_message, payee_note)
        body["referenceIdToRefund"] = _reference(original_reference_id)
        return self._create("/v1_0/refund", body, reference_id, callback_url)

    def get_refund(self, reference_id: str) -> Transaction:
        return self._get("/v1_0/refund", reference_id)


class Remittances(_Transfers):
    name = "remittance"
