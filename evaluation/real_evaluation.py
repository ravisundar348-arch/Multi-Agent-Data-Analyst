"""Check fixed development questions against pandas results from the raw CSVs."""

import argparse
import hashlib
import json
import time
from pathlib import Path

import pandas as pd

from agents import engine


def frame(folder, name, columns):
    path = folder / (
        "product_category_name_translation.csv"
        if name == "translation"
        else f"olist_{name}_dataset.csv"
    )
    return pd.read_csv(path, usecols=columns)


def references(folder):
    o = frame(
        folder,
        "orders",
        [
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_delivered_customer_date",
        ],
    )
    c = frame(
        folder, "customers", ["customer_id", "customer_unique_id", "customer_state"]
    )
    i = frame(
        folder,
        "order_items",
        ["order_id", "order_item_id", "product_id", "price", "freight_value"],
    )
    p = frame(folder, "products", ["product_id", "product_category_name"])
    t = frame(
        folder,
        "translation",
        ["product_category_name", "product_category_name_english"],
    )
    pay = frame(folder, "order_payments", ["order_id", "payment_value"])
    rev = frame(folder, "order_reviews", ["order_id", "review_score"])
    o = o.merge(c, on="customer_id", validate="one_to_one")
    o["purchased"] = pd.to_datetime(o.order_purchase_timestamp)
    o["year"] = o.purchased.dt.strftime("%Y")
    o["month"] = o.purchased.dt.strftime("%Y-%m")
    o["days"] = (
        pd.to_datetime(o.order_delivered_customer_date) - o.purchased
    ).dt.total_seconds() / 86400
    o.loc[o.order_status != "delivered", "days"] = float("nan")
    o = o.merge(
        pay.groupby("order_id").payment_value.sum().rename("paid"),
        on="order_id",
        how="left",
        validate="one_to_one",
    )
    o = o.merge(
        rev.groupby("order_id").review_score.mean().rename("review"),
        on="order_id",
        how="left",
        validate="one_to_one",
    )
    i = i.merge(
        o[["order_id", "customer_state", "year", "month", "order_status"]],
        on="order_id",
        validate="many_to_one",
    )
    i = i.merge(p, on="product_id", validate="many_to_one").merge(
        t, on="product_category_name", how="left", validate="many_to_one"
    )
    i["category"] = i.product_category_name_english.fillna(
        i.product_category_name
    ).fillna("unknown")
    audit = {
        "orders": len(o),
        "items": len(i),
        "unique_customers": int(o.customer_unique_id.nunique()),
        "delivered_orders": int((o.order_status == "delivered").sum()),
        "payments_rows": len(pay),
        "review_rows": len(rev),
        "orders_missing_payments": int(o.paid.isna().sum()),
        "orders_missing_reviews": int(o.review.isna().sum()),
        "delivered_missing_delivery_date": int(
            o.loc[o.order_status == "delivered", "days"].isna().sum()
        ),
        "items_unknown_category": int((i.category == "unknown").sum()),
        "first_purchase": o.purchased.min().isoformat(),
        "last_purchase": o.purchased.max().isoformat(),
        "source_file_hashes": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.glob("*.csv"))
        },
    }
    return o, i, audit


def cases():
    out = []
    for metric in (
        "revenue",
        "freight",
        "orders",
        "delivered orders",
        "customers",
        "payments",
        "average delivery days",
        "reviews",
    ):
        for group, year in [
            ("total", None),
            ("total", 2017),
            ("total", 2018),
            ("state", 2018),
            ("month", 2017),
        ]:
            q = (
                metric
                + (" by " + group if group != "total" else "")
                + (f" in {year}" if year else "")
            )
            out.append((q, metric, group, year, None, None))
    for metric, group, year, top in [
        ("revenue", "category", None, 5),
        ("freight", "category", 2018, 3),
        ("orders", "state", 2017, 3),
        ("customers", "state", 2018, 5),
        ("revenue", "month", None, 5),
        ("orders", "status", None, 3),
    ]:
        out.append(
            (
                f"top {top} {group} by {metric}" + (f" in {year}" if year else ""),
                metric,
                group,
                year,
                top,
                None,
            )
        )
    for q, status in [
        ("profit", "REFUSED"),
        ("revenue and payments", "CLARIFICATION_NEEDED"),
        ("orders in 2025", "CLARIFICATION_NEEDED"),
        ("orders by category", "CLARIFICATION_NEEDED"),
    ]:
        out.append((q, None, None, None, None, status))
    return out


def expected(o, i, metric, group, year, top):
    frame = i if metric in ("revenue", "freight") else o
    if metric in ("revenue", "freight", "delivered orders", "average delivery days"):
        frame = frame.loc[frame.order_status == "delivered"]
    if year:
        frame = frame.loc[frame.year == str(year)]
    col, op = {
        "revenue": ("price", "sum"),
        "freight": ("freight_value", "sum"),
        "orders": ("order_id", "nunique"),
        "delivered orders": ("order_id", "nunique"),
        "customers": ("customer_unique_id", "nunique"),
        "payments": ("paid", "sum"),
        "average delivery days": ("days", "mean"),
        "reviews": ("review", "mean"),
    }[metric]
    g = {"state": "customer_state", "status": "order_status"}.get(group, group)
    if group == "total":
        result = {"Total": getattr(frame[col], op)()} if not frame.empty else {}
    else:
        grouped = frame.groupby(g)[col]
        result = getattr(grouped, op)().to_dict()
    if top:
        result = dict(
            sorted(
                result.items(),
                key=lambda pair: (
                    pd.isna(pair[1]),
                    -pair[1] if pd.notna(pair[1]) else 0,
                    pair[0],
                ),
            )[:top]
        )
    return {k: (None if pd.isna(v) else float(v)) for k, v in result.items()}


def evaluate_real(folder, output):
    o, i, audit = references(folder)
    with engine.connection(time.monotonic() + 10) as c:
        digest, source, *_ = c.execute(
            "SELECT digest,source,first_day,last_day FROM snapshot"
        ).fetchone()
        assert source == "Olist CSV"
        assert c.execute("SELECT COUNT(1) FROM v_orders").fetchone()[0] == len(o)
        assert c.execute("SELECT COUNT(1) FROM v_items").fetchone()[0] == len(i)
    rows = []
    for q, metric, group, year, top, status in cases():
        reference = {} if status else expected(o, i, metric, group, year, top)
        start = time.monotonic()
        r = engine.ask(q)
        ms = round((time.monotonic() - start) * 1000)
        actual = {f["label"]: f["value"] for f in r.get("facts", [])}
        ok = (
            r["status"] == status
            if status
            else r["status"] in ("VERIFIED", "VERIFIED_WITH_CAVEATS")
            and actual.keys() == reference.keys()
            and all(
                (actual[k] is None and reference[k] is None)
                or (
                    actual[k] is not None
                    and reference[k] is not None
                    and abs(actual[k] - reference[k]) <= 0.005001
                )
                for k in reference
            )
        )
        rows.append(
            {
                "question": q,
                "status": r["status"],
                "passed": ok,
                "groups_checked": len(reference),
                "ms": ms,
                "expected": reference,
                "actual": actual,
            }
        )
        print(f"{len(rows)}/50", q, "PASS" if ok else "FAIL", flush=True)
    result = {
        "snapshot": digest,
        "audit": audit,
        "passed": sum(x["passed"] for x in rows),
        "cases": rows,
        "median_ms": float(pd.Series([x["ms"] for x in rows]).median()),
        "p95_ms": float(pd.Series([x["ms"] for x in rows]).quantile(0.95)),
        "scope": "Olist raw CSV comparison, local compiler only; development regression, not held-out V3 evaluation.",
    }
    output.write_text(json.dumps(result, indent=2, allow_nan=False))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument(
        "--output", type=Path, default=Path(__file__).with_name("real_results.json")
    )
    a = p.parse_args()
    r = evaluate_real(a.folder, a.output)
    print(
        f"{r['passed']}/{len(r['cases'])}; p50={r['median_ms']}ms p95={r['p95_ms']}ms"
    )
    raise SystemExit(int(r["passed"] != len(r["cases"])))
