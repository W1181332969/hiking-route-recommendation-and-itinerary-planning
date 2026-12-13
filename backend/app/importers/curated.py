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
    for route in pack["routes"]:
        for segment in route["segments"]:
            try:
                segment["geometry"] = [points[node] for node in segment["osm_node_ids"]]
            except KeyError as error:
                raise ValueError(f"压缩路线包缺少坐标或节点资料：{error}") from error
    return adapter.validate_python(pack["routes"])
