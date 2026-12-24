"""ComfyAPO — node-graph editor for Equalizer APO.

Two launch modes:
  1. Inside ComfyUI (this file is loaded as a custom node pack):
     editor at http://127.0.0.1:8188/comfyapo
  2. Standalone, without ComfyUI / torch:
     python C:\\dev\\ComfyUI\\custom_nodes\\comfy-apo\\standalone.py
     editor at http://127.0.0.1:8189/comfyapo
"""

from aiohttp import web

from .apo.routes import routes as apo_routes

# ---- ComfyUI integration (optional) ----------------------------------------

try:
    from server import PromptServer
    PromptServer.instance.app.add_routes(apo_routes)
    print("[ComfyAPO] editor UI: http://127.0.0.1:8188/comfyapo")
except Exception:
    # standalone mode: PromptServer is absent
    pass


# ---- minimal ComfyUI node glue (optional, no torch required) ----------------

class ComfyAPOConfig:
    """Carries an editor graph into a workflow and can install its config."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "graph_name": ("STRING", {"default": "untitled"}),
                "install": (["false", "true"],),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("config_text",)
    FUNCTION = "run"
    CATEGORY = "ComfyAPO"
    OUTPUT_NODE = True

    def run(self, graph_name, install):
        import json as _json
        from .apo.routes import _graph_path, DEFAULT_TARGET
        from .apo.compiler import compile_graph

        graph = _json.load(open(_graph_path(graph_name), encoding="utf-8"))
        result = compile_graph(graph)
        if result["errors"] and install == "true":
            raise RuntimeError("; ".join(result["errors"]))
        if install == "true" and DEFAULT_TARGET:
            with open(DEFAULT_TARGET, "w", encoding="utf-8") as f:
                f.write(result["text"])
        return (result["text"], {"ui": {"text": [result["text"]]}})


NODE_CLASS_MAPPINGS = {"ComfyAPOConfig": ComfyAPOConfig}
NODE_DISPLAY_NAME_MAPPINGS = {"ComfyAPOConfig": "ComfyAPO Config"}
