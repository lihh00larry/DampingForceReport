# -*- coding: utf-8 -*-
"""Current-sheet builder that clones the reference template sheet.

The six 位置×电流 sheets are copies of 「后减1.9A」 from
templates/阻尼力数据整理模板2.xlsx:

* Cells, styles, row heights, column widths, merges, conditional formatting,
  autofilter and page setup come from the template worksheet (openpyxl
  copy_worksheet + explicit copy of CF / autofilter / views).
* The drawing (smooth scatter chart, logo picture, 说明文本框) is NOT rebuilt by
  openpyxl.  After the workbook is saved, ``inject_template_drawings`` clones
  the template's own drawing1.xml / chart1.xml / style1.xml / colors1.xml /
  image1.png parts into the package for each sheet.  The chart XML is the
  template XML; only the sheet name in the series references, the title text,
  and the sample-series count (3 limits + the populated products) are changed.
"""
from __future__ import annotations

import copy
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.formatting.rule import FormulaRule, Rule
from openpyxl.styles import Alignment, PatternFill
from openpyxl.utils import get_column_letter

from force_anomalies import FORCE_EXPORT_THRESHOLD_N

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "阻尼力数据整理模板2.xlsx"
TEMPLATE_SHEET = "后减1.9A"
TEMPLATE_DROP_SHEETS = ("Minitab命令",)

DATA_START = 38
RESERVED_ROWS = 2000
DATA_END = DATA_START + RESERVED_ROWS - 1          # 2037
TPL_DATA_END = 167                                  # template's last data row
TPL_STAT_END = 170                                  # template stats used $170
SAMPLE_COLS = "FGHIJKMNOPQR"
REBOUND_COLS = list(range(6, 12))                   # F-K
COMPRESS_COLS = list(range(13, 19))                 # M-R
MEDIAN_ROW = 31
PLOT_START_COL = 27  # retired: charts now reference visible F:R, no AA:AM helpers
PLOT_END_COL = 39    # retired
PRINT_LAST_COL = 33  # AG
MX11_CURRENTS = {"0.03A", "1.9A"}
MX11_SPEED_INDEXES = {1, 4}                         # 0.131 / 0.524


def load_template_workbook():
    wb = load_workbook(TEMPLATE_PATH)
    tpl = wb[TEMPLATE_SHEET]
    # openpyxl reads the template chart/picture but would re-serialise them in
    # its own way; drop them, the original parts are injected after save.
    tpl._charts = []
    tpl._images = []
    # free the name 「后减1.9A」 for the real clone; this source sheet is removed
    # before saving.
    tpl.title = "__template_source__"
    for name in TEMPLATE_DROP_SHEETS:
        if name in wb.sheetnames:
            wb.remove(wb[name])
    return wb, tpl


def sheet_data_end(sample_count: int, reserve=True) -> int:
    """Last data row: actual product count plus 100 reserved rows.

    The reserve argument is kept for call-site compatibility and is ignored.
    """
    return DATA_START + max(int(sample_count or 0), 0) + 100 - 1


def _extend_range_text(text: str, data_end: int = DATA_END) -> str:
    def repl(m):
        col, row = m.group(1), int(m.group(2))
        if row in (TPL_DATA_END, TPL_STAT_END):
            row = data_end
        return f"{col}{row}"
    return re.sub(r"(\$?[A-Z]{1,3}\$?)(\d+)", repl, text)


def _copy_sheet_extras(src, dst, data_end: int = DATA_END):
    dst.sheet_format = copy.copy(src.sheet_format)
    dst.sheet_properties = copy.copy(src.sheet_properties)
    dst.sheet_view.zoomScale = src.sheet_view.zoomScale
    dst.sheet_view.zoomScaleNormal = src.sheet_view.zoomScaleNormal
    dst.sheet_view.showGridLines = src.sheet_view.showGridLines
    dst.page_setup = copy.copy(src.page_setup)
    dst.page_margins = copy.copy(src.page_margins)
    dst.print_options = copy.copy(src.print_options)
    for cf_range in src.conditional_formatting:
        sqref = " ".join(_extend_range_text(str(part), data_end) for part in str(cf_range.sqref).split())
        for rule in cf_range.rules:
            dst.conditional_formatting.add(sqref, copy.deepcopy(rule))
    if src.auto_filter.ref:
        dst.auto_filter.ref = _extend_range_text(src.auto_filter.ref, data_end)


def _copy_row_style(ws, src_row: int, dst_row: int, max_col: int = 33):
    for col in range(1, max_col + 1):
        s = ws.cell(src_row, col)
        d = ws.cell(dst_row, col)
        if s.has_style:
            d._style = copy.copy(s._style)
    h = ws.row_dimensions[src_row].height
    if h is not None:
        ws.row_dimensions[dst_row].height = h



def plot_y_formula(row: int, src_col: int) -> str:
    """Hidden plot cell: keep visible F:R unchanged, drop L-gap and |F|>11904 off the chart."""
    if src_col == 12:  # L is the rebound/compression gap
        return "=NA()"
    letter = get_column_letter(src_col)
    threshold = FORCE_EXPORT_THRESHOLD_N
    return (
        f'=IF(OR({letter}{row}="",NOT(ISNUMBER({letter}{row})),'
        f'ABS({letter}{row})>{threshold}),NA(),{letter}{row})'
    )


def write_hidden_plot_range(ws, data_end: int) -> None:
    for row in range(DATA_START, data_end + 1):
        for src in range(6, 19):  # F-R
            cell = ws.cell(row, src + (PLOT_START_COL - 6))
            cell.value = plot_y_formula(row, src)
    for col in range(PLOT_START_COL, PLOT_END_COL + 1):
        dim = ws.column_dimensions[get_column_letter(col)]
        dim.hidden = True
        dim.width = 0.1


def limit_formula(bound_col: str, direction: str, speed_key: str) -> str:
    key = f'$E$12&"|"&$E$10&"|{direction}|{speed_key}"'
    return f'=IFERROR(INDEX(标准索引!${bound_col}:${bound_col},MATCH({key},标准索引!$A:$A,0)),"")'


def _parse_limit_number(value):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return int(number) if number.is_integer() else number
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return None


def _normalize_current_label(text):
    match = re.search(r"(?<![\d.])(0\.03|1\.10?|1\.90?)(?:A)?(?=[_\-\s]|$)", str(text or ""), re.I)
    if not match:
        return None
    value = float(match.group(1))
    mapping = ((0.03, "0.03A"), (1.1, "1.1A"), (1.9, "1.9A"))
    return min(mapping, key=lambda item: abs(item[0] - value))[1]


def _drawing_aliases(drawing: str) -> set[str]:
    text = str(drawing or "").replace(":", "").strip().upper()
    if not text:
        return set()
    aliases = {text}
    stem = re.sub(r"-\d+$", "", text)
    if stem:
        aliases.add(stem)
    return aliases


def _standard_drawing_set(cell) -> set[str]:
    parts = re.split(r"[、，,;；/\s]+", str(cell or "").upper())
    found = set()
    for part in parts:
        part = part.strip()
        if not part:
            continue
        found.update(_drawing_aliases(part))
    return found


def _position_hint(text) -> str | None:
    raw = str(text or "")
    if "前减" in raw or raw.strip() in {"前", "front"}:
        return "front"
    if "后减" in raw or raw.strip() in {"后", "rear"}:
        return "rear"
    return None


STANDARD_REBOUND_COLS = (4, 5, 6, 7, 8, 9)       # D-I
STANDARD_COMPRESS_COLS = (11, 12, 13, 14, 15, 16)  # K-P
CURRENT_FORCE_COLS = list(range(6, 12)) + list(range(13, 19))  # F-K, M-R


def limits_from_standard_sheet(workbook, drawing, current, position=None):
    """Read Upper/Lower numbers from the visible「标准」sheet.

    Used when a self-generated current sheet stores Upper/Lower as formulas
    without a cached value (data_only is empty until Excel has saved the file).
    """
    if workbook is None or "标准" not in getattr(workbook, "sheetnames", []):
        return None, None
    wanted = _drawing_aliases(drawing)
    current_label = _normalize_current_label(current)
    hint = _position_hint(position) if position not in (None, "") else None
    if not wanted or not current_label:
        return None, None
    rows = list(workbook["标准"].iter_rows(values_only=True))
    best = None
    for index, row in enumerate(rows):
        if not row or str(row[0] or "").strip() != "位置":
            continue
        block_current = _normalize_current_label(row[4] if len(row) > 4 else None)
        if block_current != current_label:
            continue
        drawings = _standard_drawing_set(row[6] if len(row) > 6 else "")
        if not (wanted & drawings):
            continue
        upper = lower = None
        for look in range(index + 1, min(index + 8, len(rows))):
            item = rows[look]
            tag = str(item[2] if item and len(item) > 2 else "").strip().lower()
            if tag not in {"upper", "lower"}:
                continue
            values = [
                _parse_limit_number(item[col - 1] if item and len(item) >= col else None)
                for col in (*STANDARD_REBOUND_COLS, *STANDARD_COMPRESS_COLS)
            ]
            if not any(value is not None for value in values):
                continue
            if tag == "upper":
                upper = values
            else:
                lower = values
        if upper is None or lower is None:
            continue
        score = 2 if hint and hint == _position_hint(row[1] if len(row) > 1 else "") else 1
        if best is None or score > best[0]:
            best = (score, upper, lower)
    if not best:
        return None, None
    return best[1], best[2]


def _scan_current_sheet_meta(ws):
    drawing = current = axle = None
    upper_row = lower_row = None
    last = min(int(ws.max_row or 40), 40)
    for row in range(1, last + 1):
        label = str(ws.cell(row, 3).value or "")
        value = ws.cell(row, 5).value
        text = str(value or "").strip().lower()
        if "图号" in label:
            drawing = value
        elif "电流" in label:
            current = value
        elif "前后" in label or "Axle" in label:
            axle = value
        if text == "upper":
            upper_row = row
        elif text == "lower":
            lower_row = row
    title = str(getattr(ws, "title", "") or "")
    current = current or _normalize_current_label(title)
    axle = axle or (("前减" if title.startswith("前") else "后减") if title[:1] in "前后" else axle)
    return drawing, current, axle, upper_row, lower_row


def fill_current_sheet_limit_values(workbook) -> int:
    """Write numeric Upper/Lower into visible current sheets, matching「标准」.

    New files can then be re-imported without an Excel formula cache.
    Chart series still point at these cells. Nominal midpoint formulas stay.
    """
    if workbook is None or "标准" not in getattr(workbook, "sheetnames", []):
        return 0
    filled = 0
    for name in list(workbook.sheetnames):
        current = _normalize_current_label(name)
        if not current or "标准" in name:
            continue
        ws = workbook[name]
        drawing, header_current, axle, upper_row, lower_row = _scan_current_sheet_meta(ws)
        if upper_row is None or lower_row is None:
            continue
        upper, lower = limits_from_standard_sheet(
            workbook, drawing, header_current or current, axle or name,
        )
        if upper is None or lower is None:
            continue
        for index, col in enumerate(CURRENT_FORCE_COLS):
            if index < len(upper) and upper[index] is not None:
                ws.cell(upper_row, col).value = upper[index]
            if index < len(lower) and lower[index] is not None:
                ws.cell(lower_row, col).value = lower[index]
        filled += 1
    return filled



def _limits_numeric_formula(cols: str, upper_row: int = 19, lower_row: int = 21) -> str:
    start, end = cols[0], cols[-1]
    return f"AND(COUNT({start}${upper_row}:{end}${upper_row})={len(cols)},COUNT({start}${lower_row}:{end}${lower_row})={len(cols)})"


def _abs_out_of_band_sumproduct(value_range: str, upper_range: str, lower_range: str) -> str:
    """Count points whose |F| is outside [|Lower|, |Upper|]. Pairwise; independent of row order."""
    return (
        f"SUMPRODUCT(("
        f"ABS({value_range})>ABS({upper_range}))*("
        f"ABS({value_range})>ABS({lower_range}))+("
        f"ABS({value_range})<ABS({upper_range}))*("
        f"ABS({value_range})<ABS({lower_range})))"
    )


def _abs_cell_out_of_band(value: str, upper: str, lower: str) -> str:
    """1 if |value| is outside |upper|/|lower|, else 0. Safe for a single cell."""
    return (
        f"(--(ABS({value})>MAX(ABS({upper}),ABS({lower})))"
        f"+--(ABS({value})<MIN(ABS({upper}),ABS({lower}))))"
    )


def fail_formulas(r: int) -> dict:
    rebound_ok = _limits_numeric_formula("FGHIJK")
    compress_ok = _limits_numeric_formula("MNOPQR")
    two_r_ok = "AND(ISNUMBER(G$19),ISNUMBER(G$21),ISNUMBER(J$19),ISNUMBER(J$21))"
    two_c_ok = "AND(ISNUMBER(N$19),ISNUMBER(N$21),ISNUMBER(Q$19),ISNUMBER(Q$21))"
    t_sum = _abs_out_of_band_sumproduct(f"F{r}:K{r}", "F$19:K$19", "F$21:K$21")
    u_sum = _abs_out_of_band_sumproduct(f"M{r}:R{r}", "M$19:R$19", "M$21:R$21")
    w_sum = (
        f"({_abs_cell_out_of_band(f'G{r}', 'G$19', 'G$21')}"
        f"+{_abs_cell_out_of_band(f'J{r}', 'J$19', 'J$21')})"
    )
    x_sum = (
        f"({_abs_cell_out_of_band(f'N{r}', 'N$19', 'N$21')}"
        f"+{_abs_cell_out_of_band(f'Q{r}', 'Q$19', 'Q$21')})"
    )
    return {
        "T": (f'=IF(OR(COUNTA(F{r}:K{r})=0,NOT({rebound_ok})),"",IF({t_sum}=0,"",{t_sum}))'),
        "U": (f'=IF(OR(COUNTA(M{r}:R{r})=0,NOT({compress_ok})),"",IF({u_sum}=0,"",{u_sum}))'),
        "V": f'=IF(SUM(T{r}:U{r})=0,"",SUM(T{r}:U{r}))',
        "W": (f'=IF(AND({two_r_ok},ISNUMBER(G{r}),ISNUMBER(J{r})),'
              f'IF({w_sum}=0,"",{w_sum}),"")'),
        "X": (f'=IF(AND({two_c_ok},ISNUMBER(N{r}),ISNUMBER(Q{r})),'
              f'IF({x_sum}=0,"",{x_sum}),"")'),
        "Y": f'=IF(SUM(W{r}:X{r})=0,"",SUM(W{r}:X{r}))',
    }



PRINT_LAST_COL = 33  # AG


def _sheet_prefix(this_name: str, axle_label: str = "") -> str:
    """Prefix of a current sheet title, e.g. 前减0.03A -> 前减 (not 前)."""
    name = str(this_name or "")
    for cur in ("0.03A", "1.1A", "1.9A"):
        if name.endswith(cur):
            return name[:-len(cur)]
    return str(axle_label or "")


def _sheet_name(axle_label: str, current: str, this_name: str = "") -> str:
    return f"{_sheet_prefix(this_name, axle_label)}{current}"


def _xl_sheet(name: str) -> str:
    return "'" + str(name).replace("'", "''") + "'"


def _cross_cell(sheet: str, col: str, row: int, data_end: int, this_name: str) -> str:
    if sheet == this_name:
        return f"{col}{row}"
    q = _xl_sheet(sheet)
    return (
        f"IFERROR(INDEX({q}!{col}${DATA_START}:{col}${data_end},"
        f"MATCH($D{row},{q}!$D${DATA_START}:$D${data_end},0)),\"\")"
    )


def other_currents(current: str) -> list[str]:
    return [item for item in ("0.03A", "1.1A", "1.9A") if item != current]


def overview_pass_rate_formula(pass_cell: str, sample_cell: str) -> str:
    return f'=IF({sample_cell}=0,"-",{pass_cell}/{sample_cell})'


def two_speed_result_formula(row: int, data_end: int, axle_label: str, this_name: str) -> str:
    s03 = _sheet_name(axle_label, "0.03A", this_name)
    s19 = _sheet_name(axle_label, "1.9A", this_name)

    def complete(sheet: str) -> str:
        cells = [_cross_cell(sheet, col, row, data_end, this_name) for col in "GJNQ"]
        return "AND(" + ",".join(f"ISNUMBER({cell})" for cell in cells) + ")"

    def fails(sheet: str) -> str:
        w = _cross_cell(sheet, "W", row, data_end, this_name)
        x = _cross_cell(sheet, "X", row, data_end, this_name)
        return f"N({w})+N({x})"

    return (
        f'=IF($D{row}="","",IF(AND({complete(s03)},{complete(s19)}),'
        f'IF({fails(s03)}+{fails(s19)}=0,"合格","不合格"),""))'
    )


def full_speed_result_formula(row: int, data_end: int, axle_label: str, this_name: str) -> str:
    sheets = {cur: _sheet_name(axle_label, cur, this_name) for cur in ("0.03A", "1.1A", "1.9A")}
    s03, s19 = sheets["0.03A"], sheets["1.9A"]

    def complete8() -> str:
        def four(sheet: str) -> str:
            cells = [_cross_cell(sheet, col, row, data_end, this_name) for col in "GJNQ"]
            return "AND(" + ",".join(f"ISNUMBER({cell})" for cell in cells) + ")"
        return f"AND({four(s03)},{four(s19)})"

    def count12(sheet: str) -> str:
        cells = [_cross_cell(sheet, col, row, data_end, this_name) for col in "FGHIJKMNOPQR"]
        return "SUM(" + ",".join(f"--ISNUMBER({cell})" for cell in cells) + ")"

    complete36 = "AND(" + ",".join(f"{count12(sheets[cur])}=12" for cur in ("0.03A", "1.1A", "1.9A")) + ")"
    fails = "+".join(
        f"N({_cross_cell(sheets[cur], 'V', row, data_end, this_name)})"
        for cur in ("0.03A", "1.1A", "1.9A")
    )

    def limits_ready(sheet: str) -> str:
        rebound = ",".join(f"ISNUMBER({_xl_sheet(sheet)}!{col}$19),ISNUMBER({_xl_sheet(sheet)}!{col}$21)" for col in "FGHIJK")
        compress = ",".join(f"ISNUMBER({_xl_sheet(sheet)}!{col}$19),ISNUMBER({_xl_sheet(sheet)}!{col}$21)" for col in "MNOPQR")
        return f"AND({rebound},{compress})"

    specs_ready = "AND(" + ",".join(limits_ready(sheets[cur]) for cur in ("0.03A", "1.1A", "1.9A")) + ")"
    return (
        f'=IF($D{row}="","",IF(NOT({specs_ready}),"-",IF({complete8()},'
        f'IF({complete36},IF({fails}=0,"合格","不合格"),"数据不完整"),"")))'
    )


def other_current_count_formula(sheet: str, col: str, row: int, data_end: int, this_name: str) -> str:
    return "=" + _cross_cell(sheet, col, row, data_end, this_name)


def _thin_border():
    from openpyxl.styles import Border, Side
    side = Side(style="thin", color="B8C4CC")
    return Border(left=side, right=side, top=side, bottom=side)


def _overshoot_fonts():
    """Header keeps bold; header and body share 微软雅黑 9 pt."""
    from openpyxl.styles import Font
    header = Font(name="微软雅黑", size=9, bold=True, color="31546D")
    body = Font(name="微软雅黑", size=9, color="18324B")
    return header, body


def style_overshoot_block(ws, data_end: int) -> None:
    """Unify thin borders and fonts on the 超差测点数 / 是否合格 block.

    Covers header rows 35-36, subtotal row 37 and data rows through data_end,
    columns T-AG (20-33). Does not touch the overall yield table at T3:Y6.

    Row 35 title groups are temporarily unmerged so every cell can be styled
    as a regular cell and the style is written into the workbook; MergedCell
    font/fill assignments are not reliably saved by openpyxl.
    """
    font_h, font_b = _overshoot_fonts()
    border = _thin_border()
    merged_refs = [
        str(mr)
        for mr in list(ws.merged_cells.ranges)
        if mr.min_row >= 35 and mr.max_row <= 36 and mr.min_col >= 20 and mr.max_col <= 33
    ]
    for ref in merged_refs:
        ws.unmerge_cells(ref)
    for r in range(35, data_end + 1):
        font = font_h if r <= 36 else font_b
        for col in range(20, 34):
            cell = ws.cell(r, col)
            cell.border = border
            cell.font = font
    for ref in merged_refs:
        ws.merge_cells(ref)


def write_overall_yield_table(ws, data_end: int) -> None:
    """Fixed overall yield table in the original T-column band (T3:Y6). COUNTIF, no SUBTOTAL."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    caption = ws["T3"]
    caption.value = "整体合格率"
    ws.merge_cells("T3:Y3")
    caption.font = Font(name="微软雅黑", size=11, bold=True, color="18324B")
    caption.alignment = Alignment(horizontal="left", vertical="center")

    headers = ("口径", "样本", "合格", "不合格", "数据不完整", "合格率")
    rows = (("两电两速", "AF"), ("全电全速", "AG"))
    fill_h = PatternFill("solid", fgColor="EDF4F8")
    fill_b = PatternFill("solid", fgColor="FFFFFF")
    font_h = Font(name="微软雅黑", size=10, bold=True, color="31546D")
    font_b = Font(name="微软雅黑", size=10, color="18324B")
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    border = _thin_border()
    for i, title in enumerate(headers):
        cell = ws.cell(4, 20 + i, title)
        cell.fill = fill_h
        cell.font = font_h
        cell.alignment = align
        cell.border = border
    start, end = DATA_START, data_end
    two_sample = (
        f'=COUNTIF(AF{start}:AF{end},"合格")+COUNTIF(AF{start}:AF{end},"不合格")'
    )
    for offset, (label, col) in enumerate(rows):
        r = 5 + offset
        # 全电全速分母只计可判定或数据不完整的行；缺标准（显示「-」）不计入，避免写成 0%。
        full_sample = (
            f'=COUNTIF(AG{start}:AG{end},"合格")+COUNTIF(AG{start}:AG{end},"不合格")'
            f'+COUNTIF(AG{start}:AG{end},"数据不完整")'
        )
        vals = [
            label,
            two_sample if offset == 0 else full_sample,
            f'=COUNTIF({col}{start}:{col}{end},"合格")',
            f'=COUNTIF({col}{start}:{col}{end},"不合格")',
            f'=COUNTIF({col}{start}:{col}{end},"数据不完整")',
            overview_pass_rate_formula(f"V{r}", f"U{r}"),
        ]
        for i, val in enumerate(vals):
            cell = ws.cell(r, 20 + i, val)
            cell.fill = fill_b
            cell.font = font_b
            cell.alignment = align
            cell.border = border
            if i == 5:
                cell.number_format = "0.00%"


def write_overshoot_headers(ws, current: str, axle_label: str) -> None:
    """Expand the original T-Y block: 超差测点数 + cross-current + pass/fail."""
    from openpyxl.styles import Alignment, PatternFill

    others = other_currents(current)
    two_label = "本电流两速超差测点数" + ("（对照）" if current == "1.1A" else "")
    groups = [
        (20, 22, "本电流全速超差测点数"),
        (23, 25, two_label),
        (26, 28, f"{others[0]}全速超差测点数"),
        (29, 31, f"{others[1]}全速超差测点数"),
        (32, 32, "两电两速是否合格"),
        (33, 33, "全电全速是否合格"),
    ]
    fill = PatternFill("solid", fgColor="DCE8F0")
    font, _body_font = _overshoot_fonts()
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for c1, c2, title in groups:
        for col in range(c1, c2 + 1):
            cell = ws.cell(35, col)
            if col == c1:
                cell.value = title
            cell.fill = fill
            cell.font = font
            cell.alignment = align
            cell.border = _thin_border()
        if c2 > c1:
            ws.merge_cells(start_row=35, start_column=c1, end_row=35, end_column=c2)
    sub = ("复原", "压缩", "合计")
    sub_fill = PatternFill("solid", fgColor="EDF4F8")
    for base in (20, 23, 26, 29):
        for i, name in enumerate(sub):
            cell = ws.cell(36, base + i, name)
            cell.value = name
            cell.fill = sub_fill
            cell.font = font
            cell.alignment = align
            cell.border = _thin_border()
    for col in (32, 33):
        cell = ws.cell(36, col)
        cell.value = None
        cell.fill = sub_fill
        cell.font = font
        cell.alignment = align
        cell.border = _thin_border()
    # clear leftover template labels such as AB9 全电合格率
    for r in range(1, 35):
        for col in range(26, 34):
            if r == 3 and 20 <= col <= 25:
                continue
            ws.cell(r, col).value = None
    for col in range(20, 26):
        # keep T3:Y6 overview written later / earlier
        pass


def write_detail_formulas(ws, r: int, data_end: int, axle_label: str, current: str, this_name: str) -> None:
    others = other_currents(current)
    for i, cur in enumerate(others):
        sheet = _sheet_name(axle_label, cur, this_name)
        base = 26 + i * 3
        for j, src in enumerate("TUV"):
            ws.cell(r, base + j).value = other_current_count_formula(sheet, src, r, data_end, this_name)
    ws.cell(r, 32).value = two_speed_result_formula(r, data_end, axle_label, this_name)
    ws.cell(r, 33).value = full_speed_result_formula(r, data_end, axle_label, this_name)


def write_subtotals(ws, data_end: int) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill

    for col in range(20, 32):  # T-AE numeric counts
        L = get_column_letter(col)
        ws[f"{L}37"] = f"=SUBTOTAL(9,{L}{DATA_START}:{L}{data_end})"
    # 其他电流合计行与本电流合计行同一格式：底纹、居中。不改公式口径。
    # Always build a new PatternFill; do not reuse a StyleProxy.
    fill = PatternFill("solid", fgColor="EDF4F8")
    align = Alignment(horizontal="center", vertical="center")
    font = Font(name="微软雅黑", size=10, bold=True, color="18324B")
    border = _thin_border()
    for col in range(20, 32):
        cell = ws.cell(37, col)
        cell.fill = fill
        cell.alignment = align
        cell.font = font
        cell.border = border


def _strip_font_color_legend(drawing_xml: str) -> str:
    pattern = re.compile(r"<xdr:twoCellAnchor\b[^>]*>[\s\S]*?</xdr:twoCellAnchor>", re.I)

    def keep(match: re.Match) -> str:
        block = match.group(0)
        if "字体黄色" in block or "小于下偏差" in block or "大于上偏差" in block:
            return ""
        return block

    return pattern.sub(keep, drawing_xml)


def _set_current_print_settings(ws, sample_count: int) -> None:
    """Fit the populated current sheet on one A3 landscape page."""
    populated_rows = max(int(sample_count), 0)
    print_end_row = DATA_START - 1 + populated_rows
    last_col = get_column_letter(PRINT_LAST_COL)
    ws.print_area = f"A1:{last_col}{print_end_row}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True



def collapse_stat_block(ws) -> None:
    """Group only statistics rows 23-30 under the median row (31).

    Upper/Nominal/Lower rows 18-21 remain visible for the chart limit series.
    """
    outline = ws.sheet_properties.outlinePr
    if outline is None:
        from openpyxl.worksheet.properties import Outline
        ws.sheet_properties.outlinePr = Outline(summaryBelow=True, summaryRight=True)
    else:
        outline.summaryBelow = True
    current = ws.sheet_format.outlineLevelRow or 0
    ws.sheet_format.outlineLevelRow = max(int(current), 1)
    for r in range(23, 31):
        dim = ws.row_dimensions[r]
        dim.outlineLevel = 1
        dim.hidden = True
    for r in range(19, 22):
        dim = ws.row_dimensions[r]
        dim.outlineLevel = 0
        dim.hidden = False
    ws.row_dimensions[31].collapsed = True
    ws.row_dimensions[31].hidden = False


def nominal_midpoint_formula(upper_ref: str, lower_ref: str) -> str:
    """Midpoint of Upper/Lower; blank when either bound is empty (avoid #VALUE!)."""
    return f'=IF(OR({upper_ref}="",{lower_ref}=""),"",({upper_ref}+{lower_ref})/2)'


def is_mx11_product(product) -> bool:
    """True only for the catalog product 小米 MX11 (id=xiaomi)."""
    if not product:
        return False
    return str(product.get("id") or "") == "xiaomi"


def show_mx11_production_marks(current: str, drawing: str = "", product=None) -> bool:
    """量产电流 checkmarks only on a real MX11 sheet at 0.03A / 1.9A."""
    if current not in MX11_CURRENTS:
        return False
    if product is None:
        try:
            from product_catalog import product_for_drawing
            product = product_for_drawing(drawing or "")
        except Exception:
            product = None
    return is_mx11_product(product)


def customer_project_title(customer: str = "", project: str = "") -> str:
    """Join 客户-项目, skipping empty parts so the title never becomes '-客户'."""
    parts = [str(part or "").strip() for part in (customer, project)]
    return "-".join(part for part in parts if part)


def product_header_fields(product=None, drawing=None) -> tuple[str, str]:
    """Customer / project for the current-sheet header, from the sheet's 图号.

    A name like 「小米 MX11」 becomes customer 小米, project MX11.
    Optional product['customer'] / product['project'] fields win when present.
    Lookup follows E12 / drawing; never falls back to active_product().
    """
    if product is None and drawing:
        try:
            from product_catalog import product_for_drawing
            product = product_for_drawing(drawing) or {}
        except Exception:
            product = {}
    elif product is None:
        product = {}
    customer = str((product or {}).get("customer") or "").strip()
    project = str((product or {}).get("projectName") or (product or {}).get("project") or "").strip()
    name = str((product or {}).get("name") or "").strip()
    if not customer or not project:
        parts = name.split(None, 1)
        if not customer and parts:
            customer = parts[0]
        if not project and len(parts) > 1:
            project = parts[1]
    return customer, project


def write_overall_yield_meta(ws, product_names="", project_names="", drawings=None, batch_label="") -> None:
    """Write 整体合格率 remarks under the yield table: 产品项目 / 图号 / 批次.

    Does not change the T3 title or the T4:Y6 numbers and formulas.
    Multiple 图号 each take their own row. 批次 uses the provided batch or
    time-range label, not a six-digit token split from the serial.
    """
    from openpyxl.styles import Alignment, Font, PatternFill

    drawings = [d for d in list(drawings or []) if d]
    # 产品项目用配置中的标准名称；没有标准名称时再用项目名。
    product_text = str(product_names or "").strip() or str(project_names or "").strip()
    batch_text = str(batch_label or "").strip()
    rows_spec = [("产品项目", product_text or "—")]
    if drawings:
        rows_spec.append(("图号", drawings[0]))
        for extra in drawings[1:]:
            rows_spec.append(("", extra))
    else:
        rows_spec.append(("图号", "—"))
    rows_spec.append(("批次", batch_text or "—"))
    label_font = Font(name="微软雅黑", size=10, bold=True, color="31546D")
    value_font = Font(name="微软雅黑", size=10, color="18324B")
    fill = PatternFill("solid", fgColor="F7FAFC")
    align_l = Alignment(horizontal="left", vertical="center", wrap_text=True)
    border = _thin_border()
    start = 8
    head = ws.cell(start, 20, "备注")
    ws.merge_cells(start_row=start, start_column=20, end_row=start, end_column=25)
    head.font = Font(name="微软雅黑", size=10, bold=True, color="18324B")
    head.fill = PatternFill("solid", fgColor="EDF4F8")
    head.alignment = Alignment(horizontal="left", vertical="center")
    head.border = border
    for i in range(21, 26):
        cell = ws.cell(start, i)
        cell.fill = PatternFill("solid", fgColor="EDF4F8")
        cell.border = border
    for offset, (label, value) in enumerate(rows_spec):
        r = start + 1 + offset
        lab = ws.cell(r, 20, label)
        lab.font = label_font
        lab.fill = fill
        lab.alignment = align_l
        lab.border = border
        val = ws.cell(r, 21, value)
        ws.merge_cells(start_row=r, start_column=21, end_row=r, end_column=25)
        val.font = value_font
        val.fill = fill
        val.alignment = align_l
        val.border = border
        for col in range(22, 26):
            cell = ws.cell(r, col)
            cell.fill = fill
            cell.border = border


def build_template_current_sheet(wb, tpl, name: str, axle_label: str, current: str,
                                 rows, drawing: str, speeds, speed_key, date_text=None, reserve=True,
                                 header_info=None):
    ws = wb.copy_worksheet(tpl)
    ws.title = name
    data_end = sheet_data_end(len(rows), reserve)
    _copy_sheet_extras(tpl, ws, data_end)

    # ---- header fields follow E12 图号, not the active product ----
    customer, project = product_header_fields(drawing=drawing or "")
    ws["E6"] = customer
    ws["E7"] = project
    ws["E8"] = axle_label
    ws["E9"] = current
    # Drop the template's leftover 阀系代码 row (C10/E10 were hardcoded RD44).
    for col in "CDE":
        ws[f"{col}10"] = None
    for r in range(9, 5, -1):
        for col in ("C", "E"):
            source = ws[f"{col}{r}"]
            dest = ws[f"{col}{r+1}"]
            dest.value = source.value
            dest._style = copy.copy(source._style)
            source.value = None
    ws.row_dimensions[10].hidden = False
    if date_text:
        ws["E11"] = date_text
    # 图号 row 12 styled like row 11 (日期)
    ws["C12"]._style = copy.copy(ws["C11"]._style)
    ws["D12"]._style = copy.copy(ws["D11"]._style)
    ws["E12"]._style = copy.copy(ws["E11"]._style)
    ws["C12"] = "图号Drawing:"
    ws.merge_cells("C12:D12")
    ws["E12"] = drawing or ""

    # ---- MX11 production criterion markers: 0.03/1.9 A × 0.131/0.524 m/s ----
    # The source template is a 1.9 A sheet.  Remove its marker styling first so
    # cloned 1.1 A sheets cannot look like production-criterion sheets.
    normal_style_sources = {7: 6, 10: 9, 14: 13, 17: 16}
    for col, normal_col in normal_style_sources.items():
        ws.cell(17, col)._style = copy.copy(ws.cell(17, normal_col)._style)
        ws.cell(18, col)._style = copy.copy(ws.cell(18, normal_col)._style)
        ws.cell(18, col).value = None
    # ---- Upper / Lower via 标准索引, Nominal stays midpoint ----
    for i, speed in enumerate(speeds):
        for direction, cols in (("R", REBOUND_COLS), ("C", COMPRESS_COLS)):
            col = cols[i]
            L = get_column_letter(col)
            ws.cell(19, col).value = limit_formula("G", direction, speed_key[speed])
            ws.cell(21, col).value = limit_formula("H", direction, speed_key[speed])
            ws.cell(20, col).value = nominal_midpoint_formula(f"{L}19", f"{L}21")

    # ---- statistics ranges → dynamic data end (minimum row 2037) ----
    for row in range(23, 31):
        for col in REBOUND_COLS + COMPRESS_COLS:
            c = ws.cell(row, col)
            if isinstance(c.value, str) and c.value.startswith("="):
                c.value = _extend_range_text(c.value, data_end)
    # CpK is row 30; row 31 is the first blank statistics row in the template.
    ws["E31"]._style = copy.copy(ws["E30"]._style)
    ws["E31"] = "批次中位数 Median"
    ws["E31"].alignment = copy.copy(ws["E30"].alignment)
    ws["E31"].alignment = ws["E31"].alignment.copy(shrinkToFit=True)
    ws.row_dimensions[MEDIAN_ROW].height = ws.row_dimensions[30].height
    for col in REBOUND_COLS + COMPRESS_COLS:
        L = get_column_letter(col)
        ws.cell(MEDIAN_ROW, col)._style = copy.copy(ws.cell(30, col)._style)
        ws.cell(MEDIAN_ROW, col).value = f'=IFERROR(MEDIAN(${L}$38:${L}${data_end}),"")'
        ws.cell(MEDIAN_ROW, col).number_format = '#,##0'
    from openpyxl.styles import Border, Side
    thin = Side(style="thin", color="B7C6D0")
    for row in ws.iter_rows(min_row=23, max_row=31, min_col=5, max_col=18):
        for cell in row:
            cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
    write_overshoot_headers(ws, current, axle_label)
    write_overall_yield_table(ws, data_end)
    from product_catalog import product_for_drawing
    import re
    from drawing_codes import drawing_no_from_serial
    header_info = header_info or {}
    display_drawings = list(dict.fromkeys(filter(None, (drawing_no_from_serial(r.get("serial")) for r in rows))))
    if not display_drawings:
        display_drawings = list(dict.fromkeys(filter(None, header_info.get("drawings") or [])))
    products = [product_for_drawing(d) or {} for d in display_drawings]
    names = "、".join(dict.fromkeys(p["name"] for p in products if p.get("name"))) or str(header_info.get("product_names") or "").strip()
    projects = "、".join(dict.fromkeys(p["projectName"] for p in products if p.get("projectName"))) or str(header_info.get("project_names") or "").strip()
    if display_drawings:
        ws["E12"] = display_drawings[0]
        if len(display_drawings) > 1:
            ws["E13"] = "、".join(display_drawings[1:])
    ws["E8"] = projects or project
    # C3 formula in the template is =" "&E6&"-"&E7. After the header-row shift,
    # E6 is empty and E7 holds 客户, which produced titles like "-小米".
    # Write 客户-项目 directly after the header fields are finalized.
    ws["C3"] = customer_project_title(customer, projects or project)
    write_overall_yield_meta(
        ws,
        product_names=names,
        project_names=projects,
        drawings=display_drawings,
        batch_label=(header_info or {}).get("batch_label") or "",
    )
    write_subtotals(ws, data_end)

    # ---- data rows: clear template sample, style through the dynamic end, fill ----
    # The bottom-border style of template row 167 moves to the new last row;
    # intervening rows take the template's regular data-row style (row 166).
    _copy_row_style(ws, TPL_DATA_END, data_end)
    for r in range(TPL_DATA_END, data_end):
        _copy_row_style(ws, TPL_DATA_END - 1, r)
    for r in range(DATA_START, data_end + 1):
        for col in range(4, 34):
            ws.cell(r, col).value = None
        ws.cell(r, 3).value = r - DATA_START + 1
        rec = rows[r - DATA_START] if r - DATA_START < len(rows) else None
        if rec:
            ws.cell(r, 4).value = rec.get("serial") or ""
            values = list(rec.get("values") or [])
            values += [None] * (12 - len(values))
            for i, v in enumerate(values[:6]):
                ws.cell(r, REBOUND_COLS[i]).value = v
            for i, v in enumerate(values[6:12]):
                ws.cell(r, COMPRESS_COLS[i]).value = v
        for L, f in fail_formulas(r).items():
            ws[f"{L}{r}"] = f
        write_detail_formulas(ws, r, data_end, axle_label, current, name)
    if data_end < TPL_DATA_END:
        ws.delete_rows(data_end + 1, TPL_DATA_END - data_end)
    # Serial column (D): left-align every product and reserved row.
    # Template D38-D87 is general; D88-D167 and styles copied from row 167 are center.
    # Header D37 keeps the template header alignment (center).
    serial_align = Alignment(horizontal="left", vertical="center")
    for r in range(DATA_START, data_end + 1):
        ws.cell(r, 4).alignment = serial_align
    rewrite_measurement_conditional_formatting(ws, data_end)
    # 超差测点数与是否合格列：表头、合计、数据统一细边框和字体，避免左右不一致。
    style_overshoot_block(ws, data_end)
    # no helper columns: charts reference visible F:R directly
    # template row 167 (bottom border) style now lives on the dynamic end
    ws.auto_filter.ref = f"B37:{get_column_letter(PRINT_LAST_COL)}{data_end}"
    for col in range(20, 34):
        ws.column_dimensions[get_column_letter(col)].width = 12
    # Move only the limits block. Statistics, print area and product rows retain their anchors.
    for merge in list(ws.merged_cells.ranges):
        if merge.min_row == 18 and merge.max_row == 21 and merge.min_col == 3:
            label = ws["C18"].value
            ws.unmerge_cells(str(merge))
            ws.merge_cells(start_row=18, start_column=3, end_row=20, end_column=merge.max_col)
            ws["C18"] = label
    for col in range(5, 19):
        for r in range(18, 21):
            src = ws.cell(r+1, col)
            dst = ws.cell(r, col)
            dst.value, dst._style = src.value, copy.copy(src._style)
        ws.cell(21, col).value = None
    for r in range(18, 21):
        ws.row_dimensions[r].hidden = False
        ws.row_dimensions[r].outlineLevel = 0
    def move_limits(formula):
        return re.sub(r"(?<![A-Z])([F-R]\$?)(19|20|21)(?![0-9])",
                      lambda m: m[1] + str(int(m[2])-1), formula)
    for cell in ws._cells.values():
        if cell.data_type == "f":
            cell.value = move_limits(cell.value)
    for cond in ws.conditional_formatting:
        for rule in cond.rules:
            if rule.formula:
                rule.formula = [move_limits(f) for f in rule.formula]
    _set_current_print_settings(ws, len(rows))
    return ws


def abs_force_tone(value, bound_a, bound_b) -> str:
    """Display tone from |F| vs |Upper|/|Lower|. Not official 判定."""
    if value is None or bound_a is None or bound_b is None:
        return "in"
    try:
        force = abs(float(value))
        hi = max(abs(float(bound_a)), abs(float(bound_b)))
        lo = min(abs(float(bound_a)), abs(float(bound_b)))
    except (TypeError, ValueError):
        return "in"
    if force > hi:
        return "high"
    if force < lo:
        return "low"
    return "in"


def rewrite_measurement_conditional_formatting(ws, data_end: int = DATA_END) -> None:
    """Keep CpK/duplicate rules. Color 超差格 by |F|: too large red, too small yellow."""
    preserved = []
    for cf_range in ws.conditional_formatting:
        sqref = str(cf_range.sqref)
        if sqref == "F30:R30" or sqref.startswith("D38:D"):
            preserved.append((sqref, [copy.deepcopy(rule) for rule in cf_range.rules]))
    ws.conditional_formatting = ConditionalFormattingList()
    for sqref, rules in preserved:
        for rule in rules:
            ws.conditional_formatting.add(sqref, rule)

    # Use opaque ARGB and mirror the color into both sides of the differential
    # pattern. Excel reads fgColor for a solid conditional fill; WPS writes and
    # reads bgColor for the same rule. Keeping both makes the rule portable.
    fill_high = PatternFill("solid", fgColor="FFFF3939", bgColor="FFFF3939")
    fill_low = PatternFill("solid", fgColor="FFFFFF00", bgColor="FFFFFF00")
    high_f = (
        'AND(ISNUMBER({c}38),ISNUMBER({c}$19),ISNUMBER({c}$21),'
        'ABS({c}38)>MAX(ABS({c}$19),ABS({c}$21)))'
    )
    low_f = (
        'AND(ISNUMBER({c}38),ISNUMBER({c}$19),ISNUMBER({c}$21),'
        'ABS({c}38)<MIN(ABS({c}$19),ABS({c}$21)))'
    )
    force_rules = (
        (f"F38:K{data_end}", high_f.format(c="F"), fill_high),
        (f"F38:K{data_end}", low_f.format(c="F"), fill_low),
        (f"M38:R{data_end}", high_f.format(c="M"), fill_high),
        (f"M38:R{data_end}", low_f.format(c="M"), fill_low),
    )
    for sqref, formula, fill in force_rules:
        ws.conditional_formatting.add(sqref, FormulaRule(formula=[formula], fill=fill))


# --------------------------------------------------------------------------
# Package-level injection of the template drawing + chart
# --------------------------------------------------------------------------
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_DRAWING = NS_REL + "/drawing"
CT_DRAWING = "application/vnd.openxmlformats-officedocument.drawing+xml"
CT_CHART = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
CT_CHARTSTYLE = "application/vnd.ms-office.chartstyle+xml"
CT_CHARTCOLORS = "application/vnd.ms-office.chartcolorstyle+xml"


def _read_template_parts():
    with zipfile.ZipFile(TEMPLATE_PATH) as z:
        return {
            "drawing": z.read("xl/drawings/drawing1.xml").decode("utf-8"),
            "chart": z.read("xl/charts/chart1.xml").decode("utf-8"),
            "style": z.read("xl/charts/style1.xml"),
            "colors": z.read("xl/charts/colors1.xml"),
            "image": z.read("xl/media/image1.png"),
        }


def _sheet_ref(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def _set_y_axis_bounds(chart_xml: str, axis_min: float, axis_max: float) -> str:
    """Set explicit bounds on the template's left (force) value axis."""
    if not axis_min < 0 < axis_max:
        raise ValueError(f"invalid force-axis bounds: {axis_min}, {axis_max}")

    def replace_axis(match):
        block = match.group(0)
        if '<c:axPos val="l"/>' not in block:
            return block

        def replace_scaling(scaling_match):
            scaling = re.sub(r'<c:(?:min|max) val="[^"]+"/>', "", scaling_match.group(0))
            bounds = f'<c:min val="{axis_min:g}"/><c:max val="{axis_max:g}"/>'
            return scaling.replace("</c:scaling>", bounds + "</c:scaling>")

        return re.sub(r"<c:scaling>.*?</c:scaling>", replace_scaling, block, count=1, flags=re.S)

    return re.sub(r"<c:valAx>.*?</c:valAx>", replace_axis, chart_xml, flags=re.S)


def _ensure_x_axis_max(chart_xml: str, x_max: float = 1.1) -> str:
    """Keep the template's fixed X max (1.1). Add it only if the bottom axis has none."""
    def replace_axis(match):
        block = match.group(0)
        if '<c:axPos val="b"/>' not in block:
            return block
        if re.search(r"<c:scaling>.*?<c:max val=", block, flags=re.S):
            return block

        def replace_scaling(scaling_match):
            return scaling_match.group(0).replace(
                "</c:scaling>", f'<c:max val="{x_max:g}"/></c:scaling>'
            )

        return re.sub(r"<c:scaling>.*?</c:scaling>", replace_scaling, block, count=1, flags=re.S)

    return re.sub(r"<c:valAx>.*?</c:valAx>", replace_axis, chart_xml, flags=re.S)


def _stack_guide_chart(head: str, samples_xml: str, guides_xml: str, tail: str) -> str:
    """Put limit/median series in a later scatterChart so WPS paints them on top.

    A later plot group in the same plotArea shares the existing axes and is
    drawn above the sample group.  Falling back to appending series still
    keeps idx/order last if the template tail does not match.
    """
    m = re.match(
        r'(<c:dLbls>.*?</c:dLbls>)(<c:axId val="[^"]+"/>)(<c:axId val="[^"]+"/>)</c:scatterChart>(.*)',
        tail,
        re.S,
    )
    if not m:
        return head + samples_xml + guides_xml + tail
    dlbls, ax1, ax2, rest = m.groups()
    style = "smoothMarker"
    sm = re.search(r'<c:scatterStyle val="([^"]+)"/>', head)
    if sm:
        style = sm.group(1)
    vary = "0"
    vm = re.search(r'<c:varyColors val="([^"]+)"/>', head)
    if vm:
        vary = vm.group(1)
    first = f"{samples_xml}{dlbls}{ax1}{ax2}</c:scatterChart>"
    second = (
        f'<c:scatterChart><c:scatterStyle val="{style}"/>'
        f'<c:varyColors val="{vary}"/>{guides_xml}{dlbls}{ax1}{ax2}</c:scatterChart>'
    )
    return head + first + second + rest



def _set_plot_vis_hidden_cells(chart_xml: str) -> str:
    """Plot hidden helper columns (AA:AM). Excel/WPS skip them when plotVisOnly=1.

    Keep AA:AM hidden and cell-referenced; this only flips the chart flag
    "show data in hidden rows and columns". Leave dispBlanksAs=gap for the L break.
    """
    if re.search(r"<c:plotVisOnly\b", chart_xml):
        return re.sub(
            r'<c:plotVisOnly[^/]*/>',
            '<c:plotVisOnly val="0"/>',
            chart_xml,
            count=1,
        )
    if "<c:dispBlanksAs" in chart_xml:
        return chart_xml.replace("<c:dispBlanksAs", '<c:plotVisOnly val="0"/><c:dispBlanksAs', 1)
    return chart_xml.replace("</c:chart>", '<c:plotVisOnly val="0"/></c:chart>', 1)



_PLOT_SPEEDS_13 = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048, None,
                   0.052, 0.131, 0.262, 0.393, 0.524, 1.048)


def _plot_col_letter(index: int) -> str:
    return get_column_letter(6 + index)


def _is_export_outlier(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) > FORCE_EXPORT_THRESHOLD_N


def _y_formula_segments(raw_vals) -> list[tuple[int, int]]:
    """t227: sample series always cite the full visible F:R span, including outliers."""
    return [(0, 12)]


def _cell_range_ref(sheet_ref: str, start: int, end: int, row: int) -> str:
    a = _plot_col_letter(start)
    if start == end:
        return f"{sheet_ref}${a}${row}"
    return f"{sheet_ref}${a}${row}:${_plot_col_letter(end)}${row}"


def _inject_axis_cache(xml: str, tag: str, vals) -> str:
    if not vals:
        return xml
    pts = "".join(
        f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>'
        for i, v in enumerate(vals) if v is not None
    )
    needle = f"</c:f></c:numRef></c:{tag}>"
    cache = (
        f'</c:f><c:numCache><c:formatCode>General</c:formatCode>'
        f'<c:ptCount val="{len(vals)}"/>{pts}</c:numCache></c:numRef></c:{tag}>'
    )
    return xml.replace(needle, cache, 1)


def plot_series_cache(vals) -> list:
    """numCache for F:R: drop only the L-gap; keep over-threshold numbers (t227)."""
    out = []
    src = list(vals or [])
    for i in range(13):
        src_col = 6 + i
        if src_col == 12:
            out.append(None)
            continue
        v = src[i] if i < len(src) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(v)
        else:
            out.append(None)
    return out


def build_chart_xml(template_chart: str, sheet_name: str, position_label: str, current: str,
                    sample_cache=None, axis_min=-1000, axis_max=1000,
                    sample_count=None, raw_cache=None, reserve=True) -> str:
    """Return chart XML with cell-linked F:R product series for actual+100 rows, plus 3 guides."""
    head, rest = template_chart.split("<c:ser>", 1)
    body = "<c:ser>" + rest
    sers = re.findall(r"<c:ser>.*?</c:ser>", body, re.S)
    tail = body[body.rfind("</c:ser>") + len("</c:ser>"):]
    limits, samples = sers[:3], sers[3:]
    ref = _sheet_ref(sheet_name) + "!"

    def retarget(xml: str) -> str:
        return xml.replace(TEMPLATE_SHEET + "!", ref)

    def strip_ycache(xml: str) -> str:
        return re.sub(r"(<c:yVal><c:numRef><c:f>[^<]*</c:f>)<c:numCache>.*?</c:numCache>", r"\1", xml, flags=re.S)
    def strip_xcache(xml: str) -> str:
        return re.sub(r"(<c:xVal><c:numRef><c:f>[^<]*</c:f>)<c:numCache>.*?</c:numCache>", r"\1", xml, flags=re.S)

    def strip_txcache(xml: str) -> str:
        return re.sub(r"(<c:tx><c:strRef><c:f>[^<]*</c:f>)<c:strCache>.*?</c:strCache>", r"\1", xml, flags=re.S)

    def set_order(xml: str, order: int) -> str:
        return re.sub(r'<c:order val="\d+"/>', f'<c:order val="{order}"/>', xml, count=1)

    def set_idx(xml: str, idx: int) -> str:
        return re.sub(r'<c:idx val="\d+"/>', f'<c:idx val="{idx}"/>', xml, count=1)

    def inject_ycache(xml: str, vals) -> str:
        if not vals:
            return xml
        pts = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(vals) if v is not None)
        return xml.replace(
            "</c:f></c:numRef></c:yVal>",
            f'</c:f><c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="13"/>{pts}</c:numCache></c:numRef></c:yVal>',
            1,
        )

    def literal_y_values(xml: str, vals) -> str:
        """Use sanitized values as the sample series' authoritative data."""
        pts = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(vals) if v is not None)
        literal = f'<c:numLit><c:formatCode>General</c:formatCode><c:ptCount val="13"/>{pts}</c:numLit>'
        return re.sub(r"<c:yVal><c:numRef>.*?</c:numRef></c:yVal>",
                      f"<c:yVal>{literal}</c:yVal>", xml, count=1, flags=re.S)

    def median_cache(cache) -> list | None:
        cols: list[list] = [[] for _ in range(13)]
        for vals in (cache or {}).values():
            for i, v in enumerate(vals[:13]):
                if (isinstance(v, (int, float)) and not isinstance(v, bool)
                        and abs(v) <= FORCE_EXPORT_THRESHOLD_N):
                    cols[i].append(v)
        if not any(cols):
            return None
        out_vals = []
        for col in cols:
            if not col:
                out_vals.append(None)
                continue
            s = sorted(col)
            mid = len(s) // 2
            out_vals.append(s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2)
        return out_vals

    upper, nominal, lower = (strip_txcache(strip_ycache(retarget(s))) for s in limits)
    upper = re.sub(r"(\$[EFR]\$)19\b", r"\g<1>18", upper)
    lower = re.sub(r"(\$[EFR]\$)21\b", r"\g<1>20", lower)
    # Reuse the template Nominal series styling, but point it at the batch
    # median row.  The row-20 midpoint remains present in the worksheet.
    # Upper, Lower and Median must sit above all sample series: keep the
    # highest idx/order, and put them in a second scatterChart (see
    # _stack_guide_chart).  idx/order alone is not enough in WPS when a
    # sheet has hundreds of sample series.
    nominal = nominal.replace('<a:srgbClr val="FF0000"/>', '<a:srgbClr val="0070C0"/>', 1)
    nominal = re.sub(r'(<c:marker>.*?</c:marker>)',
                     lambda m: re.sub(r'<a:schemeClr val="accent2"/>', '<a:srgbClr val="0070C0"/>', m.group(1)),
                     nominal, count=1, flags=re.S)
    nominal = re.sub(r'(<c:tx><c:strRef><c:f>)[^<]*(</c:f>)',
                     rf'\g<1>{ref}$E${MEDIAN_ROW}\g<2>', nominal, count=1)
    nominal = re.sub(r'(<c:yVal><c:numRef><c:f>)[^<]*(</c:f>)',
                     rf'\g<1>{ref}$F${MEDIAN_ROW}:$R${MEDIAN_ROW}\g<2>', nominal, count=1)
    cached_count = max((row - DATA_START + 1 for row in (sample_cache or {})), default=0)
    actual_count = max(int(sample_count) if sample_count is not None else cached_count, cached_count)
    def _finish_ser(xml: str, idx: int) -> str:
        xml = set_idx(xml, idx)
        xml = set_order(xml, idx)
        if re.search(r'<c:smooth ', xml):
            xml = re.sub(r'<c:smooth val="[^"]*"/>', '<c:smooth val="0"/>', xml)
        else:
            xml = xml.replace("</c:ser>", '<c:smooth val="0"/></c:ser>', 1)
        return xml

    out = []
    series_idx = 0
    for k in range((sheet_data_end(actual_count, reserve) - DATA_START + 1)):
        row = DATA_START + k
        raw_vals = (raw_cache or {}).get(row) or (sample_cache or {}).get(row)
        plot_vals = plot_series_cache(raw_vals) if raw_vals is not None else [None] * 13
        s = samples[k % len(samples)]
        s = re.sub(r"<c:tx><c:strRef><c:f>[^<]*</c:f>", f"<c:tx><c:strRef><c:f>{ref}$C${row}</c:f>", s, count=1)
        s = re.sub(r"(<c:xVal><c:numRef><c:f>)[^<]*(</c:f>)", rf"\g<1>{ref}$F$17:$R$17\g<2>", s, count=1)
        s = re.sub(r"(<c:yVal><c:numRef><c:f>)[^<]*(</c:f>)", rf"\g<1>{ref}$F${row}:$R${row}\g<2>", s, count=1)
        s = strip_txcache(strip_xcache(strip_ycache(retarget(s))))
        s = inject_ycache(s, plot_vals)
        s = _finish_ser(s, series_idx)
        out.append(s)
        series_idx += 1

    guide_base = (sheet_data_end(actual_count, reserve) - DATA_START + 1)
    upper = set_idx(set_order(upper, guide_base), guide_base)
    lower = set_idx(set_order(lower, guide_base + 1), guide_base + 1)
    nominal = set_idx(set_order(nominal, guide_base + 2), guide_base + 2)
    guides_xml = "".join([upper, lower, inject_ycache(nominal, median_cache(sample_cache))])
    head = retarget(head)
    # title runs: 「后减」 + 「-1.9A」
    head = head.replace("<a:t>后减</a:t>", f"<a:t>{escape(position_label)}</a:t>", 1)
    head = head.replace("<a:t>-1.9A</a:t>", f"<a:t>-{escape(current)}</a:t>", 1)
    chart_xml = _stack_guide_chart(head, "".join(out), guides_xml, retarget(tail))
    chart_xml = _set_y_axis_bounds(chart_xml, axis_min, axis_max)
    chart_xml = _ensure_x_axis_max(chart_xml)
    return chart_xml


def _set_row_xml_attrs(xml: str, row: int, **attrs) -> str:
    pattern = rf'(<row r="{row}")([^>]*?)(/?)>'

    def repl(match):
        start, rest, selfclose = match.group(1), match.group(2), match.group(3)
        for key, val in attrs.items():
            if re.search(rf'\b{key}="', rest):
                rest = re.sub(rf'\b{key}="[^"]*"', f'{key}="{val}"', rest)
            else:
                rest += f' {key}="{val}"'
        return f"{start}{rest}{selfclose}>"

    updated, n = re.subn(pattern, repl, xml, count=1)
    if n != 1:
        raise RuntimeError(f"row {row} not found in sheet XML")
    return updated


def apply_stat_group_xml(sx: str) -> str:
    """Fold rows 23-30 into row 31 in the saved worksheet XML.

    openpyxl does not reliably persist outline flags on sheets cloned from the
    reference template, so the grouping is written here after save.
    """
    def enrich_format(match):
        tag = match.group(0)
        if "outlineLevelRow=" in tag:
            return re.sub(r'outlineLevelRow="[^"]*"', 'outlineLevelRow="1"', tag)
        if tag.endswith("/>"):
            return tag[:-2] + ' outlineLevelRow="1"/>'
        return tag[:-1] + ' outlineLevelRow="1">'

    sx = re.sub(r"<sheetFormatPr\b[^>]*?/?>", enrich_format, sx, count=1)
    for r in range(19, 22):
        sx = _set_row_xml_attrs(sx, r, outlineLevel="0", hidden="0")
    for r in range(23, 31):
        sx = _set_row_xml_attrs(sx, r, outlineLevel="1", hidden="1")
    return _set_row_xml_attrs(sx, 31, collapsed="1")


def inject_template_drawings(xlsx_path: Path, sheets):
    """sheets: list of dicts {name, position_label, current, cache}."""
    xlsx_path = Path(xlsx_path)
    parts = _read_template_parts()
    with zipfile.ZipFile(xlsx_path) as zin:
        files = {i.filename: zin.read(i.filename) for i in zin.infolist()}
        order = [i.filename for i in zin.infolist()]

    wb_xml = files["xl/workbook.xml"].decode("utf-8")
    wb_rels = files["xl/_rels/workbook.xml.rels"].decode("utf-8")
    def _attrs(tag):
        return dict(re.findall(r'([\w:]+)="([^"]*)"', tag))
    rid_by_name = {}
    for tag in re.findall(r"<sheet\b[^>]*>", wb_xml):
        a = _attrs(tag)
        rid_by_name[a.get("name")] = a.get("r:id")
    target_by_rid = {}
    for tag in re.findall(r"<Relationship\b[^>]*>", wb_rels):
        a = _attrs(tag)
        target_by_rid[a.get("Id")] = a.get("Target")
    ct = files["[Content_Types].xml"].decode("utf-8")

    image_name = "xl/media/tpl_logo.png"
    files[image_name] = parts["image"]
    order.append(image_name)
    if 'Extension="png"' not in ct:
        ct = ct.replace("</Types>", '<Default Extension="png" ContentType="image/png"/></Types>')

    from xml.sax.saxutils import unescape
    for n, info in enumerate(sheets, 1):
        name = info["name"]
        rid = None
        for k, v in rid_by_name.items():
            if unescape(k, {"&quot;": '"', "&apos;": "'"}) == name:
                rid = v
        target = target_by_rid[rid]
        sheet_part = target.lstrip("/") if target.startswith("/") else "xl/" + target
        sheet_file = sheet_part.rsplit("/", 1)[1]
        rels_part = f"xl/worksheets/_rels/{sheet_file}.rels"

        drawing_part = f"xl/drawings/tpl_drawing{n}.xml"
        chart_part = f"xl/charts/tpl_chart{n}.xml"
        style_part = f"xl/charts/tpl_style{n}.xml"
        colors_part = f"xl/charts/tpl_colors{n}.xml"

        files[drawing_part] = _strip_font_color_legend(parts["drawing"]).encode("utf-8")
        files[f"xl/drawings/_rels/tpl_drawing{n}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/tpl_logo.png"/>'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" Target="../charts/tpl_chart{n}.xml"/>'
            '</Relationships>').encode("utf-8")
        files[chart_part] = build_chart_xml(
            parts["chart"], name, info["position_label"], info["current"],
            info.get("cache"), info.get("axis_min", -1000), info.get("axis_max", 1000),
            info.get("sample_count"), info.get("raw_cache"), info.get("reserve", True),
        ).encode("utf-8")
        files[f"xl/charts/_rels/tpl_chart{n}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId2" Type="http://schemas.microsoft.com/office/2011/relationships/chartColorStyle" Target="tpl_colors{n}.xml"/>'
            f'<Relationship Id="rId1" Type="http://schemas.microsoft.com/office/2011/relationships/chartStyle" Target="tpl_style{n}.xml"/>'
            '</Relationships>').encode("utf-8")
        files[style_part] = parts["style"]
        files[colors_part] = parts["colors"]
        for p in (drawing_part, f"xl/drawings/_rels/tpl_drawing{n}.xml.rels", chart_part,
                  f"xl/charts/_rels/tpl_chart{n}.xml.rels", style_part, colors_part):
            order.append(p)
        ct = ct.replace("</Types>",
                        f'<Override PartName="/{drawing_part}" ContentType="{CT_DRAWING}"/>'
                        f'<Override PartName="/{chart_part}" ContentType="{CT_CHART}"/>'
                        f'<Override PartName="/{style_part}" ContentType="{CT_CHARTSTYLE}"/>'
                        f'<Override PartName="/{colors_part}" ContentType="{CT_CHARTCOLORS}"/></Types>')

        # sheet rels
        drel_id = "rIdTplDrawing"
        rel_line = f'<Relationship Id="{drel_id}" Type="{REL_DRAWING}" Target="../drawings/tpl_drawing{n}.xml"/>'
        if rels_part in files:
            rels = files[rels_part].decode("utf-8")
            if "/relationships/drawing\"" in rels:
                raise RuntimeError(f"{name} already has a drawing; refusing to double-inject")
            rels = rels.replace("</Relationships>", rel_line + "</Relationships>")
        else:
            rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    + rel_line + "</Relationships>")
            order.append(rels_part)
        files[rels_part] = rels.encode("utf-8")

        sx = files[sheet_part].decode("utf-8")
        if "<drawing " in sx:
            raise RuntimeError(f"{name} sheet XML already has <drawing>")
        tag = f'<drawing xmlns:r="{NS_REL}" r:id="{drel_id}"/>'
        m = re.search(r"<(legacyDrawing|legacyDrawingHF|picture|oleObjects|controls|webPublishItems|tableParts|extLst)[ >/]", sx)
        if m:
            sx = sx[:m.start()] + tag + sx[m.start():]
        else:
            sx = sx.replace("</worksheet>", tag + "</worksheet>")
        sx = apply_stat_group_xml(sx)
        files[sheet_part] = sx.encode("utf-8")

    files["[Content_Types].xml"] = ct.encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(suffix=".xlsx", dir=str(xlsx_path.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    seen = set()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for name in order:
            if name in seen:
                continue
            seen.add(name)
            zout.writestr(name, files[name])
    tmp.chmod(0o644)
    shutil.move(str(tmp), str(xlsx_path))
