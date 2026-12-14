from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from app.domain.planner import CampAlternative, Day, Preferences

from app.domain.route import EndpointPair, Point, RouteId, WeatherDay, WeatherPoint


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CampChange(Input):
    day_index: int = Field(ge=0, le=5)
    node_index: int = Field(gt=0)


class PlanRequest(Input):
    route_id: RouteId
    preferences: Preferences
    camp_changes: list[CampChange] = Field(default_factory=list, max_length=50)


class SaveRequest(PlanRequest):
    request_id: UUID | None = None


class RouteCandidateDisplay(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: RouteId
    name: str
    surface: str
    source_kind: Literal["demo", "published", "osm"]
    is_catalog_segment: bool = False
    endpoint_pair: EndpointPair | None = None
    weather_point: WeatherPoint | None


class RouteDisplay(RouteCandidateDisplay):
    source_url: HttpUrl | None
    landmarks: list[str]
    demo_forecast: list[WeatherDay]

    class Node(BaseModel):
        model_config = ConfigDict(from_attributes=True)
        name: str

    nodes: list[Node]


class Plan(BaseModel):
    route: RouteDisplay
    route_id: RouteId
    route_name: str
    preferences: Preferences
    days: tuple[Day, ...]
    alternatives: list[list[CampAlternative]]
    total_distance_meters: int
    peak_minutes: int
    estimated_without_full_ascent: bool
    time_limit_unconfirmed: bool = False
    completed_before: bool
    score: float
    road_notices: list["RoadNotice"] = Field(default_factory=list)
    closed: bool = False


class PlanCandidate(BaseModel):
    route: RouteCandidateDisplay
    total_distance_meters: int
    ascent_meters: int | None
    peak_minutes: int
    estimate_bases: list[str]
    time_limit_unconfirmed: bool
    completed_before: bool
    score: float = Field(exclude=True)
    notice_ids: list[str]


class RecommendationDiagnostics(BaseModel):
    candidates: int = 0
    insufficient_overnights: int = 0
    over_limit: int = 0
    multi_day_only: int = 0
    closed: int = 0
    supported_days: list[int] = Field(default_factory=list)


class RecommendationDayGroup(BaseModel):
    days: int
    plans: list[Plan | PlanCandidate]


class RecommendationResult(BaseModel):
    plans: list[Plan | PlanCandidate]
    diagnostics: RecommendationDiagnostics
    closed_plans: list[Plan | PlanCandidate] = Field(default_factory=list)
    notice_catalog: dict[str, "RoadNotice"] | None = None
    fallback_from_days: int | None = None
    requested_diagnostics: RecommendationDiagnostics | None = None
    alternative_day_groups: list[RecommendationDayGroup] = Field(default_factory=list)


class EndpointAvailability(BaseModel):
    start_id: RouteId
    end_id: RouteId
    start_name: str
    end_name: str
    options: int


class SavedItinerary(BaseModel):
    id: str
    revision: int
    completed: bool
    plan: Plan


class SavedPreviewRequest(Input):
    revision: int = Field(ge=1)
    camp_changes: list[CampChange] = Field(min_length=1, max_length=50)


class TrackSection(Input):
    track_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    segment_index: int = Field(ge=0)
    start_edge: int = Field(ge=0)
    end_edge: int = Field(gt=0)


class RerouteRequest(Input):
    route_id: RouteId
    preferences: Preferences
    section: TrackSection


class SavedRerouteRequest(Input):
    revision: int = Field(ge=1)
    section: TrackSection


class RouteReplacement(Input):
    route_id: RouteId
    section: TrackSection


FeedbackKind = Literal["closure", "construction", "track_error", "other"]
FeedbackStatus = Literal["pending", "approved", "rejected", "revoked"]


class RouteFeedbackRequest(Input):
    request_id: UUID
    route_id: RouteId
    itinerary_id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    section: TrackSection
    kind: FeedbackKind
    note: str = Field(default="", max_length=500)


class RouteFeedbackReceipt(BaseModel):
    id: str
    status: FeedbackStatus
    created_at: datetime


class ReviewDecision(Input):
    revision: int = Field(ge=1)
    action: Literal["approve", "reject", "revoke"]
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")
    evidence_url: HttpUrl | None = None
    valid_through: date | None = None

    @model_validator(mode="after")
    def validate_publication(self) -> "ReviewDecision":
        if self.action == "approve" and self.valid_through is None:
            raise ValueError("发布需填写有效期截至日期。")
        if self.action != "approve" and (self.valid_through is not None or self.evidence_url is not None):
            raise ValueError("失效日期和证据链接只在发布时填写。")
        return self


class ReviewEvent(BaseModel):
    action: Literal["approve", "reject", "revoke"]
    reason: str
    reviewed_at: datetime
    evidence_url: HttpUrl | None = None
    valid_through: date | None = None


class ReviewEntry(RouteFeedbackReceipt):
    route_id: RouteId
    route_name: str
    revision: int
    kind: FeedbackKind
    note: str
    geometry: list[Point]
    valid_from: date | None
    valid_through: date | None
    expired: bool
    audit: list[ReviewEvent]


class RoadNotice(BaseModel):
    id: str
    kind: FeedbackKind
    summary: str
    evidence_url: HttpUrl | None = None
    geometry: list[Point] = Field(default_factory=list)
    valid_from: date
    valid_through: date


class ItineraryUpdate(Input):
    revision: int = Field(ge=1)
    camp_change: CampChange | None = None
    camp_changes: list[CampChange] = Field(default_factory=list, max_length=50)
    completed: bool | None = None
    replacement: RouteReplacement | None = None

    @model_validator(mode="after")
    def has_changes(self) -> "ItineraryUpdate":
        if self.camp_change is not None and self.camp_changes:
            raise ValueError("请选择一种营地调整提交方式。")
        if self.replacement is not None and (self.camp_change is not None or self.camp_changes or self.completed is not None):
            raise ValueError("请单独提交替代路线。")
        if self.camp_change is None and not self.camp_changes and self.completed is None and self.replacement is None:
            raise ValueError("至少提供一项要更新的内容。")
        return self
