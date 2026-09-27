from __future__ import annotations

import logging
import os
import re

from flask import Flask, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from .config import SC6113Config
from .service import SC6113BatchService, SC6113ServiceError

logger = logging.getLogger("ciphermesh.sc6113")


def _audit_ids(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("intents"), list):
        return []
    return [
        row["intent"]["intentId"]
        for row in payload["intents"][:8]
        if isinstance(row, dict) and isinstance(row.get("intent"), dict)
        and isinstance(row["intent"].get("intentId"), str)
        and re.fullmatch(r"0x[0-9a-fA-F]{64}", row["intent"]["intentId"])
    ]


def create_app(config: SC6113Config | None = None, service: SC6113BatchService | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 18 * 1024 * 1024
    if service is None:
        service = SC6113BatchService(config or SC6113Config.from_env())

    @app.errorhandler(RequestEntityTooLarge)
    def request_too_large(_exc):
        return jsonify({"errorCode": "REQUEST_TOO_LARGE", "stage": "request", "retryable": False}), 413

    @app.post("/api/sc6113/batches/prepare")
    def prepare_batch():
        if not request.is_json:
            return jsonify({"errorCode": "JSON_REQUIRED", "stage": "request", "retryable": False}), 400
        payload = request.get_json(silent=True)
        intent_ids = _audit_ids(payload)
        try:
            result, cached = service.prepare(payload)
            response = jsonify(result)
            response.status_code = 200
            response.headers["Idempotency-Replayed"] = "true" if cached else "false"
            return response
        except SC6113ServiceError as exc:
            logger.warning("sc6113_request_rejected", extra={
                "phase": exc.stage, "error_code": exc.code,
                "batch_id": None, "batch_hash": None, "intent_ids": intent_ids,
            })
            return jsonify({"errorCode": exc.code, "stage": exc.stage, "retryable": exc.retryable}), exc.status
        except Exception:
            # Deliberately omit exception text: it may contain proof material or configuration.
            logger.error("sc6113_internal_failure", extra={
                "phase": "internal", "error_code": "INTERNAL_ERROR",
                "batch_id": None, "batch_hash": None, "intent_ids": intent_ids,
            })
            return jsonify({"errorCode": "INTERNAL_ERROR", "stage": "internal", "retryable": True}), 500

    return app


def main() -> None:
    logging.basicConfig(level=os.getenv("SC6113_LOG_LEVEL", "INFO"))
    app = create_app()
    app.run(host=os.getenv("SC6113_BIND_HOST", "127.0.0.1"), port=int(os.getenv("SC6113_PORT", "5080")), debug=False)

\n