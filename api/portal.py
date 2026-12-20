"""Local account and download support for the single-machine application."""

import sqlite3
import time
from collections import deque
from contextlib import closing
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from services.reports import csv_file, pdf_file


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,32}$")
    password: str = Field(min_length=10, max_length=128)


def install(app, session, result, issue, root, lock):
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )
    attempts = deque()
    hasher = PasswordHasher()

    @app.middleware("http")
    async def protect(request, call_next):
        resp = await call_next(request)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.post("/api/account/{mode}")
    def account(mode: str, body: Credentials):
        if mode not in ("login", "register"):
            raise HTTPException(404)
        user = body.username.lower()
        with lock:
            now = time.monotonic()
            while attempts and attempts[0] < now - 60:
                attempts.popleft()
            if len(attempts) >= 12:
                raise HTTPException(429, "Wait a minute before signing in.")
            attempts.append(now)
        with closing(sqlite3.connect(root() / "accounts.sqlite")) as c, c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, digest TEXT NOT NULL)"
            )
            if mode == "register":
                try:
                    c.execute(
                        "INSERT INTO users VALUES (?,?)",
                        (user, hasher.hash(body.password)),
                    )
                except sqlite3.IntegrityError:
                    raise HTTPException(409, "Choose another username.")
            else:
                row = c.execute(
                    "SELECT digest FROM users WHERE name=?", (user,)
                ).fetchone()
                try:
                    if not row or not hasher.verify(row[0], body.password):
                        raise HTTPException(401, "Incorrect login.")
                except VerificationError:
                    raise HTTPException(401, "Incorrect login.")
        return issue(user)

    @app.get("/api/export/{id}/{kind}")
    def export(id: str, kind: str, s=Depends(session)):
        r = result(id, s)
        if kind not in ("pdf", "csv") or not r["status"].startswith("VERIFIED"):
            raise HTTPException(404)
        return Response(
            pdf_file(r) if kind == "pdf" else csv_file(r),
            media_type="application/pdf" if kind == "pdf" else "text/csv",
            headers={"Content-Disposition": f'attachment; filename="lume-{id}.{kind}"'},
        )

    app.mount(
        "/",
        StaticFiles(
            directory=Path(__file__).resolve().parents[1] / "frontend" / "public",
            html=True,
        ),
        name="portal",
    )
