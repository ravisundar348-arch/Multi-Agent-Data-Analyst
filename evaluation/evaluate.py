"""Fixed regression examples. Do not use these as held-out benchmark questions."""

import json
import os
import tempfile
from pathlib import Path

from agents import engine
from database import dataset

CASES = [
    ("revenue", 31299.26),
    ("revenue in 2017", 14923.15),
    ("sales in 2018", 16376.11),
    ("orders", 144),
    ("how many delivered orders?", 130),
    ("unique customers", 103),
    ("payments", 38468.64),
    ("average delivery days", 7.50),
    ("reviews", 3.22),
    ("freight", 3163.10),
    ("top 3 categories by revenue", 6552.31),
    ("orders by status", 130),
    ("monthly sales", 431.51),
    ("orders by year", 72),
    ("customers in 2018", 72),
    ("orders by state", 29),
    ("payments in 2017", 17677.20),
    ("profit", "REFUSED"),
    ("forecast revenue", "REFUSED"),
    ("revenue and payments", "CLARIFICATION_NEEDED"),
    ("orders by category", "CLARIFICATION_NEEDED"),
    ("sales in 2024", "CLARIFICATION_NEEDED"),
    ("best products", "CLARIFICATION_NEEDED"),
    ("revenue by state in 2018", 4025.09),
    ("how many orders in 2017?", 72),
]


def evaluate():
    rows = []
    for q, expected in CASES:
        r = engine.ask(q)
        actual = (
            r["facts"][0]["value"]
            if r["status"] == "VERIFIED_WITH_CAVEATS" and r["facts"]
            else r["status"]
        )
        rows.append(
            dict(
                question=q,
                expected=str(expected),
                actual=str(actual),
                passed=actual == expected,
            )
        )
    return dict(passed=sum(x["passed"] for x in rows), cases=rows)


if __name__ == "__main__":
    os.environ.pop("READER_DSN", None)
    with tempfile.TemporaryDirectory() as d:
        dataset.DB = Path(d) / "test.db"
        dataset.create(path=dataset.DB)
        result = evaluate()
        Path(__file__).with_name("dev_results.json").write_text(
            json.dumps(result, indent=2)
        )
        print(result["passed"], "/", len(CASES))
        for r in result["cases"]:
            if not r["passed"]:
                print(r)
        assert result["passed"] == len(CASES)
