"""Three-way merge over portable records. Clocks never break user-edit ties."""

from copy import deepcopy
from . import projects
from .portable import digest, encode


def title(key, row):
    if not row:
        return key.split("/")[0]
    if key.startswith("habit/"):
        return row[max(row)]["data"]["title"]
    return row.get("name") or row.get("title") or row.get("data", {}).get("title") or key.split("/")[0]


def compact(row):
    if row is None:
        return "Deleted"
    if isinstance(row, str):
        return row
    if not isinstance(row, dict):
        return encode(row).decode()
    if "blocks" in row:

        def clock(t):
            return f"{t // 60:02d}:{t % 60:02d}"

        return "\n".join(
            [clock(row["start"]) + " – " + clock(row["end"])]
            + [
                f"{('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[b['day']]} {clock(b['start'])} · {b['title']} ({b['duration']} min)"
                for b in row["blocks"]
            ]
        )
    if row and all(isinstance(v, dict) and "data" in v for v in row.values()):
        row = row[max(row)]["data"]
    if "data" in row and "checked" in row:
        row = dict(
            title=row["data"]["title"],
            checked=[row["data"]["steps"][i] for i in row["checked"]],
            done=row["done"],
        )

    def describe(key, v):
        if key == "steps" and v and isinstance(v[0], dict):
            return "\n" + "\n".join(("✓ " if s["done"] else "○ ") + s["title"] for s in v)
        if key in ("avatar", "cover"):
            return "Picture " + v[:8]
        if isinstance(v, list):
            return ", ".join(map(str, v))
        return str(v)

    return (
        "\n".join(
            k.replace("_", " ").capitalize() + " · " + describe(k, v)
            for k, v in row.items()
            if k not in ("history", "revision", "kind") and v not in (None, "", [])
        )
        or "Empty"
    )


def differences(old, new):
    return {k: new.get(k) for k in old.keys() | new.keys() if old.get(k) != new.get(k)}


def replace_refs(records, kind, old, new):
    records[kind + "/" + new] = records.pop(kind + "/" + old)
    for key, row in list(records.items()):
        if key.startswith(("task/", "project/")) and row.get(kind + "_id") == old:
            row[kind + "_id"] = new
        if key.startswith("source/" + kind + "/") and row["ref"] == old:
            row["ref"] = new
        if key.startswith(("day/" + old + "/", "check/" + old + "/")):
            records[key.replace(old, new)] = records.pop(key)


def merge(base, local, remote, choices, day):
    first = not base
    conflicts = []

    def ask(key, label, a, b, duplicate=False):
        ticket = digest(encode([key, a, b]))
        pick = choices.get(ticket)
        if pick not in (["local", "remote", "both"] if duplicate else ["local", "remote"]):
            conflicts.append(
                dict(id=ticket, label=label, local=compact(a), remote=compact(b), duplicate=duplicate)
            )
            return "both" if duplicate else "remote"
        return pick

    local, remote = deepcopy(local), deepcopy(remote)
    if first:

        def empty(data):
            return not data.keys() - {"profile", "clock", "preferences"}

        if empty(local) and not local["profile"]["avatar"]:
            return remote, []
        if empty(remote) and not remote["profile"]["avatar"]:
            local["profile"]["username"] = remote["profile"]["username"]
            return local, []
        if local["profile"]["username"] == "Local":
            local["profile"]["username"] = remote["profile"]["username"]
        # Name matches are suggestions, never automatic deduplication.
        for kind in ("area", "project", "task", "habit"):

            def signature(k, v):
                return (title(k, v).strip().casefold(), v.get("project_id"), v.get("area_id"))

            candidates = {
                signature(k, v): k
                for k, v in remote.items()
                if k.startswith(kind + "/") and k not in local
            }
            for k, v in list(local.items()):
                if not k.startswith(kind + "/") or k in remote:
                    continue
                other = candidates.get(signature(k, v))
                if not other or other in local:
                    continue
                pick = ask(k + other, "Possible duplicate · " + title(k, v), v, remote[other], True)
                if pick != "both":
                    replace_refs(local, kind, k.split("/")[1], other.split("/")[1])
                    if pick == "local":
                        remote[other] = v
                    else:
                        local[other] = remote[other]
        if conflicts:
            return {}, conflicts

    def resolve(key, label, b, l, r):
        if l == r or b == r:
            return l
        if b == l:
            return r
        return l if ask(key, label, l, r) == "local" else r

    def fields(key, label, b, l, r):
        out = {}
        for f in sorted(l.keys() | r.keys()):
            a, c = l.get(f), r.get(f)
            if f == "completed_at" and a and c:
                out[f] = min(a, c)
            else:
                out[f] = resolve(key + ":" + f, label + " · " + f, b.get(f), a, c)
        return out

    # Handle deletion of a parent with new/edited children as a single decision.
    def family(data, k):
        kind, ref = k.split("/")
        keys = {k}
        if kind == "project":
            keys.update(i for i, v in data.items() if i.startswith("task/") and v["project_id"] == ref)
        if kind == "habit":
            keys.update(i for i in data if i.startswith("check/" + ref + "/"))
        if kind == "task":
            keys.update(i for i in data if i.startswith("day/" + ref + "/"))
        return keys

    for k in sorted(base):
        if not k.startswith(("habit/", "project/", "task/")) or (k in local) == (k in remote):
            continue
        present = local if k in local else remote
        keys = family(present, k)
        if any(present[i] != base.get(i) for i in keys):
            pick = ask(k, "Deletion · " + title(k, base[k]), local.get(k), remote.get(k))
            chosen = local if pick == "local" else remote
            for i in keys | family(base, k):
                for data in (local, remote):
                    if i in chosen:
                        data[i] = chosen[i]
                    else:
                        data.pop(i, None)
    result = {}
    for k in sorted(base.keys() | local.keys() | remote.keys()):
        b, l, r = base.get(k), local.get(k), remote.get(k)
        label = title(k, l or r or b)
        if l == r or b == l or b == r:
            row = resolve(k, label, b, l, r)
        elif k == "clock":
            row = max((l, r), key=lambda x: x["day"])
        elif l is None or r is None or k == "schedule" or k.startswith(("habit/", "import/", "source/")):
            row = resolve(k, label, b, l, r)
        elif k.startswith("check/") and l["data"] == r["data"] and l["data"]["steps"]:
            checked = [
                i
                for i in range(len(l["data"]["steps"]))
                if resolve(
                    k, label, i in (b or {}).get("checked", []), i in l["checked"], i in r["checked"]
                )
            ]
            row = dict(
                data=l["data"], checked=checked, done=int(len(checked) == len(l["data"]["steps"]))
            )
        elif k.startswith("day/") and l["baseline"] == r["baseline"] and l["total"] == r["total"]:
            row = fields(k, label, b or {}, dict(l, done=0), dict(r, done=0))
            row["done"] = max(l["done"], r["done"])
        elif k.startswith("task/") and b and l["trashed"] != r["trashed"]:
            row = resolve(k, label, b, l, r)
        elif k.startswith("task/") and b and l["steps"] and r["steps"]:

            def steps(data):
                return {s["id"]: s for s in data["steps"]}

            old, a, c = map(steps, (b, l, r))
            merged = []
            order = resolve(k + "order", label + " · step order", list(old), list(a), list(c))
            for i in dict.fromkeys(order + list(a) + list(c)):
                if i in a and i in c:
                    step = fields(k + i, label + " · " + a[i]["title"], old.get(i, {}), a[i], c[i])
                else:
                    step = resolve(k + i, label, old.get(i), a.get(i), c.get(i))
                if step:
                    merged.append(step)
            row = fields(k, label, b, dict(l, steps=merged), dict(r, steps=merged))
            if merged and row["status"] not in projects.INACTIVE:
                if all(s["done"] for s in merged):
                    row.update(
                        status="done",
                        completed_at=max((s.get("completed_at") or "" for s in merged)) or None,
                    )
                elif any(s["done"] for s in merged) or row["status"] == "done":
                    row.update(status="in_progress", completed_at=None)
        else:
            row = fields(k, label, b or {}, l, r)
        if row is not None:
            result[k] = deepcopy(row)

    for k, row in list(result.items()):
        if k.startswith("project/") and row["area_id"] and "area/" + row["area_id"] not in result:
            row["area_id"] = None
        if k.startswith("check/") and "habit/" + k.split("/")[1] not in result:
            result.pop(k)
        if not k.startswith("day/"):
            continue
        _, ref, date = k.split("/")
        task = result.get("task/" + ref)
        if date == day and (not task or task["trashed"] or task["status"] in projects.INACTIVE):
            del result[k]
        elif task:
            # A server may have rolled over a task already finished offline.
            stamp = task["completed_at"]
            if row["carried"] and stamp and task["status"] == "done":
                from datetime import datetime
                from zoneinfo import ZoneInfo

                try:
                    finished = (
                        datetime.fromisoformat(stamp)
                        .astimezone(ZoneInfo(result["profile"]["timezone"]))
                        .date()
                        .isoformat()
                    )
                    if date > finished and k not in base:
                        del result[k]
                        continue
                except ValueError:
                    pass
            if date == day:
                row["done"], row["total"] = projects.score(task, set(row["baseline"]))
            elif k in local and k in remote and local[k] != remote[k] and task["steps"]:
                finished = {
                    s["id"]
                    for s in task["steps"]
                    if s["done"] and (s.get("completed_at") or "")[:10] == date
                }
                row["done"] = min(row["total"], max(row["done"], len(finished - set(row["baseline"]))))
    return result, conflicts
