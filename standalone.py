"""Standalone launcher for the ComfyAPO editor — no ComfyUI, no torch.

    python standalone.py [port]

Editor: http://127.0.0.1:8189/comfyapo
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from aiohttp import web

from apo.routes import routes


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8189
    app = web.Application()
    app.add_routes(routes)
    print("[ComfyAPO] standalone editor: http://127.0.0.1:%d/comfyapo" % port)
    web.run_app(app, host="127.0.0.1", port=port, print=None)


if __name__ == "__main__":
    main()
