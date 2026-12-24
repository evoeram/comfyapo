"""Equalizer APO config.txt -> ComfyAPO graph parser (import/round-trip).

Unknown commands are preserved as Comment nodes so nothing is lost.
"""

import re

from .filters import CHANNEL_PRESETS, sort_channels
from .graph import device_channels

_NUM = r"[-+0-9.eE\u00A0]+"


def _f(s, default=0.0):
    try:
        return float(str(s).replace("\u00A0", ""))
    except (TypeError, ValueError):
        return default


def _match(regex, s):
    m = re.search(regex, s)
    return m.group(1).strip() if m else None


class _Ctx:
    def __init__(self):
        self.nodes = []
        self.links = []
        self.device = "All"
        self.state = None          # channels currently flowing
        self.tail = {}             # channel -> node id that currently carries it
        self.sel = None            # current Channel: selection
        self.warnings = []
        self.comment_i = 0         # annotation index (own row)
        self.copy_map = {}         # channel -> [(src channel, tail node), ...]
        self.bypass = False        # inside a commented-out block: add without wiring
        self.bypass_sel = []       # channel selection from a "# Channel:" comment

    def add(self, ntype, name, params, channels):
        nid = "n%d" % (len(self.nodes) + 1)
        if ntype == "Comment":
            # annotations carry no signal: they float in their own row
            # below the graph and are not wired into it
            self.nodes.append({"id": nid, "type": ntype, "name": name,
                               "x": 60 + 240 * self.comment_i, "y": 520,
                               "params": params})
            self.comment_i += 1
            return nid
        self.nodes.append({"id": nid, "type": ntype, "name": name,
                           "x": 60, "y": 100, "params": params})
        if not self.bypass:
            self._wire(nid, channels)
        return nid

    def _wire(self, nid, channels):
        """Wire only the node's own channels. A channel with folded Copy
        assignments gets one wire per source (they sum at the pin);
        otherwise it comes from the tail node carrying it."""
        through = channels if channels is not None else (self.state or ["L", "R"])
        for ch in through:
            mapped = self.copy_map.get(ch)
            if mapped:
                for src, node in mapped:
                    if node:
                        self.links.append({"from": {"node": node, "ch": src},
                                           "to": {"node": nid, "ch": ch}})
            else:
                tail = self.tail.get(ch)
                if tail:
                    self.links.append({"from": {"node": tail, "ch": ch},
                                       "to": {"node": nid, "ch": ch}})
            self.tail[ch] = nid
            # this node now carries the channel: folded Copy consumed
            self.copy_map.pop(ch, None)

    def channels_param(self, cur):
        """Store explicit selection only when it is a subset."""
        if self.bypass:
            return list(self.bypass_sel)
        if self.state and set(cur) < set(self.state):
            return list(cur)
        return ""


def config_to_graph(text):
    ctx = _Ctx()
    mentioned = []

    # pre-scan: channels referenced anywhere in the config
    for raw in text.splitlines():
        line = raw.strip()
        if ":" not in line:
            continue
        command, _, parameters = line.partition(":")
        base = re.sub(r"\s+\d+$", "", command.strip())
        if base == "Channel":
            mentioned.extend(parameters.split())
        elif base == "Copy":
            for a in parameters.split():
                if "=" not in a:
                    continue
                mentioned.append(a.split("=")[0].strip())
                for term in a.split("=", 1)[1].replace("-", "+").split("+"):
                    name = term.strip().lstrip("0123456789. ")
                    if name:
                        mentioned.append(name)

    device_lines = [l for l in text.splitlines()
                    if l.strip().lower().startswith("device:")]
    ctx.device = device_lines[0].partition(":")[2].strip() or "All" if device_lines else "All"
    chans = infer_device_channels(None, mentioned)
    ctx.state = sort_channels(chans)

    started = False
    bypass_sel = []    # pending "# Channel:" selection for commented-out filters

    def ensure_device():
        nonlocal started
        if not started:
            chans_s = sort_channels(chans)
            ctx.add("DeviceIn", "Device In",
                                  {"device": ctx.device, "preset": _preset_for(chans_s),
                                   "channels": " ".join(chans_s)}, None)
            started = True

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not line.lower().startswith("device:"):
            ensure_device()
        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if body.lower().startswith("generated by comfyapo"):
                continue          # our own header — regenerated on compile
            m = re.match(r"(Channel|Preamp|Delay|Convolution|Filter|LinkwitzTransform|"
                         r"LoudnessCorrection|GraphicEQ|Liveprog|Include|Stage)\s*:(.*)$",
                         body, re.I)
            if not m:
                ctx.add("Comment", "Comment", {"text": body}, None)
                continue
            if m.group(1).lower() == "channel":
                bypass_sel = m.group(2).split()
                continue
            # commented-out command: rebuild as an unconnected node (same as
            # APO Editor showing a disabled filter row) — parse it as a normal
            # command while ctx.bypass suppresses wiring
            line = "%s: %s" % (m.group(1), m.group(2).strip())
            ctx.bypass = True
            ctx.bypass_sel = list(bypass_sel)
        else:
            bypass_sel = []
        if ":" not in line:
            ctx.warnings.append("Skipped unparsable line: %s" % line)
            continue

        command, _, parameters = line.partition(":")
        command = command.strip()
        # "Filter 1: ON ..." -> command "Filter 1"
        base = re.sub(r"\s+\d+$", "", command)

        try:
            if base == "Device":
                ensure_device()
                for n in ctx.nodes:
                    if n["type"] == "DeviceIn":
                        n["params"]["device"] = ctx.device
            elif base == "Channel":
                sel = parameters.split()
                ctx.sel = sel
                mentioned.extend(sel)
                if ctx.state is None:
                    ctx.state = list(sel)
            elif base == "Preamp":
                gain = _match(r"(" + _NUM + r")", parameters)
                params = {"gain": _f(gain)}
                cur = ctx.sel or (ctx.state or ["L", "R"])
                mentioned.extend(cur)
                nid = ctx.add("Preamp", "Preamp", params, cur)
                ctx.nodes[-1]["params"]["channels"] = ctx.channels_param(cur)
            elif base == "Filter" or base == "LinkwitzTransform":
                _parse_filter(ctx, base, command, parameters, mentioned)
            elif base == "Copy":
                # no Copy node: fold assignments into the wires. Each target
                # channel becomes a sum of snapshot sources (Sigma-style)
                for a in (s.strip() for s in parameters.split() if "=" in s):
                    target = a.split("=")[0].strip()
                    srcs = []
                    for term in a.split("=", 1)[1].replace("-", "+").split("+"):
                        name = term.strip().lstrip("0123456789. ")
                        if not name:
                            continue
                        mentioned.append(name)
                        if name in ctx.copy_map:
                            srcs.extend(ctx.copy_map[name])
                        else:
                            srcs.append((name, ctx.tail.get(name)))
                    if srcs:
                        ctx.copy_map[target] = srcs
                    if target not in (ctx.state or []):
                        ctx.state = sort_channels(
                            list(dict.fromkeys((ctx.state or []) + [target])))
                ctx.sel = None
            elif base == "Delay":
                parts = parameters.split()
                delay = _f(parts[0]) if parts else 0.0
                unit = parts[1] if len(parts) > 1 else "ms"
                params = {"delay": delay, "unit": unit if unit in ("ms", "s", "samples") else "ms"}
                cur = ctx.sel or (ctx.state or ["L", "R"])
                mentioned.extend(cur)
                ctx.add("Delay", "Delay", params, cur)
                ctx.nodes[-1]["params"]["channels"] = ctx.channels_param(cur)
            elif base == "Convolution":
                parts = parameters.split()
                cur = ctx.sel or (ctx.state or ["L", "R"])
                mentioned.extend(cur)
                ctx.add("Convolution", "Convolution", {"file": parts[0] if parts else ""}, cur)
                ctx.nodes[-1]["params"]["channels"] = ctx.channels_param(cur)
            elif base == "GraphicEQ":
                pts = []
                for chunk in parameters.split(";"):
                    p = chunk.split()
                    if len(p) >= 2:
                        pts.append("%s %s" % (p[0], p[1]))
                cur = ctx.sel or (ctx.state or ["L", "R"])
                mentioned.extend(cur)
                ctx.add("GraphicEQ", "Graphic EQ",
                        {"points": "\n".join(pts), "channels": ctx.channels_param(cur)}, cur)
            elif base == "Include":
                ctx.add("Include", "Include", {"file": parameters.strip()}, None)
            elif base == "LoudnessCorrection":
                lc = {"state": "1", "referenceLevel": 0, "referenceOffset": 0,
                      "attenuation": 1.0, "lowShelfFreq": 75, "lowShelfSlope": 0.52,
                      "lowShelfGainRatio": 0.55, "highShelfFreq": 10000,
                      "highShelfSlope": 0.90, "highShelfGainRatio": 0.225,
                      "subsonicState": "1", "subsonicCutoff": 25,
                      "subsonicOrder": 1, "subsonicQ": 0.707}
                key_map = {"State": "state", "ReferenceLevel": "referenceLevel",
                           "ReferenceOffset": "referenceOffset",
                           "Attenuation": "attenuation",
                           "LowShelfFreq": "lowShelfFreq",
                           "LowShelfSlope": "lowShelfSlope",
                           "LowShelfGainRatio": "lowShelfGainRatio",
                           "HighShelfFreq": "highShelfFreq",
                           "HighShelfSlope": "highShelfSlope",
                           "HighShelfGainRatio": "highShelfGainRatio",
                           "SubsonicState": "subsonicState",
                           "SubsonicCutoff": "subsonicCutoff",
                           "SubsonicOrder": "subsonicOrder",
                           "SubsonicQ": "subsonicQ"}
                toks = parameters.split()
                i = 0
                while i + 1 < len(toks):
                    key = key_map.get(toks[i])
                    if key:
                        lc[key] = _f(toks[i + 1]) if key != "state" and key != "subsonicState" \
                            else str(int(_f(toks[i + 1])))
                    i += 2
                cur = ctx.sel or (ctx.state or ["L", "R"])
                mentioned.extend(cur)
                lc["channels"] = ctx.channels_param(cur)
                ctx.add("LoudnessCorrection", "Loudness correction", lc, cur)
            elif base == "Liveprog":
                # "Liveprog: <path> [key=value ...]" (path may be quoted)
                val = parameters.strip()
                filep = rest = ""
                if val.startswith('"'):
                    endq = val.find('"', 1)
                    if endq == -1:
                        raise ValueError("unterminated quote in script path")
                    filep, rest = val[1:endq], val[endq + 1:].strip()
                else:
                    bits = val.split(None, 1)
                    filep = bits[0] if bits else ""
                    rest = bits[1].strip() if len(bits) > 1 else ""
                cur = ctx.sel or (ctx.state or ["L", "R"])
                mentioned.extend(cur)
                ctx.add("Liveprog", "Liveprog", {"file": filep, "params": rest}, cur)
                ctx.nodes[-1]["params"]["channels"] = ctx.channels_param(cur)
            elif base == "Stage":
                ctx.add("Stage", "Stage", {"stage": parameters.strip() or "post-mix"}, None)
            else:
                ctx.warnings.append("Unknown command %r kept as comment" % command)
                ctx.add("Comment", command, {"text": line}, None)
        except Exception as e:
            ctx.warnings.append("Failed to parse %r: %s" % (line, e))
            ctx.add("Comment", command, {"text": line}, None)
        ctx.bypass = False
        ctx.bypass_sel = []
        bypass_sel = []   # each commented command consumes the "# Channel:" scope

    if not ctx.tail:
        # empty config
        ctx.state = ["L", "R"]
        ctx.add("DeviceIn", "Device In",
                {"device": "All", "preset": "Stereo", "channels": "L R"}, None)
    if not any(n["type"] == "DeviceOut" for n in ctx.nodes):
        out_id = "n%d" % (len(ctx.nodes) + 1)
        ctx.nodes.append({"id": out_id, "type": "DeviceOut",
                          "name": "Device Out",
                          "x": 60, "y": 100, "params": {}})
        ctx._wire(out_id, ctx.state or ["L", "R"])

    _layout(ctx)

    return {"nodes": ctx.nodes, "links": ctx.links,
            "view": {"x": 0, "y": 0, "z": 1}}, ctx.warnings


def _layout(ctx):
    """Depth columns (longest path from Device In); nodes carrying only a
    subset of the device channels drop into their own lane row below."""
    by_id = {n["id"]: n for n in ctx.nodes}
    detached = [n for n in ctx.nodes
                if n["type"] not in ("DeviceIn", "DeviceOut", "Comment")
                and not any(l["to"]["node"] == n["id"] or l["from"]["node"] == n["id"]
                            for l in ctx.links)]
    detached_ids = {n["id"] for n in detached}
    depth = {}
    full = set(ctx.state or [])
    for n in ctx.nodes:
        if n["type"] in ("Comment", "DeviceIn"):
            depth[n["id"]] = 0 if n["type"] == "DeviceIn" else 0
    for n in ctx.nodes:
        if n["type"] == "Comment" or n["id"] in detached_ids:
            continue
        ins = [l["from"]["node"] for l in ctx.links if l["to"]["node"] == n["id"]]
        depth[n["id"]] = (max((depth.get(s, 0) for s in ins), default=0) + 1) \
            if ins else (1 if n["type"] != "DeviceIn" else 0)
    lane_of = {}
    for n in ctx.nodes:
        if n["type"] == "Comment" or n["id"] in detached_ids:
            continue
        n["x"] = 60 + 260 * depth[n["id"]]
        ins_ch = {l["from"]["ch"] for l in ctx.links if l["to"]["node"] == n["id"]}
        if n["type"] not in ("DeviceIn", "DeviceOut") and ins_ch and ins_ch < full:
            key = frozenset(ins_ch)
            if key not in lane_of:
                lane_of[key] = 1 + len(lane_of)
            n["y"] = 100 + 260 * lane_of[key]
        else:
            n["y"] = 100
    # unconnected (commented-out in config) nodes: own row below the comments
    for i, n in enumerate(detached):
        n["x"] = 60 + 300 * i
        n["y"] = 680


def _preset_for(chans):
    for name, preset in CHANNEL_PRESETS.items():
        if preset and set(preset) == set(chans):
            return name
    return "Custom"


def _parse_filter(ctx, base, command, parameters, mentioned):
    p = parameters
    # LinkwitzTransform as command: "LinkwitzTransform: f0 20 Q0 0.7 fp 30 Qp 0.6"
    if base == "LinkwitzTransform":
        params = {"f0": _f(_match(r"f0\s+(" + _NUM + r")", p), 50),
                  "q0": _f(_match(r"Q0\s+(" + _NUM + r")", p), 0.707),
                  "fp": _f(_match(r"fp\s+(" + _NUM + r")", p), 30),
                  "qp": _f(_match(r"Qp\s+(" + _NUM + r")", p), 0.6)}
        cur = ctx.sel or (ctx.state or ["L", "R"])
        mentioned.extend(cur)
        ctx.add("Linkwitz", "Linkwitz transform", params, cur)
        ctx.nodes[-1]["params"]["channels"] = ctx.channels_param(cur)
        return

    # "Filter: ON <type> ..."
    tokens = p.split()
    if not tokens or tokens[0].lower() not in ("on", "off"):
        raise ValueError("expected ON/OFF")
    on = tokens[0].lower() == "on"
    ftype = tokens[1].upper() if len(tokens) > 1 else ""
    rest = " ".join(tokens[2:])

    if not on:
        ctx.warnings.append("Bypassed filter kept as comment: %s" % command)
        ctx.add("Comment", command, {"text": command + ": " + p}, None)
        return

    freq = _f(_match(r"Fc(?:orner)?\s+(" + _NUM + r")", rest), 1000)
    gain = _f(_match(r"Gain\s+(" + _NUM + r")", rest), 0.0)
    q = _match(r"Q\s+(" + _NUM + r")", rest)
    order = _match(r"Order\s+(\d+)", rest)
    slope = _match(r"(\d+)\s*dB", rest)  # "LP 24dB" style

    type_map = {"PK": ("Peaking", "Peaking EQ"), "LP": ("LowPass", "Low-pass"),
                "LPQ": ("LowPass", "Low-pass"), "HP": ("HighPass", "High-pass"),
                "HPQ": ("HighPass", "High-pass"), "BP": ("BandPass", "Band-pass"),
                "LS": ("LowShelf", "Low shelf"), "LSC": ("LowShelf", "Low shelf"),
                "HS": ("HighShelf", "High shelf"), "HSC": ("HighShelf", "High shelf"),
                "NO": ("Notch", "Notch"), "AP": ("AllPass", "All-pass")}
    if ftype == "IIR":
        order = int(_match(r"Order\s+(\d+)", p) or 2)
        coefs_str = _match(r"Coefficients((?:\s+[-+0-9.eE]+)+)", p) or ""
        coefs = coefs_str.split()
        if len(coefs) != (order + 1) * 2:
            raise ValueError("expected %d coefficients, got %d"
                             % ((order + 1) * 2, len(coefs)))
        cur = ctx.sel or (ctx.state or ["L", "R"])
        mentioned.extend(cur)
        ctx.add("IIR", "IIR (custom)",
                {"order": order, "coefficients": " ".join(coefs),
                 "channels": ctx.channels_param(cur)}, cur)
        return
    if ftype not in type_map:
        # Expression, VSTPlugin, ... — keep the line, don't lose it
        ctx.warnings.append("Filter type %r is not supported by the editor, "
                            "kept as comment: %s" % (ftype, command))
        ctx.add("Comment", ftype or "Filter", {"text": command + ": " + p}, None)
        return
    node_type, label = type_map[ftype]

    params = {}
    if node_type in ("Peaking", "LowShelf", "HighShelf"):
        params = {"freq": freq, "gain": gain,
                  "q": _f(q, 0.7071) if q else 0.7071}
    else:
        ordv = int(order) if order else (int(slope) if slope else 2)
        if ordv % 2 or ordv < 2:
            ordv = 2
        params = {"freq": freq, "order": ordv, "q": _f(q, 0.7071) if q else 0.7071}

    cur = ctx.sel or (ctx.state or ["L", "R"])
    mentioned.extend(cur)
    ctx.add(node_type, label, params, cur)
    ctx.nodes[-1]["params"]["channels"] = ctx.channels_param(cur)


def _guess_channels(_, device):
    return ["L", "R"]


def infer_device_channels(graph_text_items, mentioned):
    """Pick a channel preset from channels seen in the config."""
    chans = []
    for c in mentioned:
        if c not in chans:
            chans.append(c)
    if not chans:
        return ["L", "R"]
    return chans
