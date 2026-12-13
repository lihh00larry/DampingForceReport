# -*- coding: utf-8 -*-
"""Read 思齐力值汇总 workbooks that use a Sample SN. layout.

This is a third source format, distinct from SettingNo raw exports and
产线示工机 tables. Sheet-level Upper / Nominal / Lower values are not
copied onto records and must not be written into products.json.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from drawing_codes import extract_serial, parse_device_name, serial_position, serial_side
from openpyxl import load_workbook
from sheet_visibility import iter_visible_worksheets, workbook_hidden_sheet_names

CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
SAMPLE_SN_RE = re.compile(r"^\s*sample\s*sn\.?\s*$", re.I)
CURRENT_IN_TEXT_RE = re.compile(
    r"(?<![\d.])(0\.03|1\.10?|1\.90?)(?:A)?(?=[_\-\s]|$)",
    re.I,
)
PLACEHOLDER_RE = re.compile(r"留空")
DATE_LABEL_RE = re.compile(r"日期|date", re.I)
CURRENT_LABEL_RE = re.compile(r"电流|current", re.I)
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
YMD_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")


def normalize_current(text):
    match = CURRENT_IN_TEXT_RE.search(str(text or ""))
    if not match:
        return None
    value = float(match.group(1))
    return min(CURRENTS, key=lambda item: abs(float(item[:-1]) - value))


def parse_number(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return None


def normalize_speed_header(cell):
    if cell in (None, ""):
        return None
    if isinstance(cell, (int, float)) and not isinstance(cell, bool):
        return float(cell)
    text = str(cell).strip()
    text = re.sub(r"(?i)\s*(m/s|mps|rebound|compression|复原|压缩)\s*", " ", text).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def is_sample_sn_label(cell) -> bool:
    if cell in (None, ""):
        return False
    return bool(SAMPLE_SN_RE.match(str(cell).strip()))


def is_placeholder_serial(text) -> bool:
    raw = str(text or "").strip().replace("（", "(").replace("）", ")")
    if not raw:
        return True
    return bool(PLACEHOLDER_RE.search(raw))


def force_column_map(header_row):
    """Map 12 force columns: first six standard speeds = rebound, next six = compression.

    Speeds in this summary are often unsigned on both sides, with an empty
    column between the two blocks. Never negate compression after reading.
    """
    if not header_row:
        return None
    signed_hits = []
    for idx, cell in enumerate(header_row):
        speed = normalize_speed_header(cell)
        if speed is None:
            continue
        mag = abs(speed)
        exact = min(SPEEDS, key=lambda item: abs(item - mag))
        if abs(exact - mag) > 1e-6:
            continue
        signed_hits.append((idx, exact if speed >= 0 else -exact))
    if not signed_hits:
        return None

    r_map, c_map = {}, {}
    for idx, value in signed_hits:
        if value > 0:
            r_map.setdefault(value, idx)
        else:
            c_map.setdefault(-value, idx)
    if all(speed in r_map for speed in SPEEDS) and all(speed in c_map for speed in SPEEDS):
        return [r_map[speed] for speed in SPEEDS] + [c_map[speed] for speed in SPEEDS]

    used = set()
    r_idxs, c_idxs = [], []
    for target in SPEEDS:
        found = next(
            (idx for idx, value in signed_hits if idx not in used and abs(abs(value) - target) < 1e-6),
            None,
        )
        if found is None:
            break
        used.add(found)
        r_idxs.append(found)
    if len(r_idxs) == 6:
        for target in SPEEDS:
            found = next(
                (idx for idx, value in signed_hits if idx not in used and abs(abs(value) - target) < 1e-6),
                None,
            )
            if found is None:
                break
            used.add(found)
            c_idxs.append(found)
    if len(r_idxs) == 6 and len(c_idxs) == 6:
        return r_idxs + c_idxs
    return None


def find_siqi_summary_layout(rows):
    """Return layout dict when a visible sheet is a Sample SN. summary, else None."""
    for index, row in enumerate(rows or ()):
        if not row:
            continue
        serial_col = next((idx for idx, cell in enumerate(row) if is_sample_sn_label(cell)), None)
        if serial_col is None:
            continue
        col_map = force_column_map(row)
        if col_map is None:
            for other in range(index - 1, max(-1, index - 20), -1):
                col_map = force_column_map(rows[other] if other < len(rows) else ())
                if col_map:
                    break
        if col_map is None:
            for other in range(index + 1, min(len(rows), index + 6)):
                col_map = force_column_map(rows[other])
                if col_map:
                    break
        if col_map is None:
            continue
        return {"header_index": index, "serial_col": serial_col, "col_map": col_map}
    return None


def is_siqi_summary_rows(rows) -> bool:
    return find_siqi_summary_layout(rows) is not None


def parse_sheet_date(*values):
    """Parse a workbook date such as 20261127 or 2026-11-27. Do not invent a time of day."""
    for value in values:
        if value in (None, ""):
            continue
        if isinstance(value, datetime):
            return datetime(value.year, value.month, value.day), value.strftime("%Y-%m-%d")
        text = str(value).strip()
        match = ISO_DATE_RE.match(text) or YMD_RE.match(text)
        if not match:
            if isinstance(value, (int, float)) and not isinstance(value, bool) and float(value).is_integer():
                text = f"{int(value):08d}"
                match = YMD_RE.match(text)
        if not match:
            continue
        year, month, day = (int(part) for part in match.groups())
        try:
            parsed = datetime(year, month, day)
        except ValueError:
            continue
        return parsed, parsed.strftime("%Y-%m-%d")
    return None, ""


def _neighbor_cells(row, index):
    cells = []
    if not row or index is None:
        return cells
    for offset in (1, 2, 3, -1, 0):
        other = index + offset
        if 0 <= other < len(row):
            cells.append(row[other])
    return cells


def sheet_metadata(sheet_title, rows, header_index):
    current = normalize_current(sheet_title)
    measured_dt, measured = None, ""
    prefix = list(rows[: header_index + 1] if header_index is not None else rows or [])
    for row in prefix:
        if not row:
            continue
        for idx, cell in enumerate(row):
            if cell in (None, ""):
                continue
            text = str(cell)
            if current is None and CURRENT_LABEL_RE.search(text):
                for value in _neighbor_cells(row, idx):
                    found = normalize_current(value)
                    if found:
                        current = found
                        break
                if current is None:
                    current = normalize_current(text)
            if measured_dt is None and DATE_LABEL_RE.search(text):
                measured_dt, measured = parse_sheet_date(*_neighbor_cells(row, idx))
    return current, measured, (measured_dt.isoformat() if measured_dt else datetime.min.isoformat())


def resolve_siqi_summary_device(*parts) -> str:
    """Name the source 思齐, or 1/2/3号机 when that token is present. Never invent 4号机."""
    mapped = parse_device_name(*parts)
    if mapped:
        return mapped
    return "思齐"


def is_siqi_summary_workbook(path) -> bool:
    path = Path(path)
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return False
    try:
        workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except Exception:
        return False
    try:
        hidden_names = workbook_hidden_sheet_names(path)
        for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names):
            rows = list(sheet.iter_rows(values_only=True))
            if is_siqi_summary_rows(rows):
                return True
        return False
    except Exception:
        return False
    finally:
        workbook.close()


def records_from_summary_rows(rows, sheet_title, source_name, source_device, sequence_start=0, layout=None):
    layout = layout or find_siqi_summary_layout(rows)
    if not layout:
        return [], [], sequence_start
    sheet_current, measured, measured_sort = sheet_metadata(sheet_title, rows, layout["header_index"])
    serial_col = layout["serial_col"]
    col_map = layout["col_map"]
    records, rejected = [], []
    sequence = sequence_start
    for offset, row in enumerate(rows[layout["header_index"] + 1 :], layout["header_index"] + 2):
        if not row or not any(value not in (None, "") for value in row):
            continue
        raw = row[serial_col] if serial_col < len(row) else None
        if is_placeholder_serial(raw):
            continue
        text = str(raw or "").replace(":", "").strip()
        serial = extract_serial(text)
        if not serial:
            continue
        current = sheet_current or normalize_current(text)
        if not current:
            rejected.append({
                "file": source_name,
                "sheet": sheet_title,
                "row": offset,
                "setting": text,
            })
            continue
        values = [parse_number(row[index] if index < len(row) else None) for index in col_map]
        if all(value is None for value in values):
            rejected.append({
                "file": source_name,
                "sheet": sheet_title,
                "row": offset,
                "setting": serial,
                "serial": serial,
                "current": current,
                "reason": "missing_measurements",
                "missingIndices": list(range(12)),
            })
            continue
        sequence += 1
        records.append({
            "key": f"{sequence}",
            "serial": serial,
            "position": serial_position(serial) or "unknown",
            "side": serial_side(serial),
            "current": current,
            "values": values,
            "measured": measured,
            "measuredSort": measured_sort,
            "sourceFile": source_name,
            "sourceSheet": sheet_title,
            "sourceRow": offset,
            "sourceDevice": source_device,
            "retestIndex": 0,
            "sequence": sequence,
        })
    return records, rejected, sequence


def load_siqi_summary_records(path, source_name, source_device, sequence_start=0):
    """Read visible Sample SN. sheets only. Hidden worksheets are ignored."""
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    records, rejected, sequence = [], [], sequence_start
    try:
        hidden_names = workbook_hidden_sheet_names(path)
        for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names):
            rows = list(sheet.iter_rows(values_only=True))
            layout = find_siqi_summary_layout(rows)
            if not layout:
                continue
            sheet_records, sheet_rejected, sequence = records_from_summary_rows(
                rows, sheet.title, source_name, source_device, sequence, layout
            )
            records.extend(sheet_records)
            rejected.extend(sheet_rejected)
        if not records and not rejected:
            rejected.append({
                "file": source_name,
                "sheet": "",
                "row": 1,
                "setting": "未识别到 Sample SN. 思齐力值汇总表",
            })
    finally:
        workbook.close()
    return records, rejected, sequence
