import unittest
from pathlib import Path

from daycraft.container import data_mount


class DataMountTest(unittest.TestCase):
    ROOT = "18 1 0:13 / / rw - overlay overlay rw\n"
    BIND = "19 18 8:1 /storage/app /data rw - ext4 /dev/sda1 rw\n"

    def test_container_layer_does_not_count_as_a_data_mount(self):
        self.assertIsNone(data_mount(Path("/data"), self.ROOT))

    def test_explicit_mount_covers_database_subdirectories(self):
        self.assertEqual(data_mount(Path("/data/tracker"), self.ROOT + self.BIND), "ext4")
        self.assertIsNone(data_mount(Path("/database"), self.ROOT + self.BIND))

    def test_nested_mount_takes_precedence_and_paths_are_decoded(self):
        mounted = self.ROOT + self.BIND + "20 19 0:14 / /data/in\\040memory rw - tmpfs tmpfs rw\n"
        self.assertEqual(data_mount(Path("/data/in memory"), mounted), "tmpfs")
