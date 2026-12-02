# mtn-momo-collection

SDK Python **non officiel** pour l'API MTN Mobile Money (MoMo).
Ce projet n'est ni affilié à MTN, ni approuvé par MTN.

- Collections, Disbursements et Remittances
- Jeton mis en cache et renouvelé automatiquement
- Nouvelles tentatives avec le même `X-Reference-Id`, pour ne pas créer de second paiement
- Callbacks traités comme non fiables et vérifiés auprès de MTN
- Vérification des collections et transferts (montant, devise, `externalId`)
- Réconciliation des transactions en attente

## Installation

Python 3.9 ou plus :

```bash
pip install mtn-momo-collection
```

Le paquet PyPI s'appelle `mtn-momo-collection`, mais le module Python reste `mtn_momo`.

## Configuration

Variables d'environnement (voir `.env.example`, que le SDK ne charge pas lui-même) :

| Variable | Rôle |
| --- | --- |
| `MOMO_SUBSCRIPTION_KEY` | Clé d'abonnement du produit |
| `MOMO_API_USER` / `MOMO_API_KEY` | Identifiants API |
| `MOMO_BASE_URL` | URL de l'API (sandbox par défaut) |
| `MOMO_TARGET_ENVIRONMENT` | `sandbox` ou l'environnement du pays, ex. `mtncongo` |
| `MOMO_CALLBACK_URL` | URL de callback, facultative |
| `MOMO_TIMEOUT` | Délai HTTP en secondes, `30` par défaut |
| `MOMO_MAX_RETRIES` | Nombre de nouvelles tentatives, `2` par défaut |

En production, utilisez l'URL et l'environnement fournis par MTN pour votre pays.
Pour la sandbox, `provision_sandbox_user(subscription_key, callback_host)` crée les identifiants.

## Demander un paiement

```python
from mtn_momo import Collections, Config, new_reference_id

momo = Collections(Config.from_env())
reference_id = new_reference_id()

save_order("ORDER-1", reference_id, status="PENDING")  # votre base, AVANT l'appel

momo.request_to_pay(
    reference_id=reference_id,
    amount="100",
    currency="EUR",          # sandbox ; devise locale en production
    external_id="ORDER-1",
    msisdn="46733123450",
)
```

Après une `NetworkError` ou une erreur HTTP 5xx, le résultat est **inconnu**.
Ne créez pas de nouvelle référence : vérifiez celle qui est enregistrée.

## Traiter un callback

Un callback est un signal, pas une preuve. Exemple Flask :

```python
from mtn_momo import parse_callback

@app.post("/momo/callback")
def momo_callback():
    try:
        callback = parse_callback(request.get_data())
    except ValueError:
        return "", 400

    order = find_order(callback.external_id)
    if order is None:
        return "", 200

    payment = momo.verify(
        order.reference_id,
        external_id=order.id,
        amount=order.amount,
        currency=order.currency,
    )
    if payment.status.is_final:
        finalize_once(order.id, payment)
    return "", 200
```

Le SDK ne stocke rien : **l'idempotence de la livraison relève de votre base**.
`finalize_once` doit être une mise à jour conditionnelle et atomique :

```sql
UPDATE orders SET status = :status WHERE id = :id AND status = 'PENDING';
```

Ne livrez que si le statut est `SUCCESSFUL` et qu'une ligne a été modifiée.

## Réconcilier

À lancer périodiquement (cron, Celery...) pour les callbacks perdus :

```python
from mtn_momo import reconcile

def check(reference_id):
    order = find_order_by_reference(reference_id)
    return momo.verify(
        reference_id,
        external_id=order.id,
        amount=order.amount,
        currency=order.currency,
    )

for result in reconcile(pending_reference_ids(), check):
    if result.is_final:
        finalize_once_by_reference(result.reference_id, result.transaction)
    elif result.error:
        log.warning("%s: %s", result.reference_id, result.error)
```

## Développement

```bash
pip install -e ".[dev]"
ruff check .
mypy
pytest
python -m build
```

Les tests simulent HTTP et n'utilisent aucun identifiant.

## Licence

MIT
