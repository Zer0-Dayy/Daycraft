"""Manual LAN sync. Server keeps a per-device digest journal, never another user's planner."""

import base64
from datetime import datetime, timezone
import http.client
import json
import secrets
import sqlite3
import time
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo
import zlib

from flask import abort, g, request
from . import InvalidInput, storage, projects, text_field
from . import portable as p
from .accounts import digest
from .merge import merge, differences
from .backups import LIMIT

PREFIX = "/api/sync/v1/"


def now():
    return datetime.now(timezone.utc).isoformat()


def pack(value):
    return zlib.compress(p.encode(value), 1)


def unpack(raw):
    return json.loads(zlib.decompress(raw)) if raw else {}


def fingerprints(records):
    return {k: p.digest(p.encode(v)) for k, v in records.items()}


def change_set(old, records):
    return {k: records.get(k) for k in differences(old, fingerprints(records))}


def patched(old, delta):
    return {k: v for k, v in (old | delta).items() if v is not None}


def blobs(media, known):
    return {k: base64.b64encode(v).decode() for k, v in media.items() if k not in known}


def decode(media):
    result = {k: base64.b64decode(v, validate=True) for k, v in media.items()}
    p.validate_images(result)
    return result


def revision(records):
    return p.digest(p.encode(records))


def register(app, primary):
    if app.config.get("DESKTOP"):
        return desktop(app, primary)

    @app.get(PREFIX + "devices")
    def devices():
        with storage.connect(primary) as db:
            return {
                "devices": [
                    dict(r)
                    for r in db.execute(
                        "SELECT id,name,last_sync FROM devices WHERE owner=?", (g.user["id"],)
                    )
                ]
            }

    @app.delete(PREFIX + "devices/<device>")
    def revoke(device):
        with storage.connect(primary) as db:
            db.execute("DELETE FROM devices WHERE id=? AND owner=?", (device, g.user["id"]))
        return "", 204

    @app.post(PREFIX + "code")
    def code():
        value = secrets.token_hex(8).upper()
        owner = g.user["id"]
        with storage.connect(primary) as db:
            db.execute("DELETE FROM pairing WHERE expires<=? OR owner=?", (time.time(), owner))
            db.execute(
                "INSERT INTO pairing VALUES(?,?,?)", (digest(value), owner, int(time.time()) + 300)
            )
        return {"code": value}

    @app.post(PREFIX + "pair")
    def pair_device():
        body = request.get_json()
        token = secrets.token_urlsafe(36)
        device = uuid4().hex
        with storage.connect(primary) as db:
            user = db.execute(
                "DELETE FROM pairing WHERE token=? AND expires>? RETURNING owner",
                (digest(body.get("code", "")), time.time()),
            ).fetchone()
            if not user:
                abort(403, "Invalid or expired pairing code.")
            db.execute(
                "INSERT INTO devices(id,owner,name,token) VALUES(?,?,?,?)",
                (device, user[0], text_field(body.get("name"), "Device", 80), digest(token)),
            )
            name = db.execute("SELECT username FROM accounts WHERE id=?", user).fetchone()[0]
        return dict(version=1, token=token, device=device, username=name)

    @app.post(PREFIX + "exchange")
    def exchange():
        request.max_content_length = LIMIT * 2
        token = request.headers.get("Authorization", "")
        if not token.startswith("Bearer "):
            abort(403)
        auth = digest(token[7:])
        with storage.connect(primary) as db:
            user = db.execute("SELECT owner FROM devices WHERE token=?", (auth,)).fetchone()
        if not user:
            abort(403, "Device revoked. Disconnect and pair again.")
        uid = user[0]
        body = request.get_json()
        if body.get("version") != 1:
            abort(409, "Update both devices to a compatible Daycraft version.")
        with p.planner(primary, uid) as db:
            schema = "main." if uid == 1 else "auth."
            device = db.execute(
                f"SELECT * FROM {schema}devices WHERE token=? AND owner=?", (auth, uid)
            ).fetchone()
            if not device:
                abort(403)
            zone = db.execute(f"SELECT timezone FROM {schema}accounts WHERE id=?", (uid,)).fetchone()[0]
            day = app.config["NOW"]().astimezone(ZoneInfo(zone)).date().isoformat()
            projects.rollover(db, day)
            records, media = p.snapshot(db, uid)
            current = revision(records)
            if body["action"] == "pull":
                # A lost commit acknowledgement can leave the client one checkpoint behind.
                if body.get("checkpoint") != device["checkpoint"]:
                    if "hashes" not in body:
                        return dict(version=1, resume=True)
                    journal = body["hashes"]
                else:
                    journal = unpack(device["journal"])
                return dict(
                    version=1,
                    day=day,
                    revision=current,
                    delta=change_set(journal, records),
                    images={} if body.get("preview") else blobs(media, body["images"]),
                )
            if body["action"] != "commit" or current != body["revision"]:
                abort(409, "The server changed during sync. Sync again to include those changes.")
            updated = patched(records, body["delta"])
            checkpoint = revision(updated)
            if updated != records:
                try:
                    p.apply(db, uid, updated, media | decode(body["images"]))
                except sqlite3.IntegrityError:
                    abort(409, "Check your username and planner references before syncing.")
                except (ValueError, TypeError, KeyError, OSError, OverflowError, AttributeError):
                    abort(400, "Invalid planner records.")
            db.execute(
                f"UPDATE {schema}devices SET checkpoint=?,journal=?,last_sync=? WHERE token=?",
                (checkpoint, pack(fingerprints(updated)), now(), auth),
            )
        return dict(version=1, checkpoint=checkpoint)


def address(raw):
    raw = text_field(raw, "Server address", 512)
    parsed = urlsplit(raw if "://" in raw else "http://" + raw)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise InvalidInput("Use a hostname or server URL without credentials or a path.")
    port = parsed.port or (3000 if parsed.scheme == "http" else 443)
    host = parsed.hostname
    if ":" in host:
        host = "[" + host + "]"
    return f"{parsed.scheme}://{host}:{port}"


def post(url, path, body, token=None):
    # Never pass device secrets through redirects or environment proxy settings.
    remote = urlsplit(url)
    transport = http.client.HTTPSConnection if remote.scheme == "https" else http.client.HTTPConnection
    conn = transport(remote.hostname, remote.port, timeout=30)
    headers = {"Content-Type": "application/json", "X-Daycraft": "sync"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        conn.request("POST", PREFIX + path, p.encode(body), headers)
        response = conn.getresponse()
        if response.status == 404:
            raise InvalidInput("Update your server to Daycraft 4.")
        raw = response.read(LIMIT * 2 + 1)
        p.need(len(raw) <= LIMIT * 2)
        value = json.loads(raw)
        if response.status != 200:
            raise InvalidInput(value.get("error", "Server rejected the sync."))
        if value.get("version") != 1:
            raise InvalidInput("Incompatible Daycraft server.")
        return value
    except (OSError, http.client.HTTPException, ValueError):
        raise InvalidInput("Cannot reach Daycraft. Check the address and network, then sync again.")
    finally:
        conn.close()


def synchronize(db, device, call, body, day):
    base = unpack(device["base"])
    projects.rollover(db, day)
    local, media = p.snapshot(db, 1)
    query = dict(
        version=1,
        action="pull",
        preview=not base and not body.get("key"),
        checkpoint=device["checkpoint"],
        images=list(media),
    )
    pull = call(query)
    if pull.get("resume"):
        pull = call(dict(query, hashes=fingerprints(base)))
    remote = patched(base, pull["delta"])
    p.need(revision(remote) == pull["revision"])
    key = revision([local, remote])
    if body.get("key") and key != body["key"]:
        raise InvalidInput("Planner changed. Preview the sync again.")
    choices = body.get("choices", {}) if key == body.get("key") else {}
    result, conflicts = merge(base, local, remote, choices, pull["day"])
    changes = dict(upload=len(differences(base, local)), download=len(pull["delta"]))
    if not base:
        changes["planners"] = [
            dict(
                name=v["profile"]["username"],
                projects=sum(k.startswith("project/") for k in v),
                tasks=sum(k.startswith("task/") for k in v),
                habits=sum(k.startswith("habit/") for k in v),
            )
            for v in (local, remote)
        ]
    if conflicts or (not base and body.get("key") != key):
        return dict(key=key, conflicts=conflicts, first=not base, **changes)
    if result != local:
        p.apply(db, 1, result, media | decode(pull["images"]))
    delta = differences(remote, result)
    outgoing = {k: media[k] for k in p.images(result) - p.images(remote)}
    ack = call(
        dict(
            version=1,
            action="commit",
            revision=pull["revision"],
            delta=delta,
            images=blobs(outgoing, ()),
        )
    )
    p.need(ack["checkpoint"] == revision(result))
    db.execute(
        "UPDATE companion SET base=?,checkpoint=?,last_sync=? WHERE id=1",
        (pack(result), ack["checkpoint"], now()),
    )
    return dict(ok=True, upload=len(delta), download=len(differences(local, result)))


def desktop(app, primary):
    secret = app.config["KEYRING"]

    @app.get("/api/companion")
    def companion():
        with storage.connect(primary) as db:
            device = db.execute("SELECT * FROM companion").fetchone()
            if not device:
                return {"paired": False}
            records, _ = p.snapshot(db, 1)
            return dict(
                paired=True,
                address=device["address"],
                last=device["last_sync"],
                pending=len(differences(unpack(device["base"]), records)),
            )

    @app.post("/api/companion/<action>")
    def manage(action):
        body = request.get_json()
        try:
            with p.planner(primary, 1) as db:
                device = db.execute("SELECT * FROM companion").fetchone()
                if action == "pair" and not device:
                    url = address(body["address"])
                    if url.startswith("http:") and not body.get("trusted"):
                        abort(400, "Confirm this is a trusted network.")
                    peer = post(
                        url,
                        "pair",
                        dict(
                            name=app.config.get("DEVICE_NAME", "Ubuntu laptop"),
                            code=body["code"].strip().upper(),
                        ),
                    )
                    secret(peer["device"], peer["token"])
                    db.execute(
                        "INSERT INTO companion(id,address,device) VALUES(1,?,?)", (url, peer["device"])
                    )
                    return dict(ok=True, username=peer["username"])
                if not device:
                    abort(409, "Pair your server first.")
                if action == "disconnect":
                    secret(device["device"], None)
                    db.execute("DELETE FROM companion")
                    return dict(ok=True)
                if action != "sync":
                    abort(409)
                token = secret(device["device"])
                if not token:
                    raise InvalidInput("Unlock your system credential store or pair again.")
                return synchronize(
                    db,
                    device,
                    lambda data: post(device["address"], "exchange", data, token),
                    body,
                    g.day,
                )
        except (
            TypeError,
            ValueError,
            KeyError,
            OSError,
            AttributeError,
            OverflowError,
            sqlite3.IntegrityError,
        ):
            raise InvalidInput("Invalid address or incompatible server data. No local changes applied.")
