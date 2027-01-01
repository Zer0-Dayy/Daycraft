import io
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from support import signed_in


class BackupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.sqlite3"
        self.config = {"TESTING": True, "DATABASE": self.path}
        self.client = signed_in(self.config)
        self.password = "long-test-password"

    def export(self, whole=False, password=""):
        result = self.client.post(
            "/api/backups/export", json=dict(scope="server" if whole else "personal", password=password)
        )
        self.assertEqual(result.status_code, 200)
        data = result.data
        result.close()
        return data

    def upload(self, data, password="", key=""):
        return self.client.post(
            "/api/backups/" + ("restore" if key else "preview"),
            data=dict(backup=(io.BytesIO(data), "file.zip"), password=password, key=key),
        )

    def restore(self, data, password=""):
        preview = self.upload(data, password)
        self.assertEqual(preview.status_code, 200, preview.json)
        response = self.upload(data, password, preview.json["key"])
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue((self.path.parent / response.json["recovery"] / "1.sqlite3").exists())

    def test_personal(self):
        c = self.client
        area = c.post("/api/areas", json={"name": "Books"}).json["id"]
        project = c.post("/api/projects", json={"name": "Reading", "area_id": area}).json["id"]
        c.post(
            "/api/tasks", json=dict(title="Chapter 1", project_id=project, steps=[dict(title="Finish")])
        )
        item = c.post("/api/items", json=dict(title="Read", frequency="daily")).json
        day = c.get("/api/dashboard").json["today"]
        c.put(
            f"/api/days/{day}/items/{item['id']}", json=dict(completed=True, revision=item["revision"])
        )
        data = self.export()
        with ZipFile(io.BytesIO(data)) as z:
            doc = json.loads(z.read("planners/1.json"))
            self.assertNotIn("password", doc)
            self.assertNotIn("accounts", doc["records"])
        c.delete("/api/items/" + str(item["id"]), json=item)
        c.delete("/api/projects/" + str(project))
        self.assertEqual(self.upload(data[:20]).status_code, 400)
        self.assertEqual(self.upload(data, key="wrong").status_code, 409)
        self.assertFalse(c.get("/api/items").json["items"])
        self.restore(data)
        self.assertTrue(c.get("/api/dashboard").json["items"][0]["completed"])
        self.assertEqual(c.get("/api/workspace").json["tasks"][0]["title"], "Chapter 1")

    def test_server(self):
        c = self.client
        self.assertEqual(c.post("/api/backups/export", json={"scope": "server"}).status_code, 400)
        guest = c.application.test_client()
        guest.environ_base["HTTP_X_DAYCRAFT"] = "2"
        login = dict(username="guest", password="testpassword")
        guest.post("/api/signup", json=dict(login, code=c.post("/api/invite").json["code"]))
        guest.post("/api/areas", json=dict(name="Private"))
        self.assertEqual(
            guest.post(
                "/api/backups/export", json={"scope": "server", "password": self.password}
            ).status_code,
            403,
        )
        data = self.export(True, self.password)
        self.assertEqual(self.upload(data, "wrong").status_code, 400)
        guest.post("/api/areas", json=dict(name="Later"))
        self.restore(data, self.password)
        self.assertEqual(guest.get("/api/workspace").status_code, 401)
        self.assertEqual(guest.post("/api/login", json=login).status_code, 200)
        self.assertEqual([a["name"] for a in guest.get("/api/workspace").json["areas"]], ["Private"])

    def test_server_rollback_on_interrupted_install(self):
        from daycraft import backups
        from unittest.mock import patch

        c = self.client
        c.post("/api/areas", json=dict(name="Original"))
        data = self.export(True, self.password)
        key = self.upload(data, self.password).json["key"]
        c.post("/api/areas", json=dict(name="Recent"))
        original = backups.copy_db

        def interrupted(src, dest):
            original(src, dest)
            if dest == self.path and src.name == "daycraft.sqlite3":
                raise OSError("simulated interruption")

        with patch("daycraft.backups.copy_db", interrupted):
            self.assertEqual(self.upload(data, self.password, key).status_code, 400)
        self.assertEqual(
            [r["name"] for r in c.get("/api/workspace").json["areas"]], ["Original", "Recent"]
        )

    def test_tududi_archive_and_pictures(self):
        from test_recovery import sample

        c = self.client

        def submit(key=None):
            body = {"files": [(io.BytesIO(raw), name) for name, raw in files.items()], "avatar": "yes"}
            if key:
                body["key"] = key
            return c.post("/api/import/" + ("confirm" if key else "preview"), data=body)

        files = sample()
        key = submit().json["key"]
        self.assertEqual(submit(key).status_code, 200)
        avatar = c.get("/api/avatar").data
        cover = c.get("/api/projects/1/cover").data
        self.assertTrue(avatar and cover)
        original = self.export(password=self.password)
        c.delete("/api/avatar")
        c.delete("/api/projects/1/cover")
        self.restore(original, self.password)
        self.assertEqual(c.get("/api/avatar").data, avatar)
        self.assertEqual(c.get("/api/projects/1/cover").data, cover)
        self.assertTrue(submit(key).json["duplicate"])
