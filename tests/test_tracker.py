import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from daycraft import storage
from support import signed_in


class TrackerTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2026, 12, 28, 9, tzinfo=timezone.utc)
        self.config = {
            "TESTING": True,
            "DATABASE": Path(directory.name) / "test.sqlite3",
            "TIMEZONE": "Africa/Tunis",
            "NOW": lambda: self.now,
        }
        self.client = signed_in(self.config)

    def dashboard(self, date=None):
        query = {} if date is None else {"date": date}
        response = self.client.get("/api/dashboard", query_string=query)
        self.assertEqual(response.status_code, 200)
        return response.json

    def create_item(self, **changes):
        body = {"title": "Morning routine", "kind": "habit", "frequency": "daily", **changes}
        response = self.client.post("/api/items", json=body)
        self.assertEqual(response.status_code, 201, response.json)
        return response.json

    def complete(self, item, day, completed, step=None):
        return self.client.put(
            f"/api/days/{day}/items/{item['id']}",
            json={"completed": completed, "step": step, "revision": item["revision"]},
        )

    def test_daily_units_and_snapshots_survive_edits_and_restart(self):
        day = "2026-12-28"
        study = self.create_item(steps=["A", "B", "C"])
        water = self.create_item(title="Water", frequency="once", scheduled_date=day)
        self.assertEqual(self.dashboard()["progress"], {day: {"done": 0, "total": 4}})
        for step in range(3):
            self.complete(study, day, True, step)
            self.assertEqual(self.dashboard()["progress"][day], {"done": step + 1, "total": 4})
        self.complete(water, day, True)
        self.assertEqual(self.dashboard()["progress"][day]["done"], 4)
        self.complete(study, day, False, 0)
        self.assertEqual(self.dashboard()["progress"][day]["done"], 3)
        self.complete(study, day, False)
        self.assertEqual(self.dashboard()["progress"][day]["done"], 1)
        self.complete(study, day, True, 1)
        updated = self.client.put(f"/api/items/{study['id']}", json={
            **study, "frequency": "weekly", "weekdays": [2], "steps": ["New", "Steps"],
        }).json
        self.now = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)
        self.client.post(f"/api/items/{study['id']}/archive", json={"revision": updated["revision"]})
        self.client = signed_in(self.config)
        self.assertEqual(self.dashboard()["progress"], {
            day: {"done": 2, "total": 4}, "2026-12-30": {"done": 0, "total": 2},
        })

    def test_progress_window_includes_days_with_no_checks(self):
        self.create_item()
        self.now = datetime(2027, 12, 28, 10, tzinfo=timezone.utc)
        progress = self.dashboard()["progress"]
        self.assertEqual(len(progress), 365)
        self.assertNotIn("2026-12-28", progress)
        self.assertEqual(progress["2026-12-29"], {"done": 0, "total": 1})

    def test_weekdays_repeat_across_weeks_year_and_app_restart(self):
        item = self.create_item(frequency="weekly", weekdays=[4, 0])
        self.client = signed_in(self.config)
        for day in ("2026-12-28", "2027-01-01", "2027-01-04", "2027-01-08", "2027-04-09"):
            with self.subTest(day=day):
                self.assertEqual([item["id"]], [row["id"] for row in self.dashboard(day)["items"]])
        for day in ("2026-12-25", "2026-12-29", "2027-01-02", "2027-01-06", "2027-04-10"):
            with self.subTest(day=day):
                self.assertFalse(self.dashboard(day)["items"])

    def test_parent_and_subtask_changes_are_scoped_to_the_occurrence(self):
        day = "2026-12-28"
        item = self.create_item(steps=["Read", "Stretch", "Plan"])
        for step in range(3):
            self.assertEqual(self.complete(item, day, True, step).status_code, 204)
            state = self.dashboard()
            self.assertEqual(state["items"][0]["steps_checked"], list(range(step + 1)))
            self.assertEqual(state["activity"], {day: 1} if step == 2 else {})
        self.assertEqual(self.complete(item, day, True).status_code, 204)
        self.assertEqual(self.dashboard()["activity"], {day: 1})
        self.assertEqual(self.complete(item, day, False, 1).status_code, 204)
        state = self.dashboard()
        self.assertFalse(state["items"][0]["completed"])
        self.assertEqual(state["items"][0]["steps_checked"], [0, 2])
        self.assertEqual(state["activity"], {})
        self.assertEqual(self.complete(item, day, True).status_code, 204)
        self.assertEqual(self.dashboard()["items"][0]["steps_checked"], [0, 1, 2])
        self.assertEqual(self.complete(item, day, False).status_code, 204)
        self.assertEqual(self.dashboard()["items"][0]["steps_checked"], [])
        tomorrow = self.dashboard("2026-12-29")["items"][0]
        self.assertEqual(tomorrow["steps"], item["steps"])
        self.assertEqual(tomorrow["steps_checked"], [])
        self.assertFalse(tomorrow["completed"])
        self.assertEqual(self.complete(item, "2026-12-29", True).status_code, 400)

    def test_delete_habit_removes_all_versions_and_checkins_only_for_that_habit(self):
        day = "2026-12-28"
        habit = self.create_item()
        other = self.create_item(title="Walk")
        self.complete(habit, day, True)
        self.complete(other, day, True)
        self.now = datetime(2026, 12, 29, 9, tzinfo=timezone.utc)
        url = f"/api/items/{habit['id']}"
        updated = self.client.put(url, json={**habit, "title": "Updated"}).json
        self.complete(updated, "2026-12-29", True)
        stale = self.client.delete(url, json={"revision": habit["revision"]})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.dashboard()["progress"][day], {"done": 2, "total": 2})
        body = {"revision": updated["revision"]}
        self.assertEqual(self.client.delete(url, json=body).status_code, 204)
        self.assertEqual(self.client.delete(url, json=body).status_code, 404)
        self.client = signed_in(self.config)
        self.assertEqual(self.dashboard()["progress"][day], {"done": 1, "total": 1})
        self.assertEqual(self.dashboard()["activity"], {day: 1})
        self.assertEqual(self.client.get("/api/items").json["items"], [other])
        with storage.connect(self.config["DATABASE"]) as db:
            for table in ("items", "occurrences", "item_versions"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 1)

    def test_edit_and_archive_preserve_recorded_dates(self):
        day = "2026-12-28"
        original = self.create_item(frequency="weekly", weekdays=[0, 4], steps=["Old step"])
        self.assertEqual(self.complete(original, day, True).status_code, 204)
        response = self.client.put(
            f"/api/items/{original['id']}",
            json={**original, "title": "Updated", "weekdays": [2], "steps": ["New step"]},
        )
        self.assertEqual(response.status_code, 200)
        updated = response.json
        self.assertEqual(self.dashboard(day)["items"][0]["steps"], ["Old step"])
        self.assertEqual(self.dashboard(day)["activity"], {day: 1})
        self.assertEqual(self.dashboard("2026-12-30")["items"][0]["steps"], ["New step"])
        self.assertFalse(self.dashboard("2027-01-01")["items"])
        history = self.dashboard(day)["items"][0]
        self.assertEqual(self.complete(history, day, False).status_code, 204)
        self.assertEqual(self.dashboard(day)["activity"], {})
        self.assertEqual(self.complete(history, day, True).status_code, 204)
        self.now = datetime(2026, 12, 29, 10, tzinfo=timezone.utc)
        result = self.client.post(
            f"/api/items/{updated['id']}/archive", json={"revision": updated["revision"]}
        )
        self.assertEqual(result.status_code, 204)
        self.assertFalse(self.client.get("/api/items").json["items"])
        self.assertFalse(self.dashboard("2026-12-30")["items"])
        self.assertEqual(self.dashboard(day)["activity"], {day: 1})

    def test_unrecorded_past_schedule_is_preserved_and_stale_writes_are_rejected(self):
        original = self.create_item(steps=["Original step"])
        self.now = datetime(2026, 12, 29, 8, tzinfo=timezone.utc)
        response = self.client.put(
            f"/api/items/{original['id']}", json={**original, "steps": ["Updated step"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.complete(original, "2026-12-29", True, 0).status_code, 409)
        self.assertEqual(self.dashboard()["items"][0]["steps"], ["Updated step"])
        self.assertEqual(self.dashboard()["activity"], {})
        self.assertEqual(self.complete(original, "2026-12-28", True, 0).status_code, 400)
        self.assertEqual(self.dashboard("2026-12-28")["items"][0]["steps"], ["Original step"])

    def test_timezone_rollover_and_calendar_window(self):
        self.now = datetime(2026, 12, 28, 22, 59, tzinfo=timezone.utc)
        item = self.create_item()
        self.assertEqual(self.dashboard()["today"], "2026-12-28")
        self.assertEqual(self.complete(item, "2026-12-28", True).status_code, 204)
        self.now = datetime(2026, 12, 28, 23, 0, tzinfo=timezone.utc)
        state = self.dashboard()
        self.assertEqual(state["today"], "2026-12-29")
        self.assertFalse(state["items"][0]["completed"])
        self.assertEqual(state["activity"], {"2026-12-28": 1})
        self.assertEqual(self.complete(item, "2026-12-28", False).status_code, 400)
        self.assertEqual(self.dashboard()["activity"], {"2026-12-28": 1})
        self.now = datetime(2027, 12, 28, 8, tzinfo=timezone.utc)
        self.assertEqual(self.dashboard()["activity"], {})

    def test_one_time_habit_and_invalid_requests(self):
        day = "2026-12-28"
        item = self.create_item(frequency="once", scheduled_date=day)
        self.assertFalse(self.dashboard("2026-12-29")["items"])
        self.assertEqual(self.complete(item, day, True, 0).status_code, 400)
        self.assertEqual(self.complete(item, day, True).status_code, 204)
        self.assertEqual(self.dashboard()["activity"], {day: 1})
        self.assertEqual(self.client.get("/api/dashboard?date=20261228").status_code, 400)
        response = self.client.post("/api/items", json={**item, "frequency": "weekly", "weekdays": []})
        self.assertEqual(response.status_code, 400)
        response = self.client.post("/api/items", json=item, headers={"Origin": "https://example.com"})
        self.assertEqual(response.status_code, 403)
        response = self.client.post("/api/items", json={**item, "kind": "task"})
        self.assertEqual(response.status_code, 400)

    def test_legacy_tasks_are_excluded_from_habits_and_activity(self):
        day = "2026-12-28"
        habit = self.create_item()
        self.assertEqual(self.complete(habit, day, True).status_code, 204)
        with storage.connect(self.config["DATABASE"]) as db:
            task_id = db.execute("INSERT INTO items DEFAULT VALUES").lastrowid
            task = {**habit, "id": task_id, "kind": "task", "title": "Prior task"}
            storage.save_version(db, task_id, day, task)
            storage.set_completion(db, {**task, "steps_checked": [], "completed": False}, day, True, None)
        self.assertEqual(self.client.get("/api/items").json["items"], [habit])
        self.assertEqual([row["id"] for row in self.dashboard()["items"]], [habit["id"]])
        self.assertEqual(self.dashboard()["activity"], {day: 1})
        self.assertEqual(self.dashboard()["progress"][day], {"done": 1, "total": 1})
        self.assertEqual(self.complete(task, day, False).status_code, 404)


if __name__ == "__main__":
    unittest.main()
