"""Thread-safe, single-process resource accounting for the P2-B1 sandbox."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from threading import RLock

from pydantic import Field, model_validator

from .digest import engineering_digest
from .models import ClosedModel, ZERO, strict_decimal
from .protocol import (
    DelegationMandateV1,
    IntentReservationRequest,
    canonical_reservation_bytes,
    mandate_digest,
)


class LedgerError(ValueError):
    code = "LEDGER_ERROR"

    def __init__(self, message: str | None = None):
        super().__init__(message or self.code)


class LedgerConflictError(LedgerError):
    code = "LEDGER_VERSION_MISMATCH"


class InsufficientAvailableQuantity(LedgerError):
    code = "INSUFFICIENT_AVAILABLE_QUANTITY"


class NonceReplayError(LedgerError):
    code = "NONCE_REPLAY"


class ReservationConflictError(LedgerError):
    code = "RESERVATION_ID_CONFLICT"


class InvalidLedgerTransition(LedgerError):
    code = "INVALID_LEDGER_TRANSITION"


class ReservationState(str, Enum):
    RESERVED = "RESERVED"
    ALLOCATED_PENDING_SETTLEMENT = "ALLOCATED_PENDING_SETTLEMENT"
    CONSUMED = "CONSUMED"
    RELEASED = "RELEASED"
    EXPIRED = "EXPIRED"


TERMINAL_STATES = {
    ReservationState.CONSUMED,
    ReservationState.RELEASED,
    ReservationState.EXPIRED,
}


class ResourceReservation(ClosedModel):
    reservation_id: str
    mandate_id: str
    proposal_id: str
    round_id: str
    request_digest: str
    quantity: Decimal
    reserved_quantity: Decimal
    allocated_quantity: Decimal
    consumed_quantity: Decimal
    state: ReservationState
    external_residual_pending: bool = False
    expires_at: int
    created_version: int = Field(ge=1)
    updated_version: int = Field(ge=1)

    @model_validator(mode="after")
    def quantities_are_conserved(self) -> "ResourceReservation":
        values = (self.quantity, self.reserved_quantity, self.allocated_quantity,
                  self.consumed_quantity)
        if min(values) < ZERO:
            raise ValueError("reservation quantities must not be negative")
        if self.reserved_quantity + self.allocated_quantity + self.consumed_quantity > self.quantity:
            raise ValueError("reservation quantity accounting exceeded")
        if self.state == ReservationState.RESERVED and (
            self.reserved_quantity <= ZERO or self.allocated_quantity != ZERO
        ):
            raise ValueError("RESERVED state requires only reserved live quantity")
        if self.state == ReservationState.ALLOCATED_PENDING_SETTLEMENT and self.allocated_quantity <= ZERO:
            raise ValueError("ALLOCATED_PENDING_SETTLEMENT requires allocated quantity")
        if self.state == ReservationState.CONSUMED and (
            self.reserved_quantity != ZERO
            or self.allocated_quantity != ZERO
            or self.consumed_quantity <= ZERO
        ):
            raise ValueError("CONSUMED state must be terminal")
        if self.state in {ReservationState.RELEASED, ReservationState.EXPIRED} and (
            self.reserved_quantity != ZERO or self.allocated_quantity != ZERO
        ):
            raise ValueError("released or expired reservation cannot retain live quantity")
        if self.external_residual_pending and (
            self.state != ReservationState.ALLOCATED_PENDING_SETTLEMENT
            or self.reserved_quantity <= ZERO
        ):
            raise ValueError("external residual must remain reserved beside an allocation")
        return self


class LedgerSnapshot(ClosedModel):
    mandate_id: str
    mandate_digest: str
    version: int = Field(ge=0)
    total_authorized: Decimal
    available: Decimal
    reserved: Decimal
    allocated: Decimal
    consumed: Decimal
    invariant_holds: bool
    reservations: tuple[ResourceReservation, ...]


@dataclass(slots=True)
class _Account:
    mandate: DelegationMandateV1
    version: int
    available: Decimal
    reservations: dict[str, ResourceReservation] = field(default_factory=dict)
    proposal_nonces: set[str] = field(default_factory=set)
    round_nonces: set[tuple[str, str]] = field(default_factory=set)
    active_rounds: dict[str, str] = field(default_factory=dict)


def _request_digest(request: IntentReservationRequest) -> str:
    return engineering_digest({"canonical_request": canonical_reservation_bytes(request).decode("ascii")})


def _quantity(value: object, *, field_name: str = "quantity") -> Decimal:
    return strict_decimal(value, field=field_name, positive=True)


class InMemoryResourceLedger:
    """Atomic and thread-safe only within one Python process."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._accounts: dict[str, _Account] = {}
        self._reservation_index: dict[str, str] = {}

    def register_mandate(self, mandate: DelegationMandateV1) -> LedgerSnapshot:
        with self._lock:
            if mandate.mandate_id in self._accounts:
                raise ReservationConflictError("DUPLICATE_MANDATE_ID")
            self._accounts[mandate.mandate_id] = _Account(
                mandate=mandate,
                version=0,
                available=mandate.max_total_quantity,
            )
            return self._snapshot_unlocked(mandate.mandate_id)

    def reserve(self, request: IntentReservationRequest, *, now: int) -> ResourceReservation:
        if isinstance(now, bool) or not isinstance(now, int) or now < 0:
            raise LedgerError("now must be an explicit non-negative integer timestamp")
        request_hash = _request_digest(request)
        with self._lock:
            existing_mandate_id = self._reservation_index.get(request.reservation_id)
            if existing_mandate_id is not None:
                existing = self._accounts[existing_mandate_id].reservations[request.reservation_id]
                if existing.request_digest != request_hash:
                    raise ReservationConflictError()
                return existing

            account = self._account(request.mandate_id)
            mandate = account.mandate
            self._check_version(account, request.expected_ledger_version)
            mismatches = {
                "PRINCIPAL_MISMATCH": request.principal_id == mandate.principal_id,
                "AGENT_MISMATCH": request.agent_id == mandate.authorized_agent_id,
                "ASSET_MISMATCH": request.asset == mandate.asset,
                "SIDE_MISMATCH": request.side == mandate.side,
            }
            failed = [code for code, valid in mismatches.items() if not valid]
            if failed:
                raise LedgerError(",".join(failed))
            if not mandate.valid_from <= now < mandate.expires_at:
                raise LedgerError("MANDATE_NOT_ACTIVE")
            if request.expires_at <= now or request.expires_at > mandate.expires_at:
                raise LedgerError("RESERVATION_EXPIRY_OUTSIDE_MANDATE")
            if request.quantity < mandate.min_fill_quantity:
                raise LedgerError("MIN_FILL_NOT_MET")
            if mandate.fill_policy == "FILL_OR_KILL" and request.quantity != mandate.max_total_quantity:
                raise LedgerError("FILL_OR_KILL_QUANTITY_MISMATCH")
            if request.proposal_nonce in account.proposal_nonces:
                raise NonceReplayError("PROPOSAL_NONCE_REPLAY")
            round_nonce_key = (request.round_id, request.round_nonce)
            if round_nonce_key in account.round_nonces:
                raise NonceReplayError("ROUND_NONCE_REPLAY")
            if request.round_id in account.active_rounds:
                raise LedgerError("ACTIVE_PROPOSAL_ALREADY_EXISTS_FOR_ROUND")
            if request.quantity > account.available:
                raise InsufficientAvailableQuantity()

            new_version = account.version + 1
            reservation = ResourceReservation(
                reservation_id=request.reservation_id,
                mandate_id=request.mandate_id,
                proposal_id=request.proposal_id,
                round_id=request.round_id,
                request_digest=request_hash,
                quantity=request.quantity,
                reserved_quantity=request.quantity,
                allocated_quantity=ZERO,
                consumed_quantity=ZERO,
                state=ReservationState.RESERVED,
                expires_at=request.expires_at,
                created_version=new_version,
                updated_version=new_version,
            )
            new_available = account.available - request.quantity
            if new_available < ZERO:
                raise InsufficientAvailableQuantity()

            account.available = new_available
            account.reservations[request.reservation_id] = reservation
            account.proposal_nonces.add(request.proposal_nonce)
            account.round_nonces.add(round_nonce_key)
            account.active_rounds[request.round_id] = request.reservation_id
            account.version = new_version
            self._reservation_index[request.reservation_id] = request.mandate_id
            self._assert_invariant(account)
            return reservation

    def allocate(
        self,
        reservation_id: str,
        quantity: object,
        *,
        expected_version: int,
        external_residual_pending: bool = False,
    ) -> ResourceReservation:
        amount = _quantity(quantity)
        with self._lock:
            account, reservation = self._reservation(reservation_id)
            self._check_version(account, expected_version)
            if reservation.state in TERMINAL_STATES or reservation.reserved_quantity < amount:
                raise InvalidLedgerTransition("quantity cannot be allocated from this reservation")
            remaining = reservation.reserved_quantity - amount
            if external_residual_pending and remaining <= ZERO:
                raise InvalidLedgerTransition("external residual marker requires reserved quantity")
            updated = self._updated_reservation(
                reservation,
                version=account.version + 1,
                reserved_quantity=remaining,
                allocated_quantity=reservation.allocated_quantity + amount,
                state=ReservationState.ALLOCATED_PENDING_SETTLEMENT,
                external_residual_pending=external_residual_pending,
            )
            self._commit_reservation(account, updated)
            return updated

    def consume(
        self, reservation_id: str, quantity: object, *, expected_version: int,
    ) -> ResourceReservation:
        amount = _quantity(quantity)
        with self._lock:
            account, reservation = self._reservation(reservation_id)
            self._check_version(account, expected_version)
            if reservation.state != ReservationState.ALLOCATED_PENDING_SETTLEMENT:
                raise InvalidLedgerTransition("consume requires allocated pending settlement")
            if reservation.reserved_quantity != ZERO:
                raise InvalidLedgerTransition("consume requires no reserved residual")
            if amount > reservation.allocated_quantity:
                raise InvalidLedgerTransition("consume exceeds allocated quantity")
            allocated = reservation.allocated_quantity - amount
            state = (
                ReservationState.CONSUMED
                if allocated == ZERO else ReservationState.ALLOCATED_PENDING_SETTLEMENT
            )
            updated = self._updated_reservation(
                reservation,
                version=account.version + 1,
                allocated_quantity=allocated,
                consumed_quantity=reservation.consumed_quantity + amount,
                state=state,
                external_residual_pending=False,
            )
            self._commit_reservation(account, updated)
            if state == ReservationState.CONSUMED:
                self._deactivate(account, updated)
            return updated

    def release(self, reservation_id: str, *, expected_version: int) -> ResourceReservation:
        with self._lock:
            account, reservation = self._reservation(reservation_id)
            self._check_version(account, expected_version)
            if reservation.state != ReservationState.RESERVED:
                raise InvalidLedgerTransition("release requires a purely reserved quantity")
            released = reservation.reserved_quantity
            updated = self._updated_reservation(
                reservation,
                version=account.version + 1,
                reserved_quantity=ZERO,
                state=ReservationState.RELEASED,
                external_residual_pending=False,
            )
            account.available += released
            self._commit_reservation(account, updated)
            self._deactivate(account, updated)
            return updated

    def release_residual(
        self, reservation_id: str, *, expected_version: int,
    ) -> ResourceReservation:
        """Release only the still-reserved residual beside a pending allocation."""
        with self._lock:
            account, reservation = self._reservation(reservation_id)
            self._check_version(account, expected_version)
            if (
                reservation.state != ReservationState.ALLOCATED_PENDING_SETTLEMENT
                or reservation.reserved_quantity <= ZERO
            ):
                raise InvalidLedgerTransition(
                    "release_residual requires allocated and reserved quantities"
                )
            released = reservation.reserved_quantity
            updated = self._updated_reservation(
                reservation,
                version=account.version + 1,
                reserved_quantity=ZERO,
                external_residual_pending=False,
            )
            account.available += released
            self._commit_reservation(account, updated)
            return updated

    def abort_bundle(
        self,
        reservation_ids: tuple[str, ...],
        *,
        expected_versions: dict[str, int],
    ) -> tuple[ResourceReservation, ...]:
        """Atomically release an unconsumed reservation bundle in this process."""
        if not reservation_ids or len(set(reservation_ids)) != len(reservation_ids):
            raise InvalidLedgerTransition("bundle reservation IDs must be unique and non-empty")
        with self._lock:
            prepared: list[tuple[_Account, ResourceReservation, Decimal]] = []
            for reservation_id in reservation_ids:
                account, reservation = self._reservation(reservation_id)
                try:
                    expected = expected_versions[reservation.mandate_id]
                except KeyError as exc:
                    raise LedgerConflictError("missing expected version for bundle mandate") from exc
                self._check_version(account, expected)
                if reservation.state not in {
                    ReservationState.RESERVED,
                    ReservationState.ALLOCATED_PENDING_SETTLEMENT,
                } or reservation.consumed_quantity != ZERO:
                    raise InvalidLedgerTransition("bundle contains a non-releasable reservation")
                live = reservation.reserved_quantity + reservation.allocated_quantity
                if live <= ZERO:
                    raise InvalidLedgerTransition("bundle reservation has no live quantity")
                updated = self._updated_reservation(
                    reservation,
                    version=account.version + 1,
                    reserved_quantity=ZERO,
                    allocated_quantity=ZERO,
                    state=ReservationState.RELEASED,
                    external_residual_pending=False,
                )
                prepared.append((account, updated, live))

            # All accounts, versions and transitions are validated before any write.
            for account, updated, live in prepared:
                account.available += live
                account.reservations[updated.reservation_id] = updated
                account.version = updated.updated_version
                self._deactivate(account, updated)
            for account, _, _ in prepared:
                self._assert_invariant(account)
            return tuple(updated for _, updated, _ in prepared)

    def expire(
        self, reservation_id: str, *, now: int, expected_version: int,
    ) -> ResourceReservation:
        if isinstance(now, bool) or not isinstance(now, int) or now < 0:
            raise LedgerError("now must be an explicit non-negative integer timestamp")
        with self._lock:
            account, reservation = self._reservation(reservation_id)
            self._check_version(account, expected_version)
            if reservation.state != ReservationState.RESERVED:
                raise InvalidLedgerTransition("expire requires a purely reserved quantity")
            if now < reservation.expires_at:
                raise InvalidLedgerTransition("reservation has not expired")
            expired = reservation.reserved_quantity
            updated = self._updated_reservation(
                reservation,
                version=account.version + 1,
                reserved_quantity=ZERO,
                state=ReservationState.EXPIRED,
                external_residual_pending=False,
            )
            account.available += expired
            self._commit_reservation(account, updated)
            self._deactivate(account, updated)
            return updated

    def snapshot(self, mandate_id: str) -> LedgerSnapshot:
        with self._lock:
            return self._snapshot_unlocked(mandate_id)

    def has_mandate(self, mandate_id: str) -> bool:
        with self._lock:
            return mandate_id in self._accounts

    def get_reservation(self, reservation_id: str) -> ResourceReservation:
        with self._lock:
            return self._reservation(reservation_id)[1]

    def _account(self, mandate_id: str) -> _Account:
        try:
            return self._accounts[mandate_id]
        except KeyError as exc:
            raise LedgerError("MANDATE_NOT_REGISTERED") from exc

    def _reservation(self, reservation_id: str) -> tuple[_Account, ResourceReservation]:
        try:
            mandate_id = self._reservation_index[reservation_id]
            account = self._accounts[mandate_id]
            return account, account.reservations[reservation_id]
        except KeyError as exc:
            raise LedgerError("RESERVATION_NOT_FOUND") from exc

    @staticmethod
    def _check_version(account: _Account, expected_version: int) -> None:
        if isinstance(expected_version, bool) or expected_version != account.version:
            raise LedgerConflictError(
                f"{LedgerConflictError.code}: expected {expected_version}, current {account.version}"
            )

    @staticmethod
    def _updated_reservation(
        reservation: ResourceReservation, *, version: int, **changes,
    ) -> ResourceReservation:
        raw = reservation.model_dump(mode="python")
        raw.update(changes)
        raw["updated_version"] = version
        return ResourceReservation.model_validate(raw)

    def _commit_reservation(self, account: _Account, reservation: ResourceReservation) -> None:
        account.reservations[reservation.reservation_id] = reservation
        account.version = reservation.updated_version
        self._assert_invariant(account)

    @staticmethod
    def _deactivate(account: _Account, reservation: ResourceReservation) -> None:
        if account.active_rounds.get(reservation.round_id) == reservation.reservation_id:
            del account.active_rounds[reservation.round_id]

    def _snapshot_unlocked(self, mandate_id: str) -> LedgerSnapshot:
        account = self._account(mandate_id)
        reservations = tuple(
            account.reservations[key] for key in sorted(account.reservations)
        )
        reserved = sum((item.reserved_quantity for item in reservations), ZERO)
        allocated = sum((item.allocated_quantity for item in reservations), ZERO)
        consumed = sum((item.consumed_quantity for item in reservations), ZERO)
        holds = (
            min(account.available, reserved, allocated, consumed) >= ZERO
            and account.mandate.max_total_quantity
            == account.available + reserved + allocated + consumed
            and reserved + allocated + consumed <= account.mandate.max_total_quantity
        )
        return LedgerSnapshot(
            mandate_id=mandate_id,
            mandate_digest=mandate_digest(account.mandate),
            version=account.version,
            total_authorized=account.mandate.max_total_quantity,
            available=account.available,
            reserved=reserved,
            allocated=allocated,
            consumed=consumed,
            invariant_holds=holds,
            reservations=reservations,
        )

    def _assert_invariant(self, account: _Account) -> None:
        snapshot = self._snapshot_unlocked(account.mandate.mandate_id)
        if not snapshot.invariant_holds:
            raise AssertionError("resource ledger conservation invariant violated")
