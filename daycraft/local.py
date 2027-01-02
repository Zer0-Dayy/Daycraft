"""Private loopback service shared by the desktop launchers."""

import secrets
from threading import Thread

from werkzeug.serving import make_server, WSGIRequestHandler

from . import create_app


class PrivateRequest(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        # The first request contains a temporary authentication secret.
        pass


def start(root, zone, keyring, device_name):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = secrets.token_urlsafe(32)
    planner = create_app(
        dict(
            DESKTOP=True,
            DEVICE_NAME=device_name,
            DATABASE=root / "planner.sqlite3",
            LOCAL_KEY=key,
            KEYRING=keyring,
            TIMEZONE=zone,
        )
    )
    server = make_server("127.0.0.1", 0, planner, threaded=True, request_handler=PrivateRequest)
    host = planner.config["LOCAL_HOST"] = f"127.0.0.1:{server.server_port}"
    Thread(target=server.serve_forever, daemon=True).start()
    return server, host, f"http://{host}/?open={key}"
