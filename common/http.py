"""Flask helpers shared by the HTTP applications."""

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException, UnsupportedMediaType

from common.errors import InputValidationError, ServiceError

HTTP_ERROR_CODES = {
    400: "INVALID_INPUT",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
}


def install_errors(app: Flask) -> None:
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

    @app.errorhandler(ServiceError)
    def service_error(error):
        return jsonify(error.as_response()), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        response = error.get_response()
        response.set_data(app.json.dumps({"error": {
            "code": HTTP_ERROR_CODES.get(error.code, "HTTP_ERROR"),
            "message": error.description,
        }}))
        response.content_type = "application/json"
        return response

    @app.errorhandler(Exception)
    def unexpected(error):
        # Exception strings can contain provider URLs with credentials.
        app.logger.error("Unexpected request failure (%s)", type(error).__name__)
        return jsonify(error={"code": "INTERNAL_ERROR", "message": "Request failed."}), 500


def read_inputs(allowed: set[str], post_only: set[str] = frozenset()) -> dict:
    if request.method in ("GET", "HEAD"):
        if request.get_data():
            raise InputValidationError("GET and HEAD use query parameters.", "body")
        for field in request.args:
            if len(request.args.getlist(field)) != 1:
                raise InputValidationError("Each query parameter may appear only once.", field)
        data = request.args.to_dict()
    else:
        if request.args:
            raise InputValidationError("Supply POST inputs in the JSON body.", "query")
        if not request.is_json:
            raise UnsupportedMediaType("POST requests require JSON.")
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise InputValidationError("Request body must contain a valid JSON object.", "body")
        allowed = allowed | post_only
    unknown = set(data) - allowed
    if unknown:
        raise InputValidationError("Unsupported input field.", min(unknown))
    return data
