# -*- coding: utf-8 -*-
"""两电两速 8 点纳入资格。不补值，不拼接选次。"""
from collections import defaultdict
import math

from force_limits import in_band

CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
TWO_SPEED_CURRENTS = ("0.03A", "1.9A")
TWO_SPEED_INDICES = (1, 4, 7, 10)


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def limit_ok(spec):
    if not spec:
        return False
    return numeric(spec.get("lsl")) and numeric(spec.get("usl"))


def point_in_limits(value, spec):
    """测值是否在上下限内：先取绝对值再比较（三.37）。缺测或缺标准为 False。"""
    if not numeric(value) or not limit_ok(spec):
        return False
    return in_band(value, spec.get("lsl"), spec.get("usl"))


def point_label(index):
    direction = "复原" if index < 6 else "压缩"
    return f"{direction} {SPEEDS[index % 6]:g} m/s"


def specs_of(record, ordered_specs=None):
    specs = record.get("specs") if record else None
    if specs:
        return list(specs)
    if ordered_specs and record:
        return list(ordered_specs(record["position"], record["current"], record.get("specs"), serial=record.get("serial")))
    return [{}] * 12


def eight_point_gaps(records, ordered_specs=None):
    """返回未满足纳入资格的具体缺项；空列表表示 8 点测值与上下限均有效。"""
    by_current = {}
    for item in records or []:
        current = item.get("current")
        if current in TWO_SPEED_CURRENTS and current not in by_current:
            by_current[current] = item
    gaps = []
    for current in TWO_SPEED_CURRENTS:
        record = by_current.get(current)
        if record is None:
            gaps.append(f"缺少{current}整段（无法核验该电流两电两速4点的测值与上下限）")
            continue
        values = list(record.get("values") or [])
        has_specs = bool(record.get("specs")) or ordered_specs is not None
        specs = specs_of(record, ordered_specs) if has_specs else [{}] * 12
        for index in TWO_SPEED_INDICES:
            value = values[index] if index < len(values) else None
            spec = specs[index] if index < len(specs) else {}
            missing_value = not numeric(value)
            missing_limit = has_specs and not limit_ok(spec)
            label = f"{current} {point_label(index)}"
            if missing_value and missing_limit:
                gaps.append(f"缺少{label}测量值及对应有效上下限")
            elif missing_value:
                gaps.append(f"缺少{label}测量值")
            elif missing_limit:
                gaps.append(f"缺少{label}对应有效上下限")
    return gaps


def points_complete(record, indices=range(12), ordered_specs=None):
    if record is None:
        return False
    values = list(record.get("values") or [])
    has_specs = bool(record.get("specs")) or ordered_specs is not None
    specs = specs_of(record, ordered_specs) if has_specs else [{}] * 12
    for index in indices:
        value = values[index] if index < len(values) else None
        spec = specs[index] if index < len(specs) else {}
        if not numeric(value) or (has_specs and not limit_ok(spec)):
            return False
    return True


def _spec_list_complete(record, ordered_specs=None):
    if record is None:
        return False
    has_specs = bool(record.get("specs")) or ordered_specs is not None
    specs = specs_of(record, ordered_specs) if has_specs else [{}] * 12
    return len(specs) >= 12 and all(limit_ok(specs[index] if index < len(specs) else {}) for index in range(12))


def criteria_completeness(records, ordered_specs=None):
    by_current = {item.get("current"): item for item in records or [] if item.get("current") in CURRENTS}
    two_full = all(points_complete(by_current.get(current), range(12), ordered_specs) for current in TWO_SPEED_CURRENTS)
    full = two_full and points_complete(by_current.get("1.1A"), range(12), ordered_specs)
    two_spec = all(_spec_list_complete(by_current.get(current), ordered_specs) for current in TWO_SPEED_CURRENTS)
    full_spec = two_spec and _spec_list_complete(by_current.get("1.1A"), ordered_specs)
    return {
        "twoFullComplete": two_full,
        "fullComplete": full,
        "twoSpecComplete": two_spec,
        "fullSpecComplete": full_spec,
    }


def group_records_by_serial(records):
    by = defaultdict(list)
    for item in records or []:
        serial = item.get("serial")
        if serial:
            by[serial].append(item)
    return by
