from __future__ import annotations

import logging
import os
import re

from flask import Flask, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge
from web3 import Web3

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

    @app.errorhandler(SC6113ServiceError)
    def sc6113_error(exc):
        return jsonify({"errorCode": exc.code, "stage": exc.stage, "retryable": exc.retryable}), exc.status

    @app.get("/api/sc6113/batches/<batch_id>")
    def batch_status(batch_id):
        return jsonify(service.lifecycle.status(batch_id))

    @app.get("/api/sc6113/requests/<idempotency_key>")
    def request_status(idempotency_key):
        return jsonify(service.lifecycle.request_status(idempotency_key))

    @app.get("/api/sc6113/batches/<batch_id>/allocations/<owner>")
    def allocation_for_wallet(batch_id, owner):
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "ALLOCATION_OWNER_INVALID", "stage": "allocation_query", "retryable": False}), 400
        return jsonify(service.lifecycle.allocation_package(batch_id, Web3.to_checksum_address(owner)))

    @app.post("/api/sc6113/batches/<batch_id>/allocations/<owner>/signature")
    def submit_allocation_signature(batch_id, owner):
        payload = request.get_json(silent=True)
        if not request.is_json or not isinstance(payload, dict) or set(payload) != {"signature"}:
            return jsonify({"errorCode": "REQUEST_SCHEMA_INVALID", "stage": "allocation_signature", "retryable": False}), 400
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "ALLOCATION_OWNER_INVALID", "stage": "allocation_signature", "retryable": False}), 400
        return jsonify(service.lifecycle.submit_allocation_signature(batch_id, Web3.to_checksum_address(owner), payload["signature"]))

    @app.post("/api/sc6113/batches/<batch_id>/allocations/<owner>/decline")
    def decline_allocation(batch_id, owner):
        payload = request.get_json(silent=True)
        if not request.is_json or not isinstance(payload, dict) or set(payload) != {"deadline", "signature"}:
            return jsonify({"errorCode": "REQUEST_SCHEMA_INVALID", "stage": "decline", "retryable": False}), 400
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "DECLINE_OWNER_INVALID", "stage": "decline", "retryable": False}), 400
        return jsonify(service.lifecycle.decline(batch_id, Web3.to_checksum_address(owner), payload["deadline"], payload["signature"]))

    @app.get("/api/sc6113/batches/<batch_id>/calldata")
    def batch_calldata(batch_id):
        return jsonify(service.lifecycle.calldata(batch_id))

    @app.post("/api/sc6113/batches/<batch_id>/submit")
    def submit_batch(batch_id):
        return jsonify(service.lifecycle.submit(batch_id))

    @app.post("/api/sc6113/indexer/sync")
    def sync_indexer():
        return jsonify(service.lifecycle.sync_indexer())

    @app.get("/api/sc6113/history/<owner>")
    def owner_history(owner):
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "HISTORY_OWNER_INVALID", "stage": "history", "retryable": False}), 400
        return jsonify(service.lifecycle.history(Web3.to_checksum_address(owner)))

    return app


def main() -> None:
    logging.basicConfig(level=os.getenv("SC6113_LOG_LEVEL", "INFO"))
    app = create_app()
    app.run(host=os.getenv("SC6113_BIND_HOST", "127.0.0.1"), port=int(os.getenv("SC6113_PORT", "5080")), debug=False)
