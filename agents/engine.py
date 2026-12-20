import copy
import hashlib
import json
import os
import sqlite3
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, TypedDict

import sqlglot
from langgraph.graph import END, START, StateGraph
from sqlglot import exp

from agents import comparison, constrained
from agents.planner import (
    DIMS,
    METRICS,
    STATES,
    Plan,
    Stop,
    intent,
    period_bounds,
    propose,
)
from database import dataset


class State(TypedDict, total=False):
    question: str
    previous: Plan | None
    plan: Plan
    deadline: float
    cloud: bool
    provider: str
    snapshot: tuple
    sql: str
    params: list
    rows: list
    checks: list
    result: dict
    con: Any
    retries: int
    repairs: list


def budget(s):
    remaining = s["deadline"] - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


@contextmanager
def connection(deadline):
    dsn = os.getenv("READER_DSN")
    if dsn:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=4) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            c.execute("SET LOCAL search_path = pg_catalog, public")
            c.execute("SET LOCAL statement_timeout = '15s'")
            if c.execute("SELECT current_user").fetchone()[0] != "analyst_reader":
                raise PermissionError
            yield c
    else:
        c = sqlite3.connect(dataset.DB.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            c.execute("PRAGMA query_only=ON")
            c.execute("PRAGMA mmap_size=67108864")
            c.execute("BEGIN")
            c.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            yield c
        finally:
            c.close()


def bounds(plan, snapshot):
    if plan.relative:
        return period_bounds(plan.relative, snapshot[3])
    return (
        [f"{plan.year}-01-01", f"{plan.year}-12-31"]
        if plan.year
        else list(snapshot[2:])
    )


def compile_plan(plan, snapshot):
    view, column, operation, _unit, delivered_only, _ = METRICS[plan.metric]
    aggregate = (
        f"COUNT(DISTINCT {column})"
        if operation == "count"
        else f"{operation.upper()}({column})"
    )
    if operation == "rate":
        aggregate = f"AVG(CASE WHEN status = '{constrained.DERIVED[plan.metric]}' THEN 100.0 ELSE 0.0 END)"
    dimension = DIMS[plan.group]
    where = "purchased BETWEEN ? AND ?" + (
        " AND status = 'delivered'" if delivered_only else ""
    )
    params = bounds(plan, snapshot)
    if plan.state:
        if plan.state not in STATES:
            raise ValueError("Unknown state")
        where += " AND state = ?"
        params.append(plan.state)
    if plan.group == "category" and view != "v_items":
        raise ValueError("Invalid dimension")
    group_clause = " GROUP BY 1" if plan.group != "total" else ""
    return (
        f"SELECT {dimension} AS label, {aggregate} AS amount, COUNT(1) AS grain, COUNT({column}) AS present FROM {view} WHERE {where}{group_clause} LIMIT 1000",
        params,
    )


def validate(sql, plan, snapshot):
    expected, _ = compile_plan(plan, snapshot)
    trees = sqlglot.parse(sql, read="postgres")
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        raise ValueError("READ_ONLY")
    if trees[0].find(exp.Join):
        raise ValueError("FANOUT_RISK")
    # A query can use approved tables and still omit a required filter.
    if sql != expected or trees[0].find(exp.Star):
        raise ValueError("POLICY")
    return sql


def execute(s, sql, args):
    c = s["con"]
    left = budget(s)
    if isinstance(c, sqlite3.Connection):
        c.execute("EXPLAIN QUERY PLAN " + sql, args)
    else:
        sql = sql.replace("?", "%s")
        c.execute(
            f"SET LOCAL statement_timeout = {max(1, min(15000, int(left * 1000)))}"
        )
        if (
            c.execute("EXPLAIN (FORMAT JSON) " + sql, args).fetchone()[0][0]["Plan"][
                "Total Cost"
            ]
            > 2000000
        ):
            raise ValueError("TOO_EXPENSIVE")
        c.execute(
            f"SET LOCAL statement_timeout = {max(1, min(15000, int(budget(s) * 1000)))}"
        )
    return c.execute(sql, args)


def planner(s):
    budget(s)
    p = intent(s["question"], s.get("previous"), *s["snapshot"][2:])
    return {
        "plan": p,
        "provider": propose(p, s["deadline"], s["question"])
        if s.get("cloud") and p.metric not in constrained.DERIVED
        else "Local rules",
    }


def sql_agent(s):
    p = s["plan"]
    sql, args = compile_plan(p, s["snapshot"])
    provider = s["provider"]
    repairs = s.get("repairs", [])
    if p.metric in constrained.DERIVED and s.get("cloud") and not s.get("retries"):
        provider, repairs = constrained.proposal(p, sql, s["deadline"])
    validate(sql, p, s["snapshot"])
    rows = execute(s, sql, args).fetchall()
    if len(rows) >= 1000 or len(repr(rows).encode()) > 250000:
        raise ValueError("LIMIT")
    return {
        "sql": sql.replace("?", "%s")
        if not isinstance(s["con"], sqlite3.Connection)
        else sql,
        "provider": provider,
        "repairs": repairs,
        "params": args,
        "rows": rows,
    }


def amount(x, unit):
    return (
        None
        if x is None
        else float(
            (Decimal(str(x)) / (100 if unit == "BRL" else 1)).quantize(
                Decimal(".01"), rounding=ROUND_HALF_UP
            )
        )
    )


def analyst(s):
    p = s["plan"]
    unit = METRICS[p.metric][3]
    rows = [(label, amount(value, unit), n, k) for label, value, n, k in s["rows"] if n]
    rows.sort(key=lambda r: r[0])
    if p.top or p.group in ("state", "category", "status"):
        rows.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))
    return {"rows": rows}


def reconcile(s):
    """Recompute each group from individual rows using the plan's date bounds.

    Applying filters in Python lets us catch missing SQL predicates. Both
    paths share bounds(), so this check cannot detect a misread date range.
    """
    p = s["plan"]
    item = p.metric in ("revenue", "freight", "itemprice")
    cols = (
        "oid,state,purchased,status,category,cents,freight"
        if item
        else "oid,state,purchased,status,person,paid,days,score"
    )
    table = "v_items" if item else "v_orders"
    cursor = execute(s, f"SELECT {cols} FROM {table}", [])
    groups = defaultdict(list)
    lo, hi = bounds(p, s["snapshot"])
    for i, row in enumerate(cursor):
        if i % 512 == 0:
            budget(s)
        _oid, state, d, status = row[:4]
        if not lo <= d <= hi or (p.state and state != p.state):
            continue
        if (
            p.metric in ("revenue", "freight", "delivered", "delivery", "itemprice")
            and status != "delivered"
        ):
            continue
        label = {
            "total": "Total",
            "year": d[:4],
            "month": d[:7],
            "state": state,
            "category": row[4],
            "status": status,
        }[p.group]
        idx = {
            "deliveryrate": 3,
            "cancelrate": 3,
            "itemprice": 5,
            "revenue": 5,
            "freight": 6,
            "payments": 5,
            "customers": 4,
            "orders": 0,
            "delivered": 0,
            "delivery": 6,
            "reviews": 7,
        }[p.metric]
        groups[label].append(row[idx])
    expected = {}
    for label, vals in groups.items():
        valid = [v for v in vals if v is not None]
        if not valid:
            value = None
        elif p.metric in ("orders", "customers", "delivered"):
            value = len(set(valid))
        elif p.metric in ("deliveryrate", "cancelrate"):
            target = "delivered" if p.metric == "deliveryrate" else "canceled"
            value = 100 * valid.count(target) / len(valid)
        elif p.metric == "itemprice":
            value = sum(valid) / (100 * len(valid))
        elif p.metric in ("reviews", "delivery"):
            value = sum(valid) / len(valid)
        else:
            value = sum(valid) / 100
        expected[label] = (value, len(vals), len(valid))
    if len(expected) != len(s["rows"]):
        return False
    for label, value, n, k in s["rows"]:
        if label not in expected:
            return False
        ref, a, b = expected.pop(label)
        if (n, k) != (a, b) or (value is None) != (ref is None):
            return False
        # The displayed value is rounded to two decimals. Allow half a cent
        # (or its equivalent in other units) plus floating-point error.
        if value is not None and abs(value - ref) > 0.00500001:
            return False
    return not expected


def critic(s):
    budget(s)
    try:
        ok = reconcile(s)
    except TimeoutError:
        raise
    except Exception:
        ok = False
    # Keep the first mismatch visible even if the retry succeeds.
    previous = s.get("checks", [])
    return {
        "checks": previous
        + ["TEMPLATE_MATCH", "RECONCILED" if ok else "RECONCILIATION_FAILED"]
    }


def claim(f):
    number = format(f["value"], ",.0f" if f["unit"] in ("people", "orders") else ",.2f")
    names = {
        "deliveryrate": "Delivery rate",
        "cancelrate": "Cancellation rate",
        "itemprice": "Average item price",
        "revenue": "Product revenue",
        "orders": "Order count",
        "delivered": "Delivered order count",
        "reviews": "Mean review score",
        "customers": "Distinct customer count",
        "delivery": "Mean delivery time",
        "payments": "Payment total",
        "freight": "Freight",
    }
    value = (
        f"BRL {number}"
        if f["unit"] == "BRL"
        else number
        if f["unit"] in ("orders", "people")
        else f"{number} {f['unit']}"
    )
    label = "" if f["label"] == "Total" else f" in {f['label']}"
    scope = f" (customer state {f['state_filter']})" if f.get("state_filter") else ""
    return f"{names[f['metric']]}{label}{scope} was {value} for {f['period']}."


def checked(text, f):
    return text == claim(f)


def reporter(s):
    budget(s)
    p = s["plan"]
    digest, source, first, last = s["snapshot"]
    unit, _, note = METRICS[p.metric][3:]
    notes = [note, "Dates use purchase day."]
    missing = sum(n - k for _, _, n, k in s["rows"])
    caveats = []
    if p.top:
        notes.append(
            f"Showing up to {p.top} highest groups, with ties sorted by label."
        )
    if missing:
        caveats.append(f"{missing} missing observations excluded.")
    lo, hi = s["params"][:2]
    if p.relative:
        notes.append(f"Relative date resolved against latest purchase date {last}.")
    if p.state:
        notes.append(f"Customer state filter: {p.state}.")
    if (
        lo < first
        or hi > last
        or (
            not p.year
            and not p.relative
            and (first[5:] != "01-01" or last[5:] != "12-31")
        )
    ):
        caveats.append(
            f"Partial calendar coverage. Observed dates run from {first} to {last}."
        )
    if source == "Synthetic demo":
        caveats.append("Synthetic sample. These figures are fictional.")
    else:
        # A few late orders can make a partial month look like a sales collapse.
        counts = dict(
            execute(
                s, "SELECT substr(purchased,1,7),COUNT(1) FROM v_orders GROUP BY 1", []
            ).fetchall()
        )
        day = date.fromisoformat(max(lo, first)).replace(day=1)
        end = date.fromisoformat(min(hi, last)).replace(day=1)
        sparse = []
        while day <= end:
            month = day.strftime("%Y-%m")
            if counts.get(month, 0) < 100:
                sparse.append(month)
            day = date(day.year + int(day.month == 12), day.month % 12 + 1, 1)
        if sparse:
            caveats.append(
                "Sparse purchase months (fewer than 100 orders in the source): "
                + ", ".join(sparse)
                + ". Coverage may be incomplete."
            )
    period = f"{max(first, lo)} to {min(last, hi)}"
    facts = []
    for i, (label, value, n, k) in enumerate(s["rows"][: p.top]):
        facts.append(
            {
                "id": f"F{i + 1}",
                "metric": p.metric,
                "period": period,
                "label": label,
                "value": value,
                "unit": unit,
                "observations": k,
                "state_filter": p.state,
            }
        )
    ok = "RECONCILED" in s["checks"] and "RECONCILIATION_FAILED" not in s["checks"]
    if not ok:
        status, text, facts = (
            "UNVERIFIED",
            "Independent check failed. Figures withheld.",
            [],
        )
    elif not facts or all(f["value"] is None for f in facts):
        status, text = "VERIFIED_WITH_CAVEATS", "No usable observations in this period."
    else:
        status = "VERIFIED_WITH_CAVEATS" if caveats else "VERIFIED"
        headline = max(
            (f for f in facts if f["value"] is not None), key=lambda f: f["value"]
        )
        text = claim(headline)
        if not checked(text, headline):
            raise ValueError("CLAIM")
    return {
        "result": {
            "status": status,
            "answer": text,
            "facts": facts,
            "notes": notes + caveats,
            "sql": s["sql"],
            "params": s["params"],
            "snapshot": digest,
            "source": source,
            "checks": s["checks"],
            "provider": s["provider"],
            "plan": p.model_dump(),
            "tier": 2 if p.metric in constrained.DERIVED else 1,
            "repairs": s.get("repairs", []),
        }
    }


builder = StateGraph(State)
last = START
for fn in (planner, sql_agent, analyst, critic, reporter):
    builder.add_node(fn.__name__, fn)
    if last != "critic":
        builder.add_edge(last, fn.__name__)
    last = fn.__name__


def retry(s):
    budget(s)
    return {
        "retries": 1,
        "repairs": s.get("repairs", []) + ["RECOMPUTE_FROM_TRUSTED_TEMPLATE"],
    }


builder.add_node("retry", retry)
builder.add_conditional_edges(
    "critic",
    lambda s: (
        "retry"
        if "RECONCILIATION_FAILED" in s["checks"] and not s.get("retries")
        else "reporter"
    ),
)
builder.add_edge("retry", "sql_agent")
builder.add_edge(last, END)
graph = builder.compile()


SESSION_CACHE_LIMIT = 20


def _run_analysis(question, context):
    state = graph.invoke({**context, "question": question})
    budget(state)
    return state["result"]


def _compare(comparison_plan, context):
    """Run both plans in one read transaction with a shared deadline."""
    parts, labels, field = comparison_plan
    results = []
    for question, expected_plan in parts:
        result = _run_analysis(question, context)
        if result["plan"] != expected_plan.model_dump() or not result[
            "status"
        ].startswith("VERIFIED"):
            raise Stop(
                "Comparison verification failed. All figures withheld.", "UNVERIFIED"
            )
        results.append(result)
    return comparison.combine(results, labels, field)


def _cache_key(question, previous, snapshot):
    """Key on the resolved plan so follow-ups inherit the right filters."""
    plan = intent(question, previous, *snapshot[2:])
    template, parameters = compile_plan(plan, snapshot)
    validate(template, plan, snapshot)
    inputs = [
        snapshot,
        plan.model_dump(),
        template,
        parameters,
        METRICS,
        "v3.1",
        "purchase-local",
        "all-demo-rows",
    ]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def _answer(question, context, cache):
    snapshot = context["snapshot"]
    previous = context["previous"]
    pair = comparison.split(question, previous, snapshot)
    if pair:
        return _compare(pair, context)

    if cache is not None:
        key = _cache_key(question, previous, snapshot)
        cached = cache.get(key)
        if cached is not None:
            budget(context)
            return dict(copy.deepcopy(cached), cached=True)

    answer = _run_analysis(question, context)
    if cache is not None and answer["status"].startswith("VERIFIED"):
        if len(cache) >= SESSION_CACHE_LIMIT:
            cache.pop(next(iter(cache)), None)
        cache[key] = copy.deepcopy(answer)
    return dict(answer, cached=False)


def ask(question, previous=None, cloud=False, seconds=60, cache=None):
    deadline = time.monotonic() + seconds
    try:
        with connection(deadline) as database:
            snapshot = database.execute(
                "SELECT digest,source,first_day,last_day FROM snapshot"
            ).fetchone()
            context = State(
                previous=previous,
                deadline=deadline,
                cloud=cloud,
                con=database,
                snapshot=snapshot,
            )
            return _answer(question, context, cache)
    except Stop as e:
        return {"status": e.status, "answer": e.message, "tier": 3}
    except Exception:
        return {
            "status": "ERROR",
            "answer": "Analysis stopped. Check the database and time limit.",
            "tier": 0,
        }
