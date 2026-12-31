import json
import re


COLORS = {
    "lime": "#c4e76a", "sky": "#6dc8f2", "violet": "#b29af8", "amber": "#f1c45f",
    "coral": "#fa9892", "slate": "#a5b6cb", "mint": "#86efcb", "ice": "#a1ebfa",
    "lilac": "#d9b7ff", "lemon": "#fff298", "peach": "#ffbe92", "blush": "#ffb7d7",
    "emerald": "#18bc82", "aqua": "#20cfd6", "blue": "#488bff", "indigo": "#7274fd",
    "orchid": "#d96efe", "pink": "#fb5b9e", "red": "#f55255", "orange": "#fb8428",
    "olive": "#96ad48", "sand": "#ceb68b", "stone": "#9c948d", "graphite": "#667387",
}
HEX = re.compile(r"#[0-9a-fA-F]{6}")
MINUTES_PER_DAY = 24 * 60


class InvalidSchedule(ValueError):
    pass


def load_palette(db):
    row = db.execute("SELECT colors FROM schedule_palette WHERE id = 1").fetchone()
    return json.loads(row["colors"]) if row else []


def load_schedule(db):
    row = db.execute(
        "SELECT revision, start_minute, end_minute, blocks FROM weekly_schedule WHERE id = 1"
    ).fetchone()
    if row is None:
        return {"revision": 0, "start": 4 * 60, "end": 22 * 60, "blocks": [], "palette": []}
    return {
        "palette": load_palette(db),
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
    palette = body.get("palette", [])
    if not isinstance(palette, list) or any(
        not isinstance(color, str) or not HEX.fullmatch(color) for color in palette
    ):
        raise InvalidSchedule("Use six-digit hex colors for custom swatches.")
    return {"start": start, "end": end, "blocks": result,
            "palette": list(dict.fromkeys(color.lower() for color in palette))}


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
    if not isinstance(color, str) or (color not in COLORS and not HEX.fullmatch(color)):
        raise InvalidSchedule(f"Choose an available color for {title}.")
    color = color.lower()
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
    db.execute(
        "INSERT OR REPLACE INTO schedule_palette (id, colors) VALUES (1, ?)",
        (json.dumps(schedule["palette"]),),
    )
