import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from daycraft import create_app
from support import signed_in


class PlannerTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2026, 11, 15, 22, 59, tzinfo=timezone.utc)
        self.path = Path(directory.name) / "planner.sqlite3"
        self.config = {
            "TESTING": True,
            "DATABASE": self.path,
            "TIMEZONE": "Africa/Tunis",
            "NOW": lambda: self.now,
        }
        self.client = signed_in(self.config)
        self.area = self.client.post("/api/areas", json={"name": "Engineering"}).json["id"]
        self.project = self.client.post(
            "/api/projects", json={"name": "Book", "area_id": self.area}
        ).json["id"]

    def task(self, steps=0):
        resp = self.client.post(
            "/api/tasks",
            json={
                "title": "Read",
                "project_id": self.project,
                "steps": [{"title": str(i)} for i in range(steps)],
                "due": "2026-11-01",
                "tags": ["test"],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.json)
        return resp.json

    def update(self, task):
        response = self.client.put("/api/tasks/" + str(task["id"]), json=task)
        self.assertEqual(response.status_code, 200, response.json)
        return response.json

    def workspace(self):
        return self.client.get("/api/workspace").json

    def dashboard(self):
        return self.client.get("/api/dashboard").json

    def plan(self, *tasks):
        d = self.dashboard()
        r = self.client.put(
            "/api/plan",
            json={
                "ids": [t["id"] for t in tasks],
                "previous": [t["id"] for t in d["tasks"]],
                "day": d["today"],
            },
        )
        self.assertEqual(r.status_code, 204, r.json if r.status_code != 204 else None)

    def test_project_state_tracks_eligible_tasks(self):
        def state():
            return self.workspace()["projects"][0]["state"]

        self.assertEqual(state(), "idea")
        first = self.task()
        second = self.task()
        self.assertEqual(state(), "planned")
        first = self.update(dict(first, status="done"))
        self.assertEqual(state(), "in_progress")
        second = self.update(dict(second, status="done"))
        self.assertEqual(state(), "completed")
        second = self.update(dict(second, status="not_started"))
        self.assertEqual(state(), "in_progress")
        self.update(dict(second, status="cancelled"))
        self.assertEqual(state(), "completed")
        self.update(dict(first, status="archived"))
        self.assertEqual(state(), "idea")
        task = self.task(2)
        task["steps"][0]["done"] = True
        self.update(task)
        self.assertEqual(state(), "in_progress")

    def test_quick_add_and_saved_order(self):
        url = f"/api/projects/{self.project}"
        batch = url + "/tasks/batch"
        response = self.client.post(batch, json={"titles": ["One", "Two"]})
        self.assertEqual(response.status_code, 201)
        ids = response.json["ids"]
        self.assertEqual(self.client.post(batch, json={"titles": ["Three", " "]}).status_code, 400)
        self.assertEqual([t["title"] for t in self.workspace()["tasks"]], ["One", "Two"])
        self.assertFalse(self.dashboard()["tasks"])
        other = self.client.post("/api/areas", json={"name": "Art"}).json["id"]
        for endpoint, previous in [(url + "/order", ids), ("/api/areas/order", [self.area, other])]:
            body = {"previous": previous, "ids": previous[::-1]}
            self.assertEqual(self.client.put(endpoint, json=body).status_code, 204)
            self.assertEqual(self.client.put(endpoint, json=body).status_code, 409)
        self.client = signed_in(self.config)
        workspace = self.workspace()
        self.assertEqual([a["id"] for a in workspace["areas"]], [other, self.area])
        self.assertEqual([t["id"] for t in workspace["tasks"]], ids[::-1])

    def test_rollover_offline_combined_and_finalized_history(self):
        task = self.task(4)
        self.assertFalse(self.dashboard()["tasks"])  # overdue is only a suggestion
        self.plan(task)
        self.client.post("/api/items", json={"title": "Water", "frequency": "daily"})
        for step in task["steps"][:2]:
            step["done"] = True
        task = self.update(task)
        today = "2026-11-15"
        self.assertEqual(self.dashboard()["progress"][today], {"done": 2, "total": 5})
        self.now += timedelta(minutes=1)
        d = self.dashboard()
        self.assertEqual(d["task_progress"]["2026-11-16"], {"done": 0, "total": 2})
        self.assertEqual(d["tasks"][0]["due"], "2026-11-01")
        self.assertTrue(d["tasks"][0]["carried"])
        task["steps"][2]["done"] = True
        task = self.update(task)
        self.now += timedelta(days=3)
        self.client = signed_in(self.config)
        self.assertEqual(len(self.dashboard()["tasks"]), 1)
        task["steps"][3]["done"] = True
        self.assertEqual(self.update(task)["status"], "done")
        expected = {
            today: {"done": 2, "total": 4},
            "2026-11-16": {"done": 1, "total": 2},
            "2026-11-17": {"done": 0, "total": 1},
            "2026-11-18": {"done": 0, "total": 1},
            "2026-11-19": {"done": 1, "total": 1},
        }
        self.assertEqual(self.dashboard()["task_progress"], expected)
        self.now += timedelta(days=1)
        self.assertFalse(self.dashboard()["tasks"])
        self.client.delete("/api/projects/" + str(self.project))
        self.assertEqual(self.dashboard()["task_progress"], expected)
        self.assertTrue(
            all(day == {"done": 0, "total": 1} for day in self.dashboard()["habit_progress"].values())
        )

    def test_trash_restore_and_deletions(self):
        a, b = self.task(2), self.task()
        self.plan(a, b)
        self.client.delete("/api/areas/" + str(self.area))
        self.assertIsNone(self.workspace()["projects"][0]["area_id"])
        self.client.delete("/api/tasks/" + str(a["id"]))
        self.assertEqual(len(self.dashboard()["tasks"]), 1)
        self.now += timedelta(days=2)
        self.client.post("/api/trash/" + str(a["id"]))
        self.assertEqual(len(self.dashboard()["tasks"]), 1)
        self.assertFalse(self.workspace()["tasks"][0]["trashed"])
        self.assertEqual(len(self.workspace()["tasks"][0]["steps"]), 2)
        self.assertEqual(self.client.delete("/api/trash/" + str(a["id"])).status_code, 409)
        self.plan()
        self.now += timedelta(days=1)
        self.assertFalse(self.dashboard()["tasks"])
        self.client.delete("/api/tasks/" + str(a["id"]))
        self.client.delete("/api/trash/" + str(a["id"]))
        self.assertEqual(len(self.workspace()["tasks"]), 1)
        self.client.delete("/api/tasks/" + str(b["id"]))
        self.client.delete("/api/projects/" + str(self.project))
        self.assertFalse(self.workspace()["tasks"])

    def test_revisions_plan_reorder_and_invalid_writes(self):
        a, b = self.task(), self.task()
        self.plan(b, a)
        self.assertEqual([t["id"] for t in self.dashboard()["tasks"]], [b["id"], a["id"]])
        self.assertEqual(
            self.client.put(
                "/api/plan", json={"day": "2026-11-15", "previous": [], "ids": []}
            ).status_code,
            409,
        )
        self.assertEqual(self.client.post("/api/tasks", json={"title": "No project"}).status_code, 400)
        self.update({**a, "title": "Updated"})
        self.assertEqual(self.client.put("/api/tasks/" + str(a["id"]), json=a).status_code, 409)
        self.update({**b, "status": "cancelled"})
        self.assertEqual(len(self.dashboard()["tasks"]), 1)

    def test_private_sessions_and_single_use_invite(self):
        task = self.task()
        self.client.post("/api/items", json={"title": "Private", "frequency": "daily"})
        self.client.put("/api/schedule", json={"start": 240, "end": 1320, "blocks": [], "revision": 0})
        guest = create_app(self.config).test_client()
        self.assertEqual(guest.get("/api/workspace").status_code, 401)
        self.assertEqual(guest.post("/api/signup", json={}).status_code, 403)
        guest.environ_base["HTTP_X_DAYCRAFT"] = "guest"
        signup = {
            "username": "Another",
            "password": "test-password",
            "code": self.client.post("/api/invite").json["code"],
        }
        self.assertEqual(guest.post("/api/signup", json=signup).status_code, 200)
        self.assertEqual(
            guest.post("/api/signup", json={**signup, "username": "Third"}).status_code, 403
        )
        guest.environ_base["HTTP_X_DAYCRAFT"] = "2"
        self.assertEqual(guest.post("/api/invite").status_code, 403)
        self.assertFalse(guest.get("/api/workspace").json["projects"])
        self.assertFalse(guest.get("/api/items").json["items"])
        self.assertEqual(guest.get("/api/schedule").json["revision"], 0)
        self.assertEqual(guest.delete("/api/tasks/" + str(task["id"])).status_code, 404)
        self.assertEqual(len(self.workspace()["tasks"]), 1)
        self.assertEqual(
            guest.put(
                "/api/profile",
                json={
                    "username": "Other",
                    "timezone": "UTC",
                    "current": "test-password",
                    "password": "changed-password",
                },
            ).status_code,
            200,
        )
        self.assertEqual(guest.get("/api/dashboard").json["timezone"], "UTC")
        guest.post("/api/logout")
        self.assertEqual(guest.get("/api/dashboard").status_code, 401)

    def test_upgrade_backup_and_claim(self):
        path = self.path.with_name("legacy.sqlite3")
        with sqlite3.connect(path) as db:
            db.executescript("""CREATE TABLE weekly_schedule(id INTEGER PRIMARY KEY,revision INTEGER,
                start_minute INTEGER,end_minute INTEGER,blocks TEXT);
                INSERT INTO weekly_schedule VALUES(1,9,240,1320,'[]');""")
        client = signed_in({**self.config, "DATABASE": path})
        self.assertEqual(client.get("/api/schedule").json["revision"], 9)
        with sqlite3.connect(str(path) + ".pre-v3") as old:
            self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(old.execute("SELECT revision FROM weekly_schedule").fetchone()[0], 9)
