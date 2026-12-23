"""OSRM provider adapter and bounded route graphs for nationwide evaluation."""
import math
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import networkx as nx
import requests

from .network import distance, edge
from .settings import offline_mode

OSRM = "https://routing.openstreetmap.de/routed-car"
PHOTON = "https://photon.komoot.io/api/"
USER_AGENT = "MINOR/2.0 (MIT Academy of Engineering, local academic EV planner)"
INDIA = (22.1, 79.1)
PRESETS = {
    "Pune → Mumbai": ((18.5204, 73.8567), (19.0760, 72.8777)),
    "Pune → Goa": ((18.5204, 73.8567), (15.4909, 73.8278)),
    "Mumbai → Ahmedabad": ((19.0760, 72.8777), (23.0225, 72.5714)),
    "Delhi → Jaipur": ((28.6139, 77.2090), (26.9124, 75.7873)),
    "Bengaluru → Chennai": ((12.9716, 77.5946), (13.0827, 80.2707)),
}


class ProviderError(ValueError):
    pass


def point(value):
    lat, lon = map(float, value)
    if not (6 <= lat <= 38 and 67 <= lon <= 98):
        raise ValueError("Choose coordinates within the India study area (6–38° N, 67–98° E).")
    return round(lat, 6), round(lon, 6)


def apply_pin(state, mode, location):
    location = point(location)
    if mode in {"origin", "destination"}:
        return {**state, mode: location}
    if mode == "waypoint":
        existing = state.get("waypoints", [])
        if len(existing) >= 6:
            raise ValueError("Up to six delivery waypoints are supported.")
        return {**state, "waypoints": [*existing, location]}
    return state


def endpoint(setting, default):
    url = os.getenv(setting) or default
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ProviderError("The configured provider URL must be an HTTP(S) base URL without credentials or query parameters.")
    return url.rstrip("/")


def get_json(url, params, timeout=12):
    if offline_mode():
        raise ProviderError("Offline mode is enabled. Choose a local graph or open a bundled demonstration.")
    try:
        response = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if response.status_code == 429:
            raise ProviderError("The provider rate or quota limit was reached. Wait or select another endpoint in settings.")
        if response.status_code in {401, 403}:
            raise ProviderError("The provider rejected access. Check endpoint permissions or provider restrictions.")
        # OSRM also returns structured application errors with HTTP 400.
        if response.status_code != 400:
            response.raise_for_status()
        return response.json()
    except requests.Timeout as exc:
        raise ProviderError("The provider timed out. You can retry or use a bundled demonstration.") from exc
    except requests.RequestException as exc:
        raise ProviderError("The provider is unreachable. Check connectivity or use a local graph.") from exc
    except ValueError as exc:
        if isinstance(exc, ProviderError):
            raise
        raise ProviderError("The service did not provide readable route or search data.") from exc


def search(query):
    payload = get_json(endpoint("PHOTON_URL", PHOTON), {"q": query.strip(), "countrycode": "IN", "limit": 6})
    results = []
    for result in payload.get("features", []):
        fields = result["properties"]
        if fields.get("countrycode", "IN").upper() != "IN":
            continue
        lon, lat = result["geometry"]["coordinates"][:2]
        label = ", ".join(dict.fromkeys(str(fields[name]) for name in ("name", "street", "city", "state", "postcode") if fields.get(name)))
        if label:
            results.append((label, point((lat, lon))))
    return results


def fetch(coordinates):
    points = [point(p) for p in coordinates]
    if len(points) < 2 or any(a == b for a, b in zip(points, points[1:])):
        raise ProviderError("Choose distinct origin, destination and adjacent waypoints.")
    base = endpoint("OSRM_BASE_URL", OSRM)
    encoded = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
    payload = get_json(base + "/route/v1/driving/" + encoded,
                       {"alternatives": 3, "overview": "full", "geometries": "geojson",
                        "annotations": "distance,duration", "steps": "false",
                        "radiuses": ";".join(["1500"] * len(points)), "generate_hints": "false"},
                       timeout=18)
    if payload.get("code") == "NoSegment":
        raise ProviderError("A pin is too far from a supported road. Move it closer to an accessible road.")
    if payload.get("code") in {"NoRoute", "NoTrips"}:
        raise ProviderError("The provider found no connected driving route through all selected pins.")
    if payload.get("code") != "Ok":
        raise ProviderError("The provider rejected this request or the selected profile is unavailable.")
    try:
        for chosen, snapped in zip(points, payload["waypoints"], strict=True):
            lon, lat = snapped["location"]
            if distance(chosen, (lat, lon)) > 1500:
                raise ProviderError("A pin snapped more than 1.5 km away. Choose a location nearer a supported road.")
        return payload
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, ProviderError):
            raise
        raise ProviderError("The provider returned invalid road snap data.") from exc


@dataclass(frozen=True)
class Segment:
    shape: tuple
    metres: float
    seconds: float
    identifiers: tuple


def segments(route):
    coords = tuple((float(lat), float(lon)) for lon, lat in route["geometry"]["coordinates"])
    if len(coords) < 2:
        raise ProviderError("The provider returned an empty route line.")
    metres = float(route["distance"])
    seconds = float(route["duration"])
    if not (math.isfinite(metres) and math.isfinite(seconds) and metres > 0 and seconds > 0):
        raise ProviderError("The provider returned invalid route totals.")
    annotations = [leg.get("annotation", {}) for leg in route.get("legs", [])]
    raw_distances = [float(v) for annotation in annotations for v in annotation.get("distance", [])]
    raw_times = [float(v) for annotation in annotations for v in annotation.get("duration", [])]
    geometric = [distance(a, b) for a, b in zip(coords, coords[1:])]
    def weights(values, total):
        if len(values) != len(geometric) or any(not math.isfinite(v) or v <= 0 for v in values):
            values = geometric
        denominator = sum(values)
        if denominator <= 0:
            raise ProviderError("The provider returned a zero-length route.")
        return [value * total / denominator for value in values]

    lengths, times = weights(raw_distances, metres), weights(raw_times, seconds)
    groups = []
    left, length, elapsed = 0, 0., 0.
    identifiers = []
    for i, (length_i, time_i) in enumerate(zip(lengths, times), start=1):
        length += length_i
        elapsed += time_i
        if geometric[i - 1] > .01:
            identifiers.append(tuple(tuple(round(v, 5) for v in p) for p in coords[i - 1:i + 1]))
        if length >= 450 or i - left >= 45 or i == len(lengths):
            if length > 0 and elapsed > 0:
                groups.append(Segment(coords[left:i + 1], length, elapsed, tuple(identifiers)))
            elif groups:
                previous = groups[-1]
                groups[-1] = Segment(previous.shape + coords[left + 1:i + 1], previous.metres, previous.seconds,
                                     previous.identifiers)
            left, length, elapsed, identifiers = i, 0., 0., []
    return groups


def route_graph(responses):
    graph = nx.DiGraph(source="OSRM candidate corridors · OpenStreetMap contributors (ODbL)",
                       area="India · nationwide", mode="Provider-supplied alternatives")
    paths = []
    seen = set()
    for payload in responses:
        for route in payload.get("routes", [])[:4]:
            groups = segments(route)
            geometry = tuple(p for group in groups for p in group.shape)
            if not groups or geometry in seen:
                continue
            seen.add(geometry)
            index = len(paths)
            first, last = groups[0].shape[0], groups[-1].shape[-1]
            if index and (distance(first, graph.nodes["origin"]["point"]) > 30 or
                          distance(last, graph.nodes["destination"]["point"]) > 30):
                continue
            if not index:
                graph.add_node("origin", point=first, label="Snapped origin")
                graph.add_node("destination", point=last, label="Snapped destination")
            path = ["origin"]
            for j, segment in enumerate(groups):
                final = j == len(groups) - 1
                node = f"route-{index}:{j}"
                if not final:
                    graph.add_node(node, point=segment.shape[-1], label=f"Corridor {index + 1} · node {j + 1}")
                else:
                    node = "destination"
                if final and j == 0 and graph.has_edge(path[-1], node):
                    continue
                edge(graph, path[-1], node, 3.6 * segment.metres / segment.seconds, segment.metres,
                     geometry=segment.shape, edge_id=f"provider:{index}:{j}", overlap_ids=segment.identifiers)
                path.append(node)
            if path[-1] == "destination":
                paths.append(path)
    if not paths:
        raise ProviderError("No usable road-following route geometry was returned.")
    graph.graph["candidates"] = paths
    return graph


def bypass_point(path, center, radius, side):
    """Place a routing via-pin lateral to the route; OSRM must resolve its road access."""
    nearest = min(range(len(path)), key=lambda i: distance(path[i], center))
    a, b = path[max(0, nearest - 2)], path[min(len(path) - 1, nearest + 2)]
    scale = math.cos(math.radians(center[0]))
    dy, dx = (b[0] - a[0]), (b[1] - a[1]) * scale
    norm = math.hypot(dy, dx) or 1
    offset = max(.014, 2 * radius / 111195)
    return point((center[0] + side * dx / norm * offset, center[1] - side * dy / norm * offset / scale))


def regional_pins(graph, coordinates, tolerance=900):
    points = [point(value) for value in coordinates]
    found = []
    for location in points:
        nodes = (n for n, attrs in graph.nodes(data=True) if not attrs.get("connector"))
        node = min(nodes, key=lambda n: distance(location, graph.nodes[n]["point"]))
        if distance(location, graph.nodes[node]["point"]) > tolerance:
            raise ProviderError("A pin is outside this regional graph or too far from a drivable road.")
        found.append(node)
    if len(set(found)) != len(found):
        raise ProviderError("Two pins snap to the same regional road node.")
    if any(not nx.has_path(graph, a, b) for a, b in zip(found, found[1:])):
        raise ProviderError("The regional graph has no directed connection between two selected pins.")
    return found

