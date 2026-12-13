"""Drawing-number (图号) classification, serial extraction, and device naming."""

from __future__ import annotations

import re
from pathlib import Path


# Stems only: do not require the catalogue -0/-5 ending.
# These lists are mutated in place by refresh_drawing_maps so importers that
# did "from drawing_codes import FRONT_LEFT_PREFIXES" keep seeing updates.
FRONT_LEFT_PREFIXES = ["EQ70212E", "SQE724962E"]
FRONT_RIGHT_PREFIXES = ["EQ70211E", "SQE724951E"]
REAR_LEFT_PREFIXES = ["AQ70802E", "SQA700582E"]
REAR_RIGHT_PREFIXES = ["AQ70801E", "SQA700571E"]

SIDE_PREFIXES = {
    "left": list(FRONT_LEFT_PREFIXES + REAR_LEFT_PREFIXES),
    "right": list(FRONT_RIGHT_PREFIXES + REAR_RIGHT_PREFIXES),
}

ALL_DRAWING_STEMS = list(
    FRONT_LEFT_PREFIXES + FRONT_RIGHT_PREFIXES + REAR_LEFT_PREFIXES + REAR_RIGHT_PREFIXES
)

# stem.upper() -> {"position": "front"|"rear", "side": "left"|"right", "productId": str}
STEM_META: dict[str, dict] = {}

# Existing EQ/AQ + DZN01...A#### IDs, plus SQE/SQA of the same shape.
# SQE/SQA must be listed before EQ/AQ so a search does not latch onto a later substring.
# Prefer the 图号+DZN token when present; a trailing SettingNo -数字 retest suffix stays out of the key.
SERIAL_DZN_RE = re.compile(r"((?:SQE|SQA|EQ|AQ)[A-Z0-9-]*?DZN01\d{6}A\d{4,})(?:-\d+)?", re.I)
SERIAL_RE = re.compile(r"((?:SQE|SQA|EQ|AQ)[A-Z0-9-]*?A\d{4,})", re.I)
DEVICE_RE = re.compile(r"([123])\s*号机")
TOKEN_RE = re.compile(r"[A-Z0-9-]+", re.I)
LINE_LEFT_TOKENS = ("左侧", "左工位", "产线左")
LINE_RIGHT_TOKENS = ("右侧", "右工位", "产线右")


def refresh_drawing_maps(groups: dict | None = None, meta: list | None = None) -> None:
    """Replace prefix lists with the current product catalog (plus factory stems)."""
    groups = groups or {}
    if groups:
        FRONT_LEFT_PREFIXES[:] = list(dict.fromkeys(groups.get("front-left") or FRONT_LEFT_PREFIXES))
        FRONT_RIGHT_PREFIXES[:] = list(dict.fromkeys(groups.get("front-right") or FRONT_RIGHT_PREFIXES))
        REAR_LEFT_PREFIXES[:] = list(dict.fromkeys(groups.get("rear-left") or REAR_LEFT_PREFIXES))
        REAR_RIGHT_PREFIXES[:] = list(dict.fromkeys(groups.get("rear-right") or REAR_RIGHT_PREFIXES))
    SIDE_PREFIXES["left"] = list(FRONT_LEFT_PREFIXES + REAR_LEFT_PREFIXES)
    SIDE_PREFIXES["right"] = list(FRONT_RIGHT_PREFIXES + REAR_RIGHT_PREFIXES)
    ALL_DRAWING_STEMS[:] = list(
        dict.fromkeys(FRONT_LEFT_PREFIXES + FRONT_RIGHT_PREFIXES + REAR_LEFT_PREFIXES + REAR_RIGHT_PREFIXES)
    )
    STEM_META.clear()
    for stem, position, side, product_id in meta or ():
        key = str(stem or "").upper()
        if not key:
            continue
        current = STEM_META.get(key)
        # Keep the longest-defined mapping; later equal-length stems do not override.
        if current and len(current.get("stem") or "") > len(key):
            continue
        STEM_META[key] = {"position": position, "side": side, "productId": product_id, "stem": key}


def _meta_for_serial(serial) -> dict | None:
    text = str(serial or "").upper()
    if not text:
        return None
    hits = [(len(stem), info) for stem, info in STEM_META.items() if stem and text.startswith(stem)]
    if not hits:
        return None
    hits.sort(key=lambda item: -item[0])
    return hits[0][1]


def extract_serial(text):
    """Return the canonical serial: colons removed, 图号+DZN token, no -数字 suffix."""
    raw = str(text or "").replace(":", "")
    match = SERIAL_DZN_RE.search(raw)
    if match:
        return match.group(1).upper()
    match = SERIAL_RE.search(raw)
    if match:
        return match.group(1).upper()
    upper = raw.upper()
    found = []
    for stem in ALL_DRAWING_STEMS:
        idx = upper.find(stem)
        if idx >= 0:
            token = TOKEN_RE.match(upper[idx:])
            if token:
                found.append((len(stem), idx, token.group(0)))
    if not found:
        return None
    found.sort(key=lambda item: (-item[0], item[1]))
    return found[0][2]


def serial_position(serial):
    """Return 'front', 'rear', or None. Catalog 图号 first; SQE/EQ = front, SQA/AQ = rear."""
    meta = _meta_for_serial(serial)
    if meta:
        return meta["position"]
    text = str(serial or "").upper()
    if text.startswith(("SQE", "EQ")):
        return "front"
    if text.startswith(("SQA", "AQ")):
        return "rear"
    return None


def match_serial_prefixes(serial, prefixes=None):
    if not prefixes:
        return True
    if isinstance(prefixes, str):
        prefixes = (prefixes,)
    text = str(serial or "").upper()
    return any(text.startswith(str(prefix).upper()) for prefix in prefixes)


def serial_side(serial):
    """Classify 左/右 from the explicit 图号 map. Unmapped serials stay unknown."""
    meta = _meta_for_serial(serial)
    if meta:
        return meta["side"]
    text = str(serial or "").upper()
    if not text:
        return "unknown"
    hits = []
    for side, prefixes in SIDE_PREFIXES.items():
        for prefix in prefixes:
            if text.startswith(prefix):
                hits.append((len(prefix), side))
    if not hits:
        return "unknown"
    hits.sort(reverse=True)
    return hits[0][1]


def parse_device_name(*parts):
    """Return 1号机/2号机/3号机 when that token appears in any path/name fragment."""
    text = " ".join(str(part or "") for part in parts)
    match = DEVICE_RE.search(text)
    if match:
        return f"{match.group(1)}号机"
    return None


def line_station_from_text(*parts):
    """Map a file/path fragment to 产线左/产线右. Left/right is the station, not the product side."""
    text = " ".join(str(part or "") for part in parts)
    if not text:
        return None
    if any(token in text for token in LINE_LEFT_TOKENS):
        return "产线左"
    if any(token in text for token in LINE_RIGHT_TOKENS):
        return "产线右"
    if "产线示工机" in text or ("产线" in text and "示工" in text) or "产线设备" in text:
        return "产线"
    return None


# Legacy full names and current short names for the same stations.
LINE_DEVICE_ALIASES = {
    "产线示工机左工位": "产线左",
    "产线示工机右工位": "产线右",
    "产线示工机": "产线",
    "产线左": "产线左",
    "产线右": "产线右",
    "产线": "产线",
}


def canonical_device_name(device):
    """Map legacy 产线示工机全称 to 产线左/产线右/产线; leave 思齐 names unchanged."""
    name = str(device or "").strip()
    if not name:
        return name
    if name in LINE_DEVICE_ALIASES:
        return LINE_DEVICE_ALIASES[name]
    if name.startswith("产线示工机") or name.startswith(("产线左", "产线右")):
        return line_station_from_text(name) or "产线"
    return name


def device_family(device):
    """'line' for 产线左/产线右/产线 and legacy 产线示工机* names; otherwise 'siqi'."""
    name = str(device or "").strip()
    if not name:
        return "siqi"
    if name in LINE_DEVICE_ALIASES or name.startswith("产线示工机") or name.startswith(("产线左", "产线右")):
        return "line"
    return "siqi"


def device_from_source(relative_path, filename):
    """Prefer 产线工位 or 1/2/3号机 parsed from the path or filename; never invent a machine number."""
    line = line_station_from_text(filename) or line_station_from_text(relative_path)
    if line:
        return line
    mapped = parse_device_name(relative_path, filename)
    if mapped:
        return mapped
    parts = [part for part in Path(relative_path or "").parts if part not in (".", "")]
    parents = parts[:-1]
    ignored = {"uploads", "source", "data", "原始数据", "阻尼力数据"}
    meaningful = [part for part in parents if part.lower() not in ignored]
    if meaningful:
        line = line_station_from_text(*meaningful)
        if line:
            return line
        mapped = parse_device_name(*meaningful)
        if mapped:
            return mapped
        # Do not keep a long folder like "1号机XM前减" as the device name.
        mapped = parse_device_name(meaningful[-1])
        if mapped:
            return mapped
        return meaningful[-1]
    stem = Path(filename or relative_path or "未分设备").stem
    mapped = parse_device_name(stem)
    if mapped:
        return mapped
    return stem


def format_pass_rate(value, digits=2):
    """Empty group (None) -> '-'; a real all-fail 0 stays '0.00%'."""
    if value is None:
        return "-"
    return f"{float(value):.{digits}f}%"


# Damper 图号 immediately before DZN, after half-width colons are removed (XXXX-5 level).
_DRAWING_BEFORE_DZN_RE = re.compile(r"((?:SQE|SQA|EQ|AQ)[A-Z0-9]+(?:-\d+)?)(?=DZN)", re.I)
_DRAWING_TOKEN_RE = re.compile(r"((?:SQE|SQA|EQ|AQ)[A-Z0-9]+(?:-\d+)?)", re.I)


def drawing_no_from_serial(serial):
    """Return the actual damper drawing number from a serial (XXXX-5 when present).

    Strip half-width colons, then take the EQ/AQ/SQE/SQA token immediately before
    DZN (for example EQ70269E-5 from EQ70269E-5DZN01... or EQ70269E-5:DZN01...).
    If the serial has no DZN, return the leading drawing token as written.
    Do not look up the product catalog or invent a suffix such as -5.
    """
    raw = str(serial or "").replace(":", "").upper()
    if not raw:
        return None
    match = _DRAWING_BEFORE_DZN_RE.search(raw)
    if match:
        return match.group(1).upper()
    match = _DRAWING_TOKEN_RE.match(raw)
    if match:
        return match.group(1).upper()
    return None
