# -*- coding: utf-8 -*-
"""Force-value export guardrails, separate from product pass/fail rules."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
import re


# Export/chart sanity threshold: max(10000 N, 1.5 * catalog max Upper 7936 N).
# This is not a product acceptance limit and must never change pass/fail formulas.
FORCE_EXPORT_THRESHOLD_N = 11904

SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)


def signed_values(values) -> list:
    """Return twelve points with compression normalized to negative values."""
    out = list(values or ())[:12]
    out.extend([None] * (12 - len(out)))
    for index in range(6, 12):
        value = out[index]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[index] = -abs(value)
    return out


def anomalous_indexes(values) -> list[int]:
    return [
        index for index, value in enumerate(signed_values(values))
        if isinstance(value, (int, float))
        and not isinstance(value, bool)
        and abs(value) > FORCE_EXPORT_THRESHOLD_N
    ]


def chart_values(values) -> list | None:
    """Sanitize one curve for charting without changing worksheet data.

    One bad point is removed from the curve.  Two or more bad points remove the
    whole sample from that current's chart.
    """
    out = signed_values(values)
    bad = anomalous_indexes(out)
    if len(bad) >= 2:
        return None
    for index in bad:
        out[index] = None
    return out


def list_force_anomalies(records) -> list[dict]:
    items = []
    for record in records or ():
        values = signed_values(record.get("values"))
        for index in anomalous_indexes(values):
            direction = "复原" if index < 6 else "压缩"
            speed_index = index if index < 6 else index - 6
            serial = str(record.get("serial") or "")
            match = re.match(r"((?:SQE|SQA|EQ|AQ)[A-Z0-9]*?E)(?:-|\d*DZN)", serial.upper())
            items.append({
                "drawing": str(record.get("drawing") or (match.group(1) if match else serial.split("-")[0])),
                "serial": serial,
                "device": str(record.get("sourceDevice") or ""),
                "sourceFile": str(record.get("sourceFile") or ""),
                "sourceSheet": str(record.get("sourceSheet") or ""),
                "sourceRow": record.get("sourceRow"),
                "current": str(record.get("current") or ""),
                "speed": SPEEDS[speed_index],
                "direction": direction,
                "value": values[index],
                "pointIndex": index,
            })
    return items


def suspicious_force_sources(records, anomalies=None) -> list[dict]:
    """Identify source-wide patterns; isolated dirty points are never blocking."""
    records = list(records or ())
    anomalies = list_force_anomalies(records) if anomalies is None else list(anomalies)
    by_source_records = defaultdict(list)
    for record in records:
        by_source_records[str(record.get("sourceFile") or "未注明来源")].append(record)
    by_source_anomalies = defaultdict(list)
    for item in anomalies:
        by_source_anomalies[item.get("sourceFile") or "未注明来源"].append(item)

    suspicious = []
    for source, source_anomalies in by_source_anomalies.items():
        source_records = by_source_records.get(source) or []
        numeric_points = sum(
            1 for record in source_records for value in signed_values(record.get("values"))
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        )
        point_counts = Counter(item["pointIndex"] for item in source_anomalies)
        max_same_column = max(point_counts.values(), default=0)
        whole_column_pattern = (
            len(source_records) >= 8
            and max_same_column >= max(8, math.ceil(len(source_records) * 0.60))
        )
        dense_pattern = (
            len(source_anomalies) >= 24
            and numeric_points > 0
            and len(source_anomalies) / numeric_points >= 0.15
        )
        if whole_column_pattern or dense_pattern:
            suspicious.append({
                "sourceFile": source,
                "recordCount": len(source_records),
                "numericPointCount": numeric_points,
                "anomalyCount": len(source_anomalies),
                "maxSameColumnCount": max_same_column,
                "reason": "异常点呈整列或高密度分布，疑似源表列错位",
            })
    return suspicious
