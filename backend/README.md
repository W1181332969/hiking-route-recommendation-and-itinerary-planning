# Python 后端

项目锁定环境使用 Python 3.12、FastAPI、SQLAlchemy、SQLite 和 Alembic。Windows、macOS 和 Linux 的 uv 启动命令见[项目 README](../README.md)。

- 首次启动会自动建立 `var/hiking.sqlite3`，随后启动会自动执行迁移并补入尚未导入的种子路线。
- `HIKING_DB_PATH` 可以指定数据库，`HIKING_FRONTEND_DIR` 可以指定页面目录。单独复制后端目录也能运行 API。
- 当前版本的行程存入本地 SQLite。旧版页面存在浏览器里的记录不会自动导入。

## 目录

- `app/importers/` 读取外部资料并转换为统一路线结构。
- `app/domain/` 定义路线模型与唯一一套规划、估时及营地计算规则。
- `app/services/` 负责路线入库、推荐和行程快照，`app/persistence/` 管理数据库访问。
- `app/api/` 提供接口。页面只负责收集条件、调用接口、渲染结果和打印。

## 新增路线

启动时只从 `data/seeds/` 读取项目维护的统一格式 .json 或 .json.gz，并补入不存在的非演示路线。其他目录由命令指定，GPX、CSV、网页和原始 OSM 文件都需要先转换或通过对应导入器处理。建议把外部文件保存在 `data/raw/`，通过结构校验后再导入。

整理后的文件是路线对象数组。每条路线有唯一 `id`、名称、地区、路面说明、有序节点和相邻路段；真实路线提供来源链接，里程使用米，有轨迹时首尾坐标与对应节点一致。爬升可以未知，地图和天气按可用数据展示。多日规划使用有公开来源、已核对的住宿或营地节点。

```powershell
uv run --locked python -m scripts.import_routes curated data/raw/my_routes.json --check
uv run --locked python -m scripts.import_routes curated data/raw/my_routes.json
```

`--check` 校验结构和批次的重复编号，完全不连接数据库。正式导入整批提交，有错误时回滚。手动导入数据库里已有的编号会更新该路线，已保存行程仍保留当时的路线快照。

批量生成路线时，先下载 [Geofabrik 湖北 OSM 路网](https://download.geofabrik.de/asia/china/hubei.html) 到 `data/raw/hubei-latest.osm.pbf`。在 `data/east_lake_walks.json` 这样的清单中列出每条路线的区域范围、有序 OSM 节点和核实的住宿资料。程序会从路网上查找节点之间的连续路段，并计算里程。一个清单可列多条路线。

```powershell
uv sync --locked --extra osm --extra elevation
uv run --locked --extra osm --extra elevation python -m scripts.import_routes osm-network data/raw/hubei-latest.osm.pbf --manifest data/east_lake_walks.json --export data/raw/east_lake_review.json
uv run --locked python -m scripts.import_routes curated data/raw/east_lake_review.json
```

五条 OSM 路线的生成文件已放入 `data/seeds/east_lake_network.json`，随项目启动即能使用。清单包含用于轻装两日和三日规划的两处过夜候选，其住宿信息及地图位置通过公开资料核对。生成时使用了 [Copernicus N30E114 高程瓦片](https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N30_00_E114_00_DEM/Copernicus_DSM_COG_10_N30_00_E114_00_DEM.tif)，在上述导出命令末尾加 `--dem data/raw/east_lake.tif --dem-source https://registry.opendata.aws/copernicus-dem/` 可重算爬升。OSM 更新后线路可能变化，审核后再导入。导入工具仍保留按范围筛命名道路的 `osm-candidates` 和按 way 编号导入的 `osm`。

- 路网数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，使用 ODbL。路线文件保留节点清单和所用 way 来源。
- 高程数据来自 [Copernicus DEM GLO-30 Public](https://registry.opendata.aws/copernicus-dem/)，本项目约每 30 米采样一次，取三点中值平滑后累计上升，结果为估算。
- 住宿点分别为沙湾村的东湖磨山青年旅社、森林公园西门附近的乐游苑。对应的路线节点是步行接驳点。公开资料用于核对住宿名称与位置，房态、营业时间和当天通行条件需在出发前确认。 [东湖磨山青年旅社](https://hotels.ctrip.com/hotels/107157210.html) · [乐游苑](https://hotels.ctrip.com/hotels/108798034.html)
- 6 条公开里程的出处为[武汉市人民政府](https://www.wuhan.gov.cn/sy/whyw/202406/t20240625_2420046.shtml)和[武汉市发展改革委](https://fgw.wuhan.gov.cn/xwzx/mtgz/202001/t20200115_862157.html)。新库启动只写入有公开来源的路线。青溪数据用于算法测试，旧库已有的行程仍可读取。

### 批量提取步道路段

项目另带 86 条从 Geofabrik 湖北 OSM 数据提取的步道路段，单段约 0.35–3.02 公里。提取器保留完整落在指定范围内的步道路段，过滤标为私有或条件通行的道路、普通自行车专用道、独立人行横道、重复轨迹等。原始 way 编号可点击回到 OSM 核对。只有路网记录的通行状态可供筛选，数据没有做过逐条现场踏勘或动态封路核验。

```powershell
uv run --locked --extra osm python -m scripts.import_routes osm-catalog data/raw/hubei-latest.osm.pbf --bounds 30.504 114.35 30.598 114.46 --region 武汉东湖 --min-meters 350 --weather data/east_lake_weather.json --export data/raw/east_lake_catalog_review.json
uv run --locked python -m scripts.import_routes curated data/raw/east_lake_catalog_review.json
```

OSM 数据更新后结果可能变化，导出后可复核。步道路段在推荐 API 里用 `include_catalog=true` 加入单日查询，始终排在可用的规划路线之后。多日推荐继续依赖单独核对过夜条件的路线。

### 同起终点备选

从同一份湖北 OSM 提取包读取连通步行路网。清单 `data/east_lake_endpoints.json` 记录东湖 9 个起终点对应的原始 OSM 节点。生成器先按距离寻找最短路，再对已使用的边增加代价寻找备选。若轨迹与已选路线太接近，或比最短方案绕行超过 75%，就舍弃。只满足一条路线的组合会如实显示一条。

```powershell
uv run --locked --extra osm python -m scripts.import_routes osm-alternatives data/raw/hubei-latest.osm.pbf --manifest data/east_lake_endpoints.json --export data/raw/east_lake_endpoint_routes.json.gz
uv run --locked python -m scripts.import_routes curated data/raw/east_lake_endpoint_routes.json.gz
```

当前生成文件在 `data/seeds/east_lake_endpoint_routes.json.gz`。其中 72 组有方向的组合各有 1–3 条方案，合计 204 条。最短方案是基于本次提取的路网和步行筛选条件计算的，距离不代表所有现场路况。起终点模式支持单日及预设节点，实时封路和任意地图点现场导航暂无支持。派生路网数据遵守 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)，© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)。

### 路段避让与反馈

避让使用轨迹上相邻的两个 OSM 节点来识别共用步道，同一段正走和反走使用相同的标识。经过核对的节点和原轨迹校验值保存在 `data/endpoint_osm_nodes.json.gz`。旧数据库及旧行程只在轨迹精确匹配时读取索引。使用 OSM 路网导入的新路线会直接携带节点编号。

```powershell
uv run --locked --extra osm python -m scripts.build_route_node_catalog data/raw/hubei-latest.osm.pbf data/seeds data/endpoint_osm_nodes.json.gz --keep-existing
```

重算从原起终点的已有候选中排除所有经过指定路段的方案，再按原时间或距离上限验证。保存的行程在确认换线时会检查当前版本并重新验证替代方案。推荐接口支持 `explain=true`，返回候选数，以及缺过夜点、上限内无法走完和已核实封闭三种筛选原因。

路况反馈由已登录用户提交，初始状态为待核实。审核页是 `/review`，审核操作需要管理员会话。反馈支持驳回和撤销，操作记录保存在 SQLite，旧页面的版本冲突会返回 409。

服务启动时会创建或更新 `admin` 账户。默认演示密码为 `123456`，从服务器 IP 访问时也可以使用。配置了 `HIKING_ADMIN_PASSWORD` 时使用配置值，密码变化会撤销已有管理员会话。新行程和反馈归属当前账户，历史无主行程在管理员初始化时归到 `admin`。注册保留 `admin` 用户名，普通账户没有审核权限。

发布需填写核实说明与截止日（来源链接选填），有效期按北京时间计算并包含截止当天。只有已核实的封闭会按 OSM 共用路段影响每日规划、备选或新存档。施工等其他核实信息显示为提示。已存行程保留原快照，重新打开时展示与该行程日期相关的已核实路况。无可匹配轨迹的路线目前只能按原有资料规划。

### 江夏梁子湖两日线

同一条真实步行轨迹在「林语未来村过夜接驳点」支持两种安排。重装可选橙一营地，轻装可选畈小穗民宿。线路使用有可步行连接的村道和接驳道路，由清单 `data/jiangxia_liangzi_camp_walks.json` 生成。两日分别约 3.35 和 2.51 公里。过夜资料证明当地曾提供夜营或住宿，无法确认使用者出行当天的营位、房态及自带装备规则，需联系运营方预约核对。 [夜营报道](https://news.cnhubei.com/content/2022-10/03/content_15124706.html) · [民宿报道](https://cjrb.cjn.cn/html/2026-05/29/content_151733_3481271.htm)

### 武当山和江夏三山

`/api/regions` 根据路线库返回地区及是否有预设起终点。前端按选中的地区读取起终点，新增地区无需修改页面。有正式名称、适合在普通推荐中展示的起终点方案，可在 `endpoint_pair` 中设置 `list_in_region`。

原有明神道和清神道保存在 `data/wudang_walks.json`，共用朝天宫岔口与金顶入口。估时参考湖北日报公开区间的上沿，清神道 90 分钟，明神道 120 分钟。新增的 `data/wudang_endpoints.json` 以 8 个已匹配到路网的点生成步行方案，包含南岩、榔梅祠、黄龙洞和琼台。两份清单合计 56 组有方向的起终点、92 个单日方案。琼台至金顶按步道计算。 [登山路线资料](https://news.hubeidaily.net/pc/c_2122326.html) · [武当山景区公告](https://rp.chinawudang.com/notice.html)

`data/seeds/additional_walks.json` 收录了 4 条武当山轻装多日方案。分段使用已有路网轨迹，南岩乌鸦岭为两日线过夜接驳点，三日线在金顶附近再安排一晚，终点延伸到琼台。住宿核验资料只确认区域有住宿，可用性须预约确认。该文件同时收录梁子湖北岸的 4 条单日分段及反向两日方案，按原始已审阅的 OSM 道路核对反向通行，反向爬升暂缺。 [武当山住宿公开资料](https://news.hubeidaily.net/pc/c_2122315.html)

`data/jiangxia_endpoints.json` 覆盖八分山山脊和周边步道、青龙山附近步道、大花山南北侧部分步道。11 个点生成 34 组有方向的起终点、80 个方案。两地清单均明确列出纳入规划的 OSM way，生成时只在这些已选的可步行路段上连线。公开活动路线和公园介绍用于核对区域与地标，生成的具体组合来自 OSM 步行路网。 [江夏纸坊徒步路线](https://www.wuhan.gov.cn/whyw/gqdt/202505/t20250531_2589204.shtml) · [熊廷弼公园](https://www.jiangxia.gov.cn/mljx_22450/jxmp/rwjg/202407/t20240724_2433047.shtml)

```powershell
uv run --locked --extra osm --extra elevation python -m scripts.import_routes osm-network data/raw/hubei-latest.osm.pbf --manifest data/wudang_walks.json --dem data/raw/wudang-dem.tif --dem-source https://registry.opendata.aws/copernicus-dem/ --export data/raw/wudang_review.json
uv run --locked --extra osm --extra elevation python -m scripts.import_routes osm-alternatives data/raw/hubei-latest.osm.pbf --manifest data/wudang_endpoints.json --dem data/raw/wudang-dem.tif --dem-source https://registry.opendata.aws/copernicus-dem/ --export data/raw/wudang_endpoint_routes.json.gz
uv run --locked --extra osm --extra elevation python -m scripts.import_routes osm-alternatives data/raw/hubei-latest.osm.pbf --manifest data/jiangxia_endpoints.json --dem data/raw/east_lake.tif --dem-source https://registry.opendata.aws/copernicus-dem/ --export data/raw/jiangxia_endpoint_routes.json.gz
```

生成所用高程瓦片分别为 [Copernicus DEM N32E111](https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N32_00_E111_00_DEM/Copernicus_DSM_COG_10_N32_00_E111_00_DEM.tif) 和 [N30E114](https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N30_00_E114_00_DEM/Copernicus_DSM_COG_10_N30_00_E114_00_DEM.tif)。导出的压缩种子随仓库发布，项目启动会自动导入。重新导出后可用 `curated` 子命令显式更新本地数据库。

### 东湖批量高程与估时

已有轨迹的 86 条东湖步道路段和 204 条起终点方案使用 Copernicus GLO-30 数据，沿轨迹每 30 米取样、用三点中值去除孤立突变后累计上升。派生高程记录的来源和轨迹哈希保存在 `data/east_lake_elevations.json`。新数据库启动时自动载入，旧数据库只在轨迹相符且爬升为空时补齐。已有自定义爬升和行程快照按原值保留。

在 `backend` 目录下复算需要已下载的 [N30E114 高程瓦片](https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N30_00_E114_00_DEM/Copernicus_DSM_COG_10_N30_00_E114_00_DEM.tif)：

```powershell
uv sync --locked --extra osm --extra elevation
uv run --locked --extra osm --extra elevation python -m scripts.build_elevation_catalog data/raw/east_lake.tif data/east_lake_elevations.json
```

估时时保留各段已知爬升，可靠的公开用时作为对应路段的参考。缺少爬升及可靠用时的日程标明依据，按时间搜索时排在有充分估算依据的方案之后，并提示是否符合时间上限仍待核对。DEM 估算受栅格分辨率和地形影响。
## 扩充区域起终点和备选路线

`data/expansion/` 记录东湖、武当山、江夏三山及梁子湖北岸的地标接驳节点和范围。`data/seeds/expanded_*.json.gz` 使用湖北 OpenStreetMap 2026-12-12 21:21 UTC 快照。其中的 OSM 节点坐标按包共享，导入后还原为现有路线格式，保留原路线和已存行程。每条新增组合保留路线涉及的 OSM way 链接，使用 Copernicus DEM 估算累计爬升。

生成备选时避开 OSM 已标为禁行、私人、室内或有条件通行的路段，优先连通可走的步道和接驳道路。以几何重叠检查去掉平行便道或很短的绕行，每组有向起终点尝试收录最多 6 条单日路网方案。部分起终点只有一条连续路径，有些则属于不同的步行路网，无法生成可选方案。多日新增包使用南岩乌鸦岭、金顶附近和林语未来村此前已核对的过夜接驳点，把可衔接的步道按日组合。OSM 连通性和 DEM 估算均需结合当天通行信息使用。

按现有命令下载湖北 PBF 和覆盖清单范围的 Copernicus DEM GeoTIFF 后，可以重新生成单个区域的数据包。

```sh
uv run --locked --extra osm --extra elevation python -m scripts.build_route_expansion data/raw/hubei-latest.osm.pbf data/expansion/east.json data/raw/expanded_east.json.gz --dem data/raw/east_lake.tif --pack-size 225
```

用同一份 PBF 针对备选不足三条的起终点加强搜索时，在生成命令中加 `--fill-sparse`。生成的追加包应命名为 `expanded_sparse_*.json.gz`。

两日及三日方案只拼接两端实际连通的 OSM 轨迹，须在有来源的已核实过夜节点衔接。按起终点和行程天数比较几何差异，已有三条方案的组合跳过补充。原始路线会优先保留。可按下列命令重新构建。

```sh
uv run --locked --extra osm python -m scripts.build_multiday_expansion --output data/raw --snapshot 2026-12-12T21:21:21Z
```

推荐 API 启用 `explain=true&alternative_days=true` 后，仅在原查询没有可规划路线时返回 `alternative_day_groups`。各组沿用原出发日期、起终点、徒步方式和每日上限，单独检查过夜点与所选日期的已核实路况。原有 `single_day_fallback=true` 选项仍可用于只查询单日备选的调用方。
浏览器以 `compact=true` 查询候选摘要。响应含各天数的可行路线、摘要指标和去重后的路况提示。打开路线时调用 `/api/plans/preview` 加载详细行程并复核封闭状态。数据库迁移 `0007` 建立路段查询表，从现有路线自动填充规划指标和节点索引。新增、更新和删除路线会随原始路段同步并作废地区摘要缓存。路况审核始终读取数据库中的当前状态。


`json` 导入命令也支持这种压缩包。新增区域可复用清单格式。


## 页面使用的接口

| 操作 | 接口 |
|---|---|
| 推荐 | `POST /api/recommendations`。可加 `start_id`、`end_id` 查询同起终点方案。步道路段使用 `catalog_only=true` 单独浏览。 |
| 地区清单 | `GET /api/regions` |
| 起终点清单 | `GET /api/endpoint-pairs?region=十堰武当山` |
| 预览换营地 | `POST /api/plans/preview` 或 `POST /api/itineraries/{id}/preview` |
| 预览避让方案 | `POST /api/plans/reroute` 或 `POST /api/itineraries/{id}/reroute` |
| 提交路况反馈 | `POST /api/route-feedback`，返回反馈编号和待核实状态 |
| 账户与会话 | `POST /api/auth/register`、`POST /api/auth/login`、`GET /api/auth/me`、`POST /api/auth/logout` |
| 保存与读取 | `POST /api/itineraries`、`GET /api/itineraries`、`GET /api/itineraries/{id}` |
| 更新营地、替换路线或标记完成 | `PATCH /api/itineraries/{id}`，提交当前 `revision` |
| 路线资料 | `GET /api/routes` 返回摘要，`GET /api/routes/{id}` 返回完整资料。 |
| 批量地图轨迹 | `GET /api/routes/maps?ids=路线A&ids=路线B`，一次最多 12 条。 |
| 地图轨迹 | `GET /api/routes/{id}/map`、`GET /api/itineraries/{id}/map` |
| 本地健康检查 | `GET /api/health` |

## 非功能需求和验证

| 要求 | 已实现与验证 |
| --- | --- |
| 性能 | 地图轨迹按需请求，大于 1 KB 的响应支持 gzip。上一版 15 条规划路线、每个接口 100 次请求、并发 10，推荐 P95 约 163 ms，三日路线地图 P95 约 104 ms，满足本轮本地演示目标 P95 ≤ 300 ms。统计不含公网地图瓦片和天气响应。此次在同一环境复测未压缩的全量列表响应约 304 KB → 33 KB。东湖单日默认推荐约 91 KB → 8 KB，同页路线对比由最多 12 次轨迹请求合并为 1 次。 |
| 数据一致性 | 路线导入使用事务，校验路段顺序及轨迹端点。行程更新检查版本号，路线或轨迹修改后，旧行程继续使用保存时的快照。 |
| 可用性 | 健康检查验证数据库连接，浏览器请求有超时提示。公网底图不可用时，可继续缩放已入库的轨迹。缺少坐标时展示文字提示。 |
| 兼容性 | 用 Chromium 验证宽度 390 px 与桌面操作。地图库 Leaflet 1.9.4 随项目提供，底图只在打开地图时按视口请求。 [Leaflet](https://leafletjs.com/) · [OpenStreetMap 瓦片政策](https://operations.osmfoundation.org/policies/tiles/) |
| 安全与范围 | 密码使用带独立盐的 scrypt，随机会话凭据只保存摘要，浏览器通过 HttpOnly Cookie 发送。写入接口检查请求来源，登录和注册有单进程限流。后端校验行程归属与审核角色。公网账号演示应使用 HTTPS，跨进程限流和生产级压测尚未覆盖。 |

启动服务后可用下列命令复测本地接口响应：

```powershell
uv run --locked python -m scripts.benchmark_api --requests 100 --workers 10
```

## 运行自动化测试

后端测试在 `backend` 目录执行：

```powershell
uv sync --locked --extra dev --extra osm
uv run --locked --extra dev --extra osm python -m pytest -q
```

前端测试从项目根目录执行，需要 Node.js 22 或更新版本。浏览器测试会启动临时 FastAPI 服务和 SQLite 数据库：

```powershell
npm ci
npm test
npx playwright install chromium
npm run test:browser
```

浏览器测试默认使用 `backend/.venv` 的 Python，也可用 `HIKING_PYTHON` 指定解释器。若 Chromium 已独立安装，可用 `HIKING_CHROMIUM` 指定可执行文件。

性能脚本默认使用演示管理员账号登录。自定义演示环境可通过 `HIKING_BENCH_USERNAME` 和 `HIKING_BENCH_PASSWORD` 指定账号。
