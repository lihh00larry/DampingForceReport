#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
阻尼力可视化工具 - Web 版
Damping Force Visualizer - Flask Web Application

与桌面版（PyQt6V04）功能对等：
1. DPD / CSV 多文件解析（含 Run Info 日期提取）
2. 特征曲线 / 位移-阻尼力 / 速度-阻尼力三图
3. 合并显示 & 分别显示（每文件独立图表）
4. 五标签页：主视图 / 特征曲线 / 位移-阻尼力 / 速度-阻尼力 / 数据表格
5. 导出 HTML 报告 / 导出特征曲线 CSV / 批量导出 ZIP
"""

from __future__ import annotations

import io
import os
import json
import re
import uuid
import zipfile
import base64
import html
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import quote
from version import APP_VERSION

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

matplotlib.rcParams["font.sans-serif"] = [
    "Microsoft YaHei",
    "SimHei",
    "Arial Unicode MS",
    "DejaVu Sans",
]
matplotlib.rcParams["axes.unicode_minus"] = False

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from flask import (
    Flask,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or "df-webapp-local-2026"
app.jinja_env.globals["app_version"] = APP_VERSION

MODE_MTS = "mts"
MODE_SIQI = "siqi"
MODE_PROD = "prod"
MODE_PQ = "pq"
MODE_PRODUCTION_EXCEL = "production_excel"
MODE_BATCH_ANALYSIS = "batch_analysis"
MODE_META: dict[str, dict[str, Any]] = {
    MODE_BATCH_ANALYSIS: {
        "label": "阻尼力批次数据分析 1.7.23",
        "desc": "完整集成便携版：Excel/TXT 数据校验、数据整理、批次与机台分析、产品配置及正式/调教报告。",
        "file_accept": ".xlsx,.xlsm,.txt",
        "upload_hint": "在独立分析模块中分批追加思奇与产线原始数据。",
        "allow_folder": False,
    },
    MODE_PRODUCTION_EXCEL: {
        "label": "产线阻尼力 Excel 分析",
        "desc": "按产品条码分析多电流速度—阻尼力，压缩力负值、整件判定、原始数据编辑及修订追溯。",
        "file_accept": ".xlsx",
        "upload_hint": "支持多个产线 Excel 本地追加导入，并可保存带数据的完整离线 HTML。",
        "allow_folder": False,
    },
    MODE_PQ: {
        "label": "PQ流量数据分析",
        "desc": "四点上下限与三电流流量—压力分析，支持产品分组、零件关联、编辑和导出。",
        "file_accept": ".xlsx",
        "upload_hint": "支持单个、多个 Excel 或文件夹（包含全部子文件夹），追加导入或清空后重导入。",
        "allow_folder": True,
    },
    MODE_MTS: {
        "label": "MTS力值文件",
        "desc": "当前版本功能：处理 .dpd 文件并输出完整图表。",
        "file_accept": ".dpd",
        "upload_hint": "支持 .dpd（MTS DPD 格式）；选择文件夹时将自动跳过无关文件",
        "allow_folder": True,
    },
    MODE_SIQI: {
        "label": "思奇力值文件",
        "desc": "支持 Result.txt 文件或文件夹递归处理。",
        "file_accept": ".txt",
        "upload_hint": "支持 Result.txt 文件；也支持选择文件夹递归查找 Result.txt",
        "allow_folder": True,
    },
    MODE_PROD: {
        "label": "产线力值文件",
        "desc": "处理产线 CSV，自动解析带[↑]/[↓]偏差的力值单元格。",
        "file_accept": ".csv",
        "upload_hint": "仅支持 .csv 文件上传（当前按段号自动配对速度-力值）",
        "allow_folder": False,
    },
}

# In-memory data store for export endpoints (single-user local app)
_data_store: dict[str, dict[str, Any]] = {}

COLORS = px.colors.qualitative.Plotly
PLOTLY_JS_PATH = Path(__file__).resolve().parent / "static" / "plotly.js"


def _get_store_entry(sid: str | None) -> dict[str, Any] | None:
    if not sid:
        return None
    entry = _data_store.get(sid)
    if not entry:
        return None
    if isinstance(entry, list):
        # Backward compatibility for old sessions.
        entry = {
            "datasets": entry,
            "ref_curves": [],
            "ref_tables": [],
            "custom_cols": {},
            "custom_col_order": [],
        }
        _data_store[sid] = entry
    entry.setdefault("datasets", [])
    entry.setdefault("ref_curves", [])
    entry.setdefault("ref_tables", [])
    entry.setdefault("custom_cols", {})
    entry.setdefault("custom_col_order", list(entry.get("custom_cols", {}).keys()))
    return entry


def _select_datasets(datasets: list[dict], active_ids: list[str] | None) -> list[dict]:
    if not active_ids:
        return datasets
    active = set(active_ids)
    return [d for d in datasets if d.get("id") in active]


def _ordered_custom_cols(entry: dict[str, Any]) -> dict[str, dict[str, str]]:
    custom_cols: dict[str, dict[str, str]] = entry.get("custom_cols", {})
    order: list[str] = entry.get("custom_col_order", [])
    if not order:
        order = list(custom_cols.keys())
    seen = set()
    ordered_names: list[str] = []
    for name in order:
        if name in custom_cols and name not in seen:
            ordered_names.append(name)
            seen.add(name)
    for name in custom_cols.keys():
        if name not in seen:
            ordered_names.append(name)
    entry["custom_col_order"] = ordered_names
    return {name: custom_cols[name] for name in ordered_names}


def _read_local_plotly_js() -> str:
    if not PLOTLY_JS_PATH.exists():
        return ""
    return PLOTLY_JS_PATH.read_text(encoding="utf-8", errors="ignore")


def _download_filename(base_name: str, ext: str) -> str:
    return f"{base_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"


def _as_negative_compression(value: Any) -> float | None:
    num = _to_float_safe(value)
    if num is None:
        return None
    return -abs(float(num))


def _empty_rawdata_df() -> pd.DataFrame:
    return pd.DataFrame(columns=["Speed", "t", "s", "v", "df"])


def _get_analysis_mode() -> str | None:
    mode = str(session.get("analysis_mode") or "").strip().lower()
    return mode if mode in MODE_META else None


def _mode_page_context(mode: str) -> dict[str, Any]:
    meta = MODE_META[mode]
    parsed_label = "个文件"
    if mode == MODE_SIQI:
        parsed_label = "个思奇结果文件"
    elif mode == MODE_PROD:
        parsed_label = "行产线数据"
    return {
        "analysis_mode": mode,
        "analysis_mode_label": meta["label"],
        "analysis_mode_desc": meta["desc"],
        "parsed_count_label": parsed_label,
        "upload_hint": meta["upload_hint"],
        "file_accept": meta["file_accept"],
        "allow_folder_upload": bool(meta["allow_folder"]),
    }


def _set_download_headers(resp, content_type: str, filename: str):
    # Keep both filename and filename* for better browser compatibility with non-ASCII names.
    # The plain filename must stay ASCII-safe to avoid WSGI header encoding issues.
    stem, dot, ext = filename.rpartition(".")
    if dot:
        base = stem
        suffix = ext
    else:
        base = filename
        suffix = ""
    ascii_base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "download"
    ascii_name = f"{ascii_base}.{suffix}" if suffix else ascii_base
    resp.headers["Content-Type"] = content_type
    resp.headers["Content-Disposition"] = (
        f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename)}'
    )
    return resp


def _active_ids_from_arg(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]


def _selected_or_all_datasets(entry: dict[str, Any], active_ids_raw: str | None) -> list[dict]:
    datasets = _deserialize(entry["datasets"])
    selected = _select_datasets(datasets, _active_ids_from_arg(active_ids_raw))
    return selected if selected else datasets


def _build_page_context(
    datasets: list[dict],
    plot_backend: str,
    ref_curves: list[dict],
    ref_tables: list[dict],
    custom_cols: dict[str, dict[str, str]],
    mode: str,
) -> dict[str, Any]:
    charts_main = _build_chart_payload(datasets, plot_backend, ref_curves, "main")
    # Keep first render lightweight: non-main tabs are fetched on demand.
    charts_curve: dict[str, Any] = {}
    charts_sdf: dict[str, Any] = {}
    charts_vdf: dict[str, Any] = {}
    summary_rows = build_summary_rows(datasets, custom_cols, mode)
    return {
        "has_data": True,
        "analysis_mode": mode,
        "plot_backend": plot_backend,
        "parsed_count": len(datasets),
        "summary_rows": summary_rows,
        "summary_table_html": build_summary_table_html(summary_rows, custom_cols, mode),
        "custom_col_names": list(custom_cols.keys()),
        "ref_curves": ref_curves,
        "ref_tables": ref_tables,
        "main_curve_html": charts_main.get("main_curve_html", ""),
        "main_sdf_html": charts_main.get("main_sdf_html", ""),
        "main_vdf_html": charts_main.get("main_vdf_html", ""),
        "curve_tab_html": charts_curve.get("curve_tab_html", ""),
        "sdf_merged_html": charts_sdf.get("sdf_merged_html", ""),
        "sdf_separate_items": charts_sdf.get("sdf_separate_items", []),
        "vdf_merged_html": charts_vdf.get("vdf_merged_html", ""),
        "vdf_separate_items": charts_vdf.get("vdf_separate_items", []),
        "table_html": build_table_html(datasets, custom_cols, mode),
    }


def _siqi_col_order(columns: list[str]) -> list[str]:
    r_df_cols = sorted([c for c in columns if c.startswith("R_DF_")], key=_spd)
    c_df_cols = sorted([c for c in columns if c.startswith("C_DF_")], key=_spd)
    known = set(r_df_cols + c_df_cols)
    rest = [c for c in columns if c not in known]
    return r_df_cols + c_df_cols + rest


def _ref_curves_to_csv(ref_curves: list[dict]) -> str:
    rows: list[dict[str, Any]] = []
    for ref in ref_curves:
        name = str(ref.get("name") or "标准曲线").strip() or "标准曲线"
        color = str(ref.get("color") or "#e63946").strip() or "#e63946"
        dash = str(ref.get("dash") or "dash").strip() or "dash"
        for p in ref.get("points") or []:
            try:
                v = float(p.get("v", ""))
                r_df = float(p.get("r_df", ""))
                c_df_raw = float(p.get("c_df", ""))
            except Exception:
                continue
            c_df = _as_negative_compression(c_df_raw)
            if c_df is None:
                continue
            rows.append({
                "名称": name,
                "曲线名称": name,
                "颜色": color,
                "线型": dash,
                "速度": v,
                "复原力值": r_df,
                "压缩力值": c_df,
            })
    if not rows:
        rows.append({
            "名称": "案例曲线A",
            "曲线名称": "案例曲线A",
            "颜色": "#e63946",
            "线型": "dash",
            "速度": 0.05,
            "复原力值": 1000,
            "压缩力值": 800,
        })
    df = pd.DataFrame(rows)
    # Keep the new field first while preserving backward compatibility field.
    cols = ["名称", "曲线名称", "颜色", "线型", "速度", "复原力值", "压缩力值"]
    return df[cols].to_csv(index=False)


def _normalize_dash(v: Any) -> str:
    txt = str(v or "").strip().lower()
    return txt if txt in {"dash", "solid", "dot"} else "dash"


def _normalize_hex_color(v: Any) -> str:
    txt = str(v or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", txt):
        return txt.lower()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", txt):
        return "#" + txt[1] * 2 + txt[2] * 2 + txt[3] * 2
    return "#e63946"


def _sanitize_table_rows(rows: Any, rs_count: int, cs_count: int) -> list[dict]:
    if not isinstance(rows, list):
        return []
    out: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        typ = str(row.get("type") or "standard").strip().lower()
        if typ not in {"speed", "standard"}:
            typ = "standard"
        rs_raw = row.get("rs")
        cs_raw = row.get("cs")
        rs = list(rs_raw) if isinstance(rs_raw, list) else []
        cs = list(cs_raw) if isinstance(cs_raw, list) else []
        rs = (rs + [""] * rs_count)[:rs_count]
        cs = (cs + [""] * cs_count)[:cs_count]
        out.append({
            "type": typ,
            "name": str(row.get("name") or "").strip(),
            "current": str(row.get("current") or "").strip(),
            "note": str(row.get("note") or "").strip(),
            "color": _normalize_hex_color(row.get("color")),
            "dash": _normalize_dash(row.get("dash")),
            "rs": rs,
            "cs": cs,
        })
    return out


def _sanitize_ref_table(raw: dict[str, Any]) -> dict[str, Any]:
    rs_count = int(raw.get("rs_count") or 5)
    cs_count = int(raw.get("cs_count") or 5)
    rs_count = max(1, min(20, rs_count))
    cs_count = max(1, min(20, cs_count))
    rows = _sanitize_table_rows(raw.get("rows"), rs_count, cs_count)
    return {
        "id": str(raw.get("id") or str(uuid.uuid4())),
        "table_name": str(raw.get("table_name") or "力值标准表").strip() or "力值标准表",
        "rs_count": rs_count,
        "cs_count": cs_count,
        "rows": rows,
    }


def _default_ref_table() -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "table_name": "案例力值标准表",
        "rs_count": 5,
        "cs_count": 5,
        "rows": [
            {
                "type": "speed",
                "name": "速度",
                "current": "",
                "note": "",
                "color": "#e63946",
                "dash": "dash",
                "rs": ["0.05", "0.13", "0.26", "0.52", "1.05"],
                "cs": ["0.05", "0.13", "0.26", "0.52", "1.05"],
            },
            {
                "type": "standard",
                "name": "案例曲线A",
                "current": "1.0A",
                "note": "示例",
                "color": "#e63946",
                "dash": "dash",
                "rs": ["1000", "1300", "1600", "2100", "2600"],
                "cs": ["-800", "-1050", "-1280", "-1700", "-2100"],
            },
        ],
    }


def _ref_tables_to_curves(ref_tables: list[dict]) -> list[dict]:
    """支持多速度行：
    - 若标准行对应速度组一致，可共享同一速度行。
    - 若不一致，可在表中新增速度行，后续标准行自动绑定到最近速度行。
    """
    curves: list[dict] = []
    for table in ref_tables:
        if not isinstance(table, dict):
            continue
        safe = _sanitize_ref_table(table)
        rows = safe.get("rows", [])
        if not rows:
            continue

        current_speed_row: dict[str, Any] | None = None
        for row in rows:
            row_type = row.get("type")
            if row_type == "speed":
                current_speed_row = row
                continue
            if row_type != "standard" or current_speed_row is None:
                continue

            points: list[dict[str, float]] = []
            max_n = max(safe["rs_count"], safe["cs_count"])
            for i in range(max_n):
                rs_v = _to_float_safe(current_speed_row.get("rs", [""])[i] if i < len(current_speed_row.get("rs", [])) else "")
                cs_v = _to_float_safe(current_speed_row.get("cs", [""])[i] if i < len(current_speed_row.get("cs", [])) else "")
                v = rs_v if rs_v is not None else cs_v
                r_df = _to_float_safe(row.get("rs", [""])[i] if i < len(row.get("rs", [])) else "")
                c_df = _as_negative_compression(row.get("cs", [""])[i] if i < len(row.get("cs", [])) else "")
                if v is None or r_df is None or c_df is None:
                    continue
                points.append({"v": v, "r_df": r_df, "c_df": c_df})
            if not points:
                continue

            curves.append({
                "name": row.get("name") or safe.get("table_name") or "标准曲线",
                "color": _normalize_hex_color(row.get("color")),
                "dash": _normalize_dash(row.get("dash")),
                "points": sorted(points, key=lambda p: p["v"]),
            })
    return curves


def _ref_curves_to_tables(ref_curves: list[dict]) -> list[dict]:
    tables: list[dict] = []
    for ref in ref_curves:
        pts = sorted(ref.get("points") or [], key=lambda p: float(p.get("v", 0.0)))
        if not pts:
            continue
        rs_speeds = [str(float(p.get("v", 0.0))) for p in pts]
        cs_speeds = [str(float(p.get("v", 0.0))) for p in pts]
        rs_force = [str(float(p.get("r_df", 0.0))) for p in pts]
        cs_force = [str(_as_negative_compression(p.get("c_df", 0.0)) or 0.0) for p in pts]
        tables.append(_sanitize_ref_table({
            "table_name": str(ref.get("name") or "力值标准表"),
            "rs_count": max(1, len(pts)),
            "cs_count": max(1, len(pts)),
            "rows": [
                {
                    "type": "speed", "name": "速度", "current": "", "note": "",
                    "color": "#e63946", "dash": "dash", "rs": rs_speeds, "cs": cs_speeds,
                },
                {
                    "type": "standard",
                    "name": str(ref.get("name") or "标准曲线"),
                    "current": "",
                    "note": "",
                    "color": _normalize_hex_color(ref.get("color")),
                    "dash": _normalize_dash(ref.get("dash")),
                    "rs": rs_force,
                    "cs": cs_force,
                },
            ],
        }))
    return tables


def _entry_ref_tables(entry: dict[str, Any]) -> list[dict]:
    tables = entry.get("ref_tables") or []
    if tables:
        tables = [_sanitize_ref_table(t) for t in tables if isinstance(t, dict)]
        entry["ref_tables"] = tables
        return tables
    old_curves = entry.get("ref_curves") or []
    converted = _ref_curves_to_tables(old_curves)
    entry["ref_tables"] = converted
    return converted


def _entry_ref_curves(entry: dict[str, Any]) -> list[dict]:
    return _ref_tables_to_curves(_entry_ref_tables(entry))


def _normalize_col_name(name: Any) -> str:
    s = str(name or "").replace("\ufeff", "").strip().lower()
    return re.sub(r"[\s_\-()（）]+", "", s)


def _to_float_safe(value: Any) -> float | None:
    if pd.isna(value):
        return None
    txt = str(value).strip().replace(",", "")
    if not txt:
        return None
    num = pd.to_numeric(txt, errors="coerce")
    if pd.isna(num):
        return None
    return float(num)


def _build_ref_curves_from_rows(rows: list[dict[str, Any]]) -> list[dict]:
    out: dict[tuple[str, str, str], list[dict[str, float]]] = {}
    for row in rows:
        name_raw = row.get("name")
        color_raw = row.get("color")
        dash_raw = row.get("dash")
        name = str(name_raw).strip() if name_raw is not None and not pd.isna(name_raw) else ""
        color = str(color_raw).strip() if color_raw is not None and not pd.isna(color_raw) else ""
        dash = str(dash_raw).strip() if dash_raw is not None and not pd.isna(dash_raw) else ""
        name = name or "标准曲线"
        color = color or "#e63946"
        dash = dash or "dash"

        v = _to_float_safe(row.get("v"))
        r_df = _to_float_safe(row.get("r_df"))
        c_df = _as_negative_compression(row.get("c_df"))
        if v is None or r_df is None or c_df is None:
            continue

        key = (name, color, dash)
        out.setdefault(key, []).append({"v": v, "r_df": r_df, "c_df": c_df})

    return [
        {"name": name, "color": color, "dash": dash, "points": sorted(points, key=lambda p: p["v"])}
        for (name, color, dash), points in out.items()
        if points
    ]


def _csv_to_ref_curves(content: str) -> list[dict]:
    df = pd.read_csv(StringIO(content), skip_blank_lines=True)
    if df.empty:
        raise ValueError("empty_csv")

    original_cols = [str(c).replace("\ufeff", "").strip() for c in df.columns]
    df.columns = original_cols
    normalized_cols = {_normalize_col_name(c): c for c in original_cols}

    aliases = {
        "name": ["名称", "曲线名称", "name"],
        "color": ["颜色", "色值", "color"],
        "dash": ["线型", "dash", "linestyle"],
        "v": ["速度", "速度(m/s)", "speed", "v"],
        "r_df": ["复原力值", "复原力", "rdf", "r_df"],
        "c_df": ["压缩力值", "压缩力", "cdf", "c_df"],
    }

    col_map: dict[str, str] = {}
    for target, names in aliases.items():
        for name in names:
            hit = normalized_cols.get(_normalize_col_name(name))
            if hit:
                col_map[target] = hit
                break

    required = {"name", "v", "r_df", "c_df"}
    if not required.issubset(col_map.keys()):
        missing = sorted(list(required - set(col_map.keys())))
        raise ValueError("missing_required_cols:" + ",".join(missing))

    rows: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        rows.append({
            "name": row[col_map["name"]],
            "color": row[col_map["color"]] if col_map.get("color") else "#e63946",
            "dash": row[col_map["dash"]] if col_map.get("dash") else "dash",
            "v": row[col_map["v"]],
            "r_df": row[col_map["r_df"]],
            "c_df": row[col_map["c_df"]],
        })
    return _build_ref_curves_from_rows(rows)


# ═══════════════════════════════════════════════════════════════
# 文件解析
# ═══════════════════════════════════════════════════════════════

def decode_text(raw: bytes) -> str:
    """多编码回退宽容解码。"""
    for enc in ("utf-8", "gb18030", "latin1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def split_by_brackets(content: str) -> dict[str, str]:
    """按 DPD \"[Section]\" 章节头分割内容。"""
    sections: dict[str, str] = {}
    current: str | None = None
    lines: list[str] = []
    pattern = re.compile(r'^"\[([^\]]+)\]"$')

    for line in content.splitlines():
        stripped = line.rstrip()
        m = pattern.match(stripped)
        if m:
            if current:
                sections[current] = "\n".join(lines)
            current = m.group(1)
            lines = []
        elif current:
            lines.append(stripped)

    if current:
        sections[current] = "\n".join(lines)
    return sections


def process_step_data(content: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """解析 DPD Step Data，返回 (rawdata_df, curve_df)。"""
    parts = [p.strip() for p in re.split(r'\s*""\s*', content) if p.strip()]
    cols_raw = ["t", "s", "v", "df"]
    cols_curve = ["R_V", "C_V", "R_DF", "C_DF", "Val"]
    speed_pat = re.compile(r'"(\d+\.\d+)m/s"')

    speeds: list[str] = []
    raw_list: list[pd.DataFrame] = []
    curve_data: dict[str, list] = {}

    for i in range(0, len(parts), 3):
        if i + 2 >= len(parts):
            break
        m = speed_pat.search(parts[i])
        if not m:
            continue
        speed = m.group(1)
        speeds.append(speed)

        try:
            df = pd.read_csv(StringIO(parts[i + 1]), header=None, names=cols_raw)
            df.insert(0, "Speed", speed)
            raw_list.append(df)
        except Exception:
            pass

        try:
            cdf = pd.read_csv(StringIO(parts[i + 2]), header=None)
            for prefix, value in zip(cols_curve, cdf.iloc[:, 1].values):
                if prefix == "C_DF":
                    neg_val = _as_negative_compression(value)
                    if neg_val is None:
                        continue
                    curve_data[f"{prefix}_{speed}"] = [neg_val]
                else:
                    curve_data[f"{prefix}_{speed}"] = [value]
        except Exception:
            pass

    rawdata = (
        pd.concat(raw_list, ignore_index=True)
        if raw_list
        else pd.DataFrame(columns=["Speed"] + cols_raw)
    )
    if not rawdata.empty:
        rawdata[cols_raw] = rawdata[cols_raw].apply(pd.to_numeric, errors="coerce")

    curve = pd.DataFrame(curve_data)
    if not curve.empty:
        ordered = [
            f"{prefix}_{spd}"
            for prefix in ["R_DF", "C_DF", "R_V", "C_V", "Val"]
            for spd in speeds
        ]
        curve = curve[[c for c in ordered if c in curve.columns]]

    return rawdata, curve


def parse_dpd(content: str, stem: str) -> dict[str, Any]:
    sections = split_by_brackets(content)
    rawdata = pd.DataFrame()
    curve = pd.DataFrame()
    dt_val = None

    if "Run Info" in sections:
        m = re.search(r'"([^"]+)","([^"]+)","([^"]+)"', sections["Run Info"])
        dt_val = m.group(1) if m else None

    if "Step Data" in sections:
        rawdata, curve = process_step_data(sections["Step Data"])

    return {"filename": stem, "datetime": dt_val, "rawdata": rawdata, "curve": curve}


def parse_csv(content: str, stem: str) -> dict[str, Any]:
    df = pd.read_csv(StringIO(content))
    raw_cols = {"Speed", "t", "s", "v", "df"}
    if raw_cols.issubset(set(df.columns)):
        rawdata = df[["Speed", "t", "s", "v", "df"]].copy()
        rawdata[["t", "s", "v", "df"]] = rawdata[["t", "s", "v", "df"]].apply(
            pd.to_numeric, errors="coerce"
        )
    else:
        rawdata = pd.DataFrame(columns=["Speed", "t", "s", "v", "df"])

    curve_prefixes = ("R_DF_", "C_DF_", "R_V_", "C_V_", "Val_")
    ccols = [c for c in df.columns if c.startswith(curve_prefixes)]
    curve = df[ccols].head(1).copy() if ccols else pd.DataFrame()
    if not curve.empty:
        for col in [c for c in curve.columns if c.startswith("C_DF_")]:
            curve[col] = pd.to_numeric(curve[col], errors="coerce").apply(
                lambda x: -abs(float(x)) if not pd.isna(x) else x
            )

    return {"filename": stem, "datetime": None, "rawdata": rawdata, "curve": curve}


def _extract_siqi_header(content: str) -> dict[str, str]:
    def pick(pattern: str) -> str:
        m = re.search(pattern, content, flags=re.S)
        return m.group(1).strip() if m else ""

    header: dict[str, str] = {
        "Test_Date": pick(r"Damper Test Results.*?(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})"),
        "Test_Path": pick(r"Test:\s*(.+)"),
        "Temperature": pick(r"Temprature:\s*([\d.-]+)"),
        "Sideload": pick(r"Sideload:\s*([\d.-]+)"),
        "Preload_1": "",
        "Preload_2": "",
        "Friction_1": "",
        "Friction_2": "",
    }
    preload = re.search(r"Preload:\s*([\d.-]+)\s*([\d.-]+)", content)
    if preload:
        header["Preload_1"] = preload.group(1).strip()
        header["Preload_2"] = preload.group(2).strip()
    friction = re.search(r"Friction:\s*([\d.-]+)\s*([\d.-]+)", content)
    if friction:
        header["Friction_1"] = friction.group(1).strip()
        header["Friction_2"] = friction.group(2).strip()
    return header


def parse_siqi_result_txt(content: str, stem: str) -> dict[str, Any]:
    """解析思奇 Result.txt（按 Siqi_DF_Report.ipynb 的读取流程）。"""
    header = _extract_siqi_header(content)
    data_rows: list[dict[str, float]] = []
    lines = content.splitlines()
    in_table = False

    for line in lines:
        if not in_table:
            if "Frequency" in line and "Amplitude" in line and "Rebound" in line:
                in_table = True
            continue

        txt = line.strip()
        if not txt or "(" in txt or ")" in txt:
            continue

        parts = re.split(r"\s+", txt)
        if len(parts) < 7:
            continue
        try:
            freq = float(parts[0])
            amp = float(parts[1])
            reb_v = float(parts[2])
            reb_f = float(parts[3])
            com_v = float(parts[4])
            com_f = float(parts[5])
            work = float(parts[6])
        except Exception:
            continue

        data_rows.append({
            "Frequency_Hz": freq,
            "Amplitude_mm": amp,
            "Rebound_Vel_mps": reb_v,
            "Rebound_Force_N": reb_f,
            "Compression_Vel_mps": com_v,
            "Compression_Force_N": com_f,
            "Work_Nm": work,
        })

    if not data_rows:
        return {
            "filename": stem,
            "datetime": header.get("Test_Date") or None,
            "rawdata": _empty_rawdata_df(),
            "curve": pd.DataFrame(),
            "meta": header,
        }

    df = pd.DataFrame(data_rows)
    curve_data: dict[str, list[float]] = {}
    used_keys: set[str] = set()
    for _, row in df.iterrows():
        speed = abs(float(row["Rebound_Vel_mps"]))
        key = f"{speed:.3f}".rstrip("0").rstrip(".")
        if not key:
            key = "0"
        if key in used_keys:
            continue
        used_keys.add(key)
        curve_data[f"R_DF_{key}"] = [float(row["Rebound_Force_N"])]
        curve_data[f"C_DF_{key}"] = [_as_negative_compression(row["Compression_Force_N"]) or 0.0]
        curve_data[f"R_V_{key}"] = [abs(float(row["Rebound_Vel_mps"]))]
        curve_data[f"C_V_{key}"] = [abs(float(row["Compression_Vel_mps"]))]
        curve_data[f"Val_{key}"] = [float(row["Work_Nm"])]

    curve = pd.DataFrame(curve_data)
    return {
        "filename": stem,
        "datetime": header.get("Test_Date") or None,
        "rawdata": _empty_rawdata_df(),
        "curve": curve,
        "extra": {"siqi_meta": header},
    }


def _parse_prod_cell_value(value: Any) -> tuple[Any, float]:
    txt = str(value).strip()
    if not txt:
        return "", 0.0
    right_match = re.search(r"^([\d.]+)\s*\[([\d.]+)↓\]$", txt)
    if right_match:
        return float(right_match.group(1)), -float(right_match.group(2))
    left_match = re.search(r"^\[↑([\d.]+)\]\s*([\d.]+)$", txt)
    if left_match:
        return float(left_match.group(2)), float(left_match.group(1))
    try:
        return float(txt), 0.0
    except Exception:
        return txt, 0.0


def _segment_key(col_name: str) -> str:
    m = re.search(r"第\s*([^段]+)\s*段", col_name)
    return m.group(1).strip() if m else col_name


def _segment_sort_value(seg: str) -> float:
    txt = str(seg).strip()
    if not txt:
        return float("inf")
    num = _to_float_safe(txt)
    if num is not None:
        return num
    cn_map = {
        "一": 1,
        "二": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
        "十": 10,
    }
    if txt in cn_map:
        return float(cn_map[txt])
    return float("inf")


def _first_number(series: pd.Series) -> float | None:
    for val in series.tolist():
        num = _to_float_safe(val)
        if num is not None:
            return num
    return None


def parse_prod_csv_rows(content: str, stem: str) -> list[dict[str, Any]]:
    """解析产线 CSV：按同段号强绑定速度-力值。

    规则：第N段速度 对应 第N段压缩力 + 第N段复原力。
    """
    df = pd.read_csv(StringIO(content), dtype=str).fillna("")
    source_cols = df.columns.tolist()
    speed_cols = [c for c in source_cols if re.fullmatch(r"第\s*[^段]+\s*段速度", str(c).strip())]
    force_cols = [c for c in source_cols if re.fullmatch(r"第\s*[^段]+\s*段(?:压缩力|复原力)", str(c).strip())]

    for col in force_cols:
        actual_vals: list[Any] = []
        dev_vals: list[float] = []
        for val in df[col].tolist():
            actual, dev = _parse_prod_cell_value(val)
            actual_vals.append(actual)
            dev_vals.append(dev)
        df[f"{col}_实际值"] = actual_vals
        df[f"{col}_偏差值"] = dev_vals

    speed_by_seg = {_segment_key(c): c for c in speed_cols}
    rebound_by_seg: dict[str, str] = {
        _segment_key(c): f"{c}_实际值" for c in force_cols if "复原力" in str(c)
    }
    compress_by_seg: dict[str, str] = {
        _segment_key(c): f"{c}_实际值" for c in force_cols if "压缩力" in str(c)
    }

    out: list[dict[str, Any]] = []
    all_segments = sorted(speed_by_seg.keys(), key=_segment_sort_value)

    for ridx, row in df.iterrows():
        curve_data: dict[str, list[float]] = {}
        for seg in all_segments:
            speed_col = speed_by_seg.get(seg)
            if not speed_col:
                continue
            speed = _to_float_safe(row.get(speed_col, ""))
            if speed is None:
                continue
            speed_key = f"{abs(speed):.3f}".rstrip("0").rstrip(".") or "0"

            r_col = rebound_by_seg.get(seg)
            c_col = compress_by_seg.get(seg)
            if r_col:
                r_df = _to_float_safe(row.get(r_col, ""))
                if r_df is not None:
                    curve_data[f"R_DF_{speed_key}"] = [r_df]
                    curve_data[f"R_V_{speed_key}"] = [abs(speed)]
            if c_col:
                c_df = _to_float_safe(row.get(c_col, ""))
                if c_df is not None:
                    curve_data[f"C_DF_{speed_key}"] = [-abs(c_df)]
                    curve_data[f"C_V_{speed_key}"] = [abs(speed)]
            if f"Val_{speed_key}" not in curve_data:
                curve_data[f"Val_{speed_key}"] = [0.0]

        if not curve_data:
            continue

        # Keep original CSV values for summary display (including bracketed force text like [±x]).
        extra_row = {col: str(row.get(col, "")) for col in source_cols}

        out.append({
            "filename": f"{stem}#R{ridx + 1}",
            "datetime": str(row.get("日期/时间", "")).strip() or None,
            "rawdata": _empty_rawdata_df(),
            "curve": pd.DataFrame(curve_data),
            "extra": {"prod_row": extra_row},
        })

    return out


# ═══════════════════════════════════════════════════════════════
# 图表构建
# ═══════════════════════════════════════════════════════════════

def _spd(col: str) -> float:
    try:
        return float(col.split("_")[-1])
    except Exception:
        return float("inf")


def _sample(group: pd.DataFrame, n: int = 1000) -> pd.DataFrame:
    return group.iloc[:: max(1, len(group) // n)] if len(group) > n else group


def _clean_raw_group(group: pd.DataFrame, x_col: str) -> pd.DataFrame:
    """清洗并排序单速度组数据，避免 SDF/VDF 折线错乱。"""
    cols = [x_col, "df", "t"] if "t" in group.columns else [x_col, "df"]
    g = group[cols].copy()
    g[x_col] = pd.to_numeric(g[x_col], errors="coerce")
    g["df"] = pd.to_numeric(g["df"], errors="coerce")
    g = g.dropna(subset=[x_col, "df"])
    if g.empty:
        return g
    if "t" in g.columns:
        g["t"] = pd.to_numeric(g["t"], errors="coerce")
        g = g.sort_values(by=["t", x_col], kind="mergesort")
    else:
        g = g.sort_values(by=[x_col], kind="mergesort")
    return _sample(g)


def _to_html(fig: go.Figure, div_id: str) -> str:
    """转 Plotly 图为 HTML 片段（不含 plotly.js，模板 head 中统一引入）。"""
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=div_id,
        config={"displayModeBar": True, "responsive": True},
    )


def _mpl_to_html(fig: plt.Figure, alt: str) -> str:
    """转 Matplotlib 图为内嵌 PNG HTML。"""
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return (
        '<div class="mpl-chart-wrap">'
        f'<img class="mpl-chart" alt="{alt}" src="data:image/png;base64,{b64}" />'
        "</div>"
    )


def _curve_layout(fig: go.Figure, height: int) -> None:
    fig.update_layout(
        title="特征曲线",
        xaxis_title="速度 (m/s)",
        yaxis_title="阻尼力 (N)",
        height=height,
        showlegend=True,
        margin={"l": 60, "r": 200, "t": 50, "b": 60},
        legend={
            "x": 1.01, "y": 1, "xanchor": "left", "yanchor": "top",
            "bgcolor": "rgba(255,255,255,0.9)",
            "bordercolor": "rgba(0,0,0,0.2)", "borderwidth": 1,
        },
    )


def build_curve_fig(datasets: list[dict], height: int = 480, ref_curves: list[dict] | None = None) -> go.Figure:
    def _series_values(df: pd.DataFrame, cols: list[str], compress_negative: bool = False) -> list[Any]:
        if df.empty:
            return []
        first = df.iloc[0]
        vals: list[Any] = []
        for col in cols:
            v = first.get(col)
            if compress_negative and _to_float_safe(v) is not None:
                vals.append(-abs(float(v)))
            else:
                vals.append(v)
        return vals

    fig = go.Figure()
    for idx, data in enumerate(datasets):
        df = data.get("curve", pd.DataFrame())
        if df.empty:
            continue
        name = data["filename"]
        color = COLORS[idx % len(COLORS)]
        r_cols = sorted([c for c in df.columns if c.startswith("R_DF_")], key=_spd)
        c_cols = sorted([c for c in df.columns if c.startswith("C_DF_")], key=_spd)
        if r_cols:
            fig.add_trace(go.Scatter(
                x=[_spd(c) for c in r_cols],
                y=_series_values(df, r_cols),
                mode="lines+markers",
                name=f"{name} - 复原",
                line={"color": color},
                marker={"symbol": "circle", "size": 8},
            ))
        if c_cols:
            fig.add_trace(go.Scatter(
                x=[_spd(c) for c in c_cols],
                y=_series_values(df, c_cols, compress_negative=True),
                mode="lines+markers",
                name=f"{name} - 压缩",
                line={"color": color, "dash": "dot"},
                marker={"symbol": "diamond", "size": 8},
            ))

    if ref_curves:
        for ref in ref_curves:
            points = ref.get("points") or []
            if not points:
                continue
            pts = sorted(points, key=lambda p: float(p.get("v", 0.0)))
            x_vals = [float(p.get("v", 0.0)) for p in pts]
            r_vals = [float(p.get("r_df", 0.0)) for p in pts]
            c_vals = [float(p.get("c_df", 0.0)) for p in pts]
            name = ref.get("name") or "标准曲线"
            color = ref.get("color") or "#e63946"
            dash = ref.get("dash") or "dash"
            fig.add_trace(go.Scatter(
                x=x_vals,
                y=r_vals,
                mode="lines+markers",
                name=f"{name} - 复原",
                line={"color": color, "dash": dash, "width": 2.4},
                marker={"symbol": "circle-open", "size": 8},
            ))
            fig.add_trace(go.Scatter(
                x=x_vals,
                y=c_vals,
                mode="lines+markers",
                name=f"{name} - 压缩",
                line={"color": color, "dash": dash, "width": 2.4},
                marker={"symbol": "diamond-open", "size": 8},
            ))

    if not fig.data:
        fig.add_annotation(
            text="无数据", xref="paper", yref="paper",
            x=0.5, y=0.5, showarrow=False, font={"size": 20, "color": "#aaa"},
        )
    _curve_layout(fig, height)
    return fig


def build_merged_fig(datasets: list[dict], chart_type: str, height: int = 480) -> go.Figure:
    x_col = "s" if chart_type == "sdf" else "v"
    xlabel = "位移 (s)" if chart_type == "sdf" else "速度 (v)"
    title = "位移-阻尼力（合并）" if chart_type == "sdf" else "速度-阻尼力（合并）"

    fig = go.Figure()
    for idx, data in enumerate(datasets):
        df = data.get("rawdata", pd.DataFrame())
        if df.empty:
            continue
        color = COLORS[idx % len(COLORS)]
        name = data["filename"]
        for speed, group in df.groupby("Speed", sort=False):
            g = _clean_raw_group(group, x_col)
            if g.empty:
                continue
            fig.add_trace(go.Scatter(
                x=g[x_col].values.tolist(), y=g["df"].values.tolist(), mode="lines",
                name=f"{name} - {speed} m/s",
                line={"color": color, "width": 1.5},
            ))

    fig.update_layout(
        title=title, xaxis_title=xlabel, yaxis_title="阻尼力 (df)",
        height=height, showlegend=True,
        margin={"l": 60, "r": 200, "t": 50, "b": 60},
        legend={
            "x": 1.01, "y": 1, "xanchor": "left", "yanchor": "top",
            "bgcolor": "rgba(255,255,255,0.9)",
            "bordercolor": "rgba(0,0,0,0.2)", "borderwidth": 1,
        },
    )
    if not fig.data:
        fig.add_annotation(
            text="无可绘制的原始曲线数据",
            xref="paper", yref="paper",
            x=0.5, y=0.5, showarrow=False,
            font={"size": 20, "color": "#aaa"},
        )
    return fig


def build_separate_figs(datasets: list[dict], chart_type: str) -> list[tuple[str, go.Figure]]:
    x_col = "s" if chart_type == "sdf" else "v"
    xlabel = "位移 (s)" if chart_type == "sdf" else "速度 (v)"
    sub = "位移-阻尼力" if chart_type == "sdf" else "速度-阻尼力"

    items = []
    for idx, data in enumerate(datasets):
        df = data.get("rawdata", pd.DataFrame())
        if df.empty:
            continue
        name = data["filename"]
        color = COLORS[idx % len(COLORS)]
        fig = go.Figure()
        for speed, group in df.groupby("Speed", sort=False):
            g = _clean_raw_group(group, x_col)
            if g.empty:
                continue
            fig.add_trace(go.Scatter(
                x=g[x_col].values.tolist(), y=g["df"].values.tolist(), mode="lines",
                name=f"{speed} m/s",
                line={"color": color, "width": 1.5},
            ))
        fig.update_layout(
            title=f"{name}  —  {sub}",
            xaxis_title=xlabel, yaxis_title="阻尼力 (df)",
            height=360, showlegend=True,
            margin={"l": 60, "r": 20, "t": 50, "b": 80},
        )
        items.append((name, fig))
    return items


def _build_mpl_curve(
    datasets: list[dict],
    title: str,
    figsize: tuple[float, float],
    ref_curves: list[dict] | None = None,
) -> plt.Figure:
    def _series_values(df: pd.DataFrame, cols: list[str], compress_negative: bool = False) -> list[Any]:
        if df.empty:
            return []
        first = df.iloc[0]
        vals: list[Any] = []
        for col in cols:
            v = first.get(col)
            if compress_negative and _to_float_safe(v) is not None:
                vals.append(-abs(float(v)))
            else:
                vals.append(v)
        return vals

    fig, ax = plt.subplots(figsize=figsize)
    for idx, data in enumerate(datasets):
        df = data.get("curve", pd.DataFrame())
        if df.empty:
            continue
        name = data["filename"]
        color = COLORS[idx % len(COLORS)]
        r_cols = sorted([c for c in df.columns if c.startswith("R_DF_")], key=_spd)
        c_cols = sorted([c for c in df.columns if c.startswith("C_DF_")], key=_spd)
        if r_cols:
            ax.plot([_spd(c) for c in r_cols], _series_values(df, r_cols),
                    marker="o", linewidth=1.6, label=f"{name} - 复原", color=color)
        if c_cols:
            ax.plot([_spd(c) for c in c_cols], _series_values(df, c_cols, compress_negative=True),
                    marker="D", linewidth=1.6, linestyle="--", label=f"{name} - 压缩", color=color)
    if ref_curves:
        for ref in ref_curves:
            points = ref.get("points") or []
            if not points:
                continue
            pts = sorted(points, key=lambda p: float(p.get("v", 0.0)))
            x_vals = [float(p.get("v", 0.0)) for p in pts]
            r_vals = [float(p.get("r_df", 0.0)) for p in pts]
            c_vals = [float(p.get("c_df", 0.0)) for p in pts]
            name = ref.get("name") or "标准曲线"
            color = ref.get("color") or "#e63946"
            dash = ref.get("dash") or "dash"
            ls = "--" if dash == "dash" else (":" if dash == "dot" else "-")
            ax.plot(x_vals, r_vals, marker="o", linewidth=2.0, linestyle=ls,
                    label=f"{name} - 复原", color=color)
            ax.plot(x_vals, c_vals, marker="D", linewidth=2.0, linestyle=ls,
                    label=f"{name} - 压缩", color=color)

    ax.set_title(title)
    ax.set_xlabel("速度 (m/s)")
    ax.set_ylabel("阻尼力 (N)")
    ax.grid(alpha=0.25)
    if ax.lines:
        ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), borderaxespad=0.0, fontsize=8)
        fig.subplots_adjust(right=0.78)
    else:
        ax.text(0.5, 0.5, "无数据", transform=ax.transAxes, ha="center", va="center", color="#999")
    fig.tight_layout(rect=(0, 0, 0.78, 1) if ax.lines else None)
    return fig


def _build_mpl_merged(datasets: list[dict], chart_type: str, figsize: tuple[float, float], title_suffix: str) -> plt.Figure:
    x_col = "s" if chart_type == "sdf" else "v"
    xlabel = "位移 (s)" if chart_type == "sdf" else "速度 (v)"
    title = f"{'位移-阻尼力' if chart_type == 'sdf' else '速度-阻尼力'}（{title_suffix}）"

    fig, ax = plt.subplots(figsize=figsize)
    for idx, data in enumerate(datasets):
        df = data.get("rawdata", pd.DataFrame())
        if df.empty:
            continue
        color = COLORS[idx % len(COLORS)]
        name = data["filename"]
        for speed, group in df.groupby("Speed", sort=False):
            g = _clean_raw_group(group, x_col)
            if g.empty:
                continue
            ax.plot(g[x_col].values, g["df"].values, linewidth=1.0, color=color,
                    label=f"{name} - {speed} m/s")
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.set_ylabel("阻尼力 (df)")
    ax.grid(alpha=0.25)
    if ax.lines:
        ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), borderaxespad=0.0, fontsize=8)
        fig.subplots_adjust(right=0.78)
    else:
        ax.text(0.5, 0.5, "无可绘制的原始曲线数据", transform=ax.transAxes,
                ha="center", va="center", color="#999")
    fig.tight_layout(rect=(0, 0, 0.78, 1) if ax.lines else None)
    return fig


def _build_mpl_separate(datasets: list[dict], chart_type: str) -> list[tuple[str, plt.Figure]]:
    x_col = "s" if chart_type == "sdf" else "v"
    xlabel = "位移 (s)" if chart_type == "sdf" else "速度 (v)"
    sub = "位移-阻尼力" if chart_type == "sdf" else "速度-阻尼力"

    items: list[tuple[str, plt.Figure]] = []
    for idx, data in enumerate(datasets):
        df = data.get("rawdata", pd.DataFrame())
        if df.empty:
            continue
        name = data["filename"]
        color = COLORS[idx % len(COLORS)]
        fig, ax = plt.subplots(figsize=(12.2, 4.8))
        for speed, group in df.groupby("Speed", sort=False):
            g = _clean_raw_group(group, x_col)
            if g.empty:
                continue
            ax.plot(g[x_col].values, g["df"].values, linewidth=1.0,
                    color=color, label=f"{speed} m/s")
        ax.set_title(f"{name}  —  {sub}")
        ax.set_xlabel(xlabel)
        ax.set_ylabel("阻尼力 (df)")
        ax.grid(alpha=0.25)
        if ax.lines:
            ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), borderaxespad=0.0, fontsize=8)
            fig.subplots_adjust(right=0.76)
        else:
            ax.text(0.5, 0.5, "无数据", transform=ax.transAxes,
                    ha="center", va="center", color="#999")
        fig.tight_layout(rect=(0, 0, 0.76, 1) if ax.lines else None)
        items.append((name, fig))
    return items


# ═══════════════════════════════════════════════════════════════
# 数据表格 & 摘要
# ═══════════════════════════════════════════════════════════════

def _attach_custom_cols(df: pd.DataFrame, dataset_id: str, custom_cols: dict[str, dict[str, str]]) -> pd.DataFrame:
    out = df.copy()
    for col_name, mapping in custom_cols.items():
        out[col_name] = mapping.get(dataset_id, "")
    return out


SUMMARY_DAMPING_COLS = [
    "R_DF_0.052", "R_DF_0.131", "R_DF_0.262", "R_DF_0.393", "R_DF_0.524", "R_DF_1.048", "R_DF_1.571",
    "C_DF_0.052", "C_DF_0.131", "C_DF_0.262", "C_DF_0.393", "C_DF_0.524", "C_DF_1.048", "C_DF_1.571",
]


def _summary_damping_values(curve: pd.DataFrame) -> dict[str, str]:
    values: dict[str, str] = {col: "—" for col in SUMMARY_DAMPING_COLS}
    if curve.empty:
        return values
    first = curve.iloc[0]
    for col in SUMMARY_DAMPING_COLS:
        if col not in curve.columns:
            continue
        val = first[col]
        if col.startswith("C_DF_") and _to_float_safe(val) is not None:
            val = -abs(float(val))
        if pd.isna(val):
            shown = "—"
        elif isinstance(val, float):
            shown = f"{val:.4f}"
        else:
            shown = str(val)
        values[col] = shown
    return values


def build_table_html(
    datasets: list[dict],
    custom_cols: dict[str, dict[str, str]] | None = None,
    mode: str = MODE_MTS,
) -> str:
    """合并所有文件的特征曲线 DataFrame，生成 HTML 表格（含文件名列）。"""
    custom_cols = custom_cols or {}
    dfs = []
    for data in datasets:
        df = data.get("curve", pd.DataFrame())
        if df.empty:
            continue
        df_copy = df.copy()
        if mode == MODE_PROD:
            r_cols = sorted([c for c in df_copy.columns if c.startswith("R_DF_")], key=_spd)
            c_cols = sorted([c for c in df_copy.columns if c.startswith("C_DF_")], key=_spd)
            known = set(r_cols + c_cols)
            rest = [c for c in df_copy.columns if c not in known]
            df_copy = df_copy[r_cols + c_cols + rest]
            prod_row = data.get("extra", {}).get("prod_row", {})
            if isinstance(prod_row, dict):
                for k, v in prod_row.items():
                    if k not in df_copy.columns:
                        df_copy[k] = str(v)
        df_copy.insert(0, "文件名", data["filename"])
        df_copy = _attach_custom_cols(df_copy, data.get("id", ""), custom_cols)
        dfs.append(df_copy)

    if not dfs:
        return "<p class='no-data'>无特征曲线数据</p>"

    combined = pd.concat(dfs, ignore_index=True)
    if mode == MODE_SIQI:
        leading = [c for c in ["文件名"] if c in combined.columns]
        custom = [c for c in custom_cols.keys() if c in combined.columns]
        curve_cols = [c for c in combined.columns if c not in set(leading + custom)]
        combined = combined[leading + _siqi_col_order(curve_cols) + custom]

    def fmt(v: Any) -> str:
        if pd.isna(v):
            return ""
        return f"{v:.4f}" if isinstance(v, float) else str(v)

    header = "".join(f"<th>{c}</th>" for c in combined.columns)
    rows = []
    for _, row in combined.iterrows():
        cells = "".join(f"<td>{fmt(v)}</td>" for v in row)
        rows.append(f"<tr>{cells}</tr>")

    return (
        '<div class="table-scroll">'
        '<table id="data-table">'
        f"<thead><tr>{header}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table></div>"
    )


def build_table_csv(
    datasets: list[dict],
    custom_cols: dict[str, dict[str, str]] | None = None,
    mode: str = MODE_MTS,
) -> str:
    custom_cols = custom_cols or {}
    dfs = []
    for data in datasets:
        df = data.get("curve", pd.DataFrame())
        if df.empty:
            continue
        df_copy = df.copy()
        if mode == MODE_PROD:
            r_cols = sorted([c for c in df_copy.columns if c.startswith("R_DF_")], key=_spd)
            c_cols = sorted([c for c in df_copy.columns if c.startswith("C_DF_")], key=_spd)
            known = set(r_cols + c_cols)
            rest = [c for c in df_copy.columns if c not in known]
            df_copy = df_copy[r_cols + c_cols + rest]
            prod_row = data.get("extra", {}).get("prod_row", {})
            if isinstance(prod_row, dict):
                for k, v in prod_row.items():
                    if k not in df_copy.columns:
                        df_copy[k] = str(v)
        df_copy.insert(0, "文件名", data["filename"])
        df_copy = _attach_custom_cols(df_copy, data.get("id", ""), custom_cols)
        dfs.append(df_copy)
    if not dfs:
        return ""
    combined = pd.concat(dfs, ignore_index=True)
    if mode == MODE_SIQI:
        leading = [c for c in ["文件名"] if c in combined.columns]
        custom = [c for c in custom_cols.keys() if c in combined.columns]
        curve_cols = [c for c in combined.columns if c not in set(leading + custom)]
        combined = combined[leading + _siqi_col_order(curve_cols) + custom]
    return combined.to_csv(index=False, encoding="utf-8-sig")


def build_summary_rows(
    datasets: list[dict],
    custom_cols: dict[str, dict[str, str]] | None = None,
    mode: str = MODE_MTS,
) -> list[dict]:
    custom_cols = custom_cols or {}
    rows = []
    for item in datasets:
        raw = item.get("rawdata", pd.DataFrame())
        curve = item.get("curve", pd.DataFrame())
        if mode == MODE_SIQI and not curve.empty:
            damping_values: dict[str, str] = {}
            first = curve.iloc[0]
            for col in [c for c in curve.columns if c.startswith("R_DF_") or c.startswith("C_DF_")]:
                val = first[col]
                if col.startswith("C_DF_") and _to_float_safe(val) is not None:
                    val = -abs(float(val))
                if pd.isna(val):
                    damping_values[col] = "—"
                elif isinstance(val, float):
                    damping_values[col] = f"{val:.4f}"
                else:
                    damping_values[col] = str(val)
        else:
            damping_values = _summary_damping_values(curve)
        row = {
            "id": item.get("id", ""),
            "file": item.get("filename", ""),
            "damping_values": damping_values,
            "datetime": item.get("datetime") or "—",
            "raw_rows": len(raw),
            "speed_count": int(raw["Speed"].nunique()) if not raw.empty else 0,
            "curve_cols": len(curve.columns),
            "custom": {},
            "extra": item.get("extra", {}),
        }
        for col_name, mapping in custom_cols.items():
            row["custom"][col_name] = mapping.get(item.get("id", ""), "")
        rows.append(row)
    return rows


def _build_summary_table_html_siqi(rows: list[dict], custom_cols: dict[str, dict[str, str]]) -> str:
    speed_keys = sorted(
        {
            col.split("_", 2)[-1]
            for row in rows
            for col in (row.get("damping_values", {}) or {}).keys()
            if col.startswith("R_DF_") or col.startswith("C_DF_")
        },
        key=lambda x: _spd(f"R_DF_{x}"),
    )
    extra_headers = "".join(
        (
            f'<th class="custom-col-header" data-col="{html.escape(name)}" draggable="true">'
            '<span class="drag-handle" title="拖拽排序">↕</span>'
            f'<span>{html.escape(name)}</span>'
            f'<button type="button" class="custom-col-del" data-col="{html.escape(name)}" title="删除列">×</button>'
            "</th>"
        )
        for name in custom_cols.keys()
    )
    damping_headers = "".join(
        f"<th>复原阻尼力({html.escape(speed)}m/s)</th>"
        for speed in speed_keys
    ) + "".join(
        f"<th>压缩阻尼力({html.escape(speed)}m/s)</th>"
        for speed in speed_keys
    )
    body_rows: list[str] = []
    for row in rows:
        damping_vals = row.get("damping_values", {})
        damping_cells = "".join(
            f"<td>{html.escape(str(damping_vals.get(f'R_DF_{speed}', '—')))}</td>"
            for speed in speed_keys
        ) + "".join(
            f"<td>{html.escape(str(damping_vals.get(f'C_DF_{speed}', '—')))}</td>"
            for speed in speed_keys
        )
        custom_cells = "".join(
            (
                f'<td class="custom-col-cell" contenteditable="true" '
                f'data-id="{html.escape(row.get("id", ""))}" data-col="{html.escape(name)}">'
                f'{html.escape(str(row.get("custom", {}).get(name, "")))}'
                "</td>"
            )
            for name in custom_cols.keys()
        )
        custom_data_attrs = " ".join(
            f'data-custom-{i}="{html.escape(str(row.get("custom", {}).get(name, "")))}"'
            for i, name in enumerate(custom_cols.keys())
        )
        body_rows.append(
            "<tr "
            f'data-id="{html.escape(row.get("id", ""))}" '
            f'data-file="{html.escape(str(row.get("file", "")))}" '
            + custom_data_attrs
            + ">"
            f'<td><input type="checkbox" class="row-check" value="{html.escape(row.get("id", ""))}" /></td>'
            f"<td>{html.escape(str(row.get('file', '')))}</td>"
            f"<td>{html.escape(str(row.get('datetime', '')))}</td>"
            f"{damping_cells}"
            f"{custom_cells}"
            "</tr>"
        )

    return (
        '<div class="table-scroll">'
        '<table class="summary-table" id="summary-table">'
        '<thead><tr><th><input type="checkbox" id="summary-check-all" /></th><th>文件名</th><th>测试日期</th>'
        f"{damping_headers}"
        f"{extra_headers}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody></table></div>"
    )


def _build_summary_table_html_prod(rows: list[dict], custom_cols: dict[str, dict[str, str]]) -> str:
    ordered_cols: list[str] = []
    for row in rows:
        prod_row = row.get("extra", {}).get("prod_row", {})
        if not isinstance(prod_row, dict):
            continue
        for k in prod_row.keys():
            if k not in ordered_cols:
                ordered_cols.append(k)
    if not ordered_cols:
        ordered_cols = ["日期/时间", "编码", "结果", "产品图号"]

    # Compact mode keeps the first few key columns visible; full mode shows all columns.
    col_defs: list[tuple[str, bool]] = []
    for i, col in enumerate(ordered_cols):
        col_defs.append((col, i >= 7))
    extra_headers = "".join(
        f'<th class="prod-col{(" prod-detail-col" if is_detail else "")}">{html.escape(c)}</th>'
        for c, is_detail in col_defs
    )
    custom_headers = "".join(
        (
            f'<th class="custom-col-header" data-col="{html.escape(name)}" draggable="true">'
            '<span class="drag-handle" title="拖拽排序">↕</span>'
            f'<span>{html.escape(name)}</span>'
            f'<button type="button" class="custom-col-del" data-col="{html.escape(name)}" title="删除列">×</button>'
            "</th>"
        )
        for name in custom_cols.keys()
    )
    body_rows: list[str] = []
    for row in rows:
        prod_row = row.get("extra", {}).get("prod_row", {})
        prod_cells = "".join(
            f'<td class="prod-col{(" prod-detail-col" if is_detail else "")}">{html.escape(str(prod_row.get(c, "")))}</td>'
            for c, is_detail in col_defs
        )
        custom_cells = "".join(
            (
                f'<td class="custom-col-cell" contenteditable="true" '
                f'data-id="{html.escape(row.get("id", ""))}" data-col="{html.escape(name)}">'
                f'{html.escape(str(row.get("custom", {}).get(name, "")))}'
                "</td>"
            )
            for name in custom_cols.keys()
        )
        custom_data_attrs = " ".join(
            f'data-custom-{i}="{html.escape(str(row.get("custom", {}).get(name, "")))}"'
            for i, name in enumerate(custom_cols.keys())
        )
        body_rows.append(
            "<tr "
            f'data-id="{html.escape(row.get("id", ""))}" '
            f'data-file="{html.escape(str(row.get("file", "")))}" '
            + custom_data_attrs
            + ">"
            f'<td><input type="checkbox" class="row-check" value="{html.escape(row.get("id", ""))}" /></td>'
            f"<td>{html.escape(str(row.get('file', '')))}</td>"
            f"{prod_cells}{custom_cells}"
            "</tr>"
        )

    return (
        '<div class="table-scroll">'
        '<table class="summary-table prod-summary-table" id="summary-table">'
        '<thead><tr><th><input type="checkbox" id="summary-check-all" /></th><th>行标识</th>'
        f"{extra_headers}{custom_headers}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody></table></div>"
    )


def build_summary_table_html(rows: list[dict], custom_cols: dict[str, dict[str, str]] | None = None, mode: str = MODE_MTS) -> str:
    custom_cols = custom_cols or {}
    if mode == MODE_SIQI:
        return _build_summary_table_html_siqi(rows, custom_cols)
    if mode == MODE_PROD:
        return _build_summary_table_html_prod(rows, custom_cols)

    custom_cols = custom_cols or {}
    damping_headers = "".join(
        f'<th class="damping-col-header">{html.escape(col)}</th>'
        for col in SUMMARY_DAMPING_COLS
    )
    extra_headers = "".join(
        (
            f'<th class="custom-col-header" data-col="{html.escape(name)}" draggable="true">'
            '<span class="drag-handle" title="拖拽排序">↕</span>'
            f'<span>{html.escape(name)}</span>'
            f'<button type="button" class="custom-col-del" data-col="{html.escape(name)}" title="删除列">×</button>'
            "</th>"
        )
        for name in custom_cols.keys()
    )
    body_rows: list[str] = []
    for row in rows:
        damping_cells = "".join(
            (
                f'<td class="damping-col-cell" title="{html.escape(str(row.get("damping_values", {}).get(col, "—")))}">'
                f'{html.escape(str(row.get("damping_values", {}).get(col, "—")))}</td>'
            )
            for col in SUMMARY_DAMPING_COLS
        )
        custom_cells = "".join(
            (
                f'<td class="custom-col-cell" contenteditable="true" '
                f'data-id="{html.escape(row.get("id", ""))}" data-col="{html.escape(name)}">'
                f'{html.escape(str(row.get("custom", {}).get(name, "")))}'
                "</td>"
            )
            for name in custom_cols.keys()
        )
        body_rows.append(
            "<tr "
            f'data-id="{html.escape(row.get("id", ""))}" '
            f'data-file="{html.escape(str(row.get("file", "")))}" '
            + " ".join(
                f'data-custom-{i}="{html.escape(str(row.get("custom", {}).get(name, "")))}"'
                for i, name in enumerate(custom_cols.keys())
            )
            + ">"
            f'<td><input type="checkbox" class="row-check" value="{html.escape(row.get("id", ""))}" /></td>'
            f"<td>{html.escape(str(row.get('file', '')))}</td>"
            f"{damping_cells}"
            f"<td>{html.escape(str(row.get('datetime', '')))}</td>"
            f"<td>{html.escape(str(row.get('raw_rows', '')))}</td>"
            f"<td>{html.escape(str(row.get('speed_count', '')))}</td>"
            f"<td>{html.escape(str(row.get('curve_cols', '')))}</td>"
            f"{custom_cells}"
            "</tr>"
        )

    return (
        '<div class="table-scroll">'
        '<table class="summary-table" id="summary-table">'
        "<thead><tr>"
        '<th><input type="checkbox" id="summary-check-all" /></th>'
        "<th>文件名</th>"
        f"{damping_headers}"
        "<th>测试日期</th><th>原始数据行数</th><th>速度组数</th><th>特征曲线列数</th>"
        f"{extra_headers}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table></div>"
    )


# ═══════════════════════════════════════════════════════════════
# Session 序列化 / 反序列化
# ═══════════════════════════════════════════════════════════════

def _serialize(datasets: list[dict]) -> list[dict]:
    result = []
    for d in datasets:
        result.append({
            "id": d.get("id") or str(uuid.uuid4()),
            "filename": d["filename"],
            "datetime": d.get("datetime"),
            "rawdata_json": d["rawdata"].to_json(orient="records", default_handler=str),
            "curve_json": d["curve"].to_json(orient="records", default_handler=str),
            "curve_columns": d["curve"].columns.tolist(),
            "extra_json": json.dumps(d.get("extra") or {}, ensure_ascii=False),
        })
    return result


def _deserialize(stored: list[dict]) -> list[dict]:
    result = []
    for d in stored:
        rawdata = pd.read_json(StringIO(d["rawdata_json"]), orient="records")
        curve_records = json.loads(d["curve_json"])
        cols = d["curve_columns"]
        if curve_records:
            avail = [c for c in cols if c in curve_records[0]]
            curve = pd.DataFrame(curve_records, columns=avail)
        else:
            curve = pd.DataFrame(columns=cols)
        result.append({
            "id": d.get("id") or str(uuid.uuid4()),
            "filename": d["filename"],
            "datetime": d.get("datetime"),
            "rawdata": rawdata,
            "curve": curve,
            "extra": json.loads(d.get("extra_json") or "{}"),
        })
    return result


def _build_chart_payload(
    datasets: list[dict],
    plot_backend: str,
    ref_curves: list[dict],
    tab: str,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"backend": plot_backend, "tab": tab}
    if plot_backend == "matplotlib":
        if tab == "main":
            payload["main_curve_html"] = _mpl_to_html(
                _build_mpl_curve(datasets, "特征曲线", (12.4, 4.8), ref_curves), "main-curve"
            )
            payload["main_sdf_html"] = _mpl_to_html(_build_mpl_merged(datasets, "sdf", (12.4, 4.8), "合并"), "main-sdf")
            payload["main_vdf_html"] = _mpl_to_html(_build_mpl_merged(datasets, "vdf", (12.4, 4.8), "合并"), "main-vdf")
        elif tab == "curve":
            payload["curve_tab_html"] = _mpl_to_html(
                _build_mpl_curve(datasets, "特征曲线", (12.8, 8.8), ref_curves), "curve-tab"
            )
        elif tab == "sdf":
            payload["sdf_merged_html"] = _mpl_to_html(_build_mpl_merged(datasets, "sdf", (12.8, 6.4), "合并"), "sdf-merged")
            payload["sdf_separate_items"] = [
                {"title": name, "html": _mpl_to_html(fig, f"sdf-sep-{i}")}
                for i, (name, fig) in enumerate(_build_mpl_separate(datasets, "sdf"))
            ]
        elif tab == "vdf":
            payload["vdf_merged_html"] = _mpl_to_html(_build_mpl_merged(datasets, "vdf", (12.8, 6.4), "合并"), "vdf-merged")
            payload["vdf_separate_items"] = [
                {"title": name, "html": _mpl_to_html(fig, f"vdf-sep-{i}")}
                for i, (name, fig) in enumerate(_build_mpl_separate(datasets, "vdf"))
            ]
    else:
        if tab == "main":
            payload["main_curve_html"] = _to_html(build_curve_fig(datasets, height=430, ref_curves=ref_curves), "main-curve")
            payload["main_sdf_html"] = _to_html(build_merged_fig(datasets, "sdf", height=460), "main-sdf")
            payload["main_vdf_html"] = _to_html(build_merged_fig(datasets, "vdf", height=460), "main-vdf")
        elif tab == "curve":
            payload["curve_tab_html"] = _to_html(build_curve_fig(datasets, height=620, ref_curves=ref_curves), "curve-tab")
        elif tab == "sdf":
            payload["sdf_merged_html"] = _to_html(build_merged_fig(datasets, "sdf", height=580), "sdf-merged")
            payload["sdf_separate_items"] = [
                {"title": name, "html": _to_html(fig, f"sdf-sep-{i}")}
                for i, (name, fig) in enumerate(build_separate_figs(datasets, "sdf"))
            ]
        elif tab == "vdf":
            payload["vdf_merged_html"] = _to_html(build_merged_fig(datasets, "vdf", height=580), "vdf-merged")
            payload["vdf_separate_items"] = [
                {"title": name, "html": _to_html(fig, f"vdf-sep-{i}")}
                for i, (name, fig) in enumerate(build_separate_figs(datasets, "vdf"))
            ]
    return payload


# ═══════════════════════════════════════════════════════════════
# 路由
# ═══════════════════════════════════════════════════════════════

@app.route("/", methods=["GET"])
def index():
    mode = _get_analysis_mode()
    if not mode:
        return redirect(url_for("select_mode"))
    if mode == MODE_PQ:
        return redirect(url_for("pq_analysis"))
    if mode == MODE_PRODUCTION_EXCEL:
        return redirect(url_for("production_analysis"))
    if mode == MODE_BATCH_ANALYSIS:
        return redirect(url_for("batch_analysis"))
    return render_template("index.html", **_mode_page_context(mode))


@app.route("/pq_analysis", methods=["GET"])
def pq_analysis():
    from build_offline import render_viewer

    return render_viewer([], integrated=True)


@app.route("/production_analysis", methods=["GET"])
def production_analysis():
    from build_production import render_production

    return render_production([], integrated=True)


@app.route("/batch_analysis", methods=["GET"])
def batch_analysis():
    return render_template("batch_analysis.html")


@app.route("/batch_portable", defaults={"subpath": ""}, methods=["GET", "POST"])
@app.route("/batch_portable/", defaults={"subpath": ""}, methods=["GET", "POST"])
@app.route("/batch_portable/<path:subpath>", methods=["GET", "POST"])
def batch_portable_proxy(subpath):
    from portable_analyzer_bridge import proxy_analyzer_request

    return proxy_analyzer_request(subpath)


@app.route("/select_mode", methods=["GET"])
def select_mode():
    return render_template("select_mode.html", modes=MODE_META, current_mode=_get_analysis_mode())


@app.route("/set_mode", methods=["POST"])
def set_mode():
    mode = str(request.form.get("analysis_mode") or "").strip().lower()
    if mode not in MODE_META:
        flash("请选择有效的数据类型。")
        return redirect(url_for("select_mode"))

    prev_mode = _get_analysis_mode()
    if prev_mode and prev_mode != mode:
        sid = session.pop("sid", None)
        if sid:
            _data_store.pop(sid, None)
    session["analysis_mode"] = mode
    flash(f"当前模式：{MODE_META[mode]['label']}")
    return redirect(url_for("index"))


@app.route("/analyze", methods=["POST"])
def analyze():
    mode = _get_analysis_mode()
    if not mode:
        flash("请先选择文件类型。")
        return redirect(url_for("select_mode"))
    if mode == MODE_PQ:
        flash("请在 PQ流量数据分析模块内使用追加导入功能。")
        return redirect(url_for("pq_analysis"))
    if mode == MODE_PRODUCTION_EXCEL:
        flash("请在产线阻尼力 Excel 模块内使用追加导入功能。")
        return redirect(url_for("production_analysis"))
    if mode == MODE_BATCH_ANALYSIS:
        flash("请在阻尼力批次数据分析模块内添加原始数据。")
        return redirect(url_for("batch_analysis"))

    files = request.files.getlist("files")
    folder_files = request.files.getlist("folder_files")
    if mode == MODE_PROD:
        raw_files = [f for f in files if f and f.filename]
    else:
        raw_files = [f for f in (files + folder_files) if f and f.filename]

    if not raw_files:
        flash("请按当前模式选择文件。")
        return redirect(url_for("index"))

    all_files: list[Any] = []
    skipped = 0
    if mode == MODE_MTS:
        allowed = {".dpd"}
        all_files = [f for f in raw_files if Path(f.filename).suffix.lower() in allowed]
        skipped = len(raw_files) - len(all_files)
        if not all_files:
            flash("未找到 .dpd 文件，无法分析。")
            return redirect(url_for("index"))
        if skipped:
            flash(f"跳过 {skipped} 个非目标文件（仅支持 .dpd）。")
    elif mode == MODE_SIQI:
        all_files = [f for f in raw_files if Path(f.filename).name.lower() == "result.txt"]
        skipped = len(raw_files) - len(all_files)
        if not all_files:
            flash("未找到 Result.txt，无法分析。")
            return redirect(url_for("index"))
        if skipped:
            flash(f"跳过 {skipped} 个非目标文件（仅处理 Result.txt）。")
    else:
        if any(f and f.filename for f in folder_files):
            flash("产线模式暂不支持文件夹上传，已忽略文件夹内容。")
        allowed = {".csv"}
        all_files = [f for f in files if f and Path(f.filename).suffix.lower() in allowed]
        skipped = len(files) - len(all_files)
        if not all_files:
            flash("请选择至少一个 .csv 文件。")
            return redirect(url_for("index"))
        if skipped:
            flash(f"跳过 {skipped} 个非 CSV 文件。")

    plot_backend = (request.form.get("plot_backend") or "plotly").strip().lower()
    if plot_backend not in {"plotly", "matplotlib"}:
        plot_backend = "plotly"
    analyze_mode = (request.form.get("analyze_mode") or "replace").strip().lower()

    previous_sid = session.get("sid")
    existing_entry = _get_store_entry(previous_sid) if analyze_mode == "append" else None
    existing_datasets = _deserialize(existing_entry["datasets"]) if existing_entry else []
    existing_ref_tables = _entry_ref_tables(existing_entry) if existing_entry else []
    existing_custom_cols = _ordered_custom_cols(existing_entry) if existing_entry else {}

    datasets: list[dict] = []
    failed: list[str] = []
    mode_meta_map: dict[str, dict[str, str]] = {}

    for file in all_files:
        if not file.filename:
            continue
        stem = Path(file.filename).parent.name if mode == MODE_SIQI else Path(file.filename).stem
        if not stem:
            stem = Path(file.filename).stem
        try:
            content = decode_text(file.read())
            if mode == MODE_MTS:
                parsed = parse_dpd(content, stem)
                parsed["id"] = str(uuid.uuid4())
                if parsed["rawdata"].empty and parsed["curve"].empty:
                    failed.append(file.filename)
                    continue
                datasets.append(parsed)
            elif mode == MODE_SIQI:
                parsed = parse_siqi_result_txt(content, stem)
                parsed["id"] = str(uuid.uuid4())
                meta = parsed.get("extra", {}).get("siqi_meta", {})
                if isinstance(meta, dict):
                    mode_meta_map[parsed["id"]] = {k: str(v) for k, v in meta.items() if str(v).strip()}
                if parsed["rawdata"].empty and parsed["curve"].empty:
                    failed.append(file.filename)
                    continue
                datasets.append(parsed)
            else:
                parsed_rows = parse_prod_csv_rows(content, stem)
                if not parsed_rows:
                    failed.append(file.filename)
                    continue
                for parsed in parsed_rows:
                    parsed["id"] = str(uuid.uuid4())
                    datasets.append(parsed)
        except Exception:
            failed.append(file.filename)

    if not datasets:
        flash("未能解析任何文件，请检查文件格式和内容。")
        return redirect(url_for("index"))

    # ── 持久化供导出端点使用 ─────────────────────────────────────────────────
    datasets = existing_datasets + datasets
    if analyze_mode != "append" and previous_sid:
        _data_store.pop(previous_sid, None)
    sid = previous_sid if existing_entry else None
    if not sid:
        sid = str(uuid.uuid4())
    session["sid"] = sid
    session["plot_backend"] = plot_backend
    _data_store[sid] = {
        "datasets": _serialize(datasets),
        "ref_curves": [],
        "ref_tables": [dict(t) for t in existing_ref_tables],
        "custom_cols": dict(existing_custom_cols),
        "custom_col_order": list(existing_entry.get("custom_col_order", [])) if existing_entry else [],
    }
    entry = _get_store_entry(sid)
    entry_custom_cols = entry.setdefault("custom_cols", {})
    custom_cols = _ordered_custom_cols(entry)

    if mode == MODE_SIQI and mode_meta_map:
        for col in ["Test_Path", "Temperature", "Sideload", "Preload_1", "Preload_2", "Friction_1", "Friction_2"]:
            entry_custom_cols.setdefault(col, {})
            for d in datasets:
                did = d.get("id", "")
                val = mode_meta_map.get(did, {}).get(col, "")
                if val:
                    entry_custom_cols[col][did] = val
        custom_cols = _ordered_custom_cols(entry)

    ref_tables = _entry_ref_tables(entry)
    ref_curves = _entry_ref_curves(entry)

    if failed:
        flash("以下文件解析失败：" + "、".join(failed))

    try:
        page_context = _build_page_context(datasets, plot_backend, ref_curves, ref_tables, custom_cols, mode)
    except Exception as ex:
        flash(f"分析完成，但页面渲染失败：{type(ex).__name__}。请重试或减少单次文件数量。")
        return redirect(url_for("index"))
    page_context.update(_mode_page_context(mode))
    return render_template("index.html", **page_context)


@app.route("/clear_all", methods=["POST"])
def clear_all():
    sid = session.pop("sid", None)
    session.pop("plot_backend", None)
    if sid:
        _data_store.pop(sid, None)
    flash("已清除所有文件、图表和标准曲线。")
    return redirect(url_for("index"))


@app.route("/export_ref_curves_csv")
def export_ref_curves_csv():
    entry = _get_store_entry(session.get("sid"))
    if not entry:
        flash("无标准曲线可导出。")
        return redirect(url_for("index"))
    csv_data = _ref_curves_to_csv(_entry_ref_curves(entry))
    resp = make_response(csv_data.encode("utf-8-sig"))
    _set_download_headers(resp, "text/csv; charset=utf-8-sig", _download_filename("标准曲线模板与数据", "csv"))
    return resp


@app.route("/api/ref_curve_import", methods=["POST"])
def api_ref_curve_import():
    entry = _get_store_entry(session.get("sid"))
    if not entry:
        return jsonify({"error": "no_data"}), 400
    file = request.files.get("ref_curve_file")
    if not file or not file.filename:
        return jsonify({"error": "missing_file"}), 400
    try:
        imported = _csv_to_ref_curves(decode_text(file.read()))
    except Exception as exc:
        return jsonify({"error": "invalid_ref_curve_csv", "detail": str(exc)}), 400
    if not imported:
        return jsonify({"error": "invalid_ref_curve_csv"}), 400
    ref_tables = _entry_ref_tables(entry)
    ref_tables.extend(_ref_curves_to_tables(imported))
    entry["ref_tables"] = [_sanitize_ref_table(t) for t in ref_tables]
    ref_curves = _entry_ref_curves(entry)
    datasets = _deserialize(entry["datasets"])
    active_ids = request.form.get("active_ids", "")
    active = _select_datasets(datasets, [x for x in active_ids.split(",") if x])
    backend = session.get("plot_backend", "plotly")
    main_payload = _build_chart_payload(active, backend, ref_curves, "main")
    curve_payload = _build_chart_payload(active, backend, ref_curves, "curve")
    return jsonify({
        "ok": True,
        "ref_curves": ref_curves,
        "ref_tables": entry.get("ref_tables", []),
        "main_curve_html": main_payload.get("main_curve_html", ""),
        "curve_tab_html": curve_payload.get("curve_tab_html", ""),
    })


@app.route("/export_html")
def export_html():
    sid = session.get("sid")
    entry = _get_store_entry(sid)
    if not entry:
        flash("无可用数据，请先上传文件并分析。")
        return redirect(url_for("index"))

    datasets = _selected_or_all_datasets(entry, request.args.get("active_ids"))
    if not datasets:
        flash("无可导出的文件数据，请先选择文件或重新分析。")
        return redirect(url_for("index"))
    ref_curves = _entry_ref_curves(entry)
    custom_cols = _ordered_custom_cols(entry)
    plot_backend = session.get("plot_backend", "plotly")
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    plotly_inline = _read_local_plotly_js() if plot_backend == "plotly" else ""
    plotly_src = "https://cdn.plot.ly/plotly-2.35.2.min.js"

    if plot_backend == "matplotlib":
        curve_html = _mpl_to_html(_build_mpl_curve(datasets, "特征曲线", (11.5, 5.0), ref_curves), "ex-curve")
        sdf_html = _mpl_to_html(_build_mpl_merged(datasets, "sdf", (11.5, 5.0), "合并"), "ex-sdf")
        vdf_html = _mpl_to_html(_build_mpl_merged(datasets, "vdf", (11.5, 5.0), "合并"), "ex-vdf")
    else:
        # 导出 HTML 需要离线可打开，因此内联本地 Plotly.js
        curve_html = build_curve_fig(datasets, height=500, ref_curves=ref_curves).to_html(
            full_html=False, include_plotlyjs=False, div_id="ex-curve",
            config={"displayModeBar": True, "responsive": True},
        )
        sdf_html = _to_html(build_merged_fig(datasets, "sdf", 500), "ex-sdf")
        vdf_html = _to_html(build_merged_fig(datasets, "vdf", 500), "ex-vdf")
    mode = _get_analysis_mode() or MODE_MTS
    table_html = build_table_html(datasets, custom_cols, mode)
    files_li = "\n".join(f"<li>{d['filename']}</li>" for d in datasets)

    report = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>阻尼力分析报告</title>
  <style>
    body{{font-family:"Segoe UI","Microsoft YaHei",Arial,sans-serif;margin:24px;background:#f5f5f5;color:#333}}
    h1{{text-align:center;border-bottom:3px solid #0f7c6e;padding-bottom:12px;color:#0f7c6e}}
    h2{{color:#0f7c6e;margin-top:32px}}
    .section{{background:#fff;padding:20px 24px;margin:20px 0;border-radius:10px;box-shadow:0 2px 8px rgba(0,0,0,.08)}}
    .info-box{{background:#e8f5f2;padding:12px 16px;border-left:4px solid #0f7c6e;margin:10px 0}}
    table{{border-collapse:collapse;width:100%;font-size:13px}}
    th{{background:#0f7c6e;color:#fff;padding:8px 10px;text-align:left;white-space:nowrap}}
    td{{border:1px solid #ddd;padding:6px 10px;white-space:nowrap}}
    tr:nth-child(even){{background:#f9f9f9}}
    .footer{{text-align:center;color:#aaa;margin-top:40px;font-size:12px;padding:20px}}
    </style>
        {('<script>' + plotly_inline + '</script>') if plotly_inline else ('<script src="' + plotly_src + '"></script>' if plot_backend == 'plotly' else '')}
</head>
<body>
  <h1>阻尼力分析报告</h1>
  <div class="section">
    <h2>报告信息</h2>
    <p><strong>生成时间：</strong>{now_str}</p>
    <p><strong>分析文件数：</strong>{len(datasets)}</p>
        <div class="info-box"><strong>文件列表：</strong><ul style="margin:6px 0 0 0">{files_li}</ul></div>
  </div>
  <div class="section"><h2>特征曲线</h2>{curve_html}</div>
  <div class="section"><h2>位移-阻尼力曲线</h2>{sdf_html}</div>
  <div class="section"><h2>速度-阻尼力曲线</h2>{vdf_html}</div>
  <div class="section">
    <h2>特征曲线数据表格</h2>
    <style>
      table{{border-collapse:collapse;width:100%;font-size:13px}}
      th{{background:#0f7c6e;color:#fff;padding:8px 10px;text-align:left;white-space:nowrap}}
      td{{border:1px solid #ddd;padding:6px 10px;white-space:nowrap}}
      tr:nth-child(even){{background:#f9f9f9}}
    </style>
    <div style="overflow-x:auto">{table_html}</div>
  </div>
  <div class="footer">报告由阻尼力可视化工具（Web 版）生成</div>
</body>
</html>"""

    fname = _download_filename("阻尼力分析报告", "html")
    resp = make_response(report)
    _set_download_headers(resp, "text/html; charset=utf-8", fname)
    return resp


@app.route("/export_csv")
def export_csv():
    sid = session.get("sid")
    entry = _get_store_entry(sid)
    if not entry:
        flash("无可用数据，请先上传文件并分析。")
        return redirect(url_for("index"))

    datasets = _selected_or_all_datasets(entry, request.args.get("active_ids"))
    mode = _get_analysis_mode() or MODE_MTS
    csv_data = build_table_csv(datasets, _ordered_custom_cols(entry), mode)
    if not csv_data:
        flash("无特征曲线数据可导出。")
        return redirect(url_for("index"))

    fname = _download_filename("特征曲线数据", "csv")
    resp = make_response(csv_data.encode("utf-8-sig"))
    _set_download_headers(resp, "text/csv; charset=utf-8-sig", fname)
    return resp


@app.route("/export_batch")
def export_batch():
    sid = session.get("sid")
    entry = _get_store_entry(sid)
    if not entry:
        flash("无可用数据，请先上传文件并分析。")
        return redirect(url_for("index"))

    datasets = _selected_or_all_datasets(entry, request.args.get("active_ids"))
    if not datasets:
        flash("无可导出的文件数据，请先选择文件或重新分析。")
        return redirect(url_for("index"))
    ref_curves = _entry_ref_curves(entry)
    custom_cols = _ordered_custom_cols(entry)
    plot_backend = session.get("plot_backend", "plotly")
    plotly_inline = _read_local_plotly_js() if plot_backend == "plotly" else ""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for data in datasets:
            stem = data["filename"]
            raw = data.get("rawdata", pd.DataFrame())
            curve = data.get("curve", pd.DataFrame())
            if not raw.empty:
                zf.writestr(
                    f"{stem}_rawdata.csv",
                    raw.to_csv(index=False, encoding="utf-8-sig"),
                )
            if not curve.empty:
                zf.writestr(
                    f"{stem}_curve.csv",
                    curve.to_csv(index=False, encoding="utf-8-sig"),
                )
            if plot_backend == "matplotlib":
                c = _mpl_to_html(_build_mpl_curve([data], "特征曲线", (10.5, 4.2), ref_curves), "one-curve")
                s = _mpl_to_html(_build_mpl_merged([data], "sdf", (10.5, 4.2), "合并"), "one-sdf")
                v = _mpl_to_html(_build_mpl_merged([data], "vdf", (10.5, 4.2), "合并"), "one-vdf")
            else:
                c = _to_html(build_curve_fig([data], height=420, ref_curves=ref_curves), "one-curve")
                s = _to_html(build_merged_fig([data], "sdf", 420), "one-sdf")
                v = _to_html(build_merged_fig([data], "vdf", 420), "one-vdf")
            file_html = (
                "<!doctype html><html><head><meta charset='utf-8'><title>" + stem + "</title>"
                + (("<script>" + plotly_inline + "</script>") if plot_backend == "plotly" and plotly_inline else "")
                + "</head><body><h1>" + stem + "</h1><h2>特征曲线</h2>" + c
                + "<h2>位移-阻尼力</h2>" + s + "<h2>速度-阻尼力</h2>" + v + "</body></html>"
            )
            zf.writestr(f"{stem}_charts.html", file_html)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if plot_backend == "matplotlib":
            report_curve = _mpl_to_html(_build_mpl_curve(datasets, "特征曲线", (11.5, 5.0), ref_curves), "report-curve")
            report_sdf = _mpl_to_html(_build_mpl_merged(datasets, "sdf", (11.5, 5.0), "合并"), "report-sdf")
            report_vdf = _mpl_to_html(_build_mpl_merged(datasets, "vdf", (11.5, 5.0), "合并"), "report-vdf")
        else:
            report_curve = build_curve_fig(datasets, height=500, ref_curves=ref_curves).to_html(
                full_html=False, include_plotlyjs=False, div_id="report-curve",
                config={"displayModeBar": True, "responsive": True},
            )
            report_sdf = _to_html(build_merged_fig(datasets, "sdf", 500), "report-sdf")
            report_vdf = _to_html(build_merged_fig(datasets, "vdf", 500), "report-vdf")
        mode = _get_analysis_mode() or MODE_MTS
        report_table = build_table_html(datasets, custom_cols, mode)
        files_li = "\n".join(f"<li>{d['filename']}</li>" for d in datasets)
        report_html = f"""<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>阻尼力分析报告</title>{('<script>' + plotly_inline + '</script>') if plotly_inline else ''}</head><body><h1>阻尼力分析报告</h1><p>生成时间：{now_str}</p><p>分析文件数：{len(datasets)}</p><ul>{files_li}</ul><h2>特征曲线</h2>{report_curve}<h2>位移-阻尼力曲线</h2>{report_sdf}<h2>速度-阻尼力曲线</h2>{report_vdf}<h2>特征曲线数据表格</h2>{report_table}</body></html>"""
        zf.writestr("report.html", report_html)
    buf.seek(0)

    fname = _download_filename("阻尼力批量导出", "zip")
    resp = make_response(buf.read())
    _set_download_headers(resp, "application/zip", fname)
    return resp


@app.route("/api/charts", methods=["POST"])
def api_charts():
    sid = session.get("sid")
    entry = _get_store_entry(sid)
    if not entry:
        return jsonify({"error": "no_data"}), 400

    body = request.get_json(silent=True) or {}
    backend = (body.get("backend") or session.get("plot_backend") or "plotly").strip().lower()
    if backend not in {"plotly", "matplotlib"}:
        backend = "plotly"
    session["plot_backend"] = backend

    tab = (body.get("tab") or "main").strip().lower()
    if tab not in {"main", "curve", "sdf", "vdf", "datatable"}:
        tab = "main"

    datasets = _deserialize(entry["datasets"])
    active_ids = body.get("active_ids") or []
    active = _select_datasets(datasets, active_ids)
    ref_curves = _entry_ref_curves(entry)
    custom_cols = _ordered_custom_cols(entry)

    if tab == "datatable":
        mode = _get_analysis_mode() or MODE_MTS
        return jsonify({
            "tab": tab,
            "backend": backend,
            "table_html": build_table_html(active, custom_cols, mode),
        })

    payload = _build_chart_payload(active, backend, ref_curves, tab)
    return jsonify(payload)


@app.route("/api/delete_files", methods=["POST"])
def api_delete_files():
    sid = session.get("sid")
    entry = _get_store_entry(sid)
    if not entry:
        return jsonify({"error": "no_data"}), 400

    body = request.get_json(silent=True) or {}
    ids = set(body.get("ids") or [])
    if not ids:
        return jsonify({"ok": True, "deleted": 0})

    datasets = _deserialize(entry["datasets"])
    kept = [d for d in datasets if d.get("id") not in ids]
    deleted = len(datasets) - len(kept)
    entry["datasets"] = _serialize(kept)

    custom_cols = _ordered_custom_cols(entry)
    for col_map in custom_cols.values():
        for did in list(col_map.keys()):
            if did in ids:
                col_map.pop(did, None)

    mode = _get_analysis_mode() or MODE_MTS
    rows = build_summary_rows(kept, custom_cols, mode)
    valid_ids = [d.get("id", "") for d in kept]
    return jsonify({
        "ok": True,
        "deleted": deleted,
        "parsed_count": len(kept),
        "summary_table_html": build_summary_table_html(rows, custom_cols, mode),
        "custom_col_names": list(custom_cols.keys()),
        "dataset_ids": valid_ids,
    })


@app.route("/api/custom_col", methods=["POST"])
def api_custom_col():
    sid = session.get("sid")
    entry = _get_store_entry(sid)
    if not entry:
        return jsonify({"error": "no_data"}), 400

    body = request.get_json(silent=True) or {}
    action = (body.get("action") or "").strip().lower()
    col_name = (body.get("col_name") or "").strip()
    custom_cols = entry.setdefault("custom_cols", {})
    col_order = entry.setdefault("custom_col_order", list(custom_cols.keys()))

    if action == "add":
        if not col_name:
            return jsonify({"error": "missing_col_name"}), 400
        custom_cols.setdefault(col_name, {})
        if col_name not in col_order:
            col_order.append(col_name)
    elif action == "set":
        did = (body.get("id") or "").strip()
        value = str(body.get("value") or "")
        if not did or not col_name:
            return jsonify({"error": "invalid_payload"}), 400
        custom_cols.setdefault(col_name, {})[did] = value
    elif action == "delete":
        if not col_name:
            return jsonify({"error": "missing_col_name"}), 400
        custom_cols.pop(col_name, None)
        entry["custom_col_order"] = [c for c in col_order if c != col_name]
    elif action == "reorder":
        order = body.get("order") or []
        if not isinstance(order, list):
            return jsonify({"error": "invalid_order"}), 400
        known = set(custom_cols.keys())
        cleaned = [c for c in order if isinstance(c, str) and c in known]
        for c in custom_cols.keys():
            if c not in cleaned:
                cleaned.append(c)
        entry["custom_col_order"] = cleaned
    else:
        return jsonify({"error": "invalid_action"}), 400

    mode = _get_analysis_mode() or MODE_MTS
    custom_cols = _ordered_custom_cols(entry)
    datasets = _deserialize(entry["datasets"])
    rows = build_summary_rows(datasets, custom_cols, mode)
    return jsonify({
        "ok": True,
        "summary_table_html": build_summary_table_html(rows, custom_cols, mode),
        "custom_col_names": list(custom_cols.keys()),
    })


@app.route("/api/ref_curve", methods=["POST"])
def api_ref_curve():
    sid = session.get("sid")
    entry = _get_store_entry(sid)
    if not entry:
        return jsonify({"error": "no_data"}), 400

    body = request.get_json(silent=True) or {}
    action = (body.get("action") or "").strip().lower()
    ref_tables = _entry_ref_tables(entry)

    if action == "upsert_table":
        raw_table = body.get("table")
        if not isinstance(raw_table, dict):
            return jsonify({"error": "invalid_table"}), 400
        table = _sanitize_ref_table(raw_table)
        speed_rows = [r for r in table.get("rows", []) if r.get("type") == "speed"]
        if not speed_rows:
            return jsonify({"error": "invalid_speed_row", "detail": "至少需要一行速度用于X轴"}), 400
        idx = body.get("idx")
        if isinstance(idx, int) and 0 <= idx < len(ref_tables):
            ref_tables[idx] = table
        else:
            ref_tables.append(table)
    elif action == "new_sample_table":
        ref_tables.append(_default_ref_table())
    elif action == "delete":
        idx = body.get("idx")
        if not isinstance(idx, int) or idx < 0 or idx >= len(ref_tables):
            return jsonify({"error": "invalid_index"}), 400
        ref_tables.pop(idx)
    else:
        return jsonify({"error": "invalid_action"}), 400

    entry["ref_tables"] = [_sanitize_ref_table(t) for t in ref_tables]
    ref_curves = _entry_ref_curves(entry)

    datasets = _deserialize(entry["datasets"])
    active_ids = body.get("active_ids") or []
    active = _select_datasets(datasets, active_ids)
    backend = session.get("plot_backend", "plotly")
    main_payload = _build_chart_payload(active, backend, ref_curves, "main")
    curve_payload = _build_chart_payload(active, backend, ref_curves, "curve")

    return jsonify({
        "ok": True,
        "ref_curves": ref_curves,
        "ref_tables": entry.get("ref_tables", []),
        "main_curve_html": main_payload.get("main_curve_html", ""),
        "curve_tab_html": curve_payload.get("curve_tab_html", ""),
    })


from mes_workspace import init_app as init_mes_workspace

init_mes_workspace(app)


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
