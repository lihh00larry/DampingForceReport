"""Oracle 11g adapter derived from reference/02's isolated thick-client design."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.scope import Scope, traverse_scope


class WorkspaceError(ValueError):
    pass


IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]{0,127}$")
_query_slots = threading.BoundedSemaphore(2)
# An explicit function set prevents SELECT from invoking user/package procedures.
FUNCTIONS = {
    "ABS", "AVG", "CAST", "CEIL", "CEILING", "COALESCE", "COUNT", "DECODE",
    "EXTRACT", "FLOOR", "GREATEST", "LEAST", "LENGTH", "LOWER", "LTRIM", "MAX",
    "MIN", "MOD", "NVL", "NVL2", "ROUND", "ROW_NUMBER", "RTRIM", "SUBSTR",
    "SUBSTRING", "SUM", "TO_CHAR", "TO_DATE", "TO_NUMBER", "TRIM", "TRUNC", "UPPER",
    "CASE", "IF", "AND", "OR", "CURRENT_DATE", "CURRENT_TIMESTAMP",
    "STR_TO_DATE", "DATE_TRUNC", "DECODE_CASE",
}


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise WorkspaceError("数据库对象名称无效。")
    return value.upper()


def validate_sql(sql, config):
    if not isinstance(sql, str) or not 1 <= len(sql.strip()) <= 20000:
        raise WorkspaceError("SQL 长度须为 1–20000 字符。")
    sql = sql.strip().removesuffix(";").strip()
    if "--" in sql or "/*" in sql or "@" in sql:
        raise WorkspaceError("不支持 SQL 注释、提示或数据库链接。")
    try:
        statements = parse(sql, read="oracle")
    except SqlglotError as exc:
        raise WorkspaceError("SQL 语法无法通过 Oracle 只读校验。") from exc
    if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise WorkspaceError("仅允许单条 SELECT / WITH 查询。")
    tree = normalize_identifiers(statements[0], dialect="oracle")
    forbidden = {"Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter",
                 "Command", "Into", "Lock", "Transaction", "Execute", "Use",
                 "Grant", "Revoke", "NextValueFor", "Dot"}
    for node in tree.walk():
        if type(node).__name__ in forbidden:
            raise WorkspaceError("SQL 包含不允许的操作或包函数。")
        if isinstance(node, exp.Column) and node.name.upper() in ("NEXTVAL", "CURRVAL"):
            raise WorkspaceError("不允许读取或更新序列。")
        if isinstance(node, exp.Func):
            name = node.name.upper() if isinstance(node, exp.Anonymous) else node.sql_name().upper()
            if name not in FUNCTIONS:
                raise WorkspaceError(f"不允许函数 {name}；请使用已批准的只读函数。")
    allowed = {f"{identifier(config['schema'])}.{identifier(t)}" for t in config["objects"]}
    found = False
    for scope in traverse_scope(tree):
        for table in scope.tables:
            if not table.db and isinstance(scope.sources.get(table.alias_or_name), Scope):
                continue
            found = True
            if table.catalog or not table.db or f"{table.db}.{table.name}" not in allowed:
                raise WorkspaceError("查询对象不在管理员批准的 schema/表视图白名单内；请使用全限定名称。")
    if not found:
        raise WorkspaceError("查询必须读取至少一个已批准的 MES 表或视图。")
    return sql


def bridge(sql, limit=200, binds=None):
    if not _query_slots.acquire(blocking=False):
        raise WorkspaceError("MES 查询并发已满（最多 2 个），请稍后重试。")
    try:
        return _bridge(sql, limit, binds)
    finally:
        _query_slots.release()


def _bridge(sql, limit=200, binds=None):
    password = os.environ.get("MES_ORACLE_PASSWORD")
    dsn = os.environ.get("MES_ORACLE_DSN")
    user = os.environ.get("MES_ORACLE_USER")
    lib = os.environ.get("MES_ORACLE_LIB")
    if not all((password, dsn, user, lib)):
        raise WorkspaceError("MES 未配置：需要 MES_ORACLE_DSN/USER/PASSWORD/LIB。凭据仅在服务器配置。")
    python = os.environ.get("MES_ORACLE_PYTHON", sys.executable)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        result = subprocess.run(
            [python, str(Path(__file__).with_name("oracle_runner.py"))],
            input=json.dumps({"sql": sql, "limit": limit, "binds": binds or {}}).encode("utf-8"),
            capture_output=True, timeout=60, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise WorkspaceError("MES 查询超过 60 秒，查询子进程已终止；请缩小范围。") from exc
    except OSError as exc:
        raise WorkspaceError("无法启动 Oracle 解释器，请检查 MES_ORACLE_PYTHON。") from exc
    try:
        payload = json.loads(result.stdout)
    except (ValueError, UnicodeError) as exc:
        raise WorkspaceError("Oracle 桥接未返回有效结果，请检查驱动和服务器配置。") from exc
    if result.returncode or not payload.get("ok"):
        # Never reflect raw driver errors, which may contain connection details.
        code = str(payload.get("code", "CLIENT_ERROR"))
        if not re.fullmatch(r"[A-Z0-9_-]{1,40}", code):
            code = "CLIENT_ERROR"
        raise WorkspaceError(f"Oracle 查询失败（{code}），请检查只读账号、客户端、网络和 SQL。")
    return {k: payload[k] for k in ("columns", "rows", "truncated")}


def query(sql, config, limit=200):
    if type(limit) is not int or not 1 <= limit <= 50000:
        raise WorkspaceError("行数上限必须为 1–50000 的整数。")
    return bridge(validate_sql(sql, config), limit)


def columns(table, config):
    table = identifier(table)
    if table not in config["objects"]:
        raise WorkspaceError("表不在白名单中。")
    owner = identifier(config["schema"])
    return bridge(
        "SELECT column_name, data_type, nullable FROM all_tab_columns "
        f"WHERE owner = '{owner}' AND table_name = '{table}' ORDER BY column_id", 1000
    )


def csv_bytes(result):
    out = io.StringIO(newline="")
    writer = csv.writer(out)

    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    writer.writerow([safe(v) for v in result["columns"]])
    writer.writerows([safe(v) for v in row] for row in result["rows"])
    return ("\ufeff" + out.getvalue()).encode("utf-8")
