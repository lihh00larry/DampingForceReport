"""Build a self-contained Excel curve viewer; no server or CDN is required."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook
from version import APP_VERSION

ROOT = Path(__file__).resolve().parent


def cell_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"Non-finite Excel value: {value!r}")
    if isinstance(value, (int, float)) and abs(value) > 9007199254740991 and int(value) == value:
        return str(int(value))
    return value


def describe_sheet(rows, sheet_name=""):
    headers = [str(value if value is not None else "").strip() for value in rows[0]] if rows else []
    if not any(any(v is not None and v != "" for v in row) for row in rows):
        return {"kind": "empty"}
    metrics = []
    for column, header in enumerate(headers):
        if header.endswith("_测量值"):
            prefix = header.removesuffix("_测量值")
            limit = prefix + "_上下限"
            if limit not in headers:
                raise ValueError(f"Missing limits for {header}")
            metrics.append({"name": prefix, "value": column, "limit": headers.index(limit)})
    if metrics:
        if len(metrics) != 4:
            raise ValueError(f"Expected four measurements, found {len(metrics)}")
        return {"kind": "summary", "metrics": metrics}
    channel = re.fullmatch(r"P(\d+)[_-]\d+", headers[0], re.IGNORECASE) if headers else None
    if len(headers) == 9 and channel and headers[1:3] == [f"F{channel[1]}", f"CA{channel[1]}"]:
        pairs = []
        for column in range(3, 9, 2):
            if headers[column] != f"F{channel[1]}" or not re.fullmatch(rf"P{channel[1]}[_-]\d+", headers[column + 1], re.IGNORECASE):
                raise ValueError("Combined current sheet: incomplete or inconsistent F*/P* channel columns")
            pairs.append({"current": f"电流{len(pairs) + 1}", "x": column, "y": column + 1})
        return {"kind": "pq", "layout": "combined-currents", "pairs": pairs,
                "notes": ["此表未标注实际电流，按 D/E、F/G、H/I 列依次显示电流1、2、3，不推测 mA；A:C 的 P*/F*/CA* 前置数据仅保留在原始表中，不作为 PQ 曲线。"]}
    current = re.fullmatch(r"(\d+(?:\.\d+)?)\s*mA", sheet_name.strip(), re.IGNORECASE)
    if current:
        x = next((i for i, h in enumerate(headers) if re.fullmatch(r"F\d+", h, re.IGNORECASE) or "流量" in h), -1)
        y = next((i for i, h in enumerate(headers) if re.fullmatch(r"P\d+[_-]\d+", h, re.IGNORECASE) or "压力" in h), -1)
        if x < 0 or y < 0 or x == y:
            raise ValueError(f"{sheet_name}: missing flow F* or pressure P* column")
        return {"kind": "pq", "layout": "current-sheet",
                "pairs": [{"current": format(float(current[1]), "g"), "x": x, "y": y}]}
    pairs = []
    warnings = []
    for column in range(0, len(headers) - 1, 2):
        match = re.search(r"(\d+)\s*mA", headers[column])
        pressure_match = re.search(r"(\d+)\s*mA", headers[column + 1])
        inferred_flow = not match and pressure_match and "压力" in headers[column + 1] and len(headers) == 6
        if inferred_flow:
            match = pressure_match
            warnings.append(
                f"第 {column + 1} 列表头为 {headers[column]!r}，未标明流量；"
                f"按相邻压力列及六列成对结构解释为 {match[1]}mA 流量，原表头保持不变。"
            )
        if match and ("流量" in headers[column] or inferred_flow) and "压力" in headers[column + 1]:
            if not re.search(rf"\b{match[1]}\s*mA", headers[column + 1]):
                raise ValueError("Flow and pressure current headers do not match")
            pairs.append({"current": match[1], "x": column, "y": column + 1})
    if pairs:
        if len(pairs) != 3:
            raise ValueError(f"Expected three current pairs, found {len(pairs)}")
        return {"kind": "pq", "pairs": pairs, "warnings": warnings}
    return {"kind": "other" if any(any(v is not None for v in r) for r in rows) else "empty"}


def read_workbooks(folder):
    books = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".xlsx"):
        if path.name.startswith("~$"):
            continue
        workbook = load_workbook(path, data_only=True, read_only=True)
        sheets = []
        try:
            for sheet in workbook:
                if sheet.title.strip() == "跑合":
                    continue
                rows = [[cell_value(c) for c in row] for row in sheet.iter_rows(values_only=True)]
                sheets.append({"name": sheet.title, "rows": rows, **describe_sheet(rows, sheet.title)})
        finally:
            workbook.close()
        relative = path.relative_to(folder)
        book = {"name": str(relative).replace("\\", "/"), "sheets": sheets}
        if any(s.get("layout") in ("current-sheet", "combined-currents") for s in sheets):
            if any(s["kind"] == "summary" or (s["kind"] == "pq" and s.get("layout") not in ("current-sheet", "combined-currents")) for s in sheets):
                raise ValueError(f"{path}: mixed workbook layouts")
            test_id = next((p.name for p in path.parents if re.fullmatch(r"\d+", p.name)), None)
            if test_id is None:
                raise ValueError(f"{path}: missing unique test ID directory; select the parent PQ folder")
            book.update(format="station-pq", testId=test_id, station=path.stem)
            book["sheets"] = [s for s in sheets if s["kind"] != "empty"]
        books.append(book)
    if not books:
        raise ValueError(f"No .xlsx workbooks found in {folder}")
    return books


def render_viewer(books, *, integrated=False):
    serialized = json.dumps(books, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:20]
    payload = json.dumps({"fingerprint": fingerprint, "books": books, "workspaceScope": "empty-start-v1"},
                         ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    payload = payload.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    plotly = (ROOT / "static" / "plotly.js").read_text(encoding="utf-8")
    if "plotly.js v" not in plotly[:200]:
        raise ValueError("static/plotly.js is not a readable Plotly distribution")
    template = (ROOT / "offline_viewer.html").read_text(encoding="utf-8")
    template = template.replace("__APP_VERSION__", APP_VERSION)
    html = template.replace("/*__PLOTLY__*/", plotly.replace("</script", "<\\/script"))
    scripts = "\n".join((ROOT / name).read_text(encoding="utf-8")
                        for name in ("static/local-decrypt.js", "offline_model.js",
                                     "offline_excel.js", "offline_viewer.js"))
    html = html.replace("/*__APP__*/", scripts)
    html = html.replace('{"__DATA__":true}', payload)
    if integrated:
        html = html.replace('id="mainProgramLink" hidden', 'id="mainProgramLink"')
    return html


def build(data_dir, output):
    books = read_workbooks(data_dir) if data_dir is not None else []
    output.write_text(render_viewer(books), encoding="utf-8")
    kinds = {kind: sum(s["kind"] == kind for b in books for s in b["sheets"])
             for kind in ("summary", "pq", "other", "empty")}
    print(json.dumps({"output": str(output), "bytes": output.stat().st_size,
                      "books": len(books), "sheets": kinds}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=None,
                        help="Explicitly embed workbooks from this directory; default output contains no data")
    parser.add_argument("--output", type=Path, default=ROOT / "离线曲线分析.html")
    args = parser.parse_args()
    build(args.data, args.output)
