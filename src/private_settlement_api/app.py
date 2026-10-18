from __future__ import annotations

import logging
import os
import re

from flask import Flask, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge
from web3 import Web3

from ..private_settlement.eip712 import DOMAIN_NAME, DOMAIN_VERSION, TYPES
from .config import PrivateSettlementConfig
from .service import PrivateSettlementService, PrivateSettlementError, compute_pair_id, derive_intent_id

logger = logging.getLogger("ciphermesh.private_settlement")
INTENT_DOMAIN_FIELDS = [
    {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
    {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"},
]
UINT256_MAX = 2**256 - 1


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


def create_app(config: PrivateSettlementConfig | None = None, service: PrivateSettlementService | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 18 * 1024 * 1024
    if service is None:
        service = PrivateSettlementService(config or PrivateSettlementConfig.from_env())

    @app.errorhandler(RequestEntityTooLarge)
    def request_too_large(_exc):
        return jsonify({"errorCode": "REQUEST_TOO_LARGE", "stage": "request", "retryable": False}), 413

    @app.post("/api/private-settlements/batches/prepare")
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
        except PrivateSettlementError as exc:
            logger.warning("private_settlement_request_rejected", extra={
                "phase": exc.stage, "error_code": exc.code,
                "batch_id": None, "batch_hash": None, "intent_ids": intent_ids,
            })
            return jsonify({"errorCode": exc.code, "stage": exc.stage, "retryable": exc.retryable}), exc.status
        except Exception:
            # Deliberately omit exception text: it may contain proof material or configuration.
            logger.error("private_settlement_internal_failure", extra={
                "phase": "internal", "error_code": "INTERNAL_ERROR",
                "batch_id": None, "batch_hash": None, "intent_ids": intent_ids,
            })
            return jsonify({"errorCode": "INTERNAL_ERROR", "stage": "internal", "retryable": True}), 500

    @app.get("/api/private-settlements/config")
    def private_settlement_config():
        chain = service.chain_reader.connect()
        expected_pair = compute_pair_id(chain.chain_id, service.config.base_token, service.config.quote_token)
        if chain.pair_id.lower() != expected_pair.lower():
            raise PrivateSettlementError("V2_PAIR_CONFIG_MISMATCH", "chain_config", 409)
        return jsonify({
            "chainId": chain.chain_id, "settlementContract": service.config.settlement_contract,
            "baseToken": service.config.base_token, "quoteToken": service.config.quote_token,
            "baseDecimals": 8, "quoteDecimals": 6, "pairId": chain.pair_id,
            "intentPolicyHash": service.config.intent_policy_hash,
            "chainTimestamp": chain.block_timestamp,
            "intentTtlSeconds": service.config.intent_ttl_seconds,
            "batchTtlSeconds": service.config.batch_ttl_seconds,
            "permitGraceSeconds": service.config.permit_grace_seconds,
            "verifierEpoch": chain.verifier_epoch, "unsafeEzklOptIn": service.config.allow_unsafe_ezkl,
            "environment": "research-testnet",
            "proofVerification": "offchain-ezkl",
            "artifactCheckMode": "UNSAFE" if service.config.allow_unsafe_ezkl else "UNSAFE_DISABLED",
            "contractVerifiesEzkl": False,
            "verifierTrustModel": "trusted-service",
        })

    @app.post("/api/private-settlements/intents/typed-data")
    def intent_typed_data():
        payload = request.get_json(silent=True)
        fields = {"owner", "side", "quantityBaseAtoms", "limitPriceQuoteAtomsPerBaseAtom",
                  "maxPayAtoms", "minReceiveAtoms", "nonce"}
        if not request.is_json or not isinstance(payload, dict) or set(payload) != fields:
            return jsonify({"errorCode": "REQUEST_SCHEMA_INVALID", "stage": "intent_typed_data", "retryable": False}), 400
        if not Web3.is_address(payload["owner"]):
            raise PrivateSettlementError("INTENT_OWNER_INVALID", "intent_typed_data", 400)
        if payload["side"] not in ("BUY", "SELL"):
            raise PrivateSettlementError("INTENT_SIDE_INVALID", "intent_typed_data", 400)

        def uint_string(name: str) -> int:
            value = payload[name]
            if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
                raise PrivateSettlementError("INTENT_TERMS_INVALID", "intent_typed_data", 400)
            parsed = int(value)
            if parsed > UINT256_MAX:
                raise PrivateSettlementError("INTENT_TERMS_INVALID", "intent_typed_data", 400)
            return parsed

        chain = service.chain_reader.connect()
        expected_pair = compute_pair_id(chain.chain_id, service.config.base_token, service.config.quote_token)
        if chain.pair_id.lower() != expected_pair.lower():
            raise PrivateSettlementError("V2_PAIR_CONFIG_MISMATCH", "chain_config", 409)
        timestamp = chain.block_timestamp
        quantity = uint_string("quantityBaseAtoms")
        price = uint_string("limitPriceQuoteAtomsPerBaseAtom")
        maximum = uint_string("maxPayAtoms")
        minimum = uint_string("minReceiveAtoms")
        nonce = uint_string("nonce")
        if quantity == 0 or price == 0 or maximum == 0 or minimum == 0:
            raise PrivateSettlementError("INTENT_TERMS_INVALID", "intent_typed_data", 400)
        deadline = timestamp + service.config.intent_ttl_seconds
        owner = Web3.to_checksum_address(payload["owner"])
        intent = {
            "intentId": derive_intent_id(owner, expected_pair, nonce), "owner": owner,
            "pairId": expected_pair, "baseToken": Web3.to_checksum_address(service.config.base_token),
            "quoteToken": Web3.to_checksum_address(service.config.quote_token),
            "side": 0 if payload["side"] == "BUY" else 1,
            "quantityBaseAtoms": str(quantity), "limitPriceQuoteAtomsPerBaseAtom": str(price),
            "maxPayAtoms": str(maximum), "minReceiveAtoms": str(minimum),
            "nonce": str(nonce), "deadline": str(deadline),
            "policyHash": service.config.intent_policy_hash,
        }
        return jsonify({
            "intent": intent,
            "typedData": {"domain": {"name": DOMAIN_NAME, "version": DOMAIN_VERSION,
                                      "chainId": chain.chain_id,
                                      "verifyingContract": Web3.to_checksum_address(service.config.settlement_contract)},
                          "primaryType": "IntentV2",
                          "types": {"EIP712Domain": INTENT_DOMAIN_FIELDS, "IntentV2": TYPES["IntentV2"]},
                          "message": intent},
        })

    @app.errorhandler(PrivateSettlementError)
    def private_settlement_error(exc):
        return jsonify({"errorCode": exc.code, "stage": exc.stage, "retryable": exc.retryable}), exc.status

    @app.get("/api/private-settlements/batches/<batch_id>")
    def batch_status(batch_id):
        return jsonify(service.lifecycle.status(batch_id))

    @app.get("/api/private-settlements/requests/<idempotency_key>")
    def request_status(idempotency_key):
        return jsonify(service.lifecycle.request_status(idempotency_key))

    @app.get("/api/private-settlements/batches/<batch_id>/allocations/<owner>")
    def allocation_for_wallet(batch_id, owner):
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "ALLOCATION_OWNER_INVALID", "stage": "allocation_query", "retryable": False}), 400
        return jsonify(service.lifecycle.allocation_package(batch_id, Web3.to_checksum_address(owner)))

    @app.post("/api/private-settlements/batches/<batch_id>/allocations/<owner>/signature")
    def submit_allocation_signature(batch_id, owner):
        payload = request.get_json(silent=True)
        if not request.is_json or not isinstance(payload, dict) or set(payload) != {"signature"}:
            return jsonify({"errorCode": "REQUEST_SCHEMA_INVALID", "stage": "allocation_signature", "retryable": False}), 400
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "ALLOCATION_OWNER_INVALID", "stage": "allocation_signature", "retryable": False}), 400
        return jsonify(service.lifecycle.submit_allocation_signature(batch_id, Web3.to_checksum_address(owner), payload["signature"]))

    @app.post("/api/private-settlements/batches/<batch_id>/allocations/<owner>/decline")
    def decline_allocation(batch_id, owner):
        payload = request.get_json(silent=True)
        if not request.is_json or not isinstance(payload, dict) or set(payload) != {"deadline", "signature"}:
            return jsonify({"errorCode": "REQUEST_SCHEMA_INVALID", "stage": "decline", "retryable": False}), 400
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "DECLINE_OWNER_INVALID", "stage": "decline", "retryable": False}), 400
        return jsonify(service.lifecycle.decline(batch_id, Web3.to_checksum_address(owner), payload["deadline"], payload["signature"]))

    @app.get("/api/private-settlements/batches/<batch_id>/calldata")
    def batch_calldata(batch_id):
        return jsonify(service.lifecycle.calldata(batch_id))

    @app.post("/api/private-settlements/batches/<batch_id>/transactions/<owner>")
    def record_wallet_transaction(batch_id, owner):
        payload = request.get_json(silent=True)
        if not request.is_json or not isinstance(payload, dict) or set(payload) != {"txHash"}:
            return jsonify({"errorCode": "REQUEST_SCHEMA_INVALID", "stage": "wallet_submission", "retryable": False}), 400
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "ALLOCATION_OWNER_INVALID", "stage": "wallet_submission", "retryable": False}), 400
        return jsonify(service.lifecycle.record_wallet_transaction(
            batch_id, Web3.to_checksum_address(owner), payload["txHash"],
        ))

    @app.post("/api/private-settlements/batches/<batch_id>/submit")
    def submit_batch(batch_id):
        return jsonify(service.lifecycle.submit(batch_id))

    @app.post("/api/private-settlements/indexer/sync")
    def sync_indexer():
        return jsonify(service.lifecycle.sync_indexer())

    @app.get("/api/private-settlements/history/<owner>")
    def owner_history(owner):
        if not Web3.is_address(owner):
            return jsonify({"errorCode": "HISTORY_OWNER_INVALID", "stage": "history", "retryable": False}), 400
        return jsonify(service.lifecycle.history(Web3.to_checksum_address(owner)))

    return app


def main() -> None:
    logging.basicConfig(level=os.getenv("PRIVATE_SETTLEMENT_LOG_LEVEL", "INFO"))
    app = create_app()
    app.run(host=os.getenv("PRIVATE_SETTLEMENT_BIND_HOST", "127.0.0.1"), port=int(os.getenv("PRIVATE_SETTLEMENT_PORT", "5080")), debug=False)
