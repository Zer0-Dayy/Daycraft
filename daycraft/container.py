import os
import pwd
import re
import sys
from pathlib import Path


def data_mount(directory, mountinfo):
    """Find the mount covering the database directory, excluding the container root."""
    matches = {}
    for record in mountinfo.splitlines():
        mount, filesystem = record.split(" - ", 1)
        path = Path(re.sub(r"\\([0-7]{3})", lambda item: chr(int(item[1], 8)), mount.split()[4]))
        if path != Path("/") and directory.is_relative_to(path):
            matches[path] = filesystem.split()[0]
    if not matches:
        return None
    return matches[max(matches, key=lambda path: len(path.parts))]


def prepare_database(database):
    directory = database.parent.resolve()
    filesystem = data_mount(directory, Path("/proc/self/mountinfo").read_text())
    if filesystem in (None, "tmpfs", "ramfs"):
        raise SystemExit(
            f"Daycraft requires persistent storage for {directory}. "
            "Mount a host folder or Docker volume at /data before starting Daycraft."
        )

    if os.geteuid() == 0:
        user = pwd.getpwnam("daycraft")
        directory.mkdir(parents=True, exist_ok=True)
        # CasaOS creates bind directories as root. The web process uses a dedicated user.
        os.chown(directory, user.pw_uid, user.pw_gid)
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                os.chown(directory / (database.name + suffix), user.pw_uid, user.pw_gid, follow_symlinks=False)
            except FileNotFoundError:
                pass
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)


if __name__ == "__main__":
    try:
        prepare_database(Path(os.environ["DAYCRAFT_DB"]))
    except OSError as error:
        raise SystemExit(f"Daycraft could not prepare its data directory: {error}") from error
    os.execvp(sys.argv[1], sys.argv[1:])
