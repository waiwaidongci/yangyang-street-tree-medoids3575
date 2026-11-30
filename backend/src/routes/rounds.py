from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from src.enums import Role
from src.security import current_user, require
from src.services import rounds


class RoundInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capacity: int = Field(ge=0, le=500)


class ClaimInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    observation_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")


class ReadbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference_basin_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    retained_depth_30min_mm: float = Field(ge=0, le=350)


router = APIRouter(tags=["Patrol rounds"])


@router.get("/runs/{run_id}/dispatch-holds")
def holds(
    run_id: UUID,
    _user=Depends(current_user),
):
    return {"run_id": run_id, "holds": rounds.holds_for_run(run_id)}


@router.post("/runs/{run_id}/patrol-rounds", status_code=201)
def create_round(
    run_id: UUID,
    data: RoundInput,
    user=Depends(require(Role.ANALYST)),
):
    return rounds.create_round(run_id, data.capacity, user["id"])


@router.get("/runs/{run_id}/patrol-rounds")
def list_rounds(run_id: UUID, _user=Depends(current_user)):
    return rounds.list_rounds(run_id)


@router.post("/patrol-rounds/{round_id}/claims", status_code=201)
def claim(
    round_id: UUID,
    data: ClaimInput,
    user=Depends(require(Role.ANALYST)),
):
    return rounds.claim(round_id, data.observation_id, user["id"])


@router.get("/patrol-rounds/{round_id}/claims")
def list_claims(round_id: UUID, _user=Depends(current_user)):
    return rounds.claims(round_id)


@router.put("/patrol-rounds/{round_id}/claims/{observation_id}/readback")
def readback(
    round_id: UUID,
    observation_id: str,
    data: ReadbackInput,
    user=Depends(require(Role.ANALYST)),
):
    return rounds.readback(round_id, observation_id, data, user["id"])
