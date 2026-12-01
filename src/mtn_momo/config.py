from __future__ import annotations

import os
from dataclasses import dataclass, field

SANDBOX_BASE_URL = "https://sandbox.momodeveloper.mtn.com"


@dataclass(frozen=True)
class Config:
    """Credentials for one MoMo product. Secrets are excluded from repr()."""

    subscription_key: str = field(repr=False)
    api_user: str = field(repr=False)
    api_key: str = field(repr=False)
    base_url: str = SANDBOX_BASE_URL
    target_environment: str = "sandbox"
    callback_url: str | None = None
    timeout: float = 30.0
    max_retries: int = 2

    def __post_init__(self) -> None:
        for name in ("subscription_key", "api_user", "api_key"):
            if not getattr(self, name):
                raise ValueError(f"{name} is required")
        if not self.base_url.startswith("https://"):
            raise ValueError("base_url must use https")
        if (self.target_environment == "sandbox") != (
            self.base_url.rstrip("/") == SANDBOX_BASE_URL
        ):
            raise ValueError("base_url and target_environment must both be sandbox or both be live")
        if not self.timeout > 0:
            raise ValueError("timeout must be positive")
        if self.max_retries < 0:
            raise ValueError("max_retries must be zero or positive")

    @classmethod
    def from_env(cls, prefix: str = "MOMO_") -> Config:
        env = os.environ
        raw_timeout = env.get(prefix + "TIMEOUT")
        raw_retries = env.get(prefix + "MAX_RETRIES")
        return cls(
            subscription_key=env.get(prefix + "SUBSCRIPTION_KEY", ""),
            api_user=env.get(prefix + "API_USER", ""),
            api_key=env.get(prefix + "API_KEY", ""),
            base_url=env.get(prefix + "BASE_URL") or SANDBOX_BASE_URL,
            target_environment=env.get(prefix + "TARGET_ENVIRONMENT") or "sandbox",
            callback_url=env.get(prefix + "CALLBACK_URL") or None,
            timeout=float(raw_timeout) if raw_timeout else 30.0,
            max_retries=int(raw_retries) if raw_retries else 2,
        )
