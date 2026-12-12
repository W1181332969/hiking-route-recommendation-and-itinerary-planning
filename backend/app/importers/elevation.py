"""Estimate route ascent from a local digital elevation raster."""

from pathlib import Path
from statistics import median

import rasterio
from rasterio.warp import transform

from app.domain.route import Point, Route, RouteSegment
from .osm import _length_meters


def _sample_points(geometry: list[Point], interval_meters: float = 30.0) -> list[Point]:
    points = [geometry[0]]
    remaining = interval_meters
    for start, end in zip(geometry, geometry[1:]):
        length = _length_meters((start, end), rounded=False)
        offset = remaining
        while offset < length:
            fraction = offset / length
            points.append(Point(
                latitude=start.latitude + (end.latitude - start.latitude) * fraction,
                longitude=start.longitude + (end.longitude - start.longitude) * fraction,
            ))
            offset += interval_meters
        remaining = offset - length
    if geometry[-1] != points[-1]:
        points.append(geometry[-1])
    return points


def _smoothed_ascent(values: list[float]) -> int:
    # A three-point median reduces single-cell surface spikes from the DEM.
    smooth = [values[0]]
    smooth.extend(median(values[index - 1:index + 2]) for index in range(1, len(values) - 1))
    smooth.append(values[-1])
    return round(sum(max(0, end - start) for start, end in zip(smooth, smooth[1:])))


def with_elevation(routes: list[Route], path: Path, source_url: str) -> list[Route]:
    with rasterio.open(path) as raster:
        def enrich(segment: RouteSegment) -> RouteSegment:
            if not segment.geometry:
                return segment
            points = _sample_points(segment.geometry)
            xs, ys = transform(
                "EPSG:4326", raster.crs,
                [point.longitude for point in points], [point.latitude for point in points],
            )
            values = list(raster.sample(zip(xs, ys), masked=True))
            if any(value.mask.any() for value in values):
                raise ValueError("高程瓦片缺少部分线路的有效采样数据。")
            ascent = _smoothed_ascent([float(value[0]) for value in values])
            return segment.model_copy(update={"ascent_meters": ascent})

        return [
            Route.model_validate({
                **route.model_dump(mode="json"),
                "segments": [enrich(segment).model_dump(mode="json") for segment in route.segments],
                "source_references": [*route.source_references, source_url],
            })
            for route in routes
        ]
