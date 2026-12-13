# 课程项目测试与质量检查

测试记录基于应用提交 `69eda2b`，执行日期为 2026 年 12 月 13 日。环境为 Windows、Python 3.12、Node.js 24 和 Chrome。系统用例开启独立服务和临时 SQLite，使用测试账号与默认路线数据。

## 测试结果

| 测试类型 | 入口 | 实测结果 |
|---|---|---|
| 后端单元与集成 | [后端测试目录](../../backend/tests/) | **41 项通过**，含新增的 12 个推荐条件边界样本。[JUnit 原始记录](evidence/backend-junit.xml)去除了主机名。1 条 TestClient 依赖弃用警告 |
| 前端单元 | [frontend.test.mjs](../../tests/frontend.test.mjs) | **10 项通过**。覆盖日期、候选分页、估时、天气和装备映射 |
| 浏览器系统回归 | [smoke.test.mjs](../../tests/browser/smoke.test.mjs) | **1 项通过**。覆盖登录、搜索和地图、避让与存档、打印内容、审核发布和撤回 |
| 本机性能 | [benchmark_api.py](../../backend/scripts/benchmark_api.py) | 预热后每接口 100 次请求，并发 10，窗口为当轮 100 次请求。推荐 P50 **116.5 ms**、P95 **171.6 ms**，指定地图接口 P50 **109.9 ms**、P95 **163.5 ms**。均满足项目本机演示目标 P95 ≤ 300 ms |
| 参考人工复核 | 见下方演示步骤与质量检查 | 已抽查代码和业务断言。纸质分页及真实天气仍待人工验证 |

浏览器首次运行在重新进入页面后等待存档列表超时。补上对当前账号可见的等待，以明确完成会话恢复再点击「我的行程」，复跑通过。性能数据为本机运行记录，未纳入 CI 的通过条件。

## 验收场景与测试追溯矩阵

验收依据来自项目 README 的演示流程、后端接口约定和输入校验规则。需求编号用于对应团队材料，可按正式规格合并。表中自动化场景本次均通过。

| 需求 ID | 验收场景与预期结果 | 测试用例（对象与方法） | 代码或缺陷 |
|---|---|---|---|
| FR-01 路线推荐 | AC-01 东湖轻装 2 天、每日 8 km，找到植物园至森林公园两日线，首日终点等于次日起点 | I-01 请求推荐并断言分日、住宿和存档响应，`test_east_lake_real_two_day_plan_saves_and_reopens` | [推荐服务](../../backend/app/services/recommendation.py)、[规划器](../../backend/app/domain/planner.py) |
| FR-01 推荐参数 | AC-05 天数 1–7、距离 0.5–100 km、时间 0.5–24 小时，越界拒绝 | U-01～03 等价类和边界值。天数 0/1/7/8，距离 0.49/0.5/100/100.01，时间 0.49/0.5/24/24.01。有效值原样保留，非法值断言字段或范围错误 | [新增边界脚本](../../backend/tests/test_preferences.py)、[`Preferences`](../../backend/app/domain/planner.py) |
| FR-02 行程保存 | AC-02 同一账号保存和读取的行程一致，过期版本更新返回 409 | I-02 校验保存后重开、换线后版本加 1、旧版本重复提交被拒绝 | [行程 API](../../backend/app/api/itineraries.py)、[行程服务](../../backend/app/services/itinerary.py) |
| FR-03 同起终点对比 | AC-03 江夏八分山东侧岔口至山顶附近，满足上限的三条方案具有不同轨迹 | I-03 江夏端点及结果几何校验，S-01 浏览器用关键词选择并对比路线 | [API 测试](../../backend/tests/test_backend.py)、[浏览器测试](../../tests/browser/smoke.test.mjs) |
| FR-08 路段避让 | AC-08 避开指定段，保持原出行上限，采用备选后刷新仍可读回替换路线 | I-08 共享边排除，2 km 上限返回空结果，无效轨迹版本或边序号返回 422。S-01 保存、换线、刷新并重开 | [避让逻辑](../../backend/app/services/reroute.py)、[API 测试](../../backend/tests/test_backend.py) |
| FR-09 审核 | AC-09 发布有效封闭公告后排除受影响路线，撤回或过期后恢复 | I-09 依次检查待核实、发布、过期和撤回。S-01 从浏览器提交反馈、审核并撤回 | [反馈服务](../../backend/app/services/feedback.py)、[浏览器测试](../../tests/browser/smoke.test.mjs) |
| FR-11 行程打印 | AC-11 存档可生成四部分打印内容 | S-01 截获打印调用，检查逐日行程、路线地图、装备清单、天气与风险和地图图片 | [前端打印逻辑](../../app.mjs)、[浏览器测试](../../tests/browser/smoke.test.mjs) |
| FR-12 个人存档与审核权限 | AC-12 访客需登录。普通用户只能读取或更新自己的存档，审核限管理员 | I-12 临时账户 A 保存，B 的列表为空且无法读取或更新 A 的行程。未登录读取返回 401，普通账号审核返回 403 | [账户 API](../../backend/app/api/auth.py)、[`test_accounts_isolate_itineraries_and_restrict_review`](../../backend/tests/test_backend.py) |
| QR-01 性能 | 并发 10，推荐和地图接口在指定统计窗口内 P95 ≤ 300 ms | P-01 独立本地服务，每接口 100 次，结果见上表 | [性能脚本](../../backend/scripts/benchmark_api.py) |

## 软件质量与供应链检查

- **异常与状态。** 抽查行程换线的上限保留、共享边排除、过期版本冲突及审核授权。脚本对状态码、候选、实际存档和状态变化作断言。代码的 AI 或复用来源由实际作者在评审记录中确认。新增边界断言由 Codex 辅助编写，并执行了完整回归。
- **发现项。** 存档前的页面提示仍有「此演示站的行程向所有访客开放」文案，与当前个人存档的权限行为不符。已记录待修，权限行为以 I-12 验证结果为准。人工打印页数、在线天气和其他浏览器未在本轮实机复核。
- **依赖来源。** Python 直接依赖以 PyPI 的 FastAPI、Pydantic、SQLAlchemy、Alembic、Uvicorn 为主，测试及导入另用 pytest、httpx、osmium。Playwright 来自 npm。版本与校验值分别见 [uv.lock](../../backend/uv.lock) 和 [package-lock.json](../../package-lock.json)。可选高程依赖 Rasterio 在项目中声明，本次环境未安装。
- **许可证抽查。** FastAPI、Pydantic、SQLAlchemy、Alembic 和 pytest 的安装包标记为 MIT，Uvicorn 和 httpx 为 BSD-3-Clause，osmium 和内置 [Leaflet](../../vendor/leaflet/LICENSE) 为 BSD-2-Clause，Playwright 为 Apache-2.0。保留 Leaflet 随附许可文本。OSM 数据按项目文档所列 ODbL 处理。
- **公告扫描。** [npm 原始结果](evidence/npm-audit.json)为 0 条。 [Python 原始结果](evidence/pip-audit.json)覆盖 31 个可扫描的已安装第三方包，未发现公告。本地项目包被跳过，范围未含未安装的可选依赖和仓库内置的 Leaflet。

## 复现命令

在项目根目录运行。浏览器测试安装 Chromium 后会启动临时服务，测试结束自动清理，真实行程库无需参与。

```powershell
Push-Location backend
uv sync --locked --extra dev --extra osm
uv run --locked --extra dev --extra osm python -m pytest -q
Pop-Location

npm ci
npm test
npx playwright install chromium
npm run test:browser
```

Windows 上若虚拟环境启动器导致临时 SQLite 在清理时仍被占用，可在项目根目录设置基础解释器和虚拟环境依赖路径后复跑。

```powershell
$env:HIKING_PYTHON = (& backend/.venv/Scripts/python.exe -c 'import sys; print(sys._base_executable)')
$env:PYTHONPATH = (Resolve-Path 'backend/.venv/Lib/site-packages').Path
npm run test:browser
```

性能脚本在 `backend` 目录运行，地址填写已启动的本机测试服务。

```powershell
uv run --locked --extra dev --extra osm python -m scripts.benchmark_api --url http://127.0.0.1:8001 --requests 100 --workers 10
```

[GitHub Actions 工作流](../../.github/workflows/coursework-tests.yml)包含锁定安装、Python 测试、前端测试及 Playwright 系统回归，并保存 JUnit XML 与前端、浏览器日志。本页数字来自上方所述的本机实测，GitHub 上的独立执行结果见 Actions 对应运行。

## 答辩展示顺序

1. 先打开 RTM 的 FR-08，指出接口、浏览器脚本与验收条件如何对应。
2. 运行新增边界脚本，展示合法边界通过、越界拒绝。命令在 `backend` 目录执行，`uv run --locked --extra dev --extra osm python -m pytest -q tests/test_preferences.py`。
3. 用测试账号登录，演示江夏八分山最短路线保存、选中避让段、重新规划、采用备选并从「我的行程」重开。用 I-02 展示旧版本更新返回 409，用 I-12 展示账号隔离。
4. 回到结果表展示 52 项通过、P95 数据和两份依赖扫描记录。
