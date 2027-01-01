"""Read a Tududi recovery set without restoring Docker or executing backup scripts."""

from collections import defaultdict
import gzip
import hashlib
import io
import json
from pathlib import PurePosixPath
import sqlite3
import tarfile
import zipfile
import zlib

from flask import g, request, abort

from . import InvalidInput, storage, parse_day, text_field
from .projects import image_bytes, STATES, STATUSES

MIB = 1024**2
MAX_PART = 64 * MIB
MAX_UNPACKED = 128 * MIB
PARTS = {"database.tar.gz", "uploads.tar.gz"}


def safe_name(value):
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise InvalidInput("Unsafe recovery path.")
    return str(path)


def inflate(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        content = stream.read(MAX_UNPACKED + 1)
    if len(content) > MAX_UNPACKED:
        raise InvalidInput("Expanded archive exceeds 128 MiB.")
    return content


def read_tar(data, database=False):
    result = {}
    with tarfile.open(fileobj=io.BytesIO(inflate(data)), mode="r:") as tar:
        for n, item in enumerate(tar):
            name = safe_name(item.name)
            if n >= 10000 or not (item.isfile() or item.isdir()) or item.size < 0:
                raise InvalidInput("Unexpected archive member.")
            if item.isdir():
                continue
            if database:
                if name.endswith(("production.sqlite3-wal", "production.sqlite3-journal")) and item.size:
                    raise InvalidInput(
                        "Use a standalone, consistent SQLite snapshot without a pending journal."
                    )
                if PurePosixPath(name).name != "production.sqlite3":
                    continue
                name = "production.sqlite3"
            elif not name.startswith(("projects/", "avatars/")):
                continue
            if name in result or item.size > (MAX_PART if database else 12 * MIB):
                raise InvalidInput("Duplicate or oversized archive member.")
            result[name] = tar.extractfile(item).read()
    return result


def parts(files):
    found = {}

    def add(name, data):
        if name in found or len(data) > MAX_PART:
            raise InvalidInput("Use one database and one uploads archive, up to 64 MiB each.")
        found[name] = data

    zipped = len(files) == 1 and zipfile.is_zipfile(files[0].stream)
    files[0].stream.seek(0)
    if zipped:
        with zipfile.ZipFile(files[0].stream) as z:
            if len(z.infolist()) > 10000:
                raise InvalidInput("Too many ZIP entries.")
            for item in z.infolist():
                name = PurePosixPath(safe_name(item.filename)).name
                if name in PARTS:
                    if item.flag_bits & 1 or item.file_size > MAX_PART:
                        raise InvalidInput("Encrypted or oversized recovery member.")
                    add(name, z.read(item))
                elif (
                    name.endswith((".json.gz", ".json"))
                    and name != "container-inspect.json"
                    and name.startswith(("backup-", "tududi-"))
                ):
                    if item.file_size <= MAX_PART:
                        add("export", z.read(item))
    else:
        for file in files:
            name = PurePosixPath(file.filename).name
            if name.endswith((".json.gz", ".json")):
                name = "export"
            if name not in PARTS and name != "export":
                raise InvalidInput(
                    "Choose a recovery ZIP, database.tar.gz with uploads.tar.gz, or a Tududi export."
                )
            add(name, file.read(MAX_PART + 1))
    if "database.tar.gz" not in found and "export" not in found:
        raise InvalidInput("No Tududi database.tar.gz or supported export found.")
    return found


def sqlite_rows(data):
    if not data.startswith(b"SQLite format 3\x00"):
        raise InvalidInput("Invalid SQLite snapshot.")
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(data)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4 * MIB)
        budget = iter(range(5000))
        db.set_progress_handler(lambda: next(budget, None) is None, 10000)
        if db.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok":
            raise InvalidInput("The SQLite snapshot failed its integrity check.")
        tables = {
            r[0]
            for r in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND sql NOT LIKE 'CREATE VIRTUAL%'"
            )
        }
        if not {"tasks", "areas", "projects", "users"} <= tables:
            raise InvalidInput("Unsupported Tududi database structure.")

        def rows(sql):
            result = [dict(row) for row in db.execute(sql + " LIMIT 50001")]
            if len(result) > 50000:
                raise InvalidInput("Too many records in the source table.")
            return result

        users = rows("SELECT id,avatar_image FROM users")
        if len(users) != 1:
            raise InvalidInput("Use an individual Tududi export for multi-account backups.")
        result = {
            "avatar": users[0]["avatar_image"],
            "areas": rows("SELECT id,uid,user_id,name,description FROM areas"),
            "projects": rows(
                "SELECT id,uid,user_id,name,area_id,description,state,priority,due_date_at,image_url FROM projects"
            ),
            "tasks": rows(
                'SELECT id,uid,user_id,name,project_id,parent_task_id,description,note,status,priority,due_date,completed_at,recurrence_type,"order",today FROM tasks ORDER BY "order",id'
            ),
            "recurring_completions": rows(
                "SELECT task_id,completed_at,original_due_date,skipped FROM recurring_completions"
            )
            if "recurring_completions" in tables
            else [],
            "inbox_items": rows("SELECT id FROM inbox_items") if "inbox_items" in tables else [],
        }
        if any(
            row["user_id"] != users[0]["id"]
            for key in ("areas", "projects", "tasks")
            for row in result[key]
        ):
            raise InvalidInput("The source contains records for another account.")
        if {"tasks_tags", "tags"} <= tables:
            tags = defaultdict(list)
            for row in rows("SELECT task_id,name FROM tasks_tags JOIN tags ON tags.id=tag_id"):
                tags[row["task_id"]].append(row["name"])
            for t in result["tasks"]:
                t["tags"] = tags[t["id"]]
        return result
    finally:
        db.close()


def read_source(bundle):
    files = read_tar(bundle["uploads.tar.gz"]) if "uploads.tar.gz" in bundle else {}
    if "database.tar.gz" in bundle:
        db = read_tar(bundle["database.tar.gz"], True).get("production.sqlite3")
        if not db:
            raise InvalidInput("Missing production.sqlite3. Older snapshots are ignored.")
        data = sqlite_rows(db)
    else:
        raw = bundle["export"]
        export = json.loads(inflate(raw) if raw.startswith(b"\x1f\x8b") else raw)
        if export.get("instance"):
            raise InvalidInput("Use a single-account export rather than a whole-instance backup.")
        data = export["data"]
        if not all(isinstance(data[k], list) for k in ("tasks", "areas", "projects")):
            raise InvalidInput("Unsupported Tududi export.")
    return data, files


def normalize(data):
    # Handle both numeric references (0.87) and UID-based exports.
    for key in ("areas", "projects", "tasks"):
        if len(data[key]) > 50000:
            raise InvalidInput("Too many records.")
        seen = set()
        for row in data[key]:
            row["id"] = str(row.get("id") or row["uid"])
            row["uid"] = str(row.get("uid") or row["id"])
            if row["uid"].startswith("lost:") or row["id"] in seen or row["uid"] in seen:
                raise InvalidInput("Duplicate source ID.")
            seen.update((row["id"], row["uid"]))
    for key in ("projects", "tasks"):
        for row in data[key]:
            for field in ["area"] if key == "projects" else ["parent_task", "project"]:
                if row.get(field + "_uid"):
                    row[field + "_id"] = row[field + "_uid"]
                if row.get(field + "_id") is not None:
                    row[field + "_id"] = str(row[field + "_id"])
    return data


def task_values(row):
    status = row.get("status", 0)
    if isinstance(status, int):
        status = {
            0: "not_started",
            1: "in_progress",
            2: "done",
            3: "archived",
            4: "waiting",
            5: "cancelled",
            6: "planned",
        }.get(status)
    if status not in STATUSES:
        raise InvalidInput("Unknown Tududi task status.")
    due = row.get("due_date")
    priority = row.get("priority")
    if isinstance(priority, str):
        priority = {"low": 0, "medium": 1, "high": 2}.get(priority)
    tags = [t["name"] if isinstance(t, dict) else t for t in row.get("tags") or []]
    return {
        "title": text_field(row["name"], "Task", 1000),
        "status": status,
        "done": status == "done",
        "completed_at": row.get("completed_at"),
        "due": parse_day(due[:10]).isoformat() if due else None,
        "priority": priority,
        "note": "\n".join(v for v in (row.get("description"), row.get("note")) if v),
        "tags": [text_field(tag, "Tag", 100) for tag in tags],
    }


def migrate(db, source, files, avatar):
    data = normalize(source)
    report = {
        "areas": 0,
        "projects": 0,
        "covers": 0,
        "tasks": 0,
        "subtasks": 0,
        "completed": 0,
        "orphan_steps": 0,
        "recovery_groups": 0,
        "converted_recurring": 0,
        "linked_history": 0,
        "unmatched_history": 0,
        "missing_dates": 0,
        "inconsistent_groups": 0,
        "missing_covers": 0,
        "skipped_existing": 0,
        "inbox_skipped": len(data.get("inbox_items", [])),
        "avatar_available": False,
    }

    def existing(kind, key):
        r = db.execute(
            "SELECT local_id FROM imported_ids WHERE kind=? AND source=?", (kind, key)
        ).fetchone()
        if r:
            report["skipped_existing"] += 1
            return r[0]

    def remember(kind, key, ident):
        db.execute("INSERT INTO imported_ids VALUES(?,?,?)", (kind, key, ident))

    def picture(url):
        if not url:
            return None
        name = url.removeprefix("/api/").removeprefix("/").removeprefix("uploads/")
        if name in files:
            try:
                return image_bytes(files[name])
            except InvalidInput:
                return None

    areas = {}
    for row in data["areas"]:
        ident = existing("area", row["uid"])
        if not ident:
            ident = db.execute(
                "INSERT INTO areas(name,description) VALUES(?,?)",
                (text_field(row["name"], "Area", 250), row.get("description") or ""),
            ).lastrowid
            remember("area", row["uid"], ident)
            report["areas"] += 1
        areas[row["id"]] = areas[row["uid"]] = ident

    projects = {}
    for row in data["projects"]:
        ident = existing("project", row["uid"])
        if not ident:
            cover = picture(row.get("image_url"))
            state = row.get("state") or row.get("status")
            state = "completed" if state == "done" else state
            area = areas.get(row.get("area_id"))
            if area and not db.execute("SELECT 1 FROM areas WHERE id=?", (area,)).fetchone():
                area = None
            ident = db.execute(
                """INSERT INTO projects(name,area_id,description,state,cover,priority,due)
                VALUES(?,?,?,?,?,?,?)""",
                (
                    text_field(row["name"], "Project", 500),
                    area,
                    row.get("description") or "",
                    state if state in STATES else "in_progress",
                    cover,
                    row.get("priority"),
                    row.get("due_date_at"),
                ),
            ).lastrowid
            remember("project", row["uid"], ident)
            report["projects"] += 1
            report["covers"] += bool(cover)
            report["missing_covers"] += bool(row.get("image_url") and not cover)
        projects[row["id"]] = projects[row["uid"]] = ident

    roots = {}
    children = defaultdict(list)
    history = defaultdict(list)
    for row in data["tasks"]:
        if row.get("parent_task_id") is None:
            roots[row["id"]] = roots[row["uid"]] = row
    for row in data["tasks"]:
        parent = row.get("parent_task_id")
        if parent is not None:
            children[roots[parent]["uid"] if parent in roots else "lost:" + parent].append(row)
    for event in data.get("recurring_completions", []):
        ref = str(event.get("task_uid") or event["task_id"])
        if ref in roots:
            history[roots[ref]["uid"]].append(
                {k: event.get(k) for k in ("completed_at", "original_due_date", "skipped")}
            )
            report["linked_history"] += 1
        else:
            report["unmatched_history"] += 1

    recovered = None

    def fallback():
        nonlocal recovered
        if recovered is None:
            row = db.execute(
                "SELECT id FROM projects WHERE name='Imported Tasks' ORDER BY id LIMIT 1"
            ).fetchone()
            recovered = (
                row[0]
                if row
                else db.execute("INSERT INTO projects(name) VALUES('Imported Tasks')").lastrowid
            )
        return recovered

    parents = [row for row in data["tasks"] if row.get("parent_task_id") is None]
    for key in children:
        if key.startswith("lost:"):
            parents.append(
                {"uid": key, "name": "Recovered subtasks · parent " + key[5:], "placeholder": True}
            )
    for position, row in enumerate(parents):
        key = row["uid"]
        group = key.startswith("lost:")
        if existing("task", key):
            report["skipped_existing"] += len(children[key])
            continue
        project = projects.get(row.get("project_id"))
        if not project or not db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
            project = fallback()
        steps = []
        for child in children[key]:
            step = task_values(child)
            step["id"] = child["uid"]
            steps.append(step)
            report["completed"] += step["done"]
            report["missing_dates"] += step["done"] and not step["completed_at"]
        task = task_values(row)
        if group:
            report["orphan_steps"] += len(steps)
            report["recovery_groups"] += 1
            if all(s["done"] for s in steps):
                task["status"] = "done"
        else:
            report["tasks"] += 1
            report["completed"] += task["done"]
            report["missing_dates"] += task["done"] and not task["completed_at"]
            report["inconsistent_groups"] += bool(
                steps and task["done"] != all(s["done"] for s in steps)
            )
        report["subtasks"] += len(steps)
        report["converted_recurring"] += row.get("recurrence_type") not in (None, "none", "")
        ident = db.execute(
            """INSERT INTO tasks(project_id,title,status,priority,due,completed_at,note,tags,steps,history,position)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                project,
                task["title"],
                task["status"],
                task["priority"],
                task["due"],
                task["completed_at"],
                task["note"],
                json.dumps(task["tags"]),
                json.dumps(steps),
                json.dumps(history[key]),
                position,
            ),
        ).lastrowid
        remember("task", key, ident)
    photo = picture(data.get("avatar"))
    report["avatar_available"] = bool(photo)
    if avatar and photo:
        db.execute("INSERT OR REPLACE INTO avatar VALUES(1,?)", (photo,))
    return report


def register(app):
    @app.post("/api/import/<action>")
    def recover(action):
        if action not in ("preview", "confirm"):
            abort(404)
        request.max_content_length = 256 * MIB
        files = request.files.getlist("files")
        if not 1 <= len(files) <= 2:
            raise InvalidInput("Upload one ZIP or the two data archives.")
        try:
            bundle = parts(files)
            stamp = hashlib.sha256()
            for name, raw in sorted(bundle.items()):
                stamp.update(name.encode() + hashlib.sha256(raw).digest())
            key = stamp.hexdigest()
            if action == "confirm" and request.form.get("key") != key:
                abort(409, "The files changed. Preview them again.")
            source, images = read_source(bundle)
            with storage.connect(g.database) as db:
                db.execute("BEGIN IMMEDIATE")
                prior = db.execute("SELECT report FROM imports WHERE source=?", (key,)).fetchone()
                if prior:
                    return {"duplicate": True, "report": json.loads(prior[0]), "key": key}
                report = migrate(db, source, images, request.form.get("avatar") == "yes")
                if action == "preview":
                    db.rollback()
                else:
                    db.execute("INSERT INTO imports VALUES(?,?)", (key, json.dumps(report)))
                return {"key": key, "report": report, "duplicate": False}
        except InvalidInput:
            raise
        except (
            sqlite3.DatabaseError,
            tarfile.TarError,
            zipfile.BadZipFile,
            zlib.error,
            EOFError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            RuntimeError,
        ):
            raise InvalidInput(
                "Unable to read this Tududi backup. Verify the archive and database format. No data was imported."
            )
