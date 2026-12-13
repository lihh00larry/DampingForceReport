# -*- coding: utf-8 -*-
"""逐件缺测诊断；不补值，不改选次/复测拼接/配对口径。"""
from collections import defaultdict
from eligibility import (
    CURRENTS,
    SPEEDS,
    criteria_completeness,
    eight_point_gaps,
    numeric,
)

# keep local missing_indices (eligibility may not export it)
def missing_indices(values):
    values = list(values or [])
    return [i for i in range(12) if i >= len(values) or not numeric(values[i])]


def missing_text(indices):
    if len(indices) == 12:
        return "整段复原及压缩全部6速测量值"
    parts = []
    for offset, label in ((0, "复原"), (6, "压缩")):
        speeds = [f"{SPEEDS[i - offset]:g}" for i in indices if offset <= i < offset + 6]
        if speeds:
            parts.append(label + " " + "、".join(speeds) + " m/s测量值")
    return "；".join(parts)


def build_missing_findings(records=None, rejected=None):
    records = list(records or [])
    rejected = [x for x in (rejected or []) if x.get("reason") == "missing_measurements"]
    by_serial = defaultdict(lambda: defaultdict(list))
    for rec in records:
        if rec.get("serial") and rec.get("current") in CURRENTS:
            by_serial[rec["serial"]][rec["current"]].append(rec)
    for rec in rejected:
        serial = rec.get("serial") or rec.get("setting")
        if serial:
            by_serial[serial]  # retain entirely rejected products
    out = []
    for serial, currents in sorted(by_serial.items()):
        rejected_rows = [x for x in rejected if (x.get("serial") or x.get("setting")) == serial]
        admitted_missing = [c for c in CURRENTS if not currents.get(c)]
        points = []
        evidence = []
        accepted_rows = [row for rows in currents.values() for row in rows]
        for current in CURRENTS:
            accepted = currents.get(current, [])
            badrows = [x for x in rejected_rows if x.get("current") == current]
            if not accepted and not badrows:
                points.append(f"缺少{current}电流段记录")
            for rec in [*accepted, *badrows]:
                bad = rec.get("missingIndices") if rec.get("reason") == "missing_measurements" else missing_indices(rec.get("values"))
                if not bad:
                    continue
                points.append(f"缺少{current} {missing_text(bad)}")
                file = rec.get("sourceFile") or rec.get("file") or ""
                sheet = rec.get("sourceSheet") or rec.get("sheet") or ""
                row = rec.get("sourceRow") or rec.get("row") or ""
                evidence.append(f"{file} / {sheet} / 第{row}行")
        # also mention empty limits on accepted rows for the 8 points
        gaps = eight_point_gaps(accepted_rows)
        for gap in gaps:
            if "上下限" in gap and gap not in points:
                points.append(gap)
        if not points and not gaps:
            continue
        eligible = not gaps
        complete = criteria_completeness(accepted_rows)
        if not eligible:
            action = (
                "未达到两电两速8点齐全，该件未纳入报告两电两速、两电全速、全电全速及相关计算。不补值。"
                + ("缺项：" + "；".join(gaps) + "。" if gaps else "")
            )
        else:
            bits = ["已达到两电两速8点齐全，该件纳入报告并按原公差判定，不等于直接合格。"]
            if admitted_missing or any(missing_indices(row.get("values")) for row in accepted_rows):
                incomplete = []
                if not complete["twoFullComplete"]:
                    incomplete.append("两电全速24点数据不完整")
                if not complete["fullComplete"]:
                    incomplete.append("全电全速36点数据不完整")
                if incomplete:
                    bits.append("、".join(incomplete) + "，已标明「数据不完整」，不计合格，仍计入样本。")
            action = "".join(bits) + "不补值。"
        out.append({
            "file": "；".join(dict.fromkeys((x.get("sourceFile") or x.get("file") or "") for x in rejected_rows)) or (
                next(iter(currents.values()))[0].get("sourceFile", "") if currents else ""
            ),
            "sheet": "；".join(dict.fromkeys(x.get("sheet", "") for x in rejected_rows)),
            "serial": serial,
            "kind": "missing_measurements",
            "level": "issue",
            "problem": f"序列号{serial}：" + "；".join(dict.fromkeys(points or gaps)) + "。" + (
                "来源：" + "；".join(dict.fromkeys(evidence)) + "。" if evidence else ""
            ),
            "action": action,
            "missingCurrents": admitted_missing,
            "eligibleTwoSpeed": eligible,
            "eightPointGaps": gaps,
        })
    return out
