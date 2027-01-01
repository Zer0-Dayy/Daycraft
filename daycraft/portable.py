"""Logical planner snapshots. SQL IDs and browser credentials never go on the wire."""

import hashlib
import io
import json
import re
from contextlib import contextmanager
from uuid import uuid4
from zoneinfo import ZoneInfo
from PIL import Image
from . import storage, schedule, projects, InvalidInput, parse_day, text_field, read_definition
from .accounts import account_file


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def need(condition):
    if not condition:
        raise InvalidInput("Invalid or incomplete Daycraft data.")


def account_table(uid):
    return "main.accounts" if uid == 1 else "auth.accounts"


@contextmanager
def planner(primary, uid):
    with storage.connect(account_file(primary, uid)) as db:
        if uid != 1:
            db.execute("ATTACH DATABASE ? AS auth", (str(primary),))
        db.execute("BEGIN IMMEDIATE")
        yield db


def snapshot(db, uid):
    records, media = {}, {}
    ids = {(kind, n): key for kind, n, key in db.execute("SELECT * FROM identities")}

    def identity(kind, n):
        if n is None:
            return None
        if (kind, n) not in ids:
            key = uuid4().hex
            db.execute("INSERT INTO identities VALUES(?,?,?)", (kind, n, key))
            ids[kind, n] = key
        return ids[kind, n]

    def picture(raw):
        if not raw:
            return None
        key = digest(raw)
        media[key] = raw
        return key

    profile = dict(
        db.execute(f"SELECT username,timezone FROM {account_table(uid)} WHERE id=?", (uid,)).fetchone()
    )
    avatar = db.execute("SELECT image FROM avatar").fetchone()
    profile["avatar"] = picture(avatar[0] if avatar else None)
    records["profile"] = profile
    records["preferences"] = dict(db.execute("SELECT name,value FROM preferences"))
    timetable = schedule.load_schedule(db)
    timetable.pop("revision")
    if timetable != {"start": 240, "end": 1320, "blocks": [], "palette": []}:
        records["schedule"] = timetable
    clock = db.execute("SELECT day FROM planner_clock").fetchone()
    if clock:
        records["clock"] = {"day": clock[0]}
    for kind in ("area", "project", "task"):
        for r in db.execute(f"SELECT * FROM {kind}s"):
            row = projects.decode(r) if kind == "task" else dict(r)
            key = identity(kind, row.pop("id"))
            if kind == "project":
                row["area_id"] = identity("area", row["area_id"])
                row["cover"] = picture(row["cover"])
            if kind == "task":
                row["project_id"] = identity("project", row["project_id"])
                row.pop("revision")
            records[kind + "/" + key] = row
    for r in db.execute("SELECT * FROM assignments"):
        row = dict(r)
        key = identity("task", row.pop("task_id"))
        row["baseline"] = json.loads(row["baseline"])
        records["day/" + key + "/" + row.pop("day")] = row
    for n, day, definition, archived in db.execute(
        "SELECT * FROM item_versions ORDER BY effective_date"
    ):
        data = json.loads(definition)
        data.pop("id", None)
        records.setdefault("habit/" + identity("habit", n), {})[day] = dict(data=data, archived=archived)
    for n, day, snap, checked, done in db.execute("SELECT * FROM occurrences"):
        data = json.loads(snap)
        data.pop("id", None)
        records["check/" + identity("habit", n) + "/" + day] = dict(
            data=data, checked=json.loads(checked), done=done
        )
    for source, report in db.execute("SELECT * FROM imports"):
        records["import/" + source] = json.loads(report)
    for kind, source, n in db.execute("SELECT * FROM imported_ids"):
        records["source/" + kind + "/" + source] = {"ref": identity(kind, n)}
    return records, media


def images(records):
    return {
        v.get("cover") if k.startswith("project/") else v.get("avatar")
        for k, v in records.items()
        if k == "profile" or k.startswith("project/")
    } - {None}


def validate_images(media):
    for key, raw in media.items():
        need(digest(raw) == key and len(raw) <= 12 * 1024**2)
        with Image.open(io.BytesIO(raw), formats=["WEBP", "JPEG", "PNG"]) as im:
            need(im.width * im.height <= 24000000)
            im.load()


def definition(data, n):
    need(data["kind"] in ("task", "habit") and isinstance(data["steps"], list))
    if data["kind"] == "habit":
        read_definition(data, "0001-01-01")
        need(isinstance(data["revision"], str))
    return dict(data, id=n)


def apply(db, uid, records, media):
    """Rebuild in FK order inside the caller's transaction, preserving local IDs."""
    profile = records["profile"]
    name = text_field(profile["username"], "Username", 60)
    ZoneInfo(profile["timezone"])
    db.execute(
        f"UPDATE {account_table(uid)} SET username=?, timezone=? WHERE id=?",
        (name, profile["timezone"], uid),
    )
    need(images(records) <= media.keys())
    ids = {(kind, key): n for kind, n, key in db.execute("SELECT * FROM identities")}
    maxima = {kind: 0 for kind in ("area", "project", "task", "habit")}
    for (kind, key), n in ids.items():
        maxima[kind] = max(maxima[kind], n)
    for table, seq in db.execute("SELECT * FROM sqlite_sequence"):
        if table in ("areas", "projects", "tasks"):
            maxima[table[:-1]] = max(maxima[table[:-1]], seq)

    def local(kind, key):
        need(isinstance(key, str) and re.fullmatch("[a-f0-9]{32}", key))
        if (kind, key) not in ids:
            maxima[kind] += 1
            ids[kind, key] = maxima[kind]
        return ids[kind, key]

    revisions = dict(db.execute("SELECT id,revision FROM tasks"))
    revision = schedule.load_schedule(db)["revision"]
    for table in (
        "occurrences",
        "item_versions",
        "items",
        "assignments",
        "tasks",
        "projects",
        "areas",
        "avatar",
        "preferences",
        "imports",
        "imported_ids",
        "planner_clock",
        "identities",
    ):
        db.execute("DELETE FROM " + table)
    if profile["avatar"]:
        db.execute("INSERT INTO avatar VALUES(1,?)", (media[profile["avatar"]],))
    for k, v in records["preferences"].items():
        need(
            (k == "theme" and v in ("light", "dark"))
            or (k == "zoom" and v in ("0", "100", "150", "200"))
        )
        db.execute("INSERT INTO preferences VALUES(?,?)", (k, v))
    schedule.save_schedule(
        db,
        schedule.read_schedule(records.get("schedule", {"start": 240, "end": 1320, "blocks": []})),
        revision + 1,
    )
    if "clock" in records:
        db.execute(
            "INSERT INTO planner_clock VALUES(?)", (parse_day(records["clock"]["day"]).isoformat(),)
        )
    groups = {
        kind: [] for kind in ("area", "project", "task", "habit", "day", "check", "import", "source")
    }
    for k, row in records.items():
        if k in ("profile", "preferences", "schedule", "clock"):
            continue
        kind, key = k.split("/", 1)
        groups[kind].append((key, row))
    for kind in ("area", "project", "task"):
        table = kind + "s"
        columns = [r[1] for r in db.execute("PRAGMA table_info(" + table + ")")]
        for key, data in groups[kind]:
            n = local(kind, key)
            row = dict(data, id=n)
            if kind in ("area", "task"):
                need(type(row["position"]) == int)
            if kind != "task":
                text_field(row["name"], "Name", 500 if kind == "project" else 250)
                need(isinstance(row["description"], str))
            if kind == "project":
                if row["area_id"] is not None:
                    row["area_id"] = local("area", row["area_id"])
                row["cover"] = media.get(row["cover"])
            if kind == "task":
                row["project_id"] = local("project", row["project_id"])
                row["revision"] = revisions.get(n, 0) + 1
                text_field(row["title"], "Title", 1000)
                need(row["status"] in projects.STATUSES and isinstance(row["note"], str))
                need(row["trashed"] in (0, 1) and all(isinstance(t, str) for t in row["tags"]))
                need(row["completed_at"] is None or isinstance(row["completed_at"], str))
                need(all(isinstance(entry, dict) for entry in row["history"]))
                need(len({s["id"] for s in row["steps"]}) == len(row["steps"]))
                for step in row["steps"]:
                    need(isinstance(step["title"], str) and isinstance(step["done"], bool))
                for col in ("steps", "tags", "history"):
                    need(isinstance(row[col], list))
                    row[col] = json.dumps(row[col])
            if row.get("due"):
                parse_day(row["due"][:10] if kind == "project" else row["due"])
            need(row.keys() == set(columns))
            db.execute(
                f"INSERT INTO {table} VALUES(" + ",".join("?" for _ in columns) + ")",
                [row[c] for c in columns],
            )
    for key, versions in groups["habit"]:
        n = local("habit", key)
        db.execute("INSERT INTO items VALUES(?)", (n,))
        need(versions)
        for day, v in versions.items():
            parse_day(day)
            storage.save_version(db, n, day, definition(v["data"], n), archived=v["archived"])
    for key, row in groups["check"]:
        ref, day = key.split("/")
        parse_day(day)
        n = local("habit", ref)
        data = definition(row["data"], n)
        need(isinstance(row["checked"], list) and row["done"] in (0, 1))
        need(all(type(i) == int and 0 <= i < len(data["steps"]) for i in row["checked"]))
        db.execute(
            "INSERT INTO occurrences VALUES(?,?,?,?,?)",
            (n, day, json.dumps(data), json.dumps(row["checked"]), row["done"]),
        )
    for key, row in groups["day"]:
        ref, day = key.split("/")
        parse_day(day)
        need(all(type(row[k]) == int for k in ("done", "total", "position", "carried")))
        need(
            0 <= row["done"] <= row["total"]
            and isinstance(row["baseline"], list)
            and all(isinstance(i, str) for i in row["baseline"])
        )
        db.execute(
            "INSERT INTO assignments VALUES(?,?,?,?,?,?,?)",
            (
                day,
                local("task", ref),
                json.dumps(row["baseline"]),
                row["position"],
                row["carried"],
                row["done"],
                row["total"],
            ),
        )
    for source, report in groups["import"]:
        db.execute("INSERT INTO imports VALUES(?,?)", (source, json.dumps(report)))
    for key, row in groups["source"]:
        kind, source = key.split("/", 1)
        need(kind in ("task", "area", "project"))
        db.execute("INSERT INTO imported_ids VALUES(?,?,?)", (kind, source, local(kind, row["ref"])))
    db.execute("DELETE FROM identities")
    db.executemany(
        "INSERT INTO identities VALUES(?,?,?)",
        ((k, n, key) for (k, key), n in ids.items() if k != "habit" or "habit/" + key in records),
    )
    # Reserve deleted IDs referenced by historical scores or import links.
    for kind, n in maxima.items():
        if kind == "habit":
            continue
        table = kind + "s"
        if not db.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (n, table)).rowcount:
            db.execute("INSERT INTO sqlite_sequence VALUES(?,?)", (table, n))
    need(snapshot(db, uid)[0] == records)
