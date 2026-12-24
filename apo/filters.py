"""Filter node definitions for the ComfyAPO editor.

Shared by backend (compile/analyze) and frontend (palette + inspector).
Field types: float, int, text, combo, bool, points (GraphicEQ), routing (Copy).
"""

APO_CONFIG_DIR = "C:\\Program Files\\EqualizerAPO\\config"
DEFAULT_TARGET = APO_CONFIG_DIR + "\\ComfyAPO\\config.txt"

CHANNEL_PRESETS = {
    "Stereo": ["L", "R"],
    "2.1": ["L", "R", "LFE"],
    "5.1": ["L", "R", "C", "LFE", "SL", "SR"],
    "7.1": ["L", "R", "C", "LFE", "SL", "SR", "BL", "BR"],
    "7.1.4 Atmos": ["L", "R", "C", "LFE", "SL", "SR", "BL", "BR", "TFL", "TFR"],
    "Custom": [],
}

CHANNEL_COLORS = {
    "L": "#4f9cff", "R": "#ff5c5c", "C": "#ffd24f", "LFE": "#b46bff",
    "SL": "#37d6a0", "SR": "#37b7d6", "BL": "#8fd637", "BR": "#d6a137",
    "TFL": "#ff9ad5", "TFR": "#9affc2",
}
DEFAULT_CHANNEL_COLOR = "#9aa4b2"

ALL_FILTER_KINDS = ["routing", "eq", "time", "other"]


def fnum(v, nd=6):
    """Format a number APO-style: no trailing zeros."""
    f = float(v)
    if f.is_integer():
        return str(int(f))
    return ("{:." + str(nd) + "f}").format(f).rstrip("0").rstrip(".")


def param(node, key, default=None):
    """Read a node parameter: params dict preferred, flat fallback,
    then the filter definition default."""
    params = node.get("params") or node
    v = params.get(key)
    if v is not None:
        return v
    for f in FILTER_DEFS.get(node.get("type", ""), {}).get("fields", []):
        if f["key"] == key:
            return f.get("default", default)
    return default


FILTER_DEFS = {
    "DeviceIn": {
        "label": "Device In", "kind": "routing", "color": "#5b6b7c", "icon": "IN",
        "desc": "Entry point. Defines channel set and the Device: line.",
        "fields": [
            {"key": "device", "label": "Device", "type": "text", "default": "All"},
            {"key": "preset", "label": "Channels", "type": "combo",
             "options": list(CHANNEL_PRESETS.keys()), "default": "Stereo"},
            {"key": "channels", "label": "Custom channels", "type": "text",
             "default": "L R", "hint": "space-separated, used when preset = Custom"},
        ],
    },
    "DeviceOut": {
        "label": "Device Out", "kind": "routing", "color": "#8c3b3b", "icon": "OUT",
        "desc": "Endpoint of the signal chain.",
        "fields": [],
    },
    "Copy": {
        "label": "Copy / Mixer", "kind": "routing", "color": "#b06010", "icon": "CPY",
        "desc": "Channel routing and mixing, e.g. L=L+R or LFE=0.5*L+0.5*R.",
        "fields": [
            {"key": "routing", "label": "Routing", "type": "routing",
             "default": "L=L\nR=R", "hint": "one assignment per line: Target=Src1+a*Src2"},
        ],
    },
    "Preamp": {
        "label": "Preamp", "kind": "eq", "color": "#4a5d8a", "icon": "PMP",
        "desc": "Global gain (Preamp line).",
        "fields": [
            {"key": "gain", "label": "Gain, dB", "type": "float", "default": 0.0,
             "min": -30, "max": 30, "step": 0.1},
        ],
    },
    "Peaking": {
        "label": "Peaking EQ", "kind": "eq", "color": "#1e7d6f", "icon": "PK",
        "desc": "Parametric bell filter (PK).",
        "fields": [
            {"key": "freq", "label": "Freq, Hz", "type": "float", "default": 100.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "gain", "label": "Gain, dB", "type": "float", "default": 3.0,
             "min": -30, "max": 30, "step": 0.1},
            {"key": "q", "label": "Q", "type": "float", "default": 1.0,
             "min": 0.1, "max": 20, "step": 0.05},
            {"key": "channels", "label": "Channels", "type": "text", "default": "",
             "hint": "empty = all incoming"},
        ],
    },
    "LowPass": {
        "label": "Low-pass", "kind": "eq", "color": "#28527a", "icon": "LP",
        "desc": "Butterworth LP (Order) or custom-Q LP.",
        "fields": [
            {"key": "freq", "label": "Freq, Hz", "type": "float", "default": 1000.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "order", "label": "Order (2-8, even)", "type": "int", "default": 2,
             "min": 2, "max": 8, "step": 2},
            {"key": "q", "label": "Q (order=2 only)", "type": "float", "default": 0.7071,
             "min": 0.1, "max": 20, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "HighPass": {
        "label": "High-pass", "kind": "eq", "color": "#28527a", "icon": "HP",
        "desc": "Butterworth HP (Order) or custom-Q HP.",
        "fields": [
            {"key": "freq", "label": "Freq, Hz", "type": "float", "default": 100.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "order", "label": "Order (2-8, even)", "type": "int", "default": 2,
             "min": 2, "max": 8, "step": 2},
            {"key": "q", "label": "Q (order=2 only)", "type": "float", "default": 0.7071,
             "min": 0.1, "max": 20, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "LowShelf": {
        "label": "Low shelf", "kind": "eq", "color": "#3d7a28", "icon": "LS",
        "desc": "Low-shelf filter (LS).",
        "fields": [
            {"key": "freq", "label": "Freq, Hz", "type": "float", "default": 100.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "gain", "label": "Gain, dB", "type": "float", "default": 3.0,
             "min": -30, "max": 30, "step": 0.1},
            {"key": "q", "label": "Q", "type": "float", "default": 0.7071,
             "min": 0.1, "max": 20, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "HighShelf": {
        "label": "High shelf", "kind": "eq", "color": "#3d7a28", "icon": "HS",
        "desc": "High-shelf filter (HS).",
        "fields": [
            {"key": "freq", "label": "Freq, Hz", "type": "float", "default": 8000.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "gain", "label": "Gain, dB", "type": "float", "default": -2.0,
             "min": -30, "max": 30, "step": 0.1},
            {"key": "q", "label": "Q", "type": "float", "default": 0.7071,
             "min": 0.1, "max": 20, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "BandPass": {
        "label": "Band-pass", "kind": "eq", "color": "#28527a", "icon": "BP",
        "desc": "Band-pass filter (BP).",
        "fields": [
            {"key": "freq", "label": "Center, Hz", "type": "float", "default": 1000.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "q", "label": "Q", "type": "float", "default": 1.0,
             "min": 0.1, "max": 20, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "Notch": {
        "label": "Notch", "kind": "eq", "color": "#7a2847", "icon": "NO",
        "desc": "Notch filter (NO).",
        "fields": [
            {"key": "freq", "label": "Freq, Hz", "type": "float", "default": 50.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "q", "label": "Q", "type": "float", "default": 8.0,
             "min": 0.1, "max": 40, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "AllPass": {
        "label": "All-pass", "kind": "eq", "color": "#5a5a7a", "icon": "AP",
        "desc": "All-pass filter (AP), phase only.",
        "fields": [
            {"key": "freq", "label": "Freq, Hz", "type": "float", "default": 1000.0,
             "min": 1, "max": 24000, "step": 1},
            {"key": "q", "label": "Q", "type": "float", "default": 0.7071,
             "min": 0.1, "max": 20, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "Linkwitz": {
        "label": "Linkwitz transform", "kind": "eq", "color": "#6b4a8a", "icon": "LT",
        "desc": "Linkwitz transform for speaker extension.",
        "fields": [
            {"key": "f0", "label": "F0, Hz", "type": "float", "default": 50.0,
             "min": 1, "max": 1000, "step": 0.1},
            {"key": "q0", "label": "Q0", "type": "float", "default": 0.707,
             "min": 0.1, "max": 10, "step": 0.01},
            {"key": "fp", "label": "Fp, Hz", "type": "float", "default": 30.0,
             "min": 1, "max": 1000, "step": 0.1},
            {"key": "qp", "label": "Qp", "type": "float", "default": 0.6,
             "min": 0.1, "max": 10, "step": 0.01},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "IIR": {
        "label": "IIR (custom)", "kind": "eq", "color": "#7a3b5a", "icon": "IIR",
        "desc": "Custom IIR filter: Order N + (N+1)*2 coefficients (b0..bN a0..aN).",
        "fields": [
            {"key": "order", "label": "Order", "type": "int", "default": 2,
             "min": 1, "max": 32, "step": 1},
            {"key": "coefficients", "label": "Coefficients (b0..bN a0..aN)",
             "type": "text", "default": "0.0380602 0.0761205 0.0380602 1.2706 -1.84776 0.729402",
             "hint": "space-separated, (order+1)*2 numbers"},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "LoudnessCorrection": {
        "label": "Loudness correction", "kind": "other", "color": "#2f6e5e", "icon": "LDN",
        "desc": "Equalizer APO loudness correction (isobaric EQ + subsonic). "
                "Shelf gains depend on system volume; 'Volume' sets the analysis point.",
        "fields": [
            {"key": "state", "label": "State", "type": "combo",
             "options": ["0", "1"], "default": "1"},
            {"key": "referenceLevel", "label": "Reference level, dB", "type": "float",
             "default": 0.0, "step": 0.1},
            {"key": "referenceOffset", "label": "Reference offset, dB", "type": "float",
             "default": 0.0, "step": 0.1},
            {"key": "attenuation", "label": "Attenuation", "type": "float",
             "default": 1.0, "min": 0, "max": 1, "step": 0.01},
            {"key": "lowShelfFreq", "label": "Low shelf freq, Hz", "type": "float",
             "default": 75.0, "step": 0.1},
            {"key": "lowShelfSlope", "label": "Low shelf slope (Q)", "type": "float",
             "default": 0.52, "step": 0.01},
            {"key": "lowShelfGainRatio", "label": "Low shelf gain ratio", "type": "float",
             "default": 0.55, "min": 0, "max": 1, "step": 0.01},
            {"key": "highShelfFreq", "label": "High shelf freq, Hz", "type": "float",
             "default": 10000.0, "step": 1},
            {"key": "highShelfSlope", "label": "High shelf slope (Q)", "type": "float",
             "default": 0.90, "step": 0.01},
            {"key": "highShelfGainRatio", "label": "High shelf gain ratio", "type": "float",
             "default": 0.225, "min": 0, "max": 1, "step": 0.01},
            {"key": "subsonicState", "label": "Subsonic state", "type": "combo",
             "options": ["0", "1"], "default": "1"},
            {"key": "subsonicCutoff", "label": "Subsonic cutoff, Hz", "type": "float",
             "default": 25.0, "step": 0.1},
            {"key": "subsonicOrder", "label": "Subsonic order", "type": "int",
             "default": 1, "min": 1, "max": 8, "step": 1},
            {"key": "subsonicQ", "label": "Subsonic Q", "type": "float",
             "default": 0.707, "step": 0.001},
            {"key": "liveVolume", "label": "Volume from Windows", "type": "bool",
             "default": True,
             "hint": "analysis volume follows the live Windows master volume"},
            {"key": "volume", "label": "Volume for analysis, dB", "type": "float",
             "default": 0.0, "step": 0.5},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "GraphicEQ": {
        "label": "Graphic EQ", "kind": "eq", "color": "#0e7490", "icon": "GEQ",
        "desc": "GraphicEQ: freq/gain points, APO interpolates between them.",
        "fields": [
            {"key": "points", "label": "Points (freq gain)", "type": "points",
             "default": "20 0\n100 0\n1000 0\n10000 0\n20000 0",
             "hint": "drag dots on the curve; dblclick = add/remove point"},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "Delay": {
        "label": "Delay", "kind": "time", "color": "#6d28a8", "icon": "DLY",
        "desc": "Channel delay for time alignment.",
        "fields": [
            {"key": "delay", "label": "Delay", "type": "float", "default": 0.0,
             "min": 0, "max": 1000, "step": 0.01},
            {"key": "unit", "label": "Unit", "type": "combo",
             "options": ["ms", "s", "samples"], "default": "ms"},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "Convolution": {
        "label": "Convolution", "kind": "other", "color": "#7a5a28", "icon": "CNV",
        "desc": "Impulse-response convolution (IR .wav relative to config dir).",
        "fields": [
            {"key": "file", "label": "IR file", "type": "text", "default": "IR.wav"},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "Include": {
        "label": "Include", "kind": "other", "color": "#555f6b", "icon": "INC",
        "desc": "Include another config file.",
        "fields": [
            {"key": "file", "label": "File", "type": "text", "default": "example.txt"},
        ],
    },
    "Stage": {
        "label": "Stage", "kind": "other", "color": "#4a6b5a", "icon": "STG",
        "desc": "Limit following context to a processing stage.",
        "fields": [
            {"key": "stage", "label": "Stage", "type": "combo",
             "options": ["capture", "pre-mix", "post-mix"], "default": "post-mix"},
        ],
    },
    "Liveprog": {
        "label": "Liveprog script", "kind": "other", "color": "#a855f7", "icon": "LPG",
        "desc": "Liveprog: EEL2 script (.eel), parameters as key=value pairs.",
        "fields": [
            {"key": "file", "label": "Script", "type": "text", "default": "script.eel"},
            {"key": "params", "label": "Params (key=value ...)", "type": "text", "default": ""},
            {"key": "channels", "label": "Channels", "type": "text", "default": ""},
        ],
    },
    "Comment": {
        "label": "Comment", "kind": "other", "color": "#3f4650", "icon": "#",
        "desc": "Comment line in the generated config.",
        "fields": [
            {"key": "text", "label": "Text", "type": "text", "default": "note"},
        ],
    },
}

FILTER_KINDS = {
    # Copy/Mixer is not user-facing: summing/routing lives in the wires
    # (several wires into one input pin = sum, wire into another pin = remap)
    "routing": ["DeviceIn", "DeviceOut"],
    "eq": ["Preamp", "Peaking", "LowPass", "HighPass", "LowShelf", "HighShelf",
           "BandPass", "Notch", "AllPass", "Linkwitz", "GraphicEQ", "IIR"],
    "time": ["Delay"],
    "other": ["Convolution", "Include", "Stage", "LoudnessCorrection", "Liveprog",
              "Comment"],
}

# canonical pin ordering used everywhere (parser, compiler, UI pins)
CANONICAL_CHANNELS = ["L", "R", "C", "LFE", "SL", "SR", "RL", "RR", "BL", "BR"]


def channel_sort_key(ch):
    ch = str(ch)
    if ch in CANONICAL_CHANNELS:
        return (0, CANONICAL_CHANNELS.index(ch), "")
    return (1, len(CANONICAL_CHANNELS), ch)


def sort_channels(chans):
    return sorted(chans, key=channel_sort_key)
