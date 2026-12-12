from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.planner import CampAlternative, Day, Preferences
from app.domain.route import RouteId


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CampChange(Input):
    day_index: int = Field(ge=0, le=5)
    node_index: int = Field(gt=0)


class PlanRequest(Input):
    route_id: RouteId
    preferences: Preferences
    camp_changes: list[CampChange] = Field(default_factory=list, max_length=50)


class Plan(BaseModel):
    route_id: RouteId
    route_name: str
    preferences: Preferences
    days: tuple[Day, ...]
    alternatives: list[list[CampAlternative]]
    total_distance_meters: int
    peak_minutes: int
    estimated_without_full_ascent: bool
    completed_before: bool
    score: float


class SavedItinerary(BaseModel):
    id: str
    revision: int
    completed: bool
    plan: Plan


class ItineraryUpdate(Input):
    revision: int = Field(ge=1)
    camp_change: CampChange | None = None
    completed: bool | None = None

    @model_validator(mode="after")
    def has_changes(self) -> "ItineraryUpdate":
        if self.camp_change is None and self.completed is None:
            raise ValueError("至少提供一项要更新的内容。")
        return self
