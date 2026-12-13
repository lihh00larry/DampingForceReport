# -*- coding: utf-8 -*-
"""Skip hidden / veryHidden worksheets when reading inspection workbooks (清单三.20)."""
from __future__ import annotations

import zipfile
from xml.etree import ElementTree as ET

HIDDEN_SHEET_STATES = {"hidden", "veryhidden"}
_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
}


def workbook_hidden_sheet_names(path) -> set[str]:
    """Read hidden/veryHidden names from xl/workbook.xml (works with read_only)."""
    names: set[str] = set()
    if not path:
        return names
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("xl/workbook.xml")
    except Exception:
        return names
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return names
    sheets = root.findall(".//m:sheet", _NS)
    if not sheets:
        sheets = [node for node in root.iter() if str(node.tag).rsplit("}", 1)[-1] == "sheet"]
    for sheet in sheets:
        name = sheet.attrib.get("name") or ""
        state = (sheet.attrib.get("state") or "visible").lower()
        if name and state in HIDDEN_SHEET_STATES:
            names.add(name)
    return names


def worksheet_state(ws) -> str:
    state = getattr(ws, "sheet_state", None)
    if state is None:
        state = getattr(ws, "state", "visible")
    return str(state or "visible").lower()


def worksheet_is_visible(ws, hidden_names: set[str] | None = None) -> bool:
    title = getattr(ws, "title", "") or ""
    if hidden_names is not None and title in hidden_names:
        return False
    return worksheet_state(ws) not in HIDDEN_SHEET_STATES


def iter_visible_worksheets(workbook, path=None, hidden_names: set[str] | None = None):
    names = hidden_names if hidden_names is not None else workbook_hidden_sheet_names(path)
    for ws in workbook.worksheets:
        if worksheet_is_visible(ws, names):
            yield ws


def detection_worksheet(workbook, path=None, hidden_names: set[str] | None = None):
    """Prefer the active sheet when it is visible; otherwise the first visible sheet."""
    names = hidden_names if hidden_names is not None else workbook_hidden_sheet_names(path)
    active = getattr(workbook, "active", None)
    if active is not None and worksheet_is_visible(active, names):
        return active
    return next(iter_visible_worksheets(workbook, hidden_names=names), None)
