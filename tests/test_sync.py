import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from daycraft import create_app, InvalidInput
from daycraft.sync import PREFIX, address
from support import signed_in


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        self.now = datetime(2026, 10, 1, 17, tzinfo=timezone.utc)
        config = dict(TESTING=True, NOW=lambda: self.now)
        self.server = signed_in(dict(config, DATABASE=directory / "home.sqlite3"))
        self.peer = self.server.application.test_client()
        self.secrets = {}

        def secret(key, *value):
            if value:
                self.secrets[key] = value[0]
            return self.secrets.get(key)

        self.path = directory / "app.sqlite3"
        self.app = create_app(
            dict(
                config,
                DATABASE=self.path,
                DESKTOP=True,
                KEYRING=secret,
                LOCAL_HOST="localhost",
                LOCAL_KEY="private",
            )
        ).test_client()
        self.assertEqual(self.app.get("/").status_code, 403)
        self.app.get("/?open=private")
        self.app.environ_base["HTTP_X_DAYCRAFT"] = "1"
        self.messages = []

        def send(url, path, data, token=None):
            self.messages.append(data)
            result = self.peer.post(
                PREFIX + path,
                json=data,
                headers={"X-Daycraft": "sync", "Authorization": "Bearer " + str(token)},
            )
            if result.status_code != 200:
                raise InvalidInput(result.json["error"])
            return result.json

        mock = patch("daycraft.sync.post", send)
        mock.start()
        self.addCleanup(mock.stop)
        self.code = self.server.post(PREFIX + "code").json["code"]
        resp = self.app.post(
            "/api/companion/pair",
            json={"code": self.code, "address": "home-server.local", "trusted": True},
        )
        self.assertEqual(resp.status_code, 200, resp.json)
        self.project = self.server.post("/api/projects", json=dict(name="Book")).json["id"]
        self.server.post(
            "/api/tasks",
            json=dict(title="Read", project_id=self.project, steps=[dict(title="A"), dict(title="B")]),
        )

    def sync(self, **body):
        resp = self.app.post("/api/companion/sync", json=body)
        self.assertEqual(resp.status_code, 200, resp.json)
        return resp.json

    def start(self):
        preview = self.sync()
        self.assertTrue(preview["first"])
        self.assertTrue(self.sync(key=preview["key"])["ok"])

    def tasks(self, c):
        return c.get("/api/workspace").json["tasks"]

    def edit(self, c, **data):
        task = self.tasks(c)[0]
        result = c.put("/api/tasks/" + str(task["id"]), json={**task, **data})
        self.assertEqual(result.status_code, 200, result.json)

    def test_two_way_steps_and_conflict(self):
        self.start()
        for i, c in enumerate((self.app, self.server)):
            steps = self.tasks(c)[0]["steps"]
            steps[i]["done"] = True
            self.edit(c, steps=steps)
        self.sync()
        for c in (self.app, self.server):
            self.assertEqual(self.tasks(c)[0]["status"], "done")
        self.sync()
        self.assertEqual(self.messages[-1]["delta"], {})
        self.edit(self.app, title="A")
        self.edit(self.server, title="B")
        result = self.sync()
        self.assertEqual(len(result["conflicts"]), 1)
        self.assertEqual(self.tasks(self.server)[0]["title"], "B")
        self.sync(key=result["key"], choices={result["conflicts"][0]["id"]: "local"})
        self.assertEqual(self.tasks(self.server)[0]["title"], "A")

    def test_disjoint_creations_and_habits(self):
        habit = self.server.post(
            "/api/items", json=dict(title="Water", frequency="daily", steps=["1", "2"])
        ).json
        self.start()
        for i, c in enumerate((self.server, self.app)):
            p = c.get("/api/workspace").json["projects"][0]
            c.post("/api/tasks", json=dict(title=str(i), project_id=p["id"]))
            h = c.get("/api/items").json["items"][0]
            c.put(
                "/api/days/2026-10-01/items/" + str(h["id"]),
                json=dict(completed=True, step=i, revision=h["revision"]),
            )
        self.now += timedelta(days=3)
        self.sync()
        self.sync()
        for c in (self.server, self.app):
            self.assertEqual({t["title"] for t in self.tasks(c)}, {"Read", "0", "1"})
            self.assertEqual(c.get("/api/dashboard").json["habit_progress"]["2026-10-01"]["done"], 2)
        self.server.delete("/api/items/" + str(habit["id"]), json=habit)
        self.sync()
        self.assertFalse(self.app.get("/api/items").json["items"])

    def test_revocation(self):
        self.start()
        replay = self.peer.post(
            PREFIX + "pair", json=dict(code=self.code, name="x"), headers={"X-Daycraft": "sync"}
        )
        self.assertEqual(replay.status_code, 403)
        self.assertEqual(address("home-server.local"), "http://home-server.local:3000")
        self.assertEqual(address("https://host:8443"), "https://host:8443")
        self.server.delete(PREFIX + "devices/" + next(iter(self.secrets)))
        self.assertEqual(self.app.post("/api/companion/sync", json={}).status_code, 400)
        self.assertEqual(len(self.tasks(self.app)), 1)

    def test_lost_ack_retry_and_offline_carry(self):
        self.start()
        self.app.post("/api/areas", json={"name": "Only once"})
        from daycraft.sync import post as send

        def drop(url, path, body, token):
            data = send(url, path, body, token)
            if body["action"] == "commit":
                raise InvalidInput("Offline")
            return data

        with patch("daycraft.sync.post", drop):
            self.assertEqual(self.app.post("/api/companion/sync", json={}).status_code, 400)
        self.sync()
        self.assertEqual(len(self.server.get("/api/workspace").json["areas"]), 1)
        task = self.tasks(self.server)[0]
        self.server.put("/api/plan", json={"ids": [task["id"]], "previous": [], "day": "2026-10-01"})
        self.sync()
        self.edit(self.app, status="done")
        self.now += timedelta(days=3)
        self.sync()
        dashboard = self.server.get("/api/dashboard").json
        self.assertEqual(dashboard["task_progress"], {"2026-10-01": {"done": 2, "total": 2}})
        self.assertFalse(dashboard["tasks"])

    def test_first_sync_duplicate_and_deleted_task_conflict(self):
        self.app.post("/api/projects", json=dict(name="Book"))
        prompt = self.sync()
        answers = {item["id"]: "remote" for item in prompt["conflicts"]}
        self.assertTrue(any(item["duplicate"] for item in prompt["conflicts"]))
        for _ in range(4):
            prompt = self.sync(key=prompt["key"], choices=answers)
            if prompt.get("ok"):
                break
            answers.update({item["id"]: "remote" for item in prompt["conflicts"]})
        self.assertTrue(prompt.get("ok"))
        self.assertEqual(len(self.app.get("/api/workspace").json["projects"]), 1)
        self.edit(self.app, title="Keep me")
        self.server.delete("/api/tasks/1")
        prompt = self.sync()
        self.assertTrue(prompt["conflicts"])
        self.sync(key=prompt["key"], choices={item["id"]: "local" for item in prompt["conflicts"]})
        self.assertEqual(self.tasks(self.server)[0]["title"], "Keep me")

    def test_duplicate_habit_and_first_upload(self):
        self.server.post("/api/items", json=dict(title="Reading", frequency="daily"))
        self.app.post("/api/items", json=dict(title="Reading", frequency="daily"))
        prompt = self.sync()
        choices = {}
        for _ in range(5):
            if prompt.get("ok"):
                break
            choices.update({i["id"]: "remote" for i in prompt["conflicts"]})
            prompt = self.sync(key=prompt["key"], choices=choices)
        self.assertTrue(prompt.get("ok"))
        self.assertEqual(len(self.app.get("/api/items").json["items"]), 1)
        self.sync()
        self.assertFalse(self.messages[-1]["delta"])

    def test_schedule_conflict_and_stale_preview(self):
        self.start()
        for c, start in ((self.server, 350), (self.app, 400)):
            schedule = c.get("/api/schedule").json
            self.assertEqual(c.put("/api/schedule", json=dict(schedule, start=start)).status_code, 200)
        prompt = self.sync()
        self.assertTrue(prompt["conflicts"])
        self.server.post("/api/areas", json=dict(name="New data"))
        self.assertEqual(
            self.app.post("/api/companion/sync", json={"key": prompt["key"]}).status_code, 400
        )
        self.assertEqual(self.server.get("/api/schedule").json["start"], 350)
