# -*- coding: utf-8 -*-
"""测点不良贡献、连续段批量风险与过程/测量错误清单（清单三.11、三.19）。不改正式判定和配对。"""
from __future__ import annotations

import html
import math
import re
from collections import defaultdict
from datetime import datetime
from typing import Any

from force_anomalies import FORCE_EXPORT_THRESHOLD_N
from force_limits import bandwidth as abs_bandwidth, force_bounds, out_side

CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
DIRS = ("R", "C")
TWO_SPEED_KEYS = {
    (current, direction, speed)
    for current in ("0.03A", "1.9A")
    for direction in DIRS
    for speed in (0.131, 0.524)
}

# 新卡片套叠圆角（强制同心）：外框 16px，内边距 16px，内层 16-16=0。
CARD_RADIUS_PX = 16
CARD_PAD_PX = 16
CARD_INNER_RADIUS_PX = max(0, CARD_RADIUS_PX - CARD_PAD_PX)
# 同类独立控件（按钮/筛选芯片）沿用报告既有 pill，不与外框做同心。
CONTROL_RADIUS = "999px"

COLOR_UPPER = "#B34A32"
COLOR_LOWER = "#2A5A78"
COLOR_INK = "#31546d"
COLOR_MUTED = "#657786"
COLOR_LINE = "#d5e1e9"
COLOR_GRID = "#e6ebee"
COLOR_PARETO = "#174f77"


class ContributionStop(Exception):
    """某点带宽或上下限缺失/冲突时停止，不估带宽。"""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.details = details or {}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def batch_key_from_id(damper_id: str) -> str:
    match = re.search(r"DZN01(\d{6})", damper_id or "")
    if not match:
        return "未知"
    try:
        return datetime.strptime("20" + match.group(1), "%Y%m%d").strftime("%m-%d")
    except ValueError:
        return "未知"


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def p80_raw(values: list[float]) -> float | None:
    """升序排列 k 个超差量，取第 ceil(0.80×k) 个值（1-based）。"""
    if not values:
        return None
    ordered = sorted(values)
    index = math.ceil(0.80 * len(ordered)) - 1
    return float(ordered[index])


def fmt_n(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    if digits == 0 or abs(value - round(value)) < 1e-9:
        return f"{value:.0f}"
    text = f"{value:.{digits}f}"
    return text.rstrip("0").rstrip(".")


def fmt_pct(fraction: float | None, digits: int = 2) -> str:
    if fraction is None:
        return "-"
    return f"{100 * fraction:.{digits}f}%"


def point_key(current: str, direction: str, speed: float) -> tuple:
    return (current, direction, float(speed))


def point_label(current: str, direction: str, speed: float) -> str:
    side = "复原" if direction == "R" else "压缩"
    speed_text = f"{speed:g}" if float(speed) != int(speed) else f"{int(speed)}"
    if abs(float(speed) - 0.052) < 1e-9:
        speed_text = "0.052"
    elif abs(float(speed) - 0.131) < 1e-9:
        speed_text = "0.131"
    elif abs(float(speed) - 0.262) < 1e-9:
        speed_text = "0.262"
    elif abs(float(speed) - 0.393) < 1e-9:
        speed_text = "0.393"
    elif abs(float(speed) - 0.524) < 1e-9:
        speed_text = "0.524"
    elif abs(float(speed) - 1.048) < 1e-9:
        speed_text = "1.048"
    return f"{current} · {side} · {speed_text} m/s"


def is_threshold_excluded(value) -> bool:
    return _is_number(value) and abs(value) > FORCE_EXPORT_THRESHOLD_N


def collect_point_stats(products: list[dict]) -> tuple[list[dict], list[str]]:
    """按 36 点汇总有效样本与超差，不含门槛剔除点和无测值。"""
    buckets: dict[tuple, dict] = {}
    for current in CURRENTS:
        for direction in DIRS:
            for speed in SPEEDS:
                buckets[point_key(current, direction, speed)] = {
                    "current": current,
                    "direction": direction,
                    "speed": float(speed),
                    "effective": 0,
                    "fail": 0,
                    "n_upper": 0,
                    "n_lower": 0,
                    "overs": [],  # (magnitude, side, damperId, bandwidth)
                    "bands": set(),
                    "missing_band": 0,
                    "excluded": 0,
                    "unmeasured": 0,
                }

    for product in products or []:
        currents = product.get("currents") or {}
        damper_id = product.get("damperId") or ""
        for current in CURRENTS:
            block = currents.get(current) or {}
            results = block.get("results") or []
            for item in results:
                direction = item.get("direction")
                speed = item.get("speed")
                if direction not in DIRS or not _is_number(speed):
                    continue
                bucket = buckets.get(point_key(current, direction, float(speed)))
                if bucket is None:
                    continue
                value = item.get("value")
                lower = item.get("lsl")
                upper = item.get("usl")
                if value is None:
                    bucket["unmeasured"] += 1
                    continue
                if is_threshold_excluded(value):
                    bucket["excluded"] += 1
                    continue
                if not _is_number(lower) or not _is_number(upper):
                    bucket["missing_band"] += 1
                    continue
                bucket["effective"] += 1
                bucket["bands"].add((float(lower), float(upper)))
                bandwidth = abs_bandwidth(lower, upper)
                side = out_side(value, lower, upper)
                if side == "high":
                    overshoot = abs(float(value)) - max(abs(float(lower)), abs(float(upper)))
                    bucket["fail"] += 1
                    bucket["n_upper"] += 1
                    bucket["overs"].append((float(overshoot), "upper", damper_id, bandwidth))
                elif side == "low":
                    overshoot = min(abs(float(lower)), abs(float(upper))) - abs(float(value))
                    bucket["fail"] += 1
                    bucket["n_lower"] += 1
                    bucket["overs"].append((float(overshoot), "lower", damper_id, bandwidth))

    return [buckets[point_key(c, d, s)] for c in CURRENTS for d in DIRS for s in SPEEDS], []


def resolve_band(bucket: dict) -> tuple[float, float, float]:
    bands = bucket.get("bands") or set()
    if not bands:
        raise ContributionStop(
            f"{point_label(bucket['current'], bucket['direction'], bucket['speed'])} 缺少上下限或带宽，已停止出图，未估带宽。",
            {"point": dict(bucket, bands=list(bands), overs=[])},
        )
    if len(bands) > 1:
        raise ContributionStop(
            f"{point_label(bucket['current'], bucket['direction'], bucket['speed'])} 本批出现不止一套上下限，已停止出该点严重程度图，未混用或估带宽。",
            {"point": point_label(bucket["current"], bucket["direction"], bucket["speed"]), "bands": list(bands)},
        )
    raw_a, raw_b = next(iter(bands))
    upper, lower = force_bounds(raw_a, raw_b)
    bandwidth = abs_bandwidth(raw_a, raw_b)
    if bandwidth is None or bandwidth <= 0:
        raise ContributionStop(
            f"{point_label(bucket['current'], bucket['direction'], bucket['speed'])} 带宽无效（|Upper|−|Lower|≤0），已停止出图，未估带宽。",
            {"lower": lower, "upper": upper},
        )
    return float(lower), float(upper), float(bandwidth)


def rank_points(buckets: list[dict]) -> list[dict]:
    ranked = [item for item in buckets if item["fail"] > 0]
    ranked.sort(
        key=lambda item: (
            -item["fail"],
            -(item["fail"] / item["effective"] if item["effective"] else 0),
            item["current"],
            item["direction"],
            item["speed"],
        )
    )
    return ranked


def top_points(ranked: list[dict]) -> list[dict]:
    """前两名；只数并列的都展开。"""
    if not ranked:
        return []
    selected = []
    unique_ranks = 0
    last_fail = None
    for item in ranked:
        if last_fail is None or item["fail"] != last_fail:
            if unique_ranks >= 2:
                break
            unique_ranks += 1
            last_fail = item["fail"]
        selected.append(item)
    return selected


def analyze_severity(bucket: dict) -> dict:
    bands = bucket.get("bands") or set()
    if not bands:
        raise ContributionStop(
            f"{point_label(bucket['current'], bucket['direction'], bucket['speed'])} 缺少上下限或带宽，已停止出图，未估带宽。",
            {"point": dict(bucket, bands=list(bands), overs=[])},
        )
    multi_band = len(bands) > 1
    if multi_band:
        lower, upper, bandwidth = None, None, 0.0
    else:
        lower, upper, bandwidth = resolve_band(bucket)
    overs = [(item[0], item[1]) for item in bucket["overs"] if item[0] > 0]
    k = len(overs)
    magnitudes = [mag for mag, _side in overs]
    M = max(magnitudes) if magnitudes else 0.0
    mid = _median(magnitudes)
    p80 = p80_raw(magnitudes) if k >= 10 else None
    n_upper = sum(1 for _mag, side in overs if side == "upper")
    n_lower = k - n_upper
    if k and max(n_upper, n_lower) / k >= 0.80:
        direction_text = "以超上限为主" if n_upper >= n_lower else "以超下限为主"
    else:
        direction_text = "两侧都有、无单一方向" if k else ""
    both_sides = bool(k and n_upper / k > 0.20 and n_lower / k > 0.20)
    p80_upper = p80_raw([mag for mag, side in overs if side == "upper"]) if both_sides and k >= 10 else None
    p80_lower = p80_raw([mag for mag, side in overs if side == "lower"]) if both_sides and k >= 10 else None

    width = 30.0
    bins = []
    for i in range(9):
        lo, hi = i * width, (i + 1) * width
        items = [(mag, side) for mag, side in overs if lo <= mag < hi]
        bins.append({
            "lo": lo,
            "hi": hi,
            "label": f"[{int(lo)}, {int(hi)})",
            "overflow": False,
            "n_u": sum(1 for _mag, side in items if side == "upper"),
            "n_l": sum(1 for _mag, side in items if side == "lower"),
        })
    overflow_items = [(mag, side) for mag, side in overs if mag >= 270]
    bins.append({
        "lo": 270.0,
        "hi": None,
        "label": "≥270 牛",
        "overflow": True,
        "n_u": sum(1 for _mag, side in overflow_items if side == "upper"),
        "n_l": sum(1 for _mag, side in overflow_items if side == "lower"),
    })

    near = False
    extreme = False
    n_at_m = sum(1 for mag, _side in overs if abs(mag - M) < 1e-9)
    if bandwidth and bandwidth > 0:
        if k:
            if (p80 is not None and p80 < 0.10 * bandwidth) or (mid is not None and mid < 0.10 * bandwidth):
                near = True
            if k < 10 and mid is not None and mid < 0.10 * bandwidth:
                near = True
        if k >= 5 and mid is not None and M:
            p_ref = p80 if p80 is not None else mid
            if near and (M >= 5 * (p_ref or mid) or (M >= 0.50 * bandwidth and (p80 is None or p80 < 0.10 * bandwidth))):
                extreme = True
            elif p80 is not None and (M >= 5 * p80 or (M >= 0.50 * bandwidth and p80 < 0.10 * bandwidth)):
                if near or p80 < 0.10 * bandwidth:
                    extreme = True

    gate = "full"
    if k == 0:
        gate = "none"
    elif k < 5:
        gate = "notes_only"
    elif k < 10:
        gate = "decile_no_p80"

    return {
        "lower": lower,
        "upper": upper,
        "bandwidth": bandwidth,
        "k": k,
        "M": M,
        "mid": mid,
        "p80": p80,
        "n_upper": n_upper,
        "n_lower": n_lower,
        "direction_text": direction_text,
        "both_sides": both_sides,
        "p80_upper": p80_upper,
        "p80_lower": p80_lower,
        "width": width,
        "bins": bins,
        "near": near,
        "extreme": extreme,
        "n_at_m": n_at_m,
        "gate": gate,
        "multi_band": multi_band,
        "band_count": len(bands),
        "is_two_speed": point_key(bucket["current"], bucket["direction"], bucket["speed"]) in TWO_SPEED_KEYS,
    }


def render_pareto_svg(severity: dict, width: int = 640, height: int = 280) -> str:
    if severity["gate"] in {"none", "notes_only"} or not severity["bins"]:
        return ""
    left, top, right, bottom = 48, 28, 44, 52
    x0, x1 = left, width - right
    y0, y1 = top, height - bottom
    bins = severity["bins"]
    k = severity["k"]
    bar_w_unit = (x1 - x0) / 10
    max_count = max((item["n_u"] + item["n_l"] for item in bins), default=1)
    y_max = max(5, int(math.ceil(max_count * 1.15)))
    step = 1
    if y_max > 8:
        step = 2
    if y_max > 16:
        step = 5
    if y_max > 40:
        step = 10

    def x_of(overshoot: float) -> float:
        if overshoot is None or overshoot >= 270:
            return x0 + 9.5 * bar_w_unit
        return x0 + (max(0.0, overshoot) / 270.0) * 9 * bar_w_unit

    def y_count(count: float) -> float:
        return y1 - (count / y_max) * (y1 - y0)

    def y_frac(frac: float) -> float:
        return y1 - frac * (y1 - y0)

    parts = [
        f'<svg class="contrib-svg" viewBox="0 0 {width} {height}" role="img" aria-label="超差30牛分档与帕累托">'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="transparent"/>'
    ]
    show_p80 = severity["gate"] == "full" and severity["p80"] is not None
    if show_p80:
        parts.append(
            f'<line x1="{x0}" y1="{y_frac(0.80):.1f}" x2="{x1:.1f}" y2="{y_frac(0.80):.1f}" '
            f'stroke="#C4B8A8" stroke-width="1" stroke-dasharray="5 4"/>'
        )
        parts.append(
            f'<text x="{x1 + 4:.1f}" y="{y_frac(0.80) + 3:.1f}" class="contrib-svg-muted">80%</text>'
        )
    for count in range(0, y_max + 1, step):
        y = y_count(count)
        parts.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1:.1f}" y2="{y:.1f}" stroke="{COLOR_GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{x0 - 6}" y="{y + 3:.1f}" text-anchor="end" class="contrib-svg-muted">{count}</text>')
    parts.append(
        f'<rect x="{x0}" y="{y0}" width="{x1 - x0:.1f}" height="{y1 - y0}" fill="none" stroke="{COLOR_LINE}" stroke-width="1"/>'
    )
    for index, item in enumerate(bins):
        left_px = x0 + index * bar_w_unit + 1
        bar_w = max(0.0, bar_w_unit - 2)
        y_cursor = y1
        total_n = item["n_u"] + item["n_l"]
        for _side, count, color in (("lower", item["n_l"], COLOR_LOWER), ("upper", item["n_u"], COLOR_UPPER)):
            if count <= 0:
                continue
            h = (count / y_max) * (y1 - y0)
            y_cursor -= h
            parts.append(
                f'<rect x="{left_px:.1f}" y="{y_cursor:.1f}" width="{bar_w:.1f}" height="{h:.1f}" '
                f'fill="{color}" fill-opacity="0.88"/>'
            )
        if total_n:
            label_y = min(y_cursor - 3, y1 - 11)
            label_y = max(y0 + 10, label_y)
            parts.append(
                f'<text x="{left_px + bar_w / 2:.1f}" y="{label_y:.1f}" text-anchor="middle" '
                f'class="contrib-svg-ink">{total_n}</text>'
            )
    raw = severity.get("raw_mags") or []
    magnitudes = sorted(raw) if raw else sorted(
        [item["hi"] or 270 for item in bins for _ in range(item["n_u"] + item["n_l"])]
    )
    path = [f"M {x0:.1f} {y_frac(0):.1f}"]
    for index, mag in enumerate(magnitudes, start=1):
        path.append(f"L {x_of(mag):.1f} {y_frac(index / k):.1f}")
    if magnitudes:
        parts.append(f'<path d="{" ".join(path)}" fill="none" stroke="{COLOR_PARETO}" stroke-width="1.6"/>')
    if show_p80:
        px = x_of(severity["p80"])
        py = y_frac(0.80)
        parts.append(
            f'<line x1="{px:.1f}" y1="{y1}" x2="{px:.1f}" y2="{py:.1f}" stroke="{COLOR_PARETO}" '
            f'stroke-width="1" stroke-dasharray="3 3"/>'
        )
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.4" fill="{COLOR_PARETO}"/>')
        label = f"P80 {fmt_n(severity['p80'])} N"
        lw = 8 * len(label) + 10
        lx = min(max(px + 8, x0 + 4), x1 - lw)
        ly = max(y0 + 16, py - 16)
        parts.append(f'<rect x="{lx:.1f}" y="{ly - 12:.1f}" width="{lw:.1f}" height="16" fill="#fff" fill-opacity="0.92"/>')
        parts.append(f'<text x="{lx + 5:.1f}" y="{ly:.1f}" class="contrib-svg-ink">{esc(label)}</text>')
    for i in range(10):
        x = x0 + i * bar_w_unit
        parts.append(f'<line x1="{x:.1f}" y1="{y1}" x2="{x:.1f}" y2="{y1 + 5}" stroke="#b8c4cc" stroke-width="1"/>')
        if i < 9:
            parts.append(
                f'<text x="{x:.1f}" y="{y1 + 16}" text-anchor="middle" class="contrib-svg-muted">{int(i * 30)}</text>'
            )
    parts.append(
        f'<text x="{x0 + 9.5 * bar_w_unit:.1f}" y="{y1 + 16}" text-anchor="middle" class="contrib-svg-muted">≥270</text>'
    )
    parts.append(f'<text x="{(x0 + x1) / 2:.1f}" y="{height - 6}" text-anchor="middle" class="contrib-svg-muted">超差 N</text>')
    parts.append(f'<text x="14" y="16" class="contrib-svg-muted">只数</text>')
    parts.append("</svg>")
    return "".join(parts)


def _pct_of_bw(value: float | None, bandwidth: float) -> str:
    if value is None or bandwidth <= 0:
        return "—"
    return f"{100 * value / bandwidth:.1f}%"


def notes_html(bucket: dict, severity: dict, position_label: str) -> str:
    k = severity["k"]
    n_eff = bucket["effective"]
    rate = fmt_pct(k / n_eff if n_eff else None)
    count_text = f"{k}/{n_eff}（{rate}）" if n_eff else "-"
    two = "两电两速判定点" if severity["is_two_speed"] else "非两电两速判定点"
    lines = [
        f"不合格只数/有效样本 {count_text}；超上限 {severity['n_upper']} 只，超下限 {severity['n_lower']} 只。",
    ]
    if severity["direction_text"]:
        lines[-1] += f"{severity['direction_text']}。"
    bw = severity["bandwidth"]
    if severity.get("multi_band"):
        lines.append(
            f"M（最大超差）{fmt_n(severity['M'])} N，中位超差 {fmt_n(severity['mid'])} N。"
            "本批该点有多套上下限，超差按各只自己的上下限计算，带宽占比不混算。牛顿幅度（超差牛数）不代表相同的相对严重度。"
        )
    else:
        lines.append(
            f"M（最大超差）{fmt_n(severity['M'])} N（约 {_pct_of_bw(severity['M'], bw)}带宽），"
            f"中位超差 {fmt_n(severity['mid'])} N（约 {_pct_of_bw(severity['mid'], bw)}带宽）；"
            f"该点带宽 {fmt_n(bw)} N，10%带宽约 {fmt_n(0.10 * bw)} N。"
        )
    if severity["gate"] == "full" and severity["p80"] is not None:
        p80_line = f"前80%不合格件的超差不超过 {fmt_n(severity['p80'])} N"
        if not severity.get("multi_band"):
            p80_line += f"（约 {_pct_of_bw(severity['p80'], bw)}带宽）。"
        else:
            p80_line += "。"
        if severity["both_sides"]:
            p80_line += (
                f" 两侧均超过该点不合格只数的 20%，超上限 P80 为 {fmt_n(severity['p80_upper'])} N，"
                f"超下限 P80 为 {fmt_n(severity['p80_lower'])} N。"
            )
        lines.append(p80_line)
    elif severity["gate"] == "decile_no_p80":
        lines.append("不合格只数不足 10，帕累托 80% 不作判定。")
    elif severity["gate"] == "notes_only":
        lines.append("不合格只数不足，不作分档和帕累托。")
    extras = []
    if severity["near"]:
        extras.append("多为近限超差")
    if severity["extreme"]:
        extras.append(
            f"最大超差 {fmt_n(severity['M'])} N（{severity['n_at_m']} 只），属个别极端"
        )
    overflow_bin = next((item for item in severity.get("bins") or [] if item.get("overflow")), None)
    n_ge_270 = (overflow_bin["n_u"] + overflow_bin["n_l"]) if overflow_bin else 0
    if n_ge_270:
        lines.append(f"≥270 牛 {n_ge_270} 只，作绝对大幅度计数，不作为过程分析案件入选线。")
    if extras:
        lines.append("，".join(extras) + "。")
    if bucket["direction"] == "C" and severity.get("upper") is not None and severity.get("lower") is not None:
        lines.append("压缩侧按绝对值：超上限为绝对值偏大（更硬），超下限为绝对值偏小（更软）。")
    lines.append(two + "。")
    return "".join(f"<p>{esc(line)}</p>" for line in lines)


def chart_title(bucket: dict, severity: dict, position_label: str, rank: int) -> str:
    two = "两电两速判定点" if severity["is_two_speed"] else "非两电两速判定点"
    n_eff = bucket["effective"]
    k = severity["k"]
    sample = f"{k}/{n_eff}" if n_eff else "-"
    return (
        f"{position_label} · 第{rank}名 · {point_label(bucket['current'], bucket['direction'], bucket['speed'])}"
        f" · {two} · 不合格/有效样本 {sample}"
    )


def render_point_card(bucket: dict, position_label: str, rank: int) -> str:
    severity = analyze_severity(bucket)
    severity["raw_mags"] = [item[0] for item in bucket["overs"]]
    title = chart_title(bucket, severity, position_label, rank)
    svg = render_pareto_svg(severity)
    legend = ""
    if svg:
        legend = (
            '<p class="contrib-legend"><span class="swatch swatch-upper"></span>超上限'
            '<span class="swatch swatch-lower"></span>超下限'
            '<span class="swatch swatch-pareto"></span>累计占比</p>'
        )
    return (
        f'<article class="contrib-card">'
        f"<h3>{esc(title)}</h3>"
        f'<div class="contrib-card-inner">'
        f'<div class="contrib-chart">{svg}{legend}</div>'
        f'<div class="contrib-notes">{notes_html(bucket, severity, position_label)}</div>'
        f"</div></article>"
    )


def highest_two_speed_line(ranked: list[dict], selected: list[dict]) -> str:
    if not selected:
        return ""
    if any(point_key(item["current"], item["direction"], item["speed"]) in TWO_SPEED_KEYS for item in selected):
        return ""
    two = [item for item in ranked if point_key(item["current"], item["direction"], item["speed"]) in TWO_SPEED_KEYS]
    if not two:
        return "两电两速 8 点中本批没有超差。"
    best = two[0]
    n_eff = best["effective"]
    rate = fmt_pct(best["fail"] / n_eff if n_eff else None)
    count = f"{best['fail']}/{n_eff}（{rate}）" if n_eff else "-"
    return (
        f"对照：两电两速 8 点中不合格只数最高的是"
        f"{point_label(best['current'], best['direction'], best['speed'])}，{count}。"
        "此条不占前两名名额，也不再展开幅度。"
    )


def _parse_time(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value != datetime.min else None
    text = str(value or "").strip()
    if not text:
        return None
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp == datetime.min:
        return None
    return stamp


def _serial_fallback_key(damper_id: str) -> tuple:
    match = re.search(r"DZN01(\d{6})(.*)$", damper_id or "", re.I)
    if not match:
        return (1, damper_id or "")
    return (0, match.group(1) + match.group(2))


def sort_units(units: list[dict]) -> list[dict]:
    def key(item):
        line_time = _parse_time(item.get("lineFirstTime"))
        official_time = _parse_time(item.get("officialTime"))
        if line_time is not None:
            return (0, line_time, item.get("damperId") or "")
        if official_time is not None:
            return (1, official_time, item.get("damperId") or "")
        return (2, *_serial_fallback_key(item.get("damperId") or ""))

    return sorted(units, key=key)


def analyze_continuous(units: list[dict], position_label: str) -> dict:
    """只级两电两速连续段预警。units 已按正式只级结论给出 twoPass。"""
    n = len(units)
    fails = [item for item in units if not item.get("twoPass")]
    a = len(fails)
    if n < 50:
        return {
            "kind": "insufficient",
            "n": n,
            "text": f"本批该范围样本不足（n={n}），连续段风险不作判定。",
            "judged": False,
        }
    rate = a / n if n else 0.0
    if rate >= 0.80:
        return {
            "kind": "overall_high",
            "n": n,
            "text": f"本批该范围不合格率已达 {100 * rate:.2f}%（{a}/{n}），属整体不良偏高，不作连续段升高判定。",
            "judged": False,
        }
    p = rate
    if p == 0:
        return {
            "kind": "even",
            "n": n,
            "text": "本批该范围两电两速不合格分布较均匀，无批量性连续性风险。",
            "judged": True,
        }
    window = 10 if n < 80 else 20
    marks = []
    for start in range(0, n - window + 1):
        chunk = units[start:start + window]
        k = sum(1 for item in chunk if not item.get("twoPass"))
        window_rate = k / window
        expected = window * p
        if k >= 5 and window_rate >= p + 0.15 and (k >= 2 * expected or window_rate >= p + 0.25):
            marks.append(start)
    # merge overlapping or adjacent windows
    segments = []
    for start in marks:
        end = start + window - 1
        if segments and start <= segments[-1]["end"] + 1:
            segments[-1]["end"] = max(segments[-1]["end"], end)
        else:
            segments.append({"start": start, "end": end})
    for seg in segments:
        length = seg["end"] - seg["start"] + 1
        k = sum(1 for item in units[seg["start"]:seg["end"] + 1] if not item.get("twoPass"))
        seg["k"] = k
        seg["length"] = length
        seg["excess"] = k - length * p
        seg["rate"] = k / length
        first_id = units[seg["start"]].get("damperId") or ""
        last_id = units[seg["end"]].get("damperId") or ""
        seg["first"] = first_id
        seg["last"] = last_id
    if not segments:
        return {
            "kind": "even",
            "n": n,
            "text": "本批该范围两电两速不合格分布较均匀，无批量性连续性风险。",
            "judged": True,
        }
    segments.sort(key=lambda item: (-item["excess"], item["start"]))
    shown = segments[:2]
    hidden = max(0, len(segments) - 2)
    parts = []
    for index, seg in enumerate(shown, start=1):
        parts.append(
            f"第{index}段（按超额）：从 {seg['first']} 至 {seg['last']}，"
            f"共 {seg['length']} 只，不合格 {seg['k']} 只（{100 * seg['rate']:.2f}%），"
            f"超额 {seg['excess']:.1f} 只。"
        )
    if hidden:
        parts.append(f"另有 {hidden} 段，未逐条展开。")
    for seg in shown:
        chunk = units[seg["start"]:seg["end"] + 1]
        seg["failIds"] = [item.get("damperId") or "" for item in chunk if not item.get("twoPass")]
    return {
        "kind": "segments",
        "n": n,
        "text": f"{position_label}连续段批量风险预警（两电两速，按产线选中测量时间排序）：" + "".join(parts),
        "segments": segments,
        "shown": shown,
        "units": units,
        "judged": True,
    }


def build_units_from_products(products: list[dict], times: dict) -> list[dict]:
    units = []
    times = times or {}
    for product in products or []:
        damper_id = product.get("damperId") or ""
        stamp = times.get(damper_id) or times.get(damper_id.upper()) or {}
        units.append({
            "damperId": damper_id,
            "twoPass": bool(product.get("twoCurrentTwoSpeedPass")),
            "lineFirstTime": stamp.get("lineFirstTime") or "",
            "officialTime": stamp.get("officialTime") or "",
        })
    return sort_units(units)


def _over_tuple(item) -> tuple:
    mag = float(item[0])
    side = item[1]
    damper_id = item[2] if len(item) > 2 else ""
    bandwidth = item[3] if len(item) > 3 else None
    return mag, side, damper_id, bandwidth


def top20_tail_ids(overs: list) -> set[str]:
    """该点最高 20%：升序后取 P80 位置之后被忽略的那一截（k>=10）。"""
    items = [_over_tuple(item) for item in overs]
    k = len(items)
    if k < 10:
        return set()
    ordered = sorted(items, key=lambda row: (row[0], str(row[2])))
    start = math.ceil(0.80 * k)
    return {row[2] for row in ordered[start:] if row[2]}


def select_severe_cases(bucket: dict) -> list[dict]:
    """超差较严重入选：前两名测点、测量可信的不合格件中，最高 20% 或超差>=自身带宽 50%。"""
    overs = bucket.get("overs") or []
    k = len(overs)
    if k < 5:
        return []
    tail = top20_tail_ids(overs) if k >= 10 else set()
    cases = []
    seen = set()
    is_two = point_key(bucket["current"], bucket["direction"], bucket["speed"]) in TWO_SPEED_KEYS
    fallback_bw = None
    bands = bucket.get("bands") or set()
    if len(bands) == 1:
        raw_a, raw_b = next(iter(bands))
        fallback_bw = abs_bandwidth(raw_a, raw_b)
    for raw in overs:
        mag, side, damper_id, bandwidth = _over_tuple(raw)
        if not damper_id or damper_id in seen:
            continue
        bw = bandwidth if bandwidth is not None else fallback_bw
        hit_top = damper_id in tail
        hit_band = bw is not None and bw > 0 and mag >= 0.50 * bw
        if not hit_top and not hit_band:
            continue
        seen.add(damper_id)
        cases.append({
            "damperId": damper_id,
            "point": point_label(bucket["current"], bucket["direction"], bucket["speed"]),
            "current": bucket["current"],
            "direction": bucket["direction"],
            "speed": bucket["speed"],
            "is_two_speed": is_two,
            "overshoot": mag,
            "side": side,
            "bandwidth": bw,
            "hit_top20": hit_top,
            "hit_half_band": hit_band,
        })
    return cases


def _drawing_of(serial: str) -> str:
    text = str(serial or "")
    match = re.match(r"((?:SQE|SQA|EQ|AQ)[A-Z0-9]*?E)(?:-|\d*DZN)", text.upper())
    if match:
        return match.group(1)
    return text.split("-")[0] if text else "—"


def _side_of(serial: str, attrs: dict | None = None) -> str:
    if attrs:
        side = attrs.get("side") or attrs.get("产品左右")
        if side:
            return str(side)
    try:
        from drawing_codes import serial_side
        side = serial_side(serial)
        return side or "—"
    except Exception:
        return "—"


def _station_of(serial: str, attrs: dict | None = None) -> str:
    if not attrs:
        return "—"
    for key in ("station", "工位"):
        value = attrs.get(key)
        if value:
            return str(value)
    return "—"


def _product_lookup(products: list[dict]) -> dict:
    return {(item.get("damperId") or ""): item for item in products or []}


def _file_level_notes(meta: dict | None) -> list[str]:
    notes = []
    quality = (meta or {}).get("quality") or {}
    validity = quality.get("validity") or {}
    items = list(validity.get("issues") or []) + list(validity.get("notes") or [])
    for item in items:
        kind = str(item.get("kind") or "")
        if kind in {"unreadable", "unsupported", "unrecognized"}:
            file_name = item.get("file") or item.get("sourceFile") or ""
            problem = item.get("problem") or item.get("action") or "整份文件无法识别。"
            text = f"文件 {file_name}：{problem}" if file_name else str(problem)
            if text not in notes:
                notes.append(text)
    for item in quality.get("unreadableFiles") or []:
        file_name = item.get("file") or ""
        reason = item.get("problem") or item.get("reason") or "整份文件无法识别。"
        text = f"文件 {file_name}：{reason}" if file_name else str(reason)
        if text not in notes:
            notes.append(text)
    return notes


def collect_measurement_error_rows(products: list[dict], meta: dict | None = None) -> list[dict]:
    """测量错误风险：命中即列。同一只一行。"""
    meta = meta or {}
    quality = meta.get("quality") or {}
    attrs_map = meta.get("unitAttrs") or {}
    rows: dict[str, dict] = {}

    def ensure(serial: str) -> dict:
        key = serial or "（未解析到序列号）"
        row = rows.get(key)
        if row is None:
            usable = bool(serial) and not str(serial).startswith("（")
            attrs = attrs_map.get(serial) or attrs_map.get(str(serial).upper()) or {}
            row = {
                "damperId": key,
                "drawing": _drawing_of(serial) if usable else "—",
                "side": _side_of(serial, attrs) if usable else "—",
                "station": _station_of(serial, attrs) if usable else "—",
                "reasons": [],
                "notes": [],
                "also_continuous": False,
                "also_severe": False,
            }
            rows[key] = row
        return row

    anomalies = list(quality.get("forceAnomalies") or [])
    if not anomalies:
        for product in products or []:
            damper_id = product.get("damperId") or ""
            currents = product.get("currents") or {}
            for current, block in currents.items():
                for item in (block.get("results") or []):
                    value = item.get("value")
                    if _is_number(value) and abs(value) > FORCE_EXPORT_THRESHOLD_N:
                        anomalies.append({
                            "serial": damper_id,
                            "current": current,
                            "speed": item.get("speed"),
                            "direction": "复原" if item.get("direction") == "R" else "压缩",
                            "value": value,
                        })
    for item in anomalies:
        serial = item.get("serial") or item.get("damperId") or ""
        row = ensure(serial)
        point = f"{item.get('current') or ''}{item.get('direction') or ''}{item.get('speed') or ''}".strip()
        value = item.get("value")
        text = "力值绝对值大于 11904 N"
        if point or _is_number(value):
            detail = "、".join(part for part in (point, f"{fmt_n(value)} N" if _is_number(value) else "") if part)
            text = f"{text}（{detail}）" if detail else text
        if text not in row["reasons"]:
            row["reasons"].append(text)
        if "详见数据异常清单" not in row["notes"]:
            row["notes"].append("详见数据异常清单")

    validity = quality.get("validity") or {}
    findings = quality.get("labelFindings") or {}
    warning_items = list(findings.get("warnings") or [])
    if not warning_items:
        warning_items = [
            item for item in (list(validity.get("issues") or []) + list(validity.get("notes") or []))
            if str(item.get("kind") or "") in {"current_mismatch", "current_swap"}
        ]
    for item in warning_items:
        serial = item.get("serial") or ""
        if not serial:
            continue
        row = ensure(serial)
        kind = str(item.get("kind") or "")
        reason = "疑似两段标签对调" if kind == "current_swap" else "电流标签与力值不符"
        if reason not in row["reasons"]:
            row["reasons"].append(reason)
        if "详见数据有效性检查" not in row["notes"]:
            row["notes"].append("详见数据有效性检查")

    unrecognized = list(findings.get("unrecognized") or [])
    for item in unrecognized:
        serial = item.get("serial") or ""
        if not serial or str(serial).startswith("（"):
            continue
        row = ensure(serial)
        setting = item.get("setting") or item.get("raw") or ""
        reason = (
            f"设定名「{setting}」无法识别为 0.03A/1.1A/1.9A，该段未进入本批判定"
            if setting else "设定名无法识别，该段未进入本批判定"
        )
        if reason not in row["reasons"]:
            row["reasons"].append(reason)
        if "详见数据有效性检查" not in row["notes"]:
            row["notes"].append("详见数据有效性检查")

    for item in quality.get("duplicateSerials") or []:
        serial = item.get("serial") or item.get("damperId") or ""
        if not serial:
            continue
        row = ensure(serial)
        reason = item.get("reason") or "重复数异常，仅追溯；正式仍按产线会话首测择优结果 / 思齐最好一次"
        if reason not in row["reasons"]:
            row["reasons"].append(reason)
        if "详见数据有效性检查" not in row["notes"]:
            row["notes"].append("详见数据有效性检查")

    return [rows[key] for key in sorted(rows)]


def collect_process_cases(products: list[dict], times: dict | None, meta: dict | None, error_ids: set[str]) -> dict:
    """连续段和超差较严重案件。测量错误已分流的产品不再列入。"""
    meta = meta or {}
    attrs_map = meta.get("unitAttrs") or {}
    lookup = _product_lookup(products)
    units = build_units_from_products(products, times or {})
    continuous = analyze_continuous(units, "") if products else {"kind": "insufficient", "n": 0, "judged": False, "text": ""}

    jia_rows = []
    jia_status = "none"
    jia_text = ""
    if not products:
        jia_status = "empty"
        jia_text = "本批该范围无样本，连续段风险写为「-」，不按 0% 解释。"
    elif not continuous.get("judged", True):
        jia_status = "no_judgment"
        jia_text = "不作判定。"
    elif continuous.get("kind") == "segments":
        jia_status = "segments"
        for index, seg in enumerate(continuous.get("shown") or [], start=1):
            summary = (
                f"第{index}段：从 {seg.get('first') or '—'} 至 {seg.get('last') or '—'}，"
                f"共 {seg.get('length')} 只，段内不合格 {seg.get('k')} 只"
                f"（{100 * (seg.get('rate') or 0):.2f}%），超额 {seg.get('excess'):.1f} 只。"
            )
            for damper_id in seg.get("failIds") or []:
                if not damper_id or damper_id in error_ids:
                    continue
                existing = next((row for row in jia_rows if row["damperId"] == damper_id), None)
                attrs = attrs_map.get(damper_id) or attrs_map.get(damper_id.upper()) or {}
                if existing is None:
                    jia_rows.append({
                        "damperId": damper_id,
                        "drawing": _drawing_of(damper_id),
                        "side": _side_of(damper_id, attrs),
                        "station": _station_of(damper_id, attrs),
                        "nature": "连续段过程关注",
                        "points": [],
                        "max_overshoot": None,
                        "notes": [summary],
                    })
                elif summary not in existing["notes"]:
                    existing["notes"].append(summary)
    else:
        jia_status = "even"
        jia_text = "本批该范围两电两速不合格分布较均匀，无标记连续段，不筛选连续段案件。"

    yi_rows_map: dict[str, dict] = {}
    yi_text = ""
    would_yi = set()
    if not products:
        yi_text = "本批该范围无样本，不产生超差较严重案件，不按 0% 解释。"
    else:
        buckets, _ = collect_point_stats(products)
        selected = top_points(rank_points(buckets))
        if not selected:
            yi_text = "各测点均无超差，不产生超差较严重案件。"
        else:
            for bucket in selected:
                if bucket.get("fail", 0) < 5:
                    continue
                for case in select_severe_cases(bucket):
                    damper_id = case["damperId"]
                    would_yi.add(damper_id)
                    if damper_id in error_ids:
                        continue
                    product = lookup.get(damper_id) or {}
                    official_pass = bool(product.get("twoCurrentTwoSpeedPass"))
                    attrs = attrs_map.get(damper_id) or attrs_map.get(damper_id.upper()) or {}
                    row = yi_rows_map.get(damper_id)
                    if row is None:
                        nature = "过程关注"
                        marks = []
                        if official_pass:
                            nature = "正式合格、过程关注"
                        if official_pass or not case["is_two_speed"]:
                            marks.append("只作过程关注，不改判定")
                        row = {
                            "damperId": damper_id,
                            "drawing": _drawing_of(damper_id),
                            "side": _side_of(damper_id, attrs),
                            "station": _station_of(damper_id, attrs),
                            "nature": nature,
                            "points": [],
                            "max_overshoot": case["overshoot"],
                            "notes": marks,
                        }
                        yi_rows_map[damper_id] = row
                    else:
                        if case["overshoot"] > (row["max_overshoot"] or 0):
                            row["max_overshoot"] = case["overshoot"]
                        if official_pass:
                            row["nature"] = "正式合格、过程关注"
                        if (official_pass or not case["is_two_speed"]) and "只作过程关注，不改判定" not in row["notes"]:
                            row["notes"].append("只作过程关注，不改判定")
                    label = case["point"]
                    extra = []
                    if case["hit_top20"]:
                        extra.append("最高20%")
                    if case["hit_half_band"]:
                        extra.append("超差≥自身带宽50%")
                    point_text = f"{label} 超差 {fmt_n(case['overshoot'])} N"
                    if extra:
                        point_text += f"（{'，'.join(extra)}）"
                    if not case["is_two_speed"]:
                        point_text += "；只作过程关注，不改判定"
                    if point_text not in row["points"]:
                        row["points"].append(point_text)
            if not yi_rows_map and not yi_text:
                yi_text = "前两名测点没有达到最高 20% 或自身带宽 50% 入选门槛的过程分析案件。"

    would_jia = set()
    if continuous.get("kind") == "segments":
        for seg in continuous.get("shown") or []:
            would_jia.update(seg.get("failIds") or [])

    return {
        "continuous": continuous,
        "jia_rows": jia_rows,
        "jia_status": jia_status,
        "jia_text": jia_text,
        "yi_rows": [yi_rows_map[key] for key in sorted(yi_rows_map)],
        "yi_text": yi_text,
        "would_jia": would_jia,
        "would_yi": would_yi,
    }


def _risk_table(rows: list[dict], kind: str) -> str:
    if not rows:
        return ""
    headers = ["序列号", "图号", "左右", "工位", "性质 / 原因", "命中测点与最大超差", "说明"]
    body = []
    for row in rows:
        reasons = "；".join(row.get("reasons") or [row.get("nature") or ""])
        points = "；".join(row.get("points") or [])
        if row.get("max_overshoot") is not None and kind == "process" and not points:
            points = f"最大超差 {fmt_n(row['max_overshoot'])} N"
        notes = "；".join(row.get("notes") or [])
        if row.get("also_continuous"):
            extra = "同时落在连续段，已只在本清单注明，不列入过程分析案件"
            if extra not in notes:
                notes = "；".join(part for part in (notes, extra) if part)
        if row.get("also_severe"):
            extra = "同时超差较严重，已只在本清单注明，不列入过程分析案件"
            if extra not in notes:
                notes = "；".join(part for part in (notes, extra) if part)
        body.append(
            "<tr>"
            f"<td>{esc(row.get('damperId') or '—')}</td>"
            f"<td>{esc(row.get('drawing') or '—')}</td>"
            f"<td>{esc(row.get('side') or '—')}</td>"
            f"<td>{esc(row.get('station') or '—')}</td>"
            f"<td>{esc(reasons or '—')}</td>"
            f"<td>{esc(points or '—')}</td>"
            f"<td>{esc(notes or '—')}</td>"
            "</tr>"
        )
    return (
        '<div class="risk-table-wrap"><table class="risk-table">'
        "<thead><tr>" + "".join(f"<th>{esc(h)}</th>" for h in headers) + "</tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


def render_section5_html(position_label: str, products: list[dict], times: dict | None, meta: dict | None,
                         continuous_text: str) -> str:
    meta = meta or {}
    file_notes = _file_level_notes(meta)
    error_rows = collect_measurement_error_rows(products, meta)
    error_ids = {
        row["damperId"] for row in error_rows
        if row.get("damperId") and not str(row["damperId"]).startswith("（")
    }
    process = collect_process_cases(products, times, meta, error_ids)
    for row in error_rows:
        if row["damperId"] in process["would_jia"]:
            row["also_continuous"] = True
        if row["damperId"] in process["would_yi"]:
            row["also_severe"] = True

    parts = []
    if file_notes:
        parts.append(
            '<section class="risk-files"><h3>无法识别的源文件</h3>'
            + "".join(f"<p>{esc(note)}</p>" for note in file_notes)
            + "</section>"
        )
    error_bits = ['<section class="risk-list risk-measure-error"><h3>测量错误风险</h3>']
    if error_rows:
        error_bits.append(_risk_table(error_rows, "error"))
        error_bits.append("<p>绝对值超过 11904 N 的点见数据异常清单；电流标签问题见数据有效性。</p>")
    else:
        error_bits.append("<p>本批该范围没有列入测量错误风险的产品。</p>")
    error_bits.append("</section>")
    parts.append("".join(error_bits))
    return "".join(parts)


def render_side_html(position_label: str, products: list[dict], times: dict | None = None, meta: dict | None = None) -> tuple[str, list[str]]:
    warnings: list[str] = []
    if not products:
        points = f"<p>{esc(position_label)}本批无样本，测点贡献写为「-」，不按 0% 解释。</p>"
        continuous = f"<p>{esc(position_label)}本批无样本，连续段风险写为「-」，不按 0% 解释。</p>"
        return {
            "points_html": points,
            "continuous_html": continuous,
            "warnings": warnings,
            "empty": True,
        }, warnings

    buckets, _ = collect_point_stats(products)
    ranked = rank_points(buckets)
    if not ranked:
        points_html = f"<p>{esc(position_label)}各测点均无超差，不做贡献展开。</p>"
        cards = []
        intro_bits = []
        contrib = points_html
    else:
        selected = top_points(ranked)
        cards = []
        for index, bucket in enumerate(selected, start=1):
            try:
                cards.append(render_point_card(bucket, position_label, index))
            except ContributionStop as exc:
                warnings.append(str(exc))
                cards.append(
                    f'<article class="contrib-card"><h3>{esc(position_label)} · 第{index}名 · '
                    f"{esc(point_label(bucket['current'], bucket['direction'], bucket['speed']))}</h3>"
                    f'<div class="contrib-card-inner"><p>{esc(str(exc))}</p></div></article>'
                )
        intro_bits = []
        for index, bucket in enumerate(selected, start=1):
            n_eff = bucket["effective"]
            rate = fmt_pct(bucket["fail"] / n_eff if n_eff else None)
            count = f"{bucket['fail']}/{n_eff}（{rate}）" if n_eff else "-"
            two = "，两电两速判定点" if point_key(bucket["current"], bucket["direction"], bucket["speed"]) in TWO_SPEED_KEYS else "，非两电两速判定点"
            side_u, side_l = bucket["n_upper"], bucket["n_lower"]
            if bucket["fail"] and max(side_u, side_l) / bucket["fail"] >= 0.80:
                direction = "以超上限为主" if side_u >= side_l else "以超下限为主"
            else:
                direction = f"超上限 {side_u} 只、超下限 {side_l} 只"
            intro_bits.append(
                f"第{index}名 {point_label(bucket['current'], bucket['direction'], bucket['speed'])}"
                f"：{count}{two}，{direction}。"
            )
        contrast = highest_two_speed_line(ranked, selected)
        if contrast:
            intro_bits.append(contrast)
        contrib = "<p>" + esc(" ".join(intro_bits)) + "</p>" + f'<div class="contrib-pair">{"".join(cards)}</div>'

    units = build_units_from_products(products, times or {})
    continuous = analyze_continuous(units, position_label)
    continuous_html = render_section5_html(position_label, products, times, meta, continuous["text"])
    points_html = (
        '<section class="contrib-points">'
        "<h3>测点不良贡献前两名</h3>"
        f"{contrib}</section>"
    )
    return {
        "points_html": points_html,
        "continuous_html": continuous_html,
        "warnings": warnings,
        "empty": False,
    }, warnings


def _wrap_section(position_label: str, body: str, empty: bool) -> str:
    return (
        f'<section class="contribution-block" data-position="{esc(position_label)}" '
        f'data-empty="{"true" if empty else "false"}">'
        f"<h2>{esc(position_label)}测点不良贡献</h2>"
        f"{body}</section>"
    )


CONTRIB_CSS = f"""
<style id="contribution-style">
.contribution-panel{{margin:16px 32px 0;color:{COLOR_INK};}}
.contribution-block h2{{margin:0 0 12px;color:#174f77;font-size:19px;font-weight:700;}}
.contribution-block h3{{margin:0 0 8px;color:#174f77;font-size:16px;font-weight:700;}}
.contribution-block p{{margin:0 0 10px;line-height:1.7;font-size:14px;}}
.contrib-card{{
  border:1px solid {COLOR_LINE};
  background:#fff;
  border-radius:{CARD_RADIUS_PX}px;
  padding:{CARD_PAD_PX}px;
  margin:0 0 14px;
}}
.contrib-pair{{
  display:grid;
  grid-template-columns:repeat(2,minmax(0,1fr));
  gap:16px;
  align-items:start;
}}
.contrib-card-inner{{
  border-radius:{CARD_INNER_RADIUS_PX}px;
  display:flex;
  flex-direction:column;
  gap:8px;
}}
.contrib-chart,.contrib-notes{{min-width:0;}}
.contrib-notes p{{font-size:13px;color:{COLOR_INK};}}
.contrib-legend{{display:flex;gap:14px;align-items:center;flex-wrap:wrap;font-size:12px;color:{COLOR_MUTED};margin:8px 0 0;}}
.contrib-legend .swatch{{display:inline-block;width:14px;height:10px;margin-right:6px;vertical-align:middle;}}
.contrib-legend .swatch-upper{{background:{COLOR_UPPER};}}
.contrib-legend .swatch-lower{{background:{COLOR_LOWER};}}
.contrib-legend .swatch-pareto{{background:{COLOR_PARETO};height:2px;width:18px;}}
.contrib-svg-muted{{font-size:11px;fill:{COLOR_MUTED};font-family:inherit;}}
.contrib-svg-ink{{font-size:11.5px;fill:{COLOR_PARETO};font-weight:700;font-family:inherit;}}
.contrib-continuous{{margin-top:8px;}}
.risk-list,.risk-files{{margin-top:16px;}}
.risk-list h3,.risk-files h3{{margin:0 0 8px;color:#174f77;font-size:16px;font-weight:700;}}
.risk-list h4{{margin:12px 0 8px;color:#174f77;font-size:14px;font-weight:700;}}
.risk-table-wrap{{overflow:auto;border:1px solid #d5e1e9;border-radius:12px;background:#fff;}}
.risk-table{{width:100%;border-collapse:collapse;font-size:13px;}}
.risk-table th,.risk-table td{{border-bottom:1px solid #e6eef3;padding:7px 10px;text-align:left;vertical-align:top;}}
.risk-table th{{background:#f4f8fb;color:#174f77;font-weight:700;white-space:nowrap;}}
@media(max-width:900px){{
  .contribution-panel{{margin:16px 18px 0;}}
  .contrib-pair{{grid-template-columns:1fr;}}
  .contrib-card-inner{{grid-template-columns:1fr;}}
}}
</style>
"""


def build_unit_times(selected, report_selected) -> dict:
    """按序列号收集产线选中测量时间和正式判定记录时间。不改判定。"""
    from drawing_codes import device_family

    line_first: dict[str, str] = {}
    official: dict[str, str] = {}

    def consider(store: dict, serial: str, stamp: str):
        if not serial or not stamp:
            return
        parsed = _parse_time(stamp)
        if parsed is None:
            return
        prev = store.get(serial)
        if prev is None or stamp < prev:
            store[serial] = stamp

    for record in selected or []:
        if device_family(record.get("sourceDevice")) == "line":
            consider(line_first, record.get("serial") or "", record.get("measuredSort") or "")
    for record in report_selected or []:
        consider(official, record.get("serial") or "", record.get("measuredSort") or "")

    out = {}
    for serial in set(line_first) | set(official):
        out[serial] = {
            "lineFirstTime": line_first.get(serial, ""),
            "officialTime": official.get(serial, ""),
        }
    return out


def times_for_products(products: list[dict], unit_times: dict) -> dict:
    mapping = {}
    unit_times = unit_times or {}
    for product in products or []:
        damper_id = product.get("damperId") or ""
        mapping[damper_id] = unit_times.get(damper_id) or unit_times.get(damper_id.upper()) or {}
    return mapping


def build_contribution_bundle(front_data: dict, rear_data: dict, meta: dict | None = None) -> dict:
    meta = meta or {}
    unit_times = meta.get("unitTimes") or {}
    front_products = (front_data or {}).get("products") or []
    rear_products = (rear_data or {}).get("products") or []
    warnings: list[str] = []
    front_side, front_warn = render_side_html("前减", front_products, times_for_products(front_products, unit_times), meta)
    rear_side, rear_warn = render_side_html("后减", rear_products, times_for_products(rear_products, unit_times), meta)
    warnings.extend(front_warn)
    warnings.extend(rear_warn)
    return {
        "panel_html": "",
        "front_points": front_side["points_html"],
        "rear_points": rear_side["points_html"],
        "front_other": front_side["continuous_html"],
        "rear_other": rear_side["continuous_html"],
        "front_html": front_side["points_html"],
        "rear_html": rear_side["points_html"],
        "warnings": warnings,
        "css": CONTRIB_CSS,
        "card_radius_px": CARD_RADIUS_PX,
        "card_pad_px": CARD_PAD_PX,
        "card_inner_radius_px": CARD_INNER_RADIUS_PX,
        "control_radius": CONTROL_RADIUS,
    }
