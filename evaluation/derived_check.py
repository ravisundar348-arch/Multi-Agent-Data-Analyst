"""Independent check of derived metrics on the supplied Olist CSV folder."""

import json
import sys
from pathlib import Path

import pandas as pd

from agents import engine


def run(folder):
    orders = pd.read_csv(
        folder / "olist_orders_dataset.csv",
        usecols=["order_id", "order_status", "order_purchase_timestamp"],
    )
    items = pd.read_csv(
        folder / "olist_order_items_dataset.csv", usecols=["order_id", "price"]
    )
    records = []
    for year in ("", "2017", "2018"):
        rows = orders.loc[orders.order_purchase_timestamp.str.startswith(year)]
        delivered = rows.loc[rows.order_status == "delivered"]
        prices = items.loc[items.order_id.isin(delivered.order_id), "price"]
        for name, ref in [
            ("Delivery rate", 100 * len(delivered) / len(rows)),
            ("Cancellation rate", 100 * (rows.order_status == "canceled").mean()),
            ("Average item price", prices.mean()),
        ]:
            question = name + (" in " + year if year else "")
            r = engine.ask(question)
            assert r["status"].startswith("VERIFIED"), r
            got = r["facts"][0]["value"]
            assert abs(got - ref) < 0.00501
            records.append(
                dict(
                    question=question,
                    actual=got,
                    reference=float(ref),
                    snapshot=r["snapshot"],
                )
            )
            print(question, got, flush=True)
    Path(__file__).with_name("derived_results.json").write_text(
        json.dumps(records, indent=2)
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
