"""Render verified analysis results for download."""

import csv
import io
import textwrap

from reportlab.pdfgen.canvas import Canvas


def csv_file(r):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    keys = [
        "id",
        "metric",
        "label",
        "period",
        "state_filter",
        "value",
        "unit",
        "observations",
    ]
    if r.get("changes"):
        keys.extend(["baseline_id", "delta", "delta_unit", "relative_percent"])
    changes = {d["after"]: d for d in r.get("changes", [])}
    w.writerow(keys)
    for f in r.get("facts", []):
        if f["id"] in changes:
            d = changes[f["id"]]
            f = dict(
                f,
                baseline_id=d["before"],
                delta=d["delta"],
                delta_unit=d["unit"],
                relative_percent=d["percent"],
            )
        row = []
        for k in keys:
            v = f.get(k)
            # Escape formula-like text while keeping negative numbers numeric.
            if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
                v = "'" + v
            row.append(v)
        w.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


def pdf_file(r):
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(595, 842))
    c.setTitle("Lume | Analysis")
    y = 0

    def line(value, size=10, bold=False):
        nonlocal y
        for text in textwrap.wrap(str(value), width=int(910 / size)):
            if y < 55:
                if y:
                    c.showPage()
                c.setFillColorRGB(0.05, 0.18, 0.2)
                c.rect(0, 766, 595, 76, fill=1, stroke=0)
                c.setFillColorRGB(1, 1, 1)
                c.setFont("Helvetica-Bold", 18)
                c.drawString(44, 795, "Lume   /   Analysis report")
                c.setFillColorRGB(0.13, 0.21, 0.24)
                c.setFont("Helvetica", 9)
                c.drawString(44, 26, f"Local report    /    {c.getPageNumber()}")
                y = 737
            c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            c.drawString(44, y, text)
            y -= size + 6

    line(r["status"].replace("_", " "), 11, True)
    line(r["answer"], 14, True)
    for n in r.get("notes", []):
        line(n)
    for d in r.get("changes", []):
        line(f"{d['group']} ({d['before']} to {d['after']}): {d['delta']} {d['unit']}")
    line("Evidence", 12, True)
    for f in r.get("facts", []):
        line(
            f"{f['id']}    {f['label']}     {f['value']} {f['unit']}    |    {f['observations']} observations"
        )
    line("Query and checks", 12, True)
    for v in [
        r.get("sql", ""),
        r.get("params", []),
        r.get("checks", []),
        r.get("source", ""),
        r.get("snapshot", ""),
    ]:
        line(v, 9)
    c.save()
    return buf.getvalue()
