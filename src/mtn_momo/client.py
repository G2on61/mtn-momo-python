from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from typing import Any

import requests

from .config import Config
from .errors import (
    APIError,
    AuthenticationError,
    DuplicateReferenceError,
    NetworkError,
    NotFoundError,
)

RETRYABLE = {429, 500, 502, 503, 504}
TOKEN_MARGIN = 60


def error_from(response: requests.Response) -> APIError:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    code = body.get("code") or body.get("error")
    message = body.get("message") or response.reason or "unexpected response"
    kinds = {401: AuthenticationError, 404: NotFoundError, 409: DuplicateReferenceError}
    return kinds.get(response.status_code, APIError)(response.status_code, code, message)


class MoMoClient:
    """Authenticated transport for one product, with a thread-safe token cache."""

    def __init__(
        self, config: Config, product: str, session: requests.Session | None = None
    ) -> None:
        self.config = config
        self.product = product
        self._base = f"{config.base_url.rstrip('/')}/{product}"
        self._session = session or requests.Session()
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires_at = 0.0

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        reference_id: str | None = None,
        retry: bool = True,
    ) -> Any:
        attempts = 1 + (self.config.max_retries if retry else 0)
        ambiguous = False
        refreshed = False
        attempt = 0
        while True:
            token = self._get_token()
            merged = {
                "Authorization": f"Bearer {token}",
                "X-Target-Environment": self.config.target_environment,
                **(headers or {}),
            }
            if reference_id:
                merged["X-Reference-Id"] = reference_id
            attempt += 1
            try:
                response = self._send(method, path, json=json, headers=merged)
            except NetworkError:
                ambiguous = True
                if attempt >= attempts:
                    raise
                self._backoff(attempt)
                continue

            if response.status_code == 401 and not refreshed:
                refreshed = True
                attempt -= 1
                self._invalidate(token)
                continue
            if response.status_code == 409 and reference_id and ambiguous:
                # An earlier attempt with this reference reached MTN despite its lost response.
                return None
            if response.status_code in RETRYABLE and attempt < attempts:
                ambiguous = True
                self._backoff(attempt)
                continue
            if not response.ok:
                raise error_from(response)
            if not response.content:
                return None
            try:
                return response.json()
            except ValueError:
                return None

    def _get_token(self) -> str:
        with self._lock:
            if self._token and time.monotonic() < self._expires_at:
                return self._token
            response = self._send(
                "POST", "/token/", auth=(self.config.api_user, self.config.api_key)
            )
            if not response.ok:
                raise error_from(response)
            try:
                data = response.json()
                token = str(data["access_token"])
                lifetime = float(data["expires_in"])
            except (ValueError, KeyError, TypeError) as exc:
                raise APIError(response.status_code, None, "malformed token response") from exc
            self._token = token
            self._expires_at = time.monotonic() + max(lifetime - TOKEN_MARGIN, 0)
            return token

    def _invalidate(self, token: str) -> None:
        with self._lock:
            if self._token == token:
                self._token = None

    def _send(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        headers = {
            "Ocp-Apim-Subscription-Key": self.config.subscription_key,
            **kwargs.pop("headers", {}),
        }
        try:
            return self._session.request(
                method,
                self._base + path,
                headers=headers,
                timeout=self.config.timeout,
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise NetworkError(f"{method} {path} failed: {type(exc).__name__}") from exc

    @staticmethod
    def _backoff(attempt: int) -> None:
        time.sleep(0.5 * 2 ** (attempt - 1))
