"""One local planner per Ubuntu user. No daemon, system service or fixed port."""

import os
import secrets
import sys
from pathlib import Path
from threading import Thread

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gtk, WebKit, Gio, GLib
from werkzeug.serving import make_server, WSGIRequestHandler
from . import create_app, InvalidInput

APP_ID = "io.github.Zer0Dayy.Daycraft"


def keyring(device, *value):
    # Load the secret service only for explicit pairing, sync or disconnect.
    gi.require_version("Secret", "1")
    from gi.repository import Secret

    schema = Secret.Schema.new(
        APP_ID, Secret.SchemaFlags.NONE, {"device": Secret.SchemaAttributeType.STRING}
    )
    attrs = {"device": device}
    try:
        if not value:
            return Secret.password_lookup_sync(schema, attrs, None)
        if value[0] is None:
            return Secret.password_clear_sync(schema, attrs, None)
        if not Secret.password_store_sync(
            schema, attrs, Secret.COLLECTION_DEFAULT, "Daycraft home server", value[0], None
        ):
            raise InvalidInput("Unable to save the device token.")
    except GLib.Error:
        raise InvalidInput("Unlock your Ubuntu keyring and try again.")


class PrivateRequest(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


class Daycraft(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.server = None
        self.dialogs = set()

    def do_activate(self):
        if self.get_active_window():
            self.get_active_window().present()
            return
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "daycraft"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = secrets.token_urlsafe(32)
        app = create_app(
            dict(
                DESKTOP=True,
                DATABASE=root / "planner.sqlite3",
                LOCAL_KEY=key,
                KEYRING=keyring,
                TIMEZONE=GLib.TimeZone.new_local().get_identifier(),
            )
        )
        self.server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=PrivateRequest)
        host = app.config["LOCAL_HOST"] = f"127.0.0.1:{self.server.server_port}"
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.window = Gtk.ApplicationWindow(
            application=self, title="Daycraft", default_width=1200, default_height=800
        )
        self.window.set_icon_name(APP_ID)
        session = WebKit.NetworkSession.new_ephemeral()
        session.set_proxy_settings(WebKit.NetworkProxyMode.NO_PROXY, None)
        session.connect("download-started", self.download)
        self.web = WebKit.WebView(network_session=session)
        self.web.get_settings().set_hardware_acceleration_policy(WebKit.HardwareAccelerationPolicy.NEVER)
        self.web.connect("decide-policy", self.policy, host)
        self.window.set_child(self.web)
        self.window.present()
        self.web.load_uri(f"http://{host}/?open={key}")

    def policy(self, view, decision, kind, host):
        if kind in (
            WebKit.PolicyDecisionType.NAVIGATION_ACTION,
            WebKit.PolicyDecisionType.NEW_WINDOW_ACTION,
        ):
            url = decision.get_navigation_action().get_request().get_uri()
            if not url.startswith((f"http://{host}/", f"blob:http://{host}/")):
                decision.ignore()
                return True
        return False

    def download(self, session, download):
        def choose(download, suggested):
            dialog = Gtk.FileChooserNative.new(
                "Save from Daycraft", self.window, Gtk.FileChooserAction.SAVE, "Save", "Cancel"
            )
            dialog.set_current_name(Path(suggested).name)
            self.dialogs.add(dialog)

            def response(dialog, status):
                path = dialog.get_file() if status == Gtk.ResponseType.ACCEPT else None
                if path and path.get_path():
                    download.set_allow_overwrite(True)
                    download.set_destination(path.get_path())
                else:
                    download.cancel()
                self.dialogs.discard(dialog)
                dialog.destroy()

            dialog.connect("response", response)
            dialog.show()
            return True

        download.connect("decide-destination", choose)

    def do_shutdown(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        Gtk.Application.do_shutdown(self)


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(Daycraft().run(sys.argv))
