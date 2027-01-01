"""Versioned, data-only archives and recoverable multi-database replacement."""

import fcntl
import json
import sqlite3
import tempfile
import re
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

import pyzipper
from flask import g, request, abort, send_file
from . import storage, InvalidInput
from .accounts import account_file
from . import portable as p

LIMIT = 512 * 1024**2


def copy_db(src, dest):
    with storage.connect(src) as source, storage.connect(dest) as target:
        source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise InvalidInput("Database integrity check failed.")


def recovery(primary):
    marker = primary.with_suffix(".restoring")
    if marker.exists():
        folder = primary.parent / marker.read_text()
        for path in folder.glob("*.sqlite3"):
            copy_db(path, account_file(primary, int(path.stem)))
        marker.unlink()


def guard(app, primary):
    # All workers share the restore barrier, including requests that only read.
    lock = primary.with_suffix(".lock")
    with lock.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        recovery(primary)

    @app.before_request
    def barrier():
        if request.endpoint == "static":
            return
        g.guard = lock.open("a")
        exclusive = request.endpoint in ("restore_backup", "export_backup")
        fcntl.flock(g.guard, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        if primary.with_suffix(".restoring").exists():
            abort(503, "Recovery pending. Restart Daycraft.")

    @app.teardown_request
    def unlock(error):
        if "guard" in g:
            g.pop("guard").close()


def archive(primary, uid, whole, password):
    file = tempfile.TemporaryFile()
    manifest = dict(
        format="daycraft",
        version=1,
        app="4.0.0",
        created=datetime.now(timezone.utc).isoformat(),
        scope="server" if whole else "personal",
        files={},
    )
    with storage.connect(primary) as db:
        users = (
            [dict(row) for row in db.execute("SELECT id,password FROM accounts ORDER BY id")]
            if whole
            else [dict(id=uid)]
        )
    with pyzipper.AESZipFile(file, "w", compression=pyzipper.ZIP_DEFLATED) as z:
        if password:
            z.setpassword(password.encode())
            z.setencryption(pyzipper.WZ_AES, nbits=256)
        size = 0

        def add(name, data):
            nonlocal size
            if name in manifest["files"]:
                return
            size += len(data)
            if size > LIMIT - 4 * 1024**2:
                raise InvalidInput("Backup exceeds the 512 MiB restore limit.")
            manifest["files"][name] = p.digest(data)
            z.writestr(name, data)

        for user in users:
            with p.planner(primary, user["id"]) as db:
                records, media = p.snapshot(db, user["id"])
            add("planners/" + str(user["id"]) + ".json", p.encode(dict(**user, records=records)))
            for key, data in media.items():
                add("images/" + key, data)
        z.writestr("manifest.json", p.encode(manifest))
    if file.tell() > LIMIT:
        raise InvalidInput("Backup is too large.")
    file.seek(0)
    return file


def unpack(file, password, admin):
    with pyzipper.AESZipFile(file) as z:
        if password:
            z.setpassword(password.encode())
        entries = z.infolist()
        p.need(len(entries) <= 50000 and sum(i.file_size for i in entries) <= LIMIT)
        names = set(z.namelist())
        p.need(len(entries) == len(names) and "manifest.json" in names)
        manifest = json.loads(z.read("manifest.json"))
        p.need(len(p.encode(manifest)) <= 4 * 1024**2)
        p.need(manifest["format"] == "daycraft" and manifest["version"] == 1)
        p.need(manifest["scope"] in ("server", "personal"))
        whole = manifest["scope"] == "server"
        if whole:
            if not admin:
                abort(403)
            p.need(password and all(getattr(i, "wz_aes_strength", None) == 3 for i in entries))
        p.need(names == set(manifest["files"]) | {"manifest.json"})
        users, media = [], {}
        for name, checksum in manifest["files"].items():
            data = z.read(name)
            p.need(p.digest(data) == checksum)
            if name == "images/" + checksum:
                media[checksum] = data
            else:
                user = json.loads(data)
                p.need(
                    type(user["id"]) == int
                    and 0 < user["id"] < 2**63
                    and name == f"planners/{user['id']}.json"
                )
                if whole:
                    p.need(
                        re.fullmatch(
                            r"(scrypt:32768:8:1|pbkdf2:sha256:[0-9]{1,7})\$[a-zA-Z0-9]+\$[a-f0-9]+",
                            user["password"],
                        )
                    )
                users.append(user)
        users.sort(key=lambda x: x["id"])
        p.need(users and (users[0]["id"] == 1 if whole else len(users) == 1))
        p.validate_images(media)
        return manifest, users, media


def stage(primary, folder, users, media, whole, uid):
    target = folder / "daycraft.sqlite3"
    if whole:
        storage.initialize(target)
        with storage.connect(target) as db:
            for u in users:
                profile = u["records"]["profile"]
                db.execute(
                    "INSERT INTO accounts VALUES(?,?,?,?)",
                    (u["id"], profile["username"], u["password"], profile["timezone"]),
                )
                if u["id"] != 1:
                    storage.initialize(account_file(target, u["id"]))
    else:
        copy_db(primary, target)
        if uid != 1:
            copy_db(account_file(primary, uid), account_file(target, uid))
        with storage.connect(target) as db:
            db.execute("DELETE FROM devices WHERE owner=?", (uid,))
            db.execute("DELETE FROM pairing WHERE owner=?", (uid,))
            db.execute("DELETE FROM companion")
    for user in users:
        ident = user["id"] if whole else uid
        with p.planner(target, ident) as db:
            p.apply(db, ident, user["records"], media)
    return target


def replace(primary, target, whole, uid):
    folder = primary.parent / ("recovery-" + uuid4().hex)
    folder.mkdir(mode=0o700)
    with storage.connect(primary) as db:
        old = {r[0] for r in db.execute("SELECT id FROM accounts")} if whole else {1, uid}
    with storage.connect(target) as db:
        new = {r[0] for r in db.execute("SELECT id FROM accounts")} if whole else {1, uid}
    for n in old:
        copy_db(account_file(primary, n), folder / f"{n}.sqlite3")
    for n in new - old:
        storage.initialize(folder / f"{n}.sqlite3")
    marker = primary.with_suffix(".restoring")
    temporary = marker.with_suffix(".pending-restore")
    temporary.write_text(folder.name)
    temporary.replace(marker)
    try:
        for n in sorted(new, reverse=True):
            copy_db(account_file(target, n), account_file(primary, n))
        # Vacate removed planners so future invitees never inherit another user's files.
        for n in old - new:
            empty = target.with_name("empty.sqlite3")
            storage.initialize(empty)
            copy_db(empty, account_file(primary, n))
        marker.unlink()
    except Exception:
        recovery(primary)
        raise
    return folder.name


def register(app, primary):
    def admin():
        return g.user["id"] == 1 and not app.config.get("DESKTOP")

    @app.post("/api/backups/export")
    def export_backup():
        body = request.get_json()
        whole = body.get("scope") == "server"
        password = body.get("password", "")
        if whole and not admin():
            abort(403)
        if whole and not password:
            raise InvalidInput("Set an encryption password for a server backup.")
        if password and len(password) < 10:
            raise InvalidInput("Choose at least 10 characters for the ZIP password.")
        file = archive(primary, g.user["id"], whole, password)
        return send_file(
            file,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"Daycraft-Backup-{g.day}.zip",
        )

    @app.post("/api/backups/<action>")
    def restore_backup(action):
        if action not in ("preview", "restore"):
            abort(404)
        request.max_content_length = LIMIT + 1024**2
        file = request.files["backup"].stream
        try:
            manifest, users, media = unpack(file, request.form.get("password", ""), admin())
            whole = manifest["scope"] == "server"
            key = p.digest(p.encode(manifest))
            uid = g.user["id"]
            with tempfile.TemporaryDirectory(dir=primary.parent) as tmp:
                target = stage(primary, Path(tmp), users, media, whole, uid)
                if action == "preview":
                    counts = {
                        kind: sum(k.startswith(kind + "/") for u in users for k in u["records"])
                        for kind in ("area", "project", "task", "habit", "check")
                    }
                    return dict(
                        key=key,
                        scope=manifest["scope"],
                        date=manifest["created"],
                        version=manifest["app"],
                        users=len(users),
                        counts=counts,
                    )
                if request.form.get("key") != key:
                    abort(409, "Preview this backup before restoring.")
                return dict(recovery=replace(primary, target, whole, uid))
        except (OSError, sqlite3.OperationalError) as e:
            if isinstance(e, PermissionError) or getattr(e, "errno", None) == 28:
                abort(503, "Check available disk space and file permissions.")
            raise InvalidInput("Could not read or restore this backup.")
        except Exception as e:
            from werkzeug.exceptions import HTTPException

            if isinstance(e, (HTTPException, InvalidInput)):
                raise
            raise InvalidInput("Check your ZIP, password and Daycraft version. No changes were applied.")
