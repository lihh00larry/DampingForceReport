"""Versioned, declarative pipeline engine. No eval, user code, HTML or shell execution."""
from __future__ import annotations

import json
import math

import pandas as pd

from .query import WorkspaceError, validate_sql
from .store import digest


ENGINE = "mes-dsl-1"
STAGES = ("global", "force", "sql", "read", "clean", "transform", "dashboard", "check")
EXAMPLE = {
    "title": "MES 数据看板",
    "source": {"sql": "SELECT * FROM GUOKUNCPS.GED_VIEW_TZX_W94 WHERE ROWNUM <= 200", "max_rows": 5000},
    "clean": [], "transform": [],
    "dashboard": [{"type": "table", "title": "处理结果"}],
    "checks": [],
}
SCHEMA_HELP = {
    "source": {"sql": "单条 Oracle 11g SELECT，必须使用批准的全限定表名", "max_rows": "1..50000"},
    "clean": [
        {"op": "trim", "columns": ["字段"]},
        {"op": "fill", "column": "字段", "value": "填充值"},
        {"op": "drop_null", "columns": ["字段"]},
        {"op": "deduplicate", "columns": ["字段"]},
        {"op": "cast", "column": "字段", "type": "number|string|datetime"},
    ],
    "transform": [
        {"op": "select", "columns": ["字段"]},
        {"op": "filter", "column": "字段", "operator": "eq|ne|gt|ge|lt|le|contains", "value": "比较值"},
        {"op": "derive", "column": "新字段", "operator": "add|subtract|multiply|divide",
         "left": {"column": "字段"}, "right": {"value": 100}},
        {"op": "group", "by": ["字段"], "metrics": [
            {"column": "数值字段", "op": "sum|mean|min|max|count", "as": "新字段"}
        ]},
        {"op": "sort", "columns": ["字段"], "ascending": True},
    ],
    "dashboard": [
        {"type": "table", "title": "数据"},
        {"type": "metric", "title": "指标", "column": "字段", "aggregate": "sum|mean|min|max|count"},
        {"type": "bar|line|scatter", "title": "图表", "x": "字段", "y": "数值字段"},
    ],
    "checks": [
        {"type": "not_null|unique", "column": "字段"},
        {"type": "range", "column": "字段", "min": 0, "max": 100},
    ],
}


def require(condition, message):
    if not condition:
        raise WorkspaceError(message)


def text(value):
    require(isinstance(value, str) and 0 < len(value) <= 128, "字段/标题必须为 1–128 字符。")


def fields(item, required, optional=()):
    require(isinstance(item, dict), "规则必须是 JSON 对象。")
    require(set(required) <= item.keys() and item.keys() <= set(required) | set(optional),
            f"规则字段无效，需要 {', '.join(required)}。")


def names(items):
    require(isinstance(items, list) and 1 <= len(items) <= 100, "字段列表须包含 1–100 项。")
    for name in items:
        text(name)
    require(len(set(items)) == len(items), "字段列表不能重复。")


def scalar(v):
    require(v is None or type(v) in (str, bool, int, float), "仅支持简单值。")
    if isinstance(v, str):
        require(len(v) <= 1000, "文本值过长。")
    if type(v) in (int, float):
        require(math.isfinite(v), "数值必须有限。")


def validate(spec, config):
    if isinstance(spec, dict) and spec.get("kind") == "force":
        from .force import validate_spec
        return validate_spec(spec, config)
    fields(spec, ("title", "source", "clean", "transform", "dashboard", "checks"))
    text(spec["title"])
    fields(spec["source"], ("sql", "max_rows"))
    validate_sql(spec["source"]["sql"], config)
    cap = spec["source"]["max_rows"]
    require(type(cap) is int and 1 <= cap <= 50000, "max_rows 须为 1–50000。")
    for key in ("clean", "transform", "dashboard", "checks"):
        require(isinstance(spec[key], list) and len(spec[key]) <= 20, f"{key} 最多 20 条规则。")
    require(1 <= len(spec["dashboard"]) <= 8, "看板须包含 1–8 个区块。")
    for item in spec["clean"]:
        require(isinstance(item, dict), "清理规则无效。")
        op = item.get("op")
        if op in ("trim", "drop_null", "deduplicate"):
            fields(item, ("op", "columns")); names(item["columns"])
        elif op == "fill":
            fields(item, ("op", "column", "value")); text(item["column"]); scalar(item["value"])
            require(item["value"] is not None, "填充值不能为 null。")
        elif op == "cast":
            fields(item, ("op", "column", "type")); text(item["column"])
            require(item["type"] in ("number", "string", "datetime"), "不支持的转换类型。")
        else:
            raise WorkspaceError("不支持的清理操作。")
    for item in spec["transform"]:
        require(isinstance(item, dict), "转换规则无效。")
        op = item.get("op")
        if op in ("select", "sort"):
            fields(item, ("op", "columns"), ("ascending",) if op == "sort" else ())
            names(item["columns"])
            require(type(item.get("ascending", True)) is bool, "ascending 必须为布尔值。")
        elif op == "filter":
            fields(item, ("op", "column", "operator", "value")); text(item["column"]); scalar(item["value"])
            require(item["operator"] in ("eq", "ne", "gt", "ge", "lt", "le", "contains"), "不支持的筛选操作。")
            require(item["value"] is not None, "空值请使用清理阶段处理。")
        elif op == "derive":
            fields(item, ("op", "column", "operator", "left", "right")); text(item["column"])
            require(item["operator"] in ("add", "subtract", "multiply", "divide"), "不支持的运算。")
            for key in ("left", "right"):
                operand = item[key]
                require(isinstance(operand, dict) and len(operand) == 1, "运算项只能指定 column 或 value。")
                if "column" in operand:
                    text(operand["column"])
                else:
                    fields(operand, ("value",))
                    require(type(operand["value"]) in (int, float), "常量必须为数值。")
                    scalar(operand["value"])
        elif op == "group":
            fields(item, ("op", "by", "metrics")); names(item["by"])
            require(isinstance(item["metrics"], list) and 1 <= len(item["metrics"]) <= 20, "聚合指标数量无效。")
            for metric in item["metrics"]:
                fields(metric, ("column", "op", "as")); text(metric["column"]); text(metric["as"])
                require(metric["op"] in ("sum", "mean", "min", "max", "count"), "聚合操作无效。")
            labels = item["by"] + [m["as"] for m in item["metrics"]]
            require(len(labels) == len(set(labels)), "聚合输出字段不能重复。")
        else:
            raise WorkspaceError("不支持的处理操作。")
    for block in spec["dashboard"]:
        require(isinstance(block, dict), "看板区块无效。")
        kind = block.get("type")
        if kind == "table":
            fields(block, ("type", "title"))
        elif kind == "metric":
            fields(block, ("type", "title", "column", "aggregate")); text(block["column"])
            require(block["aggregate"] in ("sum", "mean", "min", "max", "count"), "指标聚合无效。")
        elif kind in ("bar", "line", "scatter"):
            fields(block, ("type", "title", "x", "y")); text(block["x"]); text(block["y"])
        else:
            raise WorkspaceError("不支持的看板类型；不允许 HTML 或脚本。")
        text(block["title"])
    for check in spec["checks"]:
        require(isinstance(check, dict), "检查规则无效。")
        if check.get("type") == "range":
            fields(check, ("type", "column", "min", "max"))
            for key in ("min", "max"):
                require(type(check[key]) in (int, float), "检查阈值必须为数值。"); scalar(check[key])
            require(check["min"] <= check["max"], "检查下限不能大于上限。")
        else:
            fields(check, ("type", "column"))
            require(check["type"] in ("not_null", "unique"), "不支持的检查。")
        text(check["column"])
    return spec


def canonical(spec):
    return json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def spec_hash(spec):
    return digest(ENGINE + ":" + canonical(spec))


def table(frame):
    return {"columns": list(frame.columns), "rows": json.loads(frame.to_json(
        orient="values", date_format="iso", force_ascii=False
    ))}


def execute(spec, result):
    require(not result["truncated"], "读取结果超过流水线行数上限；请增加上限或在 SQL 中限定业务范围，禁止对截断结果发布。")
    require(len(result["columns"]) == len(set(result["columns"])), "查询列名重复，请设置唯一别名。")
    df = pd.DataFrame(result["rows"], columns=result["columns"])
    stages = [{"stage": "read", "rows": len(df), "columns": len(df.columns)}]
    try:
        for item in spec["clean"]:
            op = item["op"]
            if op == "trim":
                for col in item["columns"]:
                    df[col] = df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
            elif op == "fill":
                df[item["column"]] = df[item["column"]].fillna(item["value"])
            elif op == "drop_null":
                df = df.dropna(subset=item["columns"])
            elif op == "deduplicate":
                df = df.drop_duplicates(subset=item["columns"])
            elif op == "cast":
                col = item["column"]
                if item["type"] == "number":
                    df[col] = pd.to_numeric(df[col], errors="raise")
                elif item["type"] == "datetime":
                    df[col] = pd.to_datetime(df[col], errors="raise")
                else:
                    df[col] = df[col].astype("string")
        stages.append({"stage": "clean", "rows": len(df), "columns": len(df.columns)})
        for item in spec["transform"]:
            op = item["op"]
            if op == "select":
                df = df[item["columns"]].copy()
            elif op == "sort":
                df = df.sort_values(item["columns"], ascending=item.get("ascending", True), kind="stable")
            elif op == "filter":
                series, value = df[item["column"]], item["value"]
                method = item["operator"]
                mask = series.astype("string").str.contains(str(value), regex=False, na=False) if method == "contains" else getattr(series, method)(value)
                df = df[mask].copy()
            elif op == "derive":
                def operand(value):
                    return pd.to_numeric(df[value["column"]], errors="raise") if "column" in value else value["value"]
                left, right = operand(item["left"]), operand(item["right"])
                if item["operator"] == "divide":
                    require(not (right.eq(0).any() if isinstance(right, pd.Series) else right == 0), "计算遇到除零。")
                operations = {"add": lambda: left + right, "subtract": lambda: left - right,
                              "multiply": lambda: left * right, "divide": lambda: left / right}
                df[item["column"]] = operations[item["operator"]]()
            elif op == "group":
                for m in item["metrics"]:
                    if m["op"] != "count":
                        df[m["column"]] = pd.to_numeric(df[m["column"]], errors="raise")
                df = df.groupby(item["by"], dropna=False, sort=False).agg(**{
                    m["as"]: pd.NamedAgg(column=m["column"], aggfunc=m["op"]) for m in item["metrics"]
                }).reset_index()
        for col in df.select_dtypes(include="number"):
            require(df[col].dropna().map(math.isfinite).all(), f"{col} 产生非有限数值。")
        stages.append({"stage": "transform", "rows": len(df), "columns": len(df.columns)})
        checks = []
        for rule in spec["checks"]:
            values = df[rule["column"]]
            if rule["type"] == "not_null":
                failures = int(values.isna().sum())
            elif rule["type"] == "unique":
                failures = int(values.duplicated(keep=False).sum())
            else:
                numbers = pd.to_numeric(values, errors="raise")
                failures = int((~numbers.between(rule["min"], rule["max"]) | numbers.isna()).sum())
            checks.append({**rule, "failures": failures, "passed": failures == 0})
        blocks = []
        for block in spec["dashboard"]:
            view = dict(block)
            if block["type"] == "table":
                view.update(table(df.head(200)))
                view["truncated"] = len(df) > 200
            elif block["type"] == "metric":
                values = df[block["column"]]
                if block["aggregate"] != "count":
                    values = pd.to_numeric(values, errors="raise")
                val = getattr(values, block["aggregate"])()
                view["value"] = None if pd.isna(val) else float(val)
            else:
                require(len(df) <= 10000, "图表超过 10000 点，请先筛选/聚合；不会自动抽稀原始结果。")
                values = df[[block["x"], block["y"]]].copy()
                values[block["y"]] = pd.to_numeric(values[block["y"]], errors="raise")
                view["data"] = table(values)["rows"]
            blocks.append(view)
        return {"data": table(df.head(500)), "row_count": len(df), "preview_truncated": len(df) > 500,
                "stages": stages, "checks": checks, "blocks": blocks,
                "passed": all(c["passed"] for c in checks), "engine": ENGINE}
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        if isinstance(exc, WorkspaceError):
            raise
        raise WorkspaceError(f"规则执行失败（{type(exc).__name__}）：请核对字段、类型和运算规则。") from exc
