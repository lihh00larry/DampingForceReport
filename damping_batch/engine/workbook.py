# -*- coding: utf-8 -*-
"""Build the label-database workbook: 标准 / 数据库 / 标签格式."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
import math
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.chart.data_source import StrRef
from openpyxl.chart.marker import Marker
from openpyxl.chart.series import SeriesLabel
from openpyxl.chart.series_factory import SeriesFactory
from openpyxl.drawing.spreadsheet_drawing import AbsoluteAnchor
from openpyxl.drawing.xdr import XDRPoint2D, XDRPositiveSize2D
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.utils.units import pixels_to_EMU
from openpyxl.worksheet.page import PageMargins

from drawing_codes import device_family
from force_anomalies import (
    FORCE_EXPORT_THRESHOLD_N,
    list_force_anomalies,
    signed_values,
)
import template_sheet
from product_catalog import CURRENTS, SPEEDS, active_product, load_catalog, stem_from_code
from force_limits import force_bounds, nominal  # 三.37: shared abs Upper/Lower


def pair_serial_key(serial: str) -> str:
    return str(serial or "").replace(":", "").upper()


def selection_family(record) -> str:
    return device_family(record.get("sourceDevice"))

DIR_LABEL = {"R": "复原", "C": "压缩"}
POS_LABEL = {"front": "前减", "rear": "后减", "unknown": "未识别"}
SIDE_LABEL = {"left": "左", "right": "右", "unknown": ""}
FAMILY_LABEL = {"siqi": "思齐", "line": "产线"}

THIN = Border(
    left=Side(style="thin", color="FF8A8A8A"),
    right=Side(style="thin", color="FF8A8A8A"),
    top=Side(style="thin", color="FF8A8A8A"),
    bottom=Side(style="thin", color="FF8A8A8A"),
)
FONT_SONG = Font(name="宋体", size=11)
FONT_SONG_BOLD = Font(name="宋体", size=11, bold=True)
FONT_CALIBRI = Font(name="Calibri", size=11)
FONT_CALIBRI_BOLD = Font(name="Calibri", size=11, bold=True)
FONT_TITLE = Font(name="宋体", size=14, bold=True, color="FF1F1A16")
FONT_NOTE = Font(name="宋体", size=10, color="FF7A1F14")
FILL_HEADER = PatternFill("solid", fgColor="FF2C3A4A")
FILL_HEADER_FONT = Font(name="宋体", size=11, bold=True, color="FFFFFFFF")
FILL_SUB = PatternFill("solid", fgColor="FFF2F2F2")
FILL_SECTION = PatternFill("solid", fgColor="FFD9E2EC")
FILL_BAND = PatternFill("solid", fgColor="FFF7F4EE")
# 标签格式专用浅底，只改标签页，不改「数据库」「标准」原配色
FILL_LABEL_HEADER = PatternFill("solid", fgColor="FFE4ECF2")
FILL_LABEL_SECTION = PatternFill("solid", fgColor="FFF3F6F8")
FONT_LABEL_HEADER = Font(name="宋体", size=11, bold=True, color="FF1F2A33")
FILL_WARN = PatternFill("solid", fgColor="FFF8E6D8")
FILL_UPPER = PatternFill("solid", fgColor="FFF2F2F2")
FILL_NOMINAL = PatternFill("solid", fgColor="FFFFCC99")
FONT_UPPER = Font(name="Calibri", size=11, bold=True, color="FFFA7D00")
FONT_NOMINAL = Font(name="Calibri", size=11, color="FF3F3F76")
FONT_SPEED = Font(name="Calibri", size=11, bold=True)
FONT_FORCE = Font(name="Calibri", size=11)
FONT_ROWTAG = Font(name="Calibri", size=11)
THIN_STD = Border(
    left=Side(style="thin", color="FF7F7F7F"),
    right=Side(style="thin", color="FF7F7F7F"),
    top=Side(style="thin", color="FF7F7F7F"),
    bottom=Side(style="thin", color="FF7F7F7F"),
)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
CENTER_NOWRAP = Alignment(horizontal="center", vertical="center")
LEFT_MID = Alignment(horizontal="left", vertical="center", wrap_text=True)

SPEED_KEY = {0.052: "0.052", 0.131: "0.131", 0.262: "0.262", 0.393: "0.393", 0.524: "0.524", 1.048: "1.048"}


def drawing_no(serial: str) -> str:
    text = str(serial or "").upper()
    catalog = load_catalog()
    hits = []
    for product in catalog.get("products") or []:
        for drawing in product.get("drawings") or []:
            for code in drawing.get("codes") or []:
                stem = stem_from_code(code)
                if stem and text.startswith(stem):
                    hits.append(stem)
    if hits:
        return max(hits, key=len)
    import re
    match = re.match(r"((?:SQE|SQA|EQ|AQ)[A-Z0-9]*?E)(?:-|\d*DZN)", text)
    if match:
        return match.group(1)
    return text.split("-")[0] if text else ""


def signed_force_values(values) -> list:
    """Return 12 force points with compression normalized below zero."""
    return signed_values(values)


def normalize_force_records(rows) -> list[dict]:
    """Copy records for export so database, current sheets and chart cache agree."""
    normalized = []
    for record in rows or ():
        item = dict(record)
        item["values"] = signed_force_values(record.get("values"))
        normalized.append(item)
    return normalized




def standard_key(drawing, current, direction, speed) -> str:
    return f"{drawing}|{current}|{direction}|{SPEED_KEY[speed]}"


def iter_standard_rows():
    """One row per 图号 × 电流 × 方向 × 速度 from the (editable) catalog."""
    seen = set()
    rows = []
    catalog = load_catalog()
    for product in catalog.get("products") or []:
        for drawing in product.get("drawings") or []:
            stems = []
            for code in drawing.get("codes") or []:
                stem = stem_from_code(code)
                if stem and stem not in stems:
                    stems.append(stem)
            limits = drawing.get("limits") or {}
            for stem in stems:
                for current in CURRENTS:
                    lookup = {
                        (item["direction"], float(item["speed"])): item
                        for item in limits.get(current, [])
                    }
                    for direction in ("R", "C"):
                        for speed in SPEEDS:
                            key = standard_key(stem, current, direction, speed)
                            if key in seen:
                                continue
                            seen.add(key)
                            item = lookup.get((direction, float(speed)), {})
                            lsl, usl = item.get("lsl"), item.get("usl")
                            hi, lo = force_bounds(lsl, usl)
                            rows.append({
                                "key": key,
                                "drawing": stem,
                                "productId": product.get("id") or "",
                                "productName": product.get("name") or "",
                                "position": drawing.get("position") or "",
                                "positionLabel": POS_LABEL.get(drawing.get("position"), drawing.get("label") or ""),
                                "sideLabel": drawing.get("label") or SIDE_LABEL.get(drawing.get("side"), ""),
                                "current": current,
                                "direction": direction,
                                "directionLabel": DIR_LABEL[direction],
                                "speed": speed,
                                "nominal": nominal(lsl, usl),
                                "upper": hi,
                                "lower": lo,
                                "lsl": lsl,
                                "usl": usl,
                            })
    return rows


def overband_formula(row: int, value_col: str, direction: str, speed: float) -> str:
    key = f'$E{row}&"|"&$C{row}&"|{direction}|{SPEED_KEY[speed]}"'
    value = f"{value_col}{row}"
    hi = f"INDEX(标准索引!$G:$G,MATCH({key},标准索引!$A:$A,0))"
    lo = f"INDEX(标准索引!$H:$H,MATCH({key},标准索引!$A:$A,0))"
    return (
        f'IF(OR({value}="",NOT(ISNUMBER({value}))),"-",'
        f'IFERROR(IF(OR({hi}="",{lo}=""),"-",'
        f'IF(ABS({value})>ABS({hi}),"↑"&ROUND(ABS({value})-ABS({hi}),0),'
        f'IF(ABS({value})<ABS({lo}),"↓-"&ROUND(ABS({lo})-ABS({value}),0),"-")))'
        f',"-"))'
    )


def expected_overband(value, upper, lower):
    """Python equivalent of the 超差 display, for verification."""
    if value is None or upper is None or lower is None:
        return "-"
    try:
        value = float(value)
        upper = float(upper)
        lower = float(lower)
    except (TypeError, ValueError):
        return "-"
    if abs(value) > abs(upper):
        return "↑" + str(int(round(abs(value) - abs(upper))))
    if abs(value) < abs(lower):
        return "↓-" + str(int(round(abs(lower) - abs(value))))
    return "-"


def _style_cell(cell, font=None, fill=None, align=None, border=True, fmt=None):
    cell.font = font or FONT_SONG
    if fill:
        cell.fill = fill
    cell.alignment = align or CENTER_NOWRAP
    if border:
        cell.border = THIN
    if fmt:
        cell.number_format = fmt


def _set_col_widths(ws, widths):
    for col, width in widths.items():
        ws.column_dimensions[col].width = width


# Block layout on 「标准」:
#   title row, group header (Rebound[N] / Compression[N]), speed row,
#   then Upper / Nominal / Lower. Nominal is the midpoint formula.
# Hidden 「标准索引」 keeps one lookup row per 图号×电流×方向×速度;
# same-axle drawings share formulas pointing at one visible 前减/后减 block.

REBOUND_COLS = list(range(4, 10))      # D-I
COMPRESS_COLS = list(range(11, 17))    # K-P
SPACER_COL = 10                        # J
LAST_COL = 16                          # P


PREFERRED_STEMS = {
    "front": ["EQ70211E", "EQ70212E", "SQE724951E", "SQE724962E"],
    "rear": ["AQ70801E", "AQ70802E", "SQA700571E", "SQA700582E"],
}


def classify_stem_position(stem: str) -> str:
    """SQE/EQ → 前减, SQA/AQ → 后减. SQE/SQA are checked first."""
    text = str(stem or "").upper()
    if text.startswith("SQE") or text.startswith("EQ"):
        return "front"
    if text.startswith("SQA") or text.startswith("AQ"):
        return "rear"
    return ""


def _ordered_stems(position: str, stems: list[str]) -> list[str]:
    preferred = PREFERRED_STEMS.get(position) or []
    out = []
    for stem in preferred:
        if stem in stems and stem not in out:
            out.append(stem)
    for stem in stems:
        if stem and stem not in out:
            out.append(stem)
    return out


def grouped_standard_blocks(extra_drawings=()):
    """Visible blocks: one per 产品 × 前减/后减 × 电流. Left/right of the same product share limits.

    Different products must not share a block, otherwise a later product would
    inherit another product's limits (for example KUNLUN 37A must not pick up
    小米 MX11 1.1A values).
    """
    rows = iter_standard_rows()
    groups = {}
    order = []
    for item in rows:
        pos = item.get("position") or classify_stem_position(item["drawing"])
        if pos not in ("front", "rear"):
            continue
        pid = item.get("productId") or item.get("productName") or "_"
        group_key = (pid, pos)
        if group_key not in groups:
            groups[group_key] = {
                "productId": pid,
                "productName": item.get("productName") or "",
                "position": pos,
                "stems": [],
                "values": {},
            }
            order.append(group_key)
        group = groups[group_key]
        stem = item["drawing"]
        if stem and stem not in group["stems"]:
            group["stems"].append(stem)
        point_key = (item["current"], item["direction"], item["speed"])
        if point_key not in group["values"]:
            group["values"][point_key] = item
        elif group["values"][point_key].get("upper") is None and item.get("upper") is not None:
            group["values"][point_key] = item

    assigned = {stem for group in groups.values() for stem in group["stems"]}
    for stem in extra_drawings or ():
        if not stem or stem in assigned:
            continue
        pos = classify_stem_position(stem)
        if pos not in ("front", "rear"):
            continue
        # Unlisted drawings fall in with the first product already on that axle,
        # or form a leftover group. They still get their own index keys only
        # when a standard cell exists.
        host = next((key for key in order if key[1] == pos), None)
        if host is None:
            host = ("_", pos)
            groups[host] = {
                "productId": "_",
                "productName": "",
                "position": pos,
                "stems": [],
                "values": {},
            }
            order.append(host)
        groups[host]["stems"].append(stem)
        assigned.add(stem)

    blocks = []
    for group_key in order:
        group = groups[group_key]
        pos = group["position"]
        stems = _ordered_stems(pos, group["stems"])
        if not stems:
            continue
        name = group.get("productName") or ""
        position_label = POS_LABEL.get(pos, pos)
        if name:
            position_label = f"{position_label}（{name}）"
        for current in CURRENTS:
            points = {}
            for direction in ("R", "C"):
                for speed in SPEEDS:
                    src = group["values"].get((current, direction, speed), {})
                    points[(direction, speed)] = {
                        "upper": src.get("upper"),
                        "lower": src.get("lower"),
                    }
            blocks.append({
                "position": pos,
                "positionLabel": position_label,
                "productName": name,
                "drawings": stems,
                "current": current,
                "points": points,
            })
    return blocks


def _style_std(cell, font=None, fill=None, align=None, fmt=None, border=True):
    cell.font = font or FONT_CALIBRI
    if fill:
        cell.fill = fill
    cell.alignment = align or CENTER_NOWRAP
    if border:
        cell.border = THIN_STD
    if fmt:
        cell.number_format = fmt


def _nominal_formula(upper_ref: str, lower_ref: str) -> str:
    return template_sheet.nominal_midpoint_formula(upper_ref, lower_ref)


def build_standard_sheet(wb: Workbook, extra_drawings=()):
    """Visible stacked Upper/Nominal/Lower tables, plus a hidden lookup index."""
    ws = wb.create_sheet("标准", 0)
    ws.sheet_view.showGridLines = False
    last_letter = get_column_letter(LAST_COL)
    ws.merge_cells(f"A1:{last_letter}1")
    title = ws["A1"]
    title.value = "产品阻尼力标准（按前减 / 后减 × 电流）"
    title.font = FONT_TITLE
    title.alignment = LEFT_MID
    ws.merge_cells(f"A2:{last_letter}2")
    note = ws["A2"]
    note.value = (
        "本表按前减/后减×电流分块对照。同一轴左右图号（如前左与前右）共用一套标准，不再按工位或图号重复罗列。"
        "上限、下限取目录中的绝对力值（复原上限=USL、下限=LSL；压缩上限是更负、绝对值更大的一侧）。不要用百分比或 ±50N 推算。"
        "Nominal 为 Upper 与 Lower 的中点公式，改上下限后会自动更新。"
        "「数据库」中的超差列全部用公式经隐藏的「标准索引」按 图号+电流+方向+速度 回查本表对应单元格；"
        "同一轴各图号的索引公式指向同一块可见单元格。请勿把超差改成写死的数字，也不要删除「标准索引」。"
    )
    note.font = FONT_NOTE
    note.alignment = LEFT_MID
    note.fill = FILL_WARN
    ws.row_dimensions[1].height = 22
    ws.row_dimensions[2].height = 48

    blocks = grouped_standard_blocks(extra_drawings)
    cell_map = {}  # key -> (upper_coord, lower_coord, nominal_coord)
    row = 4
    prev_position = None
    for block in blocks:
        if prev_position is not None and block["position"] != prev_position:
            row += 1
        prev_position = block["position"]
        written, cell_map_part = _write_standard_block(ws, row, block)
        cell_map.update(cell_map_part)
        row = written + 2  # one blank row between blocks

    last_used = max(row - 2, 4)
    _set_col_widths(ws, {
        "A": 8, "B": 16, "C": 12,
        **{get_column_letter(c): 11 for c in REBOUND_COLS + COMPRESS_COLS},
        "J": 3.5,
    })
    ws.freeze_panes = "A4"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:2"
    ws.page_setup.horizontalCentered = True
    build_standard_index_sheet(wb, cell_map)
    return last_used


def _write_standard_block(ws, start_row: int, block: dict):
    """Write one 前减/后减 × 电流 block starting at start_row. Returns last row, cell map."""
    title_row = start_row
    group_row = start_row + 1
    speed_row = start_row + 2
    upper_row = start_row + 3
    nominal_row = start_row + 4
    lower_row = start_row + 5
    points = block["points"]
    drawings = list(block.get("drawings") or [])

    # Title: 位置 / 电流 / 归属图号（不再写工位或左右）
    for col in range(1, LAST_COL + 1):
        cell = ws.cell(title_row, col, "")
        _style_std(cell, font=FONT_SONG, fill=FILL_SECTION, align=CENTER_NOWRAP, border=True)
    labels = [
        (1, "位置"), (2, block.get("positionLabel") or ""),
        (4, "电流"), (5, block["current"]),
        (6, "图号"),
    ]
    for col, value in labels:
        ws.cell(title_row, col).value = value
        ws.cell(title_row, col).font = FONT_SONG_BOLD
        ws.cell(title_row, col).alignment = CENTER_NOWRAP
    ws.merge_cells(start_row=title_row, start_column=7, end_row=title_row, end_column=LAST_COL)
    list_cell = ws.cell(title_row, 7, "、".join(drawings))
    list_cell.font = FONT_SONG_BOLD
    list_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[title_row].height = 20

    # Group header: Rebound[N] / Compression[N]
    ws.merge_cells(start_row=group_row, start_column=REBOUND_COLS[0],
                   end_row=group_row, end_column=REBOUND_COLS[-1])
    ws.merge_cells(start_row=group_row, start_column=COMPRESS_COLS[0],
                   end_row=group_row, end_column=COMPRESS_COLS[-1])
    for col in range(1, LAST_COL + 1):
        _style_std(ws.cell(group_row, col), font=FONT_CALIBRI_BOLD, align=CENTER, border=True)
    ws.cell(group_row, REBOUND_COLS[0], "Rebound[N]")
    ws.cell(group_row, COMPRESS_COLS[0], "Compression[N]")
    ws.cell(group_row, REBOUND_COLS[0]).font = FONT_CALIBRI_BOLD
    ws.cell(group_row, COMPRESS_COLS[0]).font = FONT_CALIBRI_BOLD
    ws.cell(group_row, REBOUND_COLS[0]).alignment = CENTER
    ws.cell(group_row, COMPRESS_COLS[0]).alignment = CENTER
    # spacer stays empty
    ws.cell(group_row, SPACER_COL).border = Border()
    ws.row_dimensions[group_row].height = 18

    # Speed row
    ws.merge_cells(start_row=speed_row, start_column=1, end_row=speed_row, end_column=3)
    for col in range(1, LAST_COL + 1):
        fill = None if col == SPACER_COL else FILL_UPPER
        _style_std(ws.cell(speed_row, col), font=FONT_SPEED, fill=fill, align=CENTER, border=(col != SPACER_COL))
    ws.cell(speed_row, 1, "速度 Velocity[m/s]")
    ws.cell(speed_row, 1).font = FONT_FORCE
    ws.cell(speed_row, 1).alignment = CENTER
    for i, speed in enumerate(SPEEDS):
        for cols in (REBOUND_COLS, COMPRESS_COLS):
            cell = ws.cell(speed_row, cols[i], speed)
            _style_std(cell, font=FONT_SPEED, fill=FILL_UPPER, align=CENTER, fmt="0.000")
    ws.cell(speed_row, SPACER_COL).border = Border()
    ws.row_dimensions[speed_row].height = 18

    # Left label merged across Upper/Nominal/Lower
    ws.merge_cells(start_row=upper_row, start_column=1, end_row=lower_row, end_column=2)
    force_cell = ws.cell(upper_row, 1, "当前定义力值\nDamping Force")
    _style_std(force_cell, font=FONT_FORCE, align=CENTER, border=True)
    ws.cell(upper_row, 2).border = THIN_STD
    for r in (nominal_row, lower_row):
        _style_std(ws.cell(r, 1), border=True)
        _style_std(ws.cell(r, 2), border=True)

    tags = (
        (upper_row, "Upper", FONT_ROWTAG, FILL_UPPER),
        (nominal_row, "Nominal", FONT_ROWTAG, FILL_NOMINAL),
        (lower_row, "Lower", FONT_ROWTAG, FILL_UPPER),
    )
    for r, label, font, fill in tags:
        cell = ws.cell(r, 3, label)
        _style_std(cell, font=font, fill=fill, align=CENTER)
        ws.row_dimensions[r].height = 18

    cell_map = {}
    for direction, cols in (("R", REBOUND_COLS), ("C", COMPRESS_COLS)):
        for i, speed in enumerate(SPEEDS):
            col = cols[i]
            item = points.get((direction, speed), {})
            upper = item.get("upper")
            lower = item.get("lower")
            u_cell = ws.cell(upper_row, col, upper)
            l_cell = ws.cell(lower_row, col, lower)
            n_cell = ws.cell(nominal_row, col, _nominal_formula(u_cell.coordinate, l_cell.coordinate))
            _style_std(u_cell, font=FONT_UPPER, fill=FILL_UPPER, align=CENTER, fmt="0")
            _style_std(l_cell, font=FONT_UPPER, fill=FILL_UPPER, align=CENTER, fmt="0")
            _style_std(n_cell, font=FONT_NOMINAL, fill=FILL_NOMINAL, align=CENTER, fmt="0.0")
            if upper is not None and lower is not None:
                for stem in drawings:
                    key = standard_key(stem, block["current"], direction, speed)
                    cell_map[key] = {
                        "upper": u_cell.coordinate,
                        "lower": l_cell.coordinate,
                        "nominal": n_cell.coordinate,
                        "drawing": stem,
                        "positionLabel": block.get("positionLabel") or "",
                        "sideLabel": "",
                        "current": block["current"],
                        "direction": direction,
                        "directionLabel": DIR_LABEL[direction],
                        "speed": speed,
                    }
    # spacer column no border
    for r in range(group_row, lower_row + 1):
        ws.cell(r, SPACER_COL).border = Border()
    return lower_row, cell_map


def build_standard_index_sheet(wb: Workbook, cell_map: dict):
    """Hidden lookup table. Upper/Lower/Nominal are formulas into 「标准」."""
    ws = wb.create_sheet("标准索引")
    headers = ["键", "图号", "位置", "工位", "电流", "方向", "上限", "下限", "速度", "标准值"]
    for col, text in enumerate(headers, 1):
        cell = ws.cell(1, col, text)
        _style_cell(cell, font=FILL_HEADER_FONT, fill=FILL_HEADER, align=CENTER)
    for i, key in enumerate(cell_map):
        item = cell_map[key]
        r = 2 + i
        ws.cell(r, 1, key)
        ws.cell(r, 2, item["drawing"])
        ws.cell(r, 3, item["positionLabel"])
        ws.cell(r, 4, item["sideLabel"])
        ws.cell(r, 5, item["current"])
        ws.cell(r, 6, item["directionLabel"])
        def _std_ref(coord):
            return f'=IF(OR(标准!{coord}="",NOT(ISNUMBER(标准!{coord}))),"",标准!{coord})'

        ws.cell(r, 7, _std_ref(item["upper"]))
        ws.cell(r, 8, _std_ref(item["lower"]))
        ws.cell(r, 9, item["speed"])
        ws.cell(r, 10, _std_ref(item["nominal"]))
        for col in range(1, 11):
            font = FONT_CALIBRI if col in (7, 8, 9, 10) else FONT_SONG
            fmt = "0.###" if col == 9 else ("0.0" if col in (7, 8, 10) else None)
            _style_cell(ws.cell(r, col), font=font, align=CENTER_NOWRAP, fmt=fmt)
        ws.row_dimensions[r].height = 16
    last = 1 + len(cell_map)
    _set_col_widths(ws, {
        "A": 28, "B": 14, "C": 8, "D": 8, "E": 8, "F": 8,
        "G": 10, "H": 10, "I": 10, "J": 10,
    })
    if last >= 2:
        ws.auto_filter.ref = f"A1:J{last}"
    ws.freeze_panes = "A2"
    ws.sheet_state = "hidden"
    return last


def build_database_sheet(wb: Workbook, final_rows):
    ws = wb.create_sheet("数据库", 1)
    ws.merge_cells("F1:K1")
    ws.merge_cells("L1:Q1")
    ws.merge_cells("R1:W1")
    ws.merge_cells("X1:AC1")
    for col, text in ((6, "测量值-复原[N]"), (12, "测量值-压缩[N]"), (18, "超差-复原[N]"), (24, "超差-压缩[N]")):
        cell = ws.cell(1, col, text)
        _style_cell(cell, font=FONT_SONG_BOLD, fill=FILL_SECTION, align=CENTER)
        for extra in range(1, 6):
            _style_cell(ws.cell(1, col + extra), font=FONT_SONG_BOLD, fill=FILL_SECTION, align=CENTER)

    titles = ["序号", "序列码", "电流", "电流@序号", "产品图号"] + list(SPEEDS) * 4 + ["数据来源", "测量时间", "来源文件"]
    for col, text in enumerate(titles, 1):
        cell = ws.cell(2, col, text)
        fill = FILL_SUB if col >= 3 else FILL_HEADER
        font = FILL_HEADER_FONT if col < 3 else FONT_CALIBRI_BOLD
        if col <= 2:
            font = FILL_HEADER_FONT
            fill = FILL_HEADER
        elif col <= 5:
            fill = FILL_SUB
            font = FONT_SONG_BOLD
        else:
            fill = FILL_SECTION
            font = FONT_CALIBRI_BOLD
        _style_cell(cell, font=font, fill=fill, align=CENTER, border=True)

    for i, rec in enumerate(final_rows):
        r = 3 + i
        serial = rec.get("serial") or ""
        current = rec.get("current") or ""
        drawing = drawing_no(serial)
        values = list(rec.get("values") or [])
        while len(values) < 12:
            values.append(None)
        family = FAMILY_LABEL.get(selection_family(rec), rec.get("sourceDevice") or "")
        ws.cell(r, 1, i + 1)
        ws.cell(r, 2, serial)
        ws.cell(r, 3, current)
        ws.cell(r, 4, f'=C{r}&"@"&B{r}')
        ws.cell(r, 5, drawing)
        for offset, value in enumerate(values):
            ws.cell(r, 6 + offset, value)
        # 超差 R-W rebound, X-AC compression
        for s_i, speed in enumerate(SPEEDS):
            ws.cell(r, 18 + s_i).value = f"={overband_formula(r, get_column_letter(6 + s_i), 'R', speed)}"
            ws.cell(r, 24 + s_i).value = f"={overband_formula(r, get_column_letter(12 + s_i), 'C', speed)}"
        ws.cell(r, 30, family)
        ws.cell(r, 31, rec.get("measured") or "")
        ws.cell(r, 32, rec.get("sourceFile") or "")
        for col in range(1, 33):
            font = FONT_SONG if col in (2, 31, 32) else (FONT_CALIBRI if col >= 6 else FONT_SONG)
            fill = FILL_SUB if col in (3, 4, 5) else None
            align = CENTER_NOWRAP
            if col == 2:
                align = Alignment(horizontal="left", vertical="center")
            _style_cell(ws.cell(r, col), font=font, fill=fill, align=align)
        ws.row_dimensions[r].height = 16

    last = 2 + len(final_rows)
    _set_col_widths(ws, {
        "A": 8, "B": 32, "C": 8, "D": 40, "E": 14,
        **{get_column_letter(c): 9 for c in range(6, 30)},
        "AD": 10, "AE": 20, "AF": 28,
    })
    for col in range(1, 6):
        _style_cell(ws.cell(1, col), font=FONT_SONG_BOLD, fill=FILL_HEADER, align=CENTER)
    ws.cell(1, 1).value = ""
    ws.freeze_panes = "F3"
    if last >= 3:
        ws.auto_filter.ref = f"A2:AF{last}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:2"
    ws.row_dimensions[1].height = 18
    ws.row_dimensions[2].height = 20
    return last


def _label_force_formula(value_col: str, key_cell: str) -> str:
    return f'=IFERROR(IF(INDEX(数据库!{value_col}:{value_col},MATCH({key_cell},数据库!$D:$D,0))="","-",INDEX(数据库!{value_col}:{value_col},MATCH({key_cell},数据库!$D:$D,0))),"-")'


def _label_over_formula(over_col: str, key_cell: str) -> str:
    return f'=IFERROR(IF(INDEX(数据库!{over_col}:{over_col},MATCH({key_cell},数据库!$D:$D,0))="","-",INDEX(数据库!{over_col}:{over_col},MATCH({key_cell},数据库!$D:$D,0))),"-")'


def apply_label_layout(ws, origin_row=1, serial_formula=None, serial_value=None, date_formula="=TODAY()", helper_col=9):
    """Draw one label starting at origin_row. Rows used: origin_row .. origin_row+19.

    Mapping relative to origin_row (1-based offset):
      +1 headers 图号/序列号/打印日期
      +2 values
      +4 Rebound[N]
      +5 电流 + speeds
      +6/+7 0.03A value + 超差
      +8/+9 1.1A
      +10/+11 1.9A
      +13 Compression[N]
      +14 电流 + speeds
      +15/+16 0.03A
      +17/+18 1.1A
      +19/+20 1.9A
    """
    r0 = origin_row
    # Use same absolute layout as the template when origin_row=2? Template starts at row 2.
    # I'll use origin_row as the first header row (图号).

    def R(offset):
        return r0 + offset

    # merges
    ws.merge_cells(start_row=R(0), start_column=2, end_row=R(0), end_column=3)
    ws.merge_cells(start_row=R(1), start_column=2, end_row=R(1), end_column=3)
    ws.merge_cells(start_row=R(3), start_column=1, end_row=R(3), end_column=7)
    ws.merge_cells(start_row=R(12), start_column=1, end_row=R(12), end_column=7)
    for off in (5, 7, 9, 14, 16, 18):
        ws.merge_cells(start_row=R(off), start_column=1, end_row=R(off + 1), end_column=1)

    # header row: 图号 / 序列号 / 打印日期 / 测量时间
    ws.merge_cells(start_row=R(0), start_column=5, end_row=R(0), end_column=7)
    ws.merge_cells(start_row=R(1), start_column=5, end_row=R(1), end_column=7)
    for col, text in ((1, "图号"), (2, "序列号"), (4, "打印日期"), (5, "测量时间")):
        cell = ws.cell(R(0), col, text)
        _style_cell(cell, font=FONT_LABEL_HEADER, fill=FILL_LABEL_HEADER, align=CENTER)
    for col in (3, 6, 7):
        _style_cell(ws.cell(R(0), col), font=FONT_LABEL_HEADER, fill=FILL_LABEL_HEADER, align=CENTER)

    serial_row = R(1)
    date_row = R(1)
    if serial_value is not None:
        ws.cell(serial_row, 2, serial_value)
    elif serial_formula is not None:
        ws.cell(serial_row, 2, serial_formula)
    ws.cell(date_row, 4, date_formula)
    ws.cell(serial_row, 1, f'=IFERROR(INDEX(数据库!$E:$E,MATCH("0.03A@"&B{serial_row},数据库!$D:$D,0)),IFERROR(INDEX(数据库!$E:$E,MATCH("1.1A@"&B{serial_row},数据库!$D:$D,0)),IFERROR(INDEX(数据库!$E:$E,MATCH("1.9A@"&B{serial_row},数据库!$D:$D,0)),"")))')
    ws.cell(serial_row, 5, (
        f'=IFERROR(INDEX(数据库!$AE:$AE,MATCH("0.03A@"&B{serial_row},数据库!$D:$D,0)),'
        f'IFERROR(INDEX(数据库!$AE:$AE,MATCH("1.1A@"&B{serial_row},数据库!$D:$D,0)),'
        f'IFERROR(INDEX(数据库!$AE:$AE,MATCH("1.9A@"&B{serial_row},数据库!$D:$D,0)),"")))'
    ))
    for col in range(1, 8):
        _style_cell(ws.cell(serial_row, col), font=FONT_SONG, align=CENTER)
    ws.cell(date_row, 4).number_format = "YYYY-MM-DD"
    ws.cell(serial_row, 5).number_format = "YYYY-MM-DD HH:MM:SS"
    ws.cell(serial_row, 2).alignment = CENTER

    # Rebound header
    cell = ws.cell(R(3), 1, "Rebound[N]")
    _style_cell(cell, font=FONT_CALIBRI_BOLD, fill=FILL_LABEL_SECTION, align=CENTER)
    for col in range(2, 8):
        _style_cell(ws.cell(R(3), col), fill=FILL_LABEL_SECTION, align=CENTER)

    ws.cell(R(4), 1, "电流")
    _style_cell(ws.cell(R(4), 1), font=FONT_SONG_BOLD, fill=FILL_SUB, align=CENTER)
    for i, speed in enumerate(SPEEDS):
        cell = ws.cell(R(4), 2 + i, speed)
        _style_cell(cell, font=FONT_CALIBRI_BOLD, fill=FILL_SUB, align=CENTER, fmt="0.000")

    currents = ("0.03A", "1.1A", "1.9A")
    # helper keys
    hcol = helper_col
    ws.cell(R(3), hcol, "辅助列")
    ws.cell(R(4), hcol, "电流@序号")
    _style_cell(ws.cell(R(4), hcol), font=FONT_SONG_BOLD, fill=FILL_SUB, align=CENTER, border=True)
    ws.cell(R(3), hcol).font = FONT_SONG

    rebound_value_rows = (5, 7, 9)
    compress_value_rows = (14, 16, 18)
    rebound_cols = ["F", "G", "H", "I", "J", "K"]
    compress_cols = ["L", "M", "N", "O", "P", "Q"]
    rebound_over = ["R", "S", "T", "U", "V", "W"]
    compress_over = ["X", "Y", "Z", "AA", "AB", "AC"]

    for idx, current in enumerate(currents):
        vr = R(rebound_value_rows[idx])
        orow = vr + 1
        ws.cell(vr, 1, current)
        _style_cell(ws.cell(vr, 1), font=FONT_SONG, align=CENTER)
        _style_cell(ws.cell(orow, 1), font=FONT_SONG, align=CENTER)
        key_cell = f"{get_column_letter(hcol)}{vr}"
        ws.cell(vr, hcol, f'="{current}@"&$B${serial_row}')
        _style_cell(ws.cell(vr, hcol), font=FONT_SONG, fill=FILL_SUB, align=CENTER_NOWRAP)
        for i in range(6):
            ws.cell(vr, 2 + i, _label_force_formula(rebound_cols[i], key_cell))
            ws.cell(orow, 2 + i, _label_over_formula(rebound_over[i], key_cell))
            _style_cell(ws.cell(vr, 2 + i), font=FONT_SONG, align=CENTER)
            _style_cell(ws.cell(orow, 2 + i), font=FONT_CALIBRI, align=CENTER)

    cell = ws.cell(R(12), 1, "Compression[N]")
    _style_cell(cell, font=FONT_CALIBRI_BOLD, fill=FILL_LABEL_SECTION, align=CENTER)
    for col in range(2, 8):
        _style_cell(ws.cell(R(12), col), fill=FILL_LABEL_SECTION, align=CENTER)
    ws.cell(R(13), 1, "电流")
    _style_cell(ws.cell(R(13), 1), font=FONT_SONG_BOLD, fill=FILL_SUB, align=CENTER)
    for i, speed in enumerate(SPEEDS):
        cell = ws.cell(R(13), 2 + i, speed)
        _style_cell(cell, font=FONT_CALIBRI_BOLD, fill=FILL_SUB, align=CENTER, fmt="0.000")

    for idx, current in enumerate(currents):
        vr = R(compress_value_rows[idx])
        orow = vr + 1
        ws.cell(vr, 1, current)
        _style_cell(ws.cell(vr, 1), font=FONT_SONG, align=CENTER)
        _style_cell(ws.cell(orow, 1), font=FONT_SONG, align=CENTER)
        # reuse helper key from rebound block
        key_cell = f"{get_column_letter(hcol)}{R(rebound_value_rows[idx])}"
        for i in range(6):
            ws.cell(vr, 2 + i, _label_force_formula(compress_cols[i], key_cell))
            ws.cell(orow, 2 + i, _label_over_formula(compress_over[i], key_cell))
            _style_cell(ws.cell(vr, 2 + i), font=FONT_SONG, align=CENTER)
            _style_cell(ws.cell(orow, 2 + i), font=FONT_CALIBRI, align=CENTER)

    for off in range(0, 21):
        if off == 1:
            # 序列号/打印日期/测量时间行：长序列号换行后须能看到第二行
            ws.row_dimensions[R(off)].height = 36
        elif off in (5, 7, 9):
            # 复原力值行同时放辅助列「电流@序号」，长编号也要能看全
            ws.row_dimensions[R(off)].height = 32
        elif off in (3, 4, 6, 8, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20):
            ws.row_dimensions[R(off)].height = 21
        else:
            ws.row_dimensions[R(off)].height = 18
    # empty spacer row 3 (offset 2)
    return R(20)


def setup_label_page(ws, first, last, helper_hidden=True):
    _set_col_widths(ws, {
        "A": 25, "B": 18, "C": 14, "D": 14, "E": 10, "F": 10, "G": 10,
        "H": 3, "I": 36, "J": 12,
    })
    if helper_hidden:
        ws.column_dimensions["I"].hidden = True
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A5
    ws.page_setup.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.4, bottom=0.4, header=0.1, footer=0.1)
    ws.print_area = f"A{first}:G{last}"
    ws.sheet_view.showGridLines = False
    ws.page_setup.horizontalCentered = True


def build_label_sheet(wb: Workbook, first_serial: str | None, print_date=None):
    ws = wb.create_sheet("标签格式", 2)
    date_formula = "=TODAY()"
    if print_date:
        date_formula = print_date if isinstance(print_date, str) and print_date.startswith("=") else print_date
    apply_label_layout(ws, origin_row=2, serial_value=first_serial or "", date_formula=date_formula)
    # fill D2 merged? D2 is 打印日期 header already. Date is D3 (origin 2 + 1)
    setup_label_page(ws, 2, 22, helper_hidden=False)
    ws.column_dimensions["I"].hidden = False
    return ws


def build_note_sheet(wb: Workbook, summary: dict):
    ws = wb.create_sheet("说明", 4)
    ws["A1"] = "生成说明"
    ws["A1"].font = FONT_TITLE
    lines = [
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}（北京时间，Asia/Shanghai）",
        f"版本：阻尼力数据分析 1.7.11（数据整理：前减/后减 6 组标准、测量时间、按位置×电流分表、无批量标签）",
        "",
        "写入规则：",
        "1. 产线示工机同一序列号（含左右工位）只保留第一次测量。原因：产品序列号与托盘 RFID 绑定存在问题，重复测量值不可信。",
        "2. 思齐 1/2/3 号机同一序列号若测了多次，取最接近合格区间的一次。",
        "3. 若该产品既有产线又有思齐数据，数据库以思齐最好一次为准；只有产线数据时按产线第一次写入。",
        "4. 序列号匹配时去掉半角冒号，图号按最长前缀识别（如 AQ70801E）。",
        "",
        "工作表：",
        "「标准」——按前减/后减×电流分块展示 Upper / Nominal / Lower 速度对照表（共 6 块）。同一轴左右图号共用一套标准，块标题一次列出归属图号，不再按工位或图号重复罗列。上限、下限为目录中的绝对力值，Nominal 为上下限中点公式。可直接改上限、下限，Nominal 和数据库超差会跟着变。",
        "「标准索引」——隐藏页，超差公式仍按 图号+电流+方向+速度 回查「标准」对应单元格；同一轴各图号的公式指向同一块可见单元格。请勿删除。",
        "「数据库」——每个序列号 + 电流一行，仍是全部数据。测量值为数字；电流@序号、超差全部是公式。测量时间在 AE 列。",
        "「前减0.03A」至「后减1.9A」——按前减/后减与电流分成 6 张表，版式沿用数据整理模板：曲线、样品统计、全速与两电两速不合格计数。上下公差按 E12 图号、E9 电流经「标准索引」回查，改图号后 Upper / Lower / Nominal、超差计数和曲线限线一起更新。每张表按实际只数再预留 100 行数据及对应图表系列，超过该范围则按实际只数扩展。",
        "「标签格式」——单张预览。在「数据库」里筛选要打的记录，把序列号填到 B3、打印日期改 D3 后，图号、测量时间、力值和超差会按公式从数据库拉取。测量时间在 E3（先按 0.03A@序列号匹配，再 1.1A、1.9A）。打印区域为 A2:G22，纸张 A5，一页一张。",
        "",
        "超差规则（无中文，整数）：|测量值| > |上限| → ↑超出量；|测量值| < |下限| → ↓-不足量；带内或缺标准 → -。",
        "",
        summary.get("banner") or "",
        summary.get("rule") or "",
        "",
        f"序列号 {summary.get('serials', 0)} 只，数据库行 {summary.get('databaseRows', 0)} 行。",
        f"产线重复涉及 {summary.get('lineDuplicateSerials', 0)} 只，舍弃重复记录 {summary.get('lineDroppedRows', 0)} 条。",
        f"采用思齐 {summary.get('usedSiqiRows', 0)} 行，采用产线第一次 {summary.get('usedLineRows', 0)} 行。",
        f"未能识别的行 {summary.get('filesRejectedRows', 0)} 条。",
    ]
    for i, line in enumerate(lines, 2):
        ws.cell(i, 1, line)
        ws.cell(i, 1).font = FONT_NOTE if "RFID" in line or line.startswith("注意") else FONT_SONG
        ws.cell(i, 1).alignment = LEFT_MID
        ws.row_dimensions[i].height = 20
    ws.column_dimensions["A"].width = 120
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    return ws


def build_force_anomaly_sheet(wb: Workbook, final_rows):
    """Add an obvious review list without changing acceptance calculations."""
    ws = wb.create_sheet("数据异常清单", 1)
    anomalies = list_force_anomalies(final_rows)
    ws["A1"] = f"数据异常清单（仅出图门槛 |力值| > {FORCE_EXPORT_THRESHOLD_N} N，不改变合格判定）"
    ws["A1"].font = Font(name="宋体", size=14, bold=True, color="FF9C0006")
    ws.merge_cells("A1:I1")
    headers = ["图号", "序列号", "机台/来源", "源文件", "电流", "速度[m/s]", "方向", "数值[N]", "处理"]
    for col, title in enumerate(headers, 1):
        cell = ws.cell(3, col, title)
        cell.font = Font(name="宋体", size=11, bold=True, color="FFFFFFFF")
        cell.fill = PatternFill("solid", fgColor="FFC00000")
        cell.alignment = CENTER
        cell.border = THIN
    if not anomalies:
        ws["A4"] = "未发现超过出图门槛的数据点。"
        ws.merge_cells("A4:I4")
    for row, item in enumerate(anomalies, 4):
        values = [
            item.get("drawing") or drawing_no(item["serial"]),
            item["serial"], item["device"], item["sourceFile"], item["current"],
            item["speed"], item["direction"], item["value"],
            "数据异常、需复核；不拦整份表，不改变合格判定",
        ]
        for col, value in enumerate(values, 1):
            cell = ws.cell(row, col, value)
            cell.font = FONT_SONG if col not in (6, 8) else FONT_CALIBRI
            cell.alignment = LEFT_MID if col in (2, 3, 4, 9) else CENTER
            cell.border = THIN
            if col == 8:
                cell.fill = PatternFill("solid", fgColor="FFFFC7CE")
    _set_col_widths(ws, {"A": 16, "B": 34, "C": 18, "D": 30, "E": 10, "F": 12, "G": 10, "H": 14, "I": 58})
    ws.freeze_panes = "A4"
    if anomalies:
        ws.auto_filter.ref = f"A3:I{3 + len(anomalies)}"
    return anomalies



CURRENT_SHEET_SPECS = [
    ("front", "前减", "前", "0.03A"),
    ("front", "前减", "前", "1.1A"),
    ("front", "前减", "前", "1.9A"),
    ("rear", "后减", "后", "0.03A"),
    ("rear", "后减", "后", "1.1A"),
    ("rear", "后减", "后", "1.9A"),
]
CURRENT_DATA_START = 38
CURRENT_RESERVED_ROWS = 300
REBOUND_FORCE_COLS = list(range(6, 12))      # F-K
COMPRESS_FORCE_COLS = list(range(13, 19))    # M-R
FMT_LIMIT = r'_ * #,##0_ ;_ * -#,##0_ ;_ * "-"??_ ;_ @_ '
FMT_NOMINAL = "0_ "
FMT_STAT = r'_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)'
FMT_FAIL = "0;-0;;@"


def _current_limit_formula(bound_col: str, direction: str, speed: float) -> str:
    key = f'$E$12&"|"&$E$9&"|{direction}|{SPEED_KEY[speed]}"'
    return f'=IFERROR(INDEX(标准索引!${bound_col}:${bound_col},MATCH({key},标准索引!$A:$A,0)),"")'


def _current_fail_formulas(row: int) -> dict:
    return template_sheet.fail_formulas(row)


def _force_cols():
    return list(REBOUND_FORCE_COLS) + list(COMPRESS_FORCE_COLS)


def _set_current_print_settings(ws, sample_count: int) -> None:
    """Mirror the template path's one-page current-sheet print settings."""
    populated_rows = max(int(sample_count), 0)
    print_end_row = CURRENT_DATA_START - 1 + populated_rows
    last_col = get_column_letter(ws.max_column)
    ws.print_area = f"A1:{last_col}{print_end_row}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(
        left=0.7, right=0.7, top=0.75, bottom=0.75, header=0.3, footer=0.3,
    )


def _add_line_series(chart, ws, name_cell: str, row: int, marker_size=5):
    data = Reference(ws, min_col=6, min_row=row, max_col=18, max_row=row)
    series = SeriesFactory(data)
    series.tx = SeriesLabel(strRef=StrRef(f"{quote_sheetname(ws.title)}!{name_cell}"))
    series.marker = Marker(symbol="circle", size=marker_size)
    series.smooth = False
    series.graphicalProperties.line.width = 9000
    chart.series.append(series)


def _place_current_chart(ws, title: str, last_row: int):
    chart = LineChart()
    chart.style = 10
    chart.title = title
    chart.legend = None
    chart.y_axis.delete = False
    chart.x_axis.delete = False
    chart.width = 17.97
    chart.height = 12.78
    for row in range(CURRENT_DATA_START, last_row + 1):
        _add_line_series(chart, ws, f"C{row}", row, marker_size=5)
    # Limits + median must stay on top: append last after every sample series.
    _add_line_series(chart, ws, "E19", 19, marker_size=7)
    _add_line_series(chart, ws, "E21", 21, marker_size=7)
    _add_line_series(chart, ws, "E31", 31, marker_size=7)
    cats = Reference(ws, min_col=6, min_row=17, max_col=18, max_row=17)
    chart.set_categories(cats)
    ws.add_chart(chart, "T2")
    chart.anchor = AbsoluteAnchor(
        pos=XDRPoint2D(x=pixels_to_EMU(329), y=pixels_to_EMU(69)),
        ext=XDRPositiveSize2D(cx=pixels_to_EMU(679), cy=pixels_to_EMU(483)),
    )
    return len(chart.series)


def _configured_drawing(position: str) -> str:
    """Return a configured stem for an otherwise empty axle sheet."""
    drawings = [item for item in active_product().get("drawings") or []
                if item.get("position") == position]
    # Current sheets combine an axle. Prefer the right slot, matching the
    # established front/rear sheet identity, but derive the code from catalog.
    drawings.sort(key=lambda item: item.get("side") != "right")
    for drawing in drawings:
        stems = [stem_from_code(code) for code in drawing.get("codes") or []]
        stems = [stem for stem in stems if stem]
        # Prefer the plant EQ/AQ code when both plant and supplier aliases exist.
        plant = [stem for stem in stems if stem.startswith(("EQ", "AQ"))]
        if plant or stems:
            return (plant or stems)[0]
    return ""


def current_sheet_drawing(rows, position: str) -> str:
    """Choose a non-empty batch drawing, with catalog fallback.

    A sheet represents an axle rather than a left/right slot. If an axle has
    multiple aliases or sides in the batch, use the most frequent drawing and
    break ties by first occurrence instead of blanking E12.
    """
    counts = OrderedDict()
    for rec in rows or ():
        if rec.get("position") != position:
            continue
        stem = drawing_no(rec.get("serial") or "")
        if stem:
            counts[stem] = counts.get(stem, 0) + 1
    if counts:
        return max(counts, key=counts.get)
    return _configured_drawing(position)


def _force_axis_bounds(rows, drawing: str, current: str) -> tuple[int, int]:
    """Lock Y bounds from legal sample points and drawing limits; ignore |F|>11904."""
    values = []
    for rec in rows or ():
        raw = signed_values(rec.get("values"))
        values.extend(
            value for value in raw
            if isinstance(value, (int, float)) and not isinstance(value, bool)
            and abs(value) <= FORCE_EXPORT_THRESHOLD_N
        )
    for item in iter_standard_rows():
        if item["drawing"] == drawing and item["current"] == current:
            values.extend(value for value in (item.get("lower"), item.get("upper"))
                          if isinstance(value, (int, float)))
    negative = min([value for value in values if value < 0] or [-1])
    positive = max([value for value in values if value > 0] or [1])
    span = positive - negative
    padding = max(span * 0.08, 100)
    step = 1000 if span >= 3000 else 500 if span >= 1000 else 100
    axis_min = math.floor((negative - padding) / step) * step
    axis_max = math.ceil((positive + padding) / step) * step
    return min(axis_min, -step), max(axis_max, step)


def build_current_sheet(wb: Workbook, position: str, position_label: str, axle_label: str, current: str, rows):
    """One 位置×电流 sheet modeled on 阻尼力数据整理模板2 / 后减1.9A."""
    name = f"{position_label}{current}"
    ws = wb.create_sheet(name)
    last_row = template_sheet.sheet_data_end(len(rows))
    data_end = f"${last_row}"

    ws["C3"] = '=" "&E6&"-"&E7'
    drawing = current_sheet_drawing(rows, position)
    customer, project = template_sheet.product_header_fields(drawing=drawing)
    headers = [
        (6, "C", "客户Customer:"), (6, "E", customer),
        (7, "C", "项目Project:"), (7, "E", project),
        (8, "C", "前后Axle:"), (8, "E", axle_label),
        (9, "C", "电流Current:"), (9, "E", current),
        (11, "C", "日期Date:"),
        (12, "C", "图号Drawing:"),
        (9, "AB", "全电合格率"),
        (11, "AB", "量产合格率"),
    ]
    for row, col, value in headers:
        if value is not None:
            ws[f"{col}{row}"] = value
            ws[f"{col}{row}"].font = FONT_SONG if col != "E" else FONT_SONG_BOLD
    ws["E12"] = drawing
    ws["E12"].font = FONT_SONG_BOLD
    ws["E9"].font = FONT_SONG_BOLD
    ws["E8"].font = FONT_SONG_BOLD
    ws["E7"].font = FONT_SONG_BOLD
    ws["E6"].font = FONT_SONG_BOLD
    for col in "CDE":
        ws[f"{col}10"] = None
    ws.row_dimensions[10].hidden = True

    ws.merge_cells("F16:K16")
    ws.merge_cells("M16:R16")
    ws["F16"] = "Rebound[N]"
    ws["M16"] = "Compression[N]"
    ws["F16"].font = FONT_CALIBRI_BOLD
    ws["M16"].font = FONT_CALIBRI_BOLD
    ws["F16"].alignment = CENTER
    ws["M16"].alignment = CENTER

    ws["C17"] = "速度Velocity[m/s]"
    ws["C17"].font = FONT_FORCE
    ws["C17"].alignment = CENTER
    for i, speed in enumerate(SPEEDS):
        for col in (REBOUND_FORCE_COLS[i], COMPRESS_FORCE_COLS[i]):
            cell = ws.cell(17, col, speed)
            cell.font = FONT_SPEED
            cell.alignment = CENTER
            cell.number_format = "0.000"

    ws.merge_cells("C18:C21")
    ws["C18"] = "当前定义力值\nDamping Force"
    ws["C18"].font = FONT_FORCE
    ws["C18"].alignment = CENTER
    ws["E18"] = "量产电流"
    if template_sheet.show_mx11_production_marks(current, drawing=drawing):
        ws["G18"] = "☑️"
        ws["J18"] = "☑️"
        ws["N18"] = "☑️"
        ws["Q18"] = "☑️"
    for cell_ref in ("E18", "G18", "J18", "N18", "Q18"):
        ws[cell_ref].alignment = CENTER
        ws[cell_ref].font = FONT_SONG

    ws["E19"] = "Upper"
    ws["E20"] = "Nominal"
    ws["E21"] = "Lower"
    for row, fill in ((19, FILL_UPPER), (20, FILL_NOMINAL), (21, FILL_UPPER)):
        ws.cell(row, 5).font = FONT_ROWTAG
        ws.cell(row, 5).fill = fill
        ws.cell(row, 5).alignment = CENTER

    for i, speed in enumerate(SPEEDS):
        for direction, cols in (("R", REBOUND_FORCE_COLS), ("C", COMPRESS_FORCE_COLS)):
            col = cols[i]
            upper = ws.cell(19, col, _current_limit_formula("G", direction, speed))
            lower = ws.cell(21, col, _current_limit_formula("H", direction, speed))
            nominal_cell = ws.cell(20, col, _nominal_formula(upper.coordinate, lower.coordinate))
            _style_std(upper, font=FONT_UPPER, fill=FILL_UPPER, align=CENTER, fmt=FMT_LIMIT)
            _style_std(lower, font=FONT_UPPER, fill=FILL_UPPER, align=CENTER, fmt=FMT_LIMIT)
            _style_std(nominal_cell, font=FONT_NOMINAL, fill=FILL_NOMINAL, align=CENTER, fmt=FMT_NOMINAL)

    ws["C23"] = "样品统计数据"
    ws["C23"].font = FONT_SONG_BOLD
    stat_labels = ["Max", "Ave", "Min", "Stdev", "Cp", "CpU", "CpL", "CpK"]
    for offset, label in enumerate(stat_labels):
        cell = ws.cell(23 + offset, 5, label)
        cell.font = FONT_ROWTAG
        cell.alignment = CENTER

    def _stat_formula(func: str, col_letter: str, compress_swap=False):
        if func == "Max" and compress_swap:
            fn = "MIN"
        elif func == "Min" and compress_swap:
            fn = "MAX"
        elif func == "Max":
            fn = "MAX"
        elif func == "Min":
            fn = "MIN"
        elif func == "Ave":
            fn = "AVERAGE"
        elif func == "Stdev":
            fn = "STDEV.S"
        else:
            return None
        return f"={fn}({col_letter}$38:{col_letter}{data_end})"

    for col in _force_cols():
        letter = get_column_letter(col)
        compress = col in COMPRESS_FORCE_COLS
        formulas = {
            23: _stat_formula("Max", letter, compress),
            24: _stat_formula("Ave", letter, compress),
            25: _stat_formula("Min", letter, compress),
            26: _stat_formula("Stdev", letter, compress),
        }
        if compress:
            formulas[27] = f"=({letter}21-{letter}19)/(6*{letter}26)"
            formulas[28] = f"=({letter}24-{letter}19)/(3*{letter}26)"
            formulas[29] = f"=({letter}21-{letter}24)/(3*{letter}26)"
        else:
            formulas[27] = f"=({letter}19-{letter}21)/(6*{letter}26)"
            formulas[28] = f"=({letter}19-{letter}24)/(3*{letter}26)"
            formulas[29] = f"=({letter}24-{letter}21)/(3*{letter}26)"
        formulas[30] = f"=MIN({letter}28,{letter}29)"
        for row, formula in formulas.items():
            cell = ws.cell(row, col, formula)
            cell.font = FONT_CALIBRI
            cell.alignment = CENTER
            cell.number_format = FMT_STAT

    ws["E31"] = "批次中位数 Median"
    ws["E31"].font = FONT_ROWTAG
    ws["E31"].alignment = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
    for col in _force_cols():
        letter = get_column_letter(col)
        cell = ws.cell(31, col, f'=IFERROR(MEDIAN(${letter}$38:${letter}${last_row}),"")')
        cell.font = FONT_CALIBRI
        cell.alignment = CENTER
        cell.number_format = FMT_STAT

    ws.merge_cells("F36:K36")
    ws.merge_cells("M36:R36")
    ws["F36"] = "Rebound[N]"
    ws["M36"] = "Compression[N]"
    ws["F36"].font = FONT_CALIBRI_BOLD
    ws["M36"].font = FONT_CALIBRI_BOLD
    ws["F36"].alignment = CENTER
    ws["M36"].alignment = CENTER
    for col, text_value in (
        (20, "复原不合格数量"),
        (21, "压缩不合格数量"),
        (22, "合计不合格数量"),
        (23, "复原不合格数量"),
        (24, "压缩不合格数量"),
        (25, "合计不合格数量"),
    ):
        cell = ws.cell(36, col, text_value)
        cell.font = FONT_SONG_BOLD
        cell.alignment = CENTER
        cell.number_format = FMT_FAIL

    ws["C37"] = "序号"
    ws["D37"] = "序列号"
    for i, speed in enumerate(SPEEDS):
        for col in (REBOUND_FORCE_COLS[i], COMPRESS_FORCE_COLS[i]):
            cell = ws.cell(37, col, speed)
            cell.font = FONT_SPEED
            cell.alignment = CENTER
            cell.number_format = "0.000"
    for col, letter in ((20, "T"), (21, "U"), (22, "V"), (23, "W"), (24, "X"), (25, "Y")):
        cell = ws.cell(37, col, f"=SUBTOTAL(9,{letter}38:{letter}{last_row})")
        cell.font = FONT_CALIBRI_BOLD
        cell.alignment = CENTER
        cell.number_format = FMT_FAIL

    for offset in range(last_row - CURRENT_DATA_START + 1):
        r = CURRENT_DATA_START + offset
        ws.cell(r, 3, offset + 1).alignment = CENTER
        ws.cell(r, 3).font = FONT_CALIBRI
        rec = rows[offset] if offset < len(rows) else None
        if rec:
            ws.cell(r, 4, rec.get("serial") or "")
            values = list(rec.get("values") or [])
            while len(values) < 12:
                values.append(None)
            for i, value in enumerate(values[:6]):
                ws.cell(r, REBOUND_FORCE_COLS[i], value)
            for i, value in enumerate(values[6:12]):
                ws.cell(r, COMPRESS_FORCE_COLS[i], value)
        ws.cell(r, 4).font = FONT_SONG
        ws.cell(r, 4).alignment = Alignment(horizontal="left", vertical="center")
        for col in _force_cols():
            cell = ws.cell(r, col)
            cell.font = FONT_CALIBRI
            cell.alignment = CENTER
            if cell.value is not None and cell.value != "":
                cell.number_format = "0"
        for letter, formula in _current_fail_formulas(r).items():
            cell = ws[f"{letter}{r}"]
            cell.value = formula
            cell.font = FONT_CALIBRI
            cell.alignment = CENTER
            cell.number_format = FMT_FAIL
        ws.row_dimensions[r].height = 16

    _set_col_widths(ws, {
        "A": 3, "B": 4.8, "C": 12, "D": 34, "E": 12,
        **{get_column_letter(c): 9.2 for c in range(6, 20)},
        "T": 10.4, "U": 10.4, "V": 10.4, "W": 9.3, "X": 9.3, "Y": 9.3,
        "Z": 8.4, "AA": 8.4, "AB": 12,
    })
    # C17 label needs a bit more width; 序号 still readable
    ws.column_dimensions["C"].width = 16
    ws.auto_filter.ref = f"C37:Y{last_row}"
    template_sheet.rewrite_measurement_conditional_formatting(ws, last_row)
    _place_current_chart(ws, f"{position_label}-{current}", last_row)
    template_sheet.collapse_stat_block(ws)
    _set_current_print_settings(ws, len(rows))
    return ws


def build_current_sheets(wb: Workbook, final_rows, tpl=None, date_text=None, reserve=False, header_info=None):
    """Six 位置×电流 sheets cloned from the template sheet 「后减1.9A」.

    Returns the info list consumed by template_sheet.inject_template_drawings
    (the chart itself is the template's chart XML, injected after save).
    """
    final_rows = normalize_force_records(final_rows)
    grouped = {(pos, current): [] for pos, _label, _axle, current in CURRENT_SHEET_SPECS}
    for rec in final_rows:
        key = (rec.get("position"), rec.get("current"))
        if key in grouped:
            grouped[key].append(rec)
    infos = []
    for position, position_label, axle_label, current in CURRENT_SHEET_SPECS:
        rows = grouped.get((position, current), [])
        name = f"{position_label}{current}"
        drawing = current_sheet_drawing(final_rows, position)
        if tpl is None:
            build_current_sheet(wb, position, position_label, axle_label, current, rows)
            continue
        template_sheet.build_template_current_sheet(
            wb, tpl, name, axle_label, current, rows, drawing,
            SPEEDS, SPEED_KEY, date_text=date_text, reserve=reserve,
            header_info=header_info,
        )
        cache = {}
        raw_cache = {}
        for k, rec in enumerate(rows):
            raw = signed_values(rec.get("values"))
            raw_13 = raw[:6] + [None] + raw[6:12]
            cache[template_sheet.DATA_START + k] = raw_13
            raw_cache[template_sheet.DATA_START + k] = raw_13
        axis_min, axis_max = _force_axis_bounds(rows, drawing, current)
        infos.append({
            "name": name, "position_label": position_label, "current": current,
            "cache": cache, "raw_cache": raw_cache, "sample_count": len(rows), "reserve": reserve,
            "axis_min": axis_min, "axis_max": axis_max,
        })
    return infos


def label_database_path(path: Path) -> Path:
    """Return the companion database/label workbook path beside the current workbook."""
    path = Path(path)
    if "产品阻尼力数据整理" in path.stem:
        stem = path.stem.replace("产品阻尼力数据整理", "产品阻尼力标签数据库", 1)
    else:
        stem = f"{path.stem}（标签数据库）"
    return path.with_name(stem + path.suffix)


def _order_sheets(wb: Workbook, order) -> None:
    for idx, name in enumerate(order):
        if name in wb.sheetnames:
            wb.move_sheet(name, offset=idx - wb.sheetnames.index(name))


def _select_sheet(wb: Workbook, name: str) -> None:
    wb.active = wb.sheetnames.index(name)
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws.title == name


def unify_fonts(wb):
    from copy import copy
    from openpyxl.utils.indexed_list import IndexedList
    fonts = IndexedList()
    indices = []
    for old in wb._fonts:
        font = copy(old)
        font.name = "微软雅黑"
        font.sz = 10
        font.scheme = None
        indices.append(fonts.add(font))
    styles = {id(style): style for style in wb._cell_styles}
    for ws in wb:
        for obj in [*ws._cells.values(), *ws.row_dimensions.values(), *ws.column_dimensions.values()]:
            if obj.has_style:
                styles[id(obj._style)] = obj._style
    for named in wb._named_styles:
        styles[id(named._style)] = named._style
    for style in styles.values():
        style.fontId = indices[style.fontId]
    wb._fonts = fonts
    wb._cell_styles = IndexedList(wb._cell_styles)


def _yield_rate_text(pass_count, sample) -> str:
    if not sample:
        return "-"
    return f"{100 * pass_count / sample:.2f}%"


def apply_yield_change_table(ws, yield_change: dict | None) -> None:
    """Overwrite 批次合格率统计 with whole-batch before → after text.

    样本 and 数据不完整 stay as single whole-batch figures (not the subset
    row count). 合格 and 合格率 become「原来的 → 现在的」. No sample writes "-".
    """
    if not yield_change:
        return
    sample_n = yield_change.get("n")
    rows_spec = (("two", 5), ("full", 6))
    for key, row in rows_spec:
        block = yield_change.get(key) or {}
        sample = block.get("sample")
        if sample is None:
            sample = sample_n or 0
        pass_before = int(block.get("passBefore") or 0)
        pass_after = int(block.get("passAfter") or 0)
        fail_after = block.get("failAfter")
        if fail_after is None:
            fail_after = max(int(sample) - pass_after, 0)
        incomplete = int(block.get("incomplete") or 0)
        # T口径 already set; U样本 V合格 W不合格 X数据不完整 Y合格率
        ws.cell(row, 21).value = int(sample)
        ws.cell(row, 21).number_format = "0"
        ws.cell(row, 22).value = f"{pass_before} → {pass_after}"
        ws.cell(row, 22).number_format = "@"
        ws.cell(row, 23).value = int(fail_after)
        ws.cell(row, 23).number_format = "0"
        ws.cell(row, 24).value = incomplete
        ws.cell(row, 24).number_format = "0"
        ws.cell(row, 25).value = (
            "-" if not sample else f"{_yield_rate_text(pass_before, sample)} → {_yield_rate_text(pass_after, sample)}"
        )
        ws.cell(row, 25).number_format = "@"


def _header_info_from_rows(final_rows, summary: dict | None = None, header_info: dict | None = None) -> dict:
    from drawing_codes import drawing_no_from_serial
    from product_catalog import product_for_drawing

    info = dict(header_info or {})
    summary = summary or {}
    drawings = list(dict.fromkeys(filter(None, [
        *(info.get("drawings") or []),
        *(drawing_no_from_serial(rec.get("serial")) for rec in final_rows),
    ])))
    products = [product_for_drawing(d) or {} for d in drawings]
    names = "、".join(dict.fromkeys(p.get("name") for p in products if p.get("name")))
    projects = "、".join(dict.fromkeys(p.get("projectName") for p in products if p.get("projectName")))
    if names:
        info["product_names"] = names
    if projects:
        info["project_names"] = projects
    if drawings:
        info["drawings"] = drawings
    if not info.get("batch_label"):
        info["batch_label"] = str(summary.get("batch_label") or summary.get("time_label") or summary.get("batch") or "").strip()
    return info


def write_current_workbook(
    path: Path,
    final_rows,
    summary: dict | None = None,
    yield_change: dict | None = None,
    header_info: dict | None = None,
) -> dict:
    """Write only the standard current-sheet workbook (logo + 各电流表).

    Does not write or touch the companion 标签数据库.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    summary = summary or {}
    final_rows = normalize_force_records(final_rows)
    header_info = _header_info_from_rows(final_rows, summary, header_info)
    drawings = []
    serials = []
    seen = set()
    for rec in final_rows:
        serial = rec.get("serial") or ""
        key = pair_serial_key(serial)
        dno = drawing_no(serial)
        if dno:
            drawings.append(dno)
        if key and key not in seen:
            seen.add(key)
            serials.append(serial)

    current_names = [f"{item[1]}{item[3]}" for item in CURRENT_SHEET_SPECS]
    current_wb, tpl = template_sheet.load_template_workbook()
    build_standard_sheet(current_wb, extra_drawings=sorted(set(drawings)))
    from drawing_codes import drawing_no_from_serial
    from collections import defaultdict
    aliases = defaultdict(set)
    for row in final_rows:
        sn = row.get("serial") or ""
        actual = drawing_no_from_serial(sn)
        if actual and actual != drawing_no(sn):
            aliases[drawing_no(sn)].add(actual)
    index = current_wb["标准索引"]
    original = list(index.values)
    known = {r[1] for r in original}
    for row in original[1:]:
        for alias in sorted(aliases.get(row[1], set()) - known):
            index.append([alias + row[0][len(row[1]):], alias, *row[2:]])
    chart_infos = build_current_sheets(
        current_wb, final_rows, tpl=tpl, reserve=summary.get("reserve", False),
        date_text=datetime.now().strftime("%Y%m%d"),
        header_info=header_info,
    )
    current_wb.remove(tpl)
    if yield_change:
        for name in current_names:
            if name in current_wb.sheetnames:
                apply_yield_change_table(current_wb[name], yield_change)
    _order_sheets(current_wb, [*current_names, "标准", "标准索引"])
    _select_sheet(current_wb, current_names[0])
    unify_fonts(current_wb)
    template_sheet.fill_current_sheet_limit_values(current_wb)
    current_wb.save(path)
    template_sheet.inject_template_drawings(path, chart_infos)
    return {
        "path": str(path),
        "paths": [str(path)],
        "serials": serials,
        "rows": len(final_rows),
    }


def write_workbook(
    path: Path,
    final_rows,
    summary: dict,
    print_date=None,
    database_path: Path | None = None,
    header_info: dict | None = None,
) -> dict:
    """Write the current-sheet workbook and its database/label companion."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    database_path = Path(database_path) if database_path else label_database_path(path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    final_rows = normalize_force_records(final_rows)
    header_info = _header_info_from_rows(final_rows, summary, header_info)

    drawings = []
    serials = []
    seen = set()
    for rec in final_rows:
        serial = rec.get("serial") or ""
        key = pair_serial_key(serial)
        dno = drawing_no(serial)
        if dno:
            drawings.append(dno)
        if key and key not in seen:
            seen.add(key)
            serials.append(serial)

    current_names = [f"{item[1]}{item[3]}" for item in CURRENT_SHEET_SPECS]

    # File A: six current sheets, plus the existing Standard/Standard Index
    # dependency pages needed by the limit and cross-current formulas.
    current_wb, tpl = template_sheet.load_template_workbook()
    build_standard_sheet(current_wb, extra_drawings=sorted(set(drawings)))
    from drawing_codes import drawing_no_from_serial
    from collections import defaultdict
    aliases = defaultdict(set)
    for row in final_rows:
        sn = row.get("serial") or ""
        actual = drawing_no_from_serial(sn)
        if actual and actual != drawing_no(sn):
            aliases[drawing_no(sn)].add(actual)
    index = current_wb["标准索引"]
    original = list(index.values)
    known = {r[1] for r in original}
    for row in original[1:]:
        for alias in sorted(aliases.get(row[1], set()) - known):
            index.append([alias + row[0][len(row[1]):], alias, *row[2:]])
    chart_infos = build_current_sheets(
        current_wb, final_rows, tpl=tpl, reserve=summary.get("reserve", False), date_text=datetime.now().strftime("%Y%m%d"),
        header_info=header_info,
    )
    current_wb.remove(tpl)
    _order_sheets(current_wb, [*current_names, "标准", "标准索引"])
    _select_sheet(current_wb, current_names[0])
    unify_fonts(current_wb)
    template_sheet.fill_current_sheet_limit_values(current_wb)
    current_wb.save(path)
    template_sheet.inject_template_drawings(path, chart_infos)

    # File B: keep the established database and label formula flow intact.
    database_wb = Workbook()
    database_wb.remove(database_wb.active)
    build_standard_sheet(database_wb, extra_drawings=sorted(set(drawings)))
    build_database_sheet(database_wb, final_rows)
    first_serial = serials[0] if serials else ""
    date_value = print_date if print_date is not None else "=TODAY()"
    build_label_sheet(database_wb, first_serial, print_date=date_value)
    build_note_sheet(database_wb, summary)
    build_force_anomaly_sheet(database_wb, final_rows)
    database_order = ["说明", "数据异常清单", "标准", "数据库", "标签格式", "标准索引"]
    _order_sheets(database_wb, database_order)
    _select_sheet(database_wb, "数据库")
    unify_fonts(database_wb)
    database_wb.save(database_path)

    return {
        "path": str(path),
        "databasePath": str(database_path),
        "paths": [str(path), str(database_path)],
        "serials": serials,
        "rows": len(final_rows),
    }
