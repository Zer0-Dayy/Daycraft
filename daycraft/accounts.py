"""Credentials are shared only in the primary database. Planner files are account-specific."""

import hashlib
import os
import secrets
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import abort, g, request, jsonify, render_template
from werkzeug.security import check_password_hash, generate_password_hash

from . import InvalidInput, storage, text_field
from .projects import form_with_image

LIFETIME = 30 * 86400


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def account_file(primary, uid):
    return primary if uid == 1 else primary.with_name(f"{primary.stem}.user-{uid}.sqlite3")


def credentials(body):
    name = text_field(body.get("username"), "Username", 60)
    password = body.get("password")
    if not isinstance(password, str) or not 10 <= len(password) <= 256:
        raise InvalidInput("Use a password between 10 and 256 characters.")
    return name, password


def register(app):
    primary = Path(app.config["DATABASE"])
    setup = primary.with_name("setup-code.txt")
    with storage.connect(primary) as db:
        db.execute("BEGIN IMMEDIATE")
        if app.config.get("DESKTOP"):
            db.execute(
                "INSERT OR IGNORE INTO accounts VALUES(1,'Local','!',?)", (app.config["TIMEZONE"],)
            )
        elif not db.execute("SELECT 1 FROM accounts").fetchone() and not setup.exists():
            with os.fdopen(os.open(setup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
                file.write(secrets.token_urlsafe(18) + "\n")
        for row in db.execute("SELECT id FROM accounts WHERE id>1"):
            storage.initialize(account_file(primary, row[0]))

    @app.before_request
    def identify():
        if app.config.get("DESKTOP"):
            if request.host != app.config["LOCAL_HOST"]:
                abort(403)
            if request.endpoint == "index" and secrets.compare_digest(
                request.args.get("open", ""), app.config["LOCAL_KEY"]
            ):
                from flask import redirect

                response = redirect("/")
                response.set_cookie(
                    "dc_local", app.config["LOCAL_KEY"], httponly=True, samesite="Strict"
                )
                return response
            if not secrets.compare_digest(request.cookies.get("dc_local", ""), app.config["LOCAL_KEY"]):
                abort(403)
            if request.endpoint in ("login", "logout", "invite", "signup"):
                abort(404)
        if request.endpoint in ("static", "health"):
            return
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("Origin")
            if (origin and origin != request.host_url.rstrip("/")) or not request.headers.get(
                "X-Daycraft"
            ):
                abort(403, "Open Daycraft directly to make changes.")
        if request.endpoint in ("pair_device", "exchange"):
            return
        g.token = digest(request.cookies.get("dc_session", ""))
        with storage.connect(primary) as db:
            g.user = db.execute(
                """SELECT a.id,a.username,a.timezone FROM accounts a
                JOIN sessions s ON a.id=s.user_id WHERE s.token=? AND s.expires>?""",
                (g.token, time.time()),
            ).fetchone()
            if app.config.get("DESKTOP"):
                g.user = db.execute("SELECT id,username,timezone FROM accounts WHERE id=1").fetchone()
            if request.endpoint in ("login", "signup"):
                return
            if not g.user:
                if request.endpoint == "index":
                    first = not db.execute("SELECT 1 FROM accounts").fetchone()
                    return render_template("login.html", first=first)
                abort(401, "Sign in to continue.")
        if request.headers.get("X-Daycraft", str(g.user["id"])) != str(g.user["id"]):
            abort(401, "The active account changed. Refresh this page.")
        g.database = account_file(primary, g.user["id"])
        g.zone = ZoneInfo(g.user["timezone"])
        g.day = app.config["NOW"]().astimezone(g.zone).date().isoformat()

    def start_session(db, uid):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute("DELETE FROM sessions WHERE expires<=? OR token=?", (now, g.token))
        db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), uid, now + LIFETIME))
        response = jsonify(ok=True)
        response.set_cookie(
            "dc_session",
            token,
            httponly=True,
            secure=request.is_secure,
            samesite="Lax",
            max_age=LIFETIME,
        )
        return response

    @app.post("/api/signup")
    def signup():
        body = request.get_json()
        if not isinstance(body, dict):
            abort(400)
        name, password = credentials(body)
        code = text_field(body.get("code"), "Setup or invitation code", 128)
        with storage.connect(primary) as db:
            db.execute("BEGIN IMMEDIATE")
            first = not db.execute("SELECT 1 FROM accounts").fetchone()
            if first:
                if not setup.exists() or digest(code) != digest(setup.read_text().strip()):
                    abort(403, "Invalid setup code.")
            elif not db.execute(
                "DELETE FROM invitations WHERE token=? AND expires>?", (digest(code), time.time())
            ).rowcount:
                abort(403, "This invitation is invalid or has expired.")
            if db.execute("SELECT 1 FROM accounts WHERE username=?", (name,)).fetchone():
                abort(409, "That username is taken.")
            uid = db.execute(
                "INSERT INTO accounts(username,password,timezone) VALUES (?,?,?)",
                (name, generate_password_hash(password), app.config["TIMEZONE"]),
            ).lastrowid
            if not first:
                storage.initialize(account_file(primary, uid))
            response = start_session(db, uid)
        if first:
            setup.unlink(missing_ok=True)
        return response

    @app.post("/api/login")
    def login():
        body = request.get_json()
        if not isinstance(body, dict):
            abort(400)
        name, password = credentials(body)
        with storage.connect(primary) as db:
            row = db.execute("SELECT id,password FROM accounts WHERE username=?", (name,)).fetchone()
            if not row or not check_password_hash(row["password"], password):
                abort(401, "Incorrect username or password.")
            return start_session(db, row["id"])

    @app.post("/api/logout")
    def logout():
        with storage.connect(primary) as db:
            db.execute("DELETE FROM sessions WHERE token=?", (g.token,))
        response = jsonify(ok=True)
        response.delete_cookie("dc_session")
        return response

    @app.post("/api/invite")
    def invite():
        if g.user["id"] != 1:
            abort(403)
        code = secrets.token_urlsafe(24)
        with storage.connect(primary) as db:
            db.execute("DELETE FROM invitations WHERE expires<=?", (time.time(),))
            db.execute("INSERT INTO invitations VALUES(?,?)", (digest(code), int(time.time()) + 86400))
        return {"code": code}

    @app.put("/api/profile")
    def profile():
        body, photo = form_with_image()
        name = text_field(body.get("username"), "Username", 60)
        zone = text_field(body.get("timezone"), "Timezone", 80)
        try:
            ZoneInfo(zone)
        except (KeyError, ValueError):
            raise InvalidInput("Choose a valid IANA timezone.")
        uid = g.user["id"]
        with storage.connect(primary) as db:
            if photo is not None and uid != 1:
                db.execute("ATTACH DATABASE ? AS planner", (str(g.database),))
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM accounts WHERE username=? AND id!=?", (name, uid)).fetchone():
                abort(409, "That username is taken.")
            if body.get("password"):
                _, password = credentials(body)
                old = db.execute("SELECT password FROM accounts WHERE id=?", (uid,)).fetchone()[0]
                if not check_password_hash(old, str(body.get("current", ""))):
                    abort(403, "Current password is incorrect.")
                db.execute(
                    "UPDATE accounts SET password=? WHERE id=?", (generate_password_hash(password), uid)
                )
                db.execute("DELETE FROM sessions WHERE user_id=? AND token!=?", (uid, g.token))
                db.execute("DELETE FROM devices WHERE owner=?", (uid,))
                db.execute("DELETE FROM pairing WHERE owner=?", (uid,))
            db.execute("UPDATE accounts SET username=?,timezone=? WHERE id=?", (name, zone, uid))
            if photo is not None:
                table = "main.avatar" if uid == 1 else "planner.avatar"
                db.execute(f"INSERT OR REPLACE INTO {table} VALUES(1,?)", (photo,))
        return {"ok": True}
