from __future__ import annotations


class MoMoError(Exception):
    """Base class for every SDK error."""


class NetworkError(MoMoError):
    """No usable response. For a payment, the outcome is unknown: check its status."""


class VerificationError(MoMoError):
    """MTN's record does not match what was expected."""


class APIError(MoMoError):
    def __init__(self, status_code: int, code: str | None, message: str) -> None:
        self.status_code = status_code
        self.code = code
        super().__init__(f"HTTP {status_code} {code or ''}: {message}")


class AuthenticationError(APIError):
    pass


class NotFoundError(APIError):
    pass


class DuplicateReferenceError(APIError):
    pass
