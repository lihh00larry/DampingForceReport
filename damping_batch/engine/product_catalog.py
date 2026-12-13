"""Product specification catalog: multiple products, each with drawing-number limits.

The factory Xiaomi limits stay in specs.json and are used to seed products.json
on first run. Analysis looks up limits by serial / 图号; left and right may differ.
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from io import BytesIO
from pathlib import Path

import openpyxl

import drawing_codes
from force_limits import algebraic_store, force_bounds, nominal

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS_PATH = ROOT / "products.json"
SPECS_PATH = ROOT / "specs.json"

CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
SLOTS = ("front-left", "front-right", "rear-left", "rear-right")
SLOT_META = {
    "front-left": {"position": "front", "side": "left", "label": "前左"},
    "front-right": {"position": "front", "side": "right", "label": "前右"},
    "rear-left": {"position": "rear", "side": "left", "label": "后左"},
    "rear-right": {"position": "rear", "side": "right", "label": "后右"},
}
SLOT_BY_LABEL = {meta["label"]: slot for slot, meta in SLOT_META.items()}
XIAOMI_DRAWINGS = {
    "front-left": ["SQE724962E", "SQE724962E-0", "EQ70212E-5"],
    "front-right": ["SQE724951E", "SQE724951E-0", "EQ70211E-5"],
    "rear-left": ["SQA700582E", "SQA700582E-0", "AQ70802E-5"],
    "rear-right": ["SQA700571E", "SQA700571E-0", "AQ70801E-5"],
}
XIAOMI_ID = "xiaomi"
DIR_ALIASES = {"R": "R", "C": "C", "复原": "R", "压缩": "C", "复": "R", "压": "C"}

_CATALOG: dict | None = None


def stem_from_code(code: str) -> str:
    text = str(code or "").strip().upper()
    text = re.sub(r"[\s:：]", "", text)
    text = re.sub(r"-\d+$", "", text)
    return text


def empty_limits() -> dict:
    return {
        current: [
            {"direction": direction, "speed": speed, "lsl": None, "usl": None}
            for direction in ("R", "C")
            for speed in SPEEDS
        ]
        for current in CURRENTS
    }


def _copy_limits(block: dict | None) -> dict:
    if not block:
        return empty_limits()
    out = empty_limits()
    for current in CURRENTS:
        src = {(item["direction"], float(item["speed"])): item for item in block.get(current, [])}
        for item in out[current]:
            hit = src.get((item["direction"], float(item["speed"])))
            if hit:
                item["lsl"], item["usl"] = algebraic_store(hit.get("lsl"), hit.get("usl"))
    return out


def _limit_pair_ok(item: dict | None) -> bool:
    if not item:
        return False
    return item.get("lsl") is not None and item.get("usl") is not None


def current_limits_complete(limits: dict, current: str) -> bool:
    """True only when this current has all 12 lsl/usl values."""
    try:
        items = ordered_limit_list(limits, current)
    except KeyError:
        return False
    return len(items) == 12 and all(_limit_pair_ok(item) for item in items)


def limits_complete(limits: dict) -> bool:
    return all(current_limits_complete(limits, current) for current in CURRENTS)


def empty_spec_list() -> list[dict]:
    return [
        {"direction": direction, "speed": speed, "lsl": None, "usl": None}
        for direction in ("R", "C")
        for speed in SPEEDS
    ]


def ordered_limit_list(limits: dict, current: str) -> list[dict]:
    lookup = {(item["direction"], float(item["speed"])): item for item in limits.get(current, [])}
    return [copy.deepcopy(lookup[(direction, speed)]) for direction in ("R", "C") for speed in SPEEDS]


def matched_drawing(serial: str):
    """Return (product, drawing) for the longest matching 图号, or None if unmatched."""
    return _longest_drawing(serial)


def _new_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    if slug in ("", "xiaomi", "default"):
        slug = "p-" + uuid.uuid4().hex[:8]
    return slug


def _drawing(slot: str, codes: list[str] | None = None, limits: dict | None = None) -> dict:
    meta = SLOT_META[slot]
    return {
        "slot": slot,
        "position": meta["position"],
        "side": meta["side"],
        "label": meta["label"],
        "codes": [str(code).strip() for code in (codes or []) if str(code).strip()],
        "limits": _copy_limits(limits),
    }


def factory_xiaomi_product() -> dict:
    raw = json.loads(SPECS_PATH.read_text(encoding="utf-8"))
    drawings = []
    for slot, codes in XIAOMI_DRAWINGS.items():
        position = SLOT_META[slot]["position"]
        drawings.append(_drawing(slot, codes, raw.get(position)))
    return {
        "id": XIAOMI_ID,
        "name": "小米",
        "builtin": True,
        "drawings": drawings,
    }


def _normalize_product(product: dict) -> dict:
    name = str(product.get("name") or "").strip() or "未命名产品"
    pid = str(product.get("id") or "").strip() or _new_id(name)
    project_name = str(product.get("projectName") or "").strip() or name
    by_slot = {item.get("slot"): item for item in product.get("drawings") or [] if item.get("slot") in SLOTS}
    drawings = []
    for slot in SLOTS:
        src = by_slot.get(slot) or {}
        drawings.append(_drawing(slot, src.get("codes"), src.get("limits")))
    return {
        "id": pid,
        "name": name,
        "projectName": project_name,
        "builtin": bool(product.get("builtin")) or pid == XIAOMI_ID,
        "drawings": drawings,
    }


def default_catalog() -> dict:
    return {
        "schemaVersion": 2,
        "activeProductId": XIAOMI_ID,
        "products": [factory_xiaomi_product()],
    }


def _validate_unique_codes(products: list[dict], ignore_id: str | None = None) -> None:
    # stem -> (product_id, product_name, slot). The same associated damper
    # stem may appear on more than one project when the slot is the same
    # (e.g. MX11-27B-2 / MX11-27B-0 both use EQ77136E-5 as 前左).
    seen: dict[str, tuple[str, str, str]] = {}
    for product in products:
        if ignore_id and product["id"] == ignore_id:
            continue
        for drawing in product["drawings"]:
            for code in drawing["codes"]:
                key = stem_from_code(code) or code.upper()
                if not key:
                    continue
                current = (product["id"], product["name"], drawing["slot"])
                owner = seen.get(key)
                if owner and owner[0] != product["id"] and owner[2] != drawing["slot"]:
                    raise ValueError(f"图号 {code} 已在产品「{owner[1]}」中使用，不能重复。")
                if key not in seen:
                    seen[key] = current


def save_catalog(catalog: dict, path: Path | None = None) -> dict:
    path = path or PRODUCTS_PATH
    products = [_normalize_product(item) for item in catalog.get("products") or []]
    if not products:
        raise ValueError("至少保留一个产品配置。")
    _validate_unique_codes(products)
    ids = [item["id"] for item in products]
    active = catalog.get("activeProductId") or products[0]["id"]
    if active not in ids:
        active = products[0]["id"]
    payload = {"schemaVersion": 2, "activeProductId": active, "products": products}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return load_catalog(path, force=True)


def load_catalog(path: Path | None = None, force: bool = False) -> dict:
    global _CATALOG
    if _CATALOG is not None and not force and path is None:
        return _CATALOG
    target = path or PRODUCTS_PATH
    if target.is_file():
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("products"):
            catalog = {
                "schemaVersion": 2,
                "activeProductId": data.get("activeProductId") or data["products"][0].get("id") or XIAOMI_ID,
                "products": [_normalize_product(item) for item in data["products"]],
            }
        elif isinstance(data, dict) and ("front" in data or "rear" in data):
            catalog = default_catalog()
        else:
            catalog = default_catalog()
    else:
        catalog = default_catalog()
        target.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _CATALOG = catalog
    apply_drawing_maps(catalog)
    return catalog


def apply_drawing_maps(catalog: dict | None = None) -> None:
    catalog = catalog or load_catalog()
    groups = {slot: [] for slot in SLOTS}
    meta = []
    for product in catalog["products"]:
        for drawing in product["drawings"]:
            stems = []
            for code in drawing["codes"]:
                stem = stem_from_code(code)
                if stem and stem not in stems:
                    stems.append(stem)
                if code and code.upper() not in stems:
                    stems.append(str(code).strip().upper())
            groups[drawing["slot"]].extend(stems)
            for stem in stems:
                meta.append((stem, drawing["position"], drawing["side"], product["id"]))
    # Always keep factory Xiaomi stems so historical data still classifies.
    for slot, codes in XIAOMI_DRAWINGS.items():
        for code in codes:
            stem = stem_from_code(code)
            if stem not in groups[slot]:
                groups[slot].append(stem)
    drawing_codes.refresh_drawing_maps(groups, meta)


def list_products() -> list[dict]:
    return load_catalog()["products"]


def get_product(product_id: str) -> dict | None:
    for product in load_catalog()["products"]:
        if product["id"] == product_id:
            return product
    return None


def active_product() -> dict:
    catalog = load_catalog()
    return get_product(catalog["activeProductId"]) or catalog["products"][0]


def set_active_product(product_id: str) -> dict:
    catalog = load_catalog()
    if not get_product(product_id):
        raise ValueError("找不到该产品配置。")
    catalog["activeProductId"] = product_id
    return save_catalog(catalog)


def upsert_product(product: dict) -> dict:
    catalog = load_catalog()
    incoming = _normalize_product(product)
    if not incoming.get("id") or incoming["id"] in ("", "new"):
        incoming["id"] = _new_id(incoming["name"])
        while get_product(incoming["id"]):
            incoming["id"] = _new_id(incoming["name"] + uuid.uuid4().hex[:4])
    others = [item for item in catalog["products"] if item["id"] != incoming["id"]]
    _validate_unique_codes(others + [incoming])
    replaced = False
    for index, item in enumerate(catalog["products"]):
        if item["id"] == incoming["id"]:
            if item.get("builtin"):
                incoming["builtin"] = True
                incoming["id"] = item["id"]
            catalog["products"][index] = incoming
            replaced = True
            break
    if not replaced:
        catalog["products"].append(incoming)
    save_catalog(catalog)
    return incoming


def delete_product(product_id: str) -> dict:
    catalog = load_catalog()
    target = get_product(product_id)
    if not target:
        raise ValueError("找不到该产品配置。")
    if len(catalog["products"]) <= 1:
        raise ValueError("至少保留一个产品配置。")
    catalog["products"] = [item for item in catalog["products"] if item["id"] != product_id]
    if catalog["activeProductId"] == product_id:
        catalog["activeProductId"] = catalog["products"][0]["id"]
    return save_catalog(catalog)


def reset_xiaomi() -> dict:
    catalog = load_catalog()
    factory = factory_xiaomi_product()
    found = False
    for index, item in enumerate(catalog["products"]):
        if item["id"] == XIAOMI_ID or item.get("builtin"):
            catalog["products"][index] = factory
            found = True
            break
    if not found:
        catalog["products"].insert(0, factory)
    return save_catalog(catalog)


def _longest_drawing(serial: str, products: list[dict] | None = None):
    text = str(serial or "").upper()
    if not text:
        return None
    hits = []
    for product in products or load_catalog()["products"]:
        for drawing in product["drawings"]:
            for code in drawing["codes"]:
                stem = stem_from_code(code)
                if stem and text.startswith(stem):
                    hits.append((len(stem), product, drawing))
    if not hits:
        return None
    hits.sort(key=lambda item: -item[0])
    return hits[0][1], hits[0][2]


def product_for_drawing(drawing: str) -> dict | None:
    """Return the catalog product that owns this 图号 stem, or None.

    Used by current-sheet headers so the title follows E12, not the currently
    selected product. Does not fall back to active_product().
    """
    text = str(drawing or "").strip().upper()
    if not text:
        return None
    stem = stem_from_code(text) or text
    exact = []
    prefix = []
    seen_exact = set()
    for product in load_catalog().get("products") or []:
        pid = id(product)
        for item in product.get("drawings") or []:
            for code in item.get("codes") or []:
                code_stem = stem_from_code(code)
                if not code_stem:
                    continue
                if code_stem == stem or code_stem == text:
                    if pid not in seen_exact:
                        exact.append(product)
                        seen_exact.add(pid)
                elif text.startswith(code_stem) or stem.startswith(code_stem):
                    prefix.append((len(code_stem), product))
    if exact:
        return exact[0]
    if prefix:
        prefix.sort(key=lambda item: -item[0])
        return prefix[0][1]
    return None


def drawing_has_any_complete_current(drawing: dict | None) -> bool:
    """True when this drawing has at least one current with all 12 lsl/usl values."""
    if not drawing:
        return False
    return any(current_limits_complete(drawing.get("limits") or {}, current) for current in CURRENTS)


def project_for_serial(serial: str) -> str | None:
    """Return the projectName (or name) of the longest matching 图号, if any."""
    hit = _longest_drawing(serial)
    if not hit:
        return None
    product, _drawing = hit
    return str(product.get("projectName") or product.get("name") or "").strip() or None


def limits_for_serial(serial: str, current: str, position: str | None = None) -> list[dict] | None:
    """Look up limits for one current on a matched drawing.

    If the serial matches a catalog 图号 that already has at least one complete
    current, only that drawing is used. A current with all 12 lsl/usl values is
    returned as-is; a current missing any limit returns empty specs (lsl/usl
    all None) and must not fall back to the active product or specs.json.

    If the serial matches a catalog 图号, only that drawing's limits are used:
    a complete current is returned as-is; a missing current, or a project with
    no force values at all, returns empty specs. Never borrow another product's
    limits for a matched 图号 (13-A, 37A, 13A, 13A(27C) included). Unmatched
    serials still fall back to a fully complete drawing on the active or
    another product.
    """
    hit = _longest_drawing(serial)
    if hit:
        _product, drawing = hit
        if current_limits_complete(drawing["limits"], current):
            return ordered_limit_list(drawing["limits"], current)
        # Matched 图号: do not borrow another product, even if this project
        # currently has no force values at all (e.g. 37A after 三.37).
        return empty_spec_list()
    product = active_product()
    pos = position or drawing_codes.serial_position(serial)
    if not pos:
        return None
    # Prefer a complete slot on this position; left first if both exist.
    candidates = [item for item in product["drawings"] if item["position"] == pos and limits_complete(item["limits"])]
    if not candidates:
        for other in load_catalog()["products"]:
            candidates = [item for item in other["drawings"] if item["position"] == pos and limits_complete(item["limits"])]
            if candidates:
                break
    if not candidates:
        return None
    side = drawing_codes.serial_side(serial)
    for item in candidates:
        if side in ("left", "right") and item["side"] == side:
            if current_limits_complete(item["limits"], current):
                return ordered_limit_list(item["limits"], current)
            return empty_spec_list()
    if current_limits_complete(candidates[0]["limits"], current):
        return ordered_limit_list(candidates[0]["limits"], current)
    return empty_spec_list()


def legacy_position_specs(product: dict | None = None) -> dict:
    """front/rear map used by older UI. Left and right are merged when identical."""
    product = product or active_product()
    out = {"front": {}, "rear": {}}
    for position in ("front", "rear"):
        slots = [item for item in product["drawings"] if item["position"] == position and limits_complete(item["limits"])]
        if not slots:
            continue
        out[position] = copy.deepcopy(slots[0]["limits"])
    return out


def public_catalog() -> dict:
    catalog = load_catalog()
    return {
        "schemaVersion": 2,
        "activeProductId": catalog["activeProductId"],
        "products": catalog["products"],
        "legacySpecs": legacy_position_specs(),
        "slots": [{"slot": slot, **meta} for slot, meta in SLOT_META.items()],
        "currents": list(CURRENTS),
        "speeds": list(SPEEDS),
    }


def build_spec_template_bytes(product: dict | None = None) -> bytes:
    product = _normalize_product(product or active_product())
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.title = "规格"
    headers = ["产品名称", "图号", "位置", "电流", "方向", "速度", "上限Upper", "下限Lower"]
    sheet.append(headers)
    for drawing in product["drawings"]:
        codes = ", ".join(drawing["codes"]) or ""
        for current in CURRENTS:
            lookup = {(item["direction"], float(item["speed"])): item for item in drawing["limits"].get(current, [])}
            for direction, dir_label in (("R", "复原"), ("C", "压缩")):
                for speed in SPEEDS:
                    item = lookup.get((direction, float(speed)), {})
                    upper, lower = force_bounds(item.get("lsl"), item.get("usl"))
                    sheet.append([
                        product["name"],
                        codes,
                        drawing["label"],
                        current,
                        dir_label,
                        speed,
                        upper,
                        lower,
                    ])
    guide = wb.create_sheet("说明")
    guide["A1"] = "导入说明"
    guide["A2"] = "请保持表头不变。位置填写：前左、前右、后左、后右。方向填写：复原 / 压缩，或 R / C。"
    guide["A3"] = "同一位置可填写多个图号，用逗号分隔。每个图号共用该位置的上下限。"
    guide["A4"] = "电流为 0.03A、1.1A、1.9A；速度为 0.052、0.131、0.262、0.393、0.524、1.048。"
    guide["A5"] = "上下限按绝对值：Upper 是绝对值更大的一侧（压缩更负），Lower 是更靠近 0 的一侧。仍按测量值符号填写（压缩一般为负数）。旧表头「下限LSL / 上限USL」也可导入。"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_specs_from_workbook(data: bytes, product_name: str | None = None) -> dict:
    wb = openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = wb["规格"] if "规格" in wb.sheetnames else wb[wb.sheetnames[0]]
        rows = list(sheet.iter_rows(values_only=True))
    finally:
        wb.close()
    if not rows:
        raise ValueError("Excel 里没有读到规格数据。")
    header = [str(item or "").strip() for item in rows[0]]

    def col(*names):
        for name in names:
            if name in header:
                return header.index(name)
        return None

    i_name = col("产品名称", "产品", "name")
    i_code = col("图号", "图号列表", "codes")
    i_slot = col("位置", "工位", "slot")
    i_cur = col("电流", "current")
    i_dir = col("方向", "direction")
    i_spd = col("速度", "speed")
    i_upper = col("上限Upper", "上限USL", "上限", "Upper", "USL", "usl")
    i_lower = col("下限Lower", "下限LSL", "下限", "Lower", "LSL", "lsl")
    if None in (i_slot, i_cur, i_dir, i_spd, i_upper, i_lower):
        raise ValueError("Excel 表头缺少必要列（位置、电流、方向、速度、上限、下限）。")

    name = product_name or ""
    by_slot: dict[str, dict] = {slot: _drawing(slot) for slot in SLOTS}
    for row in rows[1:]:
        if not row or all(item in (None, "") for item in row):
            continue
        if i_name is not None and row[i_name] and not name:
            name = str(row[i_name]).strip()
        label = str(row[i_slot] or "").strip()
        slot = SLOT_BY_LABEL.get(label) or (label if label in SLOTS else None)
        if not slot:
            continue
        current = str(row[i_cur] or "").strip().upper().replace("Ａ", "A")
        if not current.endswith("A") and re.fullmatch(r"[0-9.]+", current):
            current = current + "A"
        current_map = {"0.03A": "0.03A", "0.03": "0.03A", "1.1A": "1.1A", "1.1": "1.1A", "1.9A": "1.9A", "1.9": "1.9A"}
        current = current_map.get(current, current)
        if current not in CURRENTS:
            continue
        direction = DIR_ALIASES.get(str(row[i_dir] or "").strip())
        try:
            speed = float(row[i_spd])
        except (TypeError, ValueError):
            continue
        if direction is None or speed not in SPEEDS:
            continue
        try:
            raw_upper = float(row[i_upper]) if row[i_upper] not in (None, "") else None
            raw_lower = float(row[i_lower]) if row[i_lower] not in (None, "") else None
        except (TypeError, ValueError) as exc:
            raise ValueError(f"上下限不是数字：{row[i_upper]!r} / {row[i_lower]!r}") from exc
        lsl, usl = algebraic_store(raw_lower, raw_upper)
        if i_code is not None and row[i_code]:
            codes = [part.strip() for part in re.split(r"[,;，；、\s]+", str(row[i_code])) if part.strip()]
            for code in codes:
                if code not in by_slot[slot]["codes"]:
                    by_slot[slot]["codes"].append(code)
        for item in by_slot[slot]["limits"][current]:
            if item["direction"] == direction and abs(item["speed"] - speed) < 1e-9:
                if lsl is not None:
                    item["lsl"] = int(lsl) if float(lsl).is_integer() else lsl
                if usl is not None:
                    item["usl"] = int(usl) if float(usl).is_integer() else usl
    product = {
        "id": "",
        "name": name or "导入产品",
        "builtin": False,
        "drawings": [by_slot[slot] for slot in SLOTS],
    }
    return _normalize_product(product)


