# 徒步路线推荐与行程规划 · Python 后端

使用 Python 3.11+、FastAPI、SQLAlchemy、SQLite 和 Alembic。以下命令从项目根目录执行，适用于 Windows PowerShell。

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

macOS 和 Linux 可用 `python3 -m venv .venv`，之后用 `.venv/bin/python` 执行相同的安装和启动命令。

- [本地原页面](http://127.0.0.1:8000/) 读取数据库生成的 `/routes.mjs`。当前页面内部的推荐和保存仍使用原 JavaScript 和当前浏览器的存储。
- [接口文档](http://127.0.0.1:8000/docs) 可以直接调用 Python 推荐、预览换营地、保存和完成行程。SQLite 行程保存接口面向本机使用。
- 首次启动会在 `backend/var/hiking.sqlite3` 初始化数据库、执行迁移并导入种子数据。之后启动只补入缺失的种子路线。
- `HIKING_DB_PATH` 可指定数据库位置，`HIKING_FRONTEND_DIR` 可指定模块版页面目录。只复制 `backend/` 时也能独立启动 API。

## 目录与职责

- `app/importers/` 处理外部数据格式，`app/services/route_import.py` 统一校验并按批次事务写入。
- `app/domain/` 定义路线模型、步行估时、连续分段和营地重算规则。
- `app/persistence/` 负责路线、路段、节点、过夜点和行程快照的数据库读写。
- `app/api/` 提供 HTTP 接口，`app/legacy.py` 处理旧页面的文件和数据格式。

## 数据来源及导入

首次启动可用的 7 条路线包含原项目 4 条模拟路线、书香道，以及根据[武汉市发展和改革委员会公开资料](https://fgw.wuhan.gov.cn/xwzx/mtgz/202001/t20200115_862157.html)补录的湖中道和湖山道。后两条使用公开的总里程和起终点，未知爬升保留为空，未收录可核实的过夜资料。后端的估时结果会用 `estimated_without_full_ascent` 标记这个情况。演示数据支持多日规划。

人工整理的数据可参考 `data/seeds/` 下的统一 JSON。每条路线使用稳定编号。再次导入相同编号会更新路线。更新路线资料时，已保存的行程仍保留当时的安排。

```powershell
.\.venv\Scripts\python.exe -m scripts.import_routes curated data/seeds/east_lake_published.json
```

OSM 按地区筛候选，再用清单确认应按什么顺序拼接路段。湖北数据可从 [Geofabrik 下载](https://download.geofabrik.de/asia/china/hubei.html)并保存到 `data/raw/`。道路数据来源为 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[osm]"
.\.venv\Scripts\python.exe -m scripts.import_routes osm-candidates data/raw/hubei-latest.osm.pbf --bounds 30.51 114.35 30.63 114.48
.\.venv\Scripts\python.exe -m scripts.import_routes osm data/raw/hubei-latest.osm.pbf --manifest data/east_lake_osm.example.json
```

范围依次为南纬度、西经度、北纬度、东经度。示例清单选取一个实际 OSM 路段，只用于验证导入。导入会保留 OSM 来源和轨迹坐标，估算分段距离，并检查选中的道路是否相接。正式收录时应核对路线的起终点、步行条件和过夜点资料。现阶段 OSM 导入直接读取 way 编号，过夜点可通过统一 JSON 整理入库。

## 接口使用

- `GET /api/routes` 查询路线，`region` 可选。详情使用 `GET /api/routes/{id}`。
- `POST /api/recommendations` 接收出发日期、区域、天数、方式、每日上限及单位。各日距离以米计、用时以分钟计。
- `POST /api/plans/preview` 接收 `route_id`、`preferences` 和可选的 `camp_changes`。每个营地调整用 `day_index` 和 `node_index` 表示，编号从 0 开始，候选取自响应的 `alternatives`。
- `POST /api/itineraries` 使用相同参数，后端重算后保存。用 `GET /api/itineraries/{id}` 读取，用 `PATCH /api/itineraries/{id}` 携带当前 `revision` 更新营地或完成状态。版本过期返回 409。

## 验证

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,osm]"
.\.venv\Scripts\python.exe -m pytest -q
```
