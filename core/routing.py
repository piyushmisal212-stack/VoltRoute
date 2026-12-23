import itertools

import networkx as nx

from .traffic import closed, conditions


def overlap(first, second, graph=None):
    def road_ids(path):
        pairs = zip(path, path[1:])
        if graph is None:
            return set(pairs)
        return {key for pair in pairs for key in
                (graph.edges[pair].get("overlap_ids") or (graph.edges[pair].get("road_id", pair),))}

    a, b = (road_ids(path) for path in (first, second))
    return len(a & b) / len(a | b) if a or b else 1


def graph_at(graph, events, timestamp):
    result = nx.DiGraph()
    result.add_nodes_from(graph)
    for u, v, data in graph.edges(data=True):
        if not data["accessible"]:
            continue
        factor, dwell = conditions(events, (u, v), timestamp, data["time"])
        seconds = data["time"] / factor + dwell
        if not closed(events, (u, v), timestamp, timestamp + seconds):
            result.add_edge(u, v, cost=seconds)
    return result


def baseline(graph, origin, destination):
    try:
        return nx.dijkstra_path(graph_at(graph, (), 0), origin, destination, weight="cost")
    except nx.NetworkXNoPath:
        return None


def paths(graph, origin, destination, events, timestamp, count=5, diverse=True):
    views = dict.fromkeys([timestamp] + sorted({e.end for e in events if e.end > timestamp}))
    accepted = []
    for moment in views:
        try:
            options = nx.shortest_simple_paths(graph_at(graph, events, moment),
                                               origin, destination, weight="cost")
            for path in itertools.islice(options, max(40, count * 30) if diverse else count):
                if path not in accepted and (not diverse or all(overlap(path, old, graph) <= .70 for old in accepted)):
                    accepted.append(path)
                    if len(accepted) == count:
                        return accepted
        except nx.NetworkXNoPath:
            continue
    return accepted


def diversified_paths(graph, origin, destination, events, departure, count):
    """Explore other corridors by temporarily penalising previously used arcs."""
    view = graph_at(graph, events, departure)
    options = []
    for _ in range(count * 2):
        try:
            candidate = nx.dijkstra_path(view, origin, destination, weight="cost")
        except nx.NetworkXNoPath:
            break
        if all(overlap(candidate, other, graph) <= .70 for other in options):
            options.append(candidate)
        if len(options) >= count:
            break
        for pair in zip(candidate, candidate[1:]):
            view.edges[pair]["cost"] *= 1.65
    return options


def through(graph, nodes, events, time, count, free=False):
    combined = [[]]
    for u, v in zip(nodes, nodes[1:]):
        if free:
            first = baseline(graph, u, v)
            options = [first] if first else []
        else:
            options = paths(graph, u, v, events, time, min(count, 5), diverse=False)
        combined = [a + b[bool(a):] for a in combined for b in options][:count]
    return combined if free else [path for path in combined if len(path) == len(set(path))]
