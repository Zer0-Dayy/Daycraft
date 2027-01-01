import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import abort, Flask, g, render_template, request
from werkzeug.exceptions import HTTPException

from . import schedule, storage


class InvalidInput(ValueError):
    pass


def parse_day(value):
    try:
        day = date.fromisoformat(value)
        if day.isoformat() == value:
            return day
    except (TypeError, ValueError):
        pass
    raise InvalidInput("Choose a valid date.")


def text_field(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise InvalidInput(f"{label} must be between 1 and {limit} characters.")
    return value.strip()


def read_definition(body, today, previous=None):
    title = text_field(body.get("title"), "Name", 100)
    if body.get("kind", "habit") != "habit":
        raise InvalidInput("Create scheduled blocks in Schedule Builder.")
    frequency = body.get("frequency")
    if frequency not in ("once", "daily", "weekly"):
        raise InvalidInput("Choose a repeat schedule.")
    steps = body.get("steps", [])
    if not isinstance(steps, list) or len(steps) > 30:
        raise InvalidInput("A habit can have up to 30 subtasks.")
    steps = [text_field(step, "Subtask name", 120) for step in steps]

    weekdays = []
    scheduled_date = None
    if frequency == "weekly":
        weekdays = body.get("weekdays")
        if (
            not isinstance(weekdays, list)
            or not weekdays
            or any(type(day) is not int or not 0 <= day <= 6 for day in weekdays)
        ):
            raise InvalidInput("Select at least one weekday.")
        weekdays = sorted(set(weekdays))
    elif frequency == "once":
        scheduled_date = parse_day(body.get("scheduled_date")).isoformat()
        if scheduled_date < today and scheduled_date != (previous or {}).get("scheduled_date"):
            raise InvalidInput("Schedule a one-time habit for today or a later date.")

    return {
        "title": title,
        "kind": "habit",
        "frequency": frequency,
        "scheduled_date": scheduled_date,
        "weekdays": weekdays,
        "steps": steps,
        "revision": uuid4().hex,
    }


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("DAYCRAFT_DB", "data/daycraft.sqlite3"),
        TIMEZONE=os.environ.get("DAYCRAFT_TZ", "Africa/Tunis"),
        NOW=lambda: datetime.now(ZoneInfo("UTC")),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config is not None:
        app.config.update(config)
    ZoneInfo(app.config["TIMEZONE"])
    database = app.config["DATABASE"]
    Path(database).parent.mkdir(parents=True, exist_ok=True)
    from . import backups

    backups.guard(app, Path(database))
    storage.initialize(database)

    from . import accounts, projects, recovery

    from . import sync

    accounts.register(app)
    sync.register(app, Path(database))
    projects.register(app)
    recovery.register(app)
    backups.register(app, Path(database))

    def today():
        return app.config["NOW"]().astimezone(g.zone).date()

    def json_body():
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            raise InvalidInput("Open Daycraft directly to make changes.")
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise InvalidInput("Send a JSON object.")
        return body

    @app.get("/")
    def index():
        with storage.connect(g.database) as db:
            prefs = dict(db.execute("SELECT name,value FROM preferences"))
            avatar = bool(db.execute("SELECT 1 FROM avatar").fetchone())
        return render_template("index.html", colors=schedule.COLORS, avatar=avatar, prefs=prefs)

    @app.put("/api/preferences")
    def preferences():
        values = json_body()
        with storage.connect(g.database) as db:
            for k, v in values.items():
                if v not in {"zoom": ("0", "100", "150", "200"), "theme": ("light", "dark")}.get(k, ()):
                    abort(400)
                db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?)", (k, v))
        return "", 204

    @app.get("/health")
    def health():
        with storage.connect(database) as db:
            db.execute("SELECT 1 FROM items LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.get("/api/dashboard")
    def dashboard():
        current_day = today()
        requested_day = request.args.get("date")
        selected_day = current_day if requested_day is None else parse_day(requested_day)
        first_day = current_day - timedelta(days=364)
        with storage.connect(g.database) as db:
            db.execute("BEGIN IMMEDIATE")
            return {
                "today": current_day.isoformat(),
                "date": selected_day.isoformat(),
                "timezone": g.zone.key,
                "items": storage.day_items(db, selected_day.isoformat()),
                **projects.snapshot(
                    db,
                    first_day.isoformat(),
                    current_day.isoformat(),
                    storage.daily_progress(db, first_day, current_day),
                ),
                "activity": storage.activity_counts(db, first_day.isoformat(), current_day.isoformat()),
            }

    @app.get("/api/schedule")
    def get_schedule():
        with storage.connect(g.database) as db:
            db.execute("BEGIN")
            return schedule.load_schedule(db)

    @app.put("/api/schedule")
    def update_schedule():
        request.max_content_length = 6 * 1024 * 1024
        body = json_body()
        revision = body.get("revision")
        if type(revision) is not int or revision < 0:
            raise InvalidInput("Open Schedule Builder again before saving.")
        updated = schedule.read_schedule(body)
        with storage.connect(g.database) as db:
            db.execute("BEGIN IMMEDIATE")
            current = schedule.load_schedule(db)
            if current["revision"] != revision:
                return {
                    "error": "The schedule changed in another tab. Discard this draft to load the latest version."
                }, 409
            if "palette" not in body:
                updated["palette"] = current["palette"]
            schedule.save_schedule(db, updated, revision + 1)
        return {**updated, "revision": revision + 1}

    @app.get("/api/items")
    def list_items():
        with storage.connect(g.database) as db:
            return {"items": list(storage.definitions_on(db, today().isoformat()).values())}

    @app.post("/api/items")
    def add_item():
        current_day = today().isoformat()
        definition = read_definition(json_body(), current_day)
        with storage.connect(g.database) as db:
            item_id = db.execute("INSERT INTO items DEFAULT VALUES").lastrowid
            definition["id"] = item_id
            storage.save_version(db, item_id, current_day, definition)
        return definition, 201

    @app.put("/api/items/<int:item_id>")
    def edit_item(item_id):
        current_day = today().isoformat()
        body = json_body()
        with storage.connect(g.database) as db:
            db.execute("BEGIN IMMEDIATE")
            previous = storage.definitions_on(db, current_day).get(item_id)
            if previous is None:
                return {"error": "This habit is no longer active."}, 404
            if body.get("revision") != previous["revision"]:
                return {
                    "error": "This habit changed in another tab. Reopen the editor and try again."
                }, 409
            definition = read_definition(body, current_day, previous)
            definition["id"] = item_id
            storage.save_version(db, item_id, current_day, definition)
        return definition

    @app.post("/api/items/<int:item_id>/archive")
    @app.delete("/api/items/<int:item_id>")
    def remove_item(item_id):
        body = json_body()
        current_day = today().isoformat()
        with storage.connect(g.database) as db:
            db.execute("BEGIN IMMEDIATE")
            definition = storage.definitions_on(db, current_day).get(item_id)
            if definition is None:
                return {"error": "This habit is no longer active."}, 404
            if body.get("revision") != definition["revision"]:
                return {"error": "This habit changed in another tab. Refresh and try again."}, 409
            if request.method == "DELETE":
                db.execute("DELETE FROM occurrences WHERE item_id=?", (item_id,))
                db.execute("DELETE FROM item_versions WHERE item_id=?", (item_id,))
                db.execute("DELETE FROM items WHERE id=?", (item_id,))
            else:
                # Older clients still offer Archive and promise to preserve history.
                storage.save_version(db, item_id, current_day, definition, archived=True)
        return "", 204

    @app.put("/api/days/<day>/items/<int:item_id>")
    def update_completion(day, item_id):
        requested_day = parse_day(day)
        body = json_body()
        completed = body.get("completed")
        step = body.get("step")
        if type(completed) is not bool:
            raise InvalidInput("Choose whether the habit is complete.")
        with storage.connect(g.database) as db:
            db.execute("BEGIN IMMEDIATE")
            if requested_day != today():
                raise InvalidInput("Only today's habits can be changed.")
            item = next((item for item in storage.day_items(db, day) if item["id"] == item_id), None)
            if item is None:
                return {"error": "This habit is no longer due today."}, 404
            if body.get("revision") != item["revision"]:
                return {"error": "This checklist changed. Review it before checking another item."}, 409
            if step is not None and (type(step) is not int or not 0 <= step < len(item["steps"])):
                raise InvalidInput("This subtask is unavailable.")
            storage.set_completion(db, item, day, completed, step)
        return "", 204

    @app.errorhandler(InvalidInput)
    @app.errorhandler(schedule.InvalidSchedule)
    def bad_input(error):
        return {"error": str(error)}, 400

    @app.errorhandler(sqlite3.Error)
    def database_error(error):
        app.logger.error("SQLite request failed: %s", error)
        return {"error": "Daycraft could not access its data. Try again."}, 503

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith("/api/"):
            return {"error": error.description}, error.code
        return error

    @app.after_request
    def response_headers(response):
        if request.path == "/" or request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'"
        )
        return response

    return app
