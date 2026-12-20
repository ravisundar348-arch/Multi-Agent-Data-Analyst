"""Independent Olist comparison check. Pass a folder of extracted CSVs."""

import sys
from pathlib import Path

import pandas as pd

from agents import engine


def check(folder):
    orders = pd.read_csv(
        folder / "olist_orders_dataset.csv",
        usecols=["order_id", "customer_id", "order_status", "order_purchase_timestamp"],
    )
    buyers = pd.read_csv(
        folder / "olist_customers_dataset.csv",
        usecols=["customer_id", "customer_state"],
    )
    items = pd.read_csv(
        folder / "olist_order_items_dataset.csv", usecols=["order_id", "price"]
    )
    sales = (
        orders.loc[orders.order_status == "delivered"]
        .merge(buyers, validate="many_to_one")
        .merge(items, validate="one_to_many")
    )
    by_state = (
        sales.groupby(["customer_state", sales.order_purchase_timestamp.str[:4]])
        .price.sum()
        .unstack()
    )
    expected = (by_state["2018"] - by_state["2017"]).dropna().round(2).to_dict()
    r = engine.ask("Compare revenue by state in 2017 vs 2018")
    assert r["status"].startswith("VERIFIED"), r["status"]
    assert {d["group"]: d["delta"] for d in r["changes"]} == expected
    print(len(expected), "paired states match raw CSVs")
    print(r["answer"])


if __name__ == "__main__":
    check(Path(sys.argv[1]))
