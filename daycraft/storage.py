import json
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE COLLATE NOCASE NOT NULL,
    password TEXT NOT NULL, timezone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES accounts(id), expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invitations (token TEXT PRIMARY KEY, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS avatar (id INTEGER PRIMARY KEY CHECK(id=1), image BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS areas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT, area_id INTEGER REFERENCES areas(id) ON DELETE SET NULL,
    name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'in_progress',
    cover BLOB, due TEXT, priority INTEGER
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', priority INTEGER, due TEXT,
    status TEXT NOT NULL DEFAULT 'not_started', completed_at TEXT,
    steps TEXT NOT NULL DEFAULT '[]', tags TEXT NOT NULL DEFAULT '[]',
    history TEXT NOT NULL DEFAULT '[]', position INTEGER NOT NULL DEFAULT 0,
    trashed INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS project_tasks ON tasks(project_id,trashed,position);
CREATE TABLE IF NOT EXISTS planner_clock (day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assignments (
    day TEXT NOT NULL, task_id INTEGER NOT NULL, baseline TEXT NOT NULL, position INTEGER NOT NULL,
    carried INTEGER NOT NULL, done INTEGER NOT NULL, total INTEGER NOT NULL,
    PRIMARY KEY(day,task_id)
);
CREATE TABLE IF NOT EXISTS imports (source TEXT PRIMARY KEY, report TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS imported_ids (
    kind TEXT NOT NULL, source TEXT NOT NULL, local_id INTEGER NOT NULL, PRIMARY KEY(kind,source)
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS item_versions (
    item_id INTEGER NOT NULL REFERENCES items(id),
    effective_date TEXT NOT NULL,
    definition TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (item_id, effective_date)
);

CREATE TABLE IF NOT EXISTS occurrences (
    item_id INTEGER NOT NULL REFERENCES items(id),
    day TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    steps_checked TEXT NOT NULL,
    completed INTEGER NOT NULL,
    PRIMARY KEY (item_id, day)
);

CREATE INDEX IF NOT EXISTS occurrences_by_day ON occurrences (day);
CREATE INDEX IF NOT EXISTS activity_by_day ON occurrences (day) WHERE completed = 1;

CREATE TABLE IF NOT EXISTS schedule_palette (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    colors TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weekly_schedule (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    revision INTEGER NOT NULL,
    start_minute INTEGER NOT NULL,
    end_minute INTEGER NOT NULL,
    blocks TEXT NOT NULL
);
"""


@contextmanager
def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    with connect(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 5:
            raise RuntimeError("This database requires a newer version of Daycraft.")
        if version < 5:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                backup = Path(
                    str(path)
                    + (".pre-v3" if version < 3 else ".pre-v3.1" if version == 3 else ".pre-v4")
                )
                if not backup.exists():
                    temporary = backup.with_suffix(".pending")
                    target = sqlite3.connect(temporary)
                    try:
                        db.backup(target)
                    finally:
                        target.close()
                    temporary.replace(backup)
            upgrade = (
                """
                ALTER TABLE areas ADD COLUMN position INTEGER;
                WITH ordering AS (
                    SELECT id, row_number() OVER (ORDER BY name COLLATE NOCASE, id) AS pos FROM areas
                )
                UPDATE areas SET position=(SELECT pos FROM ordering WHERE ordering.id=areas.id);
                CREATE TRIGGER append_area AFTER INSERT ON areas WHEN NEW.position IS NULL BEGIN
                    UPDATE areas SET position=(SELECT coalesce(max(position),0)+1 FROM areas)
                    WHERE id=NEW.id;
                END;
            """
                if version < 4
                else ""
            )
            db.executescript(
                "BEGIN IMMEDIATE;\n"
                + SCHEMA
                + upgrade
                + """
                CREATE TABLE identities(kind TEXT, local INTEGER, uuid TEXT UNIQUE NOT NULL, PRIMARY KEY(kind,local));
                INSERT INTO identities SELECT 'area',id,lower(hex(randomblob(16))) FROM areas;
                CREATE TRIGGER identify_area AFTER INSERT ON areas BEGIN
                    INSERT INTO identities VALUES('area', NEW.id, lower(hex(randomblob(16))));
                END;
                INSERT INTO identities SELECT 'project',id,lower(hex(randomblob(16))) FROM projects;
                CREATE TRIGGER identify_project AFTER INSERT ON projects BEGIN
                    INSERT INTO identities VALUES('project', NEW.id, lower(hex(randomblob(16))));
                END;
                INSERT INTO identities SELECT 'task',id,lower(hex(randomblob(16))) FROM tasks;
                CREATE TRIGGER identify_task AFTER INSERT ON tasks BEGIN
                    INSERT INTO identities VALUES('task', NEW.id, lower(hex(randomblob(16))));
                END;
                INSERT INTO identities SELECT 'habit',id,lower(hex(randomblob(16))) FROM items;
                CREATE TRIGGER identify_habit AFTER INSERT ON items BEGIN
                    INSERT INTO identities VALUES('habit', NEW.id, lower(hex(randomblob(16))));
                END;
                CREATE TRIGGER forget_habit AFTER DELETE ON items BEGIN
                    DELETE FROM identities WHERE kind='habit' AND local=OLD.id;
                END;
                CREATE TABLE preferences(name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE devices(id TEXT PRIMARY KEY, owner INTEGER, name TEXT, token TEXT UNIQUE, checkpoint TEXT, journal BLOB, last_sync TEXT);
                CREATE TABLE pairing(token TEXT PRIMARY KEY, owner INTEGER, expires INTEGER);
                CREATE TABLE companion(id INTEGER PRIMARY KEY CHECK(id=1), address TEXT, device TEXT, checkpoint TEXT, base BLOB, last_sync TEXT);
                PRAGMA user_version = 5;
                COMMIT;
            """
            )


def definitions_on(db, day):
    rows = db.execute(
        """
        SELECT version.item_id, version.definition
        FROM item_versions AS version
        JOIN (
            SELECT item_id, MAX(effective_date) AS effective_date
            FROM item_versions
            WHERE effective_date <= ?
            GROUP BY item_id
        ) AS latest USING (item_id, effective_date)
        WHERE version.archived = 0 AND json_extract(version.definition, '$.kind') = 'habit'
        ORDER BY version.item_id
        """,
        (day,),
    )
    return {row["item_id"]: json.loads(row["definition"]) for row in rows}


def save_version(db, item_id, effective_date, definition, *, archived=False):
    db.execute(
        """
        INSERT INTO item_versions (item_id, effective_date, definition, archived)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (item_id, effective_date) DO UPDATE SET
            definition = excluded.definition, archived = excluded.archived
        """,
        (item_id, effective_date, json.dumps(definition), archived),
    )


def is_due(definition, day):
    match definition["frequency"]:
        case "once":
            return definition["scheduled_date"] == day.isoformat()
        case "weekly":
            return day.weekday() in definition["weekdays"]
        case "daily":
            return True
    return False


def day_items(db, day):
    calendar_day = date.fromisoformat(day)
    items = {
        item_id: {**definition, "completed": False, "steps_checked": []}
        for item_id, definition in definitions_on(db, day).items()
        if is_due(definition, calendar_day)
    }
    rows = db.execute(
        "SELECT * FROM occurrences WHERE day = ? AND json_extract(snapshot, '$.kind') = 'habit'",
        (day,),
    )
    for row in rows:
        items[row["item_id"]] = {
            **json.loads(row["snapshot"]),
            "completed": bool(row["completed"]),
            "steps_checked": json.loads(row["steps_checked"]),
        }
    return list(items.values())


def daily_progress(db, first_day, last_day):
    """Reconstruct due units in batches, using the same snapshot precedence as day_items."""
    active = definitions_on(db, first_day.isoformat())
    changes = db.execute(
        """SELECT item_id, effective_date, definition, archived FROM item_versions
           WHERE effective_date > ? AND effective_date <= ? ORDER BY effective_date""",
        (first_day.isoformat(), last_day.isoformat()),
    )
    records = db.execute(
        """SELECT day, item_id, completed, json_array_length(snapshot, '$.steps') AS steps,
                  json_array_length(steps_checked) AS checked
           FROM occurrences WHERE day BETWEEN ? AND ? AND json_extract(snapshot, '$.kind') = 'habit'
           ORDER BY day""",
        (first_day.isoformat(), last_day.isoformat()),
    )
    change = next(changes, None)
    record = next(records, None)
    progress = {}
    day = first_day
    while day <= last_day:
        key = day.isoformat()
        while change and change["effective_date"] == key:
            definition = json.loads(change["definition"])
            if change["archived"] or definition["kind"] != "habit":
                active.pop(change["item_id"], None)
            else:
                active[change["item_id"]] = definition
            change = next(changes, None)

        due = {item_id: len(item["steps"]) or 1 for item_id, item in active.items() if is_due(item, day)}
        done = 0
        while record and record["day"] == key:
            due[record["item_id"]] = record["steps"] or 1
            done += record["checked"] if record["steps"] else record["completed"]
            record = next(records, None)
        if due:
            progress[key] = {"done": done, "total": sum(due.values())}
        day += timedelta(days=1)
    return progress


def activity_counts(db, first_day, last_day):
    rows = db.execute(
        """
        SELECT day, COUNT(*) AS count FROM occurrences
        WHERE completed = 1 AND day BETWEEN ? AND ?
          AND json_extract(snapshot, '$.kind') = 'habit'
        GROUP BY day ORDER BY day
        """,
        (first_day, last_day),
    )
    return {row["day"]: row["count"] for row in rows}


def set_completion(db, item, day, completed, step):
    checked = set(item["steps_checked"])
    step_count = len(item["steps"])
    if step is None:
        checked = set(range(step_count)) if completed else set()
    else:
        if completed:
            checked.add(step)
        else:
            checked.discard(step)
        completed = len(checked) == step_count

    if completed == item["completed"] and checked == set(item["steps_checked"]):
        return
    snapshot = {key: value for key, value in item.items() if key not in ("completed", "steps_checked")}
    db.execute(
        """
        INSERT INTO occurrences (item_id, day, snapshot, steps_checked, completed)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (item_id, day) DO UPDATE SET
            steps_checked = excluded.steps_checked, completed = excluded.completed
        """,
        (item["id"], day, json.dumps(snapshot), json.dumps(sorted(checked)), completed),
    )
