"""Read 产线示工机 export workbooks into the app's per-current record shape.

The production-line sheet is not a SettingNo / Upper-Lower template. Column
layout is discovered from header text (Group N, 第X速, 复原力/压缩力, 激励电流),
and each row's Group is aligned to 0.03A / 1.1A / 1.9A from that row's current
cells — never by assuming Group 1 is 1.9A.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook
from sheet_visibility import detection_worksheet, workbook_hidden_sheet_names

from drawing_codes import (
    canonical_device_name,
    extract_serial,
    line_station_from_text,
    serial_position,
    serial_side,
)

SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
SPEED_CN = {"一": 0.052, "二": 0.131, "三": 0.262, "四": 0.393, "五": 0.524, "六": 1.048}
CURRENTS = ("0.03A", "1.1A", "1.9A")
DIRS = ("R", "C")

MEASURED_RE = re.compile(
    r"Group\s*([123]).*第([一二三四五六])速(?:\s*\(([\d.]+))?[^\u4e00]*?(复原力|压缩力)\s*$"
)
LIMIT_RE = re.compile(r"Group\s*([123])第([一二三四五六])速(复原力|压缩力)(上限|下限)")
JUDGE_RE = re.compile(r"Group\s*([123])第([一二三四五六])速(复原力|压缩力)判断结果")
GROUP_CURRENT_RE = re.compile(r"Group\s*([123])激励电流")


def nearest_speed(val):
    return min(SPEEDS, key=lambda s: abs(s - float(val)))


def parse_number(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return int(number) if number.is_integer() else number
    text = str(value).strip().replace(",", "")
    try:
        number = float(text)
        return int(number) if number.is_integer() else number
    except ValueError:
        return None


def parse_time(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 20000 < float(value) < 100000:
            try:
                return datetime(1899, 12, 30) + timedelta(days=float(value))
            except (OverflowError, ValueError):
                return None
        return None
    text = str(value).strip()
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    return None


def normalize_current_value(val):
    """Map a cell to 0.03A / 1.1A / 1.9A by the numeric value, not by Group index."""
    if val is None or val == "":
        return None
    try:
        value = float(val)
    except (TypeError, ValueError):
        match = re.search(r"(0\.03|1\.10?|1\.90?)", str(val))
        if not match:
            return None
        value = float(match.group(1))
    nearest = min(CURRENTS, key=lambda item: abs(float(item[:-1]) - value))
    if abs(float(nearest[:-1]) - value) > 0.15:
        return None
    return nearest


def header_cells(header):
    return [str(raw).strip() if raw is not None else "" for raw in (header or ())]


def is_line_header(header) -> bool:
    """True when the header looks like a 产线示工机 export (not SettingNo)."""
    texts = [cell for cell in header_cells(header) if cell]
    if not texts:
        return False
    has_current = any(GROUP_CURRENT_RE.search(text) for text in texts)
    has_force = any(
        MEASURED_RE.search(text) and "上限" not in text and "下限" not in text and "判断" not in text
        for text in texts
    )
    return bool(has_current and has_force)


def header_index(header):
    return {str(h).strip(): i for i, h in enumerate(header or ()) if h not in (None, "")}


def _written_speed_issue(cn, spd, expected, header_text, group, direc):
    """Describe a parenthesis speed that disagrees with 第X速, or a typo like 0.1524."""
    try:
        written = float(spd)
    except (TypeError, ValueError):
        return {
            "kind": "header_speed_typo",
            "group": group,
            "cn": cn,
            "direction": direc,
            "written": spd,
            "expected": expected,
            "header": header_text,
        }
    if abs(written - expected) <= 1e-6:
        return None
    kind = "header_speed_mismatch" if any(abs(written - item) <= 1e-4 for item in SPEEDS) else "header_speed_typo"
    return {
        "kind": kind,
        "group": group,
        "cn": cn,
        "direction": direc,
        "written": written,
        "expected": expected,
        "header": header_text,
    }


def build_line_colmaps(header):
    """Map measured / limit / judge columns.

    When the header has both 第X速 and a parenthesis speed, the 第X速 convention
    (SPEED_CN) wins. A written speed that disagrees — including typos such as
    0.1524 — is recorded on `issues` so the validity check can tell the user,
    but it is not used to place the column.
    """
    measured = {}
    limits = {}
    judges = {}
    group_current_cols = {}
    issues = []
    for i, raw in enumerate(header or ()):
        if raw is None:
            continue
        h = str(raw).strip()
        if not h:
            continue
        m = MEASURED_RE.search(h)
        if m and "上限" not in h and "下限" not in h and "判断" not in h:
            g, cn, spd, direc = m.group(1), m.group(2), m.group(3), m.group(4)
            speed = SPEED_CN[cn]
            if spd:
                issue = _written_speed_issue(cn, spd, speed, h, g, direc)
                if issue:
                    issues.append(issue)
            direction = "R" if direc == "复原力" else "C"
            measured[(g, direction, speed)] = i
            continue
        m = LIMIT_RE.search(h)
        if m:
            g, cn, direc, kind = m.group(1), m.group(2), m.group(3), m.group(4)
            speed = SPEED_CN[cn]
            direction = "R" if direc == "复原力" else "C"
            limits.setdefault((g, direction, speed), {})[kind] = i
            continue
        m = JUDGE_RE.search(h)
        if m:
            g, cn, direc = m.group(1), m.group(2), m.group(3)
            speed = SPEED_CN[cn]
            direction = "R" if direc == "复原力" else "C"
            judges[(g, direction, speed)] = i
            continue
        m = GROUP_CURRENT_RE.match(h)
        if m:
            group_current_cols[m.group(1)] = i
    expected = {(str(g), d, sp) for g in (1, 2, 3) for d in DIRS for sp in SPEEDS}
    missing_m = sorted(expected - set(measured))
    missing_l = sorted(
        k for k in expected if "上限" not in limits.get(k, {}) or "下限" not in limits.get(k, {})
    )
    if missing_m:
        issues.append({"kind": "missing_measured_columns", "keys": missing_m})
    if missing_l:
        issues.append({"kind": "missing_limit_columns", "keys": missing_l})
    return measured, limits, judges, group_current_cols, issues


def resolve_line_device(filename, relative_path="") -> str:
    """Name the station from the file name / path; never invent 1/2/3号机."""
    return (
        line_station_from_text(filename)
        or line_station_from_text(relative_path)
        or "产线"
    )


def is_line_workbook(path) -> bool:
    path = Path(path)
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return False
    try:
        workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except Exception:
        return False
    try:
        sheet = detection_worksheet(workbook, path)
        if sheet is None:
            return False
        header = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
        return is_line_header(header)
    except Exception:
        return False
    finally:
        workbook.close()


def _cell(row, index):
    if index is None or index < 0 or index >= len(row):
        return None
    return row[index]


def _specs_for_current(lims, current):
    specs = []
    complete = True
    for direction in DIRS:
        for speed in SPEEDS:
            pair = lims.get((current, direction, speed))
            if not pair or pair[0] is None or pair[1] is None:
                complete = False
                # Do not fall back to the catalogue: line compression is usually
                # positive, while Siqi / catalogue limits are signed negative.
                specs.append({"direction": direction, "speed": speed, "lsl": -1e12, "usl": 1e12})
            else:
                lo, hi = pair
                if lo > hi:
                    lo, hi = hi, lo
                specs.append({"direction": direction, "speed": speed, "lsl": lo, "usl": hi})
    return specs, complete


def records_from_line_rows(header, rows, source_name, source_device, source_sheet, sequence_start=0):
    source_device = canonical_device_name(source_device) or source_device
    measured, limits, _judges, gcur, _issues = build_line_colmaps(header)
    idx = header_index(header)
    records = []
    rejected = []
    sequence = sequence_start
    for rno, row in enumerate(rows, 2):
        if not row or not any(value not in (None, "") for value in row):
            continue
        barcode = row[0] if row else None
        if not barcode:
            continue
        serial = extract_serial(barcode)
        if not serial:
            rejected.append({
                "file": source_name,
                "sheet": source_sheet,
                "row": rno,
                "setting": str(barcode),
                "sourceDevice": source_device,
                "sourceFamily": "line",
            })
            continue
        group_to_current = {}
        for g, col in gcur.items():
            group_to_current[g] = normalize_current_value(_cell(row, col))
        forces = {}
        lims = {}
        for (g, d, sp), col in measured.items():
            cur = group_to_current.get(g)
            if not cur:
                continue
            # Keep the cell as-is. Line compression is typically already positive;
            # do not take abs() or flip the sign.
            forces[(cur, d, sp)] = parse_number(_cell(row, col))
        for (g, d, sp), cols in limits.items():
            cur = group_to_current.get(g)
            if not cur:
                continue
            lo = parse_number(_cell(row, cols.get("下限")))
            hi = parse_number(_cell(row, cols.get("上限")))
            if lo is None or hi is None:
                continue
            if lo > hi:
                lo, hi = hi, lo
            lims[(cur, d, sp)] = (lo, hi)
        time_cell = _cell(row, idx["测试时间"]) if "测试时间" in idx else None
        stamp = parse_time(time_cell)
        measured_text = ""
        if time_cell not in (None, ""):
            measured_text = stamp.strftime("%Y-%m-%d %H:%M:%S") if stamp else str(time_cell).strip()
        total_col = None
        for key in ("总结果", "总判断结果", "判断结果"):
            if key in idx:
                total_col = idx[key]
                break
        if total_col is None:
            for name, col in idx.items():
                if "总结果" in str(name):
                    total_col = col
                    break
        source_total = _cell(row, total_col) if total_col is not None else None
        for current in CURRENTS:
            values = [forces.get((current, direction, speed)) for direction in DIRS for speed in SPEEDS]
            if all(value is None for value in values):
                continue
            specs, _complete = _specs_for_current(lims, current)
            sequence += 1
            records.append({
                "key": f"{sequence}",
                "serial": serial,
                "position": serial_position(serial) or "unknown",
                "side": serial_side(serial),
                "current": current,
                "values": values,
                "specs": specs,
                "measured": measured_text,
                "measuredSort": stamp.isoformat() if stamp else datetime.min.isoformat(),
                "sourceFile": source_name,
                "sourceSheet": source_sheet,
                "sourceRow": rno,
                "sourceDevice": source_device,
                "retestIndex": 0,
                "sequence": sequence,
                "sourceTotal": source_total,
            })
    return records, rejected, sequence


def load_line_records(path, source_name, source_device, sequence_start=0):
    path = Path(path)
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        sheet = detection_worksheet(workbook, path)
        if sheet is None:
            return [], [{"file": source_name, "sheet": "", "row": 1, "setting": "可见工作表均为空或全部隐藏", "sourceDevice": source_device, "sourceFamily": "line"}], sequence_start
        rows = sheet.iter_rows(values_only=True)
        header = next(rows, ())
        if not is_line_header(header):
            return [], [{"file": source_name, "sheet": sheet.title, "row": 1, "setting": "未识别到产线示工机表头", "sourceDevice": source_device, "sourceFamily": "line"}], sequence_start
        return records_from_line_rows(
            header, rows, source_name, source_device, sheet.title, sequence_start
        )
    finally:
        workbook.close()
