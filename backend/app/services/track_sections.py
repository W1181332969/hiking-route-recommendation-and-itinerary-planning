from dataclasses import dataclass
from functools import lru_cache
import gzip
import hashlib
import json

from app.config import BACKEND_DIR
from app.domain.route import Route
from app.schemas import TrackSection
from .elevation_catalog import geometry_digest

Edge = tuple[int, int]


@lru_cache(maxsize=1)
def _published_node_catalog() -> dict:
    with gzip.open(BACKEND_DIR / "data" / "endpoint_osm_nodes.json.gz", "rt", encoding="utf-8") as source:
        return json.load(source)


def archived_section_nodes(route_id: str, index: int, geometry: list[dict]) -> tuple[int, ...] | None:
    entry = _published_node_catalog().get(route_id, {}).get(str(index))
    if entry and len(geometry) >= 2 and entry[0] == geometry_digest(geometry):
        return tuple(entry[1])
    return None


def edges(nodes: tuple[int, ...]) -> set[Edge]:
    return {(min(first, last), max(first, last)) for first, last in zip(nodes, nodes[1:])}


@dataclass(frozen=True)
class IndexedTrack:
    segments: tuple[tuple[int, ...], ...]
    version: str

    def select(self, section: TrackSection) -> tuple[int, ...]:
        if section.track_version != self.version:
            raise ValueError("路线轨迹已更新，请刷新地图后重新选择路段。")
        if section.segment_index >= len(self.segments):
            raise ValueError("选中的路段不在当前路线内。")
        nodes = self.segments[section.segment_index]
        if section.end_edge <= section.start_edge or section.end_edge >= len(nodes):
            raise ValueError("选中的路段不在当前路线内。")
        return nodes[section.start_edge:section.end_edge + 1]


def indexed_track(route: Route) -> IndexedTrack | None:
    if route.source_kind != "osm":
        return None
    catalog = _published_node_catalog().get(route.id, {})
    segments = []
    signatures = []
    for index, section in enumerate(route.segments):
        if len(section.geometry) < 2:
            return None
        digest = geometry_digest([point.model_dump() for point in section.geometry])
        nodes = section.osm_node_ids
        if not nodes:
            entry = catalog.get(str(index))
            if not entry or entry[0] != digest:
                return None
            nodes = entry[1]
        segments.append(tuple(nodes))
        signatures.append([digest, nodes])
    version = hashlib.sha256(json.dumps(signatures, separators=(",", ":")).encode()).hexdigest()
    return IndexedTrack(tuple(segments), version)


def require_track(route: Route) -> IndexedTrack:
    track = indexed_track(route)
    if track is None:
        raise ValueError("这条路线缺少可核对的路网节点，暂不能指定避让路段。")
    return track
