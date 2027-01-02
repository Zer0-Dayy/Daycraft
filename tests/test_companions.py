"""Exercise both companions against one real loopback server, with independent credentials."""

import io
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from werkzeug.serving import make_server

from daycraft.local import PrivateRequest, start
from daycraft.sync import PREFIX
from support import signed_in


class CompanionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.home = signed_in(dict(TESTING=True, DATABASE=self.root / "home.db"))
        self.home.post("/api/projects", json=dict(name="Shared book"))
        http = make_server("127.0.0.1", 0, self.home.application, request_handler=PrivateRequest)
        self.addCleanup(http.server_close)
        Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.shutdown)
        self.address = f"http://127.0.0.1:{http.server_port}"

    def launch(self, name):
        keys = {}

        def store(device, *value):
            if value:
                keys[device] = value[0]
            return keys.get(device)

        server, host, url = start(self.root / name, "UTC", store, name)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = server.app.test_client()
        client.environ_base.update(HTTP_X_DAYCRAFT="1", HTTP_HOST=host)
        server.app.config["SERVER_NAME"] = host
        self.assertEqual(client.get("/").status_code, 403)
        self.assertEqual(client.get("/?" + urlsplit(url).query, follow_redirects=True).status_code, 200)
        return client

    def pair(self, client):
        code = self.home.post(PREFIX + "code").json["code"]
        result = client.post(
            "/api/companion/pair", json=dict(address=self.address, code=code, trusted=True)
        )
        self.assertEqual(result.status_code, 200, result.json)
        preview = self.sync(client)
        self.assertTrue(self.sync(client, key=preview["key"])["ok"])

    def sync(self, client, **body):
        result = client.post("/api/companion/sync", json=body)
        self.assertEqual(result.status_code, 200, result.json)
        return result.json

    def test_three_way_conflict_and_offline_backup(self):
        ubuntu, mac = self.launch("Ubuntu laptop"), self.launch("Mac")
        self.pair(ubuntu)
        self.pair(mac)
        devices = self.home.get(PREFIX + "devices").json["devices"]
        self.assertEqual({d["name"] for d in devices}, {"Ubuntu laptop", "Mac"})
        for c, name in [(self.home, "Server"), (ubuntu, "Ubuntu"), (mac, "Mac")]:
            c.post("/api/areas", json=dict(name=name))
            if c is not self.home:
                c.put("/api/projects/1", json=dict(name=name))
        self.sync(ubuntu)
        review = self.sync(mac)
        (conflict,) = review["conflicts"]
        self.sync(mac, key=review["key"], choices={conflict["id"]: "local"})
        self.sync(ubuntu)
        for c in (self.home, ubuntu, mac):
            data = c.get("/api/workspace").json
            self.assertEqual(data["projects"][0]["name"], "Mac")
            self.assertEqual({a["name"] for a in data["areas"]}, {"Ubuntu", "Server", "Mac"})
        password = "temporary-passphrase"
        with ubuntu.post("/api/backups/export", json=dict(password=password)) as response:
            backup = response.data

        def upload(action, **kwargs):
            fields = dict(backup=(io.BytesIO(backup), "ubuntu.zip"), password=password, **kwargs)
            result = mac.post("/api/backups/" + action, data=fields)
            self.assertEqual(result.status_code, 200, result.json)
            return result.json

        upload("restore", key=upload("preview")["key"])
        self.assertFalse(mac.get("/api/companion").json["paired"])
        self.assertEqual(len(mac.get("/api/workspace").json["areas"]), 3)
