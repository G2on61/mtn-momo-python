import time

from mtn_momo import Collections, Config, new_reference_id

momo = Collections(Config.from_env())
reference_id = new_reference_id()
print("Save this before paying:", reference_id)

momo.request_to_pay(
    reference_id=reference_id,
    amount="100",
    currency="EUR",  # The sandbox only accepts EUR.
    external_id="ORDER-1",
    msisdn="46733123450",
)

for _ in range(10):
    payment = momo.get_payment(reference_id)
    print(payment.status.value, payment.reason or "")
    if payment.status.is_final:
        break
    time.sleep(3)
