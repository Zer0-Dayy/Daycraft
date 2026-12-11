import json


COLORS = ("lime", "sky", "violet", "amber", "coral", "slate")
MINUTES_PER_DAY = 24 * 60


class InvalidSchedule(ValueError):
    pass


def load_schedule(db):
    row = db.execute(
        "SELECT revision, start_minute, end_minute, blocks FROM weekly_schedule WHERE id = 1"
    ).fetchone()
    if row is None:
        return {"revision": 0, "start": 4 * 60, "end": 22 * 60, "blocks": []}
    return {
        "revision": row["revision"],
        "start": row["start_minute"],
        "end": row["end_minute"],
        "blocks": json.loads(row["blocks"]),
    }


def read_schedule(body):
    start = body.get("start")
    end = body.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= MINUTES_PER_DAY:
        raise InvalidSchedule("Choose scheduling hours within 00:00–24:00, with the end after the start.")

    blocks = body.get("blocks")
    if not isinstance(blocks, list) or len(blocks) > 7 * MINUTES_PER_DAY:
        raise InvalidSchedule("Send a valid weekly block list.")
    result = sorted(
        (read_block(block, start, end) for block in blocks),
        key=lambda block: (block["day"], block["start"]),
    )
    for first, second in zip(result, result[1:]):
        if first["day"] == second["day"] and first["start"] + first["duration"] > second["start"]:
            raise InvalidSchedule(f'{first["title"]} and {second["title"]} overlap.')
    return {"start": start, "end": end, "blocks": result}


def read_block(block, day_start, day_end):
    if not isinstance(block, dict):
        raise InvalidSchedule("Every block needs a name, day, start time, duration, and color.")
    title = block.get("title")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100:
        raise InvalidSchedule("Block names must be between 1 and 100 characters.")
    title = title.strip()
    day = block.get("day")
    if type(day) is not int or not 0 <= day < 7:
        raise InvalidSchedule(f"Choose a weekday for {title}.")
    start = block.get("start")
    duration = block.get("duration")
    if type(start) is not int or type(duration) is not int or duration < 1:
        raise InvalidSchedule(f"Choose a start time and positive duration for {title}.")
    if start < day_start or start + duration > day_end:
        raise InvalidSchedule(f"{title} falls outside the scheduling hours.")
    color = block.get("color")
    if color not in COLORS:
        raise InvalidSchedule(f"Choose an available color for {title}.")
    return {"title": title, "day": day, "start": start, "duration": duration, "color": color}


def save_schedule(db, schedule, revision):
    db.execute(
        """
        INSERT INTO weekly_schedule (id, revision, start_minute, end_minute, blocks)
        VALUES (1, ?, ?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET
            revision = excluded.revision, start_minute = excluded.start_minute,
            end_minute = excluded.end_minute, blocks = excluded.blocks
        """,
        (revision, schedule["start"], schedule["end"], json.dumps(schedule["blocks"], ensure_ascii=False)),
    )
