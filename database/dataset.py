"""Build a reporting snapshot from Olist CSVs or synthetic orders."""

import csv
import hashlib
import os
import secrets
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "private"
ROOT.mkdir(exist_ok=True, mode=0o700)
DB = ROOT / "demo.db"
TABLES = {
    "orders_raw": "oid TEXT PRIMARY KEY, person TEXT NOT NULL, state TEXT NOT NULL, purchased TEXT NOT NULL, status TEXT NOT NULL, days REAL, paid BIGINT, score REAL",
    "items_raw": "oid TEXT REFERENCES orders_raw(oid), seq INTEGER, category TEXT NOT NULL, cents BIGINT NOT NULL, freight BIGINT NOT NULL, PRIMARY KEY(oid,seq)",
    "snapshot": "digest TEXT, source TEXT, first_day TEXT, last_day TEXT",
}
VIEWS = [
    "CREATE VIEW v_orders AS SELECT oid,person,state,purchased,status,days,paid,score FROM orders_raw",
    "CREATE VIEW v_items AS SELECT o.oid,seq,state,purchased,status,category,cents,freight FROM orders_raw o JOIN items_raw i ON o.oid=i.oid",
]


def sample():
    orders, items = [], []
    for i in range(144):
        d = datetime(2017 + i // 72, 1 + i // 6 % 12, 1 + 5 * (i % 6))
        status = "canceled" if i % 11 == 0 else "delivered"
        rows = [
            (
                str(i),
                j,
                ["books", "electronics", "home", "sports", "unknown"][(i + j) % 5],
                1500 + (i * 733 + j * 91) % 22000,
                500 + 10 * i,
            )
            for j in range(1, 2 + i % 3)
        ]
        items.extend(rows)
        orders.append(
            (
                str(i),
                str(i % 103),
                ["SP", "RJ", "MG", "BA", "PR"][i % 5],
                d.date().isoformat(),
                status,
                2 + i % 12 if status == "delivered" else None,
                sum(x[3] + x[4] for x in rows),
                None if i % 10 == 0 else 1 + i % 5,
            )
        )
    return orders, items


def money(value):
    n = Decimal(value) * 100
    if not n.is_finite() or n != int(n) or n < 0:
        raise ValueError("Expected non-negative amounts in whole cents")
    return int(n)


REQUIRED = frozenset(
    [
        f"olist_{name}_dataset.csv"
        for name in (
            "customers",
            "products",
            "orders",
            "order_items",
            "order_payments",
            "order_reviews",
        )
    ]
    + ["product_category_name_translation.csv"]
)


@contextmanager
def source_folder(path):
    """Read a folder directly or copy required CSVs from a ZIP by basename."""
    if path is None or path.is_dir():
        yield path
        return
    if path.suffix.lower() != ".zip":
        raise ValueError("Provide an Olist CSV folder or ZIP archive.")
    with (
        tempfile.TemporaryDirectory(prefix="olist-import-") as temp,
        zipfile.ZipFile(path) as archive,
    ):
        folder = Path(temp)
        selected = {}
        for info in archive.infolist():
            name = info.filename.replace("\\", "/").split("/")[-1]
            if name not in REQUIRED or info.is_dir():
                continue
            if name in selected or info.file_size > 256 * 1024**2:
                raise ValueError("Duplicate or oversized CSV in archive.")
            selected[name] = info
        if set(selected) != REQUIRED:
            raise ValueError(
                "Missing required files: " + ", ".join(sorted(REQUIRED - set(selected)))
            )
        for name, info in selected.items():
            with archive.open(info) as src, (folder / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)
        yield folder


def load(folder):
    def read(name, fields):
        path = folder / (
            "product_category_name_translation.csv"
            if name == "translation"
            else f"olist_{name}_dataset.csv"
        )
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not set(fields.split()) <= set(reader.fieldnames or []):
                raise ValueError(f"Unexpected header in {name}")
            for r in reader:
                yield [r[k] for k in fields.split()]

    def lookup(name, fields):
        out = {}
        for k, *vals in read(name, fields):
            if not k or k in out:
                raise ValueError(f"Invalid key in {name}")
            out[k] = vals
        return out

    customers = lookup("customers", "customer_id customer_unique_id customer_state")
    products = lookup("products", "product_id product_category_name")
    trans = lookup("translation", "product_category_name product_category_name_english")
    # An order can have several payments and reviews. Aggregate each separately
    # so a join cannot count the same payment once per review.
    pay = defaultdict(int)
    for oid, amount in read("order_payments", "order_id payment_value"):
        pay[oid] += money(amount)
    scores = defaultdict(list)
    for oid, score in read("order_reviews", "order_id review_score"):
        if int(score) not in range(1, 6):
            raise ValueError("Invalid review")
        scores[oid].append(int(score))
    orders, items = [], []
    for oid, cid, status, start, end in read(
        "orders",
        "order_id customer_id order_status order_purchase_timestamp order_delivered_customer_date",
    ):
        person, state = customers[cid]
        if not all([oid, person, state, status]):
            raise ValueError("Missing order field")
        dt = datetime.fromisoformat(start)
        days = (
            (datetime.fromisoformat(end) - dt).total_seconds() / 86400
            if end and status == "delivered"
            else None
        )
        if days is not None and days < 0:
            raise ValueError("Negative delivery duration")
        reviews = scores.get(oid)
        orders.append(
            (
                oid,
                person,
                state,
                dt.date().isoformat(),
                status,
                days,
                pay.get(oid),
                sum(reviews) / len(reviews) if reviews else None,
            )
        )
    if (set(pay) | set(scores)) - {o[0] for o in orders}:
        raise ValueError("Orphan payment or review")
    for oid, seq, pid, price, freight in read(
        "order_items", "order_id order_item_id product_id price freight_value"
    ):
        cat = products[pid][0]
        items.append(
            (
                oid,
                int(seq),
                trans.get(cat, [cat])[0] or "unknown",
                money(price),
                money(freight),
            )
        )
    return orders, items


def build(c, folder=None, pg=False):
    with source_folder(folder) as extracted:
        orders, items = load(extracted) if extracted else sample()
    if not orders or not items:
        raise ValueError("Empty dataset")
    h = hashlib.sha256()
    dates = [o[3] for o in orders]
    for name, ddl in TABLES.items():
        c.execute(f"CREATE TABLE {name} ({ddl})")
    for name, rows in [("orders_raw", orders), ("items_raw", items)]:
        for row in rows:
            h.update(repr(row).encode())
        params = ",".join(["%s" if pg else "?"] * len(rows[0]))
        c.cursor().executemany(f"INSERT INTO {name} VALUES ({params})", rows)
        if c.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] != len(rows):
            raise ValueError("Count mismatch")
    vals = (
        h.hexdigest(),
        "Olist CSV" if folder else "Synthetic demo",
        min(dates),
        max(dates),
    )
    c.execute(
        "INSERT INTO snapshot VALUES (" + ("%s,%s,%s,%s" if pg else "?,?,?,?") + ")",
        vals,
    )
    c.execute("CREATE INDEX by_date ON orders_raw(purchased)")
    c.execute("CREATE INDEX by_state_date ON orders_raw(state,purchased)")
    c.execute("CREATE INDEX by_category ON items_raw(category)")
    for view in VIEWS:
        c.execute(view)
    print(vals[1], len(orders), "orders", len(items), "items", vals[0][:12])


def create(folder=None, path=DB):
    tmp = path.with_suffix("." + secrets.token_hex(6))
    c = sqlite3.connect(tmp)
    try:
        c.execute("PRAGMA foreign_keys=ON")
        with c:
            build(c, folder)
        c.close()
        tmp.replace(path)
    finally:
        c.close()
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    folder = (
        Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] != "--sample" else None
    )
    if "--postgres" in sys.argv:
        from getpass import getpass

        import psycopg
        from psycopg import sql

        with psycopg.connect(
            os.getenv("IMPORT_DSN")
            or getpass("Admin DSN for a fresh dedicated database: ")
        ) as c:
            password = secrets.token_urlsafe(24)
            c.execute(
                sql.SQL("CREATE ROLE analyst_reader LOGIN PASSWORD {}").format(
                    sql.Literal(password)
                )
            )
            c.execute("ALTER ROLE analyst_reader SET default_transaction_read_only=on")
            c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            build(c, folder, True)
            c.execute("GRANT USAGE ON SCHEMA public TO analyst_reader")
            c.execute("GRANT SELECT ON v_orders,v_items,snapshot TO analyst_reader")
        print("Save this analyst_reader password privately in .env:", password)
    else:
        create(folder)
