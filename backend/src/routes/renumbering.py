from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from src.enums import Role
from src.security import current_user, require
from src.services import renumbering


class RenumberingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    previous_identifier: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    current_identifier: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    effective_at: datetime | None = None
    note: str = Field(default="", max_length=600)


router = APIRouter(prefix="/renumbering", tags=["Plate renumbering"])


@router.post("/events", status_code=201)
def register_event(data: RenumberingInput, user=Depends(require(Role.REVIEWER))):
    return renumbering.register(data, user["id"])


@router.get("/events")
def list_events(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    _user=Depends(current_user),
):
    return renumbering.list_mapping(limit)
