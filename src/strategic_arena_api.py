"""Typed HTTP boundary for the read-only P2-C strategic arena."""

from fastapi import APIRouter, Depends

from src.auth import require_operator
from src.strategic_coordination.arena import (
    StrategicArenaRequest,
    StrategicArenaResponse,
    build_strategic_arena,
)


router = APIRouter(prefix="/api/strategic", tags=["innovatex-p2c"])


@router.post("/arena", response_model=StrategicArenaResponse)
def strategic_arena(
    request: StrategicArenaRequest,
    _operator: str = Depends(require_operator),
) -> StrategicArenaResponse:
    return build_strategic_arena(request)
