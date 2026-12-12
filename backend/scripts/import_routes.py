"""Import structured route data or selected OSM ways into the local catalog."""

import argparse
import json
from pathlib import Path

from app.config import Settings
from app.importers.curated import load_curated
from app.persistence.database import database_engine, migrate
from app.services.route_import import import_routes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="kind", required=True)
    curated = subcommands.add_parser("curated", help="导入统一格式的路线 JSON")
    curated.add_argument("file", type=Path)
    osm = subcommands.add_parser("osm", help="从本地 OSM 提取包按清单导入")
    osm.add_argument("file", type=Path)
    osm.add_argument("--manifest", type=Path, required=True)
    candidates = subcommands.add_parser("osm-candidates", help="按坐标范围列出命名道路候选")
    candidates.add_argument("file", type=Path)
    candidates.add_argument("--bounds", type=float, nargs=4, required=True)
    args = parser.parse_args()

    try:
        if args.kind == "curated":
            routes = load_curated(args.file)
        elif args.kind == "osm":
            from app.importers.osm import load_osm

            routes = load_osm(args.file, args.manifest)
        else:
            from app.importers.osm import discover_ways

            print(json.dumps(discover_ways(args.file, tuple(args.bounds)), ensure_ascii=False, indent=2))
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
        if error.name != "osmium":
            raise
        parser.exit(2, "读取 OSM 文件需要安装可选依赖：python -m pip install -e '.[osm]'\n")
    print(f"已导入 {count} 条路线。")


if __name__ == "__main__":
    main()
