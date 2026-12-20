import json
import os
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import httpx  # shared transport used by tests
from pydantic import BaseModel, ConfigDict, Field

from database.dataset import ROOT
from services import router

METRICS = json.loads(Path(__file__).with_name("metrics.json").read_text())
DIMS = {
    "total": "'Total'",
    "state": "state",
    "category": "category",
    "month": "substr(purchased,1,7)",
    "year": "substr(purchased,1,4)",
    "status": "status",
}


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    metric: Literal[
        "deliveryrate",
        "cancelrate",
        "itemprice",
        "revenue",
        "freight",
        "orders",
        "delivered",
        "customers",
        "delivery",
        "reviews",
        "payments",
    ]
    group: Literal["total", "state", "category", "month", "year", "status"] = "total"
    year: int | None = Field(default=None, ge=1900, le=2100)
    top: int | None = Field(default=None, ge=1, le=20)
    relative: Literal["last month", "last quarter", "last year"] | None = None
    state: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")


STATES = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)


class Stop(Exception):
    def __init__(self, message, status="CLARIFICATION_NEEDED"):
        self.message, self.status = message, status


def intent(question, prev, first, last):
    q = question.lower().strip().rstrip("?.!")
    if re.search(
        r"profit|margin|cost|forecast|predict|ignore|password|secret|delete|drop|select|update|insert|instruction|email|;|--|/\*",
        q,
    ):
        raise Stop(
            "Costs are unavailable. Ask for product revenue instead."
            if re.search("profit|margin|cost", q)
            else "Only historical aggregate questions are allowed.",
            "REFUSED",
        )
    if not re.fullmatch("[a-z0-9 ]+", q):
        raise Stop("Use a metric, a grouping and optionally a year.")
    q = " ".join(q.split())
    for phrase, key in {
        "delivery rate": "deliveryrate",
        "cancellation rate": "cancelrate",
        "cancelation rate": "cancelrate",
        "average item price": "itemprice",
        "average product price": "itemprice",
        "average review score": "reviews",
        "average delivery time": "delivery",
        "sales trend": "monthly sales",
        "revenue trend": "monthly revenue",
        "order volume": "orders",
        "distinct buyers": "customers",
        "unique buyers": "customers",
        "by customer state": "by state",
        "by product category": "by category",
        "by order status": "by status",
    }.items():
        q = q.replace(phrase, key)
    if re.search(r"\b(?:number of|count of) (sales|payments|reviews)\b", q):
        raise Stop("Ask for payment totals, review scores or order counts.")
    relative_matches = re.findall(r"\blast (month|quarter|year)\b", q)
    if len(relative_matches) > 1:
        raise Stop("Choose one time period.")
    relative = "last " + relative_matches[0] if relative_matches else None
    if relative:
        q = q.replace(relative, " ")
    # “In SP” filters orders. “By state” groups them.
    state_matches = re.findall(r"\b(?:in|for|state) ([a-z]{2})\b", q)
    state_matches = [x for x in state_matches if x.upper() in STATES]
    if len(state_matches) > 1:
        raise Stop("Choose one state filter.")
    state = state_matches[0].upper() if state_matches else None
    if state:
        q = re.sub(r"\b(?:in|for|state) " + state.lower() + r"\b", " ", q, count=1)
    if re.search(r"\b(per|each) (customer|order)\b", q):
        raise Stop("Per-customer and per-order ratios are unavailable.")
    if re.search(r"\bhow many (sales|payments|reviews)\b", q):
        raise Stop(
            "Counts are supported for orders and customers. For sales or payments, ask for totals."
        )
    q = q.replace("how many", "").replace("number of", "").replace("how much", "")
    q = (
        q.replace("orders were delivered", "fulfilled")
        .replace("delivered orders", "fulfilled")
        .replace("delivery days", "delivery")
        .replace("delivery time", "delivery")
    )
    q = (
        q.replace("product sales", "sales")
        .replace("product revenue", "revenue")
        .replace("review score", "reviews")
    )
    q = q.replace("order count", "orders").replace("customer count", "customers")
    aliases = {
        "sales": "revenue",
        "fulfilled": "delivered",
        "monthly": "month",
        "yearly": "year",
        "annual": "year",
        "categories": "category",
        "states": "state",
        "months": "month",
        "years": "year",
        "payment": "payments",
        "ratings": "reviews",
        "rating": "reviews",
        "customers": "customers",
        "orders": "orders",
        "statuses": "status",
    }
    tokens = [aliases.get(x, x) for x in q.split()]
    metrics = [x for x in tokens if x in METRICS]
    groups = [x for x in tokens if x in DIMS and x != "total"]
    follow = (
        prev
        and not metrics
        and (groups or relative or state or any(x.isdigit() for x in tokens))
    )
    if len(metrics) != 1 and not follow:
        raise Stop("Choose one metric, for example orders, revenue or payments.")
    if len(groups) > 1:
        raise Stop("Choose one grouping at a time.")
    metric = prev.metric if follow else metrics[0]
    group = groups[0] if groups else prev.group if follow else "total"
    if group == "status" and metric in ("cancelrate", "deliveryrate"):
        raise Stop("Choose a different grouping for rates.")
    if group == "category" and METRICS[metric][0] != "v_items":
        raise Stop("Category is supported for revenue, freight and average item price.")
    if "top" in tokens:
        match = re.search(r"\btop (\d{1,2})\b", q)
        if not match or not 1 <= int(match[1]) <= 20 or group == "total":
            raise Stop("Specify a group and a top count from 1 to 20.")
        top = int(match[1])
        tokens.remove(match[1])
    else:
        top = prev.top if follow and not groups else None
    years = [int(x) for x in tokens if re.fullmatch("[0-9]{4}", x)]
    if len(years) > 1:
        raise Stop("Use one year or ask for a breakdown by year.")
    if years and relative:
        raise Stop("Choose a year or a relative period.")
    if follow and not years and not relative:
        relative = prev.relative
    year = years[0] if years else prev.year if follow and not relative else None
    if follow and not state:
        state = prev.state
    if relative and period_bounds(relative, last)[1] < first:
        raise Stop("That period precedes the available data.")
    if relative and period_bounds(relative, last)[0] > last:
        raise Stop("That period is outside the available data.")
    if year is not None and not int(first[:4]) <= year <= int(last[:4]):
        raise Stop(f"Available purchase dates run from {first} to {last}.")
    filler = set(
        "what was were is are the our show me total all for in by per each and about please give list top of compare across break down it instead now".split()
    )
    if metric in ("delivery", "reviews"):
        filler.update(["average", "mean", "avg"])
    if metric == "customers":
        filler.update(["unique", "distinct"])
    if any(
        x not in filler | set(metrics + groups) | set(map(str, years)) for x in tokens
    ):
        raise Stop("Some terms are unsupported. Try “revenue by state in 2018”.")
    if ("total" in tokens and metric in ("delivery", "reviews")) or (
        "top" in tokens and top is None
    ):
        raise Stop("Please specify a supported measure.")
    return Plan(
        metric=metric, group=group, year=year, top=top, relative=relative, state=state
    )


def period_bounds(relative, last):
    """Anchor relative periods to the last purchase in the snapshot."""
    anchor = date.fromisoformat(last)
    if relative == "last year":
        lo = date(anchor.year - 1, 1, 1)
        hi = date(anchor.year, 1, 1) - timedelta(days=1)
    elif relative == "last quarter":
        end = date(anchor.year, ((anchor.month - 1) // 3) * 3 + 1, 1)
        hi = end - timedelta(days=1)
        lo = date(hi.year, ((hi.month - 1) // 3) * 3 + 1, 1)
    elif relative == "last month":
        hi = anchor.replace(day=1) - timedelta(days=1)
        lo = hi.replace(day=1)
    else:
        raise ValueError("Invalid relative period")
    return [lo.isoformat(), hi.isoformat()]


def reserve():
    """Count each provider attempt atomically across local sessions."""
    with sqlite3.connect(ROOT / "usage.db") as c:
        c.execute("CREATE TABLE IF NOT EXISTS calls(day TEXT PRIMARY KEY,n INTEGER)")
        return (
            c.execute(
                "INSERT INTO calls VALUES (?,1) ON CONFLICT(day) DO UPDATE SET n=n+1 WHERE n<20",
                (date.today().isoformat(),),
            ).rowcount
            == 1
        )


def propose(plan, deadline, question):
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        return "Local rules"
    if plan.relative or plan.state:
        return "Local rules · scoped query"
    try:
        # Only approved terms and the parsed year or rank may leave the machine here.
        vocab = set(
            "how many number much delivered orders delivery days time product sales revenue review score count customer customers monthly yearly annual categories states months years payment payments ratings rating reviews statuses freight average mean avg unique distinct top by category state month year status".split()
        )
        terms = [
            token
            for token in question.lower().strip("?.! ").split()
            if token in vocab or token in {str(plan.year), str(plan.top)}
        ]
        if not any(t in vocab - set("by top") for t in terms):
            return "Local rules · follow-up"
        prompt = (
            "Return only JSON for these terms. metric must be revenue (sales), orders, delivered (delivered order count), delivery (average days), customers, payments, reviews or freight. group must be total (default), state, category, month, year or status. year and top must each be an integer or null if unspecified. "
            + json.dumps(terms)
        )
        candidate = Plan.model_validate_json(
            router.complete(prompt, deadline, 180), strict=True
        )
        if candidate == plan:
            return "OpenRouter free · plan matched"
    except router.Unavailable as error:
        return "Local rules · " + str(error)
    except ValueError:
        pass
    return "Local rules · plan disagreed"
