"""HTTP routes for the ComfyAPO editor.

Served by the standalone server (standalone.py, aiohttp + numpy only).
"""

import json
import os
import traceback
from datetime import datetime

from aiohttp import web

from .filters import (FILTER_DEFS, FILTER_KINDS, CHANNEL_PRESETS,
                      CANONICAL_CHANNELS,
                      DEFAULT_TARGET, APO_CONFIG_DIR)
from .compiler import compile_graph, analyze_graph

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
GRAPHS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "graphs")
os.makedirs(GRAPHS_DIR, exist_ok=True)

routes = web.RouteTableDef()


def _json(data, status=200):
    return web.json_response(data, status=status)


def _err(message, status=400):
    return _json({"error": message}, status=status)


# ---------------------------------------------------------------- static UI

@routes.get("/comfyapo")
async def apo_index(request):
    return web.FileResponse(os.path.join(WEB_DIR, "index.html"))


@routes.get("/comfyapo/app.js")
async def apo_app_js(request):
    return web.FileResponse(
        os.path.join(WEB_DIR, "app.js"),
        headers={"Content-Type": "application/javascript; charset=utf-8"},
    )


@routes.get("/comfyapo/ui.js")
async def apo_ui_js(request):
    return web.FileResponse(
        os.path.join(WEB_DIR, "ui.js"),
        headers={"Content-Type": "application/javascript; charset=utf-8"},
    )


@routes.get("/comfyapo/apo.css")
async def apo_css(request):
    return web.FileResponse(
        os.path.join(WEB_DIR, "apo.css"),
        headers={"Content-Type": "text/css; charset=utf-8"},
    )


# ---------------------------------------------------------------- info API

@routes.get("/api/apo/volume")
async def apo_volume(request):
    """Live Windows master volume for the loudness analysis point."""
    import asyncio
    from .winvolume import get_master_volume_cached
    try:
        loop = asyncio.get_event_loop()
        scalar, db = await loop.run_in_executor(None, get_master_volume_cached)
        return _json({"ok": True, "scalar": scalar, "db": db})
    except Exception as e:
        return _json({"ok": False, "db": 0.0, "scalar": 0.0, "error": str(e)})


@routes.get("/api/apo/info")
async def apo_info(request):
    return _json({
        "apo_config_dir": APO_CONFIG_DIR,
        "apo_found": APO_CONFIG_DIR is not None,
        "default_target": DEFAULT_TARGET,
        "graphs": _graph_names(),
        "channel_presets": CHANNEL_PRESETS,
        "channel_order": CANONICAL_CHANNELS,
        "filter_defs": FILTER_DEFS,
        "filter_kinds": FILTER_KINDS,
    })


def _graph_names():
    return sorted(f[:-5] for f in os.listdir(GRAPHS_DIR) if f.endswith(".json"))


# ---------------------------------------------------------------- graphs CRUD

def _graph_path(name):
    safe = "".join(c for c in name if c.isalnum() or c in "-_ ").strip()
    if not safe:
        raise ValueError("empty graph name")
    return os.path.join(GRAPHS_DIR, safe + ".json")


@routes.get("/api/apo/graph")
async def apo_graph_get(request):
    name = request.query.get("name", "")
    try:
        with open(_graph_path(name), "r", encoding="utf-8") as f:
            return _json({"name": name, "graph": json.load(f)})
    except FileNotFoundError:
        return _err("graph not found", 404)
    except Exception as e:
        return _err(str(e))


@routes.post("/api/apo/graph")
async def apo_graph_save(request):
    try:
        body = await request.json()
        name = body.get("name", "").strip()
        graph = body.get("graph")
        if not name or graph is None:
            return _err("name and graph required")
        with open(_graph_path(name), "w", encoding="utf-8") as f:
            json.dump(graph, f, ensure_ascii=False, indent=1)
        return _json({"ok": True, "graphs": _graph_names()})
    except Exception as e:
        traceback.print_exc()
        return _err(str(e))


@routes.delete("/api/apo/graph")
async def apo_graph_delete(request):
    name = request.query.get("name", "")
    try:
        os.remove(_graph_path(name))
        return _json({"ok": True})
    except Exception as e:
        return _err(str(e))


# ---------------------------------------------------------------- validate / compile / analyze

@routes.post("/api/apo/validate")
async def apo_validate(request):
    try:
        from .graph import validate_graph
        graph = (await request.json())["graph"]
        return _json(validate_graph(graph))
    except Exception as e:
        return _err(str(e))


@routes.post("/api/apo/compile")
async def apo_compile(request):
    try:
        body = await request.json()
        graph = body["graph"]
        result = compile_graph(graph)
        if result["errors"]:
            return _json(result, status=400)

        if bool(body.get("install")):
            target = body.get("target") or DEFAULT_TARGET
            if target and os.path.isfile(target) and bool(body.get("backup", True)):
                import shutil
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                shutil.copy2(target, target + ".bak_" + stamp)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as f:
                f.write(result["text"])
            result["path"] = target
            result["written"] = True
        return _json(result)
    except PermissionError:
        return _err("Permission denied writing to APO config dir. "
                    "Run the server as administrator or pick another target path.", 403)
    except Exception as e:
        traceback.print_exc()
        return _err(str(e))


@routes.post("/api/apo/analyze")
async def apo_analyze(request):
    try:
        graph = (await request.json())["graph"]
        return _json(analyze_graph(graph))
    except Exception as e:
        traceback.print_exc()
        return _err(str(e))


# ---------------------------------------------------------------- import config.txt

@routes.post("/api/apo/import")
async def apo_import(request):
    """Parse an Equalizer APO config file into an editor graph."""
    from .parser import config_to_graph
    try:
        body = await request.json()
        path = body.get("path") or DEFAULT_TARGET
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        graph, warnings = config_to_graph(text)
        return _json({"graph": graph, "warnings": warnings, "path": path})
    except FileNotFoundError:
        return _err("file not found: %s" % path, 404)
    except Exception as e:
        traceback.print_exc()
        return _err(str(e))
