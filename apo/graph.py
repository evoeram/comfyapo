"""Graph model helpers: validation, topological order, channel resolution."""

from .filters import CHANNEL_PRESETS, param

BYPASSABLE = {"Preamp", "Peaking", "LowPass", "HighPass", "LowShelf", "HighShelf",
              "BandPass", "Notch", "AllPass", "Linkwitz", "GraphicEQ", "Delay",
              "Convolution", "Liveprog"}


def nodes_by_id(graph):
    return {n["id"]: n for n in graph.get("nodes", [])}


def device_channels(node):
    preset = param(node, "preset", "Stereo")
    if preset == "Custom":
        chs = str(param(node, "channels", "") or "").split()
        return chs or ["L", "R"]
    return list(CHANNEL_PRESETS.get(preset, ["L", "R"]))


def in_links(graph, node_id):
    return [l for l in graph.get("links", []) if l["to"]["node"] == node_id]


def out_links(graph, node_id):
    return [l for l in graph.get("links", []) if l["from"]["node"] == node_id]


def parse_channels(text):
    if isinstance(text, (list, tuple)):
        return [str(c) for c in text]
    return [c for c in str(text or "").replace(",", " ").split()]


def filter_channels(node, incoming_channels):
    """Channels a filter applies to; empty widget = all incoming."""
    sel = parse_channels(param(node, "channels", ""))
    if not sel:
        return list(incoming_channels)
    unknown = [c for c in sel if c not in incoming_channels]
    return sel, unknown


def topo_order(graph):
    """Topological order of nodes (stable). Raises on cycles."""
    nodes = graph.get("nodes", [])
    ids = [n["id"] for n in nodes]
    idset = set(ids)
    deps = {nid: set() for nid in ids}
    for l in graph.get("links", []):
        src, dst = l["from"]["node"], l["to"]["node"]
        if src in idset and dst in idset:
            deps[dst].add(src)

    order, ready = [], [nid for nid in ids if not deps[nid]]
    seen = set()
    while ready:
        nid = ready.pop(0)
        if nid in seen:
            continue
        seen.add(nid)
        order.append(nid)
        for other in ids:
            if nid in deps[other]:
                deps[other].discard(nid)
                if not deps[other]:
                    ready.append(other)
    if len(order) != len(ids):
        raise ValueError("Graph contains a cycle")
    return order


def validate_graph(graph):
    errors, warnings = [], []
    nodes = nodes_by_id(graph)
    links = graph.get("links", [])

    devs = [n for n in graph.get("nodes", []) if n["type"] == "DeviceIn"]
    outs = [n for n in graph.get("nodes", []) if n["type"] == "DeviceOut"]
    if len(devs) == 0:
        warnings.append("No Device In node: Device: All is assumed.")
    if len(devs) > 1:
        errors.append("More than one Device In node.")
    if not outs:
        warnings.append("No Device Out node: chain ends at last filter.")

    chans = device_channels(devs[0]) if devs else None

    for l in links:
        if l["from"]["node"] not in nodes:
            errors.append("Link from missing node %s" % l["from"]["node"])
        if l["to"]["node"] not in nodes:
            errors.append("Link to missing node %s" % l["to"]["node"])

    try:
        order = topo_order(graph)
    except ValueError as e:
        errors.append(str(e))
        order = []

    if devs and chans:
        for nid in order:
            n = nodes[nid]
            if n["type"] == "Copy":
                routing = str(param(n, "routing", ""))
                if not routing.strip():
                    warnings.append("Copy node %r has empty routing" % n.get("name", nid))
            for l in in_links(graph, nid):
                ch = l["to"].get("ch")
                if ch and chans and ch not in chans and n["type"] not in ("Copy", "DeviceOut"):
                    # filters receive whatever is routed to them; unknown channel
                    # names only matter vs the device preset
                    if n["type"] != "DeviceIn" and ch not in chans:
                        warnings.append(
                            "Node %r: channel %r is not in device channels"
                            % (n.get("name", nid), ch))
    return {"errors": errors, "warnings": warnings}

