"""Bounded MES force/speed standardization, retaining event and Group provenance."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import json
import math
import re
import time
import uuid

from flask import g, jsonify

from . import query, store
from .query import WorkspaceError
from .web import bp, body

TABLE = "GED_VIEW_TZX_W94"
ENGINE = "mes-force-1"
APPLICATION_ID = "builtin-force"
SCHEMA_HELP = {
    "source": {"table": "GUOKUNCPS." + TABLE, "max_rows": 50000,
               "filters": {"drawing": "", "device": "", "barcodes": [], "start": "", "end": "", "retests": "latest|all"}},
    "clean": [{"op": "deduplicate_all"}],
    "transform": [{"op": "force_standardize", "version": ENGINE}],
    "dashboard": [{"type": "force_speed", "title": "Force vs. Speed"}],
    "checks": [{"type": "force_quality"}],
}
REQUIRED = ("ID", "图纸号", "单品码", "设备编码", "生产时间", "结果", "过程项", "参数值")
POINT = re.compile(r"^Group(\d+)(第[一二三四五六七八九十百\d]+速)(?:[（(]([0-9.]+)\s*(?:m/s)?[)）])?(复原力|压缩力)(上限|下限|判断结果|判定结果)?$")
CURRENT = re.compile(r"^Group(\d+)激励电流$")
PASS = {"P", "PASS", "OK", "合格", "通过"}
FAIL = {"N", "NG", "FAIL", "不合格", "失败", "不通过"}


def approved():
    cfg = store.settings()
    if cfg["schema"] != "GUOKUNCPS" or TABLE not in cfg["objects"]:
        raise WorkspaceError("管理员尚未批准 GUOKUNCPS.GED_VIEW_TZX_W94。")
    return "GUOKUNCPS." + TABLE


def filters(value, *, allow_empty=False):
    if not isinstance(value, dict) or not value.keys() <= {"drawing", "barcodes", "device", "start", "end", "retests"}:
        raise WorkspaceError("看板筛选字段无效。")
    result = {key: value.get(key, "") for key in ("drawing", "device", "start", "end")}
    for key, item in result.items():
        if not isinstance(item, str) or len(item) > 255:
            raise WorkspaceError(f"{key} 筛选值无效。")
        result[key] = item.strip()
    codes = value.get("barcodes", [])
    if not isinstance(codes, list) or len(codes) > 20 or any(not isinstance(v, str) or not 1 <= len(v.strip()) <= 255 for v in codes):
        raise WorkspaceError("一次最多精确筛选 20 个单品码。")
    result["barcodes"] = list(dict.fromkeys(v.strip() for v in codes))
    result["retests"] = value.get("retests", "latest")
    if result["retests"] not in ("latest", "all"):
        raise WorkspaceError("重复测试选项须为 latest 或 all。")
    for key in ("start", "end"):
        if result[key]:
            try:
                result[key] = datetime.fromisoformat(result[key]).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError as exc:
                raise WorkspaceError("生产时间须为有效日期时间。") from exc
    if result["start"] and result["end"] and result["start"] >= result["end"]:
        raise WorkspaceError("结束时间必须晚于开始时间。")
    if not allow_empty and not (result["barcodes"] or result["drawing"] or (result["start"] and result["end"])):
        raise WorkspaceError("请指定单品码、图纸号或起止时间，禁止直接加载全库。")
    return result


def default_spec():
    return {"kind": "force", "title": "示功阻尼力看板",
            **json.loads(json.dumps(SCHEMA_HELP)), "source": {
                "table": "GUOKUNCPS." + TABLE, "max_rows": 50000, "filters": filters({}, allow_empty=True)}}


def validate_spec(spec, config):
    from . import pipeline
    pipeline.fields(spec, ("kind", "title", "source", "clean", "transform", "dashboard", "checks"))
    pipeline.text(spec["title"])
    pipeline.fields(spec["source"], ("table", "max_rows", "filters"))
    pipeline.require(spec["source"]["table"] == "GUOKUNCPS." + TABLE and
                     type(spec["source"]["max_rows"]) is int and spec["source"]["max_rows"] == 50000,
                     "示功读取阶段仅支持固定 MES 视图与 50000 行完整性上限。")
    pipeline.require(config["schema"] == "GUOKUNCPS" and TABLE in config["objects"], "示功视图尚未批准。")
    filters(spec["source"]["filters"], allow_empty=True)
    for key in ("clean", "transform", "checks"):
        pipeline.require(spec[key] == SCHEMA_HELP[key], f"示功 {key} 阶段须使用已支持的专用算子，不能静默忽略规则。")
    pipeline.require(isinstance(spec["dashboard"], list) and len(spec["dashboard"]) == 1, "示功看板须包含一个曲线宽表区块。")
    pipeline.fields(spec["dashboard"][0], ("type", "title"))
    pipeline.require(spec["dashboard"][0]["type"] == "force_speed", "示功看板类型须为 force_speed。")
    pipeline.text(spec["dashboard"][0]["title"])
    return spec


def ensure_application(db):
    """Install the tested built-in definition once; never rewrite published rules."""
    from . import pipeline
    from .web import runtime_engine
    if db.execute("SELECT 1 FROM pipelines WHERE id=?", (APPLICATION_ID,)).fetchone():
        return
    owner = db.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    if not owner:
        raise WorkspaceError("缺少管理员，无法安装内置看板应用。")
    spec = default_spec()
    encoded, now = pipeline.canonical(spec), time.time()
    db.execute("INSERT INTO pipelines(id,owner,name,spec,revision,updated_at) VALUES (?,?,?,?,1,?)",
               (APPLICATION_ID, owner["id"], spec["title"], encoded, now))
    db.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?)",
               ("builtin-force-v1", APPLICATION_ID, 1, encoded, pipeline.spec_hash(spec),
                runtime_engine(), owner["id"], now))


def evaluate(spec, overrides=None):
    selection = filters({**spec["source"]["filters"], **(overrides if overrides is not None else {})})
    result = standardize(read_rows(selection), selection)
    result.update(kind="force", title=spec["title"], chart_title=spec["dashboard"][0]["title"],
                  passed=bool(result["curves"]) and not result["warnings"] and
                  all(c["verdict"] == "合格" for c in result["curves"]))
    return result


def read_rows(selection):
    table = approved()
    clauses, binds = ['"过程项" LIKE \'Group%\''], {}
    for key, column in (("drawing", "图纸号"), ("device", "设备编码")):
        if selection[key]:
            clauses.append(f'"{column}" = :f_{key}')
            binds["f_" + key] = selection[key]
    for key, operator in (("start", ">="), ("end", "<")):
        if selection[key]:
            clauses.append(f'"生产时间" {operator} TO_DATE(:f_{key}_at, \'YYYY-MM-DD HH24:MI:SS\')')
            binds[f"f_{key}_at"] = selection[key]
    if selection["barcodes"]:
        keys = [f"f_code{i}" for i in range(len(selection["barcodes"]))]
        clauses.append('"单品码" IN (' + ",".join(":" + k for k in keys) + ")")
        binds.update(zip(keys, selection["barcodes"]))
    result = query.bridge("SELECT * FROM " + table + " WHERE " + " AND ".join(clauses), 50000, binds)
    if result["truncated"]:
        raise WorkspaceError("筛选结果超过 50000 原始行，未生成不完整曲线。请缩小时间、图纸或单品码范围。")
    return result


def numeric(value):
    number = float(str(value).strip())
    if not math.isfinite(number):
        raise ValueError("non-finite")
    return number


def standardize(source, selection):
    if source.get("truncated"):
        raise WorkspaceError("不能对截断数据标准化，请缩小筛选范围。")
    columns = source["columns"]
    if not set(REQUIRED) <= set(columns):
        raise WorkspaceError("MES 视图缺少标准化所需字段。")
    unique = list(dict.fromkeys(tuple(row) for row in source["rows"]))
    records = [dict(zip(columns, row)) for row in unique]
    grouped = defaultdict(list)
    for row in records:
        if str(row["过程项"]).startswith("Group"):
            key = tuple(row[k] for k in ("图纸号", "单品码", "设备编码", "ID", "生产时间"))
            grouped[key].append(row)
    latest = {}
    for key in grouped:
        order = (str(key[4] or ""), numeric(key[3]))
        if key[:3] not in latest or order > latest[key[:3]][0]:
            latest[key[:3]] = (order, key)
    chosen = {v[1] for v in latest.values()} if selection["retests"] == "latest" else set(grouped)
    if len(chosen) > 100:
        raise WorkspaceError("筛选后超过 100 个产品/设备测试事件，请缩小范围。")
    curves, warnings = [], []
    for key in sorted(chosen, key=lambda k: tuple(str(v) for v in k)):
        values = defaultdict(list)
        names = {str(row["过程项"]).strip() for row in grouped[key]}
        for row in grouped[key]:
            name = str(row["过程项"]).strip()
            value = row["参数值"]
            if value is not None and str(value).strip():
                values[name].append(str(value).strip())
        groups = sorted({re.match(r"^Group(\d+)", name)[1] for name in names if re.match(r"^Group(\d+)", name)}, key=int)
        event_results = {str(r["结果"]).strip().upper() for r in grouped[key] if r["结果"] is not None}
        for group in groups:
            issues, buckets = [], defaultdict(dict)
            prefix = f"Group{group}"

            def one(name, as_number=False):
                raw = values.get(name, [])
                try:
                    parsed = {numeric(v) if as_number else v.strip().upper() for v in raw}
                except (ValueError, OverflowError):
                    issues.append(f"{name} 非数值")
                    return None
                if len(parsed) > 1:
                    issues.append(f"{name} 存在冲突值，未取平均或覆盖")
                    return None
                return next(iter(parsed)) if parsed else None

            current = one(prefix + "激励电流", True)
            if current is None:
                issues.append("缺少有效激励电流")
            elif current < 0:
                issues.append("激励电流为负值")
                current = None
            for name in sorted(names):
                match = POINT.fullmatch(name)
                if match and match[1] == group:
                    bucket = buckets[(match[2], match[4])]
                    role = match[5] or "实际值"
                    if role == "实际值":
                        bucket.setdefault("actual", []).append((name, match[3]))
                    else:
                        if role in bucket:
                            issues.append(f"{match[2]}{match[4]}{role} 对应多个过程项，映射不明确")
                            bucket[role] = None
                        else:
                            bucket[role] = name
                elif name.startswith(prefix) and re.match(r"^Group(\d+)", name)[1] == group and not CURRENT.fullmatch(name):
                    issues.append(f"未识别过程项：{name}")
            points = []
            for (slot, direction), bucket in buckets.items():
                actual = bucket.get("actual", [])
                if not actual:
                    issues.append(f"{slot}{direction} 缺少实测项，无法确定速度")
                    continue
                if len(actual) != 1:
                    issues.append(f"{slot}{direction} 对应多个速度，标准映射不明确")
                    continue
                name, speed_text = actual[0]
                try:
                    speed = numeric(speed_text)
                    if speed <= 0:
                        raise ValueError()
                except (ValueError, TypeError):
                    issues.append(f"{name} 缺少有效正速度")
                    continue
                force = one(name, True)
                lower = one(bucket.get("下限", ""), True)
                upper = one(bucket.get("上限", ""), True)
                if force is None:
                    issues.append(f"{name} 缺少有效实测值")
                sign = 1 if direction == "复原力" else -1
                force = sign * abs(force) if force is not None else None
                if lower is not None and upper is not None:
                    lower, upper = sorted((sign * abs(lower), sign * abs(upper)))
                else:
                    issues.append(f"{name} 上下限不完整")
                    lower = upper = None
                judgement = one(bucket.get("判断结果", bucket.get("判定结果", "")))
                in_range = lower <= force <= upper if None not in (force, lower, upper) else None
                if judgement is None:
                    issues.append(f"{name} 缺少有效判定")
                elif judgement not in PASS | FAIL:
                    issues.append(f"{name} 未识别判定：{judgement}")
                points.append({"slot": slot, "direction": direction, "speed": speed, "force": force,
                               "lower": lower, "upper": upper, "judgement": judgement, "in_range": in_range})
            repeated = defaultdict(list)
            for point in points:
                repeated[(point["direction"], point["speed"])].append(point)
            for same in repeated.values():
                if len(same) > 1:
                    issues.append(f"{same[0]['direction']} {same[0]['speed']} 同速多项，未混合为一个点")
                    for p in same:
                        p["ambiguous"] = True
            if not points:
                issues.append("无可绘制的有效实测速度点")
            bad = bool(event_results & FAIL) or any(p["in_range"] is False or p["judgement"] in FAIL for p in points)
            verdict = "不合格" if bad else "待检查" if issues or not points or not event_results or bool(event_results - PASS) else "合格"
            curve = {"drawing": key[0], "barcode": key[1], "device": key[2], "event_id": key[3],
                     "at": key[4], "group": prefix, "current": current,
                     "points": sorted(points, key=lambda p: (p["direction"] != "复原力", p["speed"])),
                     "verdict": verdict, "mes_result": sorted(event_results), "issues": list(dict.fromkeys(issues))}
            curves.append(curve)
            warnings.extend(f"{key[1]} / {prefix}: {issue}" for issue in curve["issues"])
    if len(curves) > 400:
        raise WorkspaceError("曲线组超过 400，请缩小筛选范围。")
    if not curves:
        warnings.append("当前筛选范围没有可标准化的 Group 电流组，请检查筛选条件和过程项。")
    return {"engine": ENGINE, "filters": selection, "curves": curves, "warnings": warnings,
            "counts": {"raw": len(source["rows"]), "deduplicated": len(unique), "duplicates": len(source["rows"]) - len(unique),
                       "events": len(chosen), "omitted_retests": len(grouped) - len(chosen),
                       "products": len({k[:2] for k in chosen}), "groups": len(curves)},
            "source_window": "该视图自身仅包含数据库最近 7 天；结果仅代表当前筛选范围。"}


@bp.get("/api/force/options")
def force_options():
    source = query.bridge('SELECT "图纸号","单品码","设备编码" FROM ' + approved() + " WHERE ROWNUM <= 1200", 1200)
    items = list(dict.fromkeys(tuple(row) for row in source["rows"]))
    return jsonify(items=[dict(zip(("drawing", "barcode", "device"), row)) for row in items[:30]],
                   sample_only=True, note="最近 1200 参数行中的产品样本，不是全部产品目录；可直接输入精确单品码。")


@bp.post("/api/force/query")
def force_query():
    selection = filters(body())
    from .web import execute_release
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        ensure_application(db)
        release = db.execute("SELECT * FROM releases WHERE pipeline_id=? ORDER BY version DESC LIMIT 1",
                             (APPLICATION_ID,)).fetchone()
    run = execute_release(release, selection)
    return jsonify(**run["result"])


def save_result(db, result):
    ident = uuid.uuid4().hex
    db.execute("INSERT INTO board_results VALUES (?,?,?,?,?,?)",
                   (ident, g.user["id"], "示功阻尼力 · " + time.strftime("%m-%d %H:%M:%S"), "force",
                    json.dumps(result, ensure_ascii=False), time.time()))
    db.execute("DELETE FROM board_results WHERE owner=? AND id NOT IN "
                   "(SELECT id FROM board_results WHERE owner=? ORDER BY at DESC LIMIT 20)", (g.user["id"], g.user["id"]))
    store.audit(db, g.user["username"], "force_read", detail=json.dumps(result["counts"]))
    return ident


@bp.get("/api/force/results/<ident>")
def force_result(ident):
    with store.database() as db:
        row = db.execute("SELECT * FROM board_results WHERE id=? AND (owner=? OR ?='admin')",
                         (ident, g.user["id"], g.user["role"])).fetchone()
    if not row:
        raise WorkspaceError("成果不存在、已过期或没有权限。")
    return jsonify(id=ident, **json.loads(row["payload"]))
