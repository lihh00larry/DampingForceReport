from pathlib import Path
import argparse
import json
import re
import sys
from datetime import datetime

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))
from product_catalog import load_catalog, project_for_serial  # noqa: E402
from point_contribution import build_contribution_bundle  # noqa: E402
from quality_advice import render_advice
from data_validity import summarize_similar_validity_items  # noqa: E402
from drawing_codes import (  # noqa: E402
    FRONT_LEFT_PREFIXES,
    FRONT_RIGHT_PREFIXES,
    REAR_LEFT_PREFIXES,
    REAR_RIGHT_PREFIXES,
    drawing_no_from_serial,
    format_pass_rate,
    match_serial_prefixes,
)
load_catalog()

parser = argparse.ArgumentParser(description='Package front and rear reports into combined template.')
parser.add_argument('--front-html', type=Path, required=False)
parser.add_argument('--rear-html', type=Path, required=False)
parser.add_argument('--front-data', type=Path, required=True)
parser.add_argument('--rear-data', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--variant', choices=['report1', 'report2', 'standard', 'tune'], default='standard')
parser.add_argument('--title', default='')
parser.add_argument('--subtitle', default='')
parser.add_argument('--meta-json', type=Path, help='Optional JSON with device/retest/batch chart data')
parser.add_argument('--tune-output', type=Path, help='Also write the tune report in this same process')
parser.add_argument('--tune-title', default='')
parser.add_argument('--tune-subtitle', default='')
parser.add_argument('--tune-front-html', type=Path, required=False)
parser.add_argument('--tune-rear-html', type=Path, required=False)
args = parser.parse_args()
if args.variant in ('report2', 'tune'):
    args.variant = 'tune'
else:
    args.variant = 'standard'
OUTPUT = args.output.resolve()
def _safe_name(name: str) -> str:
    for ch in '<>:"/\\|?*':
        name = name.replace(ch, '-')
    return name.strip(' .') or 'report'
if OUTPUT.name != _safe_name(OUTPUT.name):
    OUTPUT = OUTPUT.with_name(_safe_name(OUTPUT.name))
OUTPUT.parent.mkdir(parents=True, exist_ok=True)
def _read_optional_html(path):
    return path.resolve().read_text(encoding='utf-8') if path and Path(path).exists() else ''
FRONT = _read_optional_html(args.front_html)
REAR = _read_optional_html(args.rear_html)
FRONT_SOURCE = FRONT
REAR_SOURCE = REAR
FRONT_DATA = json.loads(args.front_data.resolve().read_text(encoding='utf-8'))
REAR_DATA = json.loads(args.rear_data.resolve().read_text(encoding='utf-8'))
META = json.loads(args.meta_json.read_text(encoding='utf-8')) if args.meta_json and args.meta_json.is_file() else {}
META_EMBED = META

def expand_advice_measurements(meta):
    tables = (meta or {}).get('adviceBandTables') or []
    rows = (meta or {}).get('adviceMeasurements') or []
    if not tables:
        return rows
    expanded = []
    for row in rows:
        if row.get('bands'):
            expanded.append(row)
            continue
        item = dict(row)
        index = item.get('bandId')
        if isinstance(index, int) and 0 <= index < len(tables):
            item['bands'] = tables[index]
        expanded.append(item)
    return expanded

if META.get('adviceBandTables'):
    META_WORK = dict(META)
    META_WORK['adviceMeasurements'] = expand_advice_measurements(META)
else:
    META_WORK = META
# Python consumers need per-row bands; the HTML embed keeps the compact tables.
META = META_WORK

def serial_date(value: str):
    match = re.search(r'DZN01(\d{6})', value)
    if not match:
        return None
    try:
        return datetime.strptime('20' + match.group(1), '%Y%m%d')
    except ValueError:
        return None

all_dates = [serial_date(p['damperId']) for data in (FRONT_DATA, REAR_DATA) for p in data['products']]
all_dates = [value for value in all_dates if value is not None]
batch_date = min(all_dates).strftime('%m-%d').lstrip('0').replace('-0', '-') if all_dates else '日期未识别'

def _esc_text(value: str) -> str:
    return (value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _products_in(data, prefixes=None):
    return [p for p in (data or {}).get("products") or [] if match_serial_prefixes(p.get("damperId"), prefixes)]


def _result_from_products(label, products):
    total = len(products)
    if not total:
        return {"label": label, "total": 0, "two": 0, "two_rate": None, "full": 0, "full_rate": None}
    two = sum(bool(p.get("twoCurrentTwoSpeedPass")) for p in products)
    full = sum(bool(p.get("fullCurrentFullSpeedPass")) for p in products)
    return {
        "label": label,
        "total": total,
        "two": two,
        "two_rate": two / total * 100,
        "full": full,
        "full_rate": full / total * 100,
    }


def result_row(label, data, prefixes=None):
    return _result_from_products(label, _products_in(data, prefixes))


def _drawing_sort_key(drawing):
    text = str(drawing or "").upper()
    left = list(FRONT_LEFT_PREFIXES) + list(REAR_LEFT_PREFIXES)
    right = list(FRONT_RIGHT_PREFIXES) + list(REAR_RIGHT_PREFIXES)
    if any(text.startswith(str(prefix).upper()) for prefix in left):
        group = 0
    elif any(text.startswith(str(prefix).upper()) for prefix in right):
        group = 1
    else:
        group = 2
    return (group, text)


def drawings_from_products(products):
    found = []
    seen = set()
    for item in products:
        drawing = drawing_no_from_serial(item.get("damperId"))
        if not drawing or drawing in seen:
            continue
        seen.add(drawing)
        found.append(drawing)
    found.sort(key=_drawing_sort_key)
    return found


def range_label_for(label, data, prefixes=None):
    drawings = drawings_from_products(_products_in(data, prefixes))
    if not drawings:
        return label
    return label + " " + "、".join(drawings)


front_result = result_row('前减', FRONT_DATA)
rear_result = result_row('后减', REAR_DATA)
front_left = result_row('前左', FRONT_DATA, FRONT_LEFT_PREFIXES)
front_right = result_row('前右', FRONT_DATA, FRONT_RIGHT_PREFIXES)
rear_left = result_row('后左', REAR_DATA, REAR_LEFT_PREFIXES)
rear_right = result_row('后右', REAR_DATA, REAR_RIGHT_PREFIXES)
summary_rows = [front_result, rear_result, front_left, front_right, rear_left, rear_right]
total_n = front_result['total'] + rear_result['total']
total_two = front_result['two'] + rear_result['two']
total_full = front_result['full'] + rear_result['full']
total_row = {
    'label': '前后减合计',
    'total': total_n,
    'two': total_two,
    'two_rate': (total_two / total_n * 100) if total_n else None,
    'full': total_full,
    'full_rate': (total_full / total_n * 100) if total_n else None,
}
def fmt_summary_row(row, extra=''):
    cls = f' class="{extra}"' if extra else ''
    return (
        f'<tr{cls}><th scope="row">{row["label"]}</th>'
        f'<td>{row["total"]}</td><td>{row["two"]}</td>'
        f'<td>{format_pass_rate(row["two_rate"])}</td><td>{row["full"]}</td>'
        f'<td>{format_pass_rate(row["full_rate"])}</td></tr>'
    )

summary_table_rows = ''.join(fmt_summary_row(r) for r in summary_rows) + fmt_summary_row(total_row, 'total-row')

def fmt_split_row(row, extra=''):
    cls = f' class="{extra}"' if extra else ''
    if not row['total']:
        two_cell = '<td>-</td>'
        full_cell = '<td>-</td>'
    else:
        two_cell = f'<td>{format_pass_rate(row["two_rate"])}<div class="n">{row["two"]}/{row["total"]}</div></td>'
        full_cell = f'<td>{format_pass_rate(row["full_rate"])}<div class="n">{row["full"]}/{row["total"]}</div></td>'
    title = _esc_text(row.get("range_label") or row["label"])
    return f'<tr{cls}><th scope="row">{title}</th><td>{row["total"]}</td>{two_cell}{full_cell}</tr>'

_split_head = (
    '<thead><tr><th>产品范围</th><th>样本数</th>'
    '<th>两电两速</th><th>全电全速</th></tr></thead>'
)
def _combine_result(label, *rows):
    total = sum(int(row['total'] or 0) for row in rows)
    two = sum(int(row['two'] or 0) for row in rows)
    full = sum(int(row['full'] or 0) for row in rows)
    return {
        'label': label,
        'total': total,
        'two': two,
        'two_rate': (two / total * 100) if total else None,
        'full': full,
        'full_rate': (full / total * 100) if total else None,
    }


front_total = _combine_result('前减合计', front_left, front_right)
rear_total = _combine_result('后减合计', rear_left, rear_right)
pass_table_all = _split_head + '<tbody>' + fmt_split_row(front_result) + fmt_split_row(rear_result) + fmt_split_row(total_row, 'total-row') + '</tbody>'
pass_table_front = _split_head + '<tbody>' + fmt_split_row(front_left) + fmt_split_row(front_right) + fmt_split_row(front_total, 'total-row') + '</tbody>'
pass_table_rear = _split_head + '<tbody>' + fmt_split_row(rear_left) + fmt_split_row(rear_right) + fmt_split_row(rear_total, 'total-row') + '</tbody>'

# Find lowest two-speed side among L/R
side_rows = [front_left, front_right, rear_left, rear_right]
lowest = min((r for r in side_rows if r['total'] and r['two_rate'] is not None), key=lambda r: r['two_rate'], default=None)
lowest_note = f"{lowest['label']}两电两速 {lowest['two_rate']:.2f}%，是最低的一侧。" if lowest else ''

pass_stats_section = f"""  <section class="fold-block" id="passFold">
  <div class="fold-head">
    <h2 id="passFoldTitle">合格率统计</h2>
    <button type="button" class="fold-toggle" aria-expanded="true" aria-controls="passFoldBody">折叠</button>
  </div>
  <div class="fold-body" id="passFoldBody">
  <p class="muted">按前减 / 后减及左右分列。无样本写「-」，不写 0%。纳入门槛<a class="note-ref" href="#note-1" data-go-notes="1">[1]</a>。合格率=合格只数/样本总数<a class="note-ref" href="#note-2" data-go-notes="2">[2]</a>。</p>
  <div class="device-chart-row pass-split">
    <div class="device-chart-col">
      <p class="chart-heading">前减 / 后减</p>
      <div class="summary-table-wrap"><table class="summary-table pass-table">{pass_table_all}</table></div>
      <div class="chartbox"><svg id="passChartAll" viewBox="0 0 460 260" role="img" aria-label="前减与后减合格率"></svg></div>
    </div>
    <div class="device-chart-col">
      <p class="chart-heading">前减 · 左 / 右</p>
      <div class="summary-table-wrap"><table class="summary-table pass-table">{pass_table_front}</table></div>
      <div class="chartbox"><svg id="passChartFront" viewBox="0 0 460 260" role="img" aria-label="前左与前右合格率"></svg></div>
    </div>
    <div class="device-chart-col">
      <p class="chart-heading">后减 · 左 / 右</p>
      <div class="summary-table-wrap"><table class="summary-table pass-table">{pass_table_rear}</table></div>
      <div class="chartbox"><svg id="passChartRear" viewBox="0 0 460 260" role="img" aria-label="后左与后右合格率"></svg></div>
    </div>
  </div>
  <p class="lowest-note" id="lowestNote">{lowest_note}</p>
  </div>
  </section>
"""


if args.title:
    report_title = args.title
else:
    report_title = f'{batch_date}批次产品阻尼力分析（前减 {FRONT_DATA["scope"]["productCount"]} 只，后减 {REAR_DATA["scope"]["productCount"]} 只）'

if args.subtitle:
    report_subtitle = args.subtitle
elif args.variant == 'tune':
    report_subtitle = '调教版'
else:
    report_subtitle = ''

chart_rows_json = json.dumps(summary_rows, ensure_ascii=False)
meta_json = json.dumps(META_EMBED, ensure_ascii=False).replace("<", "\\u003c")

def _esc(value: str) -> str:
    return (value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

_policy = META.get("lineFirstPolicy") or {}
_banner = _policy.get("banner") or (
    "注意：产线示工机产品序列号与托盘 RFID 绑定存在问题，同一序列号的重复测量值不可信，"
    "产线数据按会话首测择优结果判定。"
)
_overall = _policy.get("overallRule") or "总体合格率：有思齐数据的以思齐最好一次为准，仅有产线数据的按产线会话择优结果判定。"
_banner_body = _banner[3:] if _banner.startswith("注意：") else _banner

def _policy_has_line_repeats(policy):
    policy = policy or {}
    def _as_int(value):
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0
    serials = _as_int(policy.get("serials"))
    dropped = _as_int(policy.get("droppedRows"))
    if serials > 0 or dropped > 0:
        return True
    banner = str(policy.get("banner") or "")
    match = re.search(r"本批涉及\s*(\d+)\s*只.*?舍弃重复记录\s*(\d+)\s*条", banner)
    if match:
        return int(match.group(1)) > 0 or int(match.group(2)) > 0
    return False


policy_banner_html = ""
if _policy_has_line_repeats(_policy):
    policy_banner_html = (
        '<aside class="policy-banner" id="linePolicyBanner" role="note">'
        f'<p><strong>注意：</strong>{_esc(_banner_body)}'
        f'<a class="note-ref" href="#note-3" data-go-notes="3">[3]</a></p>'
        '</aside>'
    )

def _dash(value, paired):
    if not paired or value is None:
        return "-"
    return str(value)

_retest = META.get("retest") or {}
_retest_rows_html = []
for _pos in _retest.get("positions") or []:
    _views = list(_pos.get("views") or [])
    if not _views and (_pos.get("full") or _pos.get("two")):
        _views = [{"title": _pos.get("position"), "paired": _pos.get("paired"), "full": _pos.get("full"), "two": _pos.get("two")}]
    for _view in _views:
        _paired = int(_view.get("paired") or 0)
        _label = _view.get("title") or _pos.get("position") or ""
        for _crit, _key in (("全电全速", "full"), ("两电两速", "two")):
            _b = _view.get(_key) or {}
            _retest_rows_html.append(
                "<tr>"
                f"<th>{_esc(str(_label))}</th>"
                f"<td>{_esc(_crit)}</td>"
                f"<td>{_paired if _paired else '-'}</td>"
                f"<td>{_esc(_dash(_b.get('bothPass'), _paired))}</td>"
                f"<td>{_esc(_dash(_b.get('bothFail'), _paired))}</td>"
                f"<td>{_esc(_dash(_b.get('lineFailSiqiPass'), _paired))}</td>"
                f"<td>{_esc(_dash(_b.get('linePassSiqiFail'), _paired))}</td>"
                "</tr>"
            )
_retest_body = "".join(_retest_rows_html) or '<tr><td colspan="7">-</td></tr>'
retest_section_html = (
    '<section id="retestSection">'
    "<h2>复测（产线初测与思齐复测）</h2>"
    f'<p class="retest-conclusion" id="retestConclusion">{_esc(_retest.get("conclusion") or "")}</p>'
    f'<p class="muted" id="retestNote">{_esc(_retest.get("note") or "配对规则：产线各会话取首测后择优，思齐取最好一次。仅统计两边都能按正式口径判定的共同产品。没有样本时写「-」。")}</p>'
    '<div class="summary-table-wrap"><table class="summary-table" id="retestTable">'
    "<thead><tr><th>产品</th><th>判定口径</th><th>配对数</th><th>两边都合格</th><th>两边都不合格</th><th>产线不合格、思齐合格</th><th>产线合格、思齐不合格</th></tr></thead>"
    f"<tbody>{_retest_body}</tbody></table></div>"
    "</section>"
)


TEAL = "#1A7A72"
RED = "#C45B55"


def _flow_pct(n, total):
    if not total:
        return "-"
    return f"{n / total * 100:.1f}%"


def line_siqi_flow_svg(block, width=620, height=360, left_title="产线", left_sub="第一次测量", right_title="思齐", right_sub="最好一次"):
    """Sankey for one 口径. Labels: 合格内/不合格内, 全占比. Display only."""
    d = block or {}
    if "bothPass" not in d and (d.get("full") or d.get("two")):
        d = d.get("two") or d.get("full") or {}
    paired = int((block or {}).get("paired") or d.get("paired") or 0)

    def _n(key):
        value = d.get(key)
        if value is None or not paired:
            return 0
        return int(value)

    bp, bf, lfsp, lpsf = _n("bothPass"), _n("bothFail"), _n("lineFailSiqiPass"), _n("linePassSiqiFail")
    left_pass, left_fail = bp + lpsf, bf + lfsp
    right_pass, right_fail = bp + lfsp, bf + lpsf
    if paired <= 0 or (bp + bf + lfsp + lpsf) <= 0:
        return ""

    pad_t, pad_b = 36, 16
    pad_l, pad_r = 118, 118
    bar_w = 18
    gap = 26
    x0 = pad_l
    x1 = width - pad_r - bar_w
    usable = height - pad_t - pad_b - gap
    scale = usable / paired

    def h(n):
        return n * scale

    ly_pass = pad_t
    ly_fail = pad_t + h(left_pass) + gap
    ry_pass = pad_t
    ry_fail = pad_t + h(right_pass) + gap

    l_bp_y = ly_pass
    l_lpsf_y = ly_pass + h(bp)
    l_lfsp_y = ly_fail
    l_bf_y = ly_fail + h(lfsp)

    r_bp_y = ry_pass
    r_lfsp_y = ry_pass + h(bp)
    r_lpsf_y = ry_fail
    r_bf_y = ry_fail + h(lpsf)

    def flow_path(y_l, n, y_r):
        mid = (x0 + bar_w + x1) / 2
        hh = h(n)
        if hh < 0.8:
            return ""
        return (
            f"M{x0 + bar_w:.2f},{y_l:.2f} "
            f"C{mid:.2f},{y_l:.2f} {mid:.2f},{y_r:.2f} {x1:.2f},{y_r:.2f} "
            f"L{x1:.2f},{y_r + hh:.2f} "
            f"C{mid:.2f},{y_r + hh:.2f} {mid:.2f},{y_l + hh:.2f} {x0 + bar_w:.2f},{y_l + hh:.2f} Z"
        )

    flows_spec = [
        (l_bp_y, bp, r_bp_y, "#1A7A72", 0.38, left_pass, "合格内"),
        (l_lfsp_y, lfsp, r_lfsp_y, "#2F6F9E", 0.36, left_fail, "不合格内"),
        (l_lpsf_y, lpsf, r_lpsf_y, "#B5792A", 0.38, left_pass, "合格内"),
        (l_bf_y, bf, r_bf_y, "#C45B55", 0.34, left_fail, "不合格内"),
    ]

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img">'
    ]
    parts.append(
        f'<text x="{x0 + bar_w / 2:.1f}" y="16" text-anchor="middle" font-size="12" font-weight="700" fill="#174F77">{_esc(left_title)}</text>'
    )
    parts.append(
        f'<text x="{x0 + bar_w / 2:.1f}" y="30" text-anchor="middle" font-size="10" fill="#617487">{_esc(left_sub)}</text>'
    )
    parts.append(
        f'<text x="{x1 + bar_w / 2:.1f}" y="16" text-anchor="middle" font-size="12" font-weight="700" fill="#174F77">{_esc(right_title)}</text>'
    )
    parts.append(
        f'<text x="{x1 + bar_w / 2:.1f}" y="30" text-anchor="middle" font-size="10" fill="#617487">{_esc(right_sub)}</text>'
    )

    for y_l, n, y_r, color, op, _side_n, _side_name in flows_spec:
        path = flow_path(y_l, n, y_r)
        if path:
            parts.append(f'<path d="{path}" fill="{color}" fill-opacity="{op}"/>')

    def bar(x, y, hh, color):
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w}" height="{max(hh, 0):.1f}" rx="3" fill="{color}"/>'

    if left_pass:
        parts.append(bar(x0, ly_pass, h(left_pass), TEAL))
    if left_fail:
        parts.append(bar(x0, ly_fail, h(left_fail), RED))
    if right_pass:
        parts.append(bar(x1, ry_pass, h(right_pass), TEAL))
    if right_fail:
        parts.append(bar(x1, ry_fail, h(right_fail), RED))

    def side_label(x, y, hh, title, count, total, anchor, color):
        if not total or hh <= 0:
            return ""
        cy = y + hh / 2
        return (
            f'<text x="{x:.1f}" y="{cy - 6:.1f}" text-anchor="{anchor}" font-size="12" font-weight="700" fill="{color}">{title}</text>'
            f'<text x="{x:.1f}" y="{cy + 10:.1f}" text-anchor="{anchor}" font-size="12" fill="#3E5568">{count} · {_flow_pct(count, total)}</text>'
        )

    parts.append(side_label(x0 - 10, ly_pass, h(left_pass), "合格", left_pass, paired, "end", TEAL))
    parts.append(side_label(x0 - 10, ly_fail, h(left_fail), "不合格", left_fail, paired, "end", RED))
    parts.append(side_label(x1 + bar_w + 10, ry_pass, h(right_pass), "合格", right_pass, paired, "start", TEAL))
    parts.append(side_label(x1 + bar_w + 10, ry_fail, h(right_fail), "不合格", right_fail, paired, "start", RED))

    label_x = x0 + bar_w + 10
    halo = 'fill="#163041" stroke="#F7FAFC" stroke-width="3" paint-order="stroke"'
    pending = []
    for y_l, n, _y_r, _color, _op, side_n, side_name in flows_spec:
        if not n:
            continue
        hh = h(n)
        mode = 3 if hh >= 70 else 2
        if mode == 3:
            top, bot = -24, 22
        else:
            top, bot = -16, 16
        pending.append({
            "cy": y_l + hh / 2,
            "n": n,
            "of_side": _flow_pct(n, side_n),
            "of_all": _flow_pct(n, paired),
            "side_name": side_name,
            "mode": mode,
            "top": top,
            "bot": bot,
        })
    pending.sort(key=lambda item: item["cy"])
    gap_min = 8
    for i in range(1, len(pending)):
        prev, cur = pending[i - 1], pending[i]
        need = prev["cy"] + prev["bot"] + gap_min - (cur["cy"] + cur["top"])
        if need > 0:
            cur["cy"] += need
    limit = height - 6
    overflow = pending[-1]["cy"] + pending[-1]["bot"] - limit if pending else 0
    if overflow > 0:
        first_room = (pending[0]["cy"] + pending[0]["top"]) - (pad_t + 4)
        shift = min(overflow, max(0, first_room))
        for item in pending:
            item["cy"] -= shift
    for item in pending:
        cy, mode = item["cy"], item["mode"]
        if mode == 3:
            parts.append(
                f'<text x="{label_x:.1f}" y="{cy - 12:.1f}" text-anchor="start" font-size="13" font-weight="700" {halo}>{item["n"]}</text>'
                f'<text x="{label_x:.1f}" y="{cy + 4:.1f}" text-anchor="start" font-size="11" font-weight="600" {halo}>{item["of_side"]} {item["side_name"]}</text>'
                f'<text x="{label_x:.1f}" y="{cy + 18:.1f}" text-anchor="start" font-size="11" font-weight="600" {halo}>{item["of_all"]} 全占比</text>'
            )
        else:
            parts.append(
                f'<text x="{label_x:.1f}" y="{cy - 5:.1f}" text-anchor="start" font-size="13" font-weight="700" {halo}>{item["n"]}</text>'
                f'<text x="{label_x:.1f}" y="{cy + 11:.1f}" text-anchor="start" font-size="10.5" font-weight="600" {halo}>{item["of_side"]} {item["side_name"]} · {item["of_all"]} 全占比</text>'
            )

    parts.append("</svg>")
    return "".join(parts)


def _flow_legend_html(view=None):
    view = view or {}
    fail_pass = view.get("failPassLabel") or "产线不合格、思齐合格"
    pass_fail = view.get("passFailLabel") or "产线合格、思齐不合格"
    return (
        '<ul class="flow-legend" aria-label="四条流动说明">'
        '<li><i style="background:#1A7A72"></i>两边都合格</li>'
        f'<li><i style="background:#2F6F9E"></i>{_esc(fail_pass)}</li>'
        f'<li><i style="background:#B5792A"></i>{_esc(pass_fail)}</li>'
        '<li><i style="background:#C45B55"></i>两边都不合格</li>'
        "</ul>"
    )


def _flow_count_block(view, field):
    data = dict(view.get(field) or {})
    data["paired"] = int(view.get("paired") or data.get("paired") or 0)
    return data


def _flow_card(title, paired, svg, view=None, caliber=""):
    if not paired or not svg:
        return ""
    paired_text = str(paired)
    sub = f"{caliber} · 配对数 {paired_text}" if caliber else f"配对数 {paired_text}"
    return (
        f'<article class="flow-chart"><header class="flow-chart-head"><h3>{_esc(title)}</h3>'
        f"<p>{_esc(sub)}</p></header>{svg}{_flow_legend_html(view)}</article>"
    )


def _composition_card(position, composition):
    """Stacked sample-composition bar; omit empty kinds; no meter bars."""
    labels = ("只有产线", "两边都有", "只有思齐")
    colors = ("#3F5D73", "#173E5D", "#7A5640")
    classes = ("seg-line", "seg-both", "seg-siqi")
    values = [int(n or 0) for n in (composition or [])[:3]]
    while len(values) < 3:
        values.append(0)
    items = [
        (label, n, color, cls)
        for label, n, color, cls in zip(labels, values, colors, classes)
        if n
    ]
    if not items:
        return ""
    total = sum(values)
    lead = f"{position} {total} 只：" + "，".join(f"{label} {n}" for label, n, _color, _cls in items) + "。"
    segs = []
    legs = []
    for label, n, color, cls in items:
        pct = f"{(100.0 * n / total):.1f}%" if total else "0%"
        narrow = (100.0 * n / total) < 18 if total else True
        narrow_cls = " seg-narrow" if narrow else ""
        inner = "" if narrow else (
            f'<span class="seg-name">{_esc(label)}</span>'
            f'<span class="seg-num">{n}</span>'
        )
        callout = (
            f'<span class="seg-callout">{_esc(label)} {n}</span>' if narrow else ""
        )
        segs.append(
            f'<div class="composition-col{narrow_cls}" style="flex:{n} 1 0">'
            f"{callout}"
            f'<div class="composition-seg {cls}" style="background:{color}">{inner}</div></div>'
        )
        legs.append(
            '<li><i style="background:' + color + '"></i><div class="leg-main">'
            f'<span class="leg-name">{_esc(label)}</span>'
            f'<span class="leg-nums"><span class="leg-num">{n}</span>'
            f'<span class="leg-pct">{pct}</span></span></div></li>'
        )
    return (
        '<article class="flow-chart composition-card">'
        f'<header class="flow-chart-head"><h3>样本构成 · {_esc(position)}</h3>'
        f"<p>合计 {total} 只</p></header>"
        '<div class="composition-body">'
        f'<p class="composition-lead">{_esc(lead)}</p>'
        f'<div class="composition-track" role="img" aria-label="{_esc(lead)}">{"".join(segs)}</div>'
        f'<ul class="composition-legend" aria-label="样本来源图例">{"".join(legs)}</ul>'
        "</div></article>"
    )


def render_product_retest_html(retest):
    """Build 产品复测 charts: sankey first, then composition; empty side has no empty chart."""
    retest = retest or {}
    parts = []
    for pos in retest.get("positions") or []:
        label = pos.get("position") or ""
        views = [view for view in (pos.get("views") or []) if int(view.get("paired") or 0) > 0]
        if not views:
            parts.append(f'<p class="muted">{_esc(label)}无复测数据</p>')
            continue
        for view in views:
            cards = []
            for field, caliber in (("two", "两电两速"), ("full", "全电全速（对照）")):
                block = _flow_count_block(view, field)
                svg = line_siqi_flow_svg(
                    block,
                    left_title=view.get("leftLabel") or "产线",
                    left_sub=view.get("leftSub") or "第一次测量",
                    right_title=view.get("rightLabel") or "思齐",
                    right_sub=view.get("rightSub") or "最好一次",
                )
                title = f'{view.get("title") or pos.get("position") or ""} · {caliber}'
                cards.append(_flow_card(title, block["paired"], svg, view, caliber))
            cards = [card for card in cards if card]
            if cards:
                html = "".join(cards).replace("不合格", " NG").replace("合格", " OK")
                parts.append('<div class="flow-view"><div class="flow-grid">' + html + "</div></div>")
        composition = pos.get("composition") or []
        if any(v.get("kind") == "line_vs_siqi" for v in views) and any(int(n or 0) for n in composition):
            card = _composition_card(label, composition)
            if card:
                parts.append('<div class="composition-grid">' + card + "</div>")
    if not parts:
        return '<p class="muted">无复测数据</p>'
    return "".join(parts)



def _flow_pos(label):
    for pos in _retest.get("positions") or []:
        if pos.get("position") == label:
            return pos
    return {"position": label, "paired": 0, "full": {}}


_product_retest_html = render_product_retest_html(_retest)

has_front = int((FRONT_DATA.get('scope') or {}).get('productCount') or 0) > 0
has_rear = int((REAR_DATA.get('scope') or {}).get('productCount') or 0) > 0
has_siqi = bool(META.get('hasSiqi')) if 'hasSiqi' in META else any(
    '思齐' in str((row or {}).get('device') or '') or (
        str((row or {}).get('device') or '') and not str((row or {}).get('device') or '').startswith('产线')
    )
    for row in (META.get('devices') or [])
)
front_side_attr = 'front|' + ','.join(FRONT_LEFT_PREFIXES)
rear_side_attr = 'rear|' + ','.join(REAR_LEFT_PREFIXES)
front_right_attr = 'front|' + ','.join(FRONT_RIGHT_PREFIXES)
rear_right_attr = 'rear|' + ','.join(REAR_RIGHT_PREFIXES)
default_view = 'rear' if has_rear else 'front'
siqi_sentence = '本批无思齐样品。' if not has_siqi else ''
product_retest_section_html = (
    '<section class="diff-section" id="productRetestFold">'
    '<h2 id="productRetestTitle">1. 产品复测</h2>'
    f'<p class="section-conclusion" id="retestConclusion">{_esc((_retest or {}).get("conclusion") or "")}</p>'
    f'<p class="muted" id="retestNote">产品复测展示<a class="note-ref" href="#note-4" data-go-notes="4">[4]</a></p>'
    f'<div class="section-charts" id="productRetestBody">{_product_retest_html}</div>'
    '<div class="fold-block data-fold is-collapsed" id="retestDataFold">'
    '<div class="fold-head"><h3>数据</h3>'
    '<button type="button" class="fold-toggle" aria-expanded="false" aria-controls="retestTableWrap">展开</button></div>'
    '<div class="fold-body" id="retestTableWrap">'
    '<div class="summary-table-wrap"><table class="summary-table" id="retestTable">'
    "<thead><tr><th>产品</th><th>判定口径</th><th>配对数</th><th>两边都合格</th><th>两边都不合格</th><th>产线不合格、思齐合格</th><th>产线合格、思齐不合格</th></tr></thead>"
    f"<tbody>{_retest_body}</tbody></table></div>"
    '</div></div></section>'
)


def _note_items():
    return [
        ("1", "纳入门槛", "产品纳入最低门槛为两电两速 8 点齐全：0.03A 与 1.9A、复原与压缩、速度 0.131 与 0.524，须同时有有效测值和对应有效上下限。只缺 1.1A 的应纳入；纳入后仍按原公差判定，不等于直接合格。未达到 8 点的不纳入。"),
        ("2", "官方合格率", "两电两速、全电全速（及若展示的两电全速对照）按合格只数／样本总数出率。样本总数为已纳入只数。数据不完整不计合格，仍留在分母，也不记入不合格只数；有不完整时仍出百分比。无样本写「-」。"),
        ("3", "判定与配对", "产线按会话首测择优结果判定；有思齐数据时以思齐最好一次为准，仅有产线数据时按产线会话首测择优结果。配对按去掉冒号后的序列号进行。"),
        ("4", "产品复测", "有产线+思齐时，产线按会话首测择优、思齐按最好一次对照；仅有两组及以上思齐时，按第一次与后续最好一次对照。两类对照分开计数，不混计。不改变第一页正式合格判定。"),
        ("5", "11904 N 出图门槛", "力值绝对值超过 11904 N 不是新的合格线。点仍可入图，横纵轴锁定，保留数据异常清单，不拦整表，不改合格判定。"),
        ("6", "口径名称", "两电两速：0.03A 与 1.9A 的 0.131、0.524 m/s 共 8 点。两电全速：0.03A 与 1.9A 全部速度共 24 点。全电全速：三电流全部速度共 36 点。1.1A 没有两电两速判定。"),
        ("7", "连续段批量风险", "统计口径仍按两电两速、与页上总合格率同一套判定，按产线选中测量时间排序；前减、后减分开。该口径保留在本说明中，报告正文不再展示该节该表。"),
    ]


def render_notes_page() -> str:
    items = "".join(
        f'<section class="note-item" id="note-{num}"><h3>[{num}] {title}</h3><p>{_esc(body)}</p></section>'
        for num, title, body in _note_items()
    )
    return (
        '<div class="report-page" id="page-notes">'
        '<section class="page-intro"><h2>说明</h2>'
        "<p>口径、配对与产品复测等规则集中在本页。正文只保留结论和必要短句，点击编号可回到对应条目。</p></section>"
        f"{items}</div>"
    )


def render_force_anomaly_body(anomalies) -> str:
    anomalies = list(anomalies or [])
    if not anomalies:
        return ""
    n = len(anomalies)
    rows = []
    for item in anomalies:
        rows.append(
            "<tr>"
            f"<td>{_esc(str(item.get('drawing') or ''))}</td>"
            f"<td>{_esc(str(item.get('serial') or ''))}</td>"
            f"<td>{_esc(str(item.get('device') or item.get('sourceFile') or ''))}</td>"
            f"<td>{_esc(str(item.get('current') or ''))}</td>"
            f"<td>{_esc(str(item.get('speed') or ''))}</td>"
            f"<td>{_esc(str(item.get('direction') or ''))}</td>"
            f"<td>{_esc(str(item.get('value') or ''))}</td>"
            "</tr>"
        )
    return (
        '<section class="batch-conclusion force-anomaly-body" id="forceAnomalyBody">'
        f'<p class="lead">{n}个点绝对值超过 11904 N，仍可入图，横纵轴已锁定，不拦整表，不改合格判定。'
        '<a class="note-ref" href="#note-5" data-go-notes="5">[5]</a></p>'
        '<h3>数据异常清单</h3>'
        '<div class="summary-table-wrap"><table class="summary-table">'
        "<thead><tr><th>图号</th><th>序列号</th><th>机台/来源</th><th>电流</th><th>速度</th><th>方向</th><th>数值</th></tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table></div></section>'
    )



def _rate_sentence(row):
    if not row.get("total"):
        return f'{row["label"]}本批无样本'
    return (
        f'{row["label"]}{row["total"]}只，两电两速合格'
        f'{row["two"]}只（{format_pass_rate(row["two_rate"])}），全电全速合格'
        f'{row["full"]}只（{format_pass_rate(row["full_rate"])}）'
    )


def _unit_times_for(damper_id, unit_times):
    unit_times = unit_times or {}
    if damper_id in unit_times:
        return unit_times.get(damper_id) or {}
    raw = str(damper_id or "")
    for key in (raw.replace(":", ""), raw.upper(), raw.replace(":", "").upper()):
        if key in unit_times:
            return unit_times.get(key) or {}
    return {}


def _source_flags(damper_id, unit_times):
    times = _unit_times_for(damper_id, unit_times)
    line_t = str(times.get("lineFirstTime") or "").strip()
    official_t = str(times.get("officialTime") or "").strip()
    has_line = bool(line_t)
    has_siqi = bool(official_t and official_t != line_t) or bool(official_t and not line_t)
    return has_line, has_siqi


def build_drawing_scope_sentence(front_data, rear_data, meta):
    """本批结论用的项目/图号只数与产线示工、思齐复测覆盖。"""
    unit_times = (meta or {}).get("unitTimes") or {}
    groups = {}
    order = []
    for data in (front_data, rear_data):
        for item in (data or {}).get("products") or []:
            serial = item.get("damperId") or ""
            drawing = drawing_no_from_serial(serial) or "未识别图号"
            project = project_for_serial(serial) or "未识别项目"
            key = (project, drawing)
            if key not in groups:
                groups[key] = {"total": 0, "line": 0, "siqi": 0}
                order.append(key)
            bucket = groups[key]
            bucket["total"] += 1
            has_line, has_siqi = _source_flags(serial, unit_times)
            if has_line:
                bucket["line"] += 1
            if has_siqi:
                bucket["siqi"] += 1
    if not order:
        return ""
    by_project = {}
    project_order = []
    for project, drawing in order:
        if project not in by_project:
            by_project[project] = []
            project_order.append(project)
        if drawing not in by_project[project]:
            by_project[project].append(drawing)
    parts = []
    for project in project_order:
        drawings = by_project[project]  # 先前减、后后减，保持出现顺序
        bits = []
        for i, drawing in enumerate(drawings):
            bucket = groups[(project, drawing)]
            head = f"{project} 项目，{drawing} 图号" if i == 0 else f"{drawing} 图号"
            bits.append(
                f"{head}，{bucket['total']} 个，其中 {bucket['line']} 个有产线示工数据，"
                f"{bucket['siqi']} 个有思齐复测数据"
            )
        parts.append("，".join(bits) + "。")
    return "".join(parts)


DEVICE_RATE_GAP_PP = 5.0


def _machine_no(name):
    match = re.search(r"(\d+)\s*号机", str(name or ""))
    return int(match.group(1)) if match else None


def build_device_diff_text(devices):
    by_product = {}
    for row in devices or []:
        count = int(row.get("count") or 0)
        rate = (row.get("full") or {}).get("rate")
        if not count or rate is None:
            continue
        product = str(row.get("product") or "").strip() or "未标注产品"
        device = str(row.get("device") or "未命名设备").strip() or "未命名设备"
        by_product.setdefault(product, []).append((device, float(rate), count))
    if not by_product:
        return "本批没有足够的可识别设备样本，设备维度显示为“-”。"
    product_order = [name for name in ("前减", "后减") if name in by_product]
    product_order.extend(name for name in by_product if name not in product_order)
    sentences = []
    for product in product_order:
        rows = sorted(
            by_product[product],
            key=lambda item: (_machine_no(item[0]) is None, _machine_no(item[0]) or 0, item[0]),
        )
        rate_by_no = {
            _machine_no(device): (device, rate, count)
            for device, rate, count in rows
            if _machine_no(device)
        }
        stats = "，".join(f"{device}为{rate:.1f}%（样本{count}只）" for device, rate, count in rows)
        one, two = rate_by_no.get(1), rate_by_no.get(2)
        if one and two:
            gap = abs(one[1] - two[1])
            if gap < DEVICE_RATE_GAP_PP:
                lead = f"全电全速测量下，1号机、2号机在{product}上的合格率没有较大差异"
            else:
                lead = f"全电全速测量下，1号机、2号机在{product}上的合格率存在较大差异"
            sentences.append(f"{lead}，{stats}。")
        else:
            names = "、".join(device for device, _rate, _count in rows)
            sentences.append(f"全电全速测量下，{names}在{product}上的合格率：{stats}。")
    return "".join(sentences)


_force_anomalies = ((META.get('quality') or {}).get('forceAnomalies') if isinstance(META, dict) else None) or []
force_anomaly_body_html = render_force_anomaly_body(_force_anomalies)

_scope_sentence = build_drawing_scope_sentence(FRONT_DATA, REAR_DATA, META)
_rate_lead = f"{_rate_sentence(front_result)}；{_rate_sentence(rear_result)}。{siqi_sentence}"
_pass_lead = ((_scope_sentence + _rate_lead) if _scope_sentence else _rate_lead)
pass_conclusion_html = (
    '<section class="batch-conclusion" id="passConclusion">'
    '<p class="kicker">本批结论</p>'
    f'<p class="lead">{_esc(_pass_lead)}</p></section>'
)

_diff_text = build_device_diff_text(META.get("devices") or [])
diff_conclusion_html = (
    '<section class="batch-conclusion" id="diffConclusion">'
    '<p class="kicker">本页结论</p>'
    f'<p class="lead">{_esc(_diff_text)}</p></section>'
)

_quality = META.get("quality") or {}
_validity = _quality.get("validity") or {}
_validity_items = summarize_similar_validity_items(list(_validity.get("issues") or [])) + list(_validity.get("notes") or [])
_validity_overview = "；".join(dict.fromkeys(str(i.get("problem") or "") for i in summarize_similar_validity_items(_validity.get("issues") or [])))
_validity_rows = []
for _item in _validity_items:
    _validity_rows.append(
        '<tr>'
        f'<td>{_esc(str(_item.get("file") or "-"))}</td>'
        f'<td>{_esc(str(_item.get("sheet") or "-"))}</td>'
        f'<td>{_esc(str(_item.get("problem") or "-"))}</td>'
        f'<td>{_esc(str(_item.get("action") or "-"))}</td>'
        '</tr>'
    )
if not _validity_rows:
    _validity_rows.append('<tr><td colspan="4">本批未记录需要单列说明的源表问题。</td></tr>')
_dup = _quality.get("duplicates") or {}
_dup_labels = (("siqiInternal", "思齐内部重复"), ("lineInternal", "产线内部重复"), ("lineVsSiqi", "思齐与产线重叠"))
_dup_rows = []
for _key, _label in _dup_labels:
    _block = _dup.get(_key) or {}
    _dup_rows.append(
        f'<tr><th>{_label}</th><td>{int(_block.get("dampers") or 0)}</td>'
        f'<td>{int(_block.get("groups") or 0)}</td><td>{int(_block.get("twoConflict") or 0)}</td>'
        f'<td>{int(_block.get("fullConflict") or 0)}</td></tr>'
    )
contribution_bundle = build_contribution_bundle(FRONT_DATA, REAR_DATA, META)

def relabel_contribution_titles(html):
    if not html:
        return html
    html = html.replace("测点不良贡献前两名", "阻尼力偏差程度分布")
    html = html.replace("测点不良贡献", "阻尼力偏差程度分布")
    return html

for _key in ("panel_html", "front_points", "rear_points", "front_other", "rear_other", "front_html", "rear_html", "css"):
    if _key in contribution_bundle:
        contribution_bundle[_key] = relabel_contribution_titles(contribution_bundle.get(_key) or "")
contribution_warnings = list(contribution_bundle.get('warnings') or [])
contribution_panel_html = contribution_bundle.get('panel_html') or ''
_current_items = [item for item in _validity_items if str(item.get('kind') or '').startswith('current_')]
_current_block = ''
if _current_items:
    _current_lis = ''.join(f'<li>{_esc(str(item.get("problem") or ""))}</li>' for item in _current_items)
    _current_block = (
        '<section class="quality-block quality-current-label" id="currentLabelBlock">'
        '<h2>电流标签与力值</h2>'
        '<p>仅作预警，不改判定、不改标签。</p>'
        '<div class="current-label-card"><ul>'
        f'{_current_lis}'
        '</ul></div></section>'
    )
notes_page_html = render_notes_page()

quality_page_html = (
    '<div class="report-page" id="page-quality">'
    '<section class="page-intro"><h2>数据有效性 / 重复性 / 重复数异常</h2>'
    '<p>本页只做数据质量复核，标志不进入正式合格率，不改变已定判定和配对。</p></section>'
    '<section class="quality-block"><h2>一、数据有效性</h2>'
    f'<p class="quality-verdict">检查结论：{_esc(str(_validity.get("verdict") or "未记录异常"))} {_esc(_validity_overview)}</p>'
    '<details><summary>检查明细</summary><div class="summary-table-wrap"><table class="summary-table quality-table"><thead><tr><th>文件</th><th>工作表</th><th>识别问题</th><th>程序处理</th></tr></thead>'
    f'<tbody>{"".join(_validity_rows)}</tbody></table></div></details></section>'
    '<section class="quality-block"><h2>二、重复性与重复数</h2>'
    '<p>重复组与结论差异分开列出，不据此重算正式结果。</p>'
    '<div class="summary-table-wrap"><table class="summary-table"><thead><tr><th>类别</th><th>涉及产品</th><th>重复组</th><th>两电两速翻转</th><th>全电全速翻转</th></tr></thead>'
    f'<tbody>{"".join(_dup_rows)}</tbody></table></div>'
    f'<p class="muted">本次选用审计记录 {_quality.get("selectionGroups") or 0} 组、候选记录 {_quality.get("selectionCandidates") or 0} 条；仅用于说明选用过程。</p></section>'
    f'{_current_block}'
    '</div>'
)



ALIGN_CSS = """<style id="embed-width-align">
.current-label-card{border:1px solid #d5e1e9;background:#fff;border-radius:16px;padding:16px;}
.current-label-card ul{margin:0;padding-left:1.2em;border-radius:0;}
.quality-current-label li{margin:0 0 8px;line-height:1.7;}
.page{max-width:none;margin:0;padding:16px 32px 48px}
[hidden]{display:none!important}
.chartbox,.serial-curve-gallery{overflow:visible;max-height:none}
@media(max-width:900px){.page{padding:16px 18px 40px}}
#pass-stats .summary-table{border-collapse:collapse;width:100%;min-width:760px;font-size:14px}
#pass-stats .summary-table th,#pass-stats .summary-table td{padding:9px 16px;text-align:center;border-bottom:1px solid #e1e9ee;font-variant-numeric:tabular-nums}
#pass-stats .summary-table thead th{background:#eaf2f7;color:#274c68;font-weight:800}
#pass-stats .summary-table tbody th{text-align:left;color:#274c68}
#pass-stats .summary-table tbody tr:last-child th,#pass-stats .summary-table tbody tr:last-child td{border-bottom:0}
#pass-stats .summary-table .total-row{background:#f4faf9;font-weight:800}
#pass-stats .summary-table td:nth-child(4),#pass-stats .summary-table td:nth-child(6){color:#147f76;font-weight:800}
#pass-stats .chartbox{overflow:auto;border:1px solid #d5e1e9;background:#fff;margin:12px 0}
#pass-stats .chartbox svg{display:block;width:100%;height:auto}
</style>"""

def align_embedded_width(html: str) -> str:
    if 'id="embed-width-align"' in html:
        return html
    if '</head>' not in html:
        return html
    return html.replace('</head>', ALIGN_CSS + '</head>', 1)

PASS_CHART_JS = """<script>(()=>{
  const ROWS = __ROWS__;
  const lowestLabel = __LOWEST__;
  const svg = document.querySelector('#passRateChart');
  if(!svg) return;
  const W=960,H=260,L=58,R=24,T=66,B=58,plotW=W-L-R,plotH=H-T-B;
  const n=ROWS.length, groupW=plotW/n, barW=Math.min(28, groupW*0.28);
  const rateText=(x,y,fill,pct,pass,total)=>{
    if(total){
      return `<text text-anchor="middle" font-size="10" font-weight="700" fill="${fill}"><tspan x="${x}" y="${y-12}">${pct}</tspan><tspan x="${x}" y="${y}">（${pass}/${total}）</tspan></text>`;
    }
    return `<text x="${x}" y="${y}" text-anchor="middle" font-size="10" font-weight="700" fill="${fill}">${pct}</text>`;
  };
  let s='';
  for(let i=0;i<=5;i++){
    const y=T+plotH*i/5,v=100-i*20;
    s+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="#e6ebee"/><text x="${L-8}" y="${y+4}" text-anchor="end" font-size="11" fill="#657786">${v}%</text>`;
  }
  const missing=v=>v==null||v==='';
  ROWS.forEach((row,i)=>{
    const cx=L+groupW*(i+0.5);
    const r1=missing(row.two_rate)?null:Number(row.two_rate), r2=missing(row.full_rate)?null:Number(row.full_rate);
    const h1=r1==null?0:plotH*(r1/100), h2=r2==null?0:plotH*(r2/100);
    const x1=cx-barW-3, x2=cx+3;
    if(r1!=null){s+=`<rect x="${x1}" y="${T+plotH-h1}" width="${barW}" height="${h1}" rx="4" fill="#2878b5"/>`;s+=rateText(x1+barW/2,T+plotH-h1-8,'#2878b5',r1.toFixed(1)+'%',row.two,row.total);}
    else {s+=`<text x="${x1+barW/2}" y="${T+plotH-6}" text-anchor="middle" font-size="11" font-weight="700" fill="#7a8d9c">-</text>`;}
    if(r2!=null){s+=`<rect x="${x2}" y="${T+plotH-h2}" width="${barW}" height="${h2}" rx="4" fill="#e17c32"/>`;s+=rateText(x2+barW/2,T+plotH-h2-8,'#c56a1a',r2.toFixed(1)+'%',row.full,row.total);}
    else {s+=`<text x="${x2+barW/2}" y="${T+plotH-6}" text-anchor="middle" font-size="11" font-weight="700" fill="#7a8d9c">-</text>`;}
    s+=`<text x="${cx}" y="${H-28}" text-anchor="middle" font-size="13" font-weight="700" fill="#274c68">${row.label}</text>`;
    s+=`<text x="${cx}" y="${H-12}" text-anchor="middle" font-size="11" fill="#7a8d9c">样本数 ${row.total}</text>`;
  });
  s+=`<rect x="${L}" y="8" width="12" height="12" rx="2" fill="#2878b5"/><text x="${L+18}" y="18" font-size="12" fill="#52697a">两电两速合格率</text>`;
  s+=`<rect x="${L+150}" y="8" width="12" height="12" rx="2" fill="#e17c32"/><text x="${L+168}" y="18" font-size="12" fill="#52697a">全电全速合格率</text>`;
  void lowestLabel;
  svg.innerHTML=s;
})()</script>"""

def inject_pass_stats(html: str) -> str:
    if 'id="pass-stats"' in html:
        return html
    lowest_label = json.dumps(lowest['label'] if lowest else '', ensure_ascii=False)
    chart_js = PASS_CHART_JS.replace('__ROWS__', chart_rows_json).replace('__LOWEST__', lowest_label)
    section = (
        '<section class="section" id="pass-stats">'
        '<h2>合格率统计</h2>'
        '<p class="section-summary">按前减、后减及左右位置分别统计两电两速与全电全速合格率。图中各柱下方的「样本数」表示该范围内纳入分析的产品只数。</p>'
        '<div class="table-wrap"><table class="summary-table"><thead><tr>'
        '<th>产品范围</th><th>样本数</th><th>两电两速合格数</th><th>两电两速合格率</th>'
        '<th>全电全速合格数</th><th>全电全速合格率</th></tr></thead>'
        f'<tbody>{summary_table_rows}</tbody></table></div>'
        '<div class="chartbox"><svg id="passRateChart" viewBox="0 0 960 260" role="img" aria-label="前后减及左右合格率"></svg></div>'
        f'<p class="note" id="lowestNote">{lowest_note}</p>'
        f'{chart_js}'
        '</section>'
    )
    html = html.replace(
        '<section class="section" id="failures">',
        section + '<section class="section" id="failures">',
        1,
    )
    return html

EMBED_PAGE_JS = """<script id="embed-report-page">
window.setReportPage=function(page){
  document.body.dataset.reportPage=page||'analysis';
  const isTune=page==='tune';
  const root=document.querySelector('.page')||document.body;
  [...root.children].forEach(el=>{
    const isRelax=el.id==='custom-relax'||(el.classList&&el.classList.contains('custom-relax-panel'));
    if(isTune){ el.hidden=!isRelax; }
    else { el.hidden=isRelax||el.id==='retest-comparison'; }
  });
  const relax=document.getElementById('custom-relax');
  if(isTune&&relax){ relax.hidden=false; if(root&&relax.parentElement!==root) root.hidden=true; }
  else if(root){ root.hidden=false; }
  if(window.self!==window.top && window.parent && window.parent!==window){
    try{ window.parent.postMessage({type:'damper-fit-iframe'}, '*'); }catch(error){}
  }
};
window.notifyParentFit=function(){
  if(window.self!==window.top && window.parent && window.parent!==window){
    try{ window.parent.postMessage({type:'damper-fit-iframe'}, '*'); }catch(error){}
  }
};
window.watchCurveDetailFit=function(){
  if(window.__curveDetailFitWatch) return;
  const findTarget=()=>document.getElementById('curveDetail')||document.querySelector('.curve-detail-panel')||document.querySelector('.curve-detail-wrap');
  const attach=()=>{
    const target=findTarget();
    if(!target){
      window.__curveDetailFitRetry=(window.__curveDetailFitRetry||0)+1;
      if(window.__curveDetailFitRetry<=40) setTimeout(attach,100);
      return;
    }
    window.__curveDetailFitWatch=true;
    let timer=0;
    const notify=()=>{
      clearTimeout(timer);
      timer=setTimeout(()=>{ window.notifyParentFit(); },120);
    };
    try{
      const obs=new MutationObserver(notify);
      obs.observe(target,{childList:true,subtree:false});
    }catch(error){}
    notify();
  };
  attach();
};
if(window.self!==window.top){
  window.setReportPage('analysis');
  document.addEventListener('DOMContentLoaded',()=>{
    window.setReportPage(document.body.dataset.reportPage||'analysis');
    window.watchCurveDetailFit();
  });
  if(document.readyState!=='loading') window.watchCurveDetailFit();
}
</script>"""

def _drop_tagged_blocks(html: str, tag: str, predicate) -> str:
    pattern = re.compile(rf"<{tag}(?:\s[^>]*)?>[\s\S]*?</{tag}>", re.I)

    def repl(match: re.Match) -> str:
        return "" if predicate(match.group(0)) else match.group(0)

    return pattern.sub(repl, html)


def strip_tolerance_toolbar(html: str) -> str:
    """Regular analysis pages must not carry the old relaxation toolbar."""
    html = _drop_tagged_blocks(
        html,
        "style",
        lambda block: (
            ".custom-relax-panel" not in block
            and (".tolerance-toolbar" in block or ".tolerance-mode-title" in block)
        ),
    )
    def _is_old_toolbar_script(block: str) -> bool:
        # custom_relax.js also mentions .tolerance-toolbar when it removes the old bar;
        # never drop the virtual-prediction panel with that check.
        if "panel.id='custom-relax'" in block or 'panel.id="custom-relax"' in block:
            return False
        if "custom-relax-panel" in block or "relax-overband" in block:
            return False
        return (
            "tolerance-toolbar" in block
            or "data-tolerance-pct" in block
            or "data-single50" in block
            or "单点超差≤50N" in block
            or "带宽 +2%" in block
        )
    html = _drop_tagged_blocks(html, "script", _is_old_toolbar_script)
    html = re.sub(
        r'<div[^>]*class=["\'][^"\']*tolerance-toolbar[^"\']*["\'][\s\S]*?</div>',
        "",
        html,
        count=1,
    )
    # 调教脚本曾保留两条“删除旧工具栏”的兼容语句；组合报告已经在上面
    # 统一清理旧工具栏，嵌入页不应再携带该常规报告禁用标记。
    html = html.replace("document.querySelector('.tolerance-toolbar')?.remove();", "")
    return html

def strip_relax_assets(html: str) -> str:
    html = _drop_tagged_blocks(html, "style", lambda block: ".custom-relax-panel" in block)
    html = _drop_tagged_blocks(
        html,
        "script",
        lambda block: (
            "panel.id='custom-relax'" in block
            or 'panel.id="custom-relax"' in block
            or "relax-overband" in block
        ),
    )
    html = re.sub(
        r'<section[^>]*id=["\']custom-relax["\'][\s\S]*?</section>',
        "",
        html,
        count=1,
    )
    return html

def prepare_embedded(html: str, is_tune: bool) -> str:
    html = strip_tolerance_toolbar(html)
    if not is_tune:
        html = strip_relax_assets(html)
    if 'id="embed-report-page"' not in html and "id='embed-report-page'" not in html:
        html = html.replace("</body>", EMBED_PAGE_JS + "</body>", 1) if "</body>" in html else html + EMBED_PAGE_JS
    return html

advice_html = render_advice(FRONT_DATA, REAR_DATA, META)
_jobs = [{
    "variant": args.variant,
    "title": args.title,
    "subtitle": args.subtitle,
    "output": OUTPUT,
    "front_src": FRONT_SOURCE,
    "rear_src": REAR_SOURCE,
    "subtitle_explicit": bool(args.subtitle) or args.variant != "tune",
}]
# When packaging both variants in one process, --output is the standard report.
if args.tune_output:
    _tune_out = args.tune_output.resolve()
    if _tune_out.name != _safe_name(_tune_out.name):
        _tune_out = _tune_out.with_name(_safe_name(_tune_out.name))
    _tune_out.parent.mkdir(parents=True, exist_ok=True)
    _jobs[0]["variant"] = "standard"
    _jobs[0]["subtitle_explicit"] = True
    _jobs.append({
        "variant": "tune",
        "title": args.tune_title,
        "subtitle": args.tune_subtitle,
        "output": _tune_out,
        "front_src": _read_optional_html(args.tune_front_html),
        "rear_src": _read_optional_html(args.tune_rear_html),
        "subtitle_explicit": True,
    })

_pack_results = []
for _job in _jobs:
    args.variant = _job["variant"]
    OUTPUT = _job["output"]
    FRONT_SOURCE = _job["front_src"]
    REAR_SOURCE = _job["rear_src"]
    FRONT = FRONT_SOURCE
    REAR = REAR_SOURCE
    if _job["title"]:
        report_title = _job["title"]
    else:
        report_title = f'{batch_date}批次产品阻尼力分析（前减 {FRONT_DATA["scope"]["productCount"]} 只，后减 {REAR_DATA["scope"]["productCount"]} 只）'
    if _job["subtitle_explicit"]:
        report_subtitle = _job["subtitle"]
    elif args.variant == "tune":
        report_subtitle = "调教版"
    else:
        report_subtitle = ""
    FRONT = prepare_embedded(align_embedded_width(FRONT), args.variant == "tune")
    REAR = prepare_embedded(align_embedded_width(REAR), args.variant == "tune")
    if args.variant == "tune":
        for _name, _source, _html in (("front", FRONT_SOURCE, FRONT), ("rear", REAR_SOURCE, REAR)):
            # 二.23：一侧为 0 只时调教版仍须能打包。三.4：空侧不保留专用分析模板。
            # prepare_embedded 会给空字符串补上 EMBED_PAGE_JS，不能用处理后的 HTML 判断是否空侧。
            # 未传入源 HTML 时跳过本侧面板检查；有源报告的一侧和文末组合页检查仍会把关。
            if not (_source or "").strip():
                continue
            if "panel.id='custom-relax'" not in _html and 'panel.id="custom-relax"' not in _html:
                raise RuntimeError(f'{_name} tune report lost the custom-relax panel during packaging')
            if "模拟预测" not in _html:
                raise RuntimeError(f'{_name} tune report is missing 虚拟预测 copy during packaging')
    # 合格率统计放在组合报告第一标签页，不再写入前后减 iframe
    def _inject_analysis_extras(html, points, other, css):
        if not html:
            return html
        if css and 'id="contribution-style"' not in html:
            html = html.replace('</head>', css + '</head>', 1)
        html = html.replace('<div id="contribTopPoints"></div>', f'<div id="contribTopPoints">{points or ""}</div>', 1)
        html = html.replace('<div id="continuousRisk"></div>', f'<div id="continuousRisk">{other or ""}</div>', 1)
        return html

    FRONT = relabel_contribution_titles(_inject_analysis_extras(FRONT, contribution_bundle.get('front_points'), contribution_bundle.get('front_other'), contribution_bundle.get('css')))
    REAR = relabel_contribution_titles(_inject_analysis_extras(REAR, contribution_bundle.get('rear_points'), contribution_bundle.get('rear_other'), contribution_bundle.get('css')))

    DRAWING_SUMMARY_CSS = """<style>
    .drawing-count-wrap{margin:0 0 14px;overflow-x:auto;border:1px solid #d5e1e9;border-radius:14px;background:#fff}
    .drawing-count-table{border-collapse:collapse;width:100%;font-size:14px}
    .drawing-count-table th,.drawing-count-table td{padding:8px 12px;text-align:center;border-bottom:1px solid #e1e9ee;font-variant-numeric:tabular-nums}
    .drawing-count-table thead th{background:#eaf2f7;color:#274c68;font-weight:800}
    .drawing-count-table tbody th{text-align:left;color:#274c68}
    .drawing-count-table tbody tr:last-child th,.drawing-count-table tbody tr:last-child td{border-bottom:0}
    .drawing-count-table .total-row{background:#f4faf9;font-weight:800}
    .drawing-count-table td.rate{color:#147f76;font-weight:800}
    </style>
    """


    def _fmt_drawing_count_row(row, extra=""):
        cls = f' class="{extra}"' if extra else ""
        if not row["total"]:
            two_n = full_n = "-"
            two_r = full_r = "-"
            count_cell = "0"
        else:
            two_n = str(row["two"])
            full_n = str(row["full"])
            two_r = format_pass_rate(row["two_rate"])
            full_r = format_pass_rate(row["full_rate"])
            count_cell = str(row["total"])
        return (
            f"<tr{cls}><th scope=\"row\">{_esc_text(row['label'])}</th>"
            f"<td>{count_cell}</td><td>{two_n}</td><td class=\"rate\">{two_r}</td>"
            f"<td>{full_n}</td><td class=\"rate\">{full_r}</td></tr>"
        )


    def build_drawing_summary_table(side_label, data):
        products = list((data or {}).get("products") or [])
        groups = {}
        for item in products:
            drawing = drawing_no_from_serial(item.get("damperId")) or "未识别图号"
            groups.setdefault(drawing, []).append(item)
        rows = [_result_from_products(name, groups[name]) for name in sorted(groups, key=_drawing_sort_key)]
        total = _result_from_products(f"{side_label}合计", products)
        body = "".join(_fmt_drawing_count_row(row) for row in rows) + _fmt_drawing_count_row(total, "total-row")
        return (
            DRAWING_SUMMARY_CSS
            + '<div class="drawing-count-wrap"><table class="drawing-count-table">'
            "<thead><tr><th>图号</th><th>只数</th>"
            "<th>两电两速合格</th><th>两电两速合格率</th>"
            "<th>全电全速合格</th><th>全电全速合格率</th></tr></thead>"
            f"<tbody>{body}</tbody></table></div>"
        )


    def inject_drawing_summary(html, table_html):
        if not html or not table_html:
            return html
        marker = "<h2>1. 数据摘要</h2>"
        if marker in html:
            return html.replace(marker, marker + table_html, 1)
        return html


    # 三.43：图号只数改写入本批结论，不再在数据摘要插入图号表。
    safe_front = re.sub(r'</script', '&lt;/script', FRONT, flags=re.I)
    safe_rear = re.sub(r'</script', '&lt;/script', REAR, flags=re.I)
    assert 'class="switchbar"' not in FRONT and 'class="switchbar"' not in REAR, '检测到内层报告已包含总览顶栏，拒绝重复嵌套'

    report2_inner = '''  <section class="diff-section" id="deviceFold">
      <h2>2. 设备合格率对比</h2>
      <p class="section-conclusion" id="deviceConclusion">DEVICE_CONCLUSION_PLACEHOLDER</p>
      <div class="fold-block data-fold is-collapsed" id="deviceDataFold">
        <div class="fold-head"><h3>数据</h3>
        <button type="button" class="fold-toggle" aria-expanded="false" aria-controls="deviceFoldBody">展开</button></div>
        <div class="fold-body" id="deviceFoldBody">
      <div class="summary-table-wrap"><table class="summary-table" id="deviceTable"></table></div>
      <h3 class="batch-sub">设备 × 左右图号</h3>
      <div class="summary-table-wrap"><table class="summary-table batch-table" id="deviceSideTable"></table></div>
      <h3 class="batch-sub">设备 × 批次</h3>
      <p class="muted">按产品编号日期和机台交叉统计；测量数少于 50 只的格子不纳入对比，标为「样本不足，不纳入」；没有样本显示 “-”。</p>
      <p class="chart-heading" style="text-align:left">两电两速</p>
      <div class="summary-table-wrap"><table class="summary-table batch-table" id="deviceBatchTableTwo"></table></div>
      <p class="chart-heading" style="text-align:left">全电全速</p>
      <div class="summary-table-wrap"><table class="summary-table batch-table" id="deviceBatchTableFull"></table></div>
        </div>
      </div>
      <div class="section-charts">
      <h3 class="batch-sub">设备 × 前减 / 后减</h3>
      <p class="muted" id="deviceChartAllNote">横坐标可含产线左、产线右与思齐 1/2/3 号机；左图为两电两速合格率，右图为全电全速合格率，每张图用两根线对比前减和后减。某机台没有该类产品样本时不画点。</p>
      <div class="device-chart-row two-col">
        <div class="device-chart-col">
          <p class="chart-heading">两电两速 · 前减 / 后减</p>
          <div class="chartbox"><svg id="deviceChartTwo" viewBox="0 0 640 300" role="img" aria-label="各机台前减与后减两电两速合格率"></svg></div>
        </div>
        <div class="device-chart-col">
          <p class="chart-heading">全电全速 · 前减 / 后减</p>
          <div class="chartbox"><svg id="deviceChartFull" viewBox="0 0 640 300" role="img" aria-label="各机台前减与后减全电全速合格率"></svg></div>
        </div>
      </div>
      <h3 class="batch-sub">设备 × 左右图号</h3>
      <p class="muted">按 1/2/3 号机分别看前左、前右、后左、后右，判断是否某台机只对某一侧图号偏差。某机台某图号测量数少于 50 只不纳入对比。</p>
      <div class="device-chart-row two-col">
        <div class="device-chart-col">
          <p class="chart-heading">两电两速 · 前左 / 前右 / 后左 / 后右</p>
          <div class="chartbox"><svg id="deviceSideChartTwo" viewBox="0 0 640 300" role="img" aria-label="各机台左右图号两电两速合格率"></svg></div>
        </div>
        <div class="device-chart-col">
          <p class="chart-heading">全电全速 · 前左 / 前右 / 后左 / 后右</p>
          <div class="chartbox"><svg id="deviceSideChartFull" viewBox="0 0 640 300" role="img" aria-label="各机台左右图号全电全速合格率"></svg></div>
        </div>
      </div>
      </div>
      </section>
      <section class="diff-section" id="lineSiqiFold" hidden>
      <h2>3. 产线示工机与思齐示工机</h2>
      <p class="section-conclusion" id="lineSiqiNote"></p>
      <div class="fold-block data-fold is-collapsed" id="lineSiqiDataFold">
        <div class="fold-head"><h3>数据</h3>
        <button type="button" class="fold-toggle" aria-expanded="false" aria-controls="lineSiqiFoldBody">展开</button></div>
        <div class="fold-body" id="lineSiqiFoldBody">
      <div class="summary-table-wrap"><table class="summary-table batch-table" id="lineSiqiTable"></table></div>
        </div>
      </div>
      </section>
      <section class="diff-section" id="batchFold">
      <h2>4. 批次之间的差异</h2>
      <p class="section-conclusion" id="batchNote"></p>
      <div class="fold-block data-fold is-collapsed" id="batchDataFold">
        <div class="fold-head"><h3>数据</h3>
        <button type="button" class="fold-toggle" aria-expanded="false" aria-controls="batchFoldBody">展开</button></div>
        <div class="fold-body" id="batchFoldBody">
      <h3 class="batch-sub">两电两速</h3>
      <div class="summary-table-wrap"><table class="summary-table batch-table" id="batchTable"></table></div>
      <h3 class="batch-sub">全电全速</h3>
      <div class="summary-table-wrap"><table class="summary-table batch-table" id="batchTableFull"></table></div>
        </div>
      </div>
      <p class="batch-remark">备注：批次合格率对比时，某批次某类产品测量数少于 50 只，不纳入对比范围；该点不画，前后批次直接连线。</p>
      <div class="section-charts">
      <h3 class="batch-sub">两电两速</h3>
      <div class="device-chart-row">
        <div class="device-chart-col">
          <p class="chart-heading">前减 / 后减</p>
          <div class="chartbox"><svg id="batchChartAll" viewBox="0 0 460 300" role="img" aria-label="各批次前减与后减两电两速合格率"></svg></div>
        </div>
        <div class="device-chart-col">
          <p class="chart-heading">前减 · 左 / 右</p>
          <div class="chartbox"><svg id="batchChartFront" viewBox="0 0 460 300" role="img" aria-label="各批次前左与前右两电两速合格率"></svg></div>
        </div>
        <div class="device-chart-col">
          <p class="chart-heading">后减 · 左 / 右</p>
          <div class="chartbox"><svg id="batchChartRear" viewBox="0 0 460 300" role="img" aria-label="各批次后左与后右两电两速合格率"></svg></div>
        </div>
      </div>
      <h3 class="batch-sub">全电全速</h3>
      <div class="device-chart-row">
        <div class="device-chart-col">
          <p class="chart-heading">前减 / 后减</p>
          <div class="chartbox"><svg id="batchChartAllFull" viewBox="0 0 460 300" role="img" aria-label="各批次前减与后减全电全速合格率"></svg></div>
        </div>
        <div class="device-chart-col">
          <p class="chart-heading">前减 · 左 / 右</p>
          <div class="chartbox"><svg id="batchChartFrontFull" viewBox="0 0 460 300" role="img" aria-label="各批次前左与前右全电全速合格率"></svg></div>
        </div>
        <div class="device-chart-col">
          <p class="chart-heading">后减 · 左 / 右</p>
          <div class="chartbox"><svg id="batchChartRearFull" viewBox="0 0 460 300" role="img" aria-label="各批次后左与后右全电全速合格率"></svg></div>
        </div>
      </div>
      </div>
      </section>'''

    report2_inner = report2_inner.replace("<!--RETEST_SECTION_HTML-->", "")
    report2_inner = report2_inner.replace("DEVICE_CONCLUSION_PLACEHOLDER", _esc(_diff_text))

    overall_block = f'''<section class="overall-summary" aria-labelledby="passFoldTitle">
      <section class="quality-extra" id="qualityExtra">
    {pass_stats_section}
      </section>
    </section>'''
    tune_tab_hidden = '' if args.variant == 'tune' else ' hidden'

    page = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{report_title}</title><style>
    *{{box-sizing:border-box}}html,body{{margin:0;width:100%;min-height:100%;height:auto;font-family:"Microsoft YaHei",Arial,sans-serif;background:#e8eef3;color:#18324b}}
    body{{display:flex;flex-direction:column;overflow:auto;align-items:center}}
    .report-shell{{width:100%;max-width:1440px;min-height:100%;height:auto;display:flex;flex-direction:column;background:#f2f6f9;box-shadow:0 0 0 1px #d5e1e9,0 8px 28px #18324b14}}
    .switchbar{{flex:0 0 auto;min-height:76px;display:flex;flex-direction:column;justify-content:center;padding:12px 32px;background:#173e5d;color:white;box-shadow:0 2px 8px #122b4030;position:relative;z-index:5}}
    .report-chrome{{position:sticky;top:0;z-index:80;flex:0 0 auto;width:100%}}
    .brand{{font-size:25px;font-weight:800;letter-spacing:.02em;line-height:1.3}}
    .subbrand{{margin-top:4px;font-size:13px;color:#d5e6f2;font-weight:600}}
    .overall-summary{{flex:0 0 auto;max-height:none;overflow:visible;padding:16px 32px 14px;background:#f2f6f9;border-bottom:1px solid #d7e3eb;opacity:1;visibility:visible}}
    @media(max-width:1480px){{.report-shell{{max-width:100%;box-shadow:none}}}}
    .overall-summary.is-collapsed{{max-height:0;padding-top:0;padding-bottom:0;border-bottom-color:transparent;opacity:0;visibility:hidden}}
    .overall-summary h2{{margin:0 0 10px;color:#174f77;font-size:20px}}
    .quality-extra h2{{margin-top:18px}}
    .diff-section{{margin:22px 0 28px}}
    .diff-section>h2{{margin:0 0 8px;color:#174f77;font-size:20px}}
    .section-conclusion{{margin:0 0 12px;line-height:1.65}}
    .section-charts{{margin:0 0 12px}}
    .data-fold{{border-top:1px solid #d5e2ea;padding-top:4px;margin-top:8px}}
    .data-fold .fold-head{{margin:8px 0}}
    .data-fold .fold-head h3{{margin:0;font-size:15px}}
    .fold-block{{margin:0}}
    .fold-head{{display:flex;align-items:center;justify-content:space-between;gap:16px;margin:18px 0 10px}}
    .quality-extra>.fold-block:first-child>.fold-head{{margin-top:0}}
    .fold-head h2{{margin:0}}
    .fold-toggle{{cursor:pointer;flex:0 0 auto;border:1px solid #9cb5c8;background:#fff;color:#31546d;border-radius:999px;padding:6px 14px;font-size:13px;font-weight:700;font-family:inherit;line-height:1.3}}
    .fold-toggle:hover{{background:#edf5f8}}
    .fold-block.is-collapsed .fold-body{{display:none}}
    .pass-table{{height:180px;min-width:0;width:100%;font-size:13px}}
    .pass-table th,.pass-table td{{padding:7px 8px}}
    .pass-table td .n{{display:block;font-weight:600;color:#5d7384;font-size:12px}}
    .device-chart-col .summary-table-wrap{{margin-bottom:8px}}
    .summary-table-wrap{{overflow-x:auto;border:1px solid #d5e1e9;border-radius:14px;background:#fff;margin-bottom:12px}}
    .summary-table{{border-collapse:collapse;width:100%;min-width:760px;font-size:14px}}
    .summary-table th,.summary-table td{{padding:9px 16px;text-align:center;border-bottom:1px solid #e1e9ee;font-variant-numeric:tabular-nums}}
    .summary-table thead th{{background:#eaf2f7;color:#274c68;font-weight:800}}
    .summary-table tbody th{{text-align:left;color:#274c68}}
    .summary-table tbody tr:last-child th,.summary-table tbody tr:last-child td{{border-bottom:0}}.summary-table.pass-table{{height:180px;min-width:0;width:100%;font-size:13px}}.summary-table.pass-table th,.summary-table.pass-table td{{padding:6px 7px;white-space:nowrap}}.summary-table.pass-table tbody th{{white-space:normal;line-height:1.35}}.summary-table.pass-table td:nth-child(3),.summary-table.pass-table td:nth-child(4){{color:#147f76;font-weight:800}}
    .summary-table .total-row{{background:#f4faf9;font-weight:800}}
    .summary-table td:nth-child(4),.summary-table td:nth-child(6){{color:#147f76;font-weight:800}}.summary-table.batch-table{{min-width:0;width:100%;table-layout:fixed}}.summary-table.batch-table th,.summary-table.batch-table td{{color:#274c68;font-weight:400;white-space:normal;overflow-wrap:anywhere;word-break:break-word;line-height:1.35;padding:8px 6px}}.summary-table.batch-table thead th{{font-weight:800;line-height:1.35}}.summary-table.batch-table td .rate,.summary-table.batch-table td .short{{display:block}}.summary-table.batch-table td .rate{{font-weight:700;color:#274c68}}.summary-table.batch-table td .n{{display:block;font-weight:600;color:#5d7384;font-size:12px}}.batch-remark{{margin:8px 0 4px;padding:8px 12px;border-left:3px solid #c98a2b;background:#fbf6ee;color:#6b4e1f;font-size:13px}}.batch-sub{{margin:18px 0 8px;font-size:15px;color:#274c68;font-weight:800}}
    .chartbox{{overflow:visible}}
    .chartbox svg{{display:block;width:100%;height:auto;overflow:visible}}
    svg text{{font-family:"Microsoft YaHei",Arial,sans-serif}}
    .muted{{color:#617487;font-size:13px;margin:0 0 10px}}
    .lowest-note{{color:#617487;font-size:13px;margin:0 0 8px}}
    .quality-extra{{padding:0 0 8px}}
    .chart-heading{{margin:18px 0 4px;color:#174f77;font-size:17px;font-weight:800}}
    .device-chart-row{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:4px 0 18px;align-items:stretch}}
    .device-chart-col{{min-width:0;background:#fff;border:1px solid #d5e1e9;border-radius:14px;padding:12px 8px 8px}}
    .device-chart-col .chart-heading{{margin:0 0 4px;font-size:15px;text-align:center}}
    .device-chart-col .chartbox{{overflow:visible;margin:0;border:0;padding:0;background:transparent}}
    .device-chart-row.pass-split .device-chart-col{{display:flex;flex-direction:column}}
    .device-chart-row.pass-split .device-chart-col .summary-table-wrap{{flex:0 0 auto}}
    .device-chart-row.pass-split .device-chart-col .chartbox{{margin-top:auto;width:100%}}
    .retest-row{{display:grid;grid-template-columns:minmax(260px,1fr) minmax(320px,1.15fr);gap:14px;align-items:stretch;margin:4px 0 18px}}
    .retest-row .summary-table-wrap,.retest-row .chartbox{{margin:0;height:100%}} .retest-row .summary-table-wrap{{overflow:visible}} .retest-row .summary-table{{min-width:0;width:100%}} .retest-row .summary-table th,.retest-row .summary-table td{{padding:9px 12px}}
    .retest-row .chartbox{{overflow:visible;border:1px solid #d5e1e9;border-radius:14px;background:#fff;padding:8px 8px 4px}}
    @media(max-width:900px){{.retest-row{{grid-template-columns:1fr}}}}
    .device-chart-row.two-col{{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:900px){{.device-chart-row,.device-chart-row.two-col{{grid-template-columns:1fr}}}}
    .analysis-head{{flex:0 0 auto;min-height:58px;display:flex;align-items:center;justify-content:space-between;gap:16px;padding:8px 32px;background:#fff;border-bottom:1px solid #d7e3eb}}
    .analysis-head h2{{margin:0;color:#174f77;font-size:19px;white-space:nowrap}}
    .analysis-tools{{margin-left:auto;display:flex;align-items:center;gap:0;min-width:0}}

    .batch-filter{{display:flex;align-items:center;position:relative;flex:0 0 auto}}
    .batch-filter-toggle{{cursor:pointer;border:1px solid #9cb5c8;background:#fff;color:#31546d;border-radius:999px;padding:7px 20px;font-size:14px;font-weight:700;transition:.15s;white-space:nowrap}}
    .batch-filter-toggle:hover{{background:#edf5f8}}
    .batch-filter-toggle[aria-expanded="true"]{{background:#edf5f8;border-color:#174f77;color:#174f77}}
    .batch-filter-toggle[aria-pressed="true"]{{background:#174f77;color:#fff;border-color:#174f77;box-shadow:0 2px 6px #174f7730}}
    .batch-filter-divider{{width:1px;height:28px;background:#9cb5c8;margin:0 14px 0 12px;flex:0 0 auto}}
    .batch-filter-panel{{position:absolute;top:calc(100% + 8px);left:0;z-index:30;min-width:260px;background:#fff;border:1px solid #d5e1e9;border-radius:16px;padding:16px;box-shadow:0 8px 24px #18324b22}}
    .batch-filter-options{{display:flex;flex-wrap:wrap;gap:8px}}
    .batch-filter-options button{{cursor:pointer;border:1px solid #9cb5c8;background:#fff;color:#31546d;border-radius:999px;padding:5px 12px;font-size:13px;font-weight:700}}
    .batch-filter-options button[aria-pressed="true"]{{background:#174f77;color:#fff;border-color:#174f77}}
    body.tab-tune #batchFilter,body.tab-diff #batchFilter,body.tab-retest #batchFilter,body.tab-advice #batchFilter,body.tab-quality #batchFilter,body.tab-notes #batchFilter,body.tab-tune #contributionPanel{{display:none!important}}
    .mode-tabs{{display:flex;gap:8px;flex-wrap:wrap;justify-content:center}}
    .mode-tabs button{{cursor:pointer;border:1px solid #9cb5c8;background:#fff;color:#31546d;border-radius:999px;padding:8px 18px;font-size:14px;font-weight:700;transition:.15s}}
    .mode-tabs button:hover{{background:#edf5f8}}
    .mode-tabs button[aria-selected="true"]{{background:#0d8584;color:#fff;border-color:#0d8584;box-shadow:0 2px 6px #0d858430}}
    .tab-groups{{display:grid;gap:6px;justify-items:end;flex:0 0 auto}}
    .tabs{{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}}
    .tabs button{{cursor:pointer;border:1px solid #9cb5c8;background:#fff;color:#31546d;border-radius:999px;padding:7px 20px;font-size:14px;font-weight:700;transition:.15s}}
    .tabs button:hover{{background:#edf5f8}}
    .tabs button[aria-selected="true"]{{background:#174f77;color:#fff;border-color:#174f77;box-shadow:0 2px 6px #174f7730}}
    .side-tabs button[aria-selected="true"]{{background:#168c8c;border-color:#168c8c}}
    .tab-groups.is-disabled{{opacity:.42;pointer-events:none}}
    .views{{flex:0 0 auto;min-height:0;position:relative;height:auto}}
    .views iframe{{display:block;border:0;width:100%;height:auto;min-height:480px;background:#f2f6f9;overflow:hidden}}
    .views iframe[hidden],#pass-overview[hidden]{{display:none}}
    body.curve-window-full{{overflow:hidden;}}
    body.curve-window-full iframe#front:not([hidden]),body.curve-window-full iframe#rear:not([hidden]){{position:fixed!important;inset:0!important;width:100vw!important;height:100vh!important;z-index:10000;background:#fff;border:0;}}
    #pass-overview{{height:auto;overflow:visible;padding:18px 32px 40px;background:#f2f6f9}}
    #pass-overview h2{{margin:0 0 10px;color:#1e557d;font-size:22px;border-bottom:1px solid #dce5ec;padding-bottom:8px}}
    #pass-overview .section-summary{{color:#245e8a;font-size:15px;line-height:1.75;margin:2px 0 16px}}
    .embedded{{display:none}}
    @media(max-width:900px){{.analysis-head{{align-items:flex-start;flex-direction:column}}.analysis-tools{{margin-left:0;width:100%;flex-wrap:wrap}}.tab-groups{{justify-items:start}}.tabs{{justify-content:flex-start}}.brand{{font-size:18px}}}}
    .subbrand:empty{{display:none}}
    .report-tabs{{flex:0 0 auto;display:flex;gap:12px;align-items:flex-end;justify-content:space-between;padding:0 20px;min-height:44px;background:#d9e4ec;border-bottom:1px solid #c5d4de}}
    .report-tab-list{{display:flex;gap:4px;align-items:flex-end;overflow-x:auto;overflow-y:hidden;white-space:nowrap;min-width:0;flex:1 1 auto}}
    .report-tab-list::-webkit-scrollbar:vertical{{width:0;height:0;display:none}}
    .report-tabs .report-tab-list button{{appearance:none;cursor:pointer;border:1px solid transparent;background:transparent;color:#4d6576;font:inherit;font-size:14px;font-weight:700;padding:10px 18px 11px;border-radius:8px 8px 0 0;margin-bottom:-1px}}
    .report-tabs .report-tab-list button:hover{{color:#174f77}}
    .report-tabs .report-tab-list button[aria-selected="true"]{{background:#f2f6f9;color:#18324b;border-color:#c5d4de;border-bottom-color:#f2f6f9;position:relative}}
    .report-tabs .report-tab-list button[aria-selected="true"]::after{{content:"";position:absolute;left:12px;right:12px;top:0;height:2px;background:#147f76}}
    .report-side-switch{{display:none;gap:8px;align-items:center;flex:0 0 auto;margin-left:auto;padding:0 0 7px 8px}}
    body.tab-pass .report-side-switch,body.tab-tune .report-side-switch{{display:flex}}
    .report-side-switch button{{appearance:none;cursor:pointer;border:1px solid #8aa4b6;background:#fff;color:#31546d;font:inherit;font-size:14px;font-weight:700;padding:6px 14px;border-radius:16px;margin:0}}
    .report-side-switch button:hover{{color:#174f77;border-color:#174f77}}
    .report-side-switch button[aria-selected="true"]{{background:#147f76;color:#fff;border-color:#147f76}}
    .report-page{{display:none}}
    .report-page.is-active{{display:block}}
    #page-diff{{padding:18px 32px 48px;background:#f2f6f9}}
    .analysis-stage,.views,.report-shell{{overflow:visible}}.analysis-stage{{display:flex;flex-direction:column;min-height:0;overflow:visible}}
    body.tab-diff .analysis-stage{{display:none}}
    body.tab-tune .page-pass-wrap,body.tab-tune #page-pass{{display:none!important}}
    body.tab-tune .analysis-head nav.tabs:not(.side-tabs){{display:none!important}}body.tab-tune .analysis-head nav.side-tabs,body.tab-tune #sideTabGroups,body.tab-tune .batch-filter-divider{{display:none!important}}
    body.tab-retest .analysis-stage,body.tab-advice .analysis-stage,body.tab-quality .analysis-stage,body.tab-notes .analysis-stage{{display:none}}
    body.tab-retest .page-pass-wrap,body.tab-advice .page-pass-wrap,body.tab-quality .page-pass-wrap,body.tab-notes .page-pass-wrap{{display:none}}

    .batch-conclusion{{background:#fff;border:1px solid #d7e3eb;border-radius:14px;padding:16px 20px;margin:16px 32px 0}}
    #page-diff .batch-conclusion{{margin:0 0 14px}}
    .batch-conclusion .kicker{{margin:0 0 8px;font-size:12px;font-weight:700;letter-spacing:.12em;color:#174f77}}
    .batch-conclusion .lead{{margin:0;font-size:16px;line-height:1.75;font-weight:700;color:#18324b}}
    #page-advice,#page-retest,#page-quality,#page-notes{{padding:20px 32px 56px;background:#f2f6f9}}
    .note-item{{margin:0 0 18px}}.note-item h3{{margin:0 0 6px;color:#174f77;font-size:16px}}
    a.note-ref{{color:#147f76;text-decoration:none;font-weight:700;margin-left:4px}}
    .page-intro,.quality-block{{background:#fff;border:1px solid #c5d4de;border-radius:14px;padding:18px 20px;margin:0 0 16px}}
    .page-intro h2,.quality-block>h2{{margin:0 0 10px;color:#174f77;font-size:20px}}
    .page-intro p,.quality-block p{{margin:0 0 10px;line-height:1.75}}
    .caption-stack{{display:grid;gap:10px;margin:14px 0 0;max-width:72em}}
    .caption-part{{border-left:3px solid #147f76;padding-left:12px;line-height:1.75;overflow-wrap:anywhere}}
    .quality-verdict{{font-weight:700;color:#18324b}}
    .quality-table td{{text-align:left!important;white-space:normal!important;vertical-align:top}}
    @media(max-width:900px){{.batch-conclusion{{margin-left:16px;margin-right:16px}}#page-advice,#page-retest,#page-quality,#page-notes{{padding:16px}}}}

    .policy-banner{{margin:16px 32px 0;padding:14px 18px 14px 16px;border:1px solid #d9b56a;border-left:6px solid #c48a14;border-radius:10px;background:#fff8e8;color:#4a3510;box-shadow:0 1px 0 #0000000d}}
    .policy-banner p{{margin:0;font-size:15px;line-height:1.7}}
    .policy-banner p+p{{margin-top:8px}}
    .policy-banner strong{{color:#8a4b00;font-weight:800}}
    .retest-conclusion{{margin:0 0 8px;color:#18324b;font-size:15px;line-height:1.75;font-weight:700}}
    #retestTable{{min-width:0}}
    .flow-grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin:4px 0 8px}}
    .flow-chart{{background:#fff;border:1px solid #d5e1e9;border-radius:14px;padding:8px 8px 4px;min-width:0}}
    .flow-chart-head{{display:flex;align-items:baseline;justify-content:space-between;padding:8px 14px 0}}
    .flow-chart-head h3{{margin:0;font-size:16px;color:#174f77;font-weight:800}}
    .flow-chart-head p{{margin:0;font-size:13px;color:#617487}}
    .flow-chart svg{{display:block;width:100%;height:auto;overflow:visible}}
    .flow-legend{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:8px 0 0;padding:0;list-style:none}}
    .flow-legend li{{background:#fff;border:1px solid #d5e1e9;border-radius:12px;padding:10px 12px;font-size:13px;color:#3e5568}}
    .flow-legend i{{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:middle}}
    .flow-view{{margin:0 0 20px}}
    .composition-grid{{display:block;margin:8px 0 16px}}
    .composition-card{{padding:8px 8px 16px}}
    .composition-body{{padding:14px 18px 12px}}
    .composition-lead{{margin:0 0 16px;font-size:15px;line-height:1.65;font-weight:700;color:#18324b}}
    .composition-track{{display:flex;gap:8px;height:72px;margin:28px 0 16px;align-items:stretch;overflow:visible}}
    .composition-col{{display:flex;flex-direction:column;justify-content:flex-end;min-width:0;position:relative}}
    .composition-col.seg-narrow{{min-width:10px;overflow:visible}}
    .composition-seg{{display:flex;flex-direction:column;justify-content:center;align-items:flex-start;padding:0 14px;border-radius:8px;color:#fff;min-width:0;box-sizing:border-box;height:72px;width:100%}}
    .composition-seg .seg-name{{font-size:13px;font-weight:700;line-height:1.3;letter-spacing:.02em;white-space:nowrap}}
    .composition-seg .seg-num{{font-size:24px;font-weight:800;line-height:1.15;font-variant-numeric:tabular-nums}}
    .composition-col.seg-narrow .composition-seg{{padding:0;}}
    .seg-callout{{position:absolute;left:50%;bottom:calc(100% + 6px);transform:translateX(-50%);white-space:nowrap;background:#18324b;color:#fff;font-size:12px;font-weight:700;line-height:1.2;padding:3px 7px;border-radius:6px;box-shadow:0 1px 2px #18324b33;z-index:2}}
    .seg-callout::after{{content:"";position:absolute;left:50%;top:100%;transform:translateX(-50%);border:5px solid transparent;border-top-color:#18324b}}
    .composition-legend{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:0;padding:0;list-style:none}}
    .composition-legend li{{background:#fff;border:1px solid #d5e1e9;border-radius:12px;padding:12px 16px;display:flex;align-items:center;gap:12px}}
    .composition-legend i{{display:block;width:12px;height:12px;border-radius:2px;flex:0 0 auto}}
    .composition-legend .leg-main{{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex:1;min-width:0}}
    .composition-legend .leg-name{{font-size:14px;color:#3e5568;font-weight:700}}
    .composition-legend .leg-nums{{display:flex;align-items:baseline;gap:8px;white-space:nowrap}}
    .composition-legend .leg-num{{font-size:20px;font-weight:800;color:#18324b;font-variant-numeric:tabular-nums}}
    .composition-legend .leg-pct{{font-size:13px;color:#617487;font-weight:600;font-variant-numeric:tabular-nums}}
    #page-advice .serial-cell{{user-select:text;-webkit-user-select:text;cursor:text;white-space:nowrap}}#page-advice .advice-followup-table .summary-cell{{user-select:none;-webkit-user-select:none}}
    dialog.compare-dialog{{padding:0;width:min(1240px,calc(100vw - 48px));max-width:calc(100vw - 48px);max-height:calc(100vh - 48px);border:1px solid #d5e1e9;border-radius:14px;background:#fff;overflow:hidden;box-shadow:0 8px 24px #18324b33}}
    dialog.compare-dialog[open]{{display:flex;flex-direction:column}}
    dialog.compare-dialog::backdrop{{background:rgba(23,62,93,.38)}}
    .compare-head{{flex:0 0 auto;display:flex;align-items:flex-start;justify-content:space-between;gap:16px;padding:16px 22px 12px;border-bottom:1px solid #e1e9ee;background:#fff;z-index:2}}
    .compare-head h2{{margin:0;font-size:18px;color:#174f77;font-weight:800}}
    .compare-head .sub{{margin:4px 0 0;font-size:13px;color:#617487;font-weight:600}}
    .compare-close{{cursor:pointer;flex:0 0 auto;border:1px solid #9cb5c8;background:#fff;color:#31546d;border-radius:999px;padding:6px 14px;font-size:13px;font-weight:700;font-family:inherit;line-height:1.3}}
    .compare-body{{flex:1 1 auto;min-height:0;overflow:auto;padding:16px 22px 22px}}
    .compare-unit{{margin:0 0 22px}}
    .compare-unit:last-child{{margin-bottom:0}}
    .compare-unit h3{{margin:0 0 10px;font-size:16px;color:#174f77}}
    .compare-table-wrap{{border:1px solid #d5e1e9;border-radius:14px;overflow:auto;background:#fff}}
    .compare-table{{border-collapse:collapse;width:100%;font-size:13px}}
    .compare-table th,.compare-table td{{padding:7px 10px;text-align:center;border-bottom:1px solid #e1e9ee;font-variant-numeric:tabular-nums}}
    .compare-table thead th{{background:#eaf2f7;color:#274c68;font-weight:800}}
    .compare-table .tag{{display:inline-block;margin-left:4px;font-size:11px;font-weight:800}}
    @media(max-width:900px){{.flow-grid,.flow-legend,.composition-legend{{grid-template-columns:1fr}}}}
    </style></head><body class="tab-pass">
    <div class="report-shell">
    <div class="report-chrome"><header class="switchbar"><div class="brand">{report_title}</div><div class="subbrand">{report_subtitle}</div></header>
    <nav class="report-tabs" aria-label="报告分页">
    <div class="report-tab-list">
    <button type="button" data-page="pass" aria-selected="true">合格率与阻尼力分析</button>
    <button type="button" data-page="diff" aria-selected="false">设备与批次差异</button>
    <button type="button" data-page="tune" aria-selected="false"{tune_tab_hidden}>调教</button>
    <button type="button" data-page="advice" aria-selected="false">异常排查和分析建议</button>
    <button type="button" data-page="quality" aria-selected="false">数据有效性 / 重复性 / 重复数异常</button>
    <button type="button" data-page="notes" aria-selected="false">说明</button>
    </div>
    <div class="report-side-switch" role="group" aria-label="前后减切换">
    <button type="button" data-view="front" aria-selected="{"true" if default_view=="front" else "false"}"{" data-empty='true'" if not has_front else ""}>前减</button>
    <button type="button" data-view="rear" aria-selected="{"true" if default_view=="rear" else "false"}"{" data-empty='true'" if not has_rear else ""}>后减</button>
    </div>
    </nav></div>
    <div class="report-page is-active page-pass-wrap" id="page-pass">{pass_conclusion_html}{force_anomaly_body_html}{policy_banner_html}{overall_block}</div>
    <div class="report-page" id="page-diff">
    {diff_conclusion_html}
    {product_retest_section_html}
    {report2_inner}
    </div>

    {quality_page_html}
    {advice_html}
    {notes_page_html}
    <div class="analysis-stage" id="analysisStage">
    <section class="analysis-head"><h2 id="analysisTitle">分项阻尼力分析</h2><div class="analysis-tools"><div class="batch-filter" id="batchFilter"><button type="button" class="batch-filter-toggle" id="batchFilterToggle" aria-expanded="false" aria-pressed="false" aria-controls="batchFilterPanel">批次筛选</button><div class="batch-filter-panel" id="batchFilterPanel" hidden><div class="batch-filter-options" id="batchFilterOptions"></div></div></div><div class="batch-filter-divider" aria-hidden="true"></div><div class="tab-groups" id="sideTabGroups"><nav class="tabs" aria-label="前后减选择"><button type="button" data-view="front" aria-selected="{"true" if default_view=="front" else "false"}"{" hidden" if not has_front else ""}>前减</button><button type="button" data-view="rear" aria-selected="{"true" if default_view=="rear" else "false"}"{" hidden" if not has_rear else ""}>后减</button></nav><nav class="tabs side-tabs" aria-label="左右减振器选择"><button type="button" data-side="{front_side_attr}" aria-selected="false"{" hidden" if not has_front else ""}>前左</button><button type="button" data-side="{front_right_attr}" aria-selected="false"{" hidden" if not has_front else ""}>前右</button><button type="button" data-side="{rear_side_attr}" aria-selected="false"{" hidden" if not has_rear else ""}>后左</button><button type="button" data-side="{rear_right_attr}" aria-selected="false"{" hidden" if not has_rear else ""}>后右</button></nav></div></section>
    <main class="views"><iframe id="front" title="前减阻尼力分析"{" hidden" if (not has_front or default_view!="front") else ""} scrolling="no"></iframe><iframe id="rear" title="后减阻尼力分析"{" hidden" if (not has_rear or default_view!="rear") else ""} scrolling="no"></iframe></main>{contribution_panel_html}
    </div>
    <script type="text/plain" class="embedded" id="front-content">{safe_front}</script>
    <script type="text/plain" class="embedded" id="rear-content">{safe_rear}</script>
    </div>
    <script>
    const ROWS={chart_rows_json};
    const META={meta_json};
    const VARIANT={json.dumps(args.variant)};
    const IS_TUNE=VARIANT==='tune';
    const LOWEST_LABEL={json.dumps(lowest["label"] if lowest else "", ensure_ascii=False)};
    const restore=s=>s.split('&lt;/script>').join('</'+'script>');
    const summary=document.querySelector('.overall-summary');
    const sideTabGroups=document.getElementById('sideTabGroups');
    let activeView='{default_view}',pendingPrefix='',currentPage='pass',report2Rendered=false;
    const embeddedCache=new Map();
    const updateSummary=y=>{{}};
    const applyScope=()=>{{const frame=document.getElementById(activeView);try{{frame.contentWindow.setSideScope?.(pendingPrefix)}}catch(error){{}}}};
    const fitIframe=frame=>{{
      if(!frame||frame.hidden||frame._fitting)return;
      if(document.body.classList.contains('curve-window-full'))return;
      frame._fitting=true;
      try{{
        const doc=frame.contentDocument;
        if(!doc)return;
        const html=doc.documentElement, body=doc.body;
        if(html){{html.style.height='auto';html.style.overflow='visible';}}
        if(body){{body.style.height='auto';body.style.overflow='visible';}}
        frame.setAttribute('scrolling','no');
        const prev=parseFloat(frame.style.height)||0;
        const scrollX=window.scrollX, scrollY=window.scrollY;
        frame.style.height='1px';
        const page=doc.querySelector('.page');
        const h=Math.max(html?Math.max(html.scrollHeight,html.offsetHeight,html.getBoundingClientRect().height):0, body?Math.max(body.scrollHeight,body.offsetHeight,body.getBoundingClientRect().height):0, page?Math.max(page.scrollHeight,page.offsetHeight):0, 480)+24;
        if(!prev || Math.abs(h-prev)>=2){{
          frame.style.height=h+'px';
        }}else{{
          frame.style.height=prev+'px';
        }}
        if(window.scrollY!==scrollY) window.scrollTo(scrollX,scrollY);
        if(html) html.style.overflow='hidden';
        if(body) body.style.overflow='hidden';
      }}catch(error){{}}
      finally{{frame._fitting=false;}}
    }};
    const scheduleFit=(()=>{{
      let timer=0;
      const run=()=>fitIframe(document.getElementById(activeView));
      return ()=>{{
        clearTimeout(timer);
        timer=setTimeout(()=>requestAnimationFrame(run),160);
      }};
    }})();
    const setIframePage=()=>{{
      const mode=currentPage==='tune'?'tune':'analysis';
      for(const id of ['front','rear']){{
        const frame=document.getElementById(id);
        if(frame.dataset.loaded!=='true')continue;
        try{{frame.contentWindow.setReportPage?.(mode)}}catch(error){{}}
      }}
      scheduleFit();
    }};
    const selectPage=page=>{{
      if(page==='tune'&&!IS_TUNE)page='pass';
      currentPage=page;
      document.body.classList.remove('tab-pass','tab-diff','tab-tune','tab-retest','tab-quality','tab-advice','tab-notes');
      document.body.classList.add('tab-'+page);
      document.querySelectorAll('.report-tabs [data-page]').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.page===page)));

      const pass=document.getElementById('page-pass');
      const diff=document.getElementById('page-diff');
      const retest=document.getElementById('page-retest');
      const quality=document.getElementById('page-quality');
      const notes=document.getElementById('page-notes');
      if(pass){{pass.classList.toggle('is-active',page==='pass');pass.hidden=page!=='pass';}}
      if(diff)diff.classList.toggle('is-active',page==='diff');
      if(retest)retest.classList.toggle('is-active',page==='retest');
      document.getElementById('page-advice').classList.toggle('is-active',page==='advice');
      if(quality)quality.classList.toggle('is-active',page==='quality');
      if(notes)notes.classList.toggle('is-active',page==='notes');
      if(page==='diff')renderReport2();
      const stage=document.getElementById('analysisStage');
      if(stage)stage.hidden=['diff','retest','quality','advice','notes'].includes(page);
      const title=document.getElementById('analysisTitle');
      if(title)title.textContent=page==='tune'?'虚拟预测与调整':'分项阻尼力分析';
      setIframePage();
      window.scrollTo(0,0);
    }};
    const goToNote=num=>{{
      selectPage('notes');
      const jump=()=>{{
        const el=document.getElementById('note-'+String(num||''));
        if(!el)return;
        const chrome=document.querySelector('.report-chrome');
        const offset=(chrome?chrome.getBoundingClientRect().height:0)+8;
        const y=window.scrollY+el.getBoundingClientRect().top-offset;
        window.scrollTo({{top:Math.max(0,y),behavior:'smooth'}});
      }};
      requestAnimationFrame(()=>setTimeout(jump,0));
    }};
    document.addEventListener('click',ev=>{{
      const link=ev.target&&ev.target.closest&&ev.target.closest('a.note-ref,[data-go-notes]');
      if(!link)return;
      const href=link.getAttribute('href')||'';
      const num=link.getAttribute('data-go-notes')||((href.match(/note-(\\d+)/)||[])[1]);
      if(!num)return;
      ev.preventDefault();
      goToNote(num);
    }});
    window.reportMeasurementSources=(function(meta){{
      const rows=meta.adviceMeasurements||[];
      const tables=meta.adviceBandTables||[];
      if(!tables.length) return rows;
      return rows.map(function(row){{
        if(row.bands) return row;
        const bands=tables[row.bandId];
        if(!bands) return row;
        return Object.assign({{}}, row, {{bands:bands}});
      }});
    }})(META);
    const BATCH_OPTIONS=(META.batches||[]).map(b=>({{id:String(b.id||b.label||''),label:String(b.label||b.id||'')}})).filter(b=>b.id);
    function setupBatchFilter(){{
      const root=document.getElementById('batchFilter');
      const toggle=document.getElementById('batchFilterToggle');
      const panel=document.getElementById('batchFilterPanel');
      const box=document.getElementById('batchFilterOptions');
      if(!root||!toggle||!panel||!box)return;
      const items=BATCH_OPTIONS.length?BATCH_OPTIONS:[{{id:'全部批次',label:'全部批次'}}];
      const labels=items.map(item=>item.id);
      const labelOf=id=>((items.find(item=>item.id===id)||{{}}).label||id);
      let selected=new Set(labels);
      const render=()=>{{
        const allOn=selected.size===labels.length;
        box.innerHTML=[['全部','__all__'],...items.map(item=>[item.label,item.id])].map(([t,v])=>{{
          const on=v==='__all__'?allOn:selected.has(v);
          return `<button type="button" data-batch="${{v}}" aria-pressed="${{on}}">${{t}}</button>`;
        }}).join('');
        toggle.setAttribute('aria-pressed',String(!allOn));
        toggle.textContent=allOn?'批次筛选':(selected.size===1?('批次 '+labelOf([...selected][0])):'批次筛选（'+selected.size+'）');
      }};
      const apply=()=>{{
        const keys=selected.size===labels.length?[]:[...selected];window.__batchKeys=keys;updateDifferenceVisibility();
        const push=()=>{{
          for(const id of ['front','rear']){{
            const frame=document.getElementById(id);
            try{{frame&&frame.contentWindow.setBatchScope?.(keys)}}catch(error){{}}
          }}
        }};
        push();
        setTimeout(push,200);
        setTimeout(push,800);
      }};
      toggle.addEventListener('click',()=>{{
        const open=toggle.getAttribute('aria-expanded')==='true';
        toggle.setAttribute('aria-expanded',String(!open));
        panel.hidden=open;
      }});
      document.addEventListener('click',ev=>{{
        if(!root.contains(ev.target)){{toggle.setAttribute('aria-expanded','false');panel.hidden=true;}}
      }});
      box.addEventListener('click',ev=>{{
        const btn=ev.target.closest('[data-batch]');
        if(!btn)return;
        const value=btn.dataset.batch;
        if(value==='__all__'){{selected=new Set(labels);}}
        else if(selected.has(value)){{selected.delete(value);if(!selected.size)selected=new Set(labels);}}
        else selected.add(value);
        render();apply();
      }});
      render();apply();
    }}
    setupBatchFilter();
    const syncContribution=()=>{{
      const panel=document.getElementById('contributionPanel');
      if(!panel)return;
      panel.querySelectorAll('.contribution-side').forEach(el=>{{el.hidden=el.dataset.view!==activeView}});
    }};
    const goToPassStats=()=>selectPage('pass');
    const ensureFrame=id=>{{
      const frame=document.getElementById(id);
      if(!frame)return null;
      if(!frame||frame.dataset.loaded==='true'||frame.dataset.loading==='true')return frame;
      frame.dataset.loading='true';
      let source=embeddedCache.get(id);
      if(source==null){{
        const holder=document.getElementById(id+'-content');
        source=restore(holder?holder.textContent:'');
        embeddedCache.set(id,source);
      }}
      frame.srcdoc=source;
      return frame;
    }};
    const selectView=(id,clearSide=true)=>{{
      activeView=id;
      if(clearSide){{pendingPrefix='';document.querySelectorAll('[data-side]').forEach(b=>b.setAttribute('aria-selected','false'))}}
      for(const b of document.querySelectorAll('[data-view]'))b.setAttribute('aria-selected',String(b.dataset.view===id));
      const empty=!!document.querySelector('.report-side-switch [data-view="'+id+'"][data-empty]');
      for(const name of ['front','rear']){{
        const el=document.getElementById(name);
        if(el)el.hidden=name!==id||empty;
      }}
      if(!empty){{
        ensureFrame(id);
        applyScope();
        syncContribution();
        const frame=document.getElementById(id);
        let y=Number((frame&&frame.dataset.scrollY)||0);
        try{{y=frame.contentWindow.scrollY||frame.contentWindow.document.documentElement.scrollTop||y}}catch(error){{}}
        updateSummary(y);
      }}
    }};
    for(const id of ['front','rear']){{const frame=document.getElementById(id);frame.addEventListener('load',()=>{{frame.dataset.loading='false';frame.dataset.loaded='true';try{{if(id===activeView)applyScope();try{{frame.contentWindow.setBatchScope?.(window.__batchKeys||[]);}}catch(error){{}}setIframePage();syncContribution();scheduleFit();}}catch(error){{scheduleFit()}}}})}}
    ensureFrame(activeView);
    window.addEventListener('resize',()=>{{if(!document.body.classList.contains('curve-window-full'))scheduleFit();}});
    document.addEventListener('keydown',ev=>{{if(ev.key!=='Escape'||!document.body.classList.contains('curve-window-full'))return;const frame=document.getElementById(activeView);try{{frame&&frame.contentWindow.exitCurveFullScreen?.()}}catch(error){{}}document.body.classList.remove('curve-window-full');scheduleFit();}});
    window.addEventListener('message',ev=>{{
      if(!ev||!ev.data)return;
      if(ev.data.type==='damper-fit-iframe'){{if(!document.body.classList.contains('curve-window-full'))scheduleFit();}}
      if(ev.data.type==='damper-expand-curve'){{
        const open=!!ev.data.open;
        document.body.classList.toggle('curve-window-full',open);
        const frame=document.getElementById(activeView);
        if(frame){{
          if(open){{
            frame.style.position='fixed';frame.style.inset='0';frame.style.width='100vw';frame.style.height='100vh';frame.style.zIndex='10000';frame.style.background='#fff';
          }}else{{
            frame.style.position='';frame.style.inset='';frame.style.width='';frame.style.height='';frame.style.zIndex='';frame.style.background='';
            scheduleFit();
          }}
        }}else if(!open) scheduleFit();
      }}
      if(ev.data.type==='damper-tune-applied'){{
        const frame=document.getElementById(activeView);
        scheduleFit();
        setTimeout(()=>{{
          fitIframe(frame);
          const chrome=document.querySelector('.report-chrome');
          const offset=(chrome?chrome.getBoundingClientRect().height:0)+12;
          const y=window.scrollY+(frame?frame.getBoundingClientRect().top:0)-offset;
          window.scrollTo({{top:Math.max(0,y),behavior:'auto'}});
        }},80);
      }}
    }});
    document.querySelectorAll('.report-tabs [data-page]').forEach(button=>button.addEventListener('click',()=>selectPage(button.dataset.page)));
    document.querySelectorAll('[data-mode="pass"]').forEach(button=>button.addEventListener('click',goToPassStats));
    const goToPassSummary=()=>{{
      selectPage('pass');
      const jump=()=>{{
        const chrome=document.querySelector('.report-chrome');
        const offset=(chrome?chrome.getBoundingClientRect().height:0)+8;
        const frame=document.getElementById(activeView);
        let top=0;
        try{{
          const doc=frame&&frame.contentDocument;
          const heading=doc&&(doc.getElementById('summary')||Array.from(doc.querySelectorAll('h2')).find(h=>/数据摘要/.test(h.textContent||'')));
          if(heading&&frame){{
            top=window.scrollY+frame.getBoundingClientRect().top+heading.getBoundingClientRect().top-offset;
          }} else {{
            const host=document.querySelector('#page-pass .overall-summary')||document.getElementById('page-pass');
            top=host?window.scrollY+host.getBoundingClientRect().top-offset:0;
          }}
        }}catch(error){{
          const host=document.querySelector('#page-pass .overall-summary')||document.getElementById('page-pass');
          top=host?window.scrollY+host.getBoundingClientRect().top-offset:0;
        }}
        window.scrollTo({{top:Math.max(0,top),behavior:'auto'}});
      }};
      requestAnimationFrame(()=>setTimeout(jump,0));
    }};
    document.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>{{selectView(button.dataset.view,true);if(currentPage==='tune'){{setIframePage();}}else{{goToPassSummary();}}}}));
    document.querySelectorAll('[data-side]').forEach(button=>button.addEventListener('click',()=>{{const [view,prefix]=button.dataset.side.split('|');pendingPrefix=prefix;document.querySelectorAll('[data-side]').forEach(b=>b.setAttribute('aria-selected',String(b===button)));selectView(view,false)}}));

    function fmtChartRate(val, passCount, total, digits=1){{
      if(val==null||val==='') return '';
      const rate=Number(val);
      if(!Number.isFinite(rate)) return '';
      const n=Number(total);
      if(passCount!=null&&passCount!==''&&Number.isFinite(n)&&n>0){{
        return rate.toFixed(digits)+'%（'+passCount+'/'+n+'）';
      }}
      return rate.toFixed(digits)+'%';
    }}
    function chartValue(v){{
      if(v==null||v==='') return null;
      if(typeof v==='object'){{
        if(v.rate==null||v.rate==='') return null;
        return Number(v.rate);
      }}
      return Number(v);
    }}
    function chartRateLabel(v, digits=1){{
      if(v==null||v==='') return '';
      if(typeof v==='object') return fmtChartRate(v.rate, v.pass, v.total, digits);
      return fmtChartRate(v, null, null, digits);
    }}
    function chartLabelParts(val, passCount, total, digits=1){{
      if(val==null||val==='') return null;
      const rate=Number(val);
      if(!Number.isFinite(rate)) return null;
      const n=Number(total);
      const pct=rate.toFixed(digits)+'%';
      if(passCount!=null&&passCount!==''&&Number.isFinite(n)&&n>0){{
        return {{pct, count:'（'+passCount+'/'+n+'）'}};
      }}
      return {{pct, count:''}};
    }}
    function chartRateLabelParts(v, digits=1){{
      if(v==null||v==='') return null;
      if(typeof v==='object') return chartLabelParts(v.rate, v.pass, v.total, digits);
      return chartLabelParts(v, null, null, digits);
    }}
    function rateLabelSvg(x, yBottom, anchor, fill, parts, fontSize=10){{
      if(!parts) return '';
      const lh=fontSize+2;
      if(parts.count){{
        return `<text text-anchor="${{anchor}}" font-size="${{fontSize}}" font-weight="700" fill="${{fill}}"><tspan x="${{x}}" y="${{yBottom-lh}}">${{parts.pct}}</tspan><tspan x="${{x}}" y="${{yBottom}}">${{parts.count}}</tspan></text>`;
      }}
      return `<text x="${{x}}" y="${{yBottom}}" text-anchor="${{anchor}}" font-size="${{fontSize}}" font-weight="700" fill="${{fill}}">${{parts.pct}}</text>`;
    }}
    function groupedBars(svg, rows, opts={{}}){{
      if(!svg||!rows||!rows.length)return;
      const vb=svg.viewBox && svg.viewBox.baseVal;
      const W=(vb && vb.width)?vb.width:(opts.width||960);
      const H=(vb && vb.height)?vb.height:(opts.height||280);
      const L=42,R=16,T=opts.title?48:30,B=76,plotW=W-L-R,plotH=H-T-B;
      const n=rows.length, groupW=plotW/n, barW=Math.min(28, groupW*0.28);
      const maxY=100;
      let s=opts.title?`<text x="${{W/2}}" y="18" text-anchor="middle" font-size="14" font-weight="700" fill="#31546d">${{opts.title}}</text>`:'';
      const legendY=H-18;
      s+=`<rect x="${{L}}" y="${{legendY}}" width="12" height="12" rx="2" fill="#2878b5"/><text x="${{L+18}}" y="${{legendY+10}}" font-size="11" fill="#52697a">两电两速</text>`;
      s+=`<rect x="${{L+86}}" y="${{legendY}}" width="12" height="12" rx="2" fill="#e17c32"/><text x="${{L+106}}" y="${{legendY+10}}" font-size="11" fill="#52697a">全电全速</text>`;
      for(let i=0;i<=5;i++){{const y=T+plotH*i/5,v=maxY-i*(maxY/5);s+=`<line x1="${{L}}" x2="${{W-R}}" y1="${{y}}" y2="${{y}}" stroke="#e6ebee"/><text x="${{L-8}}" y="${{y+4}}" text-anchor="end" font-size="11" fill="#657786">${{v}}%</text>`;}}
      const missing=v=>v==null||v==='';
      rows.forEach((row,i)=>{{
        const cx=L+groupW*(i+0.5);
        const r1=missing(row.two_rate)?null:Number(row.two_rate), r2=missing(row.full_rate)?null:Number(row.full_rate);
        const h1=r1==null?0:plotH*(r1/100), h2=r2==null?0:plotH*(r2/100);
        const x1=cx-barW-3, x2=cx+3;
        const parts1=r1==null?null:chartLabelParts(r1,row.two,row.total);
        const parts2=r2==null?null:chartLabelParts(r2,row.full,row.total);
        if(r1!=null){{s+=`<rect x="${{x1}}" y="${{T+plotH-h1}}" width="${{barW}}" height="${{h1}}" rx="4" fill="#2878b5"/>`;s+=rateLabelSvg(x1+barW/2,T+plotH-h1-8,'middle','#2878b5',parts1);}}
        else {{s+=`<text x="${{x1+barW/2}}" y="${{T+plotH-6}}" text-anchor="middle" font-size="11" font-weight="700" fill="#7a8d9c">-</text>`;}}
        if(r2!=null){{s+=`<rect x="${{x2}}" y="${{T+plotH-h2}}" width="${{barW}}" height="${{h2}}" rx="4" fill="#e17c32"/>`;s+=rateLabelSvg(x2+barW/2,T+plotH-h2-8,'middle','#c56a1a',parts2);}}
        else {{s+=`<text x="${{x2+barW/2}}" y="${{T+plotH-6}}" text-anchor="middle" font-size="11" font-weight="700" fill="#7a8d9c">-</text>`;}}
        s+=`<text x="${{cx}}" y="${{H-52}}" text-anchor="middle" font-size="13" font-weight="700" fill="#274c68">${{row.label}}</text>`;
        s+=`<text x="${{cx}}" y="${{H-36}}" text-anchor="middle" font-size="11" fill="#7a8d9c">样本数 ${{row.total}}</text>`;
      }});
      svg.innerHTML=s;
    }}
    const rowByLabel=name=>ROWS.find(r=>r.label===name);
    const drawPassCharts=()=>{{
      const opts={{title:'',lowestLabel:LOWEST_LABEL}};
      groupedBars(document.querySelector('#passChartAll'),[rowByLabel('前减'),rowByLabel('后减')].filter(Boolean),opts);
      groupedBars(document.querySelector('#passChartFront'),[rowByLabel('前左'),rowByLabel('前右')].filter(Boolean),opts);
      groupedBars(document.querySelector('#passChartRear'),[rowByLabel('后左'),rowByLabel('后右')].filter(Boolean),opts);
    }};
    drawPassCharts();

    function fillSummaryTable(table, headers, bodyRows){{
      if(!table)return;
      table.innerHTML='<thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+
        bodyRows.map(r=>'<tr>'+r.map((c,i)=>i===0?'<th scope="row">'+c+'</th>':'<td>'+c+'</td>').join('')+'</tr>').join('')+'</tbody>';
    }}
    function fmtRate(v, digits=2){{
      if(v==null || v==='') return '-';
      return Number(v).toFixed(digits)+'%';
    }}
    function drawRateLines(svg, points, opts={{}}){{
      if(!svg) return;
      const vb=svg.viewBox && svg.viewBox.baseVal;
      const W=(vb && vb.width)?vb.width:(opts.width||460);
      const H=320;svg.setAttribute("viewBox",`0 0 ${{W}} ${{H}}`);
      const L=44,R=42,T=opts.title?78:66,B=76,plotW=W-L-R,plotH=H-T-B;
      const labels=points.map(p=>p.label);
      const missing=v=>v==null||v==='';
      const nums=points.flatMap(p=>[chartValue(p.two),chartValue(p.full)].filter(v=>v!=null));
      const yMin=50,yMax=100,yRange=50,tickStep=5;
      const sx=i=>L+(labels.length<=1?plotW/2:i*plotW/(labels.length-1));
      const sy=v=>T+plotH*(1-(Number(v)-yMin)/yRange);
      const series=[
        {{name:'两电两速合格率', color:'#1f6ea8', key:'two'}},
        {{name:'全电全速合格率', color:'#c56a2d', key:'full'}}
      ];
      const axisAnchor=i=>{{
        if(labels.length<=1) return 'middle';
        if(i===0) return 'start';
        if(i===labels.length-1) return 'end';
        return 'middle';
      }};
      const valuePos=x=>{{
        if(x<L+40) return {{anchor:'start', x:Math.min(x+8, W-8)}};
        if(x>W-R-40) return {{anchor:'end', x:Math.max(x-8, 8)}};
        return {{anchor:'middle', x}};
      }};
      let s='';
      if(opts.title){{
        s+=`<text x="${{W/2}}" y="18" text-anchor="middle" font-size="13" font-weight="700" fill="#31546d">${{opts.title}}</text>`;
      }}
      const itemW=Math.min(148, Math.max(110, (W-20)/series.length));
      const legendW=series.length*itemW, lx=(W-legendW)/2;
      const legendY=opts.title?30:16;
      series.forEach((ser,i)=>{{
        const x=lx+i*itemW;
        s+=`<rect x="${{x}}" y="${{legendY}}" width="22" height="3" rx="1" fill="${{ser.color}}"/><text x="${{x+28}}" y="${{legendY+6}}" font-size="11" fill="#52697a">${{ser.name}}</text>`;
      }});
      for(let v=yMax; v>=yMin-1e-9; v-=tickStep){{
        const y=sy(v);
        s+=`<line x1="${{L}}" x2="${{W-R}}" y1="${{y}}" y2="${{y}}" stroke="#e6ebee"/><text x="${{L-8}}" y="${{y+4}}" text-anchor="end" font-size="11" fill="#657786">${{v}}%</text>`;
      }}
      for(const ser of series){{
        let d='', started=false;
        points.forEach((p,i)=>{{
          const val=chartValue(p[ser.key]);
          if(val==null){{ if(!opts.bridgeGaps) started=false; return; }}
          d+=(started?'L':'M')+sx(i)+' '+sy(val)+' ';
          started=true;
        }});
        if(d) s+=`<path d="${{d.trim()}}" fill="none" stroke="${{ser.color}}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>`;
      }}
      points.forEach((p,i)=>{{
        const placed=[];
        for(const ser of series){{
          const raw=p[ser.key];
          const val=chartValue(raw);
          if(val==null) continue;
          const parts=chartRateLabelParts(raw)||chartLabelParts(val, p[ser.key+'Pass'], p[ser.key+'Total']||p[ser.key+'N']);
          const lab=chartRateLabel(raw)||fmtChartRate(val, p[ser.key+'Pass'], p[ser.key+'Total']||p[ser.key+'N']);
          const block=parts&&parts.count?26:14;
          let ty=sy(val)-12;
          for(const prev of placed){{ if(Math.abs(ty-prev)<block) ty=prev-block; }}
          ty=Math.max(block, ty);
          placed.push(ty);
          const pos=valuePos(sx(i));
          s+=`<circle cx="${{sx(i)}}" cy="${{sy(val)}}" r="4.5" fill="${{ser.color}}" stroke="#fff" stroke-width="1.5"><title>${{ser.name}} ${{p.label}} ${{lab}}</title></circle>`;
          s+=rateLabelSvg(pos.x, ty, pos.anchor, ser.color, parts);
        }}
        if(missing(p.two)&&missing(p.full)){{
          s+=`<text x="${{sx(i)}}" y="${{T+plotH/2}}" text-anchor="${{axisAnchor(i)}}" font-size="12" fill="#9aa8b4">—</text>`;
        }}
        const ax=axisAnchor(i);
        const x=sx(i);
        s+=`<text x="${{x}}" y="${{H-42}}" text-anchor="${{ax}}" font-size="12" font-weight="700" fill="#274c68">${{p.label}}</text>`;
        const countLine=p.total?(`样本数 ${{p.total}}`):'';
        const hintLine=p.hint||(p.total?'':'无样本');
        if(countLine) s+=`<text x="${{x}}" y="${{H-26}}" text-anchor="${{ax}}" font-size="11" fill="#7a8d9c">${{countLine}}</text>`;
        if(hintLine) s+=`<text x="${{x}}" y="${{H-12}}" text-anchor="${{ax}}" font-size="11" fill="#7a8d9c">${{hintLine}}</text>`;
      }});
      svg.innerHTML=s;
    }}
    function drawPairLines(svg, labels, series, opts={{}}){{
      if(!svg) return;
      const vb=svg.viewBox && svg.viewBox.baseVal;
      const W=(vb && vb.width)?vb.width:(opts.width||460);
      const H=320;svg.setAttribute("viewBox",`0 0 ${{W}} ${{H}}`);
      const L=40,R=36,T=66,B=42,plotW=W-L-R,plotH=H-T-B;
      const missing=v=>v==null||v==='';
      const nums=series.flatMap(ser=>(ser.values||[]).map(chartValue).filter(v=>v!=null));
      const yMin=50,yMax=100,yRange=50,tickStep=5;
      const sx=i=>L+(labels.length<=1?plotW/2:i*plotW/(labels.length-1));
      const sy=v=>T+plotH*(1-(Number(v)-yMin)/yRange);
      const axisAnchor=i=>{{
        if(labels.length<=1) return 'middle';
        if(i===0) return 'start';
        if(i===labels.length-1) return 'end';
        return 'middle';
      }};
      const valuePos=x=>{{
        if(x<L+36) return {{anchor:'start', x:Math.min(x+8, W-8)}};
        if(x>W-R-36) return {{anchor:'end', x:Math.max(x-8, 8)}};
        return {{anchor:'middle', x}};
      }};
      let s='';
      const itemW=Math.min(96, Math.max(68, (W-16)/Math.max(series.length,1)));
      const legendW=series.length*itemW, lx=(W-legendW)/2;
      series.forEach((ser,i)=>{{
        const x=lx+i*itemW;
        s+=`<rect x="${{x}}" y="16" width="16" height="3" rx="1" fill="${{ser.color}}"/><text x="${{x+22}}" y="22" font-size="11" fill="#52697a">${{ser.name}}</text>`;
      }});
      for(let v=yMax; v>=yMin-1e-9; v-=tickStep){{
        const y=sy(v);
        s+=`<line x1="${{L}}" x2="${{W-R}}" y1="${{y}}" y2="${{y}}" stroke="#e6ebee"/><text x="${{L-8}}" y="${{y+4}}" text-anchor="end" font-size="11" fill="#657786">${{v}}%</text>`;
      }}
      for(const ser of series){{
        let d='', started=false;
        (ser.values||[]).forEach((val,i)=>{{
          const rate=chartValue(val);
          if(rate==null){{ if(!opts.bridgeGaps) started=false; return; }}
          d+=(started?'L':'M')+sx(i)+' '+sy(rate)+' ';
          started=true;
        }});
        if(d) s+=`<path d="${{d.trim()}}" fill="none" stroke="${{ser.color}}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>`;
      }}
      labels.forEach((lab,i)=>{{
        const placed=[];
        for(const ser of series){{
          const raw=(ser.values||[])[i];
          const val=chartValue(raw);
          if(val==null) continue;
          const parts=chartRateLabelParts(raw);
          const text=chartRateLabel(raw);
          const block=parts&&parts.count?26:14;
          let ty=sy(val)-12;
          for(const prev of placed){{ if(Math.abs(ty-prev)<block) ty=prev-block; }}
          ty=Math.max(block, ty);
          placed.push(ty);
          const pos=valuePos(sx(i));
          s+=`<circle cx="${{sx(i)}}" cy="${{sy(val)}}" r="4.5" fill="${{ser.color}}" stroke="#fff" stroke-width="1.5"><title>${{ser.name}} ${{lab}} ${{text}}</title></circle>`;
          s+=rateLabelSvg(pos.x, ty, pos.anchor, ser.color, parts);
        }}
      }});
      labels.forEach((lab,i)=>{{
        s+=`<text x="${{sx(i)}}" y="${{H-14}}" text-anchor="${{axisAnchor(i)}}" font-size="12" fill="#52697a">${{lab}}</text>`;
      }});
      svg.innerHTML=s;
    }}
    const MIN_BATCH_SAMPLE=50;
    function batchValues(batches, key){{
      return batches.map(b=>{{
        const v=b[key];
        if(v==null||v==='') return null;
        if(typeof v==='object') return (v.rate==null||v.rate===''||Number(v.total)<MIN_BATCH_SAMPLE)?null:{{rate:Number(v.rate),pass:v.pass,total:v.total}};
        return Number(v);
      }});
    }}
    function fmtRateCount(stat, digits=2){{
      if(stat==null||stat==='') return '-';
      if(typeof stat==='object'){{
        if(stat.rate==null||stat.rate===''||!stat.total) return '-';
        if(Number(stat.total)<MIN_BATCH_SAMPLE) return '<span class="short">样本不足，不纳入</span><span class="n">（'+stat.total+'只）</span>';
        return '<span class="rate">'+Number(stat.rate).toFixed(digits)+'%</span><span class="n">（'+stat.pass+'/'+stat.total+'）</span>';
      }}
      return Number(stat).toFixed(digits)+'%';
    }}
    function renderBatchCharts(batches, kind='Two', sfx=''){{
      const labels=batches.map(b=>b.label);
      const svgs=[
        document.querySelector('#batchChartAll'+sfx),
        document.querySelector('#batchChartFront'+sfx),
        document.querySelector('#batchChartRear'+sfx)
      ];
      if(!batches.length){{
        const empty='<text x="230" y="150" text-anchor="middle" fill="#617487">本次无法按编号日期识别批次。</text>';
        svgs.forEach(svg=>{{ if(svg) svg.innerHTML=empty; }});
        return;
      }}
      drawPairLines(svgs[0], labels, [
        {{name:'前减', color:'#2878b5', values:batchValues(batches,'front'+kind)}},
        {{name:'后减', color:'#2c8c63', values:batchValues(batches,'rear'+kind)}}
      ], {{bridgeGaps:true}});
      drawPairLines(svgs[1], labels, [
        {{name:'前左', color:'#5b8def', values:batchValues(batches,'frontLeft'+kind)}},
        {{name:'前右', color:'#8a6bb8', values:batchValues(batches,'frontRight'+kind)}}
      ], {{bridgeGaps:true}});
      drawPairLines(svgs[2], labels, [
        {{name:'后左', color:'#3aa38a', values:batchValues(batches,'rearLeft'+kind)}},
        {{name:'后右', color:'#c55252', values:batchValues(batches,'rearRight'+kind)}}
      ], {{bridgeGaps:true}});
    }}
    function machineKey(name){{
      const text=String(name||'').trim();
      if(/产线示工机左工位|^产线左/.test(text)) return '产线左';
      if(/产线示工机右工位|^产线右/.test(text)) return '产线右';
      if(text==='产线示工机'||text==='产线') return '产线';
      const m=text.match(/([123])号机/);
      return m?(m[1]+'号机'):text;
    }}
    function devicePoints(devices, productFilter){{
      const by={{}};
      for(const d of devices){{
        if(productFilter && (d.product||'')!==productFilter) continue;
        const key=machineKey(d.device);
        if(!key) continue;
        if(!by[key]) by[key]={{twoPass:0,twoN:0,fullPass:0,fullN:0,total:0,products:[]}};
        const rec=by[key];
        rec.total+=Number(d.count)||0;
        if(d.product) rec.products.push(d.product);
        if(d.two && d.two.rate!=null && d.two.rate!==''){{ rec.twoPass+=Number(d.two.pass)||0; rec.twoN+=Number(d.count)||0; }}
        if(d.full && d.full.rate!=null && d.full.rate!==''){{ rec.fullPass+=Number(d.full.pass)||0; rec.fullN+=Number(d.count)||0; }}
      }}
      const order=['1号机','2号机','3号机'];
      const extras=Object.keys(by).filter(k=>!order.includes(k)).sort();
      return [...order, ...extras].map(label=>{{
        const rec=by[label];
        if(!rec||!rec.total){{
          return {{label, two:null, full:null, total:0, hint: productFilter?('无'+productFilter+'样本'):'无样本'}};
        }}
        const uniq=[...new Set(rec.products)];
        let hint='';
        if(!productFilter && uniq.length===1) hint='仅'+uniq[0];
        return {{
          label,
          two: rec.twoN? {{rate:rec.twoPass/rec.twoN*100, pass:rec.twoPass, total:rec.twoN}} : null,
          full: rec.fullN? {{rate:rec.fullPass/rec.fullN*100, pass:rec.fullPass, total:rec.fullN}} : null,
          total: rec.total,
          hint
        }};
      }});
    }}
    function crossStat(g, key){{
      if(!g||!g.count) return null;
      return {{rate:100*g[key]/g.count, pass:g[key], total:g.count}};
    }}
    function renderDeviceCross(devices){{
      const sideTable=document.querySelector('#deviceSideTable');
      if(!sideTable) return;
      const sides=['前左','前右','后左','后右'];
      const machines=['1号机','2号机','3号机'];
      const extra=[...new Set(devices.map(d=>machineKey(d.device)).filter(k=>k&&!machines.includes(k)))];
      const mLabels=machines.concat(extra);
      const sideAgg={{}};
      for(const d of devices){{
        const m=machineKey(d.device);
        for(const [side,g] of Object.entries(d.sides||{{}})){{
          const k=m+'|'+side; const a=sideAgg[k]||(sideAgg[k]={{count:0,two:0,full:0}});
          a.count+=g.count; a.two+=g.two; a.full+=g.full;
        }}
      }}
      const sideRows=[];
      for(const m of mLabels) for(const side of sides){{
        const a=sideAgg[m+'|'+side]; if(!a) continue;
        sideRows.push([m, side, a.count, fmtRateCount(crossStat(a,'two')), fmtRateCount(crossStat(a,'full'))]);
      }}
      fillSummaryTable(sideTable, ['设备','图号','样本数','两电两速合格率','全电全速合格率'], sideRows);
      const colors={{'前左':'#5b8def','前右':'#8a6bb8','后左':'#3aa38a','后右':'#c55252'}};
      const val=(m,side,key)=>{{const st=crossStat(sideAgg[m+'|'+side],key);return (!st||st.total<MIN_BATCH_SAMPLE)?null:{{rate:st.rate,pass:st.pass,total:st.total}}}};
      [['two','#deviceSideChartTwo'],['full','#deviceSideChartFull']].forEach(([key,id])=>{{
        drawPairLines(document.querySelector(id), mLabels, sides.map(side=>({{name:side,color:colors[side],values:mLabels.map(m=>val(m,side,key))}})), {{bridgeGaps:true}});
      }});
      const cols=[];
      for(const product of ['前减','后减']) for(const m of mLabels){{
        const rows=devices.filter(d=>machineKey(d.device)===m&&(d.product||'')===product);
        if(rows.length) cols.push({{label:m+product, rows}});
      }}
      const dates=[...new Set(devices.flatMap(d=>Object.keys(d.batches||{{}})))].sort();
      const agg=(col,date)=>{{const a={{count:0,two:0,full:0}};for(const d of col.rows){{const g=(d.batches||{{}})[date];if(g){{a.count+=g.count;a.two+=g.two;a.full+=g.full}}}}return a.count?a:null}};
      [['two','#deviceBatchTableTwo'],['full','#deviceBatchTableFull']].forEach(([key,id])=>{{
        fillSummaryTable(document.querySelector(id), ['日期'].concat(cols.map(c=>c.label)), dates.map(date=>[date].concat(cols.map(c=>fmtRateCount(crossStat(agg(c,date),key))))));
      }});
    }}
    function renderReport2(){{
      if(report2Rendered||!document.querySelector('#deviceTable'))return;
      report2Rendered=true;
      const devices=META.devices||[];
      const batches=META.batches||[];
      const policy=META.lineFirstPolicy||{{}};
      const banner=document.querySelector('#linePolicyBanner');
      if(banner){{
        const serials=Number(policy.serials||0);
        const dropped=Number(policy.droppedRows||0);
        banner.hidden=!(serials>0||dropped>0);
      }}
      if(!devices.length){{
        const empty='<text x="230" y="160" text-anchor="middle" fill="#617487">未按设备文件夹导入，暂无设备对比。</text>';
        ['#deviceChartTwo','#deviceChartFull'].forEach(id=>{{const el=document.querySelector(id);if(el) el.innerHTML=empty;}});
      }} else {{
        fillSummaryTable(document.querySelector('#deviceTable'),
          ['设备','产品','样本数','两电两速合格数','两电两速合格率','全电全速合格数','全电全速合格率'],
          devices.map(d=>[d.device,d.product||'',d.count,d.two.pass,fmtRate(d.two.rate),d.full.pass,fmtRate(d.full.rate)]));
        const note=document.querySelector('#deviceNote');
        if(note && META.deviceNote) note.textContent=META.deviceNote;
        const machines=['1号机','2号机','3号机'];
        const extra=[...new Set(devices.map(d=>machineKey(d.device)).filter(k=>k&&!machines.includes(k)))];
        const mLabels=machines.concat(extra);
        const pick=(product,key)=>{{const pts=devicePoints(devices,product);return mLabels.map(m=>{{const p=pts.find(x=>x.label===m);return p?p[key]:null}})}};
        drawPairLines(document.querySelector('#deviceChartTwo'), mLabels, [
          {{name:'前减', color:'#2878b5', values:pick('前减','two')}},
          {{name:'后减', color:'#2c8c63', values:pick('后减','two')}}
        ], {{bridgeGaps:true}});
        drawPairLines(document.querySelector('#deviceChartFull'), mLabels, [
          {{name:'前减', color:'#2878b5', values:pick('前减','full')}},
          {{name:'后减', color:'#2c8c63', values:pick('后减','full')}}
        ], {{bridgeGaps:true}});
      }}
      renderDeviceCross(devices);
      const lineCmp=META.lineVsSiqi;
      const lineFold=document.querySelector('#lineSiqiFold');
      const lineTable=document.querySelector('#lineSiqiTable');
      const lineNote=document.querySelector('#lineSiqiNote');
      if(lineFold && lineCmp && (lineCmp.positions||[]).length){{
        lineFold.hidden=false;
        if(lineNote) lineNote.textContent=lineCmp.note||'';
        const cell=s=> (s && s.text) ? s.text : '-';
        const rows=[];
        for(const pos of lineCmp.positions||[]){{
          const two=pos.two||{{}}, full=pos.full||{{}};
          rows.push([pos.position||'', '两电两速', pos.paired??0, cell(two.line), cell(two.siqi), cell(two.intersection), cell(two.union)]);
          rows.push([pos.position||'', '全电全速', pos.paired??0, cell(full.line), cell(full.siqi), cell(full.intersection), cell(full.union)]);
        }}
        fillSummaryTable(lineTable, ['产品','判定口径','配对数','产线合格率','思齐合格率','交集','并集'], rows);
      }} else if(lineFold){{
        lineFold.hidden=true;
      }}
      function dashCell(value, paired){{
        if(!paired) return '-';
        if(value===null||value===undefined) return '-';
        return String(value);
      }}
      function fmtForce(v){{
        if(v===null||v===undefined||v==='') return '-';
        const n=Number(v);
        if(!Number.isFinite(n)) return String(v);
        const sign=n<0?'-':'';
        let [a,b]=String(Math.abs(n)).split('.');
        let grouped='';
        while(a.length>3){{grouped=','+a.slice(-3)+grouped;a=a.slice(0,-3);}}
        grouped=a+grouped;
        return sign+grouped+(b?'.'+b:'');
      }}
      function forceUpperLower(lsl,usl){{
        if(lsl==null||usl==null) return [null,null];
        return Math.abs(usl)>=Math.abs(lsl)?[usl,lsl]:[lsl,usl];
      }}
      function forceOut(v,lsl,usl){{
        if(v==null||lsl==null||usl==null) return null;
        const lo=Math.min(Math.abs(lsl),Math.abs(usl)), hi=Math.max(Math.abs(lsl),Math.abs(usl)), force=Math.abs(v);
        if(force>hi) return 'high';
        if(force<lo) return 'low';
        return 'in';
      }}
      function forceExcess(v,lsl,usl){{
        if(v==null||lsl==null||usl==null) return 0;
        const lo=Math.min(Math.abs(lsl),Math.abs(usl)), hi=Math.max(Math.abs(lsl),Math.abs(usl)), force=Math.abs(v);
        if(force>hi) return force-hi;
        if(force<lo) return lo-force;
        return 0;
      }}
      function paintForceCell(cell,v,lsl,usl){{
        if(v==null){{cell.textContent='-';return;}}
        cell.textContent=fmtForce(v);
        const side=forceOut(v,lsl,usl);
        if(side!=='high'&&side!=='low') return;
        const tag=document.createElement('span');
        tag.className='tag';
        tag.textContent=(side==='high'?'超上限 ':'超下限 ')+fmtForce(forceExcess(v,lsl,usl))+' N';
        cell.append(tag);
        cell.style.background=side==='high'?'#FF3939':'#FFFF00';
      }}
      const retest=META.retest||{{}};
      const retestTable=document.querySelector('#retestTable');
      const retestConclusion=document.querySelector('#retestConclusion');
      const retestNote=document.querySelector('#retestNote');
      if(retestConclusion) retestConclusion.textContent=retest.conclusion||'';
      const retestRows=[];
      const comparisons=[];
      (retest.positions||[]).forEach(pos=>{{
        const views=(pos.views&&pos.views.length)?pos.views:((pos.full||pos.two)?[{{title:pos.position,paired:pos.paired,full:pos.full,two:pos.two}}]:[]);
        views.forEach(view=>{{
          const paired=view.paired||0;
          [['全电全速', view.full],['两电两速', view.two]].forEach(([crit, block])=>{{
            const b=block||{{}};
            comparisons.push([view,crit]);
            retestRows.push([
              view.title||pos.position||'',
              crit,
              paired?String(paired):'-',
              dashCell(b.bothPass, paired),
              dashCell(b.bothFail, paired),
              dashCell(b.lineFailSiqiPass, paired),
              dashCell(b.linePassSiqiFail, paired)
            ]);
          }});
        }});
      }});
      if(retestTable){{
        fillSummaryTable(retestTable, ['产品','判定口径','配对数','两边都合格','两边都不合格','产线不合格、思齐合格','产线合格、思齐不合格'], retestRows);
      }}
      if(retestTable) Array.from(retestTable.tBodies[0].rows).forEach((row,i)=>{{
        const [view,crit]=comparisons[i];
        const field=crit==='两电两速'?'two':'full';
        for(const col of [5,6]){{
          const pairs=(view.pairs||[]).filter(p=>Boolean(p.flags[0][field])===(col===6)&&Boolean(p.flags[1][field])===(col===5));
          if(!pairs.length)continue;
          const btn=document.createElement('button');btn.textContent=pairs.length+' · 明细';
          row.cells[col].replaceChildren(btn);
          btn.onclick=()=>{{
            const dialog=document.createElement('dialog');
            dialog.className='compare-dialog';
            const head=document.createElement('div');head.className='compare-head';
            const titles=document.createElement('div');
            const heading=document.createElement('h2');
            heading.textContent=(view.title||'')+' · '+crit;
            const sub=document.createElement('p');sub.className='sub';sub.textContent=pairs.length+' 只';
            titles.append(heading,sub);
            const close=document.createElement('button');close.type='button';close.className='compare-close';
            close.textContent='关闭';close.onclick=()=>dialog.close();
            head.append(titles,close);
            const body=document.createElement('div');body.className='compare-body';
            dialog.append(head,body);
            const leftLabel=view.leftLabel?view.leftLabel+'最优':'产线最优';
            const rightLabel=view.rightLabel?view.rightLabel+'最优':'思齐最优';
            for(const p of pairs){{
              const unit=document.createElement('section');unit.className='compare-unit';
              const sh=document.createElement('h3');sh.textContent=p.serial+' · '+crit;unit.append(sh);
              const wrap=document.createElement('div');wrap.className='compare-table-wrap';
              const table=document.createElement('table');table.className='compare-table';
              const thead=document.createElement('thead');const hr=document.createElement('tr');
              for(const name of ['电流','方向','速度 (m/s)','下限','上限',leftLabel,rightLabel,'对照']){{
                const th=document.createElement('th');th.textContent=name;hr.append(th);
              }}
              thead.append(hr);table.append(thead);
              const tb=document.createElement('tbody');
              for(const c of ['0.03A','1.1A','1.9A'])for(let k=0;k<12;k++){{
                if(field==='two'&&(c==='1.1A'||![1,4,7,10].includes(k)))continue;
                const r=tb.insertRow();
                r.insertCell().textContent=c;
                r.insertCell().textContent=k<6?'复原':'压缩';
                r.insertCell().textContent=String([0.052,0.131,0.262,0.393,0.524,1.048][k%6]);
                const specs=p.sides.map(side=>side[c]?.specs?.[k]);
                const spec=specs.find(s=>s&&s.lsl!=null&&s.usl!=null)||specs[0]||{{}};
                const [upper,lower]=forceUpperLower(spec.lsl,spec.usl);
                r.insertCell().textContent=lower==null?'-':fmtForce(lower);
                r.insertCell().textContent=upper==null?'-':fmtForce(upper);
                const values=p.sides.map(side=>{{
                  const v=side[c]?.values?.[k], s=side[c]?.specs?.[k]||spec, cell=r.insertCell();
                  paintForceCell(cell,v,s?.lsl,s?.usl);
                  return v;
                }});
                const missing=values.some(v=>v==null);
                let cmp='-';
                if(!missing){{
                  const delta=k<6?values[1]-values[0]:Math.abs(values[1])-Math.abs(values[0]);
                  if(delta===0) cmp='相同';
                  else if(k<6) cmp=delta>0?'复原升高':'复原降低';
                  else cmp=delta>0?'压缩阻尼力变大':'压缩阻尼力变小';
                }}
                r.insertCell().textContent=cmp;
              }}
              table.append(tb);wrap.append(table);unit.append(wrap);body.append(unit);
            }}
            document.body.append(dialog);dialog.onclose=()=>dialog.remove();dialog.showModal();
          }};
        }}
      }});
      const batchCols=(name)=>['日期','前减'+name,'后减'+name,'前左'+name,'前右'+name,'后左'+name,'后右'+name];
      const batchRow=(b,kind)=>[b.label,fmtRateCount(b['front'+kind]),fmtRateCount(b['rear'+kind]),fmtRateCount(b['frontLeft'+kind]),fmtRateCount(b['frontRight'+kind]),fmtRateCount(b['rearLeft'+kind]),fmtRateCount(b['rearRight'+kind])];
      const batchNote=document.querySelector('#batchNote');
      if(!batches.length){{
        batchNote.textContent='本次无法按编号日期识别多个批次。曲线图与表格中百分比旁均标注合格数/测量总数；没有样本时显示 “-”。';
      }} else if(batches.length===1){{
        batchNote.textContent=`本次按编号日期仅识别到一个主批次 ${{batches[0].label}}；分别展示两电两速和全电全速的前/后/左右对比。曲线图与表格中百分比旁均标注合格数/测量总数。某类没有样本时不画点，前后有数据的批次直接连线看趋势，不以 0% 绘制。`;
      }} else {{
        batchNote.textContent='按产品编号中的日期分组，分别展示两电两速和全电全速合格率随批次变化（真实可解析日期，非示意）。曲线图与表格中百分比旁均标注合格数/测量总数。某批次没有该类样本时，不画点，前后有数据的批次直接连线看趋势，不以 0% 绘制。';
      }}
      [['Two','两电两速',''],['Full','全电全速','Full']].forEach(([kind,name,sfx])=>{{
        fillSummaryTable(document.querySelector('#batchTable'+sfx), batchCols(name), batches.map(b=>batchRow(b,kind)));
      }});
      renderBatchCharts(batches,'Two','');
      renderBatchCharts(batches,'Full','Full');
      updateDifferenceVisibility();
    }}
    function updateDifferenceVisibility(){{
      const keys=window.__batchKeys||[];
      const batches=(META.batches||[]).filter(b=>!keys.length||keys.includes(b.id||b.label));
      const paired=(META.retest?.positions||[]).some(pos=>(pos.views||[]).some(v=>v.kind==='line_vs_siqi'&&
        (keys.length?(v.pairs||[]).some(p=>keys.includes(p.batch)):v.paired>0)));
      for(const [id,empty,label] of [['batchFold',batches.length<2,'无批次数据'],['productRetestFold',!paired,'无复测数据']]){{
        const section=document.getElementById(id);if(!section)continue;
        let msg=section.querySelector('.empty-message');
        if(!msg){{msg=document.createElement('p');msg.className='empty-message';section.append(msg);}}
        for(const child of section.children)if(child!==msg&&child.tagName!=='H2')child.hidden=empty;
        msg.hidden=!empty;msg.textContent=!paired&&batches.length<2?'无批次和复测数据':label;
      }}
    }}
    selectPage('pass');
    document.querySelectorAll('.fold-toggle').forEach(btn=>{{
      btn.addEventListener('click',()=>{{
        const block=btn.closest('.fold-block');
        if(!block)return;
        const collapsed=block.classList.toggle('is-collapsed');
        btn.setAttribute('aria-expanded',String(!collapsed));
        btn.textContent=collapsed?'展开':'折叠';
      }});
    }});
    </script></body></html>'''


    def _check_combined_js(page: str) -> None:
        start = page.rfind("<script>")
        end = page.rfind("</script>")
        if start < 0 or end <= start:
            raise RuntimeError("combined report is missing main script")
        js = page[start + 8:end]
        stack = []
        in_s = None
        esc = False
        line = 1
        for ch in js:
            if ch == "\n":
                line += 1
                esc = False
                continue
            if in_s:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == in_s:
                    in_s = None
                continue
            if ch in ("'", '"', "`"):
                in_s = ch
                continue
            if ch in "{[(":
                stack.append((ch, line))
            elif ch in "}])":
                if not stack:
                    raise RuntimeError(f"combined report JS has a syntax error: extra {ch} at line {line}")
                open_ch, _ = stack.pop()
                pairs = {"{": "}", "[": "]", "(": ")"}
                if pairs[open_ch] != ch:
                    raise RuntimeError(f"combined report JS has a syntax error: mismatched {open_ch}...{ch} at line {line}")
        if stack:
            raise RuntimeError(f"combined report JS has a syntax error: unclosed {stack[-1][0]} at line {stack[-1][1]}")

    page = page.replace('两点两速', '两电两速').replace('两点全速', '两电全速')
    _check_combined_js(page)
    if not page.startswith('<!doctype html>'):
        raise RuntimeError('combined report is missing doctype')
    if "frame.srcdoc=source" not in page or "ensureFrame(activeView)" not in page:
        raise RuntimeError('combined report is missing lazy iframe restore script')
    if args.variant == 'tune' and '模拟预测' not in page:
        raise RuntimeError('combined tune report is missing 虚拟预测与调整 panel')
    if 'DecompressionStream' in page:
        raise RuntimeError('combined report unexpectedly contains DecompressionStream')
    OUTPUT.write_text(page, encoding='utf-8')
    size = OUTPUT.stat().st_size
    if size < 200:
        raise RuntimeError(f'combined report too small: {OUTPUT} ({size} bytes)')
    with OUTPUT.open('r', encoding='utf-8') as handle:
        head = handle.read(64)
    if not head.startswith('<!doctype html>'):
        raise RuntimeError(f'combined report header check failed: {OUTPUT}')
    old_staging = OUTPUT.with_name(OUTPUT.stem + '.staging.html')
    old_staging.unlink(missing_ok=True)
    _pack_results.append({'output': str(OUTPUT), 'bytes': size, 'variant': args.variant, 'frontBytes': len(FRONT.encode()), 'rearBytes': len(REAR.encode())})

print(_pack_results if args.tune_output else _pack_results[0])
