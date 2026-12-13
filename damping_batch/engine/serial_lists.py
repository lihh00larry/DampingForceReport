"""Parse and match batches of product serial numbers."""

from __future__ import annotations

import re

SPLIT_RE = re.compile(r"[,;|，；、\s]+")
HEADER_RE = re.compile(r"^(序列号|产品序列号|产品编号|编号|图号|serial|serialno|serial_number|id|damperid)$", re.I)


def normalize_serial_key(value: str) -> str:
    return re.sub(r"[\s:：]", "", str(value or "")).upper()


def parse_serial_list(text: str) -> list[str]:
    """Split pasted or file text on commas, semicolons, pipes, or whitespace.

    Keeps original spelling for display, but drops exact duplicates after
    normalization (spaces and colons removed, case-insensitive).
    """
    seen: set[str] = set()
    out: list[str] = []
    for part in SPLIT_RE.split(str(text or "")):
        item = part.strip().strip("'\"")
        if not item or HEADER_RE.match(item):
            continue
        key = normalize_serial_key(item)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _contains(available_key: str, query_key: str) -> bool:
    if not query_key:
        return False
    return query_key == available_key or query_key in available_key or available_key.endswith(query_key)


def match_serials(queries: list[str], available_ids: list[str]) -> dict:
    """Match user queries to known damper IDs.

    Exact normalized match wins. Otherwise a unique substring / suffix hit is
    accepted. Ambiguous substring hits return every match and are flagged.
    Queries with no hit go into ``missing`` — they are never silently dropped.
    """
    index: dict[str, list[str]] = {}
    for damper_id in available_ids:
        index.setdefault(normalize_serial_key(damper_id), []).append(damper_id)

    found_rows: list[dict] = []
    missing: list[str] = []
    ambiguous: list[dict] = []
    ordered_ids: list[str] = []
    seen_ids: set[str] = set()

    for query in queries:
        qkey = normalize_serial_key(query)
        hits: list[str] = []
        if qkey in index:
            hits = list(index[qkey])
        else:
            for akey, ids in index.items():
                if _contains(akey, qkey):
                    hits.extend(ids)
            # unique-ify while preserving order
            uniq = []
            seen = set()
            for item in hits:
                if item not in seen:
                    seen.add(item)
                    uniq.append(item)
            hits = uniq
        if not hits:
            missing.append(query)
            continue
        if qkey not in index and len(hits) > 1:
            ambiguous.append({"query": query, "ids": hits})
        for damper_id in hits:
            found_rows.append({"query": query, "id": damper_id})
            if damper_id not in seen_ids:
                seen_ids.add(damper_id)
                ordered_ids.append(damper_id)
    return {
        "found": found_rows,
        "missing": missing,
        "ambiguous": ambiguous,
        "orderedIds": ordered_ids,
    }


def first_column_values(rows) -> list[str]:
    """Take the first nonempty cell in each row, skipping a header row."""
    texts: list[str] = []
    for row in rows:
        if row is None:
            continue
        if not isinstance(row, (list, tuple)):
            row = [row]
        cell = ""
        for item in row:
            if item is None:
                continue
            text = str(item).strip()
            if text:
                cell = text
                break
        if cell:
            texts.append(cell)
    return parse_serial_list("\n".join(texts))
