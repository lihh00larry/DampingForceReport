"""Build the production damping module or a private, self-contained report."""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from openpyxl import load_workbook

from build_offline import ROOT, cell_value
from version import APP_VERSION


def read_files(paths):
    books = []
    for path in paths:
        path = Path(path)
        with_workbook = load_workbook(path, data_only=True, read_only=True)
        try:
            sheets = [{"name": sheet.title,
                       "rows": [[cell_value(v) for v in row] for row in sheet.iter_rows(values_only=True)]}
                      for sheet in with_workbook]
        finally:
            with_workbook.close()
        books.append({"name": path.name, "sheets": sheets})
    return books


def render_production(books, *, integrated=False, workspace=None):
    state = {"books": books, "edits": {}, "history": []}
    if workspace is not None:
        for field, expected in (("edits", dict), ("history", list), ("speedSettings", dict), ("speedHistory", list)):
            value = workspace.get(field, expected())
            if not isinstance(value, expected):
                raise ValueError(f"Invalid workspace {field}")
            state[field] = value
        for key, speed in state["speedSettings"].items():
            parts = json.loads(key)
            if (not isinstance(parts, list) or len(parts) != 3 or
                    not all(isinstance(part, str) for part in parts) or
                    not parts[0].strip() or re.search(r"[:：\r\n]", parts[0]) or
                    not re.fullmatch(r"Group[1-9]\d*", parts[1]) or
                    not re.fullmatch(r"[1-9]\d*", parts[2]) or
                    isinstance(speed, bool) or not isinstance(speed, (int, float)) or
                    not math.isfinite(speed) or speed < 0):
                raise ValueError(f"Invalid speed configuration: {key}")
        # A new fingerprint prevents older browser settings from masking embedded corrections.
        state["workspaceVersion"] = "embedded-speed-config-v1"
    data = json.dumps(state,
                      ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    fingerprint = hashlib.sha256(data.encode("utf-8")).hexdigest()[:20]
    payload = json.dumps({"scope": fingerprint, **json.loads(data)}, ensure_ascii=False, allow_nan=False)
    payload = payload.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    template = (ROOT / "production_viewer.html").read_text(encoding="utf-8")
    scripts = "\n".join((ROOT / name).read_text(encoding="utf-8")
                        for name in ("static/local-decrypt.js", "production_model.js",
                                     "offline_excel.js", "production_viewer.js"))
    html = template.replace("__APP_VERSION__", APP_VERSION)
    html = html.replace("/*__STYLE__*/", (ROOT / "static" / "styles.css").read_text(encoding="utf-8"))
    html = html.replace("/*__PLOTLY__*/", (ROOT / "static" / "plotly.js").read_text(encoding="utf-8").replace("</script", "<\\/script"))
    html = html.replace("/*__APP__*/", scripts.replace("</script", "<\\/script"))
    html = html.replace('{"__DATA__":true}', payload)
    if integrated:
        html = html.replace('id="mainProgramLink" hidden', 'id="mainProgramLink"')
    return html


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", nargs="*", type=Path, default=[])
    parser.add_argument("--workspace", type=Path, help="Embed a saved workspace including speed corrections and history")
    parser.add_argument("--output", type=Path, default=ROOT / "产线阻尼力分析.html")
    args = parser.parse_args()
    workspace = json.loads(args.workspace.read_text(encoding="utf-8")) if args.workspace else None
    if workspace is not None and args.files:
        parser.error("--workspace and --files cannot be combined")
    books = workspace["books"] if workspace is not None else read_files(args.files)
    args.output.write_text(render_production(books, workspace=workspace), encoding="utf-8")
    print(f"Created: {args.output} ({args.output.stat().st_size:,} bytes)")
