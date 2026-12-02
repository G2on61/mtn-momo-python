import json
import re
from decimal import Decimal

import pytest
import requests
import responses

from mtn_momo import (
    SANDBOX_BASE_URL,
    APIError,
    AuthenticationError,
    Collections,
    Config,
    Disbursements,
    DuplicateReferenceError,
    NetworkError,
    NotFoundError,
    Remittances,
    Status,
    VerificationError,
    new_reference_id,
    parse_callback,
    provision_sandbox_user,
    reconcile,
)

BASE = f"{SANDBOX_BASE_URL}/collection"
PAY = f"{BASE}/v1_0/requesttopay"
REF = "11111111-1111-4111-8111-111111111111"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)


@pytest.fixture
def api():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        for product in ("collection", "disbursement", "remittance"):
            mock.post(
                f"{SANDBOX_BASE_URL}/{product}/token/",
                json={"access_token": "tok", "expires_in": 3600},
            )
        yield mock


def config(**kwargs):
    return Config("sub-secret", "user-secret", "key-secret", **kwargs)


def pay(momo, **kwargs):
    args = dict(
        reference_id=REF, amount="100", currency="EUR", external_id="O1", msisdn="46733123450"
    )
    return momo.request_to_pay(**{**args, **kwargs})


def record(**kwargs):
    return {
        "amount": "100", "currency": "EUR", "externalId": "O1", "status": "SUCCESSFUL", **kwargs
    }


def calls(api, url):
    return [c for c in api.calls if c.request.url == url]


def test_request_to_pay_payload(api):
    api.post(PAY, status=202)
    assert pay(Collections(config(callback_url="https://example.com/cb"))) == REF
    request = calls(api, PAY)[0].request
    assert request.headers["X-Reference-Id"] == REF
    assert request.headers["X-Callback-Url"] == "https://example.com/cb"
    assert request.headers["Authorization"] == "Bearer tok"
    assert json.loads(request.body)["payer"] == {"partyIdType": "MSISDN", "partyId": "46733123450"}


def test_token_is_cached(api):
    api.get(f"{PAY}/{REF}", json=record())
    momo = Collections(config())
    momo.get_payment(REF)
    momo.get_payment(REF)
    assert len(calls(api, f"{BASE}/token/")) == 1


def test_expired_token_is_refreshed(api):
    api.get(f"{PAY}/{REF}", status=401)
    api.get(f"{PAY}/{REF}", json=record())
    assert Collections(config()).get_payment(REF).status is Status.SUCCESSFUL
    assert len(calls(api, f"{BASE}/token/")) == 2


def test_persistent_401_raises(api):
    api.get(f"{PAY}/{REF}", status=401)
    with pytest.raises(AuthenticationError):
        Collections(config()).get_payment(REF)


def test_timeout_then_conflict_means_accepted_with_same_reference(api):
    api.post(PAY, body=requests.Timeout())
    api.post(PAY, status=409)
    assert pay(Collections(config())) == REF
    assert {c.request.headers["X-Reference-Id"] for c in calls(api, PAY)} == {REF}


def test_first_conflict_is_an_error(api):
    api.post(PAY, status=409, json={"code": "RESOURCE_ALREADY_EXIST", "message": "dup"})
    with pytest.raises(DuplicateReferenceError):
        pay(Collections(config()))


def test_conflict_after_token_refresh_is_an_error(api):
    api.post(PAY, status=401)
    api.post(PAY, status=409)
    with pytest.raises(DuplicateReferenceError):
        pay(Collections(config()))


def test_retries_are_bounded(api):
    api.post(PAY, body=requests.ConnectionError())
    with pytest.raises(NetworkError):
        pay(Collections(config()))
    assert len(calls(api, PAY)) == 3


def test_server_error_and_404(api):
    api.get(f"{PAY}/{REF}", status=503)
    with pytest.raises(APIError):
        Collections(config()).get_payment(REF)
    api.replace(responses.GET, f"{PAY}/{REF}", status=404)
    with pytest.raises(NotFoundError):
        Collections(config()).get_payment(REF)


@pytest.mark.parametrize("amount", ["0", "-1", "NaN", "Infinity", "abc"])
def test_bad_amounts(amount):
    with pytest.raises(ValueError):
        pay(Collections(config()), amount=amount)


def test_float_amount_rejected():
    with pytest.raises(TypeError):
        pay(Collections(config()), amount=1.1)


def test_bad_msisdn_and_reference():
    with pytest.raises(ValueError):
        pay(Collections(config()), msisdn="+46733")
    with pytest.raises(ValueError):
        pay(Collections(config()), reference_id="../x")


def verify(momo):
    return momo.verify(REF, external_id="O1", amount=Decimal("100.00"), currency="EUR")


def test_verify_ok(api):
    api.get(f"{PAY}/{REF}", json=record(financialTransactionId=42))
    assert verify(Collections(config())).financial_transaction_id == "42"


@pytest.mark.parametrize(
    "change", [{"amount": "1"}, {"amount": None}, {"currency": "XAF"}, {"externalId": "O2"}]
)
def test_verify_mismatch(api, change):
    api.get(f"{PAY}/{REF}", json=record(**change))
    with pytest.raises(VerificationError):
        verify(Collections(config()))


def test_forged_success_callback_stays_pending(api):
    callback = parse_callback(b'{"externalId": "O1", "status": "SUCCESSFUL"}')
    api.get(f"{PAY}/{REF}", json=record(status="PENDING"))
    assert callback.claimed_status is Status.SUCCESSFUL
    assert verify(Collections(config())).status is Status.PENDING


@pytest.mark.parametrize("body", ["[]", "{}", "nope", '{"externalId": {"$ne": null}}'])
def test_malformed_callback(body):
    with pytest.raises(ValueError):
        parse_callback(body)


def test_unknown_status_is_not_final():
    assert Status.parse("NEW_THING") is Status.UNKNOWN
    assert not Status.UNKNOWN.is_final


def test_status_parse_accepts_status_enum():
    assert Status.parse(Status.SUCCESSFUL) is Status.SUCCESSFUL


def test_reconcile_continues_after_error(api):
    other = new_reference_id()
    api.get(f"{PAY}/{REF}", status=404)
    api.get(f"{PAY}/{other}", json=record(status="FAILED", reason={"code": "EXPIRED"}))
    first, second = reconcile([REF, other], Collections(config()).get_payment)
    assert isinstance(first.error, NotFoundError) and not first.is_final
    assert second.is_final and second.transaction.reason == "EXPIRED"


def test_notification_is_not_retried(api):
    url = f"{PAY}/{REF}/deliverynotification"
    api.post(url, status=503)
    with pytest.raises(APIError):
        Collections(config()).notify(REF, "Thanks")
    assert len(calls(api, url)) == 1


@pytest.mark.parametrize("cls", [Disbursements, Remittances])
def test_transfer(api, cls):
    url = f"{SANDBOX_BASE_URL}/{cls.name}/v1_0/transfer"
    api.post(url, status=202)
    api.get(f"{url}/{REF}", json=record())
    product = cls(config())
    product.transfer(
        reference_id=REF, amount=5, currency="EUR", external_id="T1", msisdn="46733123450"
    )
    assert json.loads(calls(api, url)[0].request.body)["payee"]["partyId"] == "46733123450"
    assert product.get_transfer(REF).status is Status.SUCCESSFUL


def test_transfer_verify_matches_and_rejects(api):
    url = f"{SANDBOX_BASE_URL}/disbursement/v1_0/transfer"
    api.get(f"{url}/{REF}", json=record(amount="5", externalId="T1"))
    product = Disbursements(config())
    transaction = product.verify(REF, external_id="T1", amount=Decimal("5.00"), currency="EUR")
    assert transaction.status is Status.SUCCESSFUL

    api.get(f"{url}/{REF}", json=record(amount="6", externalId="T1"))
    with pytest.raises(VerificationError, match="amount mismatch"):
        product.verify(REF, external_id="T1", amount=Decimal("5.00"), currency="EUR")


def test_refund(api):
    url = f"{SANDBOX_BASE_URL}/disbursement/v1_0/refund"
    api.post(url, status=202)
    Disbursements(config()).refund(
        reference_id=new_reference_id(), original_reference_id=REF,
        amount=5, currency="EUR", external_id="R1",
    )
    assert json.loads(calls(api, url)[0].request.body)["referenceIdToRefund"] == REF


def test_balance_and_active(api):
    api.get(f"{BASE}/v1_0/account/balance", json={"availableBalance": "10", "currency": "EUR"})
    api.get(f"{BASE}/v1_0/accountholder/msisdn/46733123450/active", json={"result": True})
    momo = Collections(config())
    assert momo.balance()["availableBalance"] == "10"
    assert momo.is_active("46733123450")


def test_sandbox_provisioning(api):
    api.post(f"{SANDBOX_BASE_URL}/v1_0/apiuser", status=201)
    api.post(
        re.compile(rf"{SANDBOX_BASE_URL}/v1_0/apiuser/.+/apikey"),
        status=201, json={"apiKey": "k-secret"},
    )
    credentials = provision_sandbox_user("sub", "example.com")
    assert credentials.api_key == "k-secret"
    assert "k-secret" not in repr(credentials)


def test_sandbox_provisioning_disables_redirects():
    calls = []

    class Response:
        ok = True

        def json(self):
            return {"apiKey": "k-secret"}

    class Session:
        def post(self, url, **kwargs):
            calls.append(kwargs)
            return Response()

    provision_sandbox_user("sub", "example.com", session=Session())
    assert len(calls) == 2
    assert all(call["allow_redirects"] is False for call in calls)


def test_config_safety():
    assert "secret" not in repr(config())
    with pytest.raises(ValueError):
        config(base_url="http://example.com")
    with pytest.raises(ValueError):
        config(target_environment="mtncongo")
    with pytest.raises(ValueError):
        config(base_url="https://live.example.com")
    with pytest.raises(ValueError):
        config(timeout=0)
    with pytest.raises(ValueError):
        config(max_retries=-1)


def test_config_from_env_reads_timeout_and_retries(monkeypatch):
    monkeypatch.setenv("X_SUBSCRIPTION_KEY", "sub-secret")
    monkeypatch.setenv("X_API_USER", "user-secret")
    monkeypatch.setenv("X_API_KEY", "key-secret")
    monkeypatch.setenv("X_TIMEOUT", "12.5")
    monkeypatch.setenv("X_MAX_RETRIES", "0")
    cfg = Config.from_env("X_")
    assert cfg.timeout == 12.5
    assert cfg.max_retries == 0
