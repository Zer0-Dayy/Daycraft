import io
import gzip
import json
import sqlite3
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

from support import signed_in


def tar(entries):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for name, value in entries.items():
            member = tarfile.TarInfo(name)
            member.size = len(value)
            archive.addfile(member, io.BytesIO(value))
    return buf.getvalue()


def sample():
    with sqlite3.connect(":memory:") as source:
        source.executescript("""
        CREATE TABLE users AS SELECT 1 id,'/uploads/avatars/a.png' avatar_image;
        CREATE TABLE areas AS SELECT 4 id,'a' uid,1 user_id,'Study' name,'' description;
        CREATE TABLE projects AS SELECT 5 id,'p' uid,1 user_id,'Read' name,4 area_id,'' description,'idea' state,
                1 priority,NULL due_date_at,'/api/uploads/projects/b.png' image_url;
        CREATE TABLE tasks(id,uid,user_id,name,project_id,parent_task_id,description,note,status,priority,
                    due_date,completed_at,recurrence_type,"order",today);
        INSERT INTO tasks VALUES
          (6,'t',1,'Book',5,NULL,'','notes',1,2,'2026-11-01',NULL,'daily',0,1),
          (7,'c',1,'Page',NULL,6,'','',2,NULL,NULL,NULL,'none',1,0),
          (8,'o',1,'Lost',NULL,42,'','',0,0,NULL,NULL,'none',2,0);
        CREATE TABLE recurring_completions AS SELECT 6 task_id,'2026-11-12' completed_at,NULL original_due_date,0 skipped
             UNION ALL SELECT 200,'2026-11-14',NULL,0;
        """)
        snapshot = source.serialize()
    picture = io.BytesIO()
    Image.new("RGB", (10, 10), "green").save(picture, "PNG")
    return {
        "database.tar.gz": tar({"./db-backup-1.sqlite3": b"unused", "./production.sqlite3": snapshot}),
        "uploads.tar.gz": tar(
            {"./avatars/a.png": picture.getvalue(), "./projects/b.png": picture.getvalue()}
        ),
    }


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.client = signed_in({"TESTING": True, "DATABASE": Path(directory.name) / "planner.sqlite3"})

    def submit(self, files, key=None, zip_it=False):
        if zip_it:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as archive:
                for name, raw in files.items():
                    archive.writestr("Tududi-Recovery/" + name, raw)
                archive.writestr("Tududi-Recovery/tududi-image.tar", b"ignored")
            files = {"Tududi-Recovery.zip": buf.getvalue()}
        body = {"files": [(io.BytesIO(value), name) for name, value in files.items()], "avatar": "yes"}
        if key:
            body["key"] = key
        return self.client.post("/api/import/" + ("confirm" if key else "preview"), data=body)

    def test_import_preview_replay_and_pictures(self):
        files = sample()
        preview = self.submit(files, zip_it=True)
        self.assertEqual(preview.status_code, 200, preview.json)
        key = preview.json["key"]
        self.assertEqual(self.client.get("/api/workspace").json["projects"], [])
        self.assertEqual(self.client.get("/api/avatar").status_code, 404)
        self.assertEqual(self.submit(files, "wrong").status_code, 409)
        result = self.submit(files, key)
        self.assertEqual(result.status_code, 200, result.json)
        report = result.json["report"]
        for name in (
            "tasks",
            "covers",
            "missing_dates",
            "orphan_steps",
            "converted_recurring",
            "linked_history",
            "unmatched_history",
        ):
            self.assertEqual(report[name], 1, name)
        self.assertEqual(report["subtasks"], 2)
        state = self.client.get("/api/workspace").json
        self.assertEqual(len(state["projects"]), 2)
        self.assertEqual(len(state["tasks"]), 2)
        self.assertTrue(state["tasks"][0]["steps"][0]["done"])
        self.assertEqual(state["tasks"][0]["note"], "notes")
        self.assertFalse(self.client.get("/api/dashboard").json["tasks"])
        for route in ("/api/avatar", "/api/projects/1/cover"):
            before = self.client.get(route)
            self.assertEqual(before.content_type, "image/webp")
            self.assertEqual(self.client.head(route).status_code, 200)
            self.assertEqual(self.client.get(route).data, before.data)
        self.client.delete("/api/tasks/1")
        self.assertTrue(self.submit(files, key, True).json["duplicate"])
        self.assertTrue(self.client.get("/api/workspace").json["tasks"][0]["trashed"])

    def test_invalid_photo_does_not_create_project_or_change_credentials(self):
        def form(data):
            return {"image": (io.BytesIO(b"invalid"), "photo.png"), "data": json.dumps(data)}

        self.assertEqual(self.client.post("/api/projects", data=form({"name": "Book"})).status_code, 400)
        self.assertFalse(self.client.get("/api/workspace").json["projects"])
        profile = {
            "username": "changed",
            "timezone": "UTC",
            "current": "testing1234",
            "password": "new password",
        }
        self.assertEqual(self.client.put("/api/profile", data=form(profile)).status_code, 400)
        self.assertEqual(
            self.client.post(
                "/api/login", json={"username": "owner", "password": "testing1234"}
            ).status_code,
            200,
        )

    def test_invited_avatar_is_private(self):
        code = self.client.post("/api/invite").json["code"]
        other = self.client.application.test_client()
        other.environ_base["HTTP_X_DAYCRAFT"] = "guest"
        account = {"username": "reader", "password": "read more books", "code": code}
        self.assertEqual(other.post("/api/signup", json=account).status_code, 200)
        other.environ_base["HTTP_X_DAYCRAFT"] = "2"
        image = io.BytesIO()
        Image.new("RGB", (8, 8), "blue").save(image, "PNG")
        data = {
            "data": json.dumps({"username": "reader", "timezone": "UTC"}),
            "image": (io.BytesIO(image.getvalue()), "a.png"),
        }
        self.assertEqual(other.put("/api/profile", data=data).status_code, 200)
        self.assertEqual(other.get("/api/avatar").status_code, 200)
        self.assertEqual(self.client.get("/api/avatar").status_code, 404)

    def test_json_uid_links_and_partial_rollback(self):
        data = {
            "areas": [{"uid": "a", "name": "Study"}],
            "projects": [{"uid": "p", "name": "Math", "area_uid": "a"}],
            "tasks": [
                {"uid": "t", "name": "Study", "project_uid": "p"},
                {"uid": "s", "name": "Practice", "parent_task_uid": "t"},
            ],
        }

        def export():
            return {"test.json.gz": gzip.compress(json.dumps({"data": data}).encode(), mtime=0)}

        key = self.submit(export()).json["key"]
        self.assertEqual(self.submit(export(), key).status_code, 200)
        state = self.client.get("/api/workspace").json
        self.assertEqual(state["projects"][0]["area_id"], state["areas"][0]["id"])
        self.assertEqual(state["tasks"][0]["steps"][0]["title"], "Practice")
        data["areas"].append({"uid": "b", "name": "New"})
        data["tasks"].append({"uid": "u", "name": ""})
        self.assertEqual(self.submit(export()).status_code, 400)
        self.assertEqual(self.client.get("/api/workspace").json, state)

    def test_reject_unsafe_or_corrupt_backup(self):
        for parts, zipped in [
            ({"../database.tar.gz": b"x"}, True),
            ({"database.tar.gz": tar({"../../production.sqlite3": b"invalid"})}, False),
            ({"database.tar.gz": b"bad"}, False),
            ({"database.tar.gz": tar({"db-backup-old.sqlite3": b"x"})}, False),
        ]:
            self.assertEqual(self.submit(parts, zip_it=zipped).status_code, 400)
        self.assertFalse(self.client.get("/api/workspace").json["tasks"])
