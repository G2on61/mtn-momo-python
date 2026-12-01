from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import requests

from .client import error_from
from .config import SANDBOX_BASE_URL
from .errors import NetworkError


@dataclass(frozen=True)
class SandboxCredentials:
    api_user: str
    api_key: str = field(repr=False)


def provision_sandbox_user(
    subscription_key: str, callback_host: str, session: requests.Session | None = None
) -> SandboxCredentials:
    """Create a sandbox API user and key. Live credentials come from MTN's partner portal."""
    http = session or requests.Session()
    user = str(uuid.uuid4())
    headers = {"Ocp-Apim-Subscription-Key": subscription_key}
    base = f"{SANDBOX_BASE_URL}/v1_0/apiuser"
    try:
        created = http.post(
            base,
            json={"providerCallbackHost": callback_host},
            headers={**headers, "X-Reference-Id": user},
            timeout=30,
            allow_redirects=False,
        )
        if not created.ok:
            raise error_from(created)
        key = http.post(
            f"{base}/{user}/apikey", headers=headers, timeout=30, allow_redirects=False
        )
        if not key.ok:
            raise error_from(key)
    except requests.RequestException as exc:
        raise NetworkError(f"sandbox provisioning failed: {type(exc).__name__}") from exc
    return SandboxCredentials(user, key.json()["apiKey"])
