"""Dedicated data-validity checks for damper batch source workbooks.

The reader already tries to interpret each file; this module turns that
inspection into a user-visible report: conclusion first, then file, sheet,
problem, and how the program handled it.
"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from pathlib import Path

from drawing_codes import extract_serial
from line_capture import (
    SPEED_CN,
    SPEEDS,
    build_line_colmaps,
    header_cells,
    is_line_header,
    parse_number,
)
from siqi_summary import is_siqi_summary_rows
from openpyxl import load_workbook
from sheet_visibility import detection_worksheet, iter_visible_worksheets, workbook_hidden_sheet_names
from force_anomalies import (
    FORCE_EXPORT_THRESHOLD_N,
    list_force_anomalies,
    suspicious_force_sources,
)
from missing_data import build_missing_findings
from current_label_validity import merge_current_label_into_validity

CN_LABEL = {"一": "第一速", "二": "第二速", "三": "第三速", "四": "第四速", "五": "第五速", "六": "第六速"}
CN_ORDER = "一二三四五六"
SETTING_HEADER = "SettingNo"


def _fmt_speed(value) -> str:
    if value is None or value == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value).strip()
    text = f"{number:.4f}".rstrip("0").rstrip(".")
    return text


STANDARD_SPEED_TEXT = "、".join(_fmt_speed(s) for s in SPEEDS)


def col_letter(index: int) -> str:
    if index < 0:
        return "?"
    number = index + 1
    letters = []
    while number:
        number, rem = divmod(number - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _display_name(path, source_name="") -> str:
    name = str(source_name or Path(path).name).strip() or Path(path).name
    # Stored uploads are prefixed 000_ / 001_; the user-facing name is the original.
    if re.match(r"^\d{3}_", name) and "_" in name:
        return name.split("_", 1)[1]
    return name


def _item(file, sheet, problem, action, kind, level="issue"):
    return {
        "file": file,
        "sheet": sheet or "",
        "problem": problem,
        "action": action,
        "kind": kind,
        "level": level,  # "issue" or "note"
    }


_SERIAL_PROBLEM_RE = re.compile(r"^序列号[^：:]+[：:]")
_SOURCE_TAIL_RE = re.compile(r"来源：.*$")


def validity_problem_pattern(item) -> str:
    """Strip per-unit serial and source line so same-type problems can be grouped."""
    text = str((item or {}).get("problem") or "").strip()
    text = _SERIAL_PROBLEM_RE.sub("", text)
    text = _SOURCE_TAIL_RE.sub("", text).strip()
    return text


def _unique_keep_order(values):
    out = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _summarize_action(action: str, count: int) -> str:
    text = str(action or "")
    if count <= 1:
        return text
    return text.replace("该件", "这些件")


def _merge_similar_validity_group(items) -> dict:
    first = dict(items[0])
    count = len(items)
    serials = _unique_keep_order(item.get("serial") for item in items)
    files = _unique_keep_order(item.get("file") or item.get("sourceFile") for item in items)
    sheets = _unique_keep_order(item.get("sheet") for item in items)
    unit_count = len(serials) if serials else count
    unit = "只" if serials or first.get("kind") == "missing_measurements" else "条"
    pattern = validity_problem_pattern(first)
    core = pattern[:-1] if pattern.endswith("。") else pattern
    if not core:
        core = "同类问题"
    problem = f"共 {unit_count} {unit}{core}。"
    if len(files) > 1:
        problem += "涉及文件：" + "、".join(files) + "。"
    merged = dict(first)
    merged["file"] = "、".join(files)
    merged["sheet"] = "、".join(sheets)
    merged["problem"] = problem
    merged["action"] = _summarize_action(first.get("action") or "", unit_count)
    merged["count"] = unit_count
    merged["serials"] = serials
    merged["summarized"] = True
    merged.pop("serial", None)
    return merged


def summarize_similar_validity_items(items):
    """Merge items with the same problem type and the same handling into one row.

    Different kinds, different missing patterns, or different handling (for example
    已纳入 vs 未纳入) stay as separate entries. A lone item is left unchanged.
    Already-summarized items are not rewritten.
    """
    groups = []
    index = {}
    for item in items or []:
        if item.get("summarized"):
            groups.append([item])
            continue
        key = (
            item.get("kind") or "",
            item.get("level") or "issue",
            validity_problem_pattern(item),
            str(item.get("action") or "").strip(),
        )
        if key not in index:
            index[key] = len(groups)
            groups.append([])
        groups[index[key]].append(item)
    out = []
    for bucket in groups:
        if len(bucket) == 1:
            out.append(bucket[0])
        else:
            out.append(_merge_similar_validity_group(bucket))
    return out


def summarize_line_speed_issues(issues) -> tuple[str, str] | None:
    """Return (problem, action) when 第X速 parentheses disagree with the convention."""
    mismatches = [item for item in issues if item.get("kind") in {"header_speed_mismatch", "header_speed_typo"}]
    if not mismatches:
        return None

    # Unique 第X速 mismatches (standard speed written on the wrong 第X速).
    by_cn = {}
    typos = []
    for item in mismatches:
        cn = item.get("cn") or ""
        written = _fmt_speed(item.get("written"))
        expected = _fmt_speed(item.get("expected"))
        if item.get("kind") == "header_speed_typo":
            typos.append((item.get("group"), cn, item.get("direction"), written, expected))
        else:
            by_cn.setdefault(cn, (written, expected))

    # Collisions: two different 第X速 in the same group+direction share a written speed.
    collisions = []
    seen = defaultdict(list)
    for item in mismatches:
        if item.get("kind") != "header_speed_mismatch":
            continue
        key = (str(item.get("group")), item.get("direction"), _fmt_speed(item.get("written")))
        seen[key].append(item.get("cn"))
    # Also detect collision against a correctly labeled column: e.g. 第二速(0.524)
    # collides with 第五速(0.524) which itself is not a mismatch. Callers may pass
    # extra collision hints via issues of kind header_speed_collision.
    for item in issues:
        if item.get("kind") == "header_speed_collision":
            collisions.append(item)

    parts = ["表头第X速顺序完整，但括号内速度与第X速约定不一致。"]
    clauses = []
    for cn in CN_ORDER:
        if cn not in by_cn:
            continue
        written, expected = by_cn[cn]
        clauses.append(f"{CN_LABEL[cn]}写成({written})，约定为({expected})")
    if clauses:
        parts.append("；".join(clauses) + "。")

    for item in issues:
        if item.get("kind") != "header_speed_collision":
            continue
        written = _fmt_speed(item.get("written"))
        labels = "与".join(CN_LABEL.get(cn, cn) for cn in item.get("cns") or [])
        parts.append(
            f"{labels}的括号都写成了({written})；若按括号对列，后写的列会覆盖先写的列，第一速 0.052 也会被读空。"
        )

    typo_bits = []
    seen_typo = set()
    for group, cn, direc, written, expected in typos:
        key = (group, cn, direc, written)
        if key in seen_typo:
            continue
        seen_typo.add(key)
        typo_bits.append(
            f"Group{group} {CN_LABEL.get(cn, cn)}{direc}写成({written})，不是标准速度"
        )
    if typo_bits:
        parts.append(
            "、".join(typo_bits)
            + f"（第一至第六速应为 {STANDARD_SPEED_TEXT}）。"
        )

    problem = "".join(parts)
    action = (
        "已按第X速纠正读取，不采用写错的括号速度。"
        "力值按第一速=0.052、第二速=0.131、第三速=0.262、第四速=0.393、第五速=0.524、第六速=1.048 对齐。"
    )
    return problem, action


def _collisions_from_header(header) -> list[dict]:
    """Find same-group-direction columns whose written parenthesis speed coincides."""
    pattern = re.compile(
        r"Group\s*([123]).*第([一二三四五六])速(?:\s*\(([\d.]+))?[^\u4e00]*?(复原力|压缩力)\s*$"
    )
    buckets = defaultdict(list)
    for raw in header or ():
        if raw in (None, ""):
            continue
        text = str(raw).strip()
        if "上限" in text or "下限" in text or "判断" in text:
            continue
        match = pattern.search(text)
        if not match or not match.group(3):
            continue
        try:
            written = float(match.group(3))
        except ValueError:
            continue
        key = (match.group(1), match.group(4), _fmt_speed(written))
        buckets[key].append(match.group(2))
    out = []
    seen = set()
    for (group, direc, written), cns in buckets.items():
        unique = []
        for cn in CN_ORDER:
            if cn in cns and cn not in unique:
                unique.append(cn)
        if len(unique) < 2:
            continue
        key = (tuple(unique), written)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "kind": "header_speed_collision",
            "group": group,
            "direction": direc,
            "written": written,
            "cns": unique,
        })
    return out


def _complete_speed_order(measured) -> bool:
    # After 第X速 mapping, every group+direction should have all six speeds.
    needed = {(str(g), d, sp) for g in (1, 2, 3) for d in ("R", "C") for sp in SPEEDS}
    return needed <= set(measured or {})


def inspect_line_header(header) -> list[dict]:
    measured, _limits, _judges, _gcur, issues = build_line_colmaps(header)
    issues = list(issues or [])
    issues.extend(_collisions_from_header(header))
    if not _complete_speed_order(measured):
        # already recorded as missing_measured_columns when keys are absent
        pass
    return issues, measured


def _decode_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("gb18030", errors="replace")


def _iter_workbook_sheets(path: Path):
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        for sheet in iter_visible_worksheets(workbook, path):
            rows = sheet.iter_rows(values_only=True)
            header = next(rows, ())
            yield sheet.title, header, rows
    finally:
        workbook.close()


def _normalize_speed_header(cell):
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


def describe_settingno_layout(header_row) -> tuple[str | None, str | None, str | None]:
    """Return (kind, problem_or_note, action) for a SettingNo speed header.

    kind is 'note' when the 12 force columns are recognized (gapped or contiguous),
    or 'issue' when they cannot be mapped.
    """
    if not header_row:
        return "issue", "未识别到力值速度列表头。", "该表未读入，请核对是否为思齐 1/2/3 号机的 SettingNo 导出表。"

    signed = []
    for idx, cell in enumerate(header_row):
        speed = _normalize_speed_header(cell)
        if speed is None:
            continue
        mag = abs(speed)
        exact = min(SPEEDS, key=lambda item: abs(item - mag))
        if abs(exact - mag) > 1e-6:
            # obvious typo in a speed header
            signed.append((idx, speed, None))
            continue
        signed.append((idx, exact if speed >= 0 else -exact, exact))

    typo = [item for item in signed if item[2] is None]
    usable = [item for item in signed if item[2] is not None]
    if typo and not usable:
        written = "、".join(f"{col_letter(i)}列({_fmt_speed(val)})" for i, val, _ in typo[:6])
        return (
            "issue",
            f"表头速度不是标准测点：{written}。标准速度应为 {STANDARD_SPEED_TEXT}。",
            "未按这些错标速度读值，避免把列位置读串。该表未读入。",
        )

    r_idxs, c_idxs = [], []
    used = set()
    for target in SPEEDS:
        found = next((idx for idx, value, _exact in usable if idx not in used and value > 0 and abs(abs(value) - target) < 1e-6), None)
        if found is None:
            found = next((idx for idx, value, _exact in usable if idx not in used and abs(abs(value) - target) < 1e-6), None)
        if found is None:
            break
        used.add(found)
        r_idxs.append(found)
    if len(r_idxs) == 6:
        for target in SPEEDS:
            found = next((idx for idx, value, _exact in usable if idx not in used and value < 0 and abs(abs(value) - target) < 1e-6), None)
            if found is None:
                found = next((idx for idx, value, _exact in usable if idx not in used and abs(abs(value) - target) < 1e-6), None)
            if found is None:
                break
            used.add(found)
            c_idxs.append(found)

    if len(r_idxs) != 6 or len(c_idxs) != 6:
        return (
            "issue",
            "未识别到完整的复原、压缩各六速力值列。",
            "该表未读入，避免按固定列号硬套把空列读成压缩力或漏读末点。",
        )

    # Contiguous H–S (7..18) vs gapped H–M / N empty / O–T (7..12, 14..19)
    if r_idxs == list(range(7, 13)) and c_idxs == list(range(14, 20)):
        return (
            "note",
            "识别到复原与压缩之间有空分隔列（H–M 复原，N 列空，O–T 压缩）。",
            "已按此布局读取，没有把空列当成压缩力，也没有漏读末点。",
        )
    if r_idxs == list(range(7, 13)) and c_idxs == list(range(13, 19)):
        return (
            "note",
            "识别到复原与压缩贴齐排列（H–S，无空分隔列）。",
            "已按此布局读取，没有按带空列的布局错位。",
        )
    rebound = "、".join(col_letter(i) for i in r_idxs)
    compression = "、".join(col_letter(i) for i in c_idxs)
    return (
        "note",
        f"已从速度表头识别复原列（{rebound}）与压缩列（{compression}）。",
        "已按表头速度列位置读取，没有固定套用同一段列号。",
    )


def _count_missing_points(records) -> int:
    total = 0
    for item in records:
        for value in item.get("values") or []:
            if value is None:
                total += 1
    return total


def _serial_notes(records, rejected, source_name, display, sheet="") -> list[dict]:
    items = []
    file_rejected = [row for row in rejected or [] if row.get("file") == source_name and row.get("reason") != "missing_measurements"]
    if sheet:
        file_rejected = [row for row in file_rejected if (row.get("sheet") or "") == sheet]
    if file_rejected:
        examples = []
        for row in file_rejected[:3]:
            setting = str(row.get("setting") or "").strip()
            if setting:
                examples.append(f"第{row.get('row')}行 {setting}")
        example_text = "；".join(examples)
        problem = f"有 {len(file_rejected)} 行未能识别序列号或条码，未作为产品读入。"
        if example_text:
            problem += f"示例：{example_text}。"
        items.append(_item(
            display,
            sheet or (file_rejected[0].get("sheet") if file_rejected else ""),
            problem,
            "这些行已跳过，没有把无法识别的内容当成产品编号，也没有补造序列号。",
            "unrecognized_serial",
            "issue",
        ))
    return items


def inspect_line_file(path, source_name, records, rejected) -> list[dict]:
    items = []
    display = _display_name(path, source_name)
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        sheet = detection_worksheet(workbook, path)
        if sheet is None:
            workbook.close()
            return [_item(display, "", "可见工作表均为空或全部隐藏。", "未读取隐藏工作表。", "no_visible_sheet", "issue")]
        title = sheet.title
        rows = sheet.iter_rows(values_only=True)
        header = next(rows, ())
    except Exception:
        workbook.close()
        return [_item(display, "", "无法打开或读取该工作簿。", "该文件未读入。", "unreadable", "issue")]
    try:
        if not is_line_header(header):
            items.append(_item(
                display, title,
                "未识别到产线示工机表头（需要 Group 激励电流和第X速复原力/压缩力）。",
                "未按产线表示读取。若这是思齐 1/2/3 号机的 SettingNo 表，会改走思齐读法。",
                "unrecognized_line_header",
                "issue",
            ))
            return items
        issues, measured = inspect_line_header(header)
        speed = summarize_line_speed_issues(issues)
        if speed:
            problem, action = speed
            # If 第X速 order is not complete, don't claim it is.
            if not _complete_speed_order(measured):
                problem = problem.replace("表头第X速顺序完整，但括号内速度与第X速约定不一致。", "表头括号内速度与第X速约定不一致。")
            items.append(_item(display, title, problem, action, "header_speed_mismatch", "issue"))
        for issue in issues:
            if issue.get("kind") == "missing_measured_columns":
                items.append(_item(
                    display, title,
                    "应有测点列缺失或无法按第X速对齐。",
                    "缺失的测点按缺测处理，不补值，也不把同档其余已测出的点整档作废。",
                    "missing_measured_columns",
                    "issue",
                ))
            elif issue.get("kind") == "missing_limit_columns":
                items.append(_item(
                    display, title,
                    "部分上下限列缺失。",
                    "已读出的上下限仍按点使用；缺上下限的测点不编造公差。",
                    "missing_limit_columns",
                    "issue",
                ))

        # Barcode / serial format on this sheet.
        colon_rows = 0
        data_rows = 0
        for row in rows:
            if not row or not any(value not in (None, "") for value in row):
                continue
            barcode = row[0]
            if not barcode:
                continue
            data_rows += 1
            text = str(barcode)
            if ":" in text:
                colon_rows += 1
        if colon_rows:
            items.append(_item(
                display, title,
                f"产品条码含半角冒号（{colon_rows} 行），格式可以识别。",
                "已去掉半角冒号后读取序列号，左右工位仍按文件名识别，不把工位当成产品左右。",
                "barcode_colon",
                "note",
            ))

        file_records = [row for row in records if row.get("sourceFile") == source_name]
        missing = _count_missing_points(file_records)
        if missing:
            items.append(_item(
                display, title,
                f"读取后仍有 {missing} 个测点为空。",
                "这些点按缺测处理，没有补值，也没有把同档其余已测出的点整档作废。",
                "missing_points",
                "issue",
            ))
        items.extend(_serial_notes(records, rejected, source_name, display, title))
        return items
    finally:
        workbook.close()


def inspect_settingno_text(header, data_rows, display, sheet, records, rejected, source_name) -> list[dict]:
    items = []
    if not header or str(header[0]).strip() != SETTING_HEADER:
        items.append(_item(
            display, sheet,
            "未识别到 SettingNo 表头。",
            "该表未按思齐 1/2/3 号机导出表读入。",
            "unrecognized_settingno",
            "issue",
        ))
        return items
    kind, text, action = describe_settingno_layout(header)
    items.append(_item(display, sheet, text, action, "siqi_layout", kind))
    file_records = [row for row in records if row.get("sourceFile") == source_name]
    missing = _count_missing_points(file_records)
    if missing:
        items.append(_item(
            display, sheet,
            f"读取后仍有 {missing} 个测点为空。",
            "这些点按缺测处理，没有补值，也没有把同档其余已测出的点整档作废。",
            "missing_points",
            "issue",
        ))
    items.extend(_serial_notes(records, rejected, source_name, display, sheet))
    return items


def inspect_siqi_summary_file(path, source_name, records, rejected) -> list[dict]:
    items = []
    display = _display_name(path, source_name)
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        hidden_names = workbook_hidden_sheet_names(path)
        saw = False
        for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names):
            rows = list(sheet.iter_rows(values_only=True))
            if not is_siqi_summary_rows(rows):
                continue
            saw = True
            items.append(_item(
                display, sheet.title,
                "识别到思齐力值汇总表（Sample SN.）。",
                "已按汇总表读入，序列号去掉电流前缀后配对；表内标准力值未写入产品配置。",
                "siqi_summary",
                "note",
            ))
            items.extend(_serial_notes(records, rejected, source_name, display, sheet.title))
        if not saw:
            items.append(_item(
                display, "",
                "未识别到 Sample SN. 思齐力值汇总表。",
                "该文件未按思齐力值汇总表读入。",
                "unrecognized_siqi_summary",
                "issue",
            ))
            return items
        file_records = [row for row in records if row.get("sourceFile") == source_name]
        missing = _count_missing_points(file_records)
        if missing:
            items.append(_item(
                display, "",
                f"读取后仍有 {missing} 个测点为空。",
                "这些点按缺测处理，没有补值，也没有把同档其余已测出的点整档作废。",
                "missing_points",
                "issue",
            ))
        return items
    except Exception:
        return [_item(display, "", "无法打开或读取该工作簿。", "该文件未读入。", "unreadable", "issue")]
    finally:
        workbook.close()


def inspect_path(path, source_name, source_device, records, rejected) -> list[dict]:
    path = Path(path)
    display = _display_name(path, source_name)
    suffix = path.suffix.lower()
    if suffix not in {".xlsx", ".xlsm", ".txt"}:
        return [_item(display, "", "不是可读取的 Excel 或 TXT 原始数据。", "该文件未读入。", "unsupported", "issue")]

    if suffix == ".txt":
        try:
            text = _decode_text(path)
        except Exception:
            return [_item(display, "TXT", "无法读取该文本文件。", "该文件未读入。", "unreadable", "issue")]
        reader = csv.reader(io.StringIO(text), delimiter="\t")
        header = next(reader, [])
        data_rows = list(reader)
        return inspect_settingno_text(header, data_rows, display, "TXT", records, rejected, source_name)

    try:
        workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        hidden_names = workbook_hidden_sheet_names(path)
        detect = detection_worksheet(workbook, hidden_names=hidden_names)
        first = next(detect.iter_rows(min_row=1, max_row=1, values_only=True), ()) if detect is not None else ()
        is_line = bool(first) and is_line_header(first)
        if not is_line:
            for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names):
                header = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
                if header and is_line_header(header):
                    is_line = True
                    break
        database_header = ()
        visible_titles = {sheet.title for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names)}
        if "数据库" in visible_titles:
            database_header = next(workbook["数据库"].iter_rows(min_row=2, max_row=2, values_only=True), ())
        workbook.close()
    except Exception:
        return [_item(display, "", "无法打开或读取该工作簿。", "该文件未读入。", "unreadable", "issue")]

    if is_line:
        return inspect_line_file(path, source_name, records, rejected)
    if list(database_header[:5]) == ["序号", "序列码", "电流", "电流@序号", "产品图号"]:
        return [_item(
            display, "数据库",
            "识别到本应用整理后的标签数据库。",
            "已只读导入数据库中的序列号、三档电流、十二点力值、来源和测量时间；未修改源文件。",
            "organized_database", "note",
        )]

    try:
        workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            hidden_names = workbook_hidden_sheet_names(path)
            saw_summary = False
            for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names):
                rows = list(sheet.iter_rows(values_only=True))
                if is_siqi_summary_rows(rows):
                    saw_summary = True
                    break
        finally:
            workbook.close()
    except Exception:
        saw_summary = False
    if saw_summary:
        return inspect_siqi_summary_file(path, source_name, records, rejected)

    items = []
    saw_setting = False
    saw_visible_current = False
    hidden_names: set[str] = set()
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        hidden_names = workbook_hidden_sheet_names(path)
        for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names):
            header = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
            if header and str(header[0] or "").strip() == SETTING_HEADER:
                saw_setting = True
                data_rows = list(sheet.iter_rows(min_row=2, values_only=True))
                items.extend(inspect_settingno_text(header, data_rows, display, sheet.title, records, rejected, source_name))
            title = str(sheet.title or "")
            if any(token in title for token in ("0.03A", "1.1A", "1.9A", "0.03 A", "1.1 A", "1.9 A")):
                saw_visible_current = True
    finally:
        workbook.close()
    if not saw_setting and not items:
        # 不得因隐藏旧表，把整份可见电流表文件写成「该文件未读入」。
        file_records = [row for row in records if row.get("sourceFile") == source_name]
        ul_rejected = [
            row for row in rejected
            if row.get("file") == source_name
            and "Upper / Lower" in str(row.get("setting") or "")
        ]
        missing_only = any(
            row.get("file") == source_name and row.get("reason") == "missing_measurements"
            for row in rejected
        )
        if saw_visible_current and not file_records and ul_rejected:
            sheets = "、".join(sorted({str(row.get("sheet") or "") for row in ul_rejected if row.get("sheet")}))
            where = f"（{sheets}）" if sheets else ""
            items.append(_item(
                display, "",
                f"未识别到 Upper / Lower 规格行{where}，该电流表 0 条入库。",
                "已识别到可见电流表，但规格行没有可用数字（常见于未经 Excel 打开保存、公式无缓存的自生成表）。该文件未作为产品读入。",
                "missing_upper_lower",
                "issue",
            ))
        elif saw_visible_current and not file_records and not missing_only:
            items.append(_item(
                display, "",
                "识别到可见电流表，但 0 条入库。",
                "未把「识别到可见电流表」当成已成功读入。请核对该文件的序列号和规格行。",
                "empty_current_table",
                "issue",
            ))
        elif saw_visible_current and (hidden_names or file_records or missing_only):
            items.append(_item(
                display, "",
                "识别到可见电流表；仅使用可见工作表的数据。",
                "按各只自身上下限读取，缺测另按序列号列出；隐藏工作表不读取、不导入、不判定。",
                "visible_current_tables",
                "note",
            ))
        else:
            items.append(_item(
                display, "",
                "未识别到 SettingNo 原始数据或产线示工机导出表。",
                "该文件未读入。",
                "unrecognized",
                "issue",
            ))
    return items


def build_validity_report(paths, records=None, rejected=None) -> dict:
    """Build the payload shown after「读取并检查数据」.

    paths: iterable of (path, device, source_name) or path-like entries.
    """
    records = records or []
    rejected = rejected or []
    entries = []
    for entry in paths or []:
        if isinstance(entry, tuple):
            path, device, *rest = entry
            source_name = rest[0] if rest else Path(path).name
        else:
            path, device, source_name = entry, "", Path(entry).name
        for item in inspect_path(path, source_name, device, records, rejected):
            # Normalize file field to the display name already set in inspect_*.
            entries.append(item)

    entries.extend(build_missing_findings(records, rejected))
    force_anomalies = list_force_anomalies(records)
    suspicious_sources = suspicious_force_sources(records, force_anomalies)
    issues = [item for item in entries if item.get("level") == "issue"]
    notes = [item for item in entries if item.get("level") != "issue"]
    status = "issues" if issues or force_anomalies else "pass"
    if suspicious_sources:
        verdict = "整份源表可疑，已停止出图"
    elif force_anomalies and status == "issues":
        verdict = (
            f"发现问题；{len(force_anomalies)}个点绝对值超过11904 N，"
            "仍可入图，横纵轴锁定，不拦整表，不改判定"
        )
    elif force_anomalies:
        verdict = (
            f"{len(force_anomalies)}个点绝对值超过11904 N，"
            "仍可入图，横纵轴锁定，不拦整表，不改判定"
        )
    else:
        verdict = "发现问题" if status == "issues" else "通过"
    # Files that only have notes, or no findings at all, count as passing.
    issue_files = []
    for item in issues:
        name = item.get("file") or ""
        if name and name not in issue_files:
            issue_files.append(name)
    note_files = []
    for item in notes:
        name = item.get("file") or ""
        if name and name not in issue_files and name not in note_files:
            note_files.append(name)
    # Also name files that were inspected with neither issue nor note.
    inspected = []
    for entry in paths or []:
        if isinstance(entry, tuple):
            path, _device, *rest = entry
            name = _display_name(path, rest[0] if rest else Path(path).name)
        else:
            name = _display_name(entry, Path(entry).name)
        if name not in inspected:
            inspected.append(name)
    passed_files = [name for name in inspected if name not in issue_files]

    payload = {
        "status": status,
        "verdict": verdict,
        "issues": issues,
        "notes": notes,
        "passedFiles": passed_files,
        "issueFiles": issue_files,
        "inspectedFiles": inspected,
        "forceThreshold": FORCE_EXPORT_THRESHOLD_N,
        "forceAnomalies": force_anomalies,
        "suspiciousSources": suspicious_sources,
        "blocking": bool(suspicious_sources),
    }
    payload = merge_current_label_into_validity(payload, records, rejected)
    payload["issues"] = summarize_similar_validity_items(payload.get("issues") or [])
    return payload

