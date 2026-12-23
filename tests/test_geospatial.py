import networkx as nx
import pytest

from components.geo_map import map_data
from core.network import decode_polyline, distance, google_reference, route_geometry
from core.osm_import import load_extract
from core.routing import overlap, paths
from core.scenarios import segment_distance
from core.simulation import preset, run
from core.traffic import closed


def test_bundled_pune_shapes_match_solver_and_blocked_routes(monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("The bundled Pune preset must not need the network")

    monkeypatch.setattr("core.network.requests.get", no_network)
    graph, stations, cfg = preset("B", real=True)
    assert graph.graph["source"].startswith("OpenStreetMap")
    assert graph.number_of_nodes() > 500
    assert len({d["edge_id"] for _, _, d in graph.edges(data=True)}) == graph.number_of_edges()
    result = run(graph, stations, cfg, trace=True)
    recommended = result.recommended
    assert recommended and result.reference.driven.blocked
    assert len(result.routes) >= 2
    assert overlap(result.routes[0].legs[0], result.routes[1].legs[0], graph) <= .70
    assert not any(pair in event.blocked for event in result.events for leg in recommended.legs
                   for pair in zip(leg, leg[1:]))
    scene = map_data(graph, stations, cfg, result, recommended)
    shape = next(line["path"] for line in scene["lines"] if line["group"] == "Recommended")
    assert shape == route_geometry(graph, recommended.legs[0])
    assert len(shape) > len(recommended.legs[0])
    assert sum(distance(a, b) for a, b in zip(shape, shape[1:])) == pytest.approx(recommended.driven.metres, rel=1e-5)
    assert recommended.driven.trace[-1][1] == pytest.approx(recommended.driven.metres / 1000)
    reference_edge = result.reference.driven.blocked
    event = result.events[0]
    geo = graph.edges[reference_edge]["geometry"]
    assert min(segment_distance(event.center, a, b) for a, b in zip(geo, geo[1:])) <= event.radius
    assert closed(result.events, reference_edge, event.start, event.start + 60)
    assert not closed(result.events, reference_edge, event.end, event.end + 60)


def test_xml_import_stitches_intersection_and_keeps_curve_and_speed():
    data = b"""<osm>
      <node id="1" lat="18.51" lon="73.84"/>
      <node id="2" lat="18.511" lon="73.841"/>
      <node id="3" lat="18.513" lon="73.841"/>
      <node id="4" lat="18.514" lon="73.842"/>
      <node id="5" lat="18.514" lon="73.844"/>
      <way id="a"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/>
      <tag k="highway" v="primary"/><tag k="oneway" v="yes"/><tag k="maxspeed" v="30 mph"/></way>
      <way id="b"><nd ref="3"/><nd ref="5"/><tag k="highway" v="residential"/></way></osm>"""
    graph = load_extract("test.osm", data)
    assert graph.has_edge("1", "3") and not graph.has_edge("3", "1")
    assert graph.has_edge("5", "3") and graph.has_edge("3", "5")
    assert graph.edges["1", "3"]["geometry"][1] == (18.511, 73.841)
    assert graph.edges["1", "3"]["maxspeed"] == pytest.approx(48.28032)


def test_graphml_parallel_arcs_remain_distinct_loopless_paths():
    original = nx.MultiDiGraph(crs="EPSG:4326")
    original.add_node("a", x=73.84, y=18.51)
    original.add_node("b", x=73.85, y=18.51)
    original.add_edge("a", "b", key="upper", highway="primary", length=1300.,
                      geometry="LINESTRING (73.84 18.51, 73.845 18.513, 73.85 18.51)")
    original.add_edge("a", "b", key="lower", highway="secondary", length=1700.,
                      geometry="LINESTRING (73.85 18.51, 73.845 18.504, 73.84 18.51)")
    content = "\n".join(nx.generate_graphml(original)).encode()
    graph = load_extract("test.graphml", content)
    alternatives = paths(graph, "a", "b", (), 0)
    assert len(alternatives) == 2
    assert not nx.has_path(graph, "b", "a")
    assert overlap(*alternatives, graph) == 0
    values = sorted(sum(graph.edges[pair]["length"] for pair in zip(p, p[1:])) for p in alternatives)
    assert values == [1300., 1700.]
    assert all(route_geometry(graph, path)[0] == (18.51, 73.84) for path in alternatives)
    assert len({d["edge_id"] for _, _, d in graph.edges(data=True)}) == 3


def test_google_reference_polyline_is_separate(monkeypatch):
    encoded = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
    assert decode_polyline(encoded) == [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    with pytest.raises(ValueError):
        decode_polyline("_")

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"routes": [{"polyline": {"encodedPolyline": encoded}, "distanceMeters": 1123, "duration": "180s"}]}

    def post(url, **kwargs):
        assert "encodedPolyline" in kwargs["headers"]["X-Goog-FieldMask"]
        return Response()

    monkeypatch.setattr("core.network.requests.post", post)
    result = google_reference((18.5, 73.8), (18.6, 73.9), "test")
    assert result == {"distance": 1.123, "minutes": 3., "geometry": decode_polyline(encoded)}

