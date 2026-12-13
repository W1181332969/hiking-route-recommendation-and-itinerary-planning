import json

import pytest

pytest.importorskip("osmium")

from app.importers.osm import discover_ways, load_osm


def test_osm_discovers_and_joins_ways_in_travel_order(tmp_path):
    data = tmp_path / "east-lake.osm"
    data.write_text(
        """<osm version="0.6">
        <node id="1" lat="30.55" lon="114.39"/>
        <node id="2" lat="30.56" lon="114.39"/>
        <node id="3" lat="30.57" lon="114.39"/>
        <way id="10"><nd ref="1"/><nd ref="2"/>
          <tag k="name" v="湖边步道"/><tag k="highway" v="footway"/>
        </way>
        <way id="11"><nd ref="3"/><nd ref="2"/>
          <tag k="name" v="湖边步道"/><tag k="highway" v="footway"/><tag k="surface" v="gravel"/>
        </way>
        </osm>""",
        encoding="utf-8",
    )
    path = tmp_path / "ways.json"
    selection = {
        "id": "joined", "name": "示例路", "region": "武汉东湖", "start_name": "入口",
        "end_name": "出口", "way_ids": [10, 11], "start_node_id": 1,
    }
    path.write_text(json.dumps([selection]), encoding="utf-8")
    assert [way["way_id"] for way in discover_ways(data, (30.5, 114.3, 30.6, 114.5))] == [10, 11]
    route = load_osm(data, path)[0]
    assert route.nodes[-1].point.latitude == 30.57
    assert route.segments[1].geometry[0].latitude == 30.56
    assert route.segments[1].rough
    assert route.segments[1].ascent_meters is None
    assert 1100 < route.segments[1].distance_meters < 1120
    path.write_text(json.dumps([dict(selection, way_ids=[10, 99])]), encoding="utf-8")
    with pytest.raises(ValueError, match="99"):
        load_osm(data, path)


def test_network_import_routes_with_reverse_connection(tmp_path):
    from app.importers.osm_network import load_network_routes

    data = tmp_path / "network.osm"
    data.write_text(
        """<osm version="0.6">
        <node id="1" lat="30.55" lon="114.39"/>
        <node id="2" lat="30.56" lon="114.39"/>
        <node id="3" lat="30.57" lon="114.39"/>
        <way id="10"><nd ref="1"/><nd ref="2"/><tag k="highway" v="footway"/></way>
        <way id="11"><nd ref="3"/><nd ref="2"/><tag k="highway" v="footway"/></way>
        </osm>""",
        encoding="utf-8",
    )
    path = tmp_path / "network.json"
    selection = {
        "id": "connected", "name": "示例路线", "region": "武汉东湖", "surface": "步行道",
        "bounds": [30.5, 114.3, 30.6, 114.5],
        "waypoints": [{"osm_node_id": node, "name": str(node)} for node in [1, 2, 3]],
    }
    path.write_text(json.dumps([selection]), encoding="utf-8")
    model = load_network_routes(data, path)[0]
    assert len(model.segments) == 2
    assert model.segments[0].geometry[-1] == model.segments[1].geometry[0]
    assert model.segments[1].geometry[-1].latitude == 30.57
    selection["bounds"] = [30.5, 114.4, 30.6, 114.5]
    path.write_text(json.dumps([selection]), encoding="utf-8")
    with pytest.raises(ValueError, match="未出现在"):
        load_network_routes(data, path)


def test_bulk_import_filters_private_sidewalk_and_duplicate_geometry(tmp_path):
    from app.importers.osm_catalog import load_catalog

    data = tmp_path / "catalog.osm"
    data.write_text(
        """<osm version="0.6">
        <node id="1" lat="30.55" lon="114.39"/>
        <node id="2" lat="30.56" lon="114.39"/>
        <node id="3" lat="30.57" lon="114.39"/>
        <node id="4" lat="30.58" lon="114.39"/>
        <way id="10"><nd ref="1"/><nd ref="2"/><tag k="highway" v="footway"/></way>
        <way id="11"><nd ref="2"/><nd ref="1"/><tag k="highway" v="footway"/></way>
        <way id="12"><nd ref="2"/><nd ref="3"/><tag k="highway" v="path"/><tag k="access" v="private"/></way>
        <way id="13"><nd ref="3"/><nd ref="4"/><tag k="highway" v="footway"/><tag k="footway" v="sidewalk"/></way>
        </osm>""",
        encoding="utf-8",
    )
    result = load_catalog(data, (30.5, 114.3, 30.6, 114.5), "武汉东湖", 350)
    assert [route.id for route in result] == ["osm-segment-10"]
    assert result[0].is_catalog_segment
    assert result[0].segments[0].geometry
    assert result[0].nodes[0].overnight == []


def test_alternatives_does_not_count_parallel_sidewalks_as_distinct():
    from app.importers.osm_alternatives import distinct

    original = {(5, 10): 500, (5, 11): 500}
    parallel = {(6, 10): 500, (6, 11): 500}
    different = {(5, 10): 500, (8, 14): 550}
    assert not distinct(parallel, original)
    assert distinct(different, original)


def test_expanded_route_pack_preserves_indexed_geometry():
    from app.config import BACKEND_DIR
    from app.importers.curated import load_curated
    from app.services.track_sections import indexed_track

    pack = BACKEND_DIR / "data/seeds/expanded_wudang.json.gz"
    routes = load_curated(pack)
    assert len({route.id for route in routes}) == len(routes)
    selection = [route for route in routes if route.endpoint_pair.start_id == "zixiao"
                 and route.endpoint_pair.end_id == "golden-gate"]
    assert len(selection) >= 2
    signatures = {indexed_track(route).version for route in selection}
    assert len(signatures) == len(selection)
    for route in selection:
        segment = route.segments[0]
        assert len(segment.osm_node_ids) == len(set(segment.osm_node_ids))
        assert segment.ascent_meters is not None
