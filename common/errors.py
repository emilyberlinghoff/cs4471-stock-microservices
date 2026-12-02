"""Stock and registry API errors."""

ERROR_STATUSES = {
    "INVALID_INPUT": 400,
    "UNKNOWN_SYMBOL": 404,
    "UNAVAILABLE_DATA": 404,
    "INSUFFICIENT_DATA": 422,
    "UPSTREAM_RATE_LIMIT": 429,
    "INVALID_DATA": 502,
    "UPSTREAM_FAILURE": 502,
    "CONFIGURATION_ERROR": 503,
    "DATA_UNAVAILABLE": 503,
    "HISTORY_UNAVAILABLE": 503,
    "SERVICE_BUSY": 503,
    "UPSTREAM_TIMEOUT": 504,
}


class ServiceError(Exception):
    def __init__(self, code: str, message: str, status: int | None = None, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = ERROR_STATUSES[code] if status is None else status
        self.details = {key: value for key, value in details.items() if value is not None}

    def as_response(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, **self.details}}


class InputValidationError(ServiceError):
    def __init__(self, message: str, field: str, symbol: str | None = None):
        super().__init__("INVALID_INPUT", message, field=field, symbol=symbol)
