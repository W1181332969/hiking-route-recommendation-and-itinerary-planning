"""Import structured route data or selected OSM ways into the local catalog."""

import argparse
import gzip
import json
from pathlib import Path

from app.config import Settings
from app.importers.curated import load_curated
from app.persistence.database import database_engine, migrate
from app.services.route_import import import_routes, validate_import_batch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="kind", required=True)
    curated = subcommands.add_parser("curated", help="导入统一格式的路线 JSON")
    curated.add_argument("file", type=Path)
    curated.add_argument("--check", action="store_true", help="验证文件和批次编号，不连接数据库")
    osm = subcommands.add_parser("osm", help="从本地 OSM 提取包按清单导入")
    osm.add_argument("file", type=Path)
    osm.add_argument("--manifest", type=Path, required=True)
    network = subcommands.add_parser("osm-network", help="按已核对的节点批量生成步行路线")
    network.add_argument("file", type=Path)
    network.add_argument("--manifest", type=Path, required=True)
    network.add_argument("--export", type=Path, help="导出统一 JSON 供复核")
    network.add_argument("--dem", type=Path, help="本地高程 GeoTIFF")
    network.add_argument("--dem-source", help="随路线保存的高程来源链接")
    alternatives = subcommands.add_parser("osm-alternatives", help="为配置的起终点生成多条步行备选")
    alternatives.add_argument("file", type=Path)
    alternatives.add_argument("--manifest", type=Path, required=True)
    alternatives.add_argument("--export", type=Path, help="导出统一 JSON 或压缩 JSON")
    alternatives.add_argument("--dem", type=Path, help="本地高程 GeoTIFF")
    alternatives.add_argument("--dem-source", help="随路线保存的高程来源链接")
    catalog = subcommands.add_parser("osm-catalog", help="批量提取范围内的步道路段")
    catalog.add_argument("file", type=Path)
    catalog.add_argument("--bounds", type=float, nargs=4, required=True)
    catalog.add_argument("--region", required=True)
    catalog.add_argument("--min-meters", type=int, default=350)
    catalog.add_argument("--weather", type=Path, help="可选区域天气坐标 JSON")
    catalog.add_argument("--export", type=Path, help="导出统一 JSON 供复核")
    candidates = subcommands.add_parser("osm-candidates", help="按坐标范围列出命名道路候选")
    candidates.add_argument("file", type=Path)
    candidates.add_argument("--bounds", type=float, nargs=4, required=True)
    args = parser.parse_args()

    try:
        if args.kind == "curated":
            if not (args.file.name.endswith(".json") or args.file.name.endswith(".json.gz")):
                raise ValueError("整理后的路线文件须为 .json 或 .json.gz。")
            routes = load_curated(args.file)
            if args.check:
                validate_import_batch(routes)
                print(f"已验证 {len(routes)} 条路线的格式和编号。")
                return
        elif args.kind == "osm":
            from app.importers.osm import load_osm

            routes = load_osm(args.file, args.manifest)
        elif args.kind == "osm-network":
            from app.importers.osm_network import load_network_routes

            routes = load_network_routes(args.file, args.manifest)
        elif args.kind == "osm-alternatives":
            from app.importers.osm_alternatives import load_alternatives

            routes = load_alternatives(args.file, args.manifest)
        elif args.kind == "osm-catalog":
            from app.domain.route import WeatherPoint
            from app.importers.osm_catalog import load_catalog

            weather = WeatherPoint.model_validate_json(args.weather.read_bytes()) if args.weather else None
            routes = load_catalog(args.file, tuple(args.bounds), args.region, args.min_meters, weather)
        else:
            from app.importers.osm import discover_ways

            print(json.dumps(discover_ways(args.file, tuple(args.bounds)), ensure_ascii=False, indent=2))
            return

        if getattr(args, "dem", None) is not None:
            from app.importers.elevation import with_elevation

            if not args.dem_source:
                raise ValueError("使用 --dem 时需提供 --dem-source。")
            routes = with_elevation(routes, args.dem, args.dem_source)

        if getattr(args, "export", None) is not None:
            records = [route.model_dump_json(exclude_defaults=True) for route in routes]
            data = ("[\n" + ",\n".join(records) + "\n]\n").encode("utf-8")
            if args.export.suffix == ".gz":
                data = gzip.compress(data, mtime=0)
            args.export.write_bytes(data)
            print(f"已导出 {len(routes)} 条路线。")
            return
        engine = database_engine(Settings.from_environment().database)
        try:
            migrate(engine)
            count = import_routes(engine, routes)
        finally:
            engine.dispose()
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(2, f"导入失败：{error}\n")
    except ModuleNotFoundError as error:
        if error.name not in {"osmium", "rasterio"}:
            raise
        extra = "osm" if error.name == "osmium" else "elevation"
        parser.exit(2, f"请安装所需的可选依赖：python -m pip install -e '.[{extra}]'\n")
    print(f"已导入 {count} 条路线。")


if __name__ == "__main__":
    main()
