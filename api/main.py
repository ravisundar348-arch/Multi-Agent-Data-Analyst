import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from agents.engine import METRICS, Plan, ask, connection
from api import portal
from database.dataset import ROOT

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
sessions = {}
lock = threading.RLock()
slots = threading.BoundedSemaphore(2)


class Query(BaseModel):
    question: str = Field(min_length=1, max_length=240)


class Rating(BaseModel):
    id: str
    rating: Literal["helpful", "incorrect"]


def session(authorization: str = Header(default="")):
    now = time.monotonic()
    with lock:
        for key in list(sessions):
            if now - sessions[key]["seen"] >= 86400:
                del sessions[key]
        if authorization not in sessions:
            raise HTTPException(401, "Session expired")
        sessions[authorization]["seen"] = now
        return sessions[authorization]


@app.post("/api/session")
def login(x_local_key: str = Header(default="")):
    key = os.getenv("LOCAL_UI_KEY", "")
    if not key or not secrets.compare_digest(key, x_local_key):
        raise HTTPException(403)
    return issue("local")


def issue(user):
    token = "Bearer " + secrets.token_urlsafe(32)
    with lock:
        sessions[token] = dict(
            user=user,
            cache={},
            seen=time.monotonic(),
            requests=[],
            reports={},
            previous=None,
        )
    return {"token": token}


@app.delete("/api/session")
def logout(authorization: str = Header(default="")):
    with lock:
        sessions.pop(authorization, None)
    return {}


@app.get("/api/health")
def health():
    return {"alive": True}


@app.post("/api/reset")
def reset(s=Depends(session)):
    with lock:
        s["previous"] = None
        s["reports"].clear()
        s["cache"].clear()
    return {"reset": True}


def audit(r, rating=None):
    fields = {k: r.get(k) for k in ("id", "status", "tier", "checks", "ms", "provider")}
    fields.update(
        rating=rating, fingerprint=hashlib.sha256(r.get("sql", "").encode()).hexdigest()
    )
    with lock, (ROOT / "audit.jsonl").open("a", encoding="utf8") as f:
        f.write(json.dumps(fields) + "\n")


@app.post("/api/chat")
def chat(body: Query, s=Depends(session)):
    now = time.monotonic()
    with lock:
        s["requests"] = [t for t in s["requests"] if now - t < 60]
        if len(s["requests"]) >= 10 or not slots.acquire(False):
            raise HTTPException(429, "Pause briefly and try again.")
        s["requests"].append(now)
    try:
        r = ask(body.question, s["previous"], cloud=True, cache=s["cache"])
        r.update(id=secrets.token_hex(12), ms=round((time.monotonic() - now) * 1000))
        with lock:
            if not any(x is s for x in sessions.values()):
                raise HTTPException(401, "Session revoked")
            if r["status"].startswith("VERIFIED"):
                s["previous"] = Plan(**r["plan"])
            reports = s["reports"]
            reports[r["id"]] = r
            if len(reports) > 30:
                del reports[next(iter(reports))]
            audit(r)
        return r
    finally:
        slots.release()


@app.get("/api/query/{id}")
def result(id: str, s=Depends(session)):
    if id not in s["reports"]:
        raise HTTPException(404)
    return s["reports"][id]


@app.get("/api/history")
def history(s=Depends(session)):
    with lock:
        return [
            {"id": r["id"], "status": r["status"], "plan": r.get("plan")}
            for r in s["reports"].values()
        ]


@app.post("/api/feedback")
def feedback(body: Rating, s=Depends(session)):
    audit(result(body.id, s), body.rating)
    return {"saved": True}


@app.get("/api/report/{id}", response_class=PlainTextResponse)
def report(id: str, s=Depends(session)):
    r = result(id, s)
    clean = lambda x: re.sub(r"[^a-zA-Z0-9 .,•_+%:/()-]", " ", str(x))
    lines = [
        "# Analyst report",
        r["status"],
        clean(r["answer"]),
        clean(r.get("source", "")),
        r.get("snapshot", ""),
    ]
    lines.extend(clean(n) for n in r.get("notes", []))
    for f in r.get("facts", []):
        lines.append("- " + clean(f"{f['id']} {f['label']} {f['value']} {f['unit']}"))
    if "sql" in r:
        for d in r.get("changes", []):
            lines.append(
                clean(
                    f"{d['group']} ({d['before']} to {d['after']}): {d['delta']} {d['unit']}"
                )
            )
        for scope in r.get("scopes", [r["params"]]):
            lines.append(
                "Purchase dates "
                + " through ".join(scope[:2])
                + (" in " + scope[2] if len(scope) > 2 else "")
            )
        lines.extend(["", " ```sql", r["sql"], "```"])
    return "\n\n".join(lines)


@app.get("/api/schema")
def schema(s=Depends(session)):
    with connection(time.monotonic() + 30) as c:
        summary = c.execute(
            "SELECT COUNT(DISTINCT person),SUM(CASE WHEN status='delivered' THEN 1 ELSE 0 END) FROM v_orders"
        ).fetchone()
        monthly = c.execute(
            "SELECT substr(purchased,1,7), SUM(cents) FROM v_items WHERE status='delivered' GROUP BY 1 ORDER BY 1"
        ).fetchall()
        snap = c.execute(
            "SELECT digest,source,first_day,last_day FROM snapshot"
        ).fetchone()
        counts = {
            "orders": c.execute("SELECT COUNT(1) FROM v_orders").fetchone()[0],
            "items": c.execute("SELECT COUNT(1) FROM v_items").fetchone()[0],
        }
    return dict(
        counts=counts,
        user=s["user"],
        people=summary[0],
        delivered=summary[1],
        monthly=[[k, float(v) / 100] for k, v in monthly],
        metrics={m: v[-1] for m, v in METRICS.items()},
        snapshot=snap,
        cloud=bool(os.getenv("OPENROUTER_API_KEY")),
    )


@app.get("/api/evaluation")
def evaluation(s=Depends(session)):
    results_dir = Path(__file__).resolve().parents[1] / "evaluation"
    path = results_dir / "dev_results.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    real = results_dir / "real_results.json"
    if real.exists():
        result["real"] = json.loads(real.read_text())
    return result


portal.install(app, session, result, issue, lambda: ROOT, lock)
