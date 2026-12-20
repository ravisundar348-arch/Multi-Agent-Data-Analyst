"""Plan paired queries and calculate changes from their verified results."""

import re
from decimal import ROUND_HALF_UP, Decimal

from agents.planner import STATES, Stop, intent

PAIR = re.compile(r"\b(\d{4}|[a-z]{2}) (?:vs\.?|versus|and|to|with) (\d{4}|[a-z]{2})\b")


def split(question, previous, snap):
    q = " ".join(question.lower().strip(" ?.!").split())
    follow = re.fullmatch(
        r"(?:compare (?:it )?(?:with|to)|what about|vs) (\d{4}|[a-z]{2})", q
    )
    if follow and not q.startswith("what about"):
        if not previous:
            raise Stop("Ask for a metric and a year or state first.")
        other = follow[1]
        base = previous.year if other.isdigit() else previous.state
        if not base or (not other.isdigit() and other.upper() not in STATES):
            raise Stop("Specify both years or both state codes.")
        q = f"{base} vs {other}".lower()
    matches = list(PAIR.finditer(q))
    if not matches:
        return None
    if len(matches) != 1:
        raise Stop("Compare one pair of years or states at a time.")
    pair = matches[0]
    a, b = pair.groups()
    years = a.isdigit() and b.isdigit()
    if not years and not (a.upper() in STATES and b.upper() in STATES):
        return None
    if a == b:
        raise Stop("Choose two different years or states.")
    prefix = q[: pair.start()]
    suffix = q[pair.end() :]
    prefix = re.sub(
        r"\b(?:change in|growth in|difference in|between|from)\b", " ", prefix
    )
    prefix = re.sub(r"\b(?:in|for)\s*$", "", prefix).strip()
    parts = []
    for value in [a, b]:
        text = f"{prefix} in {value} {suffix}".strip()
        p = intent(text, previous, *snap[2:])
        # Ranking each side separately could select two different sets of groups.
        if p.top or (years and p.group == "year") or (not years and p.group == "state"):
            raise Stop("Compare unranked groups other than the comparison dimension.")
        parts.append((text, p))
    field = "year" if years else "state"
    if parts[0][1].model_dump(exclude={field}) != parts[1][1].model_dump(
        exclude={field}
    ):
        raise Stop("The two sides need matching metrics and filters.")
    return parts, [a.upper(), b.upper()], field


def _calculate_change(group, before, after):
    initial, final = [Decimal(str(f["value"])) for f in (before, after)]
    delta = final - initial
    # A rate moving from 80% to 85% gains five percentage points.
    relative_percent = (
        None
        if not initial or before["unit"] == "%"
        else float(
            (delta * 100 / initial).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        )
    )
    return {
        "group": group,
        "before": before["id"],
        "after": after["id"],
        "delta": float(delta),
        "percent": relative_percent,
        "unit": "percentage points" if before["unit"] == "%" else before["unit"],
    }


def _verify_changes(facts, changes):
    lookup = {f["id"]: f for f in facts}
    for row in changes:
        before, after = lookup[row["before"]], lookup[row["after"]]
        if (
            before["metric"] != after["metric"]
            or before["unit"] != after["unit"]
            or round(after["value"] - before["value"], 2) != row["delta"]
            or (
                row["percent"] is not None
                and abs((after["value"] / before["value"] - 1) * 100 - row["percent"])
                > 0.00501
            )
        ):
            raise Stop("Comparison failed arithmetic checks.", "UNVERIFIED")


def combine(results, labels, field):
    left, right = results
    if any(
        not r["status"].startswith("VERIFIED") or "RECONCILED" not in r["checks"]
        for r in results
    ):
        raise Stop(
            "One side failed verification. Both sets of figures were withheld.",
            "UNVERIFIED",
        )
    if left["snapshot"] != right["snapshot"]:
        raise Stop("Data changed during the comparison.", "UNVERIFIED")
    plan = right["plan"]

    def index(r):
        # For year comparisons, pair January with January across both years.
        return {
            (
                f["label"][5:]
                if field == "year" and plan["group"] == "month"
                else f["label"]
            ): f
            for f in r["facts"]
        }

    baseline_groups, comparison_groups = map(index, results)
    facts = []
    changes = []
    groups = baseline_groups.keys() | comparison_groups.keys()
    for group in sorted(groups):
        pair = []
        for source, label in zip((baseline_groups, comparison_groups), labels):
            if group in source:
                f = dict(
                    source[group],
                    id=f"F{len(facts) + 1}",
                    label=label if group == "Total" else label + " / " + group,
                )
                facts.append(f)
                pair.append(f)
        # Keep unmatched facts in the evidence. A missing value is not zero.
        if len(pair) != 2 or any(f["value"] is None for f in pair):
            continue
        changes.append(_calculate_change(group, *pair))
    if not changes:
        raise Stop("No comparable observations. Try a broader filter.")
    _verify_changes(facts, changes)
    changes.sort(key=lambda d: -abs(d["delta"]))
    head = changes[0]
    group = "" if head["group"] == "Total" else " in " + head["group"]
    relative = "" if head["percent"] is None else f" ({head['percent']:+,.2f}%)"
    name = {
        "deliveryrate": "Delivery rate",
        "cancelrate": "Cancellation rate",
        "itemprice": "Average item price",
        "delivery": "Average delivery time",
        "delivered": "Delivered orders",
    }.get(plan["metric"], plan["metric"].title())
    highlight = "Largest absolute change · " if len(changes) > 1 else ""
    text = f"{highlight}{name}{group}, {labels[0]} to {labels[1]}: {head['delta']:+,.2f} {head['unit']}{relative}."
    notes = list(dict.fromkeys(n for r in results for n in r["notes"]))
    notes.append(
        "Changes use displayed values, second minus first. Relative change is omitted for zero baselines and rates."
    )
    if field == "year":
        notes.append(
            "Each year uses its available purchases. Incomplete years may distort comparisons."
        )
    missing = len(groups) - len(changes)
    if missing:
        notes.append(
            f"{missing} groups without paired values were excluded from changes."
        )
    return {
        "status": "VERIFIED_WITH_CAVEATS"
        if missing or field == "year" or any(r["status"] != "VERIFIED" for r in results)
        else "VERIFIED",
        "answer": text,
        "plan": plan,
        "facts": facts,
        "changes": changes,
        "labels": labels,
        "notes": notes,
        "source": left["source"],
        "snapshot": left["snapshot"],
        "tier": 2,
        "cached": False,
        "provider": " / ".join(dict.fromkeys(r["provider"] for r in results)),
        "checks": ["PAIR_PLANNED"]
        + [
            label + " " + check
            for label, r in zip(labels, results)
            for check in r["checks"]
        ]
        + ["DELTA_CHECKED"],
        "repairs": [e for r in results for e in r["repairs"]],
        "sql": "\n\n".join(
            label + "\n" + r["sql"] for label, r in zip(labels, results)
        ),
        "params": [v for r in results for v in r["params"]],
        "scopes": [r["params"] for r in results],
    }
