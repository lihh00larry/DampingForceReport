"""从已选批次和质量预警生成建议页。"""
from collections import defaultdict

from force_anomalies import FORCE_EXPORT_THRESHOLD_N
from html import escape

from drawing_codes import serial_position, serial_side
from point_contribution import collect_point_stats, collect_process_cases, collect_measurement_error_rows


def severe_counts(products, excluded_currents):
    excluded_currents = {sn: set(currents) for sn, currents in excluded_currents.items()}
    for product in products:
        for current, block in (product.get("currents") or {}).items():
            invalid = {(pt.get("direction"), pt.get("speed")) for pt in block.get("results", [])
                       if isinstance(pt.get("value"), (float, int)) and abs(pt["value"]) > FORCE_EXPORT_THRESHOLD_N}
            if len(invalid) >= 2:
                excluded_currents.setdefault(product["damperId"], set()).add(current)
    hits = defaultdict(int)
    buckets, _ = collect_point_stats(products)
    for bucket in buckets:
        serials = {sn for excess, side, sn, width in bucket["overs"]
                   if side == "upper" and width and width > 0 and excess >= width
                   and bucket["current"] not in excluded_currents.get(sn, ())}
        for serial in serials:
            hits[serial] += 1
    return {sn: k for sn, k in hits.items() if k >= 24}


TITLES = ("电流异常（电流标错）", "产线示功未通电", "测点超差范围严重", "测点超差数量严重", "连续不良")
RANGE_BANDS = (
    ("≥1 个带宽", 1, None),
    ("0.5 至不足 1 个带宽", 0.5, 1),
    ("0.2 至不足 0.5 个带宽", 0.2, 0.5),
)


def _band_label(maximum):
    if maximum >= 1:
        return RANGE_BANDS[0][0]
    if maximum >= 0.5:
        return RANGE_BANDS[1][0]
    if maximum >= 0.2:
        return RANGE_BANDS[2][0]
    return None



def _summary_in_band(summary, band):
    if band == RANGE_BANDS[0][0]:
        return "大于一个带宽" in summary or band in summary
    return band in summary


def current_evidence(row, bands):
    from force_limits import abs_band
    if row.get("family") != "siqi":
        return None
    votes = defaultdict(list)
    comparable = 0
    current = row["current"]
    for i, value in enumerate(row.get("values", [])[:12]):
        if not isinstance(value, (int, float)) or abs(value) > FORCE_EXPORT_THRESHOLD_N:
            continue
        limits = {c: specs[i] for c, specs in bands.items() if i < len(specs)}
        targets = []
        for c, spec in limits.items():
            lo, hi = abs_band(spec.get("lsl"), spec.get("usl"))
            if hi is None:
                continue
            if lo <= abs(value) <= hi:
                targets.append(c)
        if len(limits) == len(bands) and all(abs_band(v.get("lsl"), v.get("usl"))[1] is not None for v in limits.values()):
            comparable += 1
            if len(targets) == 1 and targets[0] != current:
                speed = limits[current].get("speed") if current in limits else ""
                votes[targets[0]].append(f"{current} {speed} m/s {'复原' if i < 6 else '压缩'} {value:g} N")
    if comparable >= 6:
        for target, points in votes.items():
            if len(points) * 5 >= comparable * 3:
                return 0, f"{current} → {target}（{len(points)}/{comparable} 点）", points
    return None


def unpowered_evidence(rows):
    from force_limits import abs_band
    by_current = {"1.1A": [], "1.9A": []}
    details = []
    for row in rows:
        current = row.get("current")
        if current not in by_current:
            continue
        bands = row.get("bands") or {}
        low_specs = bands.get("0.03A") or []
        for i, value in enumerate(row.get("values", [])[:12]):
            if not isinstance(value, (int, float)):
                continue
            if abs(value) > FORCE_EXPORT_THRESHOLD_N:
                return None
            spec = low_specs[i] if i < len(low_specs) else {}
            _lo, hi = abs_band(spec.get("lsl"), spec.get("usl"))
            if hi is None:
                continue
            speed = spec.get("speed") or ""
            label = f"{current} {speed} m/s {'复原' if i < 6 else '压缩'} {value:g} N"
            if abs(value) <= hi:
                by_current[current].append(label)
                details.append(label + "（落在 0.03A 上限以内）")
            else:
                return None
    if by_current["1.1A"] and by_current["1.9A"]:
        return "1.1A 与 1.9A 实测力值落在 0.03A 上限以内", details
    return None


def _label_excluded(meta):
    excluded = set()
    quality = meta.get("quality") or {}
    for item in (quality.get("labelFindings") or {}).get("warnings", []):
        sn = item.get("serial")
        for current in item.get("currents") or ():
            if sn and current:
                excluded.add((sn, current))
    return excluded


def side_rows(data, meta, position):
    from force_limits import bandwidth, excess, force_bounds, out_side
    from point_contribution import analyze_continuous, build_units_from_products
    products = data.get("products") or []
    groups = [defaultdict(list) for _title in TITLES]
    excluded = set(_label_excluded(meta))
    line_rows = defaultdict(list)
    for row in meta.get("adviceMeasurements", []):
        if row.get("position") != position:
            continue
        if row.get("family") == "line":
            line_rows[row["serial"]].append(row)
        hit = current_evidence(row, row.get("bands") or {})
        if hit:
            category, summary, details = hit
            groups[category][row["serial"]].append((summary, details))
            if row.get("selected"):
                excluded.add((row["serial"], row["current"]))
    for serial, rows in line_rows.items():
        hit = unpowered_evidence(rows)
        if hit:
            groups[1][serial].append(hit)
    counts = []
    for product in products:
        sn = product["damperId"]
        points = []
        maximum = 0
        wide_count = 0
        for current, block in (product.get("currents") or {}).items():
            if (sn, current) in excluded:
                continue
            for pt in block.get("results", []):
                v, low, high = pt.get("value"), pt.get("lsl"), pt.get("usl")
                # 测量错误（含 |力值| > 11904 N）不计入；出图门槛只剔除作图，不从本类排除其余超差点。
                if not isinstance(v, (int, float)) or abs(v) > FORCE_EXPORT_THRESHOLD_N:
                    continue
                amount = excess(v, low, high)
                if not amount:
                    continue
                width = bandwidth(low, high)
                ratio = amount / width if width else None
                maximum = max(maximum, ratio or 0)
                if ratio is not None and ratio >= 1:
                    wide_count += 1
                percent = f"{ratio:.1%}" if ratio is not None else "-"
                side = "超上限" if out_side(v, low, high) == "high" else "超下限"
                upper, lower = force_bounds(low, high)
                limits = ""
                if lower is not None and upper is not None:
                    limits = f"，下限 {lower:g}，上限 {upper:g}"
                points.append(
                    f"{current} {pt['speed']} m/s "
                    f"{'复原' if pt['direction']=='R' else '压缩'} {side} {amount:g} N（{percent}）"
                    f"{limits}"
                )
        if points:
            counts.append((len(points), sn, points, maximum))
        band = _band_label(maximum)
        if band:
            if band == RANGE_BANDS[0][0]:
                summary = f"大于一个带宽 {wide_count} 个，总超差 {len(points)} 个"
            else:
                summary = f"{band}，最大 {maximum:.1%}，超差 {len(points)}/36 点"
            groups[2][sn].append((summary, points))
    counts.sort(reverse=True)
    if counts:
        cutoff = counts[(len(counts) - 1) // 5][0]
        for count, sn, points, _maximum in counts:
            if count < cutoff:
                break
            overlap = "，与范围重叠，合并跟进" if sn in groups[2] else ""
            groups[3][sn].append((f"超差 {count}/36 点{overlap}", points))
    units = build_units_from_products(products, meta.get("unitTimes") or {})
    flags = {p["damperId"]: p.get("fullCurrentFullSpeedPass") for p in products}
    for unit in units:
        unit["twoPass"] = flags.get(unit["damperId"]) is not False
    segments = analyze_continuous(units, "")
    for seg in segments.get("segments", []):
        if seg["k"] * 2 > seg["length"]:
            for u in units[seg["start"]:seg["end"] + 1]:
                if not u["twoPass"]:
                    groups[4][u["damperId"]].append((f"{seg['first']} 至 {seg['last']}，全电全速不合格 {seg['k']}/{seg['length']} 只", []))
    return groups



def _product_over_sides(product, excluded):
    """Whether a product has over-upper / over-lower points. Both may be true."""
    from force_limits import excess, out_side
    high = False
    low = False
    sn = product.get("damperId")
    for current, block in (product.get("currents") or {}).items():
        if (sn, current) in excluded:
            continue
        for pt in block.get("results", []):
            v, lo, hi = pt.get("value"), pt.get("lsl"), pt.get("usl")
            if not isinstance(v, (int, float)) or abs(v) > FORCE_EXPORT_THRESHOLD_N:
                continue
            if not excess(v, lo, hi):
                continue
            side = out_side(v, lo, hi)
            if side == "high":
                high = True
            elif side == "low":
                low = True
    return high, low


def list_continuous_segments(data, meta, position):
    """Consecutive-fail segments for display. Eligibility is unchanged (三.77)."""
    from point_contribution import analyze_continuous, build_units_from_products
    products = data.get("products") or []
    by_id = {p["damperId"]: p for p in products}
    excluded = set(_label_excluded(meta))
    units = build_units_from_products(products, meta.get("unitTimes") or {})
    flags = {p["damperId"]: p.get("fullCurrentFullSpeedPass") for p in products}
    for unit in units:
        unit["twoPass"] = flags.get(unit["damperId"]) is not False
    out = []
    for seg in analyze_continuous(units, "").get("segments", []):
        if not (seg["k"] * 2 > seg["length"]):
            continue
        bad = [u for u in units[seg["start"]:seg["end"] + 1] if not u["twoPass"]]
        n_high = n_low = 0
        facts = {}
        for u in bad:
            product = by_id.get(u["damperId"])
            high, low = _product_over_sides(product, excluded) if product else (False, False)
            if high:
                n_high += 1
            if low:
                n_low += 1
            facts[u["damperId"]] = [(f"{seg['first']} 至 {seg['last']}，全电全速不合格", [])]
        out.append({
            "first": seg["first"],
            "last": seg["last"],
            "k": seg["k"],
            "length": seg["length"],
            "n_high": n_high,
            "n_low": n_low,
            "facts": facts,
        })
    return out


def _unit_max_percent(facts):
    import re
    ratios = []
    for _summary, details in facts or ():
        for line in details or ():
            match = re.search(r"（([0-9.]+)%）", str(line))
            if match:
                ratios.append(float(match.group(1)))
    return max(ratios) if ratios else 0.0


def _average(values):
    return sum(values) / len(values) if values else 0.0


def _range_band_summary(subset):
    count = len(subset)
    if not count:
        return '<p class="advice-section-summary">本次报告内没有发现</p>'
    maxes = [_unit_max_percent(facts) for facts in subset.values()]
    points = [_point_count(facts) for facts in subset.values()]
    return (
        f'<p class="advice-section-summary">涉及序列号 <span class="advice-count">{count} 只</span>；'
        f"各只最大幅度平均 {_average(maxes):.1f}%；"
        f'各只超差点数平均 <span class="advice-count">{_average(points):.1f} 个</span>。</p>'
    )


def _details_block(inner, count):
    if not count:
        return ""
    return f'<details class="advice-details"><summary>查看明细（<span class="advice-count">{count} 只</span>）</summary>{inner}</details>'


def _point_count(facts):
    """Display sort key: all out-of-tolerance points (n in n/36). Eligibility is unchanged."""
    for _summary, details in facts or ():
        if details:
            return len(details)
    import re
    text = "；".join(str(summary) for summary, _details in (facts or ()))
    match = re.search(r"超差\s*(\d+)/36", text)
    return int(match.group(1)) if match else 0


def _ordered_group_items(group, sort_by_points=False):
    items = list((group or {}).items())
    if sort_by_points:
        items.sort(key=lambda item: (-_point_count(item[1]), str(item[0])))
    return items


def _table(group, sort_by_points=False):
    parts = [
        '<table class="summary-table advice-followup-table">'
        '<thead><tr><th>序列号</th><th class="summary-cell">超差总结</th></tr></thead><tbody>'
    ]
    for sn, facts in _ordered_group_items(group, sort_by_points):
        tooltip = escape("\n".join(line for _, details in facts for line in details))
        summary = escape("；".join(dict.fromkeys(s for s, _ in facts)))
        parts.append(
            f'<tr><td class="serial-cell" title="{tooltip}">{escape(sn)}</td>'
            f'<td class="summary-cell" title="{tooltip}">{summary}</td></tr>'
        )
    parts.append("</tbody></table>")
    return "".join(parts)


def render_advice(front, rear, meta):
    parts = ['<div class="report-page" id="page-advice"><h2>异常排查和分析建议</h2><h2>需要跟进负责的事项</h2>']
    for data, pos, label in ((front, "front", "前减"), (rear, "rear", "后减")):
        parts.append(f'<section class="quality-block"><h2>{label}</h2>')
        groups = side_rows(data, meta, pos)
        for index, (title, group) in enumerate(zip(TITLES, groups)):
            parts.append(f"<h3>{title}</h3>")
            if index == 2:
                for band, _low, _high in RANGE_BANDS:
                    subset = {sn: facts for sn, facts in group.items() if any(_summary_in_band(summary, band) for summary, _details in facts)}
                    parts.append(f"<h4>{escape(band)}</h4>")
                    parts.append(_range_band_summary(subset))
                    if subset:
                        parts.append(_details_block(_table(subset, sort_by_points=True), len(subset)))
            elif index == 4:
                segments = list_continuous_segments(data, meta, pos)
                if not segments:
                    parts.append("<p>本次报告内没有发现</p>")
                else:
                    parts.append(f'<p class="advice-section-summary">共 <span class="advice-count">{len(segments)} 段</span>连续不良。</p>')
                    for seg in segments:
                        ratio = (100 * seg["k"] / seg["length"]) if seg["length"] else 0
                        parts.append(
                            f'<p class="advice-section-summary">从 {escape(str(seg["first"]))} 到 {escape(str(seg["last"]))}。'
                            f'不良件 <span class="advice-count">{seg["k"]} 只</span>，号段共 <span class="advice-count">{seg["length"]} 只</span>，不良比例 {ratio:.1f}%。'
                            f'偏上 <span class="advice-count">{seg["n_high"]} 个</span>，偏下 <span class="advice-count">{seg["n_low"]} 个</span>。</p>'
                        )
                        if seg["facts"]:
                            parts.append(_details_block(_table(seg["facts"]), len(seg["facts"])))
            elif not group:
                parts.append("<p>本次报告内没有发现</p>")
            else:
                parts.append(f'<p class="advice-section-summary">涉及序列号 <span class="advice-count">{len(group)} 只</span>。</p>')
                parts.append(_details_block(_table(group, sort_by_points=(index == 3)), len(group)))
        for issue in ((meta.get("quality") or {}).get("validity") or {}).get("issues", []):
            ids = [sn for sn in issue.get("serials", []) if serial_position(sn) == pos]
            if len(set(ids)) > 1 and issue.get("missingCurrents"):
                parts.append("<p>同电流段缺测汇总 · " + escape("、".join(issue["missingCurrents"]) + "：" + "、".join(ids)) + "</p>")
        parts.append("</section>")
    parts.append(_FOLLOWUP_COPY_ASSETS)
    return "".join(parts) + "</div>"


_FOLLOWUP_COPY_ASSETS = "\n<style>\n#page-advice .quality-block > h3{margin:18px 0 10px;padding:8px 12px;background:#d7e4ee;border-radius:8px;color:#174f77;font-size:17px;font-weight:800;line-height:1.4}#page-advice .quality-block > h4{margin:12px 0 8px;padding:5px 10px;background:#f1f5f8;border-radius:6px;color:#31546d;font-size:14px;font-weight:700;line-height:1.4}#page-advice .advice-section-summary{margin:0 0 8px;line-height:1.7}#page-advice .advice-count{color:#c01717;font-weight:700}\n#page-advice .advice-details{margin:0 0 14px}\n#page-advice .advice-details > summary{cursor:pointer;color:#174f77;font-weight:700;margin:0 0 8px}\n#page-advice .advice-followup-table .summary-cell{user-select:none;-webkit-user-select:none}\n#page-advice .advice-followup-table .serial-cell{user-select:text;-webkit-user-select:text;cursor:text;white-space:nowrap}\n</style>\n<script>\n(function(){\n  function selectedRows(table, sel){\n    const body=table.tBodies[0];\n    if(!body) return [];\n    return Array.from(body.rows).filter(row=>sel.containsNode(row,true));\n  }\n  function serialsOf(rows){\n    return rows.map(row=>{\n      const cell=row.querySelector('td.serial-cell');\n      return cell?cell.textContent.trim():'';\n    }).filter(Boolean);\n  }\n  function onlySerialCell(rows, sel){\n    if(rows.length!==1) return false;\n    const serial=rows[0].querySelector('td.serial-cell');\n    const summary=rows[0].querySelector('td.summary-cell');\n    if(!serial||!sel.containsNode(serial,true)) return false;\n    if(summary&&sel.containsNode(summary,true)) return false;\n    return true;\n  }\n  document.querySelectorAll('#page-advice table.advice-followup-table').forEach(table=>{\n    table.addEventListener('copy', ev=>{\n      const sel=window.getSelection();\n      if(!sel||sel.isCollapsed) return;\n      const rows=selectedRows(table, sel);\n      if(!rows.length) return;\n      if(onlySerialCell(rows, sel)) return;\n      ev.preventDefault();\n      ev.clipboardData.setData('text/plain', serialsOf(rows).join('\\n'));\n    });\n  });\n})();\n</script>\n"
