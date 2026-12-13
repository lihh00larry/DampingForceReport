"""Accumulate uploaded analysis workbooks across multiple add-file batches."""

from __future__ import annotations

from pathlib import Path


ALLOWED_SUFFIXES = {".xlsx", ".xlsm", ".txt"}


def allowed_name(name: str) -> bool:
    return Path(name or "").suffix.lower() in ALLOWED_SUFFIXES


def normalize_relpath(relative_path: str | None, name: str) -> str:
    raw = str(relative_path or name or "").replace("\\", "/").strip().lstrip("/")
    return raw or Path(name or "").name


def has_directory(relative_path: str | None, name: str) -> bool:
    rel = normalize_relpath(relative_path, name)
    return "/" in rel


def entry_key(name: str, relative_path: str | None, size: int) -> str:
    rel = normalize_relpath(relative_path, name)
    return f"{rel.lower()}::{int(size or 0)}"


def _name(entry: dict) -> str:
    return Path(entry.get("name") or "").name.lower()


def _rel(entry: dict) -> str:
    return normalize_relpath(entry.get("relativePath"), entry.get("name") or "").lower()


def _size(entry: dict) -> int:
    return int(entry.get("size") or 0)


def _has_dir(entry: dict) -> bool:
    return "/" in _rel(entry)


def find_match_index(existing: list[dict], incoming: dict) -> tuple[int | None, str | None]:
    """Locate an existing row that the incoming file should merge into.

    Returns (index, reason):
      - path: same relative path (folder selection)
      - namesize: same file name and size
      - name: same file name only (filename-only items; used to replace)
    """
    inc_name = _name(incoming)
    inc_rel = _rel(incoming)
    inc_size = _size(incoming)
    inc_dir = "/" in inc_rel

    if inc_dir:
        for index, item in enumerate(existing):
            if _rel(item) == inc_rel:
                return index, "path"

    for index, item in enumerate(existing):
        if _name(item) != inc_name or _size(item) != inc_size:
            continue
        if inc_dir and _has_dir(item) and _rel(item) != inc_rel:
            continue
        return index, "namesize"

    if not inc_dir:
        for index, item in enumerate(existing):
            if not _has_dir(item) and _name(item) == inc_name:
                return index, "name"
    return None, None


def merge_file_entries(existing: list[dict], incoming: list[dict]) -> tuple[list[dict], list[dict]]:
    """Append incoming files onto the accumulated list.

    Same path, or same name+size, is not added twice (skip, keep the existing row
    when size is unchanged; replace when the same path or same filename-only
    name comes in with a different size). Files that share a name but live in
    different folders are both kept.
    """
    merged = [dict(item) for item in existing]
    mutations: list[dict] = []
    for raw in incoming:
        entry = dict(raw)
        entry["name"] = Path(entry.get("name") or "").name
        entry["relativePath"] = normalize_relpath(entry.get("relativePath"), entry["name"])
        entry["size"] = _size(entry)
        index, reason = find_match_index(merged, entry)
        if index is None:
            merged.append(entry)
            mutations.append({"action": "add", "index": len(merged) - 1, "entry": entry, "previous": None})
            continue
        previous = merged[index]
        if reason in {"path", "namesize"} and _size(previous) == entry["size"]:
            mutations.append({"action": "skip", "index": index, "entry": entry, "previous": previous})
            continue
        merged[index] = entry
        mutations.append({"action": "replace", "index": index, "entry": entry, "previous": previous})
    for item in merged:
        item["key"] = entry_key(item["name"], item.get("relativePath"), item.get("size") or 0)
    return merged, mutations


def remove_file_entry(existing: list[dict], *, key: str | None = None, relative_path: str | None = None,
                      name: str | None = None, size: int | None = None) -> tuple[list[dict], dict | None]:
    """Remove one accumulated file. Prefer key; fall back to path or name+size."""
    target = None
    for item in existing:
        if key and item.get("key") == key:
            target = item
            break
        if relative_path and _rel(item) == normalize_relpath(relative_path, name or "").lower():
            if size is None or _size(item) == int(size):
                target = item
                break
        if not relative_path and name and _name(item) == Path(name).name.lower():
            if size is None or _size(item) == int(size):
                target = item
                break
    if target is None:
        return [dict(item) for item in existing], None
    remaining = [dict(item) for item in existing if item is not target]
    return remaining, dict(target)


def next_store_index(existing: list[dict]) -> int:
    used = [-1]
    for item in existing:
        stored = Path(str(item.get("stored") or "")).name
        digits = []
        for char in stored:
            if char.isdigit():
                digits.append(char)
            else:
                break
        if digits and stored[len(digits):len(digits) + 1] == "_":
            used.append(int("".join(digits)))
    return max(used) + 1


def public_file(entry: dict) -> dict:
    return {
        "name": entry.get("name") or "",
        "relativePath": entry.get("relativePath") or entry.get("name") or "",
        "size": int(entry.get("size") or 0),
        "device": entry.get("device") or "",
        "key": entry.get("key") or entry_key(entry.get("name") or "", entry.get("relativePath"), entry.get("size") or 0),
    }
