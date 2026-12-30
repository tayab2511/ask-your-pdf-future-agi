"""Access control and persistent usage limits for the single-replica demo."""
from contextlib import closing
from hashlib import sha256
import hmac
from pathlib import Path
import secrets
import sqlite3
from threading import BoundedSemaphore
from time import time

from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from src.core.store import document_owner


COOKIE = "__Host-rag"
SESSION_SECONDS = 8 * 3600


def install_demo(app, settings, data: Path, ui: Path):
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    database = data / "demo.sqlite3"
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, expires INTEGER);
            CREATE TABLE IF NOT EXISTS usage (
                key TEXT, bucket INTEGER, expires INTEGER, count INTEGER,
                PRIMARY KEY (key, bucket)
            );
        """)
    signing_key = hmac.digest(settings.secret.encode(), settings.password.encode(), "sha256")
    upload_slots = BoundedSemaphore(settings.uploads)
    answer_slots = BoundedSemaphore(settings.answers)

    def session(request):
        cookie = request.cookies.get(COOKIE, "")
        identifier, separator, signature = cookie.partition(".")
        if not separator or len(identifier) != 32 or len(signature) != 64:
            return None
        if not hmac.compare_digest(signature.encode(), sign(identifier).encode()):
            return None
        with closing(sqlite3.connect(database)) as db:
            exists = db.execute("SELECT 1 FROM sessions WHERE id=? AND expires>?",
                                (identifier, int(time()))).fetchone()
        return identifier if exists else None

    def sign(identifier):
        return hmac.digest(signing_key, identifier.encode(), "sha256").hex()

    def charge(*limits):
        now = int(time())
        with closing(sqlite3.connect(database, timeout=2)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM usage WHERE expires<=?", (now,))
            rows = [(name, now // window, (now // window + 1) * window, cap)
                    for name, window, cap in limits]
            for name, bucket, _, cap in rows:
                row = db.execute("SELECT count FROM usage WHERE key=? AND bucket=?",
                                 (name, bucket)).fetchone()
                if row and row[0] >= cap:
                    return False
            for name, bucket, expiry, _ in rows:
                db.execute("""INSERT INTO usage VALUES (?, ?, ?, 1)
                              ON CONFLICT(key, bucket) DO UPDATE SET count=count+1""",
                           (name, bucket, expiry))
        return True

    @app.get("/login", include_in_schema=False)
    def login_page():
        return FileResponse(ui / "login.html")

    @app.post("/login", include_in_schema=False)
    async def login(request: Request):
        if not charge(("login", 60, 20)):
            return JSONResponse({"detail": "Too many login attempts. Try again shortly."}, 429)
        async with request.form(max_files=0, max_fields=1) as form:
            supplied = form.get("password", "")
        if not isinstance(supplied, str) or not hmac.compare_digest(
            sha256(supplied.encode()).digest(), sha256(settings.password.encode()).digest()
        ):
            return RedirectResponse("/login?invalid=1", 303)
        identifier = secrets.token_hex(16)
        now = int(time())
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?)", (identifier, now + SESSION_SECONDS))
        response = RedirectResponse("/", 303)
        response.set_cookie(COOKIE, f"{identifier}.{sign(identifier)}", max_age=SESSION_SECONDS,
                            secure=True, httponly=True, samesite="strict", path="/")
        return response

    @app.post("/logout", include_in_schema=False)
    def logout(request: Request):
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("DELETE FROM sessions WHERE id=?", (request.state.owner,))
        response = RedirectResponse("/login", 303)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
        return response

    @app.middleware("http")
    async def protect(request, call_next):
        path = request.url.path
        host = request.headers.get("host", "").lower()
        method = request.method
        if host == "healthcheck.railway.app" and path == "/api/health" and method == "GET":
            return await call_next(request)
        if host not in settings.hosts:
            return JSONResponse({"detail": "Invalid host."}, 400)
        if method not in {"GET", "HEAD"} and request.headers.get("origin") != f"https://{host}":
            return JSONResponse({"detail": "Cross-origin changes are disabled."}, 403)

        upload = method == "POST" and path == "/api/documents"
        question = method == "POST" and path.startswith("/api/documents/") and path.endswith("/questions")
        if method == "POST":
            length = request.headers.get("content-length", "")
            limit = settings.upload_mb * 1024**2 + 65536 if upload else 16384
            if not length.isascii() or not length.isdecimal() or len(length) > 10:
                return JSONResponse({"detail": "A valid content length is required."}, 411)
            if int(length) > limit:
                return JSONResponse({"detail": "Request body exceeds the configured limit."}, 413)

        public = (path, method) in {("/api/health", "GET"), ("/login", "GET"), ("/login", "POST")}
        if public or (path.startswith("/static/") and method in {"GET", "HEAD"}):
            return await call_next(request)
        owner = session(request)
        if owner is None:
            if path in {"/", "/ask"} and method == "GET":
                return RedirectResponse("/login", 303)
            return JSONResponse({"detail": "Sign in to use the demo."}, 401)
        slots = upload_slots if upload else answer_slots if question else None
        if slots is not None and not slots.acquire(blocking=False):
            return JSONResponse({"detail": "The demo is busy. Try again shortly."}, 429)
        token = document_owner.set(owner)
        try:
            limits = [(owner + ":minute", 60, settings.requests_minute)]
            if question:
                limits.extend([(owner + ":day", 86400, settings.questions_day),
                               ("questions:global", 86400, settings.global_questions_day)])
            if not charge(*limits):
                return JSONResponse({"detail": "Demo usage limit reached."}, 429)
            request.state.owner = owner
            return await call_next(request)
        finally:
            document_owner.reset(token)
            if slots is not None:
                slots.release()
