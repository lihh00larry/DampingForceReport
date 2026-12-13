"""Build the 报告采用数据.xlsx workbook with openpyxl.

Replaces the Node + @oai/artifact-tool path so generation does not write
*.inspect.ndjson sidecars or dump huge inspect output to stdout.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import Rule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from force_limits import force_bounds, nominal


CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
TWO_SPEED_INDEXES = (1, 4, 7, 10)
TAB_COLORS = ("168C8C", "245E8A", "5F6FA8")

FONT_BODY = Font(name="Arial", size=10, color="18324B")
FONT_HEADER = Font(name="Arial", size=10, bold=True, color="FFFFFF")
FONT_SECTION = Font(name="Arial", size=10, bold=True, color="31546D")
FONT_SPEC = Font(name="Arial", size=10, color="31546D")
FONT_ABOVE = Font(name="Arial", size=10, bold=True, color="7543A5")
FONT_BELOW = Font(name="Arial", size=10, bold=True, color="C55252")
FONT_MISSING = Font(name="Arial", size=10, bold=True, color="A86918")

FILL_HEADER = PatternFill("solid", fgColor="1E557D")
FILL_UNITS = PatternFill("solid", fgColor="DCE8F0")
FILL_SPEC = PatternFill("solid", fgColor="F3F7FA")
FILL_TABLE_HEAD = PatternFill("solid", fgColor="EAF2F7")
FILL_PASS = PatternFill("solid", fgColor="E5F4ED")
FILL_FAIL = PatternFill("solid", fgColor="FBEAEA")

ALIGN_CENTER = Alignment(horizontal="center", vertical="center")
ALIGN_LEFT = Alignment(horizontal="left", vertical="center")
ALIGN_RIGHT = Alignment(horizontal="right", vertical="center")

BORDER_HEADER = Border(
    left=Side(style="thin", color="FFFFFF"),
    right=Side(style="thin", color="FFFFFF"),
    top=Side(style="thin", color="FFFFFF"),
    bottom=Side(style="thin", color="FFFFFF"),
)
BORDER_UNITS = Border(
    left=Side(style="thin", color="C8D7E1"),
    right=Side(style="thin", color="C8D7E1"),
    top=Side(style="thin", color="C8D7E1"),
    bottom=Side(style="thin", color="C8D7E1"),
)
BORDER_SPEC = Border(
    left=Side(style="thin", color="DCE5EC"),
    right=Side(style="thin", color="DCE5EC"),
    top=Side(style="thin", color="DCE5EC"),
    bottom=Side(style="thin", color="DCE5EC"),
)
BORDER_TABLE_HEAD = Border(
    left=Side(style="thin", color="D0DEE7"),
    right=Side(style="thin", color="D0DEE7"),
    top=Side(style="thin", color="D0DEE7"),
    bottom=Side(style="thin", color="D0DEE7"),
)
BORDER_DATA = Border(
    top=Side(style="thin", color="E7EEF3"),
    bottom=Side(style="thin", color="D0DEE7"),
)


def cleanup_inspect_sidecars(xlsx_path: Path) -> None:
    xlsx_path = Path(xlsx_path)
    parent = xlsx_path.parent
    if not parent.is_dir():
        return
    seen: set[str] = set()
    candidates = [Path(str(xlsx_path) + ".inspect.ndjson")]
    try:
        candidates.extend(parent.glob("*.inspect.ndjson"))
    except Exception:
        pass
    for item in candidates:
        key = str(item)
        if key in seen:
            continue
        seen.add(key)
        try:
            item.unlink(missing_ok=True)
        except Exception:
            pass


def pass_results(results, indexes=None) -> bool:
    selected = [results[index] for index in indexes] if indexes is not None else results
    return all(
        item and (item.get("decisionResult") or item.get("result")) == "pass"
        for item in selected
    )


def status_text(value: bool) -> str:
    return "✓ 合格" if value else "× 不合格"


def write_row(ws, row: int, values) -> None:
    for column, value in enumerate(values, start=1):
        ws.cell(row=row, column=column, value=value)


def apply_cells(ws, start_row, start_col, end_row, end_col, **styles) -> None:
    for row in ws.iter_rows(min_row=start_row, max_row=end_row, min_col=start_col, max_col=end_col):
        for cell in row:
            for key, value in styles.items():
                setattr(cell, key, value)


def pad12(values):
    values = list(values or [])
    if len(values) < 12:
        values.extend([None] * (12 - len(values)))
    return values[:12]


def specs_for(current: str, products: list, manifest: dict) -> dict:
    preset = (manifest.get("specs") or {}).get(current) or {}
    first = ((products[0].get("currents") or {}).get(current) or {}).get("results") or []
    if preset.get("Upper") and preset.get("Lower"):
        upper = pad12(preset.get("Upper"))
        lower = pad12(preset.get("Lower"))
    else:
        bounds = [force_bounds(item.get("lsl"), item.get("usl")) for item in first]
        upper = pad12([item[0] for item in bounds])
        lower = pad12([item[1] for item in bounds])
    if preset.get("Nominal"):
        mid = pad12(preset.get("Nominal"))
    else:
        mid = [nominal(low, high) for low, high in zip(lower, upper)]
    return {"Upper": upper, "Nominal": mid, "Lower": lower}


def add_contains_text_rule(ws, cell_range: str, text: str, fill: PatternFill, font: Font) -> None:
    start = cell_range.split(":")[0]
    rule = Rule(type="containsText", operator="containsText", text=text, dxf=DifferentialStyle(fill=fill, font=font))
    rule.formula = [f'NOT(ISERROR(SEARCH("{text}",{start})))']
    ws.conditional_formatting.add(cell_range, rule)


def build_sheet(wb: Workbook, reviewed: dict, current: str, current_index: int, manifest: dict) -> None:
    position_label = "前减" if reviewed.get("scope", {}).get("product") == "前减振器" else "后减"
    products = sorted(reviewed.get("products") or [], key=lambda item: str(item.get("damperId") or ""))
    specs = specs_for(current, products, manifest)
    other_currents = [item for item in CURRENTS if item != current]
    status_headers = [
        f"{current} 两速", f"{current} 全速",
        f"{other_currents[0]} 两速", f"{other_currents[0]} 全速",
        f"{other_currents[1]} 两速", f"{other_currents[1]} 全速",
        "两电两速", "两电全速", "全电全速",
    ]
    last_row = 7 + len(products)
    sheet_name = f"{position_label}{current}"
    ws = wb.create_sheet(sheet_name)
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = TAB_COLORS[current_index]

    for merge in ("A1:A2", "B1:B2", "C1:C2", "D1:I1", "J1:J2", "K1:P1", "Q1:Y1"):
        ws.merge_cells(merge)

    write_row(ws, 1, [
        "序号", "产品编号", "电流", f"{position_label}复原 Rebound [N]", None, None, None, None, None, "",
        f"{position_label}压缩 Compression [N]", None, None, None, None, None,
        "判定结果", None, None, None, None, None, None, None, None,
    ])
    write_row(ws, 2, [None, None, None, *SPEEDS, None, *SPEEDS, *status_headers])
    write_row(ws, 3, ["规格", "规格范围", "单位", *(["N"] * 6), "", *(["N"] * 6), *([""] * 9)])
    for offset, label in enumerate(("Upper", "Nominal", "Lower"), start=4):
        write_row(ws, offset, [
            "规格", label, "N", *specs[label][:6], "", *specs[label][6:], *([""] * 9),
        ])
    write_row(ws, 7, ["序号", "产品编号", "电流", *[str(speed) for speed in SPEEDS], "", *[str(speed) for speed in SPEEDS], *status_headers])

    for index, product in enumerate(products):
        results = ((product.get("currents") or {}).get(current) or {}).get("results") or []
        results = pad12(results)
        per_current = {}
        for item in CURRENTS:
            item_results = pad12(((product.get("currents") or {}).get(item) or {}).get("results") or [])
            per_current[item] = {
                "two": pass_results(item_results, TWO_SPEED_INDEXES),
                "full": pass_results(item_results),
            }
        values = [item.get("value") if isinstance(item, dict) else None for item in results]
        write_row(ws, 8 + index, [
            index + 1,
            product.get("damperId"),
            current,
            *values[:6],
            "",
            *values[6:],
            status_text(per_current[current]["two"]),
            status_text(per_current[current]["full"]),
            status_text(per_current[other_currents[0]]["two"]),
            status_text(per_current[other_currents[0]]["full"]),
            status_text(per_current[other_currents[1]]["two"]),
            status_text(per_current[other_currents[1]]["full"]),
            status_text(bool(product.get("twoCurrentTwoSpeedPass"))),
            status_text(bool(product.get("twoCurrentFullSpeedPass"))),
            status_text(bool(product.get("fullCurrentFullSpeedPass"))),
        ])

    apply_cells(ws, 1, 1, last_row, 25, font=FONT_BODY, alignment=Alignment(vertical="center"))
    apply_cells(ws, 1, 1, 2, 25, font=FONT_HEADER, fill=FILL_HEADER, alignment=ALIGN_CENTER, border=BORDER_HEADER)
    apply_cells(ws, 3, 1, 3, 25, font=FONT_SECTION, fill=FILL_UNITS, alignment=ALIGN_CENTER, border=BORDER_UNITS)
    apply_cells(ws, 4, 1, 6, 25, font=FONT_SPEC, fill=FILL_SPEC, alignment=ALIGN_RIGHT, border=BORDER_SPEC)
    apply_cells(ws, 4, 1, 6, 2, alignment=ALIGN_LEFT)
    apply_cells(ws, 7, 1, 7, 25, font=FONT_SECTION, fill=FILL_TABLE_HEAD, alignment=ALIGN_CENTER, border=BORDER_TABLE_HEAD)
    if last_row >= 8:
        apply_cells(ws, 8, 1, last_row, 25, border=BORDER_DATA)
        apply_cells(ws, 8, 1, last_row, 1, alignment=ALIGN_RIGHT, number_format="#,##0")
        apply_cells(ws, 8, 2, last_row, 2, alignment=ALIGN_LEFT)
        apply_cells(ws, 8, 3, last_row, 16, alignment=ALIGN_RIGHT)
        apply_cells(ws, 8, 17, last_row, 25, alignment=ALIGN_CENTER)
        apply_cells(ws, 8, 4, last_row, 9, number_format="#,##0")
        apply_cells(ws, 8, 11, last_row, 16, number_format="#,##0")

    apply_cells(ws, 4, 4, 4, 9, number_format="#,##0")
    apply_cells(ws, 4, 11, 4, 16, number_format="#,##0")
    apply_cells(ws, 5, 4, 5, 9, number_format="#,##0.0")
    apply_cells(ws, 5, 11, 5, 16, number_format="#,##0.0")
    apply_cells(ws, 6, 4, 6, 9, number_format="#,##0")
    apply_cells(ws, 6, 11, 6, 16, number_format="#,##0")

    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 24
    for row in range(8, last_row + 1):
        ws.row_dimensions[row].height = 20

    widths = {
        "A": 8, "B": 34, "C": 10, "J": 3,
        **{get_column_letter(col): 11 for col in range(4, 10)},
        **{get_column_letter(col): 11 for col in range(11, 17)},
        **{get_column_letter(col): 13 for col in range(17, 23)},
        **{get_column_letter(col): 14 for col in range(23, 26)},
    }
    for column, width in widths.items():
        ws.column_dimensions[column].width = width

    ws.freeze_panes = "C8"

    for index, product in enumerate(products):
        results = pad12(((product.get("currents") or {}).get(current) or {}).get("results") or [])
        for result_index, result in enumerate(results):
            if not isinstance(result, dict) or result.get("result") == "pass":
                continue
            column = 4 + result_index if result_index < 6 else 11 + result_index - 6
            font = FONT_ABOVE if result.get("result") == "above" else FONT_BELOW if result.get("result") == "below" else FONT_MISSING
            ws.cell(row=8 + index, column=column).font = font

    if last_row >= 8:
        add_contains_text_rule(ws, f"Q8:Y{last_row}", "✓ 合格", FILL_PASS, Font(name="Arial", size=10, bold=True, color="26724F"))
        add_contains_text_rule(ws, f"Q8:Y{last_row}", "× 不合格", FILL_FAIL, Font(name="Arial", size=10, bold=True, color="A94444"))
        table = Table(displayName=f"DamperData{current_index + 1}", ref=f"A7:Y{last_row}")
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        ws.add_table(table)


def build_download_workbook(reviewed_path, output_path, manifest_path=None) -> dict:
    reviewed_path = Path(reviewed_path)
    output_path = Path(output_path)
    reviewed = json.loads(reviewed_path.read_text(encoding="utf-8"))
    manifest = {"specs": {}}
    if manifest_path:
        manifest_file = Path(manifest_path)
        if manifest_file.is_file():
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))

    wb = Workbook()
    default = wb.active
    wb.remove(default)
    for current_index, current in enumerate(CURRENTS):
        build_sheet(wb, reviewed, current, current_index, manifest)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    cleanup_inspect_sidecars(output_path)
    position_label = "前减" if reviewed.get("scope", {}).get("product") == "前减振器" else "后减"
    return {
        "output": str(output_path),
        "bytes": output_path.stat().st_size,
        "sheets": [f"{position_label}{current}" for current in CURRENTS],
        "products": reviewed.get("scope", {}).get("productCount", len(reviewed.get("products") or [])),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the report-data Excel workbook with openpyxl.")
    parser.add_argument("--reviewed", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--node-modules", help="Ignored; kept so older callers do not fail.")
    args = parser.parse_args()
    result = build_download_workbook(args.reviewed, args.output, args.manifest)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
