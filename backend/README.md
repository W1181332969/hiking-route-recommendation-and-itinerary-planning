# Python 后端

Python 3.11+、FastAPI、SQLAlchemy、SQLite 和 Alembic。启动命令见[项目 README](../README.md)。在 macOS 或 Linux 上，可以用 `python3 -m venv .venv`，并将 PowerShell 示例中的 Python 路径换成 `.venv/bin/python`。

- 首次启动会自动建立 `var/hiking.sqlite3`，随后启动会自动执行迁移并补入尚未导入的种子路线。
- `HIKING_DB_PATH` 可以指定数据库，`HIKING_FRONTEND_DIR` 可以指定页面目录。单独复制后端目录也能运行 API。
- 当前版本的行程存入本地 SQLite。旧版页面存在浏览器里的记录不会自动导入。

## 目录

- `app/importers/` 读取外部资料并转换为统一路线结构。
- `app/domain/` 定义路线模型与唯一一套规划、估时及营地计算规则。
- `app/services/` 负责路线入库、推荐和行程快照，`app/persistence/` 管理数据库访问。
- `app/api/` 提供接口。页面只负责收集条件、调用接口、渲染结果和打印。

## 新增路线

用同一种路线结构存储模拟资料、公开路线和 OSM 数据。可以从 `data/seeds/` 复制一份 JSON 模板。重复导入相同编号会更新路线，已保存的行程保留当时的逐日结果。

```powershell
.\.venv\Scripts\python.exe -m scripts.import_routes curated data/seeds/east_lake_published.json
```

批量生成路线时，先下载 [Geofabrik 湖北 OSM 路网](https://download.geofabrik.de/asia/china/hubei.html) 到 `data/raw/hubei-latest.osm.pbf`。在 `data/east_lake_walks.json` 这样的清单中列出每条路线的区域范围、有序 OSM 节点和核实的住宿资料。程序会从路网上查找节点之间的连续路段，并计算里程。一个清单可列多条路线。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[osm,elevation]"
.\.venv\Scripts\python.exe -m scripts.import_routes osm-network data/raw/hubei-latest.osm.pbf --manifest data/east_lake_walks.json --export data/raw/east_lake_review.json
.\.venv\Scripts\python.exe -m scripts.import_routes curated data/raw/east_lake_review.json
```

第一条真实两日路线的生成文件已放入 `data/seeds/east_lake_network.json`，随项目启动即能使用。生成时使用了 [Copernicus N30E114 高程瓦片](https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N30_00_E114_00_DEM/Copernicus_DSM_COG_10_N30_00_E114_00_DEM.tif)，在上述导出命令末尾加 `--dem data/raw/east_lake.tif --dem-source https://registry.opendata.aws/copernicus-dem/` 可重算爬升。OSM 更新后线路可能变化，审核后再导入。导入工具仍保留按范围筛命名道路的 `osm-candidates` 和按 way 编号导入的 `osm`。

- 路网数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，使用 ODbL。路线文件保留节点清单和所用 way 来源。
- 高程数据来自 [Copernicus DEM GLO-30 Public](https://registry.opendata.aws/copernicus-dem/)，本项目约每 30 米采样一次，取三点中值平滑后累计上升，结果为估算。
- 西门过夜点使用公开经营资料与地图位置核对。乐游苑位于森林公园西门附近，订房和最后的住宿接驳需另行确认。 [景区资料](https://www.whdonghu.gov.cn/ztzl_6323/wlzl/202601/t20260122_2716447.shtml) · [住宿资料](https://hotels.ctrip.com/hotels/108798034.html)

## 页面使用的接口

| 操作 | 接口 |
|---|---|
| 推荐 | `POST /api/recommendations` |
| 预览换营地 | `POST /api/plans/preview` 或 `POST /api/itineraries/{id}/preview` |
| 保存与读取 | `POST /api/itineraries`、`GET /api/itineraries`、`GET /api/itineraries/{id}` |
| 更新营地或完成状态 | `PATCH /api/itineraries/{id}`，提交当前 `revision` |
| 路线资料 | `GET /api/routes`、`GET /api/routes/{id}` |

## 验证

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,osm,elevation]"
.\.venv\Scripts\python.exe -m pytest -q
```
