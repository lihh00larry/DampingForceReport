# -*- coding: utf-8 -*-
"""思齐电流标签与力值是否相符的数据有效性预警（清单三.12）。只预警，不改判定和配对。"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from drawing_codes import device_family, extract_serial, serial_position
from force_anomalies import FORCE_EXPORT_THRESHOLD_N
from force_limits import abs_band, bandwidth as abs_bandwidth, in_band
from product_catalog import limits_for_serial

CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
OFFICIAL_ROUNDED = {0.03: "0.03A", 1.10: "1.1A", 1.90: "1.9A"}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _round2(value: float) -> float:
    return round(float(value) + 0.0, 2)


def parse_setting_current(text: str) -> tuple[str, str | None, str | None]:
    """解析设定名中的电流。

    返回 (kind, official_or_none, raw_token)：
    - ok: 四舍五入到两位小数后为 0.03 / 1.10 / 1.90
    - bad: 解析到电流，但对不上三档（含 0.3A / 0.30A），禁止映射成 0.03A
    - none: 没有可识别的电流数字
    不使用就近映射。
    """
    source = str(text or "").strip()
    if not source or source.startswith("未识别到"):
        return "none", None, None
    # 只取带 A 的电流或带小数的电流，避免误吃序列号尾段。
    tokens = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[Aa](?=[_\-\s]|$)", source)
    if not tokens:
        tokens = re.findall(r"(?<![\d.])(\d+\.\d+)(?=[_\-\s]|$)", source)
    if not tokens:
        return "none", None, None
    token = tokens[0]
    try:
        value = float(token)
    except ValueError:
        return "bad", None, token
    rounded = _round2(value)
    official = None
    for canonical, label in OFFICIAL_ROUNDED.items():
        if abs(rounded - canonical) < 1e-9:
            official = label
            break
    raw = f"{token}A" if not re.search(r"A$", token, re.I) else token
    if official:
        return "ok", official, raw
    return "bad", None, raw


def is_siqi_record(record: dict) -> bool:
    return device_family(record.get("sourceDevice")) == "siqi"


def is_siqi_rejection(item: dict) -> bool:
    """Only true 思齐设定名 rejections. Empty device or 产线/单站 sources are not 思齐."""
    if str(item.get("sourceFamily") or "").strip().lower() == "line":
        return False
    if device_family(item.get("sourceDevice")) == "line":
        return False
    blob = " ".join(
        str(item.get(key) or "")
        for key in ("file", "sheet", "setting", "sourceDevice", "sourceFile")
    )
    if any(token in blob for token in ("产线示工机", "产线左", "产线右", "单站", "产线")):
        return False
    setting = str(item.get("setting") or "")
    if setting.startswith("未识别到"):
        return False
    # A 图号+DZN barcode is not a SettingNo, even if extract_serial later fails.
    compact = setting.replace(":", "")
    if extract_serial(setting) or re.search(r"DZN01\d{6}A\d{4,}", compact, re.I):
        return False
    if not str(item.get("sourceDevice") or "").strip():
        return False
    return True


def _spec_list_usable(specs) -> bool:
    if not specs or len(specs) < 12:
        return False
    for item in specs[:12]:
        lower, upper = (item or {}).get("lsl"), (item or {}).get("usl")
        if not (_is_number(lower) and _is_number(upper)):
            return False
    return True


def _spec_map(serial: str, current: str, position: str | None, supplied=None) -> list[dict] | None:
    if supplied:
        lookup = {(item.get("direction"), float(item.get("speed"))): item for item in supplied}
        try:
            found = [lookup[("R", speed)] for speed in SPEEDS] + [lookup[("C", speed)] for speed in SPEEDS]
        except KeyError:
            found = None
        return found if _spec_list_usable(found) else None
    found = limits_for_serial(serial, current, position=position)
    return found if _spec_list_usable(found) else None


def _overlap_length(lower_a, upper_a, lower_b, upper_b) -> float:
    """Overlap of two bands in absolute-magnitude space."""
    lo_a, hi_a = abs_band(lower_a, upper_a)
    lo_b, hi_b = abs_band(lower_b, upper_b)
    if None in (lo_a, hi_a, lo_b, hi_b):
        return 0.0
    return max(0.0, min(hi_a, hi_b) - max(lo_a, lo_b))


def compare_segment_to_candidate(values: list, specs_l: list, specs_c: list) -> dict:
    """对候选他档 C 统计可比较点、证据点和仍在本档点数。"""
    n_comp = 0
    n_evidence = 0
    n_in_l = 0
    for index in range(12):
        value = values[index] if index < len(values) else None
        if not _is_number(value):
            continue
        if abs(value) > FORCE_EXPORT_THRESHOLD_N:
            continue
        spec_l = specs_l[index] if index < len(specs_l) else None
        spec_c = specs_c[index] if index < len(specs_c) else None
        if not spec_l or not spec_c:
            continue
        lower_l, upper_l = spec_l.get("lsl"), spec_l.get("usl")
        lower_c, upper_c = spec_c.get("lsl"), spec_c.get("usl")
        if not all(_is_number(v) for v in (lower_l, upper_l, lower_c, upper_c)):
            continue
        bw_l = abs_bandwidth(lower_l, upper_l)
        bw_c = abs_bandwidth(lower_c, upper_c)
        if not bw_l or bw_l <= 0 or not bw_c or bw_c <= 0:
            continue
        overlap = _overlap_length(lower_l, upper_l, lower_c, upper_c)
        narrower = min(bw_l, bw_c)
        if overlap > 0.50 * narrower:
            continue
        n_comp += 1
        if in_band(value, lower_l, upper_l):
            n_in_l += 1
        lo_l, hi_l = abs_band(lower_l, upper_l)
        force = abs(float(value))
        far = force < (lo_l - 0.10 * bw_l) or force > (hi_l + 0.10 * bw_l)
        inside_c = in_band(value, lower_c, upper_c)
        if far and inside_c:
            n_evidence += 1
    return {"n_comp": n_comp, "n_ev": n_evidence, "n_in_l": n_in_l}


def evaluate_segment(record: dict) -> dict:
    serial = record.get("serial") or ""
    current = record.get("current") or ""
    position = record.get("position") or serial_position(serial)
    values = list(record.get("values") or [])
    values.extend([None] * (12 - len(values)))
    specs_l = _spec_map(serial, current, position, record.get("specs"))
    result = {
        "serial": serial,
        "current": current,
        "retestIndex": record.get("retestIndex") or 0,
        "n_comp": {},
        "candidates": {},
        "low_comp_notes": [],
        "overlap_hits": 0,
    }
    if not specs_l:
        result["low_comp_notes"].append("本档公差带缺失，未核对贴错")
        return result
    others = [item for item in CURRENTS if item != current]
    for candidate in others:
        specs_c = _spec_map(serial, candidate, position)
        if not specs_c:
            result["low_comp_notes"].append(f"与 {candidate} 无法取得公差带，未核对")
            continue
        stats = compare_segment_to_candidate(values, specs_l, specs_c)
        result["n_comp"][candidate] = stats["n_comp"]
        result["candidates"][candidate] = stats
        if stats["n_comp"] < 8:
            result["low_comp_notes"].append(
                f"有效点不足或与 {candidate} 公差带重叠过多，未核对"
            )
            result["overlap_hits"] += 1
    # unique C
    qualified = []
    for candidate, stats in result["candidates"].items():
        n_comp = stats["n_comp"]
        n_ev = stats["n_ev"]
        n_in_l = stats["n_in_l"]
        if n_comp < 8:
            continue
        if n_ev >= 6 and n_ev / n_comp >= 0.60 and n_in_l / n_comp <= 0.25:
            qualified.append((candidate, stats))
    if not qualified:
        result["warn"] = None
        return result
    qualified.sort(key=lambda item: item[1]["n_ev"], reverse=True)
    best_c, best = qualified[0]
    second_ev = qualified[1][1]["n_ev"] if len(qualified) > 1 else 0
    if len(qualified) > 1 and best["n_ev"] <= second_ev:
        result["warn"] = None
        return result
    result["warn"] = {
        "current": current,
        "like": best_c,
        "n_comp": best["n_comp"],
        "k": best["n_ev"],
        "m": best["n_in_l"],
    }
    return result


def _retest_label(index) -> str:
    try:
        number = int(index or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        return "第 1 次"
    return f"第 {number + 1} 次" if number < 20 else f"第 {number} 次"


def build_current_label_findings(records=None, rejected=None) -> dict:
    records = list(records or [])
    rejected = list(rejected or [])
    unrecognized = []
    for item in rejected:
        if item.get("reason") == "missing_measurements":
            continue
        if not is_siqi_rejection(item):
            continue
        setting = str(item.get("setting") or "")
        kind, official, raw = parse_setting_current(setting)
        serial = extract_serial(setting) or ""
        if kind == "ok":
            # 被拒收但电流其实对得上，多半是序列号缺失，不按 A 条电流标签写。
            continue
        if kind == "none" and not re.search(r"\d", setting):
            continue
        if kind in {"bad", "none"}:
            unrecognized.append({
                "serial": serial or "（未解析到序列号）",
                "setting": setting,
                "raw": raw or setting,
                "file": item.get("file") or "",
                "sheet": item.get("sheet") or "",
                "row": item.get("row"),
            })

    siqi_records = [item for item in records if is_siqi_record(item)]
    segment_results = []
    overlap_tracker = []
    for record in siqi_records:
        current = record.get("current") or ""
        if current not in CURRENTS:
            # 不应出现：官方读入已归一。若出现，当作设定名问题之外的记录，不在此改判定。
            continue
        evaluated = evaluate_segment(record)
        evaluated["record"] = record
        segment_results.append(evaluated)
        total_others = max(1, len(evaluated.get("n_comp") or {}))
        low = sum(1 for value in (evaluated.get("n_comp") or {}).values() if value < 8)
        if evaluated.get("n_comp"):
            overlap_tracker.append((record.get("serial"), current, evaluated["n_comp"], low, total_others))

    # 互为对调：同一只、同一次（或同一测量组）两段互为证据
    by_unit = defaultdict(list)
    for item in segment_results:
        if not item.get("warn"):
            continue
        record = item["record"]
        unit_key = (record.get("serial"), record.get("retestIndex") or 0, record.get("measuredSort") or record.get("sourceFile") or "")
        by_unit[unit_key].append(item)

    used = set()
    warnings = []
    for unit_key, items in by_unit.items():
        pairs = {}
        for item in items:
            warn = item["warn"]
            pairs[warn["current"]] = warn
        merged = None
        currents = list(pairs)
        if len(currents) >= 2:
            for left in currents:
                right = pairs[left]["like"]
                other = pairs.get(right)
                if other and other["like"] == left:
                    a, b = sorted([left, right], key=lambda name: CURRENTS.index(name) if name in CURRENTS else name)
                    merged = (a, b, pairs[a], pairs[b])
                    break
        serial = items[0]["record"].get("serial") or ""
        retest = _retest_label(items[0]["record"].get("retestIndex"))
        if merged:
            a, b, wa, wb = merged
            text = (
                f"数据有效性预警（不改判定）：序列号 {serial}，思齐{retest}，"
                f"疑似 {a} 与 {b} 两段标签对调（{a} 段有 {wa['k']} 个证据点更像 {b}，"
                f"{b} 段有 {wb['k']} 个证据点更像 {a}）。请核对试验设定。本条未改正式合格判定。"
            )
            warnings.append({
                "kind": "current_swap",
                "segments": [(x["record"].get("key"), x["warn"]["current"]) for x in items
                             if x["warn"]["current"] in (a, b)],
                "level": "note",
                "file": items[0]["record"].get("sourceFile") or "",
                "sheet": items[0]["record"].get("sourceSheet") or "",
                "problem": text,
                "action": "仅预警，不改正式判定和配对，不自动改标签、不重判。",
                "serial": serial,
            })
            used.add(id(items[0]))
            used.add(id(items[1]) if len(items) > 1 else id(items[0]))
            for item in items:
                used.add(id(item))
        else:
            for item in items:
                if id(item) in used:
                    continue
                warn = item["warn"]
                text = (
                    f"数据有效性预警（不改判定）：序列号 {serial}，思齐{retest}，"
                    f"标签 {warn['current']} 的 12 点中，可比较点 {warn['n_comp']} 个，"
                    f"其中 {warn['k']} 个明显偏离 {warn['current']} 公差带并落入 {warn['like']} 公差带，"
                    f"仍在 {warn['current']} 带内 {warn['m']} 个，疑似该段电流标签与实际力值不符，更像 {warn['like']}。"
                    f"请核对试验设定、条码和电流通道。本条未改正式合格判定。"
                )
                warnings.append({
                    "kind": "current_mismatch",
                    "segments": [(item["record"].get("key"), warn["current"])],
                    "level": "note",
                    "file": item["record"].get("sourceFile") or "",
                    "sheet": item["record"].get("sourceSheet") or "",
                    "problem": text,
                    "action": "仅预警，不改正式判定和配对，不自动改标签、不重判。",
                    "serial": serial,
                })
                used.add(id(item))

    # Type A copy
    unrecognized_issues = []
    if unrecognized:
        if len(unrecognized) == 1:
            item = unrecognized[0]
            problem = (
                f"数据有效性：序列号 {item['serial']}，设定名「{item['setting']}」无法识别为 "
                f"0.03A/1.1A/1.9A，该段未进入本批判定。请核对设定名。程序不得自行改写后重判。"
            )
        else:
            listed = "；".join(
                f"{item['serial']}（设定名「{item['setting']}」）" for item in unrecognized[:20]
            )
            more = f" 等共 {len(unrecognized)} 条" if len(unrecognized) > 20 else f"，共 {len(unrecognized)} 条"
            problem = (
                f"数据有效性：有 {len(unrecognized)} 条思齐设定名无法识别为 0.03A/1.1A/1.9A，"
                f"这些段未进入本批判定。请核对设定名。程序不得自行改写后重判。明细：{listed}{more}。"
            )
        unrecognized_issues.append({
            "kind": "current_unrecognized",
            "level": "issue",
            "file": unrecognized[0].get("file") or "",
            "sheet": unrecognized[0].get("sheet") or "",
            "problem": problem,
            "action": "该段拒收、不进入本批判定；禁止把 0.3A 映射成 0.03A 或其他档。",
        })

    # overlap diagnostic: 多数段 n_comp 经常不足 8
    overlap_summary = {
        "siqiSegments": len(segment_results),
        "comparedSegments": len(overlap_tracker),
        "lowCompSegments": sum(1 for _serial, _cur, _comp, low, total in overlap_tracker if low > 0),
        "oftenLow": False,
        "detail": [],
    }
    if overlap_tracker:
        often = sum(1 for _serial, _cur, _comp, low, total in overlap_tracker if low == total or low >= 1)
        # 多数段对至少一个候选 n_comp<8；若对两个候选都经常不足，更像带宽重叠
        both_low = sum(1 for _serial, _cur, comps, low, total in overlap_tracker if total and low == total)
        ratio = both_low / len(overlap_tracker)
        overlap_summary["bothLowRatio"] = ratio
        overlap_summary["oftenLow"] = ratio >= 0.50
        # compact by current pair
        overlap_summary["detail"] = [
            {"serial": serial, "current": current, "n_comp": comps}
            for serial, current, comps, low, total in overlap_tracker[:12]
        ]

    # low-comp notes are not written as "已排除贴错"; optional inventory only if useful
    low_notes = []
    for item in segment_results:
        if item.get("warn"):
            continue
        if item.get("low_comp_notes") and all(
            (item.get("n_comp") or {}).get(current, 0) < 8 for current in (item.get("n_comp") or {})
        ) and item.get("n_comp"):
            record = item["record"]
            low_notes.append({
                "kind": "current_overlap_note",
                "level": "note",
                "file": record.get("sourceFile") or "",
                "sheet": record.get("sourceSheet") or "",
                "problem": (
                    f"数据有效性：序列号 {record.get('serial') or ''}，思齐{_retest_label(record.get('retestIndex'))}，"
                    f"标签 {record.get('current')} 段"
                    f"{'；'.join(item['low_comp_notes'])}。"
                    "不要写成已排除贴错。"
                ),
                "action": "仅记录，不改判定。",
            })

    return {
        "unrecognized": unrecognized,
        "unrecognizedIssues": unrecognized_issues,
        "warnings": warnings,
        "overlap": overlap_summary,
        "lowCompNotes": low_notes,
    }


def merge_current_label_into_validity(payload: dict, records=None, rejected=None) -> dict:
    payload = dict(payload or {})
    findings = build_current_label_findings(records, rejected)
    issues = list(payload.get("issues") or [])
    notes = list(payload.get("notes") or [])
    issues.extend(findings["unrecognizedIssues"])
    notes.extend(findings["warnings"])
    # 低比较点数清单只在需要时保留，文案已避免写成已排除贴错；默认不刷屏。
    payload["issues"] = issues
    payload["notes"] = notes
    payload["currentLabel"] = {
        "unrecognizedCount": len(findings["unrecognized"]),
        "warningCount": len(findings["warnings"]),
        "overlap": findings["overlap"],
    }
    if issues and payload.get("status") != "issues":
        payload["status"] = "issues"
        if payload.get("verdict") in {None, "", "通过"}:
            payload["verdict"] = "发现问题"
    return payload
