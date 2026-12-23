import hashlib
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

import networkx as nx
import requests

from .settings import WRITABLE, offline_mode

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Station:
    node: str
    name: str
    power: float
    connector: str = "CCS2"
    available: bool = True


def distance(a, b):
    """Great-circle distance for (latitude, longitude) in metres."""
    lat1, lat2 = map(math.radians, (a[0], b[0]))
    dlat = lat2 - lat1
    dlon = math.radians(b[1] - a[1])
    h = math.sin(dlat / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2)**2
    return 12742000 * math.asin(min(1, math.sqrt(h)))


def edge(graph, u, v, speed, length=None, stops=0, accessible=True, geometry=None, **metadata):
    points = geometry or (graph.nodes[u]["point"], graph.nodes[v]["point"])
    length = sum(distance(a, b) for a, b in zip(points, points[1:])) if length is None else length
    if length > 0:
        graph.add_edge(u, v, length=length, speed=speed, geometry=points,
                       time=length / (speed / 3.6), stops=stops,
                       accessible=accessible, disruption="normal", **metadata)


def nearest(graph, point):
    return min((node for node, data in graph.nodes(data=True) if not data.get("connector")),
               key=lambda node: distance(graph.nodes[node]["point"], point))


def route_geometry(graph, path):
    points = []
    for pair in zip(path, path[1:]):
        shape = graph.edges[pair]["geometry"]
        points.extend(shape[1:] if points and points[-1] == shape[0] else shape)
    return points or [graph.nodes[path[0]]["point"]]


def route_position(graph, legs, metres):
    for leg in legs:
        for pair in zip(leg, leg[1:]):
            data = graph.edges[pair]
            if metres <= data["length"]:
                parts = list(zip(data["geometry"], data["geometry"][1:]))
                lengths = [distance(a, b) for a, b in parts]
                along = max(0, metres) * sum(lengths) / data["length"]
                for (a, b), length in zip(parts, lengths):
                    if length > 0 and along <= length:
                        return tuple(p + (q - p) * along / length for p, q in zip(a, b))
                    along -= length
                return data["geometry"][-1]
            metres -= data["length"]
    return graph.nodes[legs[-1][-1]]["point"]


def snap_stations(stations, previous, current):
    return [replace(s, node=nearest(current, previous.nodes[s.node]["point"])) for s in stations]


def version(graph):
    data = (graph.graph["source"], sorted(graph.nodes(data="point")),
            sorted((u, v, d["length"], d["speed"], d["stops"], d["accessible"], d["geometry"], d.get("edge_id"))
                   for u, v, d in graph.edges(data=True)))
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()[:16]


def offline(area):
    data = json.loads((ROOT / "data" / "demo_networks.json").read_text(encoding="utf-8"))[area]
    graph = nx.DiGraph(source="Offline demonstration · illustrative road graph", area=area)
    for key, lat, lon, label in data["nodes"]:
        graph.add_node(key, point=(lat, lon), label=label)
    for u, v, speed, km, stops in data["roads"]:
        for start, end in ((u, v), (v, u)):
            edge(graph, start, end, speed, km * 1000 if km else None, stops)
    return graph, [Station(*row) for row in data["stations"]]


def parse_osm(payload):
    from .osm_import import parse_osm as load_osm

    return load_osm(payload)


def osm(allow_network=True):
    bundled = ROOT / "data" / "pune-osm.json"
    cache = WRITABLE / ".cache" / "pune-overpass-v1.json"
    for extract in (bundled, cache):
        if extract.exists():
            try:
                return parse_osm(json.loads(extract.read_text(encoding="utf-8")))
            except (ValueError, KeyError, OSError):
                continue
    if not allow_network or offline_mode():
        raise FileNotFoundError("No local Central Pune extract is available.")
    query = ('[out:json][timeout:15];way["highway"~"^(motorway|trunk|primary|secondary|'
             'tertiary|residential|unclassified|living_street)(_link)?$"]'
             '(18.502,73.825,18.529,73.874);out geom;')
    response = requests.get("https://ovp.dresel.systems/api-as/interpreter",
                            params={"data": query}, headers={"User-Agent": "MINOR/1.0 MITAOE EV route prototype"},
                            timeout=19)
    response.raise_for_status()
    payload = response.json()
    graph = parse_osm(payload)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload), encoding="utf-8")
    return graph


def google_reference(origin, destination, key, *, report_errors=False):
    def location(point):
        return {"location": {"latLng": {"latitude": point[0], "longitude": point[1]}}}
    try:
        response = requests.post(
            "https://routes.googleapis.com/directions/v2:computeRoutes",
            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask":
                     "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline"},
            json={"origin": location(origin), "destination": location(destination),
                  "travelMode": "DRIVE", "routingPreference": "TRAFFIC_UNAWARE"}, timeout=8)
        response.raise_for_status()
        result = response.json()["routes"][0]
        geometry = decode_polyline(result["polyline"]["encodedPolyline"])
        if len(geometry) < 2:
            return None
        return {"distance": result["distanceMeters"] / 1000,
                "minutes": float(result["duration"].removesuffix("s")) / 60, "geometry": geometry}
    except requests.HTTPError as exc:
        if report_errors:
            status = exc.response.status_code if exc.response is not None else 0
            detail = {400: "The Routes API rejected the request or key.", 401: "The Routes credentials are invalid.",
                      403: "The Routes key or project is restricted. Check API enablement, billing and IP restrictions.",
                      429: "The Google Routes usage quota was reached."}
            raise ValueError(detail.get(status, "Google Routes is temporarily unavailable.")) from None
        return None
    except requests.RequestException:
        if report_errors:
            raise ValueError("Google Routes could not be reached. Check the network connection.") from None
        return None
    except (KeyError, IndexError, ValueError, TypeError):
        return None


def decode_polyline(encoded):
    points = []
    values = [0, 0]
    index = 0
    while index < len(encoded):
        for axis in range(2):
            accum = shift = 0
            while True:
                if index >= len(encoded) or shift > 30 or not 63 <= ord(encoded[index]) <= 126:
                    raise ValueError("Invalid encoded polyline")
                chunk = ord(encoded[index]) - 63
                index += 1
                accum |= (chunk & 31) << shift
                shift += 5
                if chunk < 32:
                    break
            values[axis] += ~(accum >> 1) if accum & 1 else accum >> 1
        points.append(tuple(value / 100000 for value in values))
    return points
