"""Smoke tests for a dedicated PostgreSQL snapshot after import."""

import os

import psycopg
from dotenv import load_dotenv

from agents.engine import ask

load_dotenv()
with psycopg.connect(os.environ["READER_DSN"], autocommit=True) as c:
    assert c.execute("SHOW default_transaction_read_only").fetchone()[0] == "on"
    for stmt in [
        "SELECT oid FROM orders_raw LIMIT 1",
        "UPDATE v_orders SET state=state WHERE false",
        "CREATE TABLE sentinel (id int)",
    ]:
        try:
            c.execute(stmt)
        except (
            psycopg.errors.InsufficientPrivilege,
            psycopg.errors.ReadOnlySqlTransaction,
        ):
            pass
        else:
            raise AssertionError("Unexpected privilege")
for q in [
    "orders",
    "revenue by state in 2018",
    "monthly sales",
    "average delivery days",
    "customers",
    "payments",
    "reviews",
    "freight by category",
]:
    r = ask(q)
    assert r["status"] in ("VERIFIED", "VERIFIED_WITH_CAVEATS"), r
    print(q, r["answer"])
