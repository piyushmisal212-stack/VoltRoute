"""Turn a bounded OSM extract into a directed graph for the existing solver."""
import json
import re
from collections import Counter
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

import networkx as nx

from .network import distance, edge

SPEEDS = {"motorway": 85, "trunk": 65, "primary": 50, "secondary": 42,
          "tertiary": 35, "residential": 25, "unclassified": 30, "living_street": 15,
          "service": 20}
SOURCE = "OpenStreetMap contributors · ODbL"


def road_type(value):
    for token in re.findall(r"[a-z_]+", str(value)):
        if token.removesuffix("_link") in SPEEDS:
            return token
    return None


def speed_limit(value):
    match = re.search(r"(\d+(?:\.\d+)?)\s*(mph)?", str(value), re.I)
    return (float(match[1]) * (1.609344 if match[2] else 1)) if match and float(match[1]) > 0 else None


def drivable(tags):
    access = tags.get("motorcar", tags.get("motor_vehicle", tags.get("vehicle", tags.get("access"))))
    return road_type(tags.get("highway")) and access not in {"private", "no"}


def xml_payload(content):
    root = ElementTree.fromstring(content)
    points = {node.attrib["id"]: {"lat": float(node.attrib["lat"]), "lon": float(node.attrib["lon"])}
              for node in root.findall("node")}
    ways = []
    for way in root.findall("way"):
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in way.findall("tag")}
        if drivable(tags):
            ids = [nd.attrib["ref"] for nd in way.findall("nd")]
            if len(ids) >= 2 and all(node in points for node in ids):
                ways.append({"id": way.attrib["id"], "tags": tags, "nodes": ids,
                             "geometry": [points[node] for node in ids]})
    return {"elements": ways, "timestamp": root.findtext("meta") or root.attrib.get("generator", "OSM XML")}


def add_road(graph, u, v, uid, shape, kind, name, limit, speed=None, length=None):
    """Use shape points as intermediate graph nodes only to disambiguate parallel arcs."""
    suffix = str(uid)
    length = length or sum(distance(a, b) for a, b in zip(shape, shape[1:]))
    if length <= 0 or u == v:
        return
    attrs = {"highway": kind, "name": name, "maxspeed": limit, "road_id": suffix}
    speed = speed or limit or SPEEDS[kind.removesuffix("_link")]
    if graph.has_edge(u, v):
        distance_along = [0.]
        for a, b in zip(shape, shape[1:]):
            distance_along.append(distance_along[-1] + distance(a, b))
        midpoint = distance_along[-1] / 2
        if midpoint <= 0:
            return
        i = next(i for i in range(1, len(shape)) if distance_along[i] >= midpoint)
        a, b = shape[i - 1], shape[i]
        f = (midpoint - distance_along[i - 1]) / (distance_along[i] - distance_along[i - 1])
        point = tuple(a[j] + f * (b[j] - a[j]) for j in range(2))
        key = f"parallel:{u}:{v}:{suffix}"
        graph.add_node(key, point=point, label=name or "Parallel road", connector=True)
        for start, end, geometry, part in ((u, key, (*shape[:i], point), 1), (key, v, (point, *shape[i:]), 2)):
            edge(graph, start, end, speed, length / 2, geometry=geometry, edge_id=f"{suffix}:{part}", **attrs)
    else:
        edge(graph, u, v, speed, length, geometry=shape, edge_id=suffix, **attrs)


def parse_osm(payload):
    graph = nx.DiGraph(source=SOURCE, area="Central Pune")
    ways = [w for w in payload["elements"] if w.get("type", "way") == "way" and drivable(w.get("tags", {}))]
    junctions = Counter(str(node) for way in ways for node in way["nodes"])
    for way_index, way in enumerate(ways):
        tags = way["tags"]
        kind = road_type(tags["highway"])
        name = tags.get("name", "")
        limit = speed_limit(tags.get("maxspeed"))
        ids = list(map(str, way["nodes"]))
        points = [(float(p["lat"]), float(p["lon"])) for p in way["geometry"]]
        if len(ids) != len(points):
            raise ValueError("OSM way node and geometry lengths differ.")
        indices = [i for i, node in enumerate(ids) if i == 0 or i == len(ids) - 1 or junctions[node] > 1]
        if len(indices) == 2 and ids[0] == ids[-1] and len(ids) > 3:
            indices.insert(1, len(ids) // 2)
        for i in indices:
            graph.add_node(ids[i], point=points[i], label=name or f"OSM node {ids[i]}")
        direction = tags.get("oneway:motorcar", tags.get("oneway:motor_vehicle", tags.get("oneway", "yes" if
                             kind in {"motorway", "motorway_link"} or tags.get("junction") in {"roundabout", "circular"} else "no")))
        for i, j in zip(indices, indices[1:]):
            u, v = ids[i], ids[j]
            shape = tuple(points[i:j + 1])
            uid = f"{way.get('id', way_index)}:{i}"
            if direction not in {"-1", "reverse"}:
                add_road(graph, u, v, f"{uid}:f", shape, kind, name, limit)
            if direction not in {"yes", "1", "true"}:
                add_road(graph, v, u, f"{uid}:r", shape[::-1], kind, name, limit)
    return check(graph)


def check(graph):
    graph.remove_nodes_from(list(nx.isolates(graph)))
    if not graph.edges:
        raise ValueError("The extract contains no routable roads.")
    return graph


def graphml(content):
    raw = nx.read_graphml(BytesIO(content), force_multigraph=True)
    graph = nx.DiGraph(source=SOURCE, area="Central Pune")
    for node, data in raw.nodes(data=True):
        point = (float(data["y"]), float(data["x"]))
        if abs(point[0]) > 90 or abs(point[1]) > 180:
            raise ValueError("GraphML must use WGS84 coordinates.")
        graph.add_node(node, point=point, label=str(data.get("name", f"OSM node {node}")))
    for u, v, key, data in raw.edges(keys=True, data=True):
        kind = road_type(data.get("highway", "unclassified"))
        if not kind or data.get("access") in {"no", "private"}:
            continue
        a, b = graph.nodes[u]["point"], graph.nodes[v]["point"]
        wkt = data.get("geometry", "")
        shape = tuple((float(xy[1]), float(xy[0])) for xy in
                      (part.strip().split() for part in wkt[wkt.find("(") + 1:wkt.rfind(")")].split(","))) if wkt.upper().startswith("LINESTRING") else (a, b)
        if distance(a, shape[-1]) < distance(a, shape[0]):
            shape = shape[::-1]
        limit = speed_limit(data.get("maxspeed"))
        speed = float(data.get("speed_kph", 0)) or None
        metres = float(data.get("length", 0)) or None
        uid = f"{u}:{v}:{key}"
        direction = str(data.get("oneway", "")).lower()
        if raw.is_directed() or direction != "-1":
            add_road(graph, u, v, uid, shape, kind, data.get("name", ""), limit, speed, metres)
        if not raw.is_directed() and direction not in {"true", "yes", "1"}:
            add_road(graph, v, u, uid + ":r", shape[::-1], kind, data.get("name", ""), limit, speed, metres)
    return check(graph)


def load_extract(name, content):
    suffix = Path(name).suffix.lower()
    if suffix == ".graphml":
        return graphml(content)
    return parse_osm(xml_payload(content) if suffix in {".osm", ".xml"} else json.loads(content))


def extract_chargers(content):
    """Import mapped station locations as unavailable until manually confirmed."""
    stations = []
    for node in ElementTree.fromstring(content).iter("node"):
        tags = {tag.get("k"): tag.get("v", "") for tag in node.findall("tag")}
        if tags.get("amenity") != "charging_station":
            continue
        connector = next((name for key, name in (("socket:type2_combo", "CCS2"), ("socket:type2", "Type 2"),
                                                ("socket:chademo", "CHAdeMO"))
                          if tags.get(key, "0") not in {"0", "no"}), "CCS2")
        stations.append({"name": tags.get("name") or f"OSM station {node.attrib['id']}",
                         "latitude": float(node.attrib["lat"]), "longitude": float(node.attrib["lon"]),
                         "power_kW": 50., "connector": connector, "available": False})
    return stations[:20]

