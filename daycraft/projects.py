"""Project tasks are persistent. Assignments store immutable scores for closed days."""

import io
import json
from datetime import date, timedelta
from uuid import uuid4
from contextlib import contextmanager

from flask import abort, current_app, g, request, Response
from PIL import Image, ImageOps

from . import InvalidInput, storage, parse_day, text_field

STATES = ("idea", "planned", "in_progress", "completed")
STATUSES = ("not_started", "in_progress", "done", "waiting", "cancelled", "archived", "planned")
INACTIVE = ("cancelled", "archived")


def image_bytes(raw):
    if len(raw) > 12 * 1024**2:
        raise InvalidInput("Images must be 12 MiB or smaller.")
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
            if im.width * im.height > 24000000:
                raise InvalidInput("Choose a picture under 24 megapixels.")
            im.thumbnail((1800, 1800))
            out = io.BytesIO()
            ImageOps.exif_transpose(im).convert("RGBA").save(out, "WEBP", quality=88)
            return out.getvalue()
    except (OSError, Image.DecompressionBombError, SyntaxError):
        raise InvalidInput("Choose a readable JPEG, PNG or WebP image.")


def form_with_image():
    """Accept a JSON request or validate an optional photo before saving any fields."""
    if request.mimetype != "multipart/form-data":
        return payload(), None
    request.max_content_length = 13 * 1024**2
    try:
        data = json.loads(request.form["data"])
    except (ValueError, KeyError, RecursionError):
        abort(400, "Invalid form data.")
    if not isinstance(data, dict):
        abort(400)
    file = request.files.get("image")
    return data, image_bytes(file.read()) if file else None


def payload():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    return data


def require(db, table, ident):
    if type(ident) is not int:
        raise InvalidInput("Select a valid item.")
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (ident,)).fetchone()
    if not row:
        abort(404, "This item no longer exists.")
    return dict(row)


def decode(row):
    task = dict(row)
    for key in ("steps", "tags", "history"):
        task[key] = json.loads(task[key])
    return task


def score(task, baseline):
    if not task["steps"]:
        return int(task["status"] == "done"), 1
    units = [s for s in task["steps"] if s["id"] not in baseline]
    return sum(s["done"] for s in units), len(units)


def assign(db, day, task, position, carried=False):
    if task["trashed"] or task["status"] in (*INACTIVE, "done"):
        return
    baseline = [s["id"] for s in task["steps"] if s["done"]]
    done, total = score(task, baseline)
    db.execute(
        "INSERT OR IGNORE INTO assignments VALUES(?,?,?,?,?,?,?)",
        (day, task["id"], json.dumps(baseline), position, carried, done, total),
    )


def rollover(db, day):
    # Anchor even empty plans so removing the last assignment cannot revive yesterday's work.
    last = db.execute("SELECT day FROM planner_clock").fetchone()
    if not last:
        db.execute("INSERT INTO planner_clock VALUES(?)", (day,))
        return
    if last[0] >= day:
        return
    open_tasks = [
        decode(row)
        for row in db.execute(
            """SELECT t.*,a.position AS plan_position
        FROM assignments a JOIN tasks t ON t.id=a.task_id
        WHERE day=? AND t.status NOT IN ('done','cancelled','archived') ORDER BY a.position""",
            (last[0],),
        )
    ]
    if open_tasks:
        cursor = date.fromisoformat(last[0])
        end = date.fromisoformat(day)
        while cursor < end:
            cursor += timedelta(days=1)
            for task in open_tasks:
                assign(db, cursor.isoformat(), task, task["plan_position"], True)
    db.execute("UPDATE planner_clock SET day=?", (day,))


@contextmanager
def planner():
    with storage.connect(g.database) as db:
        db.execute("BEGIN IMMEDIATE")
        rollover(db, g.day)
        if request.method != "GET" and db.execute("SELECT day FROM planner_clock").fetchone()[0] > g.day:
            abort(409, "This day is already finalized. Check your timezone.")
        yield db


def snapshot(db, first, day, habits):
    rollover(db, day)
    progress = {
        r["day"]: {"done": r["done"], "total": r["total"]}
        for r in db.execute(
            """SELECT day,sum(done) done,sum(total) total FROM assignments
        WHERE day BETWEEN ? AND ? GROUP BY day HAVING sum(total)>0""",
            (first, day),
        )
    }
    combined = {**habits}
    for key, val in progress.items():
        combined[key] = {k: v + habits.get(key, {}).get(k, 0) for k, v in val.items()}
    tasks = [
        decode(row)
        for row in db.execute(
            """SELECT t.*,p.name project,a.carried,1 assigned
        FROM assignments a JOIN tasks t ON t.id=a.task_id JOIN projects p ON p.id=t.project_id
        WHERE day=? ORDER BY a.position,t.id""",
            (day,),
        )
    ]
    return {"task_progress": progress, "habit_progress": habits, "progress": combined, "tasks": tasks}


def refresh_score(db, task):
    key = (g.day, task["id"])
    if task["trashed"] or task["status"] in INACTIVE:
        db.execute("DELETE FROM assignments WHERE day=? AND task_id=?", key)
        return
    row = db.execute("SELECT baseline FROM assignments WHERE day=? AND task_id=?", key).fetchone()
    if row:
        previously_done = set(json.loads(row[0]))
        # Reopening a step makes it outstanding again for today's plan.
        baseline = [s["id"] for s in task["steps"] if s["id"] in previously_done and s["done"]]
        done, total = score(task, baseline)
        db.execute(
            "UPDATE assignments SET done=?,total=?,baseline=? WHERE day=? AND task_id=?",
            (done, total, json.dumps(baseline), *key),
        )


def task_fields(db, body, old):
    project = body.get("project_id")
    require(db, "projects", project)
    title = text_field(body.get("title"), "Task", 1000)
    note = body.get("note", "")
    if not isinstance(note, str) or len(note) > 50000:
        raise InvalidInput("Notes can be up to 50,000 characters.")
    due = body.get("due") or None
    if due:
        parse_day(due)
    priority = body.get("priority")
    status = body.get("status", "not_started")
    if (
        (priority is not None and type(priority) != int)
        or priority not in (None, 0, 1, 2)
        or status not in STATUSES
    ):
        raise InvalidInput("Choose a valid priority and status.")
    tags = body.get("tags", [])
    steps = body.get("steps", [])
    if not isinstance(tags, list) or not isinstance(steps, list) or len(steps) > 500 or len(tags) > 100:
        raise InvalidInput("Use up to 500 steps and 100 tags.")
    tags = list(dict.fromkeys(text_field(tag, "Tag", 100) for tag in tags))
    stamp = current_app.config["NOW"]().isoformat()
    previous = {step["id"]: step for step in old.get("steps", [])}
    updated = []
    for entry in steps:
        if not isinstance(entry, dict) or not isinstance(entry.get("id", ""), str):
            abort(400)
        prior = previous.pop(entry.get("id"), {})
        if entry.get("id") and not prior:
            abort(409, "Reopen the task to refresh its subtasks.")
        done = entry.get("done", False)
        if type(done) != bool:
            abort(400)
        if status != old.get("status") and (status == "done" or old.get("status") == "done"):
            done = status == "done"
        updated.append(
            {
                **prior,
                "id": prior.get("id") or uuid4().hex,
                "title": text_field(entry.get("title"), "Subtask", 1000),
                "done": done,
                "completed_at": (prior.get("completed_at") if prior.get("done") else stamp)
                if done
                else None,
            }
        )
    if updated and status not in INACTIVE:
        if all(s["done"] for s in updated):
            status = "done"
        elif status == "done" and (old.get("status") != "done" or updated != old["steps"]):
            status = "in_progress"
        elif status == "not_started" and any(s["done"] for s in updated) and updated != old.get("steps"):
            status = "in_progress"
    completed = (
        (old.get("completed_at") if old.get("status") == "done" else stamp) if status == "done" else None
    )
    return (
        project,
        title,
        note,
        priority,
        due,
        status,
        completed,
        json.dumps(updated),
        json.dumps(tags),
    )


def register(app):
    @app.get("/api/workspace")
    def workspace():
        with planner() as db:
            return {
                "areas": [dict(r) for r in db.execute("SELECT * FROM areas ORDER BY position,id")],
                "projects": [
                    dict(r)
                    for r in db.execute("""WITH counts AS (
                       SELECT project_id,count(*) total,sum(status='done') done,
                              max(status='in_progress' OR EXISTS (
                                SELECT 1 FROM json_each(steps) WHERE json_extract(value,'$.done')=1
                              )) started
                       FROM tasks WHERE trashed=0 AND status NOT IN ('archived','cancelled')
                       GROUP BY project_id
                     )
                     SELECT id,area_id,name,description,cover IS NOT NULL AS picture,due,priority,
                       coalesce(total,0) total,coalesce(done,0) done,
                       CASE WHEN total IS NULL THEN 'idea'
                            WHEN total=done THEN 'completed'
                            WHEN started OR done>0 THEN 'in_progress'
                            ELSE 'planned' END state
                     FROM projects LEFT JOIN counts ON projects.id=counts.project_id
                     ORDER BY name COLLATE NOCASE,id""")
                ],
                "tasks": [
                    decode(r)
                    for r in db.execute(
                        """SELECT t.*,a.task_id IS NOT NULL assigned,a.carried
                     FROM tasks t LEFT JOIN assignments a ON t.id=a.task_id AND a.day=? ORDER BY t.position,t.id""",
                        (g.day,),
                    )
                ],
                "today": g.day,
            }

    @app.post("/api/areas")
    @app.route("/api/areas/<int:ident>", methods=["PUT", "DELETE"])
    def area(ident=None):
        with planner() as db:
            if ident is not None:
                require(db, "areas", ident)
            if request.method == "DELETE":
                db.execute("DELETE FROM areas WHERE id=?", (ident,))
                return "", 204
            name = text_field(payload().get("name"), "Area", 250)
            if ident is None:
                ident = db.execute("INSERT INTO areas(name) VALUES(?)", (name,)).lastrowid
            else:
                db.execute("UPDATE areas SET name=? WHERE id=?", (name, ident))
            return {"id": ident}

    @app.post("/api/projects")
    @app.route("/api/projects/<int:ident>", methods=["PUT", "DELETE"])
    def project(ident=None):
        if request.method != "DELETE":
            body, cover = form_with_image()
        with planner() as db:
            if ident is not None:
                require(db, "projects", ident)
            if request.method == "DELETE":
                db.execute(
                    "DELETE FROM assignments WHERE day=? AND task_id IN (SELECT id FROM tasks WHERE project_id=?)",
                    (g.day, ident),
                )
                db.execute("DELETE FROM projects WHERE id=?", (ident,))
                return "", 204
            area_id = body.get("area_id")
            if area_id is not None:
                require(db, "areas", area_id)
            name = text_field(body.get("name"), "Project", 500)
            description = body.get("description", "")
            if not isinstance(description, str) or len(description) > 50000:
                raise InvalidInput("Invalid project description.")
            fields = (area_id, name, description)
            if ident is None:
                ident = db.execute(
                    "INSERT INTO projects(area_id,name,description) VALUES(?,?,?)", fields
                ).lastrowid
            else:
                db.execute(
                    "UPDATE projects SET area_id=?,name=?,description=? WHERE id=?",
                    (*fields, ident),
                )
            if cover is not None or body.get("clear_cover") is True:
                db.execute("UPDATE projects SET cover=? WHERE id=?", (cover, ident))
            return {"id": ident}

    @app.route("/api/projects/<int:ident>/cover", methods=["GET", "PUT", "DELETE"])
    @app.route("/api/avatar", methods=["GET", "PUT", "DELETE"])
    def picture(ident=None):
        image = None
        if request.method == "PUT":
            request.max_content_length = 12 * 1024**2
            image = image_bytes(request.get_data())
        with storage.connect(g.database) as db:
            if ident is not None:
                current = require(db, "projects", ident)["cover"]
                if request.method in ("PUT", "DELETE"):
                    db.execute("UPDATE projects SET cover=? WHERE id=?", (image, ident))
            else:
                row = db.execute("SELECT image FROM avatar").fetchone()
                current = row[0] if row else None
                if image:
                    db.execute("INSERT OR REPLACE INTO avatar VALUES(1,?)", (image,))
                elif request.method == "DELETE":
                    db.execute("DELETE FROM avatar")
            if request.method in ("PUT", "DELETE"):
                return "", 204
            if not current:
                abort(404)
            return Response(current, mimetype="image/webp")

    @app.post("/api/tasks")
    @app.route("/api/tasks/<int:ident>", methods=["PUT", "DELETE"])
    def task(ident=None):
        # A single long checklist can exceed the small default request limit.
        request.max_content_length = 4 * 1024**2
        with planner() as db:
            old = decode(require(db, "tasks", ident)) if ident is not None else {}
            if request.method == "DELETE":
                if old["trashed"]:
                    abort(409, "This task is already in Trash.")
                db.execute("UPDATE tasks SET trashed=1,revision=revision+1 WHERE id=?", (ident,))
                refresh_score(db, {**old, "trashed": True})
                return "", 204
            body = payload()
            if old and (
                old["trashed"]
                or body.get("revision") != old["revision"]
                or body.get("day", g.day) != g.day
            ):
                abort(409, "The task or day has changed. Refresh and try again.")
            fields = task_fields(db, body, old)
            if not old:
                ident = db.execute(
                    """INSERT INTO tasks(project_id,title,note,priority,due,status,completed_at,steps,tags,position)
                    VALUES(?,?,?,?,?,?,?,?,?,(SELECT coalesce(max(position),0)+1 FROM tasks))""",
                    fields,
                ).lastrowid
            else:
                db.execute(
                    """UPDATE tasks SET project_id=?,title=?,note=?,priority=?,due=?,status=?,completed_at=?,
                    steps=?,tags=?,revision=revision+1 WHERE id=?""",
                    (*fields, ident),
                )
            updated = decode(require(db, "tasks", ident))
            refresh_score(db, updated)
            return updated

    @app.route("/api/trash/<int:ident>", methods=["POST", "DELETE"])
    def trash(ident):
        with planner() as db:
            if not require(db, "tasks", ident)["trashed"]:
                abort(409, "Only tasks in Trash can be restored or erased.")
            if request.method == "DELETE":
                db.execute("DELETE FROM tasks WHERE id=?", (ident,))
            else:
                db.execute("UPDATE tasks SET trashed=0,revision=revision+1 WHERE id=?", (ident,))
            return "", 204

    @app.put("/api/plan")
    def plan():
        data = payload()
        if data.get("day") != g.day:
            abort(409, "The day has changed. Refresh the planner.")
        ids = data.get("ids")
        if (
            not isinstance(ids, list)
            or not all(type(i) is int for i in ids)
            or len(set(ids)) != len(ids)
        ):
            abort(400)
        with planner() as db:
            current = [
                r[0]
                for r in db.execute(
                    "SELECT task_id FROM assignments WHERE day=? ORDER BY position", (g.day,)
                )
            ]
            if current != data.get("previous"):
                abort(409, "Your plan changed. Refresh it and try again.")
            for ident in set(current) - set(ids):
                db.execute("DELETE FROM assignments WHERE day=? AND task_id=?", (g.day, ident))
            for pos, ident in enumerate(ids):
                if ident in current:
                    db.execute(
                        "UPDATE assignments SET position=? WHERE day=? AND task_id=?",
                        (pos, g.day, ident),
                    )
                else:
                    task = decode(require(db, "tasks", ident))
                    if task["trashed"] or task["status"] in (*INACTIVE, "done"):
                        abort(409, "Select open tasks only.")
                    assign(db, g.day, task, pos)
        return "", 204

    @app.post("/api/projects/<int:ident>/tasks/batch")
    def batch(ident):
        request.max_content_length = 4 * 1024**2
        titles = payload().get("titles")
        if not isinstance(titles, list) or not 1 <= len(titles) <= 500:
            raise InvalidInput("Enter between 1 and 500 tasks.")
        titles = [text_field(t, "Task", 1000) for t in titles]
        with planner() as db:
            require(db, "projects", ident)
            start = db.execute(
                "SELECT coalesce(max(position),0)+1 FROM tasks WHERE project_id=?", (ident,)
            ).fetchone()[0]
            ids = [
                db.execute(
                    "INSERT INTO tasks(project_id,title,position) VALUES(?,?,?)", (ident, title, i)
                ).lastrowid
                for i, title in enumerate(titles, start)
            ]
        return {"ids": ids}, 201

    @app.put("/api/areas/order")
    @app.put("/api/projects/<int:ident>/order")
    def order(ident=None):
        data = payload()
        ids = data.get("ids")
        with planner() as db:
            if ident is None:
                table = "areas"
                rows = db.execute("SELECT id FROM areas ORDER BY position,id")
            else:
                table = "tasks"
                require(db, "projects", ident)
                rows = db.execute(
                    "SELECT id FROM tasks WHERE project_id=? AND trashed=0 ORDER BY position,id",
                    (ident,),
                )
            existing = [r[0] for r in rows]
            if (
                not isinstance(ids, list)
                or not all(type(i) is int for i in ids)
                or len(ids) != len(existing)
                or set(ids) != set(existing)
                or data.get("previous") != existing
            ):
                abort(409, "The order changed. Refresh and try again.")
            db.executemany(f"UPDATE {table} SET position=? WHERE id=?", enumerate(ids))
        return "", 204
