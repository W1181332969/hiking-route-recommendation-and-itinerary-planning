
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import JSON, column, table
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR, Settings
from app.domain.route import Route
from app.importers.curated import load_curated
from app.main import create_app
from app.persistence.database import database_engine
from app.persistence.repositories import RouteRepository
from app.services.route_import import import_routes

PREFERENCES = {
    "region": "青溪演示区", "date": "2028-02-29", "days": 3,
    "mode": "heavy", "unit": "km", "limit": 15,
}
PLAN = {"route_id": "qingxi", "preferences": PREFERENCES}
ADMIN = {"username": "admin", "password": "test-admin-password"}


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "hiking.sqlite3"
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


@pytest.fixture
def client(database):
    with TestClient(create_app(Settings(database, BACKEND_DIR.parent, ADMIN["password"]))) as test_client:
        original = load_curated(BACKEND_DIR / "data/seeds/original_routes.json")
        import_routes(test_client.app.state.engine, [route for route in original if route.source_kind == "demo"])
        assert test_client.post("/api/auth/login", json=ADMIN).status_code == 200
        yield test_client


def test_standalone_api(database):
    with TestClient(create_app(Settings(database, None))) as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/route-feedback/review").status_code == 401
        assert client.post("/api/auth/login", json={"username": "admin", "password": "123456"}).status_code == 200
        routes = client.get("/api/routes", params={"region": "武汉东湖"}).json()
        assert len([route for route in routes if not route["is_catalog_segment"]]) > 1000
        assert len([route for route in routes if route["is_catalog_segment"]]) == 86
        assert all(route["source_url"] and route["weather_point"] for route in routes)
        assert client.get("/api/routes/shuxiang").json()["segments"][0]["ascent_meters"] is None
        assert client.get("/api/routes/qingxi").status_code == 404
        assert client.get("/api/routes/missing").status_code == 404


def test_deployed_demo_admin_uses_default_password_after_restart(database):
    address = "http://hiking-demo.test:8000"
    login = "/api/auth/login"
    headers = {"Origin": address}
    with TestClient(create_app(Settings(database, None, ADMIN["password"])), base_url=address) as previous:
        assert previous.post(login, json=ADMIN, headers=headers).status_code == 200
        old_cookie = previous.cookies.get("hiking_session")

    with TestClient(create_app(Settings(database, None)), base_url=address) as updated:
        updated.cookies.set("hiking_session", old_cookie)
        assert updated.get("/api/auth/me").json() is None
        updated.cookies.clear()
        result = updated.post(login, json={"username": "admin", "password": "123456"}, headers=headers)
        assert result.status_code == 200 and result.json()["role"] == "admin"
        assert updated.get("/api/route-feedback/review").status_code == 200


def test_accounts_isolate_itineraries_and_restrict_review(client, database):
    anonymous = TestClient(client.app)
    alice = TestClient(client.app)
    bob = TestClient(client.app)
    registration = {"username": "Alice", "password": "test-alice-password"}
    for path in ("/api/itineraries", "/api/regions", "/api/routes", "/api/routes/shuxiang",
                 "/api/routes/shuxiang/map", "/api/routes/maps?ids=shuxiang", "/api/endpoint-pairs?region=武汉东湖"):
        assert anonymous.get(path).status_code == 401
    for path, payload in (("/api/recommendations", PREFERENCES), ("/api/plans/preview", PLAN)):
        assert anonymous.post(path, json=payload).status_code == 401
    assert anonymous.post("/api/auth/register", json={**registration, "username": "ADMIN"}).status_code == 409
    assert anonymous.post("/api/auth/register", json={**registration, "role": "admin"}).status_code == 422
    invalid = anonymous.post("/api/auth/login", json={"username": "alice", "password": "secret" * 50})
    assert invalid.status_code == 422 and "secret" not in invalid.text
    assert anonymous.post("/api/auth/register", headers={"Origin": "https://elsewhere.invalid"}, json=registration).status_code == 403
    response = alice.post("/api/auth/register", json=registration)
    assert response.status_code == 201
    assert response.json()["role"] == "user" and "password_hash" not in response.json()
    assert "HttpOnly" in response.headers["set-cookie"]
    assert alice.get("/api/auth/me").json()["username"] == "alice"
    assert bob.post("/api/auth/register", json=registration).status_code == 409
    assert bob.post("/api/auth/register", json={**registration, "username": "bob"}).status_code == 201
    itinerary = alice.post("/api/itineraries", json=PLAN).json()
    path = "/api/itineraries/" + itinerary["id"]
    assert alice.get(path).status_code == 200
    assert bob.get("/api/itineraries").json() == []
    assert bob.get(path).status_code == bob.get(path + "/map").status_code == 404
    assert bob.patch(path, json={"revision": 1, "completed": True}).status_code == 404
    assert bob.post(path + "/preview", json={"revision": 1, "camp_changes": [{"day_index": 0, "node_index": 1}]}).status_code == 404
    assert client.get(path).status_code == 404
    assert alice.get("/api/route-feedback/review").status_code == 403
    assert client.get("/api/route-feedback/review").status_code == 200
    cookie = alice.cookies.get("hiking_session")
    assert alice.post("/api/auth/logout").status_code == 204
    alice.cookies.set("hiking_session", cookie)
    assert alice.get("/api/itineraries").status_code == 401

    from sqlalchemy import select
    from app.persistence.models import AccountRow

    engine = database_engine(database)
    try:
        with Session(engine) as session:
            row = session.scalar(select(AccountRow).where(AccountRow.username == "alice"))
            assert registration["password"] not in row.password_hash
    finally:
        engine.dispose()


def test_frontend_reads_new_routes_through_api(client, database):
    frontend = BACKEND_DIR.parent
    page = client.get("/")
    script = client.get("/app.mjs")
    assert page.content == (frontend / "index.template.html").read_bytes()
    assert script.content == (frontend / "app.mjs").read_bytes()
    assert page.headers["cache-control"] == script.headers["cache-control"] == "no-cache"
    assert client.get("/api.mjs").headers["cache-control"] == "no-cache"
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=1, limit=8)
    prior = client.post("/api/recommendations", json=preferences).json()
    assert "additional-east-lake" not in {plan["route_id"] for plan in prior}
    route = load_curated(BACKEND_DIR / "data/seeds/east_lake_published.json")[0]
    new_route = route.model_copy(update={"id": "additional-east-lake"})
    engine = database_engine(database)
    try:
        import_routes(engine, [new_route])
    finally:
        engine.dispose()
    assert client.get("/api.mjs").status_code == 200
    suggestions = client.post("/api/recommendations", json=preferences).json()
    assert "additional-east-lake" in {plan["route_id"] for plan in suggestions}
    assert client.get("/routes.mjs").status_code == 404
    assert client.get("/data/seeds/original_routes.json").status_code == 404


def test_sourced_single_day_and_limit(client):
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=1, limit=8)
    response = client.post("/api/recommendations", json=preferences)
    assert response.status_code == 200
    results = response.json()
    assert {"shuxiang", "east-lake-huzhong"} <= {result["route_id"] for result in results}
    assert next(result for result in results if result["route_id"] == "shuxiang")["estimated_without_full_ascent"]
    assert results[0]["days"][0]["night"] is None
    assert client.post("/api/recommendations", json=dict(preferences, days=2, mode="heavy")).json() == []
    assert client.post("/api/recommendations", json=dict(preferences, limit=1)).json() == []
    assert client.post("/api/recommendations", json=dict(preferences, limit=101)).status_code == 422
    assert client.post("/api/recommendations", json=dict(preferences, unit="hours", limit=25)).status_code == 422


def test_validates_date_and_camp_choice(client):
    bad_date = dict(PREFERENCES, date="2027-02-29")
    assert client.post("/api/recommendations", json=bad_date).status_code == 422
    result = client.post("/api/plans/preview", json={**PLAN, "camp_changes": [{"day_index": 2, "node_index": 1}]})
    assert result.status_code == 422


def test_seven_days_and_overnight_continuity(client):
    preferences = dict(PREFERENCES, days=7, mode="light", unit="hours", limit=5)
    result = client.post("/api/plans/preview", json={"route_id": "bamboo", "preferences": preferences})
    assert result.status_code == 200
    days = result.json()["days"]
    assert len(days) == 7
    assert all(day["night"] for day in days[:-1])
    assert days[-1]["night"] is None
    assert all(first["end"] == second["start"] for first, second in zip(days, days[1:]))


def test_camp_preview_save_reopen_and_completion(client, database):
    best = client.post("/api/plans/preview", json=PLAN).json()
    day_index, options = next((index, options) for index, options in enumerate(best["alternatives"]) if options)
    change = {"day_index": day_index, "node_index": options[0]["node_index"]}
    preview = client.post("/api/plans/preview", json={**PLAN, "camp_changes": [change]}).json()
    assert preview["days"][day_index]["end"] != best["days"][day_index]["end"]
    assert preview["days"][day_index]["end"] == preview["days"][day_index + 1]["start"]

    saved = client.post("/api/itineraries", json=PLAN)
    assert saved.status_code == 201
    itinerary = saved.json()
    url = f"/api/itineraries/{itinerary['id']}"
    preview_saved = client.post(url + "/preview", json={"revision": 1, "camp_changes": [change]})
    assert preview_saved.json()["days"] == preview["days"]
    assert client.get(url).json()["plan"]["days"] == best["days"]
    updated = client.patch(url, json={"revision": 1, "camp_changes": [change]}).json()
    assert updated["revision"] == 2
    assert updated["plan"]["days"] == preview["days"]
    assert client.patch(url, json={"revision": 1, "completed": True}).status_code == 409
    completed = client.patch(url, json={"revision": 2, "completed": True}).json()
    assert completed["completed"]
    assert client.get("/api/itineraries").json() == [completed]
    current = client.post("/api/plans/preview", json=PLAN).json()
    assert current["score"] == best["score"] + 15

    engine = database_engine(database)
    try:
        with Session(engine) as session:
            route = RouteRepository(session).get("qingxi")
        import_routes(engine, [route.model_copy(update={"name": "更新后的青溪岭"})])
    finally:
        engine.dispose()
    with TestClient(create_app(Settings(database, None, ADMIN["password"]))) as reopened:
        assert reopened.post("/api/auth/login", json=ADMIN).status_code == 200
        assert reopened.get("/api/routes/qingxi").json()["name"] == "更新后的青溪岭"
        assert reopened.get(url).json() == completed


def test_validates_complete_batch_before_import(client, database):
    engine = database_engine(database)
    try:
        route = load_curated(BACKEND_DIR / "data/seeds/original_routes.json")[0]
        new_route = route.model_copy(update={"id": "new-id"})
        with pytest.raises(ValueError, match="重复"):
            import_routes(engine, [new_route, new_route])
        assert client.get("/api/routes/new-id").status_code == 404
        invalid = route.model_dump(mode="json")
        invalid["segments"][0]["end_index"] = 2
        with pytest.raises(ValueError, match="相邻节点"):
            Route.model_validate(invalid)
    finally:
        engine.dispose()


def test_east_lake_real_two_day_plan_saves_and_reopens(client):
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=2, limit=8)
    result = client.post("/api/recommendations", json=preferences)
    assert result.status_code == 200
    plans = result.json()
    assert {"east-lake-botanical-forest", "east-lake-lingbo-botanical"} <= {plan["route_id"] for plan in plans}
    plan = next(plan for plan in plans if plan["route_id"] == "east-lake-botanical-forest")
    assert plan["route"]["source_kind"] == "osm"
    assert plan["route"]["weather_point"] is not None
    first, second = plan["days"]
    assert first["end"] == second["start"]
    assert "乐游苑" in first["night"]
    assert second["night"] is None
    assert first["ascent_meters"] is not None
    assert second["ascent_meters"] is not None
    saved = client.post("/api/itineraries", json={"route_id": plan["route_id"], "preferences": preferences})
    assert saved.status_code == 201
    itinerary = saved.json()
    assert client.get("/api/itineraries/" + itinerary["id"]).json() == itinerary


def test_liangzi_two_day_route_uses_camping_or_lodging_and_original_limits(client):
    preferences = dict(PREFERENCES, region="武汉江夏梁子湖", days=2, limit=5)
    route = None
    for mode, night in [("heavy", "橙一营地"), ("light", "畈小穗民宿")]:
        request = dict(preferences, mode=mode)
        response = client.post("/api/recommendations", json=request)
        assert response.status_code == 200
        plans = {plan["route_id"]: plan for plan in response.json()}
        assert {"jiangxia-liangzi-chengyi-two-days", "liangzi-muchang-to-lijiadian-2d"} <= plans.keys()
        plan = plans["jiangxia-liangzi-chengyi-two-days"]
        reverse = plans["liangzi-muchang-to-lijiadian-2d"]
        assert reverse["days"][0]["start"] == plan["days"][1]["end"]
        assert reverse["days"][1]["end"] == plan["days"][0]["start"]
        for start, end, expected in (
            ("liangzi-lijiadian", "liangzi-muchang", plan),
            ("liangzi-muchang", "liangzi-lijiadian", reverse),
        ):
            url = f"/api/recommendations?start_id={start}&end_id={end}"
            assert expected in client.post(url, json=request).json()
        if route is not None:
            assert plan["route_id"] == route
            assert plan["peak_minutes"] < heavy_minutes
        else:
            heavy_minutes = plan["peak_minutes"]
        route = plan["route_id"]
        first, second = plan["days"]
        assert night in first["night"] and second["night"] is None
        assert first["end"] == second["start"]
        assert all(0 < day["distance_meters"] <= 5000 for day in plan["days"])
        assert all(day["ascent_meters"] is not None for day in plan["days"])
        assert client.post("/api/recommendations", json=dict(request, limit=2)).json() == []
        result = client.post("/api/recommendations?explain=true", json=dict(request, limit=2)).json()
        assert result["plans"] == [] and result["diagnostics"]["over_limit"] >= 2
        result = client.post("/api/recommendations?explain=true", json=dict(request, days=3)).json()
        assert result["diagnostics"]["insufficient_overnights"] >= 6
    indexed = client.get(f"/api/routes/{route}/map").json()
    assert indexed["track_version"] and indexed["segments"][0][-1] == indexed["segments"][1][0]


def test_two_day_closure_is_checked_on_the_day_the_segment_is_walked(client):
    from app.services.feedback import CHINA_TIME

    today = datetime.now(CHINA_TIME).date()
    tomorrow = today + timedelta(days=1)
    route_id = "jiangxia-liangzi-chengyi-two-days"
    track = client.get(f"/api/routes/{route_id}/map").json()
    section = dict(track_version=track["track_version"], segment_index=1, start_edge=0, end_edge=1)
    first = dict(PREFERENCES, region="武汉江夏梁子湖", days=2, limit=8, date=today.isoformat())
    def plan_ids():
        return {plan["route_id"] for plan in client.post("/api/recommendations", json=first).json()}

    def publish(through):
        saved = client.post("/api/route-feedback", json=dict(
            request_id=str(uuid4()), route_id=route_id, section=section, kind="closure",
        )).json()
        response = client.post(f"/api/route-feedback/review/{saved['id']}", json=dict(
            revision=1, action="approve", reason="核对第二天路段", evidence_url="https://example.org/closure",
            valid_through=through.isoformat(),
        ))
        assert response.status_code == 200

    publish(today)
    assert route_id in plan_ids()
    assert "liangzi-muchang-to-lijiadian-2d" not in plan_ids()
    publish(tomorrow)
    assert route_id not in plan_ids()


def test_migration_backfills_weather_and_preserves_old_saved_plan(database):
    from alembic import command
    from alembic.config import Config

    from app.domain.planner import ItineraryPlanner, Preferences
    from app.services.recommendation import describe

    engine = database_engine(database)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["engine"] = engine
    try:
        command.upgrade(config, "0001")
        before = load_curated(BACKEND_DIR / "data/seeds/east_lake_published.json")[0]
        route = before.model_copy(update={"weather_point": None})
        import_routes(engine, [route])
        preferences = dict(PREFERENCES, region="武汉东湖", days=1, mode="light", limit=10)
        planner = ItineraryPlanner(route, Preferences.model_validate(preferences))
        plan = describe(planner, planner.plan(), False)
        itinerary_id = uuid4().hex
        with Session(engine) as session:
            old_plan = plan.model_dump(mode="json", exclude={"route", "road_notices"})
            for day in old_plan["days"]:
                day.pop("rough")
            legacy = table("itineraries", column("id"), column("route_id"), column("revision"), column("completed"),
                           column("route_snapshot", JSON), column("plan", JSON))
            session.execute(legacy.insert().values(id=itinerary_id, route_id=route.id, revision=1, completed=False,
                                                   route_snapshot=route.model_dump(mode="json"), plan=old_plan))
            session.commit()
    finally:
        engine.dispose()

    with TestClient(create_app(Settings(database, None, ADMIN["password"]))) as client:
        assert client.post("/api/auth/login", json=ADMIN).status_code == 200
        current = client.get(f"/api/routes/{route.id}").json()
        assert current["weather_point"] == before.weather_point.model_dump()
        saved = client.get(f"/api/itineraries/{itinerary_id}").json()["plan"]
        assert saved["route"]["weather_point"] == current["weather_point"]
        assert saved["days"][0]["distance_meters"] == plan.days[0].distance_meters
        assert saved["days"][0]["rough"] is False


def test_expanded_catalog_three_day_geometry_and_saved_map(client, database):
    assert client.get("/api/health").json() == {"status": "ok", "database": "ready"}
    assert client.get("/vendor/leaflet/leaflet.js").status_code == 200
    route_id = "east-lake-lingbo-forest"
    route_map = client.get(f"/api/routes/{route_id}/map").json()
    for index, track in enumerate(route_map["segments"]):
        assert track[0] == route_map["nodes"][index]["point"]
        assert track[-1] == route_map["nodes"][index + 1]["point"]
    assert client.get("/api/routes/east-lake-huzhong/map").json()["segments"] == [[]]
    assert client.get("/api/routes/nonexistent/map").status_code == 404
    params = dict(PREFERENCES, region="武汉东湖", mode="light", days=3, limit=10)
    recommendations = client.post("/api/recommendations", json=params).json()
    original = next(plan for plan in recommendations if plan["route_id"] == route_id)
    days = original["days"]
    assert "磨山青年旅社" in days[0]["night"]
    assert "乐游苑" in days[1]["night"]
    assert days[2]["night"] is None
    entry = client.post("/api/itineraries", json={"route_id": route_id, "preferences": params}).json()
    snapshot_url = f"/api/itineraries/{entry['id']}/map"
    assert client.get(snapshot_url).json() == route_map

    engine = database_engine(database)
    try:
        with Session(engine) as session:
            route = RouteRepository(session).get(route_id)
        route.nodes[0].name = "已更新的起点名称"
        import_routes(engine, [route])
    finally:
        engine.dispose()
    assert client.get(f"/api/routes/{route_id}/map").json() != route_map
    assert client.get(snapshot_url).json() == route_map


def test_route_import_rejects_geometry_that_misses_node():
    route = load_curated(BACKEND_DIR / "data/seeds/east_lake_network.json")[0].model_dump(mode="json")
    route["segments"][0]["geometry"][0]["latitude"] += 0.001
    with pytest.raises(ValueError, match="轨迹端点"):
        Route.model_validate(route)


def test_bulk_catalog_is_single_day_and_curated_candidates_rank_first(client):
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=1, limit=8)
    curated = client.post("/api/recommendations", json=preferences).json()
    integrated = client.post("/api/recommendations?include_catalog=true", json=preferences).json()
    assert [plan["route_id"] for plan in integrated[:len(curated)]] == [plan["route_id"] for plan in curated]
    bulk = [plan for plan in integrated if plan["route"]["is_catalog_segment"]]
    assert len(bulk) == 86
    assert all(len(plan["days"]) == 1 and plan["days"][0]["night"] is None for plan in bulk)
    points = client.get(f"/api/routes/{bulk[0]['route_id']}/map").json()
    assert len(points["segments"][0]) >= 2
    multi = client.post("/api/recommendations?include_catalog=true", json=dict(preferences, days=2)).json()
    assert multi and all(not plan["route"]["is_catalog_segment"] for plan in multi)


def test_same_start_and_end_returns_distinct_saveable_tracks(client):
    result = client.get("/api/endpoint-pairs", params={"region": "武汉东湖"}).json()
    pair = next(option for option in result if option["start_id"] == "botanical" and option["end_id"] == "forest-west")
    assert pair["options"] >= 6
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=1, limit=15)
    url = "/api/recommendations?start_id=botanical&end_id=forest-west"
    response = client.post(url, json=preferences)
    assert response.status_code == 200
    plans = response.json()
    assert len(plans) == 6
    legacy = [plan for plan in plans if plan["route_id"].startswith("od-")]
    assert [plan["total_distance_meters"] for plan in legacy] == [4077, 4396, 5067]
    recent = [plan for plan in plans if plan["route_id"].startswith("walk-")]
    assert all(plan["days"][0]["ascent_meters"] is not None for plan in recent)
    tracks = [client.get(f"/api/routes/{plan['route_id']}/map").json() for plan in plans]
    assert all(track["nodes"] == tracks[0]["nodes"] for track in tracks)
    assert len({str(track["segments"]) for track in tracks}) == 6
    shorter = client.post(url, json=dict(preferences, limit=4.1)).json()
    assert legacy[0]["route_id"] in {plan["route_id"] for plan in shorter}
    assert all(plan["total_distance_meters"] <= 4100 for plan in shorter)
    result = client.post(url + "&explain=true", json=dict(preferences, days=7)).json()
    assert result["plans"] == [] and 1 in result["diagnostics"]["supported_days"]
    regional = client.post("/api/recommendations?all_pairs=true", json=preferences).json()
    assert {plan["route_id"] for plan in plans} <= {plan["route_id"] for plan in regional}
    assert client.post("/api/recommendations?start_id=botanical&end_id=botanical", json=preferences).status_code == 422
    reverse = client.post("/api/recommendations?start_id=forest-west&end_id=botanical", json=preferences).json()
    assert reverse[0]["days"][0]["start"] == pair["end_name"]
    saved = client.post("/api/itineraries", json={"route_id": plans[-1]["route_id"], "preferences": preferences})
    assert saved.status_code == 201
    assert client.get(f"/api/itineraries/{saved.json()['id']}/map").json() == tracks[-1]


def test_jiangxia_endpoint_coverage_and_mapped_alternatives(client):
    pairs = client.get("/api/endpoint-pairs", params={"region": "武汉江夏三山"}).json()
    assert len(pairs) > 34
    assert len({pair["start_id"] for pair in pairs}) > 11
    assert sum(pair["options"] for pair in pairs) > 150
    result = client.post(
        "/api/recommendations?start_id=bafen-east&end_id=bafen-ridge",
        json=dict(PREFERENCES, region="武汉江夏三山", mode="light", days=1, limit=10),
    )
    assert result.status_code == 200
    plans = result.json()
    assert len(plans) == 3
    ids = [plan["route_id"] for plan in plans]
    maps = client.get("/api/routes/maps", params=[("ids", route_id) for route_id in ids]).json()
    geometries = [maps[route_id]["segments"][0] for route_id in ids]
    assert all(len(points) >= 2 for points in geometries)
    assert len({str(points) for points in geometries}) == 3
    assert all(plan["route"]["weather_point"] and plan["days"][0]["ascent_meters"] > 0 for plan in plans)


def test_avoidance_removes_shared_edges_and_replaces_saved_trip(client, database):
    from app.persistence.models import RouteFeedbackRow
    from app.services.track_sections import edges

    original = "od-bafen-east-bafen-ridge-1"
    replacement = "od-bafen-east-bafen-ridge-2"
    shared = "od-bafen-east-bafen-ridge-3"
    preferences = dict(PREFERENCES, region="武汉江夏三山", mode="light", days=1, limit=5)
    track = client.get(f"/api/routes/{original}/map").json()
    section = dict(track_version=track["track_version"], segment_index=0, start_edge=38, end_edge=39)
    request = dict(route_id=original, preferences=preferences, section=section)
    result = client.post("/api/plans/reroute", json=request)
    assert result.status_code == 200
    assert [plan["route_id"] for plan in result.json()] == [replacement]
    assert client.post("/api/plans/reroute", json=dict(request, preferences=dict(preferences, limit=2))).json() == []
    assert client.post("/api/plans/reroute", json=dict(request, section=dict(section, end_edge=999))).status_code == 422
    assert client.post("/api/plans/reroute", json=dict(request, section=dict(section, track_version="f" * 64))).status_code == 422
    assert edges((13, 14, 17)) == edges((17, 14, 13))

    saved = client.post("/api/itineraries", json={"route_id": original, "preferences": preferences}).json()
    path = "/api/itineraries/" + saved["id"]
    assert client.get(path + "/map").json()["track_version"] == track["track_version"]
    existing = client.post(path + "/reroute", json=dict(revision=saved["revision"], section=section))
    assert existing.json() == result.json()
    invalid = dict(revision=saved["revision"], replacement=dict(route_id=shared, section=section))
    assert client.patch(path, json=invalid).status_code == 422
    assert client.get(path).json() == saved

    report = dict(request_id=str(uuid4()), route_id=original, itinerary_id=saved["id"],
                  section=section, kind="closure", note="从入口起的这段施工")
    receipt = client.post("/api/route-feedback", json=report)
    assert receipt.status_code == 201
    assert receipt.json()["status"] == "pending"

    valid = dict(revision=saved["revision"], replacement=dict(route_id=replacement, section=section))
    accepted = client.patch(path, json=valid)
    assert accepted.status_code == 200
    assert accepted.json()["revision"] == saved["revision"] + 1
    assert accepted.json()["plan"]["route_id"] == replacement
    assert client.get(path).json() == accepted.json()
    assert client.patch(path, json=valid).status_code == 409
    assert client.post("/api/route-feedback", json=report).json() == receipt.json()
    assert client.post("/api/route-feedback", json=dict(report, kind="other")).status_code == 422
    engine = database_engine(database)
    try:
        with Session(engine) as session:
            row = session.get(RouteFeedbackRow, receipt.json()["id"])
            assert row.details["geometry"] == track["segments"][0][38:40]
            assert len(row.details["osm_node_ids"]) == 2
    finally:
        engine.dispose()


def test_review_authorization_expiry_and_revocation_control_shared_routes(client):
    from app.services.feedback import CHINA_TIME

    review = "/api/route-feedback/review"
    anonymous = TestClient(client.app)
    assert anonymous.get(review).status_code == 401
    assert client.get("/review").status_code == 200
    today = datetime.now(CHINA_TIME).date()
    route_id = "od-bafen-east-bafen-ridge-1"
    alternative = "od-bafen-east-bafen-ridge-2"
    url = "/api/recommendations?start_id=bafen-east&end_id=bafen-ridge"
    prefs = dict(PREFERENCES, region="武汉江夏三山", mode="light", days=1, limit=8, date=today.isoformat())
    track = client.get(f"/api/routes/{route_id}/map").json()
    section = dict(track_version=track["track_version"], segment_index=0, start_edge=38, end_edge=39)
    saved = client.post("/api/itineraries", json={"route_id": route_id, "preferences": prefs}).json()
    saved_url = "/api/itineraries/" + saved["id"]

    def submit(kind):
        submission = dict(request_id=str(uuid4()), route_id=route_id, section=section, kind=kind, note="用户原始说明")
        response = client.post("/api/route-feedback", json=submission)
        assert response.status_code == 201
        return response.json()["id"]

    def recommend(date=today):
        return client.post(url, json=dict(prefs, date=date.isoformat())).json()

    rejected = submit("closure")
    assert len(recommend()) == 3
    assert client.post(f"{review}/{rejected}", json=dict(
        revision=1, action="reject", reason="审核后确认未封闭",
    )).json()["status"] == "rejected"
    assert len(recommend()) == 3
    report = submit("closure")
    approval = dict(revision=1, action="approve", reason="审核后的公告说明", evidence_url="https://example.org/notice",
                    valid_through=today.isoformat())
    assert client.post(f"{review}/{report}", json=dict(
        approval, valid_through=(today - timedelta(days=1)).isoformat(),
    )).status_code == 422
    assert anonymous.post(f"{review}/{report}", json=approval).status_code == 401
    published = client.post(f"{review}/{report}", json=approval)
    assert published.status_code == 200
    assert published.json()["revision"] == 2
    assert [plan["route_id"] for plan in recommend()] == [alternative]
    explained = client.post(url + "&explain=true", json=prefs).json()
    assert explained["diagnostics"]["closed"] == 2
    assert {plan["route_id"] for plan in explained["closed_plans"]} == {route_id, "od-bafen-east-bafen-ridge-3"}
    assert explained["closed_plans"][0]["road_notices"][0]["geometry"]
    compact = client.post(url + "&explain=true&compact=true", json=prefs).json()
    assert [card["route"]["id"] for card in compact["plans"]] == [alternative]
    assert len(compact["notice_catalog"]) == 1
    assert "days" not in compact["closed_plans"][0]
    assert compact["closed_plans"][0]["notice_ids"] == [report]
    detail = client.post("/api/plans/preview?include_closed=true", json={"route_id": route_id, "preferences": prefs})
    assert detail.status_code == 200 and detail.json()["closed"] and detail.json()["road_notices"][0]["geometry"]
    assert client.post("/api/plans/preview", json={"route_id": route_id, "preferences": prefs}).status_code == 422
    reverse = client.post("/api/recommendations?start_id=bafen-ridge&end_id=bafen-east", json=prefs).json()
    assert len(reverse) == 1
    assert len(recommend(today + timedelta(days=1))) == 3
    notice = client.get(saved_url).json()["plan"]["road_notices"][0]
    assert notice["summary"] == approval["reason"]
    assert notice["valid_through"] == today.isoformat()
    assert client.post("/api/itineraries", json={"route_id": route_id, "preferences": prefs}).status_code == 422
    revoke = dict(revision=2, action="revoke", reason="来源更正，撤回原公告")
    assert client.post(f"{review}/{report}", json=dict(revoke, revision=1)).status_code == 409
    result = client.post(f"{review}/{report}", json=revoke).json()
    assert [event["action"] for event in result["audit"]] == ["approve", "revoke"]
    assert len(recommend()) == 3
    assert client.get(saved_url).json()["plan"]["road_notices"] == []

    construction = submit("construction")
    approval_without_link = {key: value for key, value in approval.items() if key != "evidence_url"}
    assert client.post(f"{review}/{construction}", json=approval_without_link).status_code == 200
    visible = recommend()
    assert len(visible) == 3
    notice = next(plan for plan in visible if plan["route_id"] == route_id)["road_notices"][0]
    assert notice["kind"] == "construction"
    assert notice["evidence_url"] is None and len(notice["geometry"]) >= 2


def test_regions_and_wudang_same_endpoint_routes(client):
    regions = {row["name"]: row for row in client.get("/api/regions").json()}
    assert "青溪演示区" not in regions
    assert client.get("/api/routes", params={"region": "青溪演示区"}).json() == []
    assert client.post("/api/recommendations", json=PREFERENCES).json() == []
    assert regions["武汉东湖"]["has_endpoint_pairs"]
    wudang = regions["十堰武当山"]
    assert wudang["has_endpoint_pairs"] and not wudang["has_catalog_segments"]
    assert wudang["route_count"] > 400 and wudang["max_days"] == {"light": 3, "heavy": 1}

    pairs = client.get("/api/endpoint-pairs", params={"region": "十堰武当山"}).json()
    assert len(pairs) > 200
    assert len({pair["start_id"] for pair in pairs}) == 18
    for end, days in (("golden-gate", 2), ("qiongtai", 3)):
        start = "nanyan-palace"
        prefs = dict(PREFERENCES, region="十堰武当山", mode="light", days=days, limit=10)
        plans = client.post(f"/api/recommendations?start_id={start}&end_id={end}", json=prefs).json()
        assert len(plans) >= 2
        for plan in plans:
            assert len(plan["days"]) == days
            assert all(day["night"] for day in plan["days"][:-1])
            assert all(first["end"] == second["start"] for first, second in zip(plan["days"], plan["days"][1:]))
        assert client.post("/api/recommendations", json=dict(prefs, mode="heavy")).json() == []
    legacy_pair = next(pair for pair in pairs if (pair["start_id"], pair["end_id"]) == ("chaotian", "golden-gate"))
    assert legacy_pair["options"] >= 2
    assert (legacy_pair["start_name"], legacy_pair["end_name"]) == ("朝天宫岔口", "金顶入口")
    conditions = dict(PREFERENCES, region="十堰武当山", mode="light", days=1, unit="hours", limit=3)
    url = "/api/recommendations?start_id=chaotian&end_id=golden-gate"
    response = client.post(url, json=conditions)
    assert response.status_code == 200
    plans = response.json()
    assert [plan["route_name"] for plan in plans] == ["武当山清神道", "武当山明神道"]
    assert [plan["peak_minutes"] for plan in plans] == [95, 120]
    assert [plan["days"][0]["uses_reference_time"] for plan in plans] == [False, True]
    assert all(plan["days"][0]["ascent_meters"] > 100 for plan in plans)
    assert client.post(url, json=dict(conditions, limit=1.5)).json() == []
    assert [p["route_id"] for p in client.post(url, json=dict(conditions, limit=1.75)).json()] == ["wudang-qing-trail"]
    ordinary = client.post("/api/recommendations", json=conditions).json()
    assert {"wudang-qing-trail", "wudang-ming-trail", "od-nanyan-trail-chaotian-1"} <= {
        p["route_id"] for p in ordinary
    }
    tracks = [client.get(f"/api/routes/{plan['route_id']}/map").json() for plan in plans]
    assert tracks[0]["nodes"] == tracks[1]["nodes"]
    assert tracks[0]["segments"] != tracks[1]["segments"]

    for start, names, count in [
        ("nanyan-trail", {"南岩登山口", "金顶入口"}, 2),
        ("qiongtai", {"琼台登山口", "金顶入口"}, 1),
    ]:
        plans_from_start = client.post(
            f"/api/recommendations?start_id={start}&end_id=golden-gate",
            json=dict(conditions, limit=20),
        ).json()
        assert len(plans_from_start) == count
        for plan in plans_from_start:
            assert plan["route"]["weather_point"]
            assert {node["name"] for node in plan["route"]["nodes"]} == names
            assert plan["days"][0]["ascent_meters"] > 0

    saved = client.post("/api/itineraries", json={"route_id": plans[1]["route_id"], "preferences": conditions})
    assert saved.status_code == 201
    itinerary_id = saved.json()["id"]
    assert client.get(f"/api/itineraries/{itinerary_id}/map").json() == tracks[1]


def test_newly_imported_region_is_available_without_frontend_changes(client, database):
    engine = database_engine(database)
    try:
        route = load_curated(BACKEND_DIR / "data/seeds/wudang_walks.json")[0]
        imported = route.model_copy(update={"id": "region-discovery-test", "region": "新导入地区"})
        import_routes(engine, [imported])
    finally:
        engine.dispose()
    regions = {row["name"]: row for row in client.get("/api/regions").json()}
    assert regions["新导入地区"]["has_endpoint_pairs"]
    assert regions["新导入地区"]["route_count"] == 1
    assert regions["新导入地区"]["max_days"] == {"light": 1, "heavy": 1}
    assert client.get("/api/endpoint-pairs", params={"region": "新导入地区"}).json()[0]["options"] == 1


def test_elevation_enrichment_keeps_known_ascent_when_one_span_is_unknown():
    from app.domain.planner import ItineraryPlanner, Preferences

    route = load_curated(BACKEND_DIR / "data/seeds/original_routes.json")[0]
    route.segments[0].ascent_meters = 300
    route.segments[1].ascent_meters = None
    conditions = Preferences.model_validate(dict(PREFERENCES, days=1, mode="light", unit="hours", limit=5))
    day = ItineraryPlanner(route, conditions).summarize(0, 2)
    assert day.ascent_meters is None
    assert day.estimate_basis == "partial_elevation"
    assert day.estimated_minutes == 190


def test_list_and_map_batch_are_separate_and_catalog_is_opt_in(client):
    listing = client.get("/api/routes").json()
    assert all("segments" not in row and "nodes" not in row for row in listing)
    assert client.get("/api/routes/maps", params=[("ids", "wudang-qing-trail"), ("ids", "unknown")]).json() == {
        "wudang-qing-trail": client.get("/api/routes/wudang-qing-trail/map").json(),
    }
    assert client.get("/api/routes/maps").status_code == 422
    assert client.get("/api/routes/maps", params=[("ids", "qingxi")] * 13).status_code == 422

    conditions = dict(PREFERENCES, region="武汉东湖", days=1, mode="light", unit="hours", limit=5)
    ordinary = client.post("/api/recommendations", json=conditions).json()
    assert all(not plan["route"]["is_catalog_segment"] for plan in ordinary)
    assert ordinary[0]["days"][0]["estimate_basis"] == "elevation"
    published = next(plan for plan in ordinary if plan["route_id"] == "shuxiang")
    assert published["time_limit_unconfirmed"]
    assert published["days"][0]["estimate_basis"] == "distance_only"
    bulk = client.post("/api/recommendations?catalog_only=true", json=conditions).json()
    assert len(bulk) == 86
    assert all(plan["route"]["is_catalog_segment"] for plan in bulk)
    assert all(plan["days"][0]["ascent_meters"] is not None and not plan["time_limit_unconfirmed"] for plan in bulk)


def test_elevation_catalog_checks_geometry_and_preserves_existing_values(client, database):
    from app.persistence.models import SegmentRow
    from app.services.elevation_catalog import apply_elevation_catalog

    engine = database_engine(database)
    catalog = BACKEND_DIR / "data" / "east_lake_elevations.json"
    try:
        with Session(engine) as session, session.begin():
            computed = session.get(SegmentRow, ("od-botanical-forest-west-1", 0))
            adjusted = session.get(SegmentRow, ("od-botanical-forest-west-2", 0))
            missing = session.get(SegmentRow, ("od-botanical-forest-west-3", 0))
            assert computed.details["ascent_meters"] > 0
            computed.details = {**computed.details, "ascent_meters": 501}
            adjusted.details = {**adjusted.details, "geometry": [], "ascent_meters": None}
            missing.details = {**missing.details, "ascent_meters": None}
        apply_elevation_catalog(engine, catalog)
        with Session(engine) as session:
            assert session.get(SegmentRow, ("od-botanical-forest-west-1", 0)).details["ascent_meters"] == 501
            assert session.get(SegmentRow, ("od-botanical-forest-west-2", 0)).details["ascent_meters"] is None
            assert session.get(SegmentRow, ("od-botanical-forest-west-3", 0)).details["ascent_meters"] > 0
    finally:
        engine.dispose()


def test_multi_day_fallback_preserves_constraints_and_real_route_data(client):
    options = {
        "explain": True, "single_day_fallback": True,
        "start_id": "botanical", "end_id": "forest-west",
    }
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=7, limit=15)
    result = client.post("/api/recommendations", params=options, json=preferences).json()
    assert result["fallback_from_days"] == 7
    assert result["requested_diagnostics"]["insufficient_overnights"] > 0
    assert len(result["plans"]) >= 3
    for plan in result["plans"]:
        assert plan["preferences"] == {**preferences, "days": 1, "novice": True}
        assert plan["route"]["source_kind"] == "osm"
        assert len(plan["days"]) == 1 and plan["days"][0]["night"] is None
        assert plan["route"]["endpoint_pair"]["start_id"] == options["start_id"]
        assert plan["route"]["endpoint_pair"]["end_id"] == options["end_id"]
    supported_options = {**options, "end_id": "chu-gate"}
    supported_request = dict(preferences, days=2, limit=3)
    supported = client.post("/api/recommendations", params=supported_options, json=supported_request).json()
    assert 2 in supported["requested_diagnostics"]["supported_days"]
    assert supported["fallback_from_days"] == 2 and len(supported["plans"]) >= 2
    assert all(plan["total_distance_meters"] <= 3000 for plan in supported["plans"])
    restricted = client.post("/api/recommendations", params=options, json=dict(preferences, limit=0.5)).json()
    assert restricted["fallback_from_days"] == 7 and restricted["plans"] == []


def test_other_days_are_only_suggested_for_an_empty_query(client):
    options = {
        "explain": True, "alternative_days": True,
        "start_id": "baima-greenway", "end_id": "east-lake-eye",
    }
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=7, limit=5, unit="hours")
    result = client.post("/api/recommendations", params=options, json=preferences).json()
    assert result["plans"] == []
    groups = result["alternative_day_groups"]
    assert [group["days"] for group in groups] == [1, 2, 3]
    for group in groups:
        assert group["plans"]
        for plan in group["plans"]:
            assert plan["preferences"] == {**preferences, "days": group["days"], "novice": True}
            assert len(plan["days"]) == group["days"]
            assert all(day["estimated_minutes"] <= 300 for day in plan["days"])
            assert plan["route"]["endpoint_pair"]["start_id"] == options["start_id"]
            assert plan["route"]["endpoint_pair"]["end_id"] == options["end_id"]

    exact = client.post("/api/recommendations", params=options, json=dict(preferences, days=2)).json()
    assert exact["plans"] == groups[1]["plans"]
    assert exact["alternative_day_groups"] == []

    compact = client.post("/api/recommendations", params={**options, "compact": True}, json=preferences).json()
    for group, original in zip(compact["alternative_day_groups"], groups, strict=True):
        assert group["days"] == original["days"]
        assert [card["route"]["id"] for card in group["plans"]] == [plan["route_id"] for plan in original["plans"]]
        for card, plan in zip(group["plans"], original["plans"], strict=True):
            assert "days" not in card and "alternatives" not in card
            assert card["peak_minutes"] == plan["peak_minutes"]
            assert card["total_distance_meters"] == plan["total_distance_meters"]

    strict = client.post("/api/recommendations", params=options, json=dict(preferences, limit=0.5)).json()
    assert strict["plans"] == strict["alternative_day_groups"] == []


def test_other_days_are_recommended_when_the_daily_limit_excludes_the_requested_days(client):
    options = {
        "explain": True, "alternative_days": True,
        "start_id": "botanical", "end_id": "chu-gate",
    }
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=2, limit=3)
    result = client.post("/api/recommendations", params=options, json=preferences).json()
    assert 2 in result["diagnostics"]["supported_days"]
    assert not result["plans"]
    single_day = next(group for group in result["alternative_day_groups"] if group["days"] == 1)
    assert len(single_day["plans"]) >= 2
    assert all(plan["total_distance_meters"] <= 3000 for plan in single_day["plans"])


    single_day_options = {**options, "end_id": "forest-south"}
    single_day_request = dict(preferences, days=1, limit=5)
    too_long = client.post("/api/recommendations", params=single_day_options, json=single_day_request).json()
    assert not too_long["plans"]
    groups = too_long["alternative_day_groups"]
    assert [group["days"] for group in groups] == [2, 3]
    assert all(day["distance_meters"] <= 5000 for group in groups for plan in group["plans"] for day in plan["days"])


def test_retry_save_after_lost_response_is_idempotent_per_user(client):
    first = dict(PLAN, request_id=str(uuid4()))
    a = client.post("/api/itineraries", json=first)
    assert a.status_code == 201, a.text
    retry = client.post("/api/itineraries", json=first)
    assert retry.status_code == 201 and retry.json() == a.json()
    assert len(client.get("/api/itineraries").json()) == 1
    another = TestClient(client.app)
    assert another.post("/api/auth/register", json={
        "username": "retry_user", "password": "a-sample-password",
    }).status_code == 201
    b = another.post("/api/itineraries", json=first)
    assert b.status_code == 201 and b.json()["id"] != a.json()["id"]
    assert another.get("/api/itineraries/" + a.json()["id"]).status_code == 404
    assert client.post("/api/itineraries", json=dict(PLAN, request_id=str(uuid4()))).json()["id"] != a.json()["id"]
    assert client.post("/api/auth/logout").status_code == 204
    assert client.post("/api/auth/logout").status_code == 204
    assert client.post("/api/itineraries", json=first).status_code == 401
