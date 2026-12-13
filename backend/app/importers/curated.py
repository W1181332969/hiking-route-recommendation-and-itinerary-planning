import gzip
import json
from pathlib import Path

from pydantic import TypeAdapter

from app.domain.route import Route


def load_curated(path: Path) -> list[Route]:
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    adapter = TypeAdapter(list[Route])
    if not data.lstrip().startswith(b"{"):
        return adapter.validate_json(data)
    pack = json.loads(data)
    if not isinstance(pack.get("points"), list) or not isinstance(pack.get("routes"), list):
        raise ValueError("压缩路线包需要 points 和 routes 数组。")
    points = {node: {"latitude": latitude, "longitude": longitude} for node, latitude, longitude in pack["points"]}
    if len(points) != len(pack["points"]):
        raise ValueError("压缩路线包包含重复的 OSM 节点。")
    tracks = [
        ([node for node, _ in track], [{"latitude": lat, "longitude": lon} for _, (lat, lon) in track])
        for track in pack.get("tracks", [])
    ]
    for route in pack["routes"]:
        for segment in route["segments"]:
            if "track_ref" in segment:
                reference = segment.pop("track_ref")
                if type(reference) is not int or not 0 <= reference < len(tracks):
                    raise ValueError("压缩路线包包含无效的轨迹引用。")
                segment["osm_node_ids"], segment["geometry"] = tracks[reference]
                continue
            if "geometry" in segment:
                continue
            try:
                segment["geometry"] = [points[node] for node in segment["osm_node_ids"]]
            except KeyError as error:
                raise ValueError(f"压缩路线包缺少坐标或节点资料：{error}") from error
    return adapter.validate_python(pack["routes"])
