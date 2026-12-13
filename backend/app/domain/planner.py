"""Plan contiguous days with the original browser rules and canonical route data."""

from dataclasses import dataclass
from datetime import date
from math import ceil
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .route import Route, Text


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region: Text
    date: date
    days: int = Field(ge=1, le=7)
    mode: Literal["light", "heavy"]
    unit: Literal["hours", "km"]
    limit: float = Field(gt=0, allow_inf_nan=False)
    novice: bool = True

    @model_validator(mode="after")
    def validate_limit(self) -> "Preferences":
        max_limit = 24 if self.unit == "hours" else 100
        if not 0.5 <= self.limit <= max_limit:
            raise ValueError("每日上限须在 0.5–24 小时或 0.5–100 公里之间。")
        if self.date.toordinal() + self.days - 1 > date.max.toordinal():
            raise ValueError("行程结束日期超出可用范围。")
        return self


@dataclass(frozen=True)
class Day:
    start_index: int
    end_index: int
    start: str
    end: str
    distance_meters: int
    ascent_meters: int | None
    estimated_minutes: int
    night: str | None = None
    rough: bool = False
    uses_reference_time: bool = False
    estimate_basis: Literal["elevation", "public_reference", "partial_elevation", "distance_only", "legacy"] = "legacy"

    @property
    def time_unconfirmed(self) -> bool:
        return self.estimate_basis in {"partial_elevation", "distance_only"}


@dataclass(frozen=True)
class CampAlternative:
    node_index: int
    name: str
    today: Day
    tomorrow: Day


class ItineraryPlanner:
    def __init__(self, route: Route, preferences: Preferences, blocked: dict[int, set[int]] | None = None):
        self.route = route
        self.preferences = preferences
        self.blocked = blocked or {}

    def available(self, day_index: int, day: Day) -> bool:
        blocked = self.blocked.get(day_index)
        return blocked is None or blocked.isdisjoint(range(day.start_index, day.end_index))

    def overnight(self, node_index: int) -> str | None:
        kind = "camp" if self.preferences.mode == "heavy" else "lodging"
        for option in self.route.nodes[node_index].overnight:
            if option.kind == kind and (option.verified or self.route.source_kind == "demo"):
                return option.name
        return None

    def summarize(self, start: int, end: int, night: str | None = None) -> Day:
        spans = self.route.segments[start:end]
        distance = sum(span.distance_meters for span in spans)
        known = [span.ascent_meters for span in spans if span.ascent_meters is not None]
        ascent = sum(known) if len(known) == len(spans) else None
        speed = 3 if self.preferences.novice else 4.2
        load = 1.18 if self.preferences.mode == "heavy" else 1
        rough = any(span.rough for span in spans)
        surface = 1.12 if rough else 1
        movement = [
            (span.distance_meters / 1000 / speed + (span.ascent_meters or 0) / 500) * load * surface * 60
            for span in spans
        ]
        baseline = sum(movement) + 12
        has_reference = any(span.reference_minutes is not None for span in spans)
        if has_reference:
            # A reference occupies its own segment; add the estimated time for the other segments.
            reference_floor = sum(
                max(span.reference_minutes or 0, estimate)
                for span, estimate in zip(spans, movement, strict=True)
            )
            if not all(span.reference_minutes is not None for span in spans):
                reference_floor += 12
        else:
            reference_floor = 0
        minutes = ceil(max(baseline, reference_floor) / 5) * 5
        missing = any(span.ascent_meters is None and span.reference_minutes is None for span in spans)
        if missing:
            basis = "partial_elevation" if known or has_reference else "distance_only"
        elif has_reference and (ascent is None or reference_floor > ceil(baseline / 5) * 5):
            basis = "public_reference"
        else:
            basis = "elevation"
        return Day(
            start, end, self.route.nodes[start].name, self.route.nodes[end].name,
            distance, ascent, minutes, night, rough, basis == "public_reference", basis,
        )

    def within_limit(self, day: Day) -> bool:
        if self.preferences.unit == "hours":
            return day.estimated_minutes <= self.preferences.limit * 60
        return day.distance_meters <= self.preferences.limit * 1000

    def plan(self) -> tuple[Day, ...] | None:
        if self.route.region != self.preferences.region or self.preferences.days < self.route.minimum_days:
            return None
        terminal = len(self.route.nodes) - 1
        nights = {index: self.overnight(index) for index in range(1, terminal)}
        stops = [index for index, night in nights.items() if night]
        if self.preferences.days - 1 > len(stops):
            return None

        # Keep the shortest suffix for each peak. A larger prefix peak can
        # dominate a suffix peak, so keeping only the lowest suffix score loses plans.
        states: dict[int, dict[int, tuple[int, tuple[Day, ...]]]] = {terminal: {0: (0, ())}}
        for remaining in range(1, self.preferences.days + 1):
            next_states = {}
            starts = [0] if remaining == self.preferences.days else stops
            for start in starts:
                by_peak = {}
                for end, suffixes in states.items():
                    if end <= start:
                        continue
                    day = self.summarize(start, end, nights.get(end))
                    day_index = self.preferences.days - remaining
                    if not self.within_limit(day) or not self.available(day_index, day):
                        continue
                    for peak, (total, trail) in suffixes.items():
                        new_peak = max(peak, day.estimated_minutes)
                        new_total = total + day.estimated_minutes
                        if new_peak not in by_peak or new_total < by_peak[new_peak][0]:
                            by_peak[new_peak] = (new_total, (day, *trail))
                if by_peak:
                    next_states[start] = by_peak
            states = next_states
        choices = states.get(0)
        if not choices:
            return None
        return min(
            choices.items(),
            key=lambda entry: (
                entry[0] * 100 + entry[1][0],
                tuple(day.end_index for day in entry[1][1]),
            ),
        )[1][1]

    def alternatives(self, trail: tuple[Day, ...], day_index: int) -> list[CampAlternative]:
        if self.preferences.mode != "heavy" or day_index < 0 or day_index >= len(trail) - 1:
            return []
        today, tomorrow = trail[day_index : day_index + 2]
        choices = []
        for index in range(today.start_index + 1, tomorrow.end_index):
            name = self.overnight(index)
            if index == today.end_index or not name:
                continue
            first = self.summarize(today.start_index, index, name)
            second = self.summarize(index, tomorrow.end_index, tomorrow.night)
            if (self.within_limit(first) and self.within_limit(second)
                    and self.available(day_index, first) and self.available(day_index + 1, second)):
                choices.append(CampAlternative(index, name, first, second))
        return choices

    def change_camp(self, trail: tuple[Day, ...], day_index: int, node_index: int) -> tuple[Day, ...]:
        for option in self.alternatives(trail, day_index):
            if option.node_index == node_index:
                return trail[:day_index] + (option.today, option.tomorrow) + trail[day_index + 2 :]
        raise ValueError("这个营地不符合当前行程条件。")
