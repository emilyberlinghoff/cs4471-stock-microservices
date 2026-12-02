import json
import re
from datetime import date, datetime, timezone

from flask import jsonify, request
from werkzeug.exceptions import HTTPException


class ServiceError(Exception):
    def __init__(self, code, message, status=400, **details):
        self.code, self.message, self.status = code, message, status
        self.details = details

    def as_response(self):
        return {"error": {"code": self.code, "message": self.message, **self.details}}


def install_errors(app):
    app.config["MAX_CONTENT_LENGTH"] = 16384

    @app.errorhandler(ServiceError)
    def service_error(error):
        return jsonify(error.as_response()), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        response = error.get_response()
        response.set_data(json.dumps({"error": {"code": "HTTP_ERROR",
                                                "message": error.description}}))
        response.content_type = "application/json"
        return response

    @app.errorhandler(Exception)
    def unexpected(error):
        app.logger.error("Request failed: %s", type(error).__name__)
        return jsonify({"error": {"code": "INTERNAL_ERROR", "message": "Request failed."}}), 500


def read_inputs(allowed):
    if request.method in ("GET", "HEAD"):
        if request.get_data() or any(len(request.args.getlist(k)) != 1 for k in request.args):
            raise ServiceError("INVALID_INPUT", "Use one query value per field.")
        data = request.args.to_dict()
    else:
        if request.args:
            raise ServiceError("INVALID_INPUT", "Use the JSON body for POST inputs.")
        data = request.get_json()
        if not isinstance(data, dict):
            raise ServiceError("INVALID_INPUT", "Expected a JSON object.")
    if set(data) - set(allowed):
        raise ServiceError("INVALID_INPUT", "Unsupported input field.")
    return data


def validate_dates(symbol, start_date, end_date, today=None):
    if not isinstance(symbol, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,19}", symbol.strip()):
        raise ServiceError("INVALID_INPUT", "Provide a valid symbol.", field="symbol")
    dates = []
    for field, value in (("start_date", start_date), ("end_date", end_date)):
        try:
            if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError()
            dates.append(date.fromisoformat(value))
        except ValueError:
            raise ServiceError("INVALID_INPUT", "Use a valid YYYY-MM-DD date.", field=field) from None
    if dates[0] > dates[1]:
        raise ServiceError("INVALID_INPUT", "start_date must not follow end_date.", field="start_date")
    if dates[1] > (today or datetime.now(timezone.utc).date()):
        raise ServiceError("INVALID_INPUT", "Dates must not be in the future.", field="end_date")
    return symbol.strip().upper(), dates[0], dates[1]

