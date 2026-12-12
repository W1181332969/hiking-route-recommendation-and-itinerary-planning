
import pytest
from fastapi.testclient import TestClient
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


@pytest.fixture
def database(tmp_path):
    return tmp_path / "hiking.sqlite3"


@pytest.fixture
def client(database):
    with TestClient(create_app(Settings(database, BACKEND_DIR.parent))) as test_client:
        yield test_client


def test_standalone_api(database):
    with TestClient(create_app(Settings(database, None))) as client:
        assert client.get("/").status_code == 404
        routes = client.get("/api/routes", params={"region": "武汉东湖"}).json()
        assert {route["id"] for route in routes} == {"shuxiang", "east-lake-huzhong", "east-lake-hushan"}
        assert client.get("/api/routes/shuxiang").json()["segments"][0]["ascent_meters"] is None
        assert client.get("/api/routes/missing").status_code == 404


def test_legacy_uses_database_and_original_page(client, database):
    frontend = BACKEND_DIR.parent
    assert client.get("/").content == (frontend / "index.template.html").read_bytes()
    assert client.get("/app.mjs").content == (frontend / "app.mjs").read_bytes()
    route = load_curated(BACKEND_DIR / "data/seeds/east_lake_published.json")[0]
    new_route = route.model_copy(update={"id": "additional-east-lake"})
    engine = database_engine(database)
    try:
        import_routes(engine, [new_route])
    finally:
        engine.dispose()
    module = client.get("/routes.mjs")
    assert module.headers["cache-control"] == "no-store"
    assert '"id": "additional-east-lake"' in module.text
    assert '"id": "additional-east-lake"' not in (frontend / "routes.mjs").read_text(encoding="utf-8")
    assert client.get("/data/seeds/original_routes.json").status_code == 404


def test_sourced_single_day_and_limit(client):
    preferences = dict(PREFERENCES, region="武汉东湖", mode="light", days=1, limit=8)
    response = client.post("/api/recommendations", json=preferences)
    assert response.status_code == 200
    results = response.json()
    assert [result["route_id"] for result in results] == ["shuxiang", "east-lake-huzhong"]
    assert results[0]["estimated_without_full_ascent"]
    assert results[0]["days"][0]["night"] is None
    assert client.post("/api/recommendations", json=dict(preferences, days=2)).json() == []
    assert client.post("/api/recommendations", json=dict(preferences, limit=1)).json() == []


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
    updated = client.patch(url, json={"revision": 1, "camp_change": change}).json()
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
    with TestClient(create_app(Settings(database, None))) as reopened:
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
