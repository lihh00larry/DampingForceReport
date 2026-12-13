"""Dedicated process: Oracle 11g thick mode, read-only transaction, bounded fetch."""
from __future__ import annotations

import datetime
import decimal
import json
import os
import re
import sys


def value(item):
    if item is None or isinstance(item, (str, int, float)):
        return item
    if isinstance(item, (datetime.date, datetime.datetime, decimal.Decimal)):
        return str(item)
    raise ValueError("Unsupported Oracle column type; explicitly project scalar columns")


def main():
    try:
        import oracledb

        payload = json.load(sys.stdin)
        limit = int(payload["limit"])
        if not 1 <= limit <= 50000:
            raise ValueError("Row limit")
        oracledb.init_oracle_client(lib_dir=os.environ["MES_ORACLE_LIB"])
        with oracledb.connect(
            user=os.environ["MES_ORACLE_USER"], password=os.environ["MES_ORACLE_PASSWORD"],
            dsn=os.environ["MES_ORACLE_DSN"],
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.arraysize = 500
                binds = payload.get("binds", {})
                if not isinstance(binds, dict) or any(not re.fullmatch(r"[a-z][a-z0-9_]*", k) or k == "mes_limit" for k in binds):
                    raise ValueError("Invalid bind parameters")
                cursor.execute(f"SELECT * FROM ({payload['sql']}) WHERE ROWNUM <= :mes_limit",
                               {**binds, "mes_limit": limit + 1})
                names = [d[0] for d in cursor.description]
                if len(names) != len(set(names)):
                    raise ValueError("Duplicate column names; provide unique aliases")
                rows, size = [], 0
                while True:
                    batch = cursor.fetchmany(500)
                    if not batch:
                        break
                    for row in batch:
                        converted = [value(v) for v in row]
                        size += len(json.dumps(converted, ensure_ascii=False).encode("utf-8"))
                        if size > 32 * 1024 * 1024:
                            raise ValueError("Result exceeds 32 MiB budget")
                        rows.append(converted)
                print(json.dumps({"ok": True, "columns": names, "rows": rows[:limit],
                                  "truncated": len(rows) > limit}, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        # Process boundary: structured failure, never print credentials or row contents.
        match = re.search(r"\b(?:ORA|DPY|DPI)-\d+", str(exc))
        code = match.group() if match else (
            "DRIVER_MISSING" if isinstance(exc, ImportError) else
            "RESULT_OR_CONFIG_INVALID" if isinstance(exc, (ValueError, KeyError)) else "CLIENT_ERROR"
        )
        print(json.dumps({"ok": False, "code": code}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
