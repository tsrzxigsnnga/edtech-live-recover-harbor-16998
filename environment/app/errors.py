"""Domain error types and their HTTP shaped renderings.

The in process modules return status dictionaries rather than raising
across the service boundary. These types give internal callers a
structured way to carry a status, a stable machine code, and a short
human message together, and to render the same dictionary shape the
public modules already return."""


class DomainError(Exception):
    """Base error carrying an HTTP status and a stable code."""

    status = 500
    code = "domain_error"

    def __init__(self, message, code=None, status=None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status

    def as_dict(self):
        return {"status": self.status, "reason": self.code,
                "message": self.message}

    def __repr__(self):
        return "%s(status=%r, code=%r, message=%r)" % (
            type(self).__name__, self.status, self.code, self.message)


class NotFoundError(DomainError):
    status = 404
    code = "not_found"


class ConflictError(DomainError):
    status = 409
    code = "conflict"


class ValidationError(DomainError):
    status = 422
    code = "invalid_input"


class UnavailableError(DomainError):
    status = 503
    code = "unavailable"


_STATUS_BY_CODE = {
    "not_found": 404,
    "unknown_shard": 404,
    "unknown_poll": 404,
    "conflict": 409,
    "duplicate_ballot": 409,
    "poll_closed": 409,
    "monotonic_close": 409,
    "poll_exists": 409,
    "invalid_input": 422,
    "invalid_options": 422,
    "unknown_option": 422,
    "unavailable": 503,
    "fleet_down": 503,
}

_CLASS_BY_STATUS = {
    404: NotFoundError,
    409: ConflictError,
    422: ValidationError,
    503: UnavailableError,
}


def status_for_code(code, default=500):
    return _STATUS_BY_CODE.get(code, default)


def error_for_code(code, message):
    status = status_for_code(code)
    cls = _CLASS_BY_STATUS.get(status, DomainError)
    return cls(message, code=code, status=status)


def error_response(exc):
    if isinstance(exc, DomainError):
        return exc.as_dict()
    return {"status": 500, "reason": "internal_error",
            "message": type(exc).__name__}


def is_retryable_status(status):
    return status in (408, 425, 429, 502, 503, 504)


def is_client_status(status):
    return 400 <= status < 500
