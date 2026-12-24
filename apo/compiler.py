"""Graph -> Equalizer APO config.txt compiler + per-channel response analysis."""

import math

import numpy as np

from .filters import fnum, DEFAULT_TARGET, param as p, sort_channels
from .graph import (nodes_by_id, topo_order, device_channels, in_links,
                    parse_channels, BYPASSABLE)
from .biquad import (_coeffs, butterworth_qs, biquad_magnitude,
                     linkwitz_magnitude, graphic_eq_magnitude, parse_points)

ANALYSIS_SR = 48000
ANALYSIS_POINTS = 600


# --------------------------------------------------------------- config text

def _filter_lines(node):
    t = node["type"]

    if t == "Preamp":
        return "Preamp: %s dB\n" % fnum(p(node, "gain", 0))
    if t == "Delay":
        unit = p(node, "unit", "ms")
        return "Delay: %s %s\n" % (fnum(p(node, "delay", 0)), unit)
    if t == "Convolution":
        return "Convolution: %s\n" % p(node, "file", "")
    if t == "IIR":
        order = int(p(node, "order", 2) or 2)
        coefs = str(p(node, "coefficients", "") or "").split()
        return "Filter: ON IIR Order %d Coefficients %s\n" % (order, " ".join(coefs))
    if t == "LoudnessCorrection":
        parts = ["State %s" % int(float(p(node, "state", 1) or 0)),
                 "ReferenceLevel %s" % fnum(p(node, "referenceLevel", 0)),
                 "ReferenceOffset %s" % fnum(p(node, "referenceOffset", 0)),
                 "Attenuation %s" % fnum(p(node, "attenuation", 1.0)),
                 "LowShelfFreq %s" % fnum(p(node, "lowShelfFreq", 75)),
                 "LowShelfSlope %s" % fnum(p(node, "lowShelfSlope", 0.52)),
                 "LowShelfGainRatio %s" % fnum(p(node, "lowShelfGainRatio", 0.55)),
                 "HighShelfFreq %s" % fnum(p(node, "highShelfFreq", 10000)),
                 "HighShelfSlope %s" % fnum(p(node, "highShelfSlope", 0.90)),
                 "HighShelfGainRatio %s" % fnum(p(node, "highShelfGainRatio", 0.225)),
                 "SubsonicState %s" % int(float(p(node, "subsonicState", 1) or 0)),
                 "SubsonicCutoff %s" % fnum(p(node, "subsonicCutoff", 25)),
                 "SubsonicOrder %s" % int(p(node, "subsonicOrder", 1) or 1),
                 "SubsonicQ %s" % fnum(p(node, "subsonicQ", 0.707))]
        return "LoudnessCorrection: " + " ".join(parts) + "\n"
    if t == "GraphicEQ":
        pts = parse_points(p(node, "points", ""))
        body = " ".join("%s %s;" % (fnum(f, 3), fnum(g, 3)) for f, g in pts)
        return "GraphicEQ: %s\n" % body
    if t == "Liveprog":
        filep = str(p(node, "file", "") or "")
        prm = str(p(node, "params", "") or "").strip()
        return "Liveprog: %s%s\n" % (('"%s"' % filep) if " " in filep else filep,
                                     (" " + prm) if prm else "")
    if t == "Linkwitz":
        return ("LinkwitzTransform: f0 %s Q0 %s fp %s Qp %s\n"
                        % (fnum(p(node, "f0")), fnum(p(node, "q0")),
                           fnum(p(node, "fp")), fnum(p(node, "qp"))))
    if t in ("LowPass", "HighPass", "BandPass", "Notch", "AllPass",
             "Peaking", "LowShelf", "HighShelf"):
        token = {"LowPass": "LP", "HighPass": "HP", "BandPass": "BP",
                 "Notch": "NO", "AllPass": "AP", "Peaking": "PK",
                 "LowShelf": "LS", "HighShelf": "HS"}[t]
        order = int(p(node, "order", 2) or 2)
        parts = ["Filter: ON", token, "Fc %s Hz" % fnum(p(node, "freq", 1000))]
        if t in ("Peaking", "LowShelf", "HighShelf"):
            parts.append("Gain %s dB" % fnum(p(node, "gain", 0)))
        if order > 2 and t in ("LowPass", "HighPass", "BandPass", "Notch", "AllPass"):
            parts.append("Order %d" % order)
        else:
            parts.append("Q %s" % fnum(p(node, "q", 0.7071)))
        return " ".join(parts) + "\n"
    return None


def _pin_groups(graph, nid):
    """Input pins of a node: target channel -> [(src node, src channel), ...].
    Several sources into one pin sum (Sigma-style wiring)."""
    groups = {}
    for l in graph.get("links", []):
        if l["to"]["node"] != nid:
            continue
        groups.setdefault(l["to"].get("ch"), []).append(
            (l["from"]["node"], l["from"].get("ch")))
    return groups


def _copy_assignments(graph, nid):
    """Copy: assignments realizing this node's input wiring: a pin fed from
    other channels (or by several wires) needs target=src1+src2."""
    assigns = []
    for tgt, srcs in sorted(_pin_groups(graph, nid).items(), key=lambda kv: str(kv[0])):
        if not tgt:
            continue
        names, seen = [], set()
        for _sn, sch in srcs:
            sch = sch or tgt
            if sch not in seen:
                seen.add(sch)
                names.append(sch)
        if names and (len(names) > 1 or names[0] != tgt):
            assigns.append("%s=%s" % (tgt, "+".join(names)))
    return assigns


def _emit_copy_lines(lines, assigns):
    for i in range(0, len(assigns), 4):
        lines.append("Copy: " + " ".join(assigns[i:i + 4]))


def _copy_lines(node):
    assignments = [s.strip() for s in str(p(node, "routing", "")).split("\n")
                   if s.strip() and not s.strip().startswith("#")]
    if not assignments:
        return None
    lines = []
    for i in range(0, len(assignments), 4):
        lines.append("Copy: " + " ".join(assignments[i:i + 4]) + "\n")
    return "".join(lines)


def _active_nodes(graph, nodes):
    """Ids of nodes carrying signal: reachable from DeviceIn along links."""
    reach = set()
    stack = [n["id"] for n in graph.get("nodes", []) if n["type"] == "DeviceIn"]
    while stack:
        nid = stack.pop()
        if nid in reach:
            continue
        reach.add(nid)
        for l in graph.get("links", []):
            if l["from"]["node"] == nid and l["to"]["node"] not in reach:
                stack.append(l["to"]["node"])
    return reach


def compile_graph(graph):
    """Returns {text, errors, warnings}."""
    nodes = nodes_by_id(graph)
    errors, warnings = [], []
    checks = _validate(graph)
    errors += checks["errors"]
    warnings += checks["warnings"]
    if errors:
        return {"text": "", "errors": errors, "warnings": warnings}

    order = topo_order(graph)
    devs = [nodes[n] for n in order if nodes[n]["type"] == "DeviceIn"]
    device = p(devs[0], "device", "All") if devs else "All"
    devchans = set(device_channels(devs[0])) if devs else set()

    lines = ["# Generated by ComfyAPO (node editor for Equalizer APO)",
             "Device: %s" % device, ""]

    current_sel = None
    active = _active_nodes(graph, nodes)
    for nid in order:
        n = nodes[nid]
        t = n["type"]
        if t == "DeviceIn":
            continue
        if t == "DeviceOut":
            assigns = _copy_assignments(graph, nid)
            _emit_copy_lines(lines, assigns)
            continue
        if t == "Comment":
            lines.append("# " + str(p(n, "text", "")))
            continue
        if t == "Stage":
            line = "Stage: %s" % p(n, "stage", "post-mix")
            if nid not in active:      # unconnected → keep, but disable
                lines.append("# " + line)
            else:
                lines.append(line)
                lines.append("")
            continue
        if t == "Include":
            line = "Include: %s" % p(n, "file", "")
            lines.append(line if nid in active else "# " + line)
            continue
        if t == "Copy":
            cl = _copy_lines(n)
            if cl:
                lines.append(cl)
            else:
                warnings.append("Copy node %r: nothing to emit" % p(n, "name", nid))
            continue

        # Sigma-style wiring: realize renames/sums with explicit Copy lines
        assigns = _copy_assignments(graph, nid)
        _emit_copy_lines(lines, assigns)

        sel = sort_channels(parse_channels(p(n, "channels"))
                            or list(_pin_groups(graph, nid)))
        if nid not in active:
            # unconnected node: must not affect the real config —
            # emit it commented out (APO Editor style), settings preserved
            if sel:
                lines.append("# Channel: " + " ".join(sel))
            fl = _filter_lines(n)
            if fl:
                lines.append("# " + fl.rstrip())
            continue
        if not sel:
            warnings.append("Node %r has no channels connected" % p(n, "name", nid))
            continue
        if sel != current_sel:
            # "all channels" at the start is APO's default: no Channel: needed
            if not (current_sel is None and devchans and set(sel) >= devchans):
                lines.append("Channel: " + " ".join(sel))
            current_sel = sel
        fl = _filter_lines(n)
        if fl:
            lines.append(fl)
        else:
            warnings.append("Node type %r is not compiled" % t)

    text = "\n".join(lines).rstrip() + "\n"
    return {"text": text, "errors": errors, "warnings": warnings,
            "target": DEFAULT_TARGET}


def _incoming_channels(graph, nodes, nid):
    """Channel names flowing into a node: from Copy outputs (targets or
    passthrough) or link channels."""
    chans = []
    for l in graph.get("links", []):
        if l["to"]["node"] != nid:
            continue
        src = nodes.get(l["from"]["node"], {})
        ch = l["from"].get("ch") or l["to"].get("ch")
        if src.get("type") == "Copy":
            routing = str(p(src, "routing", "")).split("\n")
            is_target = any("=" in s and s.split("=")[0].strip() == ch
                            for s in routing)
            chans.append(ch if is_target else ch)
        else:
            if ch:
                chans.append(ch)
    seen, out = set(), []
    for c in chans:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _validate(graph):
    from .graph import validate_graph
    return validate_graph(graph)


# --------------------------------------------------------------- analysis

def analyze_graph(graph, sr=ANALYSIS_SR, n_points=ANALYSIS_POINTS):
    """Per-channel magnitude response (dB) walked along the graph.

    State per node: {pin channel: [chain, ...]} where each chain is a list of
    biquad stages; several chains into one pin sum as signals (LTI)."""
    checks = _validate(graph)
    if checks["errors"]:
        return {"errors": checks["errors"], "warnings": checks["warnings"],
                "freqs": [], "channels": {}}
    warnings = list(checks["warnings"])

    nodes = nodes_by_id(graph)
    order = topo_order(graph)
    freqs = np.logspace(np.log10(20), np.log10(20000), n_points)

    def in_terms(nid, ch):
        """Chains summed into input pin `ch` of node nid."""
        terms = []
        for sn, sch in _pin_groups(graph, nid).get(ch, []):
            terms.extend(_out_state(graph, nodes, state, sn, sch or ch, warnings))
        return terms

    state = {}
    for nid in order:
        n = nodes[nid]
        t = n["type"]
        if t == "DeviceIn":
            state[nid] = {ch: [[]] for ch in device_channels(n)}
            continue
        if t == "DeviceOut":
            out = {}
            for tgt in _pin_groups(graph, nid):
                terms = in_terms(nid, tgt)
                if terms:
                    out[tgt] = terms
            state[nid] = out
            continue
        if t == "Copy":
            # legacy Copy nodes (old saved graphs)
            out = {}
            for tgt in _pin_groups(graph, nid):
                terms = in_terms(nid, tgt)
                if terms:
                    out[tgt] = terms
            for s in str(p(n, "routing", "")).split("\n"):
                if "=" not in s:
                    continue
                target = s.split("=")[0].strip()
                first = _first_source_channel(s.split("=", 1)[1])
                if first:
                    for sn, sch in _pin_groups(graph, nid).get(first, []):
                        st = _out_state(graph, nodes, state, sn, sch or first, warnings)
                        if st:
                            out[target] = st
            state[nid] = out
            continue
        if t in ("Stage", "Include", "Comment"):
            out = {}
            for tgt in _pin_groups(graph, nid):
                terms = in_terms(nid, tgt)
                if terms:
                    out[tgt] = terms
            state[nid] = out
            continue

        # in-place filter: out(pin) = sum of sources, then own biquads
        # (filter(Σ x_i) = Σ filter(x_i) for LTI)
        sel = parse_channels(p(n, "channels")) or list(_pin_groups(graph, nid))
        own = _node_biquads(n, sr)
        out = {}
        for tgt in sort_channels(_pin_groups(graph, nid)):
            terms = in_terms(nid, tgt) or [[]]
            if tgt in sel:
                terms = [list(t) + own for t in terms]
            out[tgt] = terms
        state[nid] = out

    # collect final curves from DeviceOut, else from last node
    final_nid = None
    for nid in order:
        if nodes[nid]["type"] == "DeviceOut":
            final_nid = nid
    if final_nid is None:
        for nid in reversed(order):
            if state.get(nid):
                final_nid = nid
                break

    channels = {}
    for ch, terms in (state.get(final_nid, {}) or {}).items():
        total = np.zeros_like(freqs, dtype=complex)
        for chain in terms:
            total += _chain_response(chain, freqs, sr)
        mag = np.abs(total)
        channels[ch] = (20 * np.log10(np.maximum(mag, 1e-12))).round(3).tolist()
    channels = {ch: channels[ch] for ch in sort_channels(channels)}

    return {"freqs": freqs.round(3).tolist(), "channels": channels,
            "warnings": warnings, "errors": []}


def _out_state(graph, nodes, state, src_nid, ch, warnings):
    """Output chains of node src_nid for channel `ch` (list of chains)."""
    src = nodes.get(src_nid, {})
    if src.get("type") == "Copy":
        return _copy_channel_state(graph, nodes, state, src, ch) or []
    st = state.get(src_nid, {}).get(ch)
    if st is None:
        warnings.append("No response found for channel %r" % ch)
        return []
    return st


def _chain_response(chain, freqs, sr):
    """Complex transfer function of one biquad chain."""
    z = np.exp(-2j * np.pi * np.asarray(freqs, dtype=float) / sr)
    h = np.ones_like(freqs, dtype=complex)
    for bq in chain:
        kind = bq.get("kind")
        if kind == "biquad":
            h *= ((bq["b"][0] + bq["b"][1] * z + bq["b"][2] * z ** 2) /
                  (bq["a"][0] + bq["a"][1] * z + bq["a"][2] * z ** 2))
        elif kind == "fir_iir":
            num = np.zeros_like(z, dtype=complex)
            den = np.zeros_like(z, dtype=complex)
            for i, coef in enumerate(bq["b"]):
                num += coef * z ** i
            for i, coef in enumerate(bq["a"]):
                den += coef * z ** i
            h *= num / np.where(den == 0, 1e-30, den)
        elif kind == "first_order_hp":
            x = np.asarray(freqs, dtype=float) / bq["fc"]
            h *= (1j * x) / (1 + 1j * x)
        elif kind == "linkwitz":
            h *= linkwitz_magnitude(bq["f0"], bq["q0"], bq["fp"], bq["qp"], freqs, sr)
        elif kind == "points":
            h *= graphic_eq_magnitude(bq["points"], freqs)
    return h


def _subsonic_hp(fc, order, q, sr):
    """High-pass cascade for the loudness subsonic filter."""
    items = []
    n_odd = order % 2
    if n_odd:
        items.append({"kind": "first_order_hp", "fc": fc})
    rest = order - n_odd
    if rest >= 2:
        qs = butterworth_qs(rest)
        for qi in qs:
            b, a = _coeffs("HP", fc, 0, qi, sr)
            items.append({"kind": "biquad", "b": b, "a": a})
    if not items:
        b, a = _coeffs("HP", fc, 0, q, sr)
        items.append({"kind": "biquad", "b": b, "a": a})
    return items


def _node_biquads(n, sr):
    t = n["type"]
    if t == "Preamp":
        return [{"kind": "points", "points": [(20, float(p(n, "gain", 0))),
                                              (20000, float(p(n, "gain", 0)))]}]
    if t == "GraphicEQ":
        return [{"kind": "points", "points": parse_points(p(n, "points", ""))}]
    if t == "Linkwitz":
        return [{"kind": "linkwitz", "f0": float(p(n, "f0")),
                 "q0": float(p(n, "q0")), "fp": float(p(n, "fp")),
                 "qp": float(p(n, "qp"))}]
    if t == "IIR":
        order = int(p(n, "order", 2) or 2)
        coefs = [float(x) for x in str(p(n, "coefficients", "")).split()]
        if len(coefs) < 2 * (order + 1):
            return []
        b = coefs[:order + 1]
        a = coefs[order + 1:2 * order + 2]
        a0 = a[0] or 1.0
        return [{"kind": "biquad",
                 "b": [x / a0 for x in b[:3]] + [0.0] * max(0, 3 - len(b)),
                 "a": [1.0] + [x / a0 for x in a[1:3]]}
                ] if order == 2 else [{"kind": "fir_iir", "b": b, "a": a}]
    if t == "LoudnessCorrection":
        items = []
        att = float(p(n, "attenuation", 1.0) or 1.0)
        vol_diff = (float(p(n, "referenceLevel", 0) or 0)
                    - float(p(n, "referenceOffset", 0) or 0)
                    - float(p(n, "volume", 0) or 0))
        if int(float(p(n, "state", 1) or 0)) and abs(vol_diff) > 1e-9:
            ls_freq = float(p(n, "lowShelfFreq", 75) or 75)
            ls_q = float(p(n, "lowShelfSlope", 0.52) or 0.52)
            ls_ratio = float(p(n, "lowShelfGainRatio", 0.55) or 0.55)
            if vol_diff > 0:
                gain_ls = vol_diff * ls_ratio / (1 - ls_ratio) * att
            else:
                gain_ls = vol_diff * ls_ratio * math.exp(vol_diff / 90.0) * att
            b, a = _coeffs("LS", ls_freq, gain_ls, ls_q, sr)
            items.append({"kind": "biquad", "b": b, "a": a})

            hs_freq = float(p(n, "highShelfFreq", 10000) or 10000)
            hs_q = float(p(n, "highShelfSlope", 0.90) or 0.90)
            hs_ratio = float(p(n, "highShelfGainRatio", 0.225) or 0.225)
            if vol_diff > 0:
                gain_hs = vol_diff * hs_ratio * math.exp(-vol_diff / 100.0) * att
            else:
                gain_hs = vol_diff * hs_ratio * (0.175 / 0.225) * math.exp(vol_diff / 80.0) * att
            b, a = _coeffs("HS", hs_freq, gain_hs, hs_q, sr)
            items.append({"kind": "biquad", "b": b, "a": a})
        if (int(float(p(n, "state", 1) or 0))
                and int(float(p(n, "subsonicState", 1) or 0))
                and float(p(n, "subsonicCutoff", 25) or 0) > 0
                and int(p(n, "subsonicOrder", 1) or 0) > 0):
            items.extend(_subsonic_hp(float(p(n, "subsonicCutoff", 25)),
                                      int(p(n, "subsonicOrder", 1)),
                                      float(p(n, "subsonicQ", 0.707)), sr))
        return items
    if t == "Delay" or t == "Convolution" or t == "Liveprog":
        return []  # flat magnitude (IR/script response not simulated)
    token = {"LowPass": "LP", "HighPass": "HP", "BandPass": "BP", "Notch": "NO",
             "AllPass": "AP", "Peaking": "PK", "LowShelf": "LS",
             "HighShelf": "HS"}[t]
    order = int(p(n, "order", 2) or 2)
    q = float(p(n, "q", 0.7071))
    gain = float(p(n, "gain", 0))
    freq = float(p(n, "freq", 1000))
    qs = butterworth_qs(order) if (order > 2 and t in ("LowPass", "HighPass")) else [q]
    return [{"kind": "biquad",
             "b": _coeffs(token, freq, gain, qi, sr)[0],
             "a": _coeffs(token, freq, gain, qi, sr)[1]}
            for qi in qs]


def _single_source(graph, nid):
    for l in graph.get("links", []):
        if l["to"]["node"] == nid:
            return l["from"]["node"]
    return None


def _copy_channel_state(graph, nodes, state, copy_node, channel):
    """Output terms of a legacy Copy node: routing target or passthrough."""
    for s in str(p(copy_node, "routing", "")).split("\n"):
        if "=" in s and s.split("=")[0].strip() == channel:
            first = _first_source_channel(s.split("=", 1)[1])
            if first:
                for sn, sch in _pin_groups(graph, copy_node["id"]).get(first, []):
                    st = _out_state(graph, nodes, state, sn, sch or first, [])
                    if st:
                        return st
    return state.get(copy_node["id"], {}).get(channel)


def _first_source_channel(expr):
    for term in expr.replace("-", "+").split("+"):
        term = term.strip()
        if not term:
            continue
        name = term.lstrip("0123456789. ")
        if name:
            return name
    return None





