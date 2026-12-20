"""Check planning and SQL generation with fixed examples and optional retries."""

import os
import runpy
import sys
import time
from getpass import getpass

from dotenv import load_dotenv

from agents import constrained
from agents.engine import compile_plan
from agents.planner import ROOT, Plan, propose


def check():
    if not os.getenv("OPENROUTER_API_KEY", "").strip():
        return False, ["No API key configured. Offline analysis remains available."]
    ROOT.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 50
    plan = propose(Plan(metric="orders"), deadline, "orders")
    messages = ["Planner: " + plan]
    if "matched" not in plan:
        return False, messages
    p = Plan(metric="deliveryrate")
    template, _ = compile_plan(p, ("", "", "2017-01-01", "2017-12-31"))
    result, errors = constrained.proposal(p, template, deadline)
    messages.append("SQL: " + result + " " + ", ".join(errors))
    return "matched" in result, messages


if __name__ == "__main__":
    load_dotenv()
    if not os.getenv("OPENROUTER_API_KEY"):
        os.environ["OPENROUTER_API_KEY"] = getpass(
            "OpenRouter API key (hidden, this session only): "
        ).strip()
    ok, lines = check()
    print(*lines, sep="\n")
    print("PASS" if ok else "INCOMPLETE - local fallback remains available")
    if ok and "--start" in sys.argv:
        runpy.run_path("run.py", run_name="__main__")
    raise SystemExit(0 if ok else 1)
