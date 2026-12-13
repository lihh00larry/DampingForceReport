#!/usr/bin/env python3
"""Validate data conservation and locked-template fingerprints."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def require(ok: bool, message: str, errors: list[str]) -> None:
    if not ok:
        errors.append(message)


def validate_data(label: str, data: dict, errors: list[str]) -> dict:
    scope = data.get("scope", {})
    summary = data.get("summary", {})
    n = scope.get("productCount", 0)
    expected = scope.get("expectedDampingPoints", 0)
    measured = scope.get("measuredDampingPoints", 0)
    missing = scope.get("missingDampingPoints", 0)
    failed = summary.get("failedPointResults", 0)

    require(data.get("buildStatus") == "complete", f"{label}: buildStatus not complete", errors)
    require(n == len(data.get("products", [])), f"{label}: product count mismatch", errors)
    require(expected == n * 36, f"{label}: expected points must equal products x 36", errors)
    require(measured + missing == expected, f"{label}: measured + missing != expected", errors)
    require(len(data.get("points", [])) == 36, f"{label}: condition rows must equal 36", errors)
    require(sum(p.get("below", 0) + p.get("above", 0) for p in data.get("points", [])) == failed,
            f"{label}: failed point total mismatch", errors)

    for key in ("twoCurrentTwoSpeed", "twoCurrentFullSpeed", "fullCurrentFullSpeed"):
        result = summary.get(key, {})
        require(result.get("pass", 0) + result.get("fail", 0) == n,
                f"{label}: {key} pass/fail does not conserve product count", errors)
    groups = summary.get("groups", {})
    require(sum(groups.get(k, 0) for k in ("fullPass", "partial", "deliveryFail")) == n,
            f"{label}: result groups do not conserve product count", errors)
    require(summary.get("aboveUSLPoints", 0) + summary.get("belowLSLPoints", 0) == failed,
            f"{label}: above/below total mismatch", errors)

    return {
        "products": n,
        "expectedPoints": expected,
        "failedPoints": failed,
        "missingPoints": missing,
        "twoPass": summary.get("twoCurrentTwoSpeed", {}).get("pass"),
        "fullPass": summary.get("fullCurrentFullSpeed", {}).get("pass"),
    }


def validate_inner(label: str, text: str, errors: list[str]) -> None:
    required = [
        "renderCurveEnhanced", "point-heat", "failure-bars", "force-data-table",
        "产品编号（后5位）", "P50公差带位置", "P10–P90 带宽占比",
        "#4472c4','#ed7d31','#70ad47','#ffc000", "selected?2.2:.85",
        "selected?.95:.42", 'stroke="#fff" stroke-width="3.4"',
        'stroke="#e32626"', "kpi-primary", "failedPointPct",
        "两电全速", "twoCurrentFullSpeed", "two-full-kpi",
    ]
    for marker in required:
        require(marker in text, f"{label}: missing template fingerprint {marker}", errors)
    forbidden = (
        "判断口径", "带宽 +2%", "带宽 +20%", "单点超差≤50N",
        "data-tolerance-pct", "tolerance-toolbar", "原公差要求",
    )
    for marker in forbidden:
        require(marker not in text, f"{label}: regular report must not contain {marker}", errors)
    for marker in ("table-layout:fixed", "width:120px", "width:78px", "width:115px", "min-width:1369px"):
        require(marker in text, f"{label}: missing compact detail-table layout {marker}", errors)
    require("公差区间不填充底色" in text, f"{label}: tolerance fill rule missing", errors)
    require("class=\"switchbar\"" not in text, f"{label}: inner report contains duplicate front/rear switchbar", errors)
    require(not re.search(r'<(?:script|link)[^>]+(?:src|href)=["\']https?://', text, re.I),
            f"{label}: external dependency detected", errors)


def validate_combined(text: str, errors: list[str]) -> None:
    for marker in (
        "合格率与阻尼力分析", "设备与批次差异", "front-content", "rear-content",
        "ensureFrame(activeView)", "frame.srcdoc=source", "report2Rendered",
    ):
        require(marker in text, f"combined: missing {marker}", errors)
    require(text.count('class="switchbar"') == 1, "combined: expected exactly one switchbar", errors)
    require(not re.search(r'<(?:script|link)[^>]+(?:src|href)=["\']https?://', text, re.I),
            "combined: external dependency detected", errors)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--front-html", required=True, type=Path)
    parser.add_argument("--rear-html", required=True, type=Path)
    parser.add_argument("--front-data", required=True, type=Path)
    parser.add_argument("--rear-data", required=True, type=Path)
    parser.add_argument("--combined-html", required=True, type=Path)
    args = parser.parse_args()

    errors: list[str] = []
    front = load_json(args.front_data)
    rear = load_json(args.rear_data)
    summary = {
        "front": validate_data("front", front, errors),
        "rear": validate_data("rear", rear, errors),
    }
    validate_inner("front", args.front_html.read_text(encoding="utf-8"), errors)
    validate_inner("rear", args.rear_html.read_text(encoding="utf-8"), errors)
    validate_combined(args.combined_html.read_text(encoding="utf-8"), errors)
    summary["combinedProducts"] = summary["front"]["products"] + summary["rear"]["products"]
    summary["status"] = "passed" if not errors else "failed"
    summary["errors"] = errors
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
