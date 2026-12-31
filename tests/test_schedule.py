import tempfile
import unittest
from pathlib import Path

from daycraft import create_app


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = {"TESTING": True, "DATABASE": Path(directory.name) / "tracker.sqlite3"}
        self.client = create_app(self.config).test_client()

    def block(self, **changes):
        return {"title": "Training", "day": 0, "start": 300, "duration": 90, "color": "lime", **changes}

    def save(self, **changes):
        return self.client.put("/api/schedule", json={"start": 240, "end": 1320, "revision": 0, "blocks": [], **changes})

    def test_defaults_and_persistence_across_app_instances(self):
        self.assertEqual(self.client.get("/api/schedule").json,
                         {"start": 240, "end": 1320, "revision": 0, "blocks": [], "palette": []})
        monday = self.block()
        friday = self.block(day=4, color="sky")
        response = self.save(start=270, end=1350, blocks=[friday, monday])
        self.assertEqual(response.status_code, 200)
        self.client = create_app(self.config).test_client()
        self.assertEqual(self.client.get("/api/schedule").json,
                         {"start": 270, "end": 1350, "revision": 1, "blocks": [monday, friday], "palette": []})
        self.assertEqual(self.client.get("/api/dashboard").json["activity"], {})
        self.assertEqual(self.client.get("/api/items").json["items"], [])

    def test_palette_and_custom_blocks_save_atomically(self):
        block = self.block(color="#12aBcD")
        saved = self.save(palette=["#12abcd", "#12ABCD"], blocks=[block]).json
        self.assertEqual(saved["palette"], ["#12abcd"])
        self.assertEqual(saved["blocks"][0]["color"], "#12abcd")
        self.assertEqual(self.save(palette=[]).status_code, 409)
        self.client = create_app(self.config).test_client()
        self.assertEqual(self.client.get("/api/schedule").json, saved)
        self.assertEqual(self.save(revision=1, blocks=[block]).json["palette"], saved["palette"])
        self.assertEqual(self.save(revision=2, blocks=[block], palette=[]).json["blocks"], saved["blocks"])
        for invalid in ("#abc", "#eeffgg", "#ffffff00", "blue", 42, None):
            self.assertEqual(self.save(revision=3, palette=[invalid]).status_code, 400)
        self.assertEqual(self.save(revision=3, blocks=[self.block(color="orchid")]).status_code, 200)

    def test_overlaps_and_window_validation(self):
        first = self.block()
        second = self.block(title="Study", start=390)
        self.assertEqual(self.save(blocks=[first, second]).status_code, 200)
        for changes in (
            {"blocks": [first, {**second, "start": 389}]},
            {"start": 301, "blocks": [first]},
            {"end": 389, "blocks": [first]},
            {"blocks": [{**first, "duration": 0}]},
            {"blocks": [{**first, "color": "bad"}]},
            {"blocks": [{**first, "day": 7}]},
            {"start": 1320, "end": 1320},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.save(revision=1, **changes).status_code, 400)
        self.assertEqual(self.client.get("/api/schedule").json["blocks"], [first, second])

    def test_stale_save_cannot_overwrite_another_editor(self):
        self.assertEqual(self.save(blocks=[self.block()]).status_code, 200)
        self.assertEqual(self.save(blocks=[self.block(title="Stale edit")]).status_code, 409)
        self.assertEqual(self.client.get("/api/schedule").json["blocks"], [self.block()])
