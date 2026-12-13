from __future__ import annotations

import json
import csv
import base64
import io
import os
import socket
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime
from email.parser import BytesParser
from email.policy import default
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import openpyxl
import zipfile


ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
RUNS = ROOT / "生成结果"
LABELS = ROOT / "标签数据库"
ENGINE = ROOT / "engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
from drawing_codes import (  # noqa: E402
    FRONT_LEFT_PREFIXES,
    FRONT_RIGHT_PREFIXES,
    REAR_LEFT_PREFIXES,
    REAR_RIGHT_PREFIXES,
    canonical_device_name,
    device_family,
    device_from_source,
    extract_serial,
    match_serial_prefixes,
    drawing_no_from_serial,
    serial_position,
    serial_side,
)
from line_capture import (  # noqa: E402
    is_line_workbook,
    load_line_records,
    resolve_line_device,
)
from siqi_summary import (  # noqa: E402
    is_siqi_summary_workbook,
    load_siqi_summary_records,
    resolve_siqi_summary_device,
)
from build_download_workbook import build_download_workbook  # noqa: E402
from product_catalog import (  # noqa: E402
    build_spec_template_bytes,
    delete_product,
    get_product,
    import_specs_from_workbook,
    drawing_has_any_complete_current,
    empty_spec_list,
    legacy_position_specs,
    limits_for_serial,
    matched_drawing,
    list_products,
    load_catalog,
    public_catalog,
    reset_xiaomi,
    set_active_product,
    upsert_product,
)
from serial_lists import first_column_values, parse_serial_list  # noqa: E402
from session_files import (  # noqa: E402
    allowed_name,
    merge_file_entries,
    next_store_index,
    normalize_relpath,
    public_file,
    remove_file_entry,
)
from data_validity import build_validity_report  # noqa: E402
from sheet_visibility import detection_worksheet, iter_visible_worksheets, workbook_hidden_sheet_names  # noqa: E402
from force_anomalies import list_force_anomalies  # noqa: E402
from current_label_validity import build_current_label_findings  # noqa: E402
from eligibility import eight_point_gaps, criteria_completeness, numeric as finite_number, limit_ok, point_in_limits  # noqa: E402
from force_limits import bandwidth, excess, force_bounds, in_band, out_side  # noqa: E402
from point_contribution import build_unit_times  # noqa: E402
from workbook import write_workbook, write_current_workbook, pair_serial_key  # noqa: E402

load_catalog()
SPECS = legacy_position_specs()


def reload_specs() -> None:
    global SPECS
    load_catalog(force=True)
    SPECS = legacy_position_specs()
CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
SESSIONS: dict[str, dict] = {}
RUN_CONTEXTS: dict[str, dict] = {}
PNG_EXPORTS: dict[str, tuple[bytes, str]] = {}

PROTECTED_OUTPUT_NAMES = {
    "阻尼力标签数据库-20261113-1539.xlsx",
    "阻尼力标签数据库-20261113-1610-小样本.xlsx",
    "阻尼力标签数据库-20261113-1625-小样本.xlsx",
}


def default_desktop() -> Path:
    candidates = [
        Path("E:/用户文件夹/桌面"),
        Path.home() / "Desktop",
        Path.home() / "桌面",
        Path("C:/Users") / Path.home().name / "Desktop",
    ]
    for path in candidates:
        try:
            if path.is_dir():
                return path
        except Exception:
            continue
    return Path.home()


def default_label_dir() -> Path:
    LABELS.mkdir(parents=True, exist_ok=True)
    return LABELS


def default_organize_path(session: dict | None = None, rows=None) -> Path:
    source = rows
    if source is None and session:
        source = session.get("records") or []
    name = organize_filename(source)
    return unique_organize_path(default_label_dir() / name)


def organize_destination(output_path: str = "", rows=None) -> Path:
    raw = str(output_path or "").strip()
    if raw:
        dest = Path(raw)
        if dest.suffix.lower() != ".xlsx":
            dest = dest.with_suffix(".xlsx")
        if dest.name in PROTECTED_OUTPUT_NAMES:
            raise ValueError(f"请勿覆盖已有文件「{dest.name}」，请另选带新时间戳的文件名。")
        if is_auto_organize_name(dest.name):
            dest = dest.parent / organize_filename(rows)
    else:
        dest = default_organize_path(rows=rows)
        if dest.name in PROTECTED_OUTPUT_NAMES:
            raise ValueError(f"请勿覆盖已有文件「{dest.name}」，请另选带新时间戳的文件名。")
    return unique_organize_path(dest)


def ensure_force_validity_not_blocking(session: dict) -> None:
    validity = session.get("validity") or build_validity_report(
        session.get("paths") or [], session.get("records") or [], session.get("rejected") or []
    )
    session["validity"] = validity
    if validity.get("blocking"):
        sources = "、".join(item.get("sourceFile") or "未注明来源" for item in validity.get("suspiciousSources") or [])
        raise ValueError(f"整份源表可疑（{sources}），异常点呈整列或高密度分布，已停止出图。请先核对源表列位置。")


def organize_label_workbook(session: dict, output_path: str = "", reserve=False) -> dict:
    ensure_force_validity_not_blocking(session)
    records = [dict(item) for item in (session.get("records") or [])]
    if not records:
        raise ValueError("没有可整理的数据，请先读取并检查数据。")
    for index, item in enumerate(records, start=1):
        if not item.get("position"):
            item["position"] = serial_position(item.get("serial")) or "unknown"
        if item.get("sequence") is None:
            item["sequence"] = index
        device = str(item.get("sourceDevice") or "")
        if device_family(device) == "line" or device.startswith("产线"):
            item["sourceDevice"] = canonical_device_name(device) or device
    line_policy = summarize_line_first_policy(records)
    selected, _audit = select_family_records(records)
    final_rows = prefer_siqi_for_overall(selected)
    if not final_rows:
        raise ValueError("筛选后没有可写入数据库的测量行。")
    dest = organize_destination(output_path, rows=final_rows)
    dest.parent.mkdir(parents=True, exist_ok=True)
    sources = {"siqi": 0, "line": 0, "other": 0}
    serials = []
    seen = set()
    for item in final_rows:
        family = selection_family(item)
        sources[family if family in sources else "other"] += 1
        key = pair_serial_key(item.get("serial"))
        if key and key not in seen:
            seen.add(key)
            serials.append(item.get("serial"))
    summary = {
        "reserve": reserve,
        "filesRejectedRows": len(session.get("rejected") or []),
        "rawRows": len(records),
        "selectedRows": len(selected),
        "databaseRows": len(final_rows),
        "serials": len(serials),
        "serialList": serials,
        "lineDuplicateSerials": line_policy.get("serials") or 0,
        "lineDroppedRows": line_policy.get("droppedRows") or 0,
        "usedSiqiRows": sources.get("siqi") or 0,
        "usedLineRows": sources.get("line") or 0,
        "usedOtherRows": sources.get("other") or 0,
        "banner": line_policy.get("banner") or "",
        "rule": "有思齐数据的以思齐最好一次为准，只有产线数据的按产线会话择优结果写入数据库。打印时在「数据库」里筛选，把序列号填到「标签格式」B3（测量时间在 E3）。",
        "batch_label": organize_title_time(final_rows or records),
    }
    written = write_workbook(dest, final_rows, summary, header_info={"batch_label": summary["batch_label"]})
    downloads = [
        {
            "path": str(path),
            "name": Path(path).name,
            "url": "/batch_portable/api/organized-download?path=" + quote(str(path), safe=""),
        }
        for path in written["paths"]
    ]
    return {
        "ok": True,
        "path": written["path"],
        "databasePath": written["databasePath"],
        "paths": written["paths"],
        "name": Path(written["path"]).name,
        "databaseName": Path(written["databasePath"]).name,
        "serials": len(serials),
        "serialList": serials,
        "databaseRows": len(final_rows),
        "usedSiqiRows": sources.get("siqi") or 0,
        "usedLineRows": sources.get("line") or 0,
        "lineDuplicateSerials": line_policy.get("serials") or 0,
        "lineDroppedRows": line_policy.get("droppedRows") or 0,
        "rule": summary["rule"],
        "banner": summary.get("banner") or "",
        "downloads": downloads,
    }



_UNSAFE_WIN_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str) -> str:
    """Strip characters Windows does not allow in file names, such as colons in times."""
    name = _UNSAFE_WIN_NAME.sub("-", name)
    name = name.strip(" .")
    return name or "report"


def safe_print(*args, **kwargs) -> None:
    try:
        kwargs.setdefault("flush", True)
        print(*args, **kwargs)
    except Exception:
        pass


_FILE_READY_TIMEOUT = 10.0
_FILE_READY_INTERVAL = 0.12
_FILE_READY_STABLE_ROUNDS = 3


def windows_explorer_select_command(path) -> str:
    """Build `explorer /select,"full path"` so spaces and non-ASCII names stay one argument."""
    text = str(path).replace("/", "\\").replace('"', "")
    return f'explorer /select,"{text}"'


def wait_for_file_ready(
    path,
    timeout: float = _FILE_READY_TIMEOUT,
    interval: float = _FILE_READY_INTERVAL,
    stable_rounds: int = _FILE_READY_STABLE_ROUNDS,
) -> bool:
    """Return True when the file exists, has size, and the size has stayed unchanged."""
    target = Path(path)
    deadline = time.monotonic() + max(0.0, float(timeout))
    last_size = None
    same_count = 0
    while time.monotonic() < deadline:
        try:
            if not target.is_file():
                last_size = None
                same_count = 0
            else:
                size = target.stat().st_size
                if size > 0 and size == last_size:
                    same_count += 1
                    if same_count >= max(1, int(stable_rounds)):
                        try:
                            with open(target, "rb") as handle:
                                handle.read(1)
                            return True
                        except OSError:
                            same_count = 0
                else:
                    last_size = size
                    same_count = 1 if size > 0 else 0
        except OSError:
            last_size = None
            same_count = 0
        time.sleep(max(0.02, float(interval)))
    try:
        return target.is_file() and target.stat().st_size > 0
    except OSError:
        return False


def _win_sh_open_folder_and_select(resolved: str) -> bool:
    """Select the file in Explorer via PIDL, which is reliable for spaces and Chinese names."""
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return False
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)

        ILCreateFromPathW = shell32.ILCreateFromPathW
        ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
        ILCreateFromPathW.restype = ctypes.c_void_p

        SHOpenFolderAndSelectItems = shell32.SHOpenFolderAndSelectItems
        SHOpenFolderAndSelectItems.argtypes = [
            ctypes.c_void_p,
            wintypes.UINT,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        SHOpenFolderAndSelectItems.restype = ctypes.HRESULT

        ILFree = shell32.ILFree
        ILFree.argtypes = [ctypes.c_void_p]
        ILFree.restype = None

        CoInitialize = ole32.CoInitialize
        CoInitialize.argtypes = [ctypes.c_void_p]
        CoInitialize.restype = ctypes.HRESULT
        CoUninitialize = ole32.CoUninitialize

        hr_init = int(CoInitialize(None) or 0)
        pidl = ILCreateFromPathW(resolved)
        if not pidl:
            if hr_init == 0:
                CoUninitialize()
            return False
        try:
            hr = int(SHOpenFolderAndSelectItems(pidl, 0, None, 0) or 0)
            return hr >= 0
        finally:
            ILFree(pidl)
            if hr_init == 0:
                CoUninitialize()
    except Exception:
        return False


def _win_select_in_explorer(resolved: str) -> None:
    if _win_sh_open_folder_and_select(resolved):
        return
    try:
        import ctypes
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "open", "explorer.exe", f'/select,"{resolved}"', None, 1
        )
        if int(rc) > 32:
            return
    except Exception:
        pass
    subprocess.Popen(windows_explorer_select_command(resolved), shell=True)


def reveal_and_open_files(paths) -> None:
    """Wait for both split outputs, then reveal/open the current-sheet workbook only."""
    try:
        targets = [Path(item) for item in (paths or []) if item]
        if not targets:
            return
        for target in targets:
            if not wait_for_file_ready(target):
                safe_print(f"[本地应用] 打开整理结果失败：文件尚未写完或不存在：{target}")
                return
        target = targets[0]
        resolved = str(target.resolve())
        if sys.platform == "win32":
            _win_select_in_explorer(resolved)
            os.startfile(resolved)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", resolved])
            subprocess.Popen(["open", resolved])
        else:
            subprocess.Popen(["xdg-open", str(Path(resolved).parent)])
            subprocess.Popen(["xdg-open", resolved])
    except Exception as exc:
        safe_print(f"[本地应用] 打开整理结果失败：{exc}")


def reveal_and_open_file(path) -> None:
    """Backward-compatible single-file entry point."""
    reveal_and_open_files([path])


def app_version_label() -> str:
    try:
        lines = [line.strip() for line in (ROOT / "VERSION.txt").read_text(encoding="utf-8").splitlines() if line.strip()]
    except Exception:
        return ""
    if not lines:
        return ""
    version, stamp = lines[0], (lines[1] if len(lines) > 1 else "")
    return f"版本 {version} \u00b7 {stamp}" if stamp else f"版本 {version}"


def inject_home_version(page: str) -> str:
    label = app_version_label()
    if not label:
        return page
    safe = label.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    style = ".top .app-version{margin:8px 0 0;color:#b7c9d6;font-size:13px;letter-spacing:.02em}"
    if ".top .app-version{" not in page:
        page = page.replace("</style>", style + "</style>", 1)
    tag = f'<p class="app-version">{safe}</p>'
    if 'class="app-version"' in page:
        return re.sub(r'<p class="app-version">.*?</p>', tag, page, count=1)
    body = "读取原始 Excel 或 TXT 后，可做数据整理（标签数据库）或阻尼力分析。产品配置按前减 / 后减共用一套标准。"
    needle = "</h1><p>" + body + "</p></header>"
    if needle in page:
        page = page.replace(needle, "</h1><p>" + body + "</p>" + tag + "</header>", 1)
    return page


def configure_windows_console() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:
        pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


APP_TIME_UI = r'''<style>
.filter-panel{display:grid;gap:12px;margin:0 0 10px;padding:12px;border:1px solid #e2e9ee;border-radius:12px;background:#fbfcfe}
.filter-group{display:grid;gap:8px}
.filter-group h3{margin:0;font-size:15px;color:#174f77}
.filter-batch-list{display:flex;flex-wrap:wrap;gap:8px 14px}
.filter-batch-list label{display:inline-flex;align-items:center;gap:6px;background:#edf5f8;border-radius:999px;padding:6px 12px;font-size:13px;cursor:pointer}
.filter-time-row{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
.filter-time-row label{display:inline-flex;align-items:center;gap:6px}
.filter-counts{display:flex;gap:12px;flex-wrap:wrap;margin:0}
.filter-counts .stat strong{color:#174f77}
</style>
<script>(()=>{
const nativeFetch=window.fetch.bind(window);
let filterMeta=[];
let totalRows=0;

function selectedBatches(){
  return [...document.querySelectorAll('input[name="appBatch"]:checked')].map(x=>x.value);
}
function timeBounds(){
  return {
    start: document.querySelector('#appStartAt')?.value || '',
    end: document.querySelector('#appEndAt')?.value || ''
  };
}
function inTime(stamp, start, end){
  if(!stamp) return true;
  if(start){
    const s = start.length <= 16 ? start + ':00' : start;
    if(stamp < s) return false;
  }
  if(end){
    const e = end.length <= 16 ? end + ':59' : end;
    if(stamp > e) return false;
  }
  return true;
}
function filteredCount(){
  const batches = selectedBatches();
  const {start, end} = timeBounds();
  const useAll = batches.length === 0;
  let n = 0;
  for(const row of filterMeta){
    if((useAll || batches.includes(row.b)) && inTime(row.t || '', start, end)) n += 1;
  }
  return n;
}
function updateFilterCounts(){
  const totalEl = document.querySelector('#statTotalRows');
  const filteredEl = document.querySelector('#statFilteredRows');
  if(totalEl) totalEl.textContent = String(totalRows || filterMeta.length || 0);
  if(filteredEl) filteredEl.textContent = String(filterMeta.length ? filteredCount() : (totalRows || 0));
}
function ensureFilterPanel(){
  if(document.querySelector('#appFilterPanel')) return;
  const host = document.querySelector('#analyzePanel');
  if(!host) return;
  const panel = document.createElement('div');
  panel.id = 'appFilterPanel';
  panel.className = 'filter-panel';
  panel.innerHTML = `
    <div class="filter-group" id="filterBatchGroup">
      <h3>按批次</h3>
      <div class="filter-batch-list" id="appBatchList"><span class="hint">读取数据后显示可选批次</span></div>
      <p class="hint">勾选要纳入的批次（序列号 DZN01 日期）。不勾选表示全部批次。</p>
    </div>
    <div class="filter-group" id="filterTimeGroup">
      <h3>按测量时间</h3>
      <div class="filter-time-row">
        <label>起始时间 <input id="appStartAt" type="datetime-local"></label>
        <label>结束时间 <input id="appEndAt" type="datetime-local"></label>
      </div>
      <p class="hint">按记录测量时间（Date）筛选；无测量时间的记录在时间条件中始终纳入。</p>
    </div>
    <div class="filter-counts stats" id="filterCounts">
      <span class="stat">总数据 <strong id="statTotalRows">0</strong> 条</span>
      <span class="stat">筛选后 <strong id="statFilteredRows">0</strong> 条</span>
    </div>`;
  const heading = host.querySelector('h3');
  if(heading && heading.nextSibling) host.insertBefore(panel, heading.nextSibling);
  else host.insertBefore(panel, host.firstChild);
  panel.addEventListener('change', updateFilterCounts);
  panel.addEventListener('input', updateFilterCounts);
}
function renderBatches(batches){
  ensureFilterPanel();
  const list = document.querySelector('#appBatchList');
  if(!list) return;
  if(!batches || !batches.length){
    list.innerHTML = '<span class="hint">未识别到批次（DZN01 日期）</span>';
    updateFilterCounts();
    return;
  }
  list.innerHTML = batches.map(b => {
    const id = String(b.id);
    const label = b.label || id;
    const count = b.count != null ? `（${b.count}）` : '';
    return `<label><input type="checkbox" name="appBatch" value="${id}" checked> ${label}${count}</label>`;
  }).join('');
  updateFilterCounts();
}
function applyPreviewPayload(d){
  filterMeta = Array.isArray(d.filterMeta) ? d.filterMeta : [];
  totalRows = d.rows || filterMeta.length || 0;
  renderBatches(d.batches || []);
  updateFilterCounts();
}
window.fetch = async (input, init = {}) => {
  const url = String(input);
  if(url.includes('/api/generate') && init && init.body){
    try{
      const payload = JSON.parse(init.body);
      const {start, end} = timeBounds();
      init = {...init, body: JSON.stringify({...payload, startAt: start, endAt: end, batches: selectedBatches()})};
    }catch(e){}
  }
  const response = await nativeFetch(input, init);
  if(url.includes('/api/preview') || url.includes('/api/session/remove')){
    try{
      const d = await response.clone().json();
      if(response.ok) applyPreviewPayload(d);
    }catch(e){}
  }
  return response;
};
ensureFilterPanel();
})()</script>'''


def json_response(handler, payload, status=200):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(data)
    try:
        handler.wfile.flush()
    except Exception:
        pass



APP_NAME = "阻尼力数据分析"


def display_source_name(name: str) -> str:
    raw = Path(name or "").name
    if len(raw) > 4 and raw[0:3].isdigit() and raw[3] == "_":
        return raw[4:]
    return raw or (name or "未命名文件")


def xlsx_invalid_message(source_name: str, exc=None) -> str:
    shown = display_source_name(source_name)
    err = str(exc or "")
    if exc is None or "zip" in err.lower() or "BadZip" in type(exc).__name__:
        return f"「{shown}」不是有效的 Excel 工作簿（xlsx）。文件可能已损坏，或添加时未能正确读取。请重新添加该文件后再试。"
    return f"读取「{shown}」失败：{err}"


def is_valid_xlsx(path) -> bool:
    try:
        return zipfile.is_zipfile(path)
    except Exception:
        return False


def humanize_exception(exc: BaseException) -> str:
    err = str(exc) or type(exc).__name__
    if isinstance(exc, ValueError) and err:
        return err
    if "zip" in err.lower() or "BadZip" in type(exc).__name__:
        return "读取 Excel 失败：有文件不是有效的 xlsx 工作簿（文件可能已损坏或添加时未能正确读取）。请重新添加后重试。"
    return err


class DesktopApi:
    """Native file picker so Python reads files from disk (avoids WebView2/NTFS upload issues)."""

    def pick_data_files(self):
        try:
            import webview
        except Exception:
            return []
        if not webview.windows:
            return []
        result = webview.windows[0].create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=True,
            file_types=("Excel 或 TXT (*.xlsx;*.xlsm;*.txt)",),
        )
        out = []
        for raw in result or []:
            path = Path(raw)
            if path.suffix.lower() not in {".xlsx", ".xlsm", ".txt"} or not path.is_file():
                continue
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            out.append({"path": str(path), "name": path.name, "size": size, "relativePath": path.name})
        return out

    def default_output(self, session_id=""):
        session = SESSIONS.get(str(session_id or "").strip())
        return str(default_organize_path(session=session))

    def pick_output_path(self, current=""):
        try:
            import webview
        except Exception:
            return current or str(default_organize_path())
        if not webview.windows:
            return current or str(default_organize_path())
        suggested = Path(current) if current else default_organize_path()
        directory = str(suggested.parent) if suggested.parent.exists() else str(default_label_dir())
        result = webview.windows[0].create_file_dialog(
            webview.SAVE_DIALOG,
            directory=directory,
            save_filename=suggested.name,
            file_types=("Excel 工作簿 (*.xlsx)",),
        )
        if not result:
            return current or str(default_organize_path())
        raw = result if isinstance(result, str) else result[0]
        path = Path(raw)
        if path.suffix.lower() != ".xlsx":
            path = path.with_suffix(".xlsx")
        return str(path)


def parse_multipart(handler):
    """Parse multipart/form-data without the email package, which can mangle binary xlsx."""
    content_type = handler.headers.get("Content-Type", "")
    length = int(handler.headers.get("Content-Length", "0"))
    raw = handler.rfile.read(length)
    match = re.search(r"boundary=([^;]+)", content_type, flags=re.I)
    if not match:
        return {}, []
    boundary = match.group(1).strip().strip('"').encode("ascii", "ignore")
    if not boundary:
        return {}, []
    delim = b"--" + boundary
    fields, files = {}, []
    parts = raw.split(delim)
    for part in parts:
        if not part or part in (b"\r\n", b"\n"):
            continue
        if part.startswith(b"--"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        elif part.startswith(b"\n"):
            part = part[1:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        elif part.endswith(b"\n"):
            part = part[:-1]
        header, sep, body = part.partition(b"\r\n\r\n")
        if not sep:
            header, sep, body = part.partition(b"\n\n")
        if not sep:
            continue
        headers = header.decode("utf-8", "replace")
        name_m = re.search(r'name="([^"]+)"', headers)
        file_m = re.search(r'filename="([^"]*)"', headers)
        if file_m and file_m.group(1):
            files.append((Path(file_m.group(1)).name, body))
        elif name_m:
            fields[name_m.group(1)] = body.decode("utf-8")
    return fields, files


def normalize_current(text):
    match = re.search(r"(?<![\d.])(0\.03|1\.10?|1\.90?)(?:A)?(?=[_\-\s]|$)", str(text), re.I)
    if not match:
        return None
    value = float(match.group(1))
    return min(CURRENTS, key=lambda item: abs(float(item[:-1]) - value))


def parse_time(value):
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    return datetime.min


def parse_number(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return None


def normalize_speed_header(cell):
    """Parse a SettingNo speed-header cell into a signed float, or None."""
    if cell in (None, ""):
        return None
    if isinstance(cell, (int, float)) and not isinstance(cell, bool):
        return float(cell)
    text = str(cell).strip()
    text = re.sub(r"(?i)\s*(m/s|mps|rebound|compression|复原|压缩)\s*", " ", text).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def force_column_map(header_row):
    """Map 12 force columns from SettingNo headers: R speeds then C speeds.

    Contiguous example: indices 7..18 (H–S, no empty col).
    Gapped example: 7..12 + 14..19 (skip empty N between rebound and compression).
    Prefer exact signed match (+speed → R, -speed → C). Empty cells between
    blocks are tolerated. If only unsigned speeds appear twice, the first
    SPEEDS block maps to R and the second to C.
    """
    if not header_row:
        return None
    signed_hits = []
    for idx, cell in enumerate(header_row):
        speed = normalize_speed_header(cell)
        if speed is None:
            continue
        mag = abs(speed)
        exact = min(SPEEDS, key=lambda item: abs(item - mag))
        if abs(exact - mag) > 1e-6:
            continue
        signed_hits.append((idx, exact if speed >= 0 else -exact))
    if not signed_hits:
        return None

    r_map, c_map = {}, {}
    for idx, value in signed_hits:
        if value > 0:
            r_map.setdefault(value, idx)
        else:
            c_map.setdefault(-value, idx)
    if all(speed in r_map for speed in SPEEDS) and all(speed in c_map for speed in SPEEDS):
        return [r_map[speed] for speed in SPEEDS] + [c_map[speed] for speed in SPEEDS]

    # Unsigned / duplicate-magnitude fallback: first SPEEDS sequence → R, next → C.
    used = set()
    r_idxs, c_idxs = [], []
    for target in SPEEDS:
        found = next((idx for idx, value in signed_hits if idx not in used and abs(abs(value) - target) < 1e-6), None)
        if found is None:
            break
        used.add(found)
        r_idxs.append(found)
    if len(r_idxs) == 6:
        for target in SPEEDS:
            found = next((idx for idx, value in signed_hits if idx not in used and abs(abs(value) - target) < 1e-6), None)
            if found is None:
                break
            used.add(found)
            c_idxs.append(found)
    if len(r_idxs) == 6 and len(c_idxs) == 6:
        return r_idxs + c_idxs
    return None


def resolve_force_column_map(header_row, sample_rows=()):
    """Build force col_map from headers; fallback only when headers cannot be parsed.

    Fallback tries contiguous range(7, 19) and gapped 7..12+14..19, scoring how
    many non-None numeric force cells appear on the first data rows. Prefer
    rejecting the sheet/file (return None) over a silent wrong map.
    """
    mapped = force_column_map(header_row)
    if mapped is not None:
        return mapped

    contiguous = list(range(7, 19))
    gapped = list(range(7, 13)) + list(range(14, 20))

    def score(col_map):
        total = 0
        for row in sample_rows:
            if not row:
                continue
            for index in col_map:
                if parse_number(row[index] if index < len(row) else None) is not None:
                    total += 1
        return total

    samples = [row for row in sample_rows if row and any(value not in (None, "") for value in row)][:5]
    if not samples:
        return None
    score_contiguous = score(contiguous)
    score_gapped = score(gapped)
    min_needed = max(6 * len(samples), 1)
    if score_contiguous >= score_gapped and score_contiguous >= min_needed:
        return contiguous
    if score_gapped > score_contiguous and score_gapped >= min_needed:
        return gapped
    return None


def template_current(sheet_name):
    return normalize_current(sheet_name)


def _template_sheet_header(rows, sheet_title, current):
    """Read 图号 / 电流 / 前后 from the current-sheet header (E column)."""
    drawing = header_current = axle = None
    for row in rows[:40]:
        label = str(row[2] if len(row) > 2 else "")
        value = row[4] if len(row) > 4 else None
        if "图号" in label and value not in (None, ""):
            drawing = value
        elif "电流" in label and value not in (None, ""):
            header_current = value
        elif ("前后" in label or "Axle" in label) and value not in (None, ""):
            axle = value
    title = str(sheet_title or "")
    header_current = header_current or current or normalize_current(title)
    axle = axle or title
    return drawing, header_current, axle


def parse_template_sheet(sheet, current, source_name, source_device, sequence_start):
    """Read the supported template layout: D=serial, F:K rebound, M:R compression.

    The source workbook remains read-only.  Upper/Lower rows are retained with
    each record so report calculations use the batch-provided specification.
    If data_only Upper/Lower are empty (formulas with no Excel cache), fall back
    to numeric Upper/Lower on the visible「标准」sheet.
    """
    rows = list(sheet.iter_rows(values_only=True))
    upper = lower = None
    for row in rows:
        label = str(row[4] if len(row) > 4 else "").strip().lower()
        values = [parse_number(row[i] if i < len(row) else None) for i in (*range(5, 11), *range(12, 18))]
        if label == "upper" and any(value is not None for value in values):
            upper = values
        elif label == "lower" and any(value is not None for value in values):
            lower = values
    if upper is None or lower is None:
        drawing, header_current, axle = _template_sheet_header(rows, sheet.title, current)
        try:
            from template_sheet import limits_from_standard_sheet
            fallback_upper, fallback_lower = limits_from_standard_sheet(
                getattr(sheet, "parent", None), drawing, header_current, axle,
            )
        except Exception:
            fallback_upper, fallback_lower = None, None
        if upper is None:
            upper = fallback_upper
        if lower is None:
            lower = fallback_lower
    if upper is None or lower is None:
        return [], [{"file": source_name, "sheet": sheet.title, "row": 0, "setting": "未识别到 Upper / Lower 规格行", "sourceDevice": source_device}], sequence_start
    records, rejected, sequence = [], [], sequence_start
    for index, row in enumerate(rows, 1):
        serial = extract_serial(row[3] if len(row) > 3 else "")
        if not serial:
            continue
        values = [parse_number(row[i] if i < len(row) else None) for i in (*range(5, 11), *range(12, 18))]
        if all(value is None for value in values):
            rejected.append({"file": source_name, "sheet": sheet.title, "row": index, "setting": serial, "serial": serial, "current": current, "reason": "missing_measurements", "missingIndices": [i for i,v in enumerate(values) if v is None], "sourceDevice": source_device})
            continue
        sequence += 1
        position = serial_position(serial) or "unknown"
        specs = [{"direction": direction, "speed": speed, "lsl": lo, "usl": hi}
                 for direction, values_l, values_u in (("R", lower[:6], upper[:6]), ("C", lower[6:], upper[6:]))
                 for speed, lo, hi in zip(SPEEDS, values_l, values_u)]
        records.append({"key": f"{sequence}", "serial": serial, "position": position,
                        "side": serial_side(serial), "current": current, "values": values,
                        "specs": specs, "measured": "", "measuredSort": datetime.min.isoformat(),
                        "sourceFile": source_name, "sourceSheet": sheet.title, "sourceRow": index,
                        "sourceDevice": source_device, "retestIndex": 0, "sequence": sequence})
    return records, rejected, sequence


def read_inputs(paths):
    records = []
    rejected = []
    sequence = 0
    for entry in paths:
        if isinstance(entry, tuple):
            path, device, *display = entry
            source_name = display[0] if display else path.name
        else:
            path, device, source_name = entry, "未分设备", entry.name
        source_device = canonical_device_name(device) if device else device
        if path.suffix.lower() in (".xlsx", ".xlsm") and not is_valid_xlsx(path):
            raise ValueError(xlsx_invalid_message(source_name))

        def add_rows(rows, sheet_name, col_map):
            nonlocal sequence
            for row_no, row in rows:
                if not any(value not in (None, "") for value in row):
                    continue
                setting = str(row[0] or "")
                current = normalize_current(setting)
                serial = extract_serial(setting)
                if not current or not serial:
                    rejected.append({"file": source_name, "sheet": sheet_name, "row": row_no, "setting": setting, "sourceDevice": source_device})
                    continue
                values = [parse_number(row[index] if index < len(row) else None) for index in col_map]
                suffix = re.search(re.escape(serial) + r"-(\d+)(?:\D|$)", setting, re.I)
                retest_index = int(suffix.group(1)) if suffix else 0
                sequence += 1
                records.append({
                    "key": f"{sequence}", "serial": serial, "position": serial_position(serial) or "unknown",
                    "side": serial_side(serial), "current": current, "values": values,
                    "measured": str(row[1] or "").strip(), "measuredSort": parse_time(row[1]).isoformat(),
                    "sourceFile": source_name, "sourceSheet": sheet_name, "sourceRow": row_no,
                    "sourceDevice": source_device, "retestIndex": retest_index, "sequence": sequence,
                })

        if path.suffix.lower() in (".xlsx", ".xlsm") and is_line_workbook(path):
            line_device = source_device if device_family(source_device) == "line" else resolve_line_device(source_name)
            line_device = canonical_device_name(line_device) or line_device
            line_records, line_rejected, sequence = load_line_records(path, source_name, line_device, sequence)
            records.extend(line_records)
            rejected.extend(line_rejected)
            continue

        if path.suffix.lower() in (".xlsx", ".xlsm") and is_siqi_summary_workbook(path):
            # Detect Sample SN. summaries before current-named template sheets.
            # Do not treat this layout as a 产线 table, and do not invent 4号机.
            siqi_device = resolve_siqi_summary_device(source_device, source_name)
            summary_records, summary_rejected, sequence = load_siqi_summary_records(
                path, source_name, siqi_device, sequence
            )
            records.extend(summary_records)
            rejected.extend(summary_rejected)
            continue

        if path.suffix.lower() == ".txt":
            raw = path.read_bytes()
            text = None
            for encoding in ("utf-8-sig", "gb18030"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    pass
            if text is None:
                text = raw.decode("gb18030", errors="replace")
            reader = csv.reader(io.StringIO(text), delimiter="\t")
            header = next(reader, [])
            if not header or str(header[0]).strip() != "SettingNo":
                rejected.append({"file": source_name, "sheet": "TXT", "row": 1, "setting": "未识别到SettingNo表头", "sourceDevice": source_device})
                continue
            data_rows = list(reader)
            col_map = resolve_force_column_map(header, data_rows[:5])
            if col_map is None:
                rejected.append({"file": source_name, "sheet": "TXT", "row": 1, "setting": "未识别到力值速度列表头", "sourceDevice": source_device})
                continue
            add_rows(enumerate(data_rows, 2), "TXT", col_map)
        else:
            try:
                workbook = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
            except Exception as exc:
                raise ValueError(xlsx_invalid_message(source_name, exc)) from exc
            try:
                _hidden_names = workbook_hidden_sheet_names(path)
                database_sheet = workbook["数据库"] if "数据库" in workbook.sheetnames and "数据库" not in _hidden_names else None
                if database_sheet is not None:
                    db_header = [database_sheet.cell(2, col).value for col in range(1, 33)]
                    if db_header[:5] == ["序号", "序列码", "电流", "电流@序号", "产品图号"]:
                        for row_no, row in enumerate(database_sheet.iter_rows(min_row=3, values_only=True), 3):
                            serial = extract_serial(row[1] if len(row) > 1 else None)
                            current = normalize_current(row[2] if len(row) > 2 else None)
                            if not serial or not current:
                                if any(value not in (None, "") for value in row):
                                    rejected.append({"file": source_name, "sheet": "数据库", "row": row_no, "setting": str(row[1] or ""), "sourceDevice": source_device})
                                continue
                            values = [parse_number(row[index] if index < len(row) else None) for index in range(5, 17)]
                            measured = str(row[30] or "").strip() if len(row) > 30 else ""
                            original_source = str(row[31] or source_name).strip() if len(row) > 31 else source_name
                            stored_family = str(row[29] or source_device or "未分设备").strip() if len(row) > 29 else source_device
                            sequence += 1
                            records.append({
                                "key": f"{sequence}", "serial": serial,
                                "position": serial_position(serial) or "unknown", "side": serial_side(serial),
                                "current": current, "values": values,
                                "specs": ordered_specs(serial_position(serial) or "unknown", current, serial=serial),
                                "measured": measured, "measuredSort": parse_time(measured).isoformat(),
                                "sourceFile": original_source, "sourceSheet": "数据库", "sourceRow": row_no,
                                "sourceDevice": stored_family, "retestIndex": 0, "sequence": sequence,
                            })
                        continue
                hidden_names = workbook_hidden_sheet_names(path)
                template_sheets = [sheet for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names) if template_current(sheet.title)]
                if template_sheets:
                    for sheet in template_sheets:
                        template_records, template_rejected, sequence = parse_template_sheet(
                            sheet, template_current(sheet.title), source_name, source_device, sequence
                        )
                        records.extend(template_records)
                        rejected.extend(template_rejected)
                    continue
                for sheet in iter_visible_worksheets(workbook, hidden_names=hidden_names):
                    first = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
                    if not first or str(first[0] or "").strip() != "SettingNo":
                        continue
                    data_rows = list(sheet.iter_rows(min_row=2, values_only=True))
                    col_map = resolve_force_column_map(first, data_rows[:5])
                    if col_map is None:
                        rejected.append({"file": source_name, "sheet": sheet.title, "row": 1, "setting": "未识别到力值速度列表头", "sourceDevice": source_device})
                        continue
                    add_rows(enumerate(data_rows, 2), sheet.title, col_map)
            finally:
                workbook.close()
    return records, rejected


def ordered_specs(position, current, supplied=None, serial=None):
    if supplied:
        lookup = {(item["direction"], float(item["speed"])): item for item in supplied}
        try:
            return [lookup[(direction, speed)] for direction in ("R", "C") for speed in SPEEDS]
        except KeyError:
            pass
    found = limits_for_serial(serial, current, position=position) if serial or position else None
    if found:
        return found
    # A matched 图号 that already has some complete currents must not fall
    # back to the factory Xiaomi SPECS / active product seed for a missing
    # current. A no-force project is identity-only and may still fall back.
    if serial:
        hit = matched_drawing(serial)
        if hit and drawing_has_any_complete_current(hit[1]):
            return empty_spec_list()
    try:
        lookup = {(item["direction"], float(item["speed"])): item for item in SPECS[position][current]}
        return [lookup[(direction, speed)] for direction in ("R", "C") for speed in SPEEDS]
    except (KeyError, TypeError):
        return empty_spec_list()


def candidate_score(record):
    specs = ordered_specs(record["position"], record["current"], record.get("specs"), serial=record.get("serial"))
    failures, normalized, center_distance = 0, 0.0, 0.0
    for value, spec in zip(record["values"], specs):
        if value is None:
            failures += 1
            normalized += 1_000_000
            continue
        if not limit_ok(spec):
            # No standard on this point: do not score against another product.
            continue
        width = max(bandwidth(spec["lsl"], spec["usl"]) or 0.0, 1e-9)
        over = excess(value, spec["lsl"], spec["usl"])
        failures += int(over > 0)
        normalized += (over / width) ** 2
        center_distance += abs(value - (spec["lsl"] + spec["usl"]) / 2) / width
    return failures, normalized, center_distance, record["sequence"]


def record_criteria(record):
    specs = ordered_specs(record["position"], record["current"], record.get("specs"), serial=record.get("serial"))
    values = list(record.get("values") or [])
    point_pass = []
    point_complete = []
    for index in range(12):
        value = values[index] if index < len(values) else None
        spec = specs[index] if index < len(specs) else {}
        complete = finite_number(value) and limit_ok(spec)
        point_complete.append(complete)
        if complete:
            point_pass.append(point_in_limits(value, spec))
        else:
            point_pass.append(False)
    return {
        "two": all(point_pass[index] for index in (1, 4, 7, 10)),
        "full": all(point_complete) and all(point_pass),
        "fullComplete": all(point_complete),
        "twoComplete": all(point_complete[index] for index in (1, 4, 7, 10)),
    }


def product_criteria(records):
    if eight_point_gaps(records, ordered_specs):
        return None
    by_current = {item["current"]: item for item in records}
    current_flags = {current: record_criteria(item) for current, item in by_current.items()}
    complete = criteria_completeness(records, ordered_specs)
    two = current_flags["0.03A"]["two"] and current_flags["1.9A"]["two"]
    two_full = (current_flags["0.03A"]["full"] and current_flags["1.9A"]["full"]) if complete["twoFullComplete"] else None
    full = all(current_flags.get(current, {}).get("full") for current in CURRENTS) if complete["fullComplete"] else None
    return {
        "two": two,
        "twoFull": two_full,
        "full": full,
        "twoFullComplete": complete["twoFullComplete"],
        "fullComplete": complete["fullComplete"],
        "twoSpecComplete": complete["twoSpecComplete"],
        "fullSpecComplete": complete["fullSpecComplete"],
    }


def device_comparison(selected):
    result = {"front": [], "rear": []}
    for position in result:
        buckets = {}
        for item in selected:
            if item["position"] != position:
                continue
            device = canonical_device_name(item["sourceDevice"]) or item["sourceDevice"]
            buckets.setdefault(device, []).append(item)
        for device in sorted(buckets):
            rows = buckets[device]
            products = sorted({item["serial"] for item in rows})
            by_serial = defaultdict(list)
            for item in rows:
                by_serial[item["serial"]].append(item)
            pairs = [(serial, product_criteria(by_serial[serial])) for serial in products]
            pairs = [(serial, flag) for serial, flag in pairs if flag]
            flags = [flag for _, flag in pairs]
            n = len(flags)
            if not n:
                continue
            def _agg(key):
                subset = flags
                if key == "full":
                    subset = [item for item in flags if item.get("fullSpecComplete")]
                    if not subset:
                        return {"pass": 0, "incomplete": 0, "judged": 0, "rate": None, "noStandard": True}
                n_key = len(subset)
                judged = [item[key] for item in subset if item.get(key) is not None]
                incomplete = n_key - len(judged)
                passed = sum(bool(v) for v in judged)
                payload = {"pass": passed, "incomplete": incomplete, "judged": len(judged)}
                payload["rate"] = (100 * passed / n_key) if n_key else None
                return payload
            result[position].append({"device": device, "count": n, **{key: _agg(key) for key in ("two", "twoFull", "full")}, "sides": device_breakdown(pairs, device_side_label), "batches": device_breakdown(pairs, batch_key_from_serial)})
    return result


def device_side_label(serial):
    for label, prefixes in (("前左", FRONT_LEFT_PREFIXES), ("前右", FRONT_RIGHT_PREFIXES),
                            ("后左", REAR_LEFT_PREFIXES), ("后右", REAR_RIGHT_PREFIXES)):
        if match_serial_prefixes(serial, prefixes):
            return label
    return None


def device_breakdown(pairs, key_fn):
    """Aggregate per-device pass counts by side or batch label (no invented groups)."""
    groups = {}
    for serial, flag in pairs:
        label = key_fn(serial)
        if not label or label == "未知":
            continue
        g = groups.setdefault(label, {"count": 0, "two": 0, "full": 0})
        g["count"] += 1
        g["two"] += int(bool(flag["two"]))
        if flag.get("full") is not None:
            g["full"] += int(bool(flag["full"]))
            g["fullJudged"] = g.get("fullJudged", 0) + 1
        else:
            g["fullIncomplete"] = g.get("fullIncomplete", 0) + 1
    return groups


def retest_comparison(records):
    """Compare first measurement with the latest changed measurement by main serial.

    A same-serial row is merely a duplicate when all 12 damping values match.
    Retest data may cover only some currents: unchanged / un-retested currents
    deliberately retain their first-measurement row in the "after" product.
    """
    def order_key(item):
        return item["measuredSort"], item["sequence"]

    def same_values(left, right):
        return left["values"] == right["values"]

    result = {"front": [], "rear": []}
    for position in result:
        products = sorted({item["serial"] for item in records if item["position"] == position})
        comparisons = []
        for serial in products:
            # Keep line vs 思齐 pairs out of this “same-machine retest” view;
            # those go to the 产线示工机与思齐示工机 section.
            for family in ("line", "siqi"):
                rows = [item for item in records if item["position"] == position and item["serial"] == serial and selection_family(item) == family]
                first_rows, after_rows, changed = [], [], False
                for current in CURRENTS:
                    current_rows = [item for item in rows if item["current"] == current]
                    if not current_rows:
                        continue
                    initial = min(current_rows, key=order_key)
                    # The latest distinct row is the effective retest for this current.
                    # Rows with exactly the same 12 values remain duplicate candidates.
                    changed_rows = [item for item in current_rows if not same_values(item, initial)]
                    latest = max(changed_rows, key=order_key) if changed_rows else initial
                    changed = changed or bool(changed_rows)
                    first_rows.append(initial)
                    after_rows.append(latest)
                if not changed:
                    continue
                before, after = product_criteria(first_rows), product_criteria(after_rows)
                if before and after:
                    comparisons.append({"serial": serial, "before": before, "after": after})
        for key, label in (("two", "两电两速"), ("twoFull", "两电全速"), ("full", "全电全速")):
            judged = [item for item in comparisons if item["before"].get(key) is not None and item["after"].get(key) is not None]
            n = len(judged)
            if not n:
                continue
            before = sum(item["before"][key] for item in judged)
            after = sum(item["after"][key] for item in judged)
            changed_good = [item["serial"] for item in judged if not item["before"][key] and item["after"][key]]
            changed_bad = [item["serial"] for item in judged if item["before"][key] and not item["after"][key]]
            result[position].append({"criterion": label, "count": n, "beforePass": before, "afterPass": after,
                                     "beforeRate": 100 * before / n, "afterRate": 100 * after / n,
                                     "improved": changed_good, "regressed": changed_bad})
    return result



def _record_order_key(item):
    measured = item.get("measuredSort") or datetime.min.isoformat()
    return (measured, item.get("sequence") or 0, str(item.get("sourceFile") or ""), item.get("sourceRow") or 0)


def _line_occasion_key(item):
    return (item.get("sourceDevice"), item.get("sourceFile"), item.get("sourceRow"))


def occasion_rank(rows):
    verdict = product_criteria(rows)
    failures = 36
    squared = 0.0
    for row in rows:
        specs = ordered_specs(row["position"], row["current"], row.get("specs"), serial=row["serial"])
        for value, spec in zip(row.get("values", ()), specs):
            if not finite_number(value) or not limit_ok(spec):
                continue
            low, high = spec["lsl"], spec["usl"]
            if in_band(value, low, high):
                failures -= 1
            else:
                width = bandwidth(low, high)
                squared += (excess(value, low, high) / width) ** 2 if width else float("inf")
    return (verdict is None, not (verdict and verdict["two"]), failures, squared,
            min(map(_record_order_key, rows)))


def line_axis(item):
    device = re.sub(r"(?:左|右)(?:工位)?", "", str(item.get("sourceDevice") or ""))
    return (item.get("position"), device)


def record_drawing(row):
    return row.get("drawing") or row.get("drawingNo") or drawing_no_from_serial(row.get("serial") or "") or ""


def line_sessions(records):
    """按各示工机时间轴划分会话，左右工位合并；每会话只保留最早一次（各电流取首次出现）。"""
    by_axis = defaultdict(list)
    for row in records or []:
        if selection_family(row) == "line":
            by_axis[line_axis(row)].append(row)
    sessions = defaultdict(list)
    for _axis, rows in by_axis.items():
        rows = sorted(rows, key=_record_order_key)
        current_key = None
        first = {}

        def close():
            if current_key and first:
                sessions[current_key].append(sorted(first.values(), key=_record_order_key))

        for row in rows:
            key = (row["position"], row["serial"])
            if key != current_key:
                close()
                current_key = key
                first = {row["current"]: row}
            elif row["current"] in first:
                continue
            else:
                first[row["current"]] = row
        close()
    return sessions


def best_siqi(rows):
    return min((item["rows"] for item in _siqi_occasions(rows)), key=occasion_rank)


def summarize_line_first_policy(records):
    """Count 产线 serials whose later measurements will be dropped."""
    by_serial = defaultdict(list)
    for item in records or []:
        if selection_family(item) != "line":
            continue
        by_serial[(item.get("position"), item.get("serial"))].append(item)
    sessions = line_sessions(records)
    serials = dropped_rows = kept_rows = total_rows = 0
    details = []
    for (position, serial), rows in sorted(by_serial.items()):
        total_rows += len(rows)
        kept = min(sessions[position, serial], key=occasion_rank)
        dropped = len(rows) - len(kept)
        kept_rows += len(kept)
        if dropped > 0:
            serials += 1
            dropped_rows += dropped
            details.append({
                "position": position, "serial": serial,
                "sessions": len(sessions[position, serial]), "times": [g[0].get("measured") for g in sessions[position, serial]],
                "selectedTime": kept[0].get("measured"), "occurrences": len({_line_occasion_key(r) for r in rows}), "kept": len(kept), "dropped": dropped, "total": len(rows),
            })
    return {
        "serials": serials,
        "droppedRows": dropped_rows,
        "keptRows": kept_rows,
        "totalLineRows": total_rows,
        "details": details,
        "banner": (
            f"注意：产线示工机产品序列号与托盘 RFID 绑定存在问题，同一序列号的重复测量值不可信，"
            f"产线数据按会话首测择优判定（本批涉及 {serials} 只，舍弃重复记录 {dropped_rows} 条）。"
        ),
        "overallRule": "总体合格率：有思齐数据的以思齐最好一次为准，仅有产线数据的按产线会话择优结果判定。",
        "validityAction": (
            f"产线数据按会话首测择优判定（本批涉及 {serials} 只，舍弃重复记录 {dropped_rows} 条）。"
            "思齐侧同一序列号取最好一次。"
            "总体合格率：有思齐数据的以思齐最好一次为准，仅有产线数据的按产线会话择优结果判定。"
        ),
    }


def attach_line_policy_note(validity, records):
    validity = dict(validity or {})
    policy = summarize_line_first_policy(records)
    identities = defaultdict(set)
    for row in records:
        drawing = record_drawing(row)
        if drawing:
            identities[row.get("serial")].add(str(drawing))
    conflicts = [{"kind": "drawing_conflict", "serials": [sn], "file": "产线重复测量", "sheet": "",
                  "problem": f"{sn} 对应多个图号：" + "、".join(sorted(drawings)),
                  "action": "请核对图号归属后再判定。"}
                 for sn, drawings in identities.items() if len(drawings) > 1]
    validity["issues"] = [i for i in validity.get("issues", []) if i.get("kind") != "drawing_conflict"] + conflicts
    if conflicts:
        validity.update(status="issues", verdict="发现图号冲突")

    note = {
        "file": "产线重复测量选用",
        "sheet": "",
        "problem": "产线示工机产品序列号与托盘 RFID 绑定存在问题，同一序列号的重复测量值不可信。",
        "action": policy["validityAction"] + " ".join(
            f"{d['serial']} 测量 {d['occurrences']} 次，{d['sessions']} 个会话，"
            f"会话首测 {', '.join(str(t or '-') for t in d['times'])}，选用 {d['selectedTime']}。"
            for d in policy["details"]),

        "kind": "line_first_policy",
        "level": "note",
    }
    notes = [item for item in (validity.get("notes") or []) if item.get("kind") != "line_first_policy"]
    notes.insert(0, note)
    validity["notes"] = notes
    validity["lineFirstPolicy"] = policy
    return validity


def select_family_records(records, rule="closest", manual=None):
    """Select within each family: 产线 always first occasion, 思齐 always best.

    The UI rule and manual picks do not apply to 产线 duplicates (RFID issue)
    and do not override the 思齐 best-pick used for pairing and overall rates.
    """
    drawings = defaultdict(set)
    for row in records:
        drawing = record_drawing(row)
        if drawing:
            drawings[row.get("serial")].add(drawing)
    conflicts = {sn for sn, codes in drawings.items() if len(codes) > 1}
    sessions = line_sessions(records)
    line_by_serial = defaultdict(list)
    siqi_groups = defaultdict(list)
    for item in records:
        if item.get("serial") in conflicts:
            continue
        family = selection_family(item)
        if family == "line":
            line_by_serial[(item["position"], item["serial"])].append(item)
        else:
            siqi_groups[(item["position"], item["serial"], family)].append(item)

    selected = []
    audit = []
    for (position, serial), rows in line_by_serial.items():
        kept = min(sessions[position, serial], key=occasion_rank)
        selected.extend(kept)
        by_current = defaultdict(list)
        for item in rows:
            by_current[item["current"]].append(item)
        for current, candidates in by_current.items():
            if len(candidates) < 2:
                continue
            chosen = next((item for item in kept if item["current"] == current), None)
            if chosen is None:
                continue
            audit.append({
                "group": f"{position}|{serial}|{current}|line",
                "rule": "first",
                "reason": "产线各会话首测中按合格、未过点数、归一化超差平方和、时间择优",
                "selected": chosen,
                "candidates": candidates,
            })

    for (position, serial, family), rows in siqi_groups.items():
        for chosen in best_siqi(rows):
            selected.append(chosen)
            current = chosen["current"]
            candidates = [item for item in rows if item["current"] == current]
            if len(candidates) > 1:
                audit.append({"group": f"{position}|{serial}|{current}|{family}", "rule": "closest",
                              "reason": "思齐最好一次", "selected": chosen, "candidates": candidates})
    selected.sort(key=lambda item: item.get("sequence") or 0)
    return selected, audit


def prefer_siqi_for_overall(selected):
    """Overall 合格率: 思齐 best if present, otherwise 产线 first. No cross-family closest pick."""
    siqi = {(item["position"], pair_serial_key(item["serial"])) for item in selected if selection_family(item) == "siqi"}
    result = [item for item in selected if selection_family(item) == "siqi"
              or (item["position"], pair_serial_key(item["serial"])) not in siqi]
    result.sort(key=lambda item: item.get("sequence") or 0)
    return result


def _transition_block(line_flags, siqi_flags, keys, field):
    if not keys:
        return {"paired": 0, "bothPass": None, "bothFail": None, "lineFailSiqiPass": None, "linePassSiqiFail": None}
    both_pass = both_fail = line_fail_siqi_pass = line_pass_siqi_fail = 0
    for key in keys:
        line_ok = bool(line_flags[key][field])
        siqi_ok = bool(siqi_flags[key][field])
        if line_ok and siqi_ok:
            both_pass += 1
        elif (not line_ok) and (not siqi_ok):
            both_fail += 1
        elif (not line_ok) and siqi_ok:
            line_fail_siqi_pass += 1
        else:
            line_pass_siqi_fail += 1
    return {
        "paired": len(keys),
        "bothPass": both_pass,
        "bothFail": both_fail,
        "lineFailSiqiPass": line_fail_siqi_pass,
        "linePassSiqiFail": line_pass_siqi_fail,
    }


def build_line_siqi_retest(selected):
    """产线第一次 vs 思齐最好一次，作为复测对照。"""
    line_rows = [item for item in selected if selection_family(item) == "line"]
    siqi_rows = [item for item in selected if selection_family(item) == "siqi"]

    def products_of(rows, position=None):
        by = defaultdict(list)
        for item in rows:
            if position and item.get("position") != position:
                continue
            by[pair_serial_key(item.get("serial"))].append(item)
        found = {}
        for key, items in by.items():
            flag = product_criteria(items)
            if flag:
                found[key] = flag
        return found

    positions = []
    for position, label in (("front", "前减"), ("rear", "后减")):
        line_p = products_of(line_rows, position)
        siqi_p = products_of(siqi_rows, position)
        keys = sorted(set(line_p) & set(siqi_p))
        positions.append({
            "position": label,
            "paired": len(keys),
            "full": _transition_block(line_p, siqi_p, keys, "full"),
            "two": _transition_block(line_p, siqi_p, keys, "two"),
        })

    bits = []
    for row in positions:
        if not row["paired"]:
            bits.append(f"{row['position']}本批无配对样本")
            continue
        full = row["full"]
        bits.append(
            f"{row['position']} {row['paired']} 对中，全电全速两边都合格 {full['bothPass']} 只，"
            f"两边都不合格 {full['bothFail']} 只，"
            f"产线不合格、思齐合格 {full['lineFailSiqiPass']} 只，"
            f"产线合格、思齐不合格 {full['linePassSiqiFail']} 只"
        )
    conclusion = "；".join(bits) + "。"
    note = (
        "复测按产线会话择优结果与思齐最接近合格区间的一次配对。"
        "仅统计两边都具备两电两速8点齐全、从而能判定两电两速的共同产品。24/36点不完整时标明数据不完整，不改配对口径。"
        "没有样本时写「-」，不写 0%。"
    )
    return {"mode": "lineVsSiqi", "note": note, "conclusion": conclusion, "positions": positions}



def _siqi_occasion_key(item):
    """Group one 思齐 measurement occasion by device and measurement time."""
    return (item.get("sourceDevice") or "", item.get("measuredSort") or item.get("sourceFile") or "")


def _flags_by_serial(rows, picker):
    """picker(rows_for_serial) -> records used for product_criteria."""
    by = {}
    for item in rows:
        by.setdefault((item.get("position"), pair_serial_key(item.get("serial"))), []).append(item)
    found = {}
    for (position, key), items in by.items():
        picked = picker(items)
        flag = product_criteria(picked) if picked else None
        if flag:
            found[(position, key)] = flag
    return found


def build_product_retest_display(records):
    """Display-only 产品复测 pairing. Does not change official 判定 or 配对."""
    records = list(records or [])
    line_rows = [item for item in records if selection_family(item) == "line"]
    siqi_rows = [item for item in records if selection_family(item) == "siqi"]

    sessions = line_sessions(line_rows)
    def line_first_picker(items):
        return min(sessions[items[0]["position"], items[0]["serial"]], key=occasion_rank)

    siqi_best_picker = best_siqi

    def siqi_first_picker(items):
        occasions = {}
        for item in items:
            occasions.setdefault(_siqi_occasion_key(item), []).append(item)
        if not occasions:
            return []
        def occasion_order(group):
            return min(_record_order_key(item) for item in group)
        earliest = min(occasions.values(), key=occasion_order)
        return list(earliest)

    def siqi_later_best_picker(items):
        occasions = {}
        for item in items:
            occasions.setdefault(_siqi_occasion_key(item), []).append(item)
        if len(occasions) < 2:
            return []
        def occasion_order(group):
            return min(_record_order_key(item) for item in group)
        ordered = sorted(occasions.values(), key=occasion_order)
        later = [item for group in ordered[1:] for item in group]
        return siqi_best_picker(later)

    line_flags = _flags_by_serial(line_rows, line_first_picker)
    siqi_flags = _flags_by_serial(siqi_rows, siqi_best_picker)
    siqi_first_flags = _flags_by_serial(siqi_rows, siqi_first_picker)
    siqi_later_flags = _flags_by_serial(siqi_rows, siqi_later_best_picker)

    positions = []
    for position, label in (("front", "前减"), ("rear", "后减")):
        views = []
        line_keys = {key for (pos, key) in line_flags if pos == position}
        siqi_keys = {key for (pos, key) in siqi_flags if pos == position}
        type1 = sorted(line_keys & siqi_keys)
        if type1:
            line_map = {key: line_flags[(position, key)] for key in type1}
            siqi_map = {key: siqi_flags[(position, key)] for key in type1}
            views.append({
                "kind": "line_vs_siqi",
                "title": f"{label} · 产线最好一次 vs 思齐最好一次",
                "leftLabel": "产线",
                "leftSub": "会话首测择优",
                "rightLabel": "思齐",
                "rightSub": "最好一次",
                "failPassLabel": "产线不合格、思齐合格",
                "passFailLabel": "产线合格、思齐不合格",
                "paired": len(type1),
                "full": _transition_block(line_map, siqi_map, type1, "full"),
                "two": _transition_block(line_map, siqi_map, type1, "two"),
            })
        if type1:
            best_line = {(pair_serial_key(sn)): min(groups, key=occasion_rank)
                         for (side, sn), groups in sessions.items() if side == position}
            by_serial = defaultdict(list)
            for item in siqi_rows:
                if item["position"] == position:
                    by_serial[pair_serial_key(item["serial"])].append(item)
            pairs = []
            for key in type1:
                sides = [best_line[key], best_siqi(by_serial[key])]
                pairs.append({"serial": sides[0][0]["serial"], "batch": batch_key_from_serial(key),
                              "flags": [line_map[key], siqi_map[key]],
                              "sides": [{r["current"]: {"values": r["values"], "specs": ordered_specs(
                                  position, r["current"], r.get("specs"), serial=r["serial"])} for r in side}
                                        for side in sides]})
            views[0]["pairs"] = pairs
        type2 = sorted(
            (key for (pos, key) in siqi_first_flags if pos == position
             and (position, key) in siqi_later_flags
             and key not in set(type1))
        )
        if type2:
            first_map = {key: siqi_first_flags[(position, key)] for key in type2}
            later_map = {key: siqi_later_flags[(position, key)] for key in type2}
            views.append({
                "kind": "siqi_retest",
                "title": f"{label} · 思齐第一次 vs 后续最好一次",
                "leftLabel": "思齐",
                "leftSub": "第一次",
                "rightLabel": "思齐",
                "rightSub": "后续最好一次",
                "failPassLabel": "第一次不合格、后续最好一次合格",
                "passFailLabel": "第一次合格、后续最好一次不合格",
                "paired": len(type2),
                "full": _transition_block(first_map, later_map, type2, "full"),
                "two": _transition_block(first_map, later_map, type2, "two"),
            })
        positions.append({"composition": [len(line_keys-siqi_keys),len(type1),len(siqi_keys-line_keys)], "position": label, "views": views, "paired": sum(v["paired"] for v in views)})

    bits = []
    for row in positions:
        if not row["views"]:
            bits.append(f"{row['position']}无复测数据")
            continue
        for view in row["views"]:
            two = view["two"]
            bits.append(
                f"{view['title']} {view['paired']} 对中，两电两速两边都合格 {two['bothPass']} 只，"
                f"两边都不合格 {two['bothFail']} 只，"
                f"{view['failPassLabel']} {two['lineFailSiqiPass']} 只，"
                f"{view['passFailLabel']} {two['linePassSiqiFail']} 只"
            )
    conclusion = "；".join(bits) + "。" if bits else "无复测数据……"
    # 规则说明只放说明页 [4] 和短链「产品复测展示 [4]」，不把内部说明写到本页。
    return {"mode": "productRetest", "note": "", "conclusion": conclusion, "positions": positions}


def choose_record(candidates, rule, manual_key=None):
    if rule == "manual" and manual_key:
        selected = next((item for item in candidates if item["key"] == manual_key), None)
        if selected:
            return selected
    if rule == "first":
        return min(candidates, key=lambda item: (item["measuredSort"], item["sequence"]))
    if rule == "latest":
        return max(candidates, key=lambda item: (item["measuredSort"], item["sequence"]))
    return min(candidates, key=candidate_score)


def selection_family(record):
    return device_family(record.get("sourceDevice"))


def pair_serial_key(serial):
    return str(serial or "").replace(":", "").upper()


def _paired_rate(pass_count, total):
    if not total:
        return {"pass": 0, "total": 0, "rate": None, "text": "-"}
    rate = 100.0 * pass_count / total
    return {"pass": int(pass_count), "total": int(total), "rate": rate, "text": f"{rate:.2f}%（{pass_count}/{total}）"}


def line_siqi_comparison(selected):
    """Pair 产线示工机 and 思齐示工机 products by colon-stripped serial.

    Intersection = both sides pass; union = at least one side passes.
    Only products that can be judged on both sides (two-current two-speed 8 points complete)
    enter the paired set. No sample -> "-", never 0%.
    """
    line_rows = [item for item in selected if selection_family(item) == "line"]
    siqi_rows = [item for item in selected if selection_family(item) == "siqi"]
    if not line_rows or not siqi_rows:
        return None

    def products_of(rows, position=None):
        by = defaultdict(list)
        for item in rows:
            if position and item.get("position") != position:
                continue
            by[pair_serial_key(item.get("serial"))].append(item)
        found = {}
        for key, items in by.items():
            flag = product_criteria(items)
            if flag:
                found[key] = flag
        return found

    def block(line_flags, siqi_flags, keys, field):
        n = len(keys)
        line_pass = sum(int(bool(line_flags[k][field])) for k in keys)
        siqi_pass = sum(int(bool(siqi_flags[k][field])) for k in keys)
        both = sum(int(bool(line_flags[k][field]) and bool(siqi_flags[k][field])) for k in keys)
        either = sum(int(bool(line_flags[k][field]) or bool(siqi_flags[k][field])) for k in keys)
        return {
            "line": _paired_rate(line_pass, n),
            "siqi": _paired_rate(siqi_pass, n),
            "intersection": _paired_rate(both, n),
            "union": _paired_rate(either, n),
        }

    note = (
        "配对按去掉冒号后的序列号进行。产线各会话取首测后择优，思齐取最接近合格区间的一次；"
        "仅统计两边都具备两电两速8点齐全、从而能判定两电两速的共同产品。24/36点不完整时标明数据不完整，不改配对口径。"
        "交集是两边都合格的只数占配对数的比例，并集是至少一边合格的只数占配对数的比例（即该对的最佳结果）。"
        "没有样本时写「-」，不写 0%。"
    )
    positions = []
    for position, label in (("front", "前减"), ("rear", "后减"), (None, "合计")):
        line_p = products_of(line_rows, position)
        siqi_p = products_of(siqi_rows, position)
        keys = sorted(set(line_p) & set(siqi_p))
        positions.append({
            "position": label,
            "paired": len(keys),
            "advicePairs": {k: siqi_p[k]["full"] for k in keys
                            if position and line_p[k]["full"] is False and siqi_p[k]["full"] is not None},
            "two": block(line_p, siqi_p, keys, "two"),
            "full": block(line_p, siqi_p, keys, "full"),
        })
    return {"note": note, "positions": positions}


def duplicate_preview(records):
    groups = defaultdict(list)
    for item in records:
        groups[(item["position"], item["serial"], item["current"], selection_family(item))].append(item)
    result = []
    for (position, serial, current, family), candidates in sorted(groups.items()):
        if len(candidates) < 2:
            continue
        default_rule = "first" if family == "line" else "closest"
        default_choice = choose_record(candidates, default_rule)["key"]
        result.append({
            "group": f"{position}|{serial}|{current}|{family}", "position": "前减" if position == "front" else "后减",
            "serial": serial, "current": current, "defaultChoice": default_choice,
            "candidates": [{
                "key": item["key"], "time": item["measured"] or "时间未记录", "file": item["sourceFile"],
                "sheet": item["sourceSheet"], "row": item["sourceRow"], "outOfSpec": candidate_score(item)[0],
                "normalizedExcess": round(candidate_score(item)[1], 5),
            } for item in candidates],
        })
    return result


def display_device_name(device):
    """Show 思齐 1/2/3 号机 and 产线左/产线右 in summary text."""
    name = str(device or "").strip() or "未分设备"
    match = re.fullmatch(r"(?:思齐\s*)?([123])\s*号机", name)
    if match:
        return f"思齐 {match.group(1)}号机"
    return canonical_device_name(name) or name


def _yn_flag(flag):
    if flag is None or flag == "":
        return "-"
    if flag == "冲突":
        return "冲突"
    return "合格" if flag else "不合格"


def _source_total_pass(value):
    if value in (None, ""):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip().upper()
    if text in {"1", "OK", "合格", "PASS", "TRUE"}:
        return True
    if text in {"2", "NG", "不合格", "FAIL", "FALSE"}:
        return False
    try:
        number = float(text)
    except ValueError:
        return None
    if number == 1:
        return True
    if number == 2:
        return False
    return None


def _format_source_total(value):
    flag = _source_total_pass(value)
    if flag is True:
        return "合格"
    if flag is False:
        return "不合格"
    if value in (None, ""):
        return "-"
    return str(value).strip()


def _conclusion_tuple(flag, total_values):
    totals = {_source_total_pass(value) for value in total_values if _source_total_pass(value) is not None}
    total_flag = next(iter(totals)) if len(totals) == 1 else ("冲突" if len(totals) > 1 else None)
    if flag is None:
        return (None, None, None, total_flag)

    def _keep(value):
        if value is None:
            return None
        return bool(value)

    return (_keep(flag.get("two")), _keep(flag.get("twoFull")), _keep(flag.get("full")), total_flag)


def _flags_for_rows(rows):
    by_current = defaultdict(list)
    for item in rows:
        by_current[item["current"]].append(item)
    missing = [current for current in CURRENTS if current not in by_current]
    picked = []
    for current in CURRENTS:
        candidates = by_current.get(current) or []
        if not candidates:
            continue
        picked.append(candidates[0] if len(candidates) == 1 else choose_record(candidates, "closest"))
    flag = product_criteria(picked)
    totals = []
    seen = set()
    for item in rows:
        marker = (item.get("sourceFile"), item.get("sourceRow"), repr(item.get("sourceTotal")))
        if marker in seen:
            continue
        seen.add(marker)
        totals.append(item.get("sourceTotal"))
    return flag, missing, _conclusion_tuple(flag, totals)


def _diff_reasons(left_name, left, right_name, right, include_total=True):
    labels = ("两电两速", "两电全速", "全电全速", "源表总结果")
    diffs = []
    for index, label in enumerate(labels):
        left_val, right_val = left[index], right[index]
        if label == "源表总结果" and not include_total:
            continue
        if left_val is None or right_val is None:
            continue
        if left_val == "冲突" or right_val == "冲突" or left_val != right_val:
            diffs.append(f"{label}：{left_name}为{_yn_flag(left_val)}，{right_name}为{_yn_flag(right_val)}")
    return diffs


def _line_occasions(rows):
    buckets = defaultdict(list)
    for item in rows:
        buckets[(item.get("sourceDevice"), item.get("sourceFile"), item.get("sourceRow"))].append(item)
    occasions = []
    for (device, file_name, row), group in buckets.items():
        times = sorted({item.get("measured") or "时间未记录" for item in group})
        occasions.append({
            "device": device,
            "file": file_name,
            "row": row,
            "time": times[0] if times else "时间未记录",
            "label": f"{display_device_name(device)}·第{row}行·{times[0] if times else '时间未记录'}",
            "rows": group,
        })
    occasions.sort(key=lambda item: (item["time"], item["label"]))
    return occasions


def _siqi_occasions(rows):
    buckets = defaultdict(list)
    for item in rows:
        buckets[(item.get("sourceDevice"), item.get("sourceFile"))].append(item)
    occasions = []
    for (device, file_name), group in buckets.items():
        by_current = defaultdict(list)
        for item in group:
            by_current[item["current"]].append(item)
        for current in by_current:
            by_current[current].sort(key=lambda item: (item.get("measuredSort") or "", item.get("sequence") or 0))
        count = max((len(items) for items in by_current.values()), default=0)
        if count <= 1:
            times = sorted({item.get("measured") or "时间未记录" for item in group})
            occasions.append({
                "device": device,
                "file": file_name,
                "row": group[0].get("sourceRow") if group else None,
                "time": times[0] if times else "时间未记录",
                "label": f"{display_device_name(device)}（{file_name}）",
                "rows": group,
            })
            continue
        for index in range(count):
            chunk = []
            for current in CURRENTS:
                candidates = by_current.get(current) or []
                if index < len(candidates):
                    chunk.append(candidates[index])
            if not chunk:
                continue
            times = sorted({item.get("measured") or "时间未记录" for item in chunk})
            row = chunk[0].get("sourceRow")
            occasions.append({
                "device": device,
                "file": file_name,
                "row": row,
                "time": times[0] if times else "时间未记录",
                "label": f"{display_device_name(device)}（{file_name}）第{index + 1}次·{times[0] if times else '时间未记录'}",
                "rows": chunk,
            })
    occasions.sort(key=lambda item: (item["time"], item["label"]))
    return occasions


def _status_from_notes(notes, include_total=True):
    hard = [note for note in notes if "异常点数不同" not in note and not note.startswith("无法用同一套产品口径")]
    official = [note for note in hard if not note.startswith("源表总结果")]
    two_notes = [note for note in official if note.startswith("两电两速") or "两电两速四点" in note]
    full_notes = [note for note in official if note.startswith("全电全速") or "该电流段全速测量点结论不同" in note or "该档12点结论不同" in note or "该档 12 点结论不同" in note]
    soft = [note for note in notes if "异常点数不同" in note]
    if two_notes:
        return "结论不一致", "结论不一致（两电两速）"
    if full_notes:
        return "结论不一致", "结论不一致（全电全速）"
    # 两电全速只作对照，不单独定成新的判定口径，也不与全电全速捆在一起计数。
    if include_total and hard and not official:
        return "结论不一致", "结论不一致（源表总结果）"
    if soft:
        return "结论相同（异常点数不同）", "结论相同（异常点数不同）"
    return "结论相同", "结论相同"


def _current_conflicts(rows):
    by_current = defaultdict(list)
    for item in rows:
        by_current[item["current"]].append(item)
    notes = []
    for current in CURRENTS:
        group = by_current.get(current) or []
        if len(group) < 2:
            continue
        two_vals, full_vals, fail_vals = set(), set(), set()
        bits_two, bits_full, bits_fail = [], [], []
        for item in group:
            crit = record_criteria(item)
            fails, *_ = candidate_score(item)
            label = f"{display_device_name(item.get('sourceDevice'))}·第{item.get('sourceRow')}行"
            if item["current"] in ("0.03A", "1.9A"):
                two_vals.add(crit["two"])
                bits_two.append(f"{label} {_yn_flag(crit['two'])}（异常点{int(fails)}）")
            full_vals.add(crit["full"])
            fail_vals.add(int(fails))
            bits_full.append(f"{label} {_yn_flag(crit['full'])}（异常点{int(fails)}）")
            bits_fail.append(f"{label} 异常点{int(fails)}")
        if current in ("0.03A", "1.9A") and len(two_vals) > 1:
            notes.append(f"{current} 两电两速四点结论不同（{'；'.join(bits_two)}）")
        if len(full_vals) > 1:
            notes.append(f"{current} 该电流段全速测量点结论不同（{'；'.join(bits_full)}）")
        elif len(fail_vals) > 1:
            notes.append(f"{current} 该电流段全速测量点合格结论相同，但异常点数不同（{'；'.join(bits_fail)}）")
    return notes



def _current_order(current):
    try:
        return CURRENTS.index(current)
    except ValueError:
        return len(CURRENTS)


def _measurement_rows(rows, product_tuple):
    result = []
    for item in sorted(rows, key=lambda value: (value.get("measuredSort") or "", value.get("current") or "", value.get("sequence") or 0)):
        crit = record_criteria(item)
        fails, *_ = candidate_score(item)
        two_this = crit["two"] if item["current"] in ("0.03A", "1.9A") else None
        result.append({
            "serial": item.get("serial"),
            "device": display_device_name(item.get("sourceDevice")),
            "file": item.get("sourceFile"),
            "time": item.get("measured") or "时间未记录",
            "current": item.get("current"),
            "row": item.get("sourceRow"),
            "two": _yn_flag(two_this),
            "full12": _yn_flag(crit["full"]),
            "fail12": int(fails),
            "productTwo": _yn_flag(product_tuple[0]),
            "productTwoFull": _yn_flag(product_tuple[1]),
            "productFull": _yn_flag(product_tuple[2]),
            "sourceTotal": _format_source_total(item.get("sourceTotal")),
        })
    return result


def _family_groups(records, family):
    groups = defaultdict(list)
    for item in records:
        if selection_family(item) != family:
            continue
        groups[(item["position"], item["serial"], item["current"])].append(item)
    return sum(1 for candidates in groups.values() if len(candidates) >= 2)


def _status_rank(detail):
    return {
        "结论不一致（两电两速）": 0,
        "结论不一致（全电全速）": 1,
        "结论不一致（源表总结果）": 2,
        "结论不一致": 3,
        "结论相同（异常点数不同）": 4,
        "结论相同": 5,
    }.get(detail, 9)


def _internal_items(records, family):
    rows = [item for item in records if selection_family(item) == family]
    by_key = defaultdict(list)
    for item in rows:
        by_key[pair_serial_key(item.get("serial"))].append(item)
    # Only serials that actually repeat (2+ rows for at least one current, or 2+ occasions)
    items = []
    for key, group in by_key.items():
        occasions = _line_occasions(group) if family == "line" else _siqi_occasions(group)
        current_counts = defaultdict(int)
        for item in group:
            current_counts[item["current"]] += 1
        repeated = any(count >= 2 for count in current_counts.values()) or len(occasions) >= 2
        if not repeated:
            continue
        summaries = []
        for occasion in occasions:
            flag, missing, tup = _flags_for_rows(occasion["rows"])
            summaries.append({**occasion, "flag": flag, "missing": missing, "tuple": tup})
        notes = []
        judged = [item for item in summaries if item["flag"] is not None]
        if len(judged) >= 2:
            base = judged[0]
            for other in judged[1:]:
                notes.extend(_diff_reasons(base["label"], base["tuple"], other["label"], other["tuple"], include_total=(family == "line")))
        elif len(summaries) >= 2 and len(judged) < 2:
            miss = "；".join(
                f"{item['label']}缺{('、'.join(item['missing']) if item['missing'] else '两电两速8点')}"
                for item in summaries if item["flag"] is None
            )
            if miss:
                notes.append("无法用同一套产品口径比较：" + miss)
        notes.extend(_current_conflicts(group))
        uniq = []
        for note in notes:
            if note not in uniq:
                uniq.append(note)
        status, detail = _status_from_notes(uniq, include_total=(family == "line"))
        measurements = []
        for occasion in summaries:
            measurements.extend(_measurement_rows(occasion["rows"], occasion["tuple"]))
        if family == "siqi":
            measurements.sort(key=lambda row: (
                _current_order(row.get("current")),
                row.get("current") or "",
                row.get("time") or "",
                row.get("device") or "",
                row.get("file") or "",
                row.get("row") or 0,
            ))
        sample = group[0]
        items.append({
            "key": key,
            "serial": sample.get("serial"),
            "position": "前减" if sample.get("position") == "front" else ("后减" if sample.get("position") == "rear" else (sample.get("position") or "未识别")),
            "status": status,
            "statusDetail": detail,
            "conflict": status == "结论不一致",
            "notes": uniq,
            "occasions": [
                {
                    "label": item["label"],
                    "device": display_device_name(item["device"]),
                    "file": item["file"],
                    "time": item["time"],
                    "two": _yn_flag(item["tuple"][0]),
                    "twoFull": ("数据不完整" if item["flag"] and item["tuple"][1] is None else _yn_flag(item["tuple"][1])),
                    "full": ("数据不完整" if item["flag"] and item["tuple"][2] is None else _yn_flag(item["tuple"][2])),
                    "sourceTotal": _yn_flag(item["tuple"][3]) if item["tuple"][3] is not None else "-",
                }
                for item in summaries
            ],
            "measurements": measurements,
        })
    items.sort(key=lambda item: (_status_rank(item["statusDetail"]), item["position"], item["key"]))
    return items


def _overlap_items(records):
    line_rows = [item for item in records if selection_family(item) == "line"]
    siqi_rows = [item for item in records if selection_family(item) == "siqi"]
    line_keys = {pair_serial_key(item.get("serial")) for item in line_rows}
    siqi_keys = {pair_serial_key(item.get("serial")) for item in siqi_rows}
    paired = sorted(line_keys & siqi_keys)
    by_key_line = defaultdict(list)
    by_key_siqi = defaultdict(list)
    for item in line_rows:
        by_key_line[pair_serial_key(item.get("serial"))].append(item)
    for item in siqi_rows:
        by_key_siqi[pair_serial_key(item.get("serial"))].append(item)
    items = []
    two_line_pass = two_siqi_pass = two_both = two_either = 0
    two_conflict = two_same = 0
    full_line_pass = full_siqi_pass = full_both = full_either = 0
    full_conflict = full_same = 0
    judged = 0
    for key in paired:
        left = by_key_line[key]
        right = by_key_siqi[key]
        line_flag, line_missing, line_tup = _flags_for_rows(left)
        siqi_flag, siqi_missing, siqi_tup = _flags_for_rows(right)
        notes = _diff_reasons("产线", line_tup, "思齐", siqi_tup, include_total=False)
        if line_flag is None or siqi_flag is None:
            miss = []
            if line_flag is None:
                miss.append("产线缺" + ("、".join(line_missing) if line_missing else "两电两速8点"))
            if siqi_flag is None:
                miss.append("思齐缺" + ("、".join(siqi_missing) if siqi_missing else "两电两速8点"))
            notes.append("无法用同一套产品口径比较：" + "；".join(miss))
            status, detail = "无法比较", "无法比较（缺两电两速8点）"
        else:
            judged += 1
            if line_tup[0]:
                two_line_pass += 1
            if siqi_tup[0]:
                two_siqi_pass += 1
            if line_tup[0] and siqi_tup[0]:
                two_both += 1
            if line_tup[0] or siqi_tup[0]:
                two_either += 1
            if line_tup[0] != siqi_tup[0]:
                two_conflict += 1
            else:
                two_same += 1
            if line_tup[2]:
                full_line_pass += 1
            if siqi_tup[2]:
                full_siqi_pass += 1
            if line_tup[2] and siqi_tup[2]:
                full_both += 1
            if line_tup[2] or siqi_tup[2]:
                full_either += 1
            if line_tup[2] != siqi_tup[2]:
                full_conflict += 1
            else:
                full_same += 1
            # Official comparison is 全电全速 (index 2). 两电两速 (index 0) is reported separately.
            # 两电全速 (index 1) is contrast only and does not decide status.
            if line_tup[2] != siqi_tup[2]:
                status, detail = "结论不一致", "结论不一致（全电全速）"
            else:
                status, detail = "结论相同", "结论相同"
        # Mention line-internal disagreement as context only.
        line_occasions = _line_occasions(left)
        if len([item for item in line_occasions if _flags_for_rows(item["rows"])[0] is not None]) >= 2:
            judged_line = []
            for occasion in line_occasions:
                flag, missing, tup = _flags_for_rows(occasion["rows"])
                if flag is not None:
                    judged_line.append((occasion, tup))
            if len(judged_line) >= 2:
                base = judged_line[0]
                for other in judged_line[1:]:
                    intra = _diff_reasons(base[0]["label"], base[1], other[0]["label"], other[1], include_total=True)
                    notes.extend("（产线内部）" + note for note in intra)
        uniq = []
        for note in notes:
            if note not in uniq:
                uniq.append(note)
        sample = (left or right)[0]
        measurements = _measurement_rows(left, line_tup) + _measurement_rows(right, siqi_tup)
        items.append({
            "key": key,
            "serial": sample.get("serial"),
            "position": "前减" if sample.get("position") == "front" else ("后减" if sample.get("position") == "rear" else (sample.get("position") or "未识别")),
            "status": status,
            "statusDetail": detail,
            "conflict": status == "结论不一致",
            "notes": uniq,
            "line": {"two": _yn_flag(line_tup[0]), "twoFull": _yn_flag(line_tup[1]), "full": _yn_flag(line_tup[2])},
            "siqi": {"two": _yn_flag(siqi_tup[0]), "twoFull": _yn_flag(siqi_tup[1]), "full": _yn_flag(siqi_tup[2])},
            "measurements": measurements,
        })
    items.sort(key=lambda item: (_status_rank(item["statusDetail"]), item["position"], item["key"]))
    rates = {
        "judged": judged,
        "lineTwoPass": two_line_pass,
        "siqiTwoPass": two_siqi_pass,
        "intersection": two_both,
        "union": two_either,
        "twoConflict": two_conflict,
        "twoSame": two_same,
        "fullConflict": full_conflict,
        "fullSame": full_same,
        "lineFullPass": full_line_pass,
        "siqiFullPass": full_siqi_pass,
        "fullIntersection": full_both,
        "fullUnion": full_either,
    }
    return items, rates


def _block_counts(items, groups, rates=None, **extra):
    conflict = sum(1 for item in items if item["status"] == "结论不一致")
    same = sum(1 for item in items if item["status"] in {"结论相同", "结论相同（异常点数不同）"})
    two_conflict = sum(1 for item in items if item.get("statusDetail") == "结论不一致（两电两速）")
    full_conflict = sum(1 for item in items if item.get("statusDetail") == "结论不一致（全电全速）")
    total_only = sum(1 for item in items if item.get("statusDetail") == "结论不一致（源表总结果）")
    payload = {
        "dampers": len(items),
        "groups": groups,
        "conflict": conflict,
        "same": same,
        "twoConflict": two_conflict,
        "fullConflict": full_conflict,
        "totalOnly": total_only,
        "twoSame": sum(1 for item in items if item.get("statusDetail") != "结论不一致（两电两速）"),
        "fullSame": sum(1 for item in items if item.get("statusDetail") != "结论不一致（全电全速）"),
        "items": items,
    }
    if rates is not None:
        payload.update(rates)
    payload.update(extra)
    return payload


def build_duplicate_summary(records):
    """Three-way summary of repeats/overlap for the filter step. Counts first, then details.

    1) 思齐内部重复: same serial measured more than once on 思齐 machines.
    2) 产线内部重复: same serial on left/right stations or same-station retests.
       This is the main source of the existing「重复组」count (serial+current, line family).
    3) 思齐与产线重叠: serials present on both sides after stripping colons.
       This is pairing, not a selection-family duplicate; both sides are kept.
    """
    records = list(records or [])
    siqi_items = _internal_items(records, "siqi")
    line_items = _internal_items(records, "line")
    overlap_items, overlap_rates = _overlap_items(records) if records else ([], {
        "judged": 0, "lineTwoPass": 0, "siqiTwoPass": 0, "intersection": 0, "union": 0,
        "twoConflict": 0, "twoSame": 0, "fullConflict": 0, "fullSame": 0,
        "lineFullPass": 0, "siqiFullPass": 0, "fullIntersection": 0, "fullUnion": 0,
    })
    return {
        "siqiInternal": {
            "kind": "siqiInternal",
            "title": "思齐内部重复",
            "blurb": "同一序列号在思齐机台上被测多次（同机连测，或思齐 1/2/3 号机之间）。不是产线左/右工位。",
            **_block_counts(siqi_items, _family_groups(records, "siqi")),
        },
        "lineInternal": {
            "kind": "lineInternal",
            "title": "产线内部重复（左/右工位或同工位连测）",
            "blurb": "同一序列号在产线左/产线右工位，或同一工位连测中出现多次。左右是工位，不是产品左右。产线序列号与托盘 RFID 绑定存在问题，这些重复值不可信：报告只保留第一次测量，不能按更接近合格区间选用。",
            **_block_counts(line_items, _family_groups(records, "line")),
        },
        "lineVsSiqi": {
            "kind": "lineVsSiqi",
            "title": "思齐与产线重叠",
            "blurb": "去半角冒号后两边都有的序列号。配对时产线各会话取首测后择优，思齐取最接近合格区间的一次，两边都会保留。交集是两边都合格，并集是至少一边合格（即该对的最佳结果）。总体合格率：有思齐的以思齐最好一次为准，仅有产线的按产线会话首测择优结果判定。",
            **_block_counts(overlap_items, None, overlap_rates),
        },
    }


def write_tsv(path, position, current, selected):

    def specs_of(item):
        return ordered_specs(item["position"], item["current"], item.get("specs"), serial=item.get("serial"))

    first_specs = specs_of(selected[0]) if selected else ordered_specs(position, current)
    specs = first_specs
    bounds = [force_bounds(item.get("lsl"), item.get("usl")) for item in specs]
    upper = [item[0] for item in bounds]
    lower = [item[1] for item in bounds]
    nominal = [
        (a + b) / 2 if a is not None and b is not None else None
        for a, b in zip(lower, upper)
    ]
    marker = {"0.03A": 1, "1.1A": 2, "1.9A": 3}[current]

    def _cell(value):
        return "" if value is None else str(value)

    lines = [
        "\t\t\t\tRebound[N]\t\t\t\t\t\t\tCompression[N]",
        "\t速度Velocity[m/s]\t\t" + "\t".join(map(str, SPEEDS)) + "\t\t" + "\t".join(map(str, SPEEDS)),
        "\t当前定义力值 Damping Force",
    ]
    for label, values in (("Upper", upper), ("Nominal", nominal), ("Lower", lower)):
        lines.append(f"\t\t{label}\t" + "\t".join(_cell(v) for v in values[:6]) + "\t\t" + "\t".join(_cell(v) for v in values[6:]))
    lines.append("")
    for item in sorted(selected, key=lambda value: value["serial"]):
        values = ["" if value is None else str(value) for value in item["values"]]
        lines.append(item["serial"] + f"\t{marker}\t" + "\t".join(values[:6]) + "\t\t" + "\t".join(values[6:]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sidecar = {item["serial"]: specs_of(item) for item in selected}
    path.with_name(path.stem + ".specs.json").write_text(json.dumps(sidecar, ensure_ascii=False), encoding="utf-8")


def run_command(command, cwd=None):
    process = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if process.returncode:
        raise RuntimeError((process.stdout + "\n" + process.stderr).strip())
    return process.stdout.strip()


def batch_date_from(records):
    dates = []
    for item in records:
        match = re.search(r"DZN01(\d{6})", item["serial"])
        if match:
            try:
                dates.append(datetime.strptime("20" + match.group(1), "%Y%m%d"))
            except ValueError:
                pass
    return min(dates).strftime("%m-%d") if dates else datetime.now().strftime("%m-%d")


_AUTO_ORGANIZE_NAME = re.compile(
    r"^(阻尼力标签数据库-\d{8}-\d{4}(?:-.+)?|.+产品阻尼力数据整理（前减\d+只，后减\d+只）(?:-\d{6}(?:-\d+)?)?)\.xlsx$",
    re.I,
)


def is_auto_organize_name(name: str) -> bool:
    return bool(_AUTO_ORGANIZE_NAME.match(Path(name).name))


def organize_title_time(records) -> str:
    records = list(records or [])
    batch = batch_date_from(records)
    timed = []
    for item in records:
        value = item.get("measuredSort") or ""
        if not value or value == datetime.min.isoformat():
            continue
        try:
            timed.append(datetime.fromisoformat(value))
        except ValueError:
            continue
    if timed:
        stamps = sorted(timed)
        return f"{stamps[0].strftime('%Y-%m-%d %H:%M')} 至 {stamps[-1].strftime('%Y-%m-%d %H:%M')}"
    return f"{batch}批次"


def organize_side_counts(rows) -> tuple[int, int]:
    front, rear = set(), set()
    for item in rows or []:
        key = pair_serial_key(item.get("serial")) or str(item.get("serial") or "")
        if not key:
            continue
        pos = item.get("position") or serial_position(item.get("serial")) or ""
        if pos == "front":
            front.add(key)
        elif pos == "rear":
            rear.add(key)
    return len(front), len(rear)


def organize_filename(rows) -> str:
    title_time = organize_title_time(rows)
    front, rear = organize_side_counts(rows)
    return safe_filename(f"{title_time} 产品阻尼力数据整理（前减{front}只，后减{rear}只）.xlsx")


def unique_organize_path(dest: Path) -> Path:
    dest = Path(dest)
    if not dest.exists():
        return dest
    stamp = datetime.now().strftime("%H%M%S")
    candidate = dest.with_name(f"{dest.stem}-{stamp}{dest.suffix}")
    n = 2
    while candidate.exists():
        candidate = dest.with_name(f"{dest.stem}-{stamp}-{n}{dest.suffix}")
        n += 1
    return candidate


def batch_key_from_serial(serial):
    """Return MM-DD batch label from DZN01YYMMDD in serial, or 未知."""
    match = re.search(r"DZN01(\d{6})", serial or "")
    if not match:
        return "未知"
    try:
        return datetime.strptime("20" + match.group(1), "%Y%m%d").strftime("%m-%d")
    except ValueError:
        return "未知"


def build_batch_options(records):
    counts = defaultdict(int)
    for item in records:
        counts[batch_key_from_serial(item.get("serial", ""))] += 1

    def sort_key(key):
        if key == "未知":
            return (1, key)
        try:
            return (0, datetime.strptime(key, "%m-%d"))
        except ValueError:
            return (0, key)

    options = []
    for key in sorted(counts, key=sort_key):
        label = "未知批次" if key == "未知" else key
        options.append({"id": key, "label": label, "count": counts[key]})
    return options


def build_filter_meta(records):
    meta = []
    unknown = datetime.min.isoformat()
    for item in records:
        stamp = item.get("measuredSort") or ""
        if stamp == unknown:
            stamp = ""
        meta.append({"b": batch_key_from_serial(item.get("serial", "")), "t": stamp})
    return meta


def filter_records_by_batch(records, batches=None):
    """Empty batches => all batches. Otherwise keep rows whose batch id is selected."""
    if not batches:
        return list(records)
    wanted = {str(item) for item in batches}
    return [item for item in records if batch_key_from_serial(item.get("serial", "")) in wanted]


def filter_records_by_time(records, start_text="", end_text=""):
    """Keep un-timestamped rows; apply an inclusive date-time filter to dated rows."""
    def parse_bound(text, end=False):
        if not text:
            return None
        value = datetime.fromisoformat(text)
        return value.replace(second=59, microsecond=999999) if end and len(text) <= 16 else value
    start, end = parse_bound(start_text), parse_bound(end_text, True)
    chosen = []
    for item in records:
        value = item.get("measuredSort", "")
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            stamp = datetime.min
        if stamp == datetime.min or (not start or stamp >= start) and (not end or stamp <= end):
            chosen.append(item)
    return chosen




def fold_paired_xlsx_txt(records):
    """Fold identical measurements from paired same-stem xlsx/txt into one record.

    Same serial + current + 12 values (+ optional same timestamp) from
    e.g. 1号机.xlsx and 1号机.txt are one physical measurement, not a retest.
    Unique rows on either side are kept. True retests (different values) remain.
    """
    def stem_key(item):
        name = Path(item.get("sourceFile") or "").name
        return Path(name).stem

    def value_key(item):
        measured = item.get("measured") or ""
        return (item["serial"], item["current"], tuple(item["values"]), measured)

    # Prefer keeping a row that has a real timestamp; then prefer xlsx over txt.
    def rank(item):
        has_time = 0 if item.get("measuredSort") == datetime.min.isoformat() else 1
        is_xlsx = 1 if Path(item.get("sourceFile") or "").suffix.lower() in {".xlsx", ".xlsm"} else 0
        return (has_time, is_xlsx, -item.get("sequence", 0))

    buckets = defaultdict(list)
    for item in records:
        buckets[(stem_key(item),) + value_key(item)].append(item)

    folded = []
    for group in buckets.values():
        if len(group) == 1:
            folded.append(group[0])
            continue
        # Same stem + identical payload: keep one
        stems = {stem_key(item) for item in group}
        if len(stems) == 1:
            folded.append(max(group, key=rank))
        else:
            folded.extend(group)
    # Also fold across paired files even when measured text differs but values+serial+current match
    # and stems are the paired basename (xlsx vs txt of same device).
    by_payload = defaultdict(list)
    for item in folded:
        by_payload[(stem_key(item), item["serial"], item["current"], tuple(item["values"]))].append(item)
    result = []
    for group in by_payload.values():
        if len(group) == 1:
            result.append(group[0])
            continue
        result.append(max(group, key=rank))
    result.sort(key=lambda item: item.get("sequence", 0))
    return result


def batch_meta_from_products(front_data, rear_data, device_rows, retest_rows):
    """Build chart meta for report 2 without inventing batch sequences."""
    def side_rate(products, prefixes=None, key="twoCurrentTwoSpeedPass"):
        rows = [p for p in products if match_serial_prefixes(p["damperId"], prefixes)]
        if not rows:
            return None
        return 100 * sum(bool(p[key]) for p in rows) / len(rows)

    def date_label(damper_id):
        match = re.search(r"DZN01(\d{6})", damper_id)
        if not match:
            return None
        try:
            return datetime.strptime("20" + match.group(1), "%Y%m%d").strftime("%m-%d")
        except ValueError:
            return None

    devices = []
    for position in ("front", "rear"):
        for row in device_rows.get(position, []):
            devices.append({
                "device": row["device"],
                "product": "前减" if position == "front" else "后减",
                "count": row["count"],
                "two": row["two"],
                "full": row["full"],
                "sides": row.get("sides", {}),
                "batches": row.get("batches", {}),
            })

    # Retest outcomes using two-speed criterion across positions
    improved = regressed = consistent = 0
    total = 0
    for position in ("front", "rear"):
        for row in retest_rows.get(position, []):
            if row["criterion"] != "两电两速":
                continue
            total += row["count"]
            improved += len(row.get("improved") or [])
            regressed += len(row.get("regressed") or [])
            consistent += row["count"] - len(row.get("improved") or []) - len(row.get("regressed") or [])
    outcomes = []
    if total:
        outcomes = [
            {"label": "复测后结论一致", "count": consistent, "pct": 100 * consistent / total, "color": "#2878b5"},
            {"label": "复测后由不合格转合格", "count": improved, "pct": 100 * improved / total, "color": "#e17c32"},
            {"label": "复测后仍然不合格/转不合格", "count": max(total - consistent - improved, 0), "pct": 100 * max(total - consistent - improved, 0) / total, "color": "#c55252"},
        ]

    # Batch by serial date
    from collections import defaultdict as _dd
    groups = _dd(lambda: {"front": [], "rear": []})
    for pos, data in (("front", front_data), ("rear", rear_data)):
        for product in data.get("products", []):
            label = date_label(product["damperId"])
            if label:
                groups[label][pos].append(product)
    batches = []
    for label in sorted(groups.keys(), key=lambda x: datetime.strptime(x if len(x)==5 else "0"+x, "%m-%d")):
        g = groups[label]
        front_products, rear_products = g["front"], g["rear"]
        if not front_products and not rear_products:
            continue
        def rate_stat(products, prefixes=None, key="twoCurrentTwoSpeedPass"):
            rows = [p for p in products if match_serial_prefixes(p["damperId"], prefixes)]
            if not rows:
                return None
            passed = sum(bool(p[key]) for p in rows)
            total = len(rows)
            return {"rate": 100 * passed / total, "pass": passed, "total": total}

        def rate_value(stat):
            return None if not stat else stat["rate"]

        batches.append({
            "label": label,
            "frontTwo": rate_stat(front_products),
            "rearTwo": rate_stat(rear_products),
            "frontLeftTwo": rate_stat(front_products, FRONT_LEFT_PREFIXES),
            "frontRightTwo": rate_stat(front_products, FRONT_RIGHT_PREFIXES),
            "rearLeftTwo": rate_stat(rear_products, REAR_LEFT_PREFIXES),
            "rearRightTwo": rate_stat(rear_products, REAR_RIGHT_PREFIXES),
            "frontFull": rate_stat(front_products, key="fullCurrentFullSpeedPass"),
            "rearFull": rate_stat(rear_products, key="fullCurrentFullSpeedPass"),
            "frontLeftFull": rate_stat(front_products, FRONT_LEFT_PREFIXES, key="fullCurrentFullSpeedPass"),
            "frontRightFull": rate_stat(front_products, FRONT_RIGHT_PREFIXES, key="fullCurrentFullSpeedPass"),
            "rearLeftFull": rate_stat(rear_products, REAR_LEFT_PREFIXES, key="fullCurrentFullSpeedPass"),
            "rearRightFull": rate_stat(rear_products, REAR_RIGHT_PREFIXES, key="fullCurrentFullSpeedPass"),
            "rows": [
                {"label": "前减", "total": len(front_products), "two_rate": rate_value(rate_stat(front_products)), "full_rate": side_rate(front_products, key="fullCurrentFullSpeedPass")},
                {"label": "后减", "total": len(rear_products), "two_rate": rate_value(rate_stat(rear_products)), "full_rate": side_rate(rear_products, key="fullCurrentFullSpeedPass")},
            ],
        })

    return {
        "devices": devices,
        "deviceNote": "按文件名或路径中的 1号机、2号机、3号机 识别思齐示工机；产线导出表识别为产线左/产线右（左右是工位，不是产品左右）。无法识别时保留原文件名或称「产线」，不虚构机号，也不会把「1号机XM前减」整段当作设备名。",
        "retest": {"outcomes": outcomes, "total": total},
        "batches": batches,
    }


def comparison_html(position, device_rows, retest_rows):
    """Retest contrast now lives on the combined report; side reports stay quiet."""
    return ""

    label = "前减" if position == "front" else "后减"
    def _retest_rate(pass_count, total, rate):
        if not total:
            return f"{pass_count}/{total}（-）"
        return f"{pass_count}/{total}（{rate:.2f}%）"

    retest_body = "".join(
        f"<tr><td>{row['criterion']}</td><td>{row['count']}</td><td>{_retest_rate(row['beforePass'], row['count'], row['beforeRate'])}</td>"
        f"<td>{_retest_rate(row['afterPass'], row['count'], row['afterRate'])}</td><td><strong>{(row['afterRate']-row['beforeRate']):+.2f} pct</strong></td>"
        f"<td class='pass'>{len(row['improved'])}</td><td class='fail'>{len(row['regressed'])}</td>"
        f"<td><details><summary>查看编号</summary><div>转合格：{'、'.join(row['improved']) or '无'}</div><div>转不合格：{'、'.join(row['regressed']) or '无'}</div></details></td></tr>"
        for row in retest_rows
    ) or '<tr><td colspan="8">未识别到同时具备三档电流的首测与复测产品。</td></tr>'
    return f'''<section class="section" id="retest-comparison"><h2>复测效果对比（{label}）</h2><p class="section-summary">同一主序列号出现不同的12点测量值时识别为复测；首测取最早时间记录，复测只替换发生变化的电流段，未复测电流段沿用首测数据。全部12点相同的重复行不视为复测。</p><div class="table-wrap"><table><thead><tr><th>判定口径</th><th>复测产品数</th><th>首测合格率</th><th>复测后合格率</th><th>变化</th><th>转合格</th><th>转不合格</th><th>变化产品</th></tr></thead><tbody>{retest_body}</tbody></table></div></section>'''


def enhance_report(path, run_id, position, variant, device_rows, retest_rows):
    import importlib.util
    spec = importlib.util.spec_from_file_location('custom_relax', ENGINE / 'custom_relax.py')
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    enhance_side_report = mod.enhance_side_report
    # Device pass-rate table already lives in the combined overview; side reports only keep per-side retest.
    retest_html = comparison_html(position, device_rows, retest_rows)
    # Map legacy names
    mapped = "standard" if variant in ("internal", "report1", "adjust", "standard") else "tune"
    enhance_side_report(Path(path), variant=mapped, device_html="", retest_html=retest_html)
    page = Path(path).read_text(encoding="utf-8")
    context = json.dumps({"runId": run_id, "position": position, "variant": mapped}, ensure_ascii=False)
    download = f"""<script>(()=>{{const ctx={context};window.__damperExportCtx=ctx;async function go(filter){{const mode=window.getJudgmentMode?.()||{{tolerancePct:0,single50:false,label:'原始公差带'}};const response=await fetch('/batch_portable/api/export-filtered',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{...ctx,filter,mode}})}});if(!response.ok)throw Error((await response.json()).error||'下载生成失败');const blob=await response.blob(),name=decodeURIComponent(response.headers.get('X-Download-Name')||'阻尼力筛选数据.xlsx'),a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)}}const filtered=document.getElementById('downloadFilteredData');if(filtered)filtered.addEventListener('click',()=>go(window.getCurveFilter?.()||'all'));const main=document.getElementById('downloadData');if(main)main.addEventListener('click',e=>{{e.preventDefault();e.stopImmediatePropagation();go('all')}},true);async function goNewPass(){{const serials=window.getNewlyQualifiedSerials?.()||[];const yieldChange=window.getRelaxYieldChange?.()||{{}};const response=await fetch('/batch_portable/api/export-new-pass',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{...ctx,serials,yieldChange}})}});if(!response.ok)throw Error((await response.json()).error||'下载生成失败');const blob=await response.blob(),name=decodeURIComponent(response.headers.get('X-Download-Name')||'新增合格.xlsx'),a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)}}const newPass=document.getElementById('downloadNewPassData');if(newPass)newPass.addEventListener('click',()=>goNewPass().catch(err=>alert(err.message||err)));}})()</script>"""
    if "downloadFilteredData" in page or "downloadData" in page or "downloadNewPassData" in page:
        page = page.replace("</body></html>", download + "</body></html>", 1)
    nav_order = r"""<script>(()=>{const nav=document.querySelector('.nav'),source=nav?.querySelector('a[href="#source"]');if(!nav||!source)return;['#retest-comparison'].forEach(h=>{const a=nav.querySelector(`a[href="${h}"]`);if(a)nav.insertBefore(a,source)});const relax=nav.querySelector('a[href="#custom-relax"]');if(relax)nav.appendChild(relax)})()</script>"""
    page = page.replace("</body></html>", nav_order + "</body></html>", 1)
    Path(path).write_text(page, encoding="utf-8")




EMPTY_SIDE_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>无数据</title><style>:root{--ink:#18324b;--line:#dce5ec}*{box-sizing:border-box}body{margin:0;background:#f2f6f9;color:var(--ink);font:15px/1.6 "Microsoft YaHei",Arial,sans-serif}.page{max-width:1440px;margin:auto;padding:28px 34px 60px}.section{padding-top:28px}.section h2{font-size:22px;color:#1e557d;border-bottom:1px solid var(--line);padding-bottom:8px;margin:0 0 14px}.muted{color:#617487}</style></head><body><div class="page"><section class="section" id="summary"><h2>1. 数据摘要</h2><p class="muted">本侧本次未纳入可分析产品。</p></section><section class="section" id="failures"></section><section class="section" id="source"></section></div></body></html>"""


def empty_side_payload(position: str) -> dict:
    label = "前减振器" if position == "front" else "后减振器"
    return {
        "buildStatus": "complete",
        "scope": {
            "product": label,
            "batch": "无",
            "testScope": "本侧无产品",
            "currentsA": [0.03, 1.1, 1.9],
            "directions": ["R", "C"],
            "speedsMps": list(SPEEDS),
            "productCount": 0,
            "expectedDampingPoints": 0,
            "measuredDampingPoints": 0,
            "missingDampingPoints": 0,
        },
        "sources": [],
        "method": {},
        "duplicateAudit": [],
        "summary": {
            "perCurrent": [],
            "twoCurrentTwoSpeed": {"pass": 0, "fail": 0, "yieldPct": 0},
            "twoCurrentFullSpeed": {"pass": 0, "fail": 0, "yieldPct": 0},
            "fullCurrentFullSpeed": {"pass": 0, "fail": 0, "yieldPct": 0},
            "groups": {"fullPass": 0, "partial": 0, "deliveryFail": 0},
            "failedPointResults": 0,
            "aboveUSLPoints": 0,
            "belowLSLPoints": 0,
        },
        "points": [],
        "products": [],
        "pointResults": [],
        "userDispositions": [],
    }




def _json_fingerprint(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def build_advice_measurements(records, selected_keys):
    """Build compact advice rows: unique band tables plus bandId references.

    Page meaning stays the same: every measurement row is kept, and each row
    can still resolve three-current bands. Only repeated 规格 copies are stored once.
    """
    spec_cache = {}
    table_index = {}
    tables = []
    rows_out = []

    def specs_of(position, current, supplied, serial):
        key = (position, current, serial, _json_fingerprint(supplied) if supplied else None)
        hit = spec_cache.get(key)
        if hit is None:
            hit = ordered_specs(position, current, supplied, serial=serial)
            spec_cache[key] = hit
        return hit

    for row in records:
        bands = {
            current: specs_of(
                row["position"],
                current,
                row.get("specs") if current == row["current"] else None,
                row["serial"],
            )
            for current in CURRENTS
        }
        fingerprint = _json_fingerprint(bands)
        if fingerprint not in table_index:
            table_index[fingerprint] = len(tables)
            tables.append(bands)
        rows_out.append({
            "position": row["position"],
            "serial": row["serial"],
            "current": row["current"],
            "time": row.get("measured"),
            "device": row.get("sourceDevice"),
            "file": row.get("sourceFile"),
            "family": selection_family(row),
            "values": row.get("values", []),
            "selected": row["key"] in selected_keys,
            "bandId": table_index[fingerprint],
        })
    return rows_out, tables


def expand_advice_measurements(meta):
    """Restore per-row bands for in-process consumers (advice page, etc.)."""
    tables = (meta or {}).get("adviceBandTables") or []
    rows = (meta or {}).get("adviceMeasurements") or []
    if not tables:
        return rows
    expanded = []
    for row in rows:
        if row.get("bands"):
            expanded.append(row)
            continue
        item = dict(row)
        index = item.get("bandId")
        if isinstance(index, int) and 0 <= index < len(tables):
            item["bands"] = tables[index]
        expanded.append(item)
    return expanded


def generate(session, rule, manual, start_text="", end_text="", batches=None):
    ensure_force_validity_not_blocking(session)
    records = filter_records_by_batch(session["records"], batches)
    records = filter_records_by_time(records, start_text, end_text)
    records = fold_paired_xlsx_txt(records)
    if not records:
        raise ValueError("所选批次/时间段内没有可分析记录。")
    selected, audit = select_family_records(records, rule, manual)
    # Overall 合格率: 思齐最好一次优先；没有思齐时用产线第一次。不再跨家族按更接近合格区间挑选。
    report_selected = prefer_siqi_for_overall(selected)

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    out = RUNS / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "重复数据选用审计.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    batch = batch_date_from(selected)
    time_label = (start_text or end_text) and f"{(start_text or '最早').replace('T',' ')}至{(end_text or '最新').replace('T',' ')}" or batch
    has_unknown_time = any(item.get("measuredSort") == datetime.min.isoformat() for item in records)
    generated = {}
    device_rows = device_comparison(selected)
    retest_rows = {"front": [], "rear": []}
    python = sys.executable
    started = time.perf_counter()

    def step(label):
        safe_print(f"[本地应用] {label}  用时 {time.perf_counter() - started:.1f}s")

    step("预览数据已就绪，开始生成报告")

    for position in ("front", "rear"):
        position_records = [item for item in report_selected if item["position"] == position]
        if not position_records:
            continue
        by_current = {current: [item for item in position_records if item["current"] == current] for current in CURRENTS}
        serials = sorted({item["serial"] for item in position_records})
        common = {serial for serial in serials if product_criteria([item for item in position_records if item["serial"] == serial]) is not None}
        label = "前减" if position == "front" else "后减"
        if not common:
            raise ValueError(f"{label}没有两电两速8点齐全的产品，无法生成报告。")
        side = out / position
        source = side / "source"
        report = side / "report"
        source.mkdir(parents=True)
        report.mkdir(parents=True)
        for current in CURRENTS:
            write_tsv(source / f"{current}.tsv", position, current, [item for item in by_current[current] if item["serial"] in common])
        step(f"{label} TSV 已写出")
        args = [python, str(ENGINE / "build_report.py"), "--position", position,
                "--source-003", str(source / "0.03A.tsv"), "--source-11", str(source / "1.1A.tsv"),
                "--source-19", str(source / "1.9A.tsv"), "--output-dir", str(report)]
        # Build HTML + reviewed.json once. Do not rebuild just to base64-embed the xlsx;
        # enhance_report already wires /api/export-filtered download buttons.
        run_command(args)
        count = len(common)
        html_name = f"{batch}批次_{label}_{count}只_阻尼力分析_基础.html"
        generated_html = next(report.glob("*阻尼力批次分析.html"))
        generated_html.replace(report / html_name)
        base_html = report / html_name
        standard_html = report / f"{batch}批次_{label}_{count}只_基础.html"
        tune_html = report / f"{batch}批次_{label}_{count}只_调教版_基础.html"
        standard_html.write_bytes(base_html.read_bytes())
        tune_html.write_bytes(base_html.read_bytes())
        enhance_report(standard_html, run_id, position, "standard", device_rows[position], retest_rows[position])
        enhance_report(tune_html, run_id, position, "tune", device_rows[position], retest_rows[position])
        base_html.unlink(missing_ok=True)
        step(f"{label} 报告已生成")
        excel_name = f"{batch}批次_{label}_{count}只_报告采用数据.xlsx"
        excel_path = report / excel_name
        build_download_workbook(report / "reviewed.json", excel_path)
        step(f"{label} Excel 已写出")
        generated[position] = {"standard": standard_html, "tune": tune_html, "data": report / "reviewed.json", "count": count, "excel": excel_path}

    reports = []
    # 三.4: do not keep empty dedicated analysis templates for a missing 前减/后减.
    data_only = out / "_empty_side"
    for missing in ("front", "rear"):
        if missing in generated:
            continue
        data_only.mkdir(exist_ok=True)
        stub_data = data_only / f"{missing}_empty.json"
        stub_data.write_text(json.dumps(empty_side_payload(missing), ensure_ascii=False), encoding="utf-8")
        generated[missing] = {
            "standard": None,
            "tune": None,
            "data": stub_data,
            "count": 0,
            "excel": None,
        }

    front_data = json.loads(generated["front"]["data"].read_text(encoding="utf-8"))
    rear_data = json.loads(generated["rear"]["data"].read_text(encoding="utf-8"))
    meta = batch_meta_from_products(front_data, rear_data, device_rows, retest_rows)
    meta["unitTimes"] = build_unit_times(selected, report_selected)
    meta["hasFront"] = bool(generated.get("front", {}).get("count"))
    meta["hasRear"] = bool(generated.get("rear", {}).get("count"))
    meta["hasSiqi"] = any(selection_family(item) == "siqi" for item in selected)
    meta["hasLine"] = any(selection_family(item) == "line" for item in selected)
    meta["lineVsSiqi"] = line_siqi_comparison(selected)
    meta["retest"] = build_product_retest_display(records)
    meta["lineFirstPolicy"] = summarize_line_first_policy(records)
    duplicate_summary = build_duplicate_summary(records)
    label_findings = build_current_label_findings(records, session.get("rejected") or [])
    unit_attrs = {}
    for rec in records:
        serial = rec.get("serial") or ""
        if not serial:
            continue
        entry = unit_attrs.setdefault(serial, {"side": serial_side(serial) or "", "station": ""})
        if not entry.get("side"):
            entry["side"] = serial_side(serial) or ""
        if device_family(rec.get("sourceDevice")) == "line" and rec.get("sourceDevice") and not entry.get("station"):
            entry["station"] = canonical_device_name(rec.get("sourceDevice") or "") or rec.get("sourceDevice") or ""
    duplicate_serials = [
        {"serial": item["serial"], "reason": "产线 RFID 内部重复，已按产线会话规则选用"}
        for item in meta["lineFirstPolicy"]["details"]
    ]
    selected_keys = {row["key"] for row in report_selected}
    advice_rows, advice_tables = build_advice_measurements(records, selected_keys)
    meta["adviceMeasurements"] = advice_rows
    meta["adviceBandTables"] = advice_tables
    meta["unitAttrs"] = unit_attrs
    meta["quality"] = {
        "validity": session.get("validity") or {},
        "duplicates": {
            key: {
                field: block.get(field, 0)
                for field in ("dampers", "groups", "conflict", "same", "twoConflict", "fullConflict")
            }
            for key, block in duplicate_summary.items()
        },
        "selectionGroups": len(audit),
        "selectionCandidates": sum(len(item.get("candidates") or []) for item in audit),
        "forceAnomalies": list_force_anomalies(records),
        "labelFindings": {
            "unrecognized": label_findings.get("unrecognized") or [],
            "warnings": [
                {"serial": item.get("serial"), "kind": item.get("kind"), "currents": [current for key, current in item.get("segments", []) if key in selected_keys]}
                for item in (label_findings.get("warnings") or [])
            ],
        },
        "duplicateSerials": duplicate_serials,
    }
    meta_path = out / "report_meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    timed = [item for item in records if item.get("measuredSort") and item.get("measuredSort") != datetime.min.isoformat()]
    if start_text or end_text:
        title_time = f"{(start_text or '最早').replace('T', ' ')} 至 {(end_text or '最新').replace('T', ' ')}"
    elif timed:
        stamps = sorted(datetime.fromisoformat(item["measuredSort"]) for item in timed)
        title_time = f"{stamps[0].strftime('%Y-%m-%d %H:%M')} 至 {stamps[-1].strftime('%Y-%m-%d %H:%M')}"
    else:
        title_time = f"{batch}批次"
    base_title = f"{title_time} 产品阻尼力分析（前减 {generated['front']['count']} 只，后减 {generated['rear']['count']} 只）"
    note = " · 无时间记录已纳入" if has_unknown_time else ""
    standard_subtitle = note.lstrip(" · ")
    tune_subtitle = f"调教版{note}"
    standard_path = out / safe_filename(
        f"{title_time} 产品阻尼力分析（前减{generated['front']['count']}只，后减{generated['rear']['count']}只）.html"
    )
    tune_path = out / safe_filename(
        f"{title_time} 产品阻尼力分析（前减{generated['front']['count']}只，后减{generated['rear']['count']}只）（调教版）.html"
    )
    cmd = [python, str(ENGINE / "package_report.py"),
           "--front-data", str(generated["front"]["data"]),
           "--rear-data", str(generated["rear"]["data"]),
           "--output", str(standard_path),
           "--variant", "standard",
           "--title", base_title,
           "--subtitle", standard_subtitle,
           "--meta-json", str(meta_path),
           "--tune-output", str(tune_path),
           "--tune-title", base_title + "（调教版）",
           "--tune-subtitle", tune_subtitle]
    if generated["front"].get("standard"):
        cmd.extend(["--front-html", str(generated["front"]["standard"])])
    if generated["rear"].get("standard"):
        cmd.extend(["--rear-html", str(generated["rear"]["standard"])])
    if generated["front"].get("tune"):
        cmd.extend(["--tune-front-html", str(generated["front"]["tune"])])
    if generated["rear"].get("tune"):
        cmd.extend(["--tune-rear-html", str(generated["rear"]["tune"])])
    run_command(cmd)
    step("常规报告与调教版已合并")
    reports.extend([standard_path, tune_path])

    RUN_CONTEXTS[run_id] = {
        "generated": generated,
        "selected": selected,
        "report_selected": report_selected,
        "batch": batch,
        "time_label": title_time,
        "output": out,
    }
    step("生成完成")

    def link(path):
        return "/batch_portable/runs/" + quote(path.relative_to(RUNS).as_posix(), safe="/")
    return {
        "runId": run_id, "reports": [{"name": path.stem, "url": link(path)} for path in reports],
        "files": [{"name": value["excel"].name, "url": link(value["excel"]), "path": str(value["excel"])} for value in generated.values() if value.get("excel")],
        "audit": {"name": "重复数据选用审计.json", "url": link(out / "重复数据选用审计.json")},
        "counts": {"front": generated.get("front", {}).get("count", 0), "rear": generated.get("rear", {}).get("count", 0)},
    }


def build_new_pass_export(payload):
    """Standard 数据整理 Excel of products that newly passed after 点击生效."""
    context = RUN_CONTEXTS.get(payload.get("runId"))
    position = payload.get("position")
    if not context or position not in context["generated"]:
        raise ValueError("报告下载会话已失效，请从本地应用重新生成报告。")
    serials = payload.get("serials") or []
    keys = {pair_serial_key(s) for s in serials if str(s or "").strip()}
    keys.discard("")
    if not keys:
        raise ValueError("当前没有因合格率变化而新增的合格产品，未生成 Excel。")
    preferred = context.get("report_selected")
    if not preferred:
        preferred = prefer_siqi_for_overall(context.get("selected") or [])
    rows = [
        row for row in preferred
        if row.get("position") == position and pair_serial_key(row.get("serial")) in keys
    ]
    if not rows:
        rows = [row for row in preferred if pair_serial_key(row.get("serial")) in keys]
    if not rows:
        raise ValueError("找不到这些新增合格产品的测量数据，未生成 Excel。")
    # 同一只只出择优后用于判定的那一次：每个序列号在每一档电流只保留一行。
    deduped = []
    seen = set()
    for row in rows:
        key = (pair_serial_key(row.get("serial")), row.get("current"))
        if not key[0] or key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    rows = deduped
    unique = list(dict.fromkeys(pair_serial_key(row.get("serial")) for row in rows if pair_serial_key(row.get("serial"))))
    label = "前减" if position == "front" else "后减"
    filename = safe_filename(f"{context['batch']}批次_{label}_{len(unique)}只_新增合格.xlsx")
    temp = context["output"] / "筛选下载"
    temp.mkdir(exist_ok=True)
    output = temp / filename
    header_info = {"batch_label": context.get("time_label") or context.get("batch") or ""}
    write_current_workbook(
        output,
        rows,
        {"reserve": False, "batch_label": header_info["batch_label"]},
        yield_change=payload.get("yieldChange") or {},
        header_info=header_info,
    )
    return output


def build_filtered_export(payload):
    context = RUN_CONTEXTS.get(payload.get("runId"))
    position = payload.get("position")
    if not context or position not in context["generated"]:
        raise ValueError("报告下载会话已失效，请从本地应用重新生成报告。")
    source = json.loads(context["generated"][position]["data"].read_text(encoding="utf-8"))
    mode = payload.get("mode") or {}
    tolerance = float(mode.get("tolerancePct") or 0)
    single50 = bool(mode.get("single50"))

    def decide(results):
        if any(item.get("decisionResult") == "no_standard" for item in results):
            return None
        failures = [item for item in results if item.get("decisionResult") in ("below", "above")]
        missing = any(item.get("decisionResult") == "missing" for item in results)
        return not missing and (not failures or (single50 and len(failures) == 1 and failures[0].get("decisionExcess", 10**9) <= 50))

    for product in source["products"]:
        for current in CURRENTS:
            for item in product["currents"][current]["results"]:
                value, lsl, usl = item.get("value"), item.get("lsl"), item.get("usl")
                if lsl is None or usl is None:
                    item["decisionResult"], item["decisionExcess"] = "no_standard", None
                    continue
                pct = tolerance / 100
                min_mag, max_mag = min(abs(lsl), abs(usl)), max(abs(lsl), abs(usl))
                new_min, new_max = min_mag * (1 - pct), max_mag * (1 + pct)
                if usl <= 0:
                    relaxed_lsl, relaxed_usl = -new_max, -new_min
                elif lsl >= 0:
                    relaxed_lsl, relaxed_usl = new_min, new_max
                else:
                    relaxed_lsl, relaxed_usl = lsl * (1 + pct), usl * (1 + pct)
                if value is None:
                    result, decision_excess = "missing", None
                else:
                    side = out_side(value, relaxed_lsl, relaxed_usl)
                    if side == "high":
                        result, decision_excess = "above", excess(value, relaxed_lsl, relaxed_usl)
                    elif side == "low":
                        result, decision_excess = "below", excess(value, relaxed_lsl, relaxed_usl)
                    elif side == "in":
                        result, decision_excess = "pass", 0
                    else:
                        result, decision_excess = "missing", None
                item["decisionResult"], item["decisionExcess"] = result, decision_excess
            product["currents"][current]["pass"] = decide(product["currents"][current]["results"])
        two = [item for current in ("0.03A", "1.9A") for item in product["currents"][current]["results"] if item["speed"] in (0.131, 0.524)]
        product["twoCurrentTwoSpeedPass"] = decide(two)
        product["twoCurrentFullSpeedPass"] = decide([item for current in ("0.03A", "1.9A") for item in product["currents"][current]["results"]])
        product["fullCurrentFullSpeedPass"] = decide([item for current in CURRENTS for item in product["currents"][current]["results"]])
    filter_name = payload.get("filter", "all")
    predicates = {
        "all": lambda p: True, "two-pass": lambda p: p["twoCurrentTwoSpeedPass"] is True, "two-fail": lambda p: p["twoCurrentTwoSpeedPass"] is False,
        "two-full-pass": lambda p: p["twoCurrentFullSpeedPass"] is True, "two-full-fail": lambda p: p["twoCurrentFullSpeedPass"] is False,
        "full-pass": lambda p: p["fullCurrentFullSpeedPass"] is True, "full-fail": lambda p: p["fullCurrentFullSpeedPass"] is False,
    }
    source["products"] = [product for product in source["products"] if predicates.get(filter_name, predicates["all"])(product)]
    if not source["products"]:
        raise ValueError("当前筛选条件下没有产品，未生成 Excel。")
    source["scope"]["productCount"] = len(source["products"])
    source["scope"]["expectedDampingPoints"] = len(source["products"]) * 36
    label = "前减" if position == "front" else "后减"
    mode_label = "单点超差50N以内" if single50 else (f"公差带宽加{tolerance:g}%" if tolerance else "原公差")
    filter_labels = {"all": "全部产品", "two-pass": "两电两速合格", "two-fail": "两电两速不合格",
                     "two-full-pass": "两电全速合格", "two-full-fail": "两电全速不合格",
                     "full-pass": "全电全速合格", "full-fail": "全电全速不合格"}
    filename = safe_filename(f"{context['batch']}批次_{label}_{len(source['products'])}只_{mode_label}_{filter_labels.get(filter_name, '筛选数据')}.xlsx")
    temp = context["output"] / "筛选下载"
    temp.mkdir(exist_ok=True)
    reviewed = temp / (uuid.uuid4().hex + ".json")
    output = temp / filename
    reviewed.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    build_download_workbook(reviewed, output)
    reviewed.unlink(missing_ok=True)
    return output



def project_name(row):
    hit = matched_drawing(row.get("serial", ""))
    return (hit[0].get("projectName") or hit[0]["name"]) if hit else "未识别项目"


def confirmed_scope(session, payload):
    rows = session.get("records", [])
    options = {project_name(row) for row in rows}
    if len(options) < 2:
        return session
    selected = payload.get("projects")
    if not isinstance(selected, list) or not selected or not set(selected) <= options:
        raise ValueError("请确认本次生成的产品项目。")
    return {**session, "records": [row for row in rows if project_name(row) in selected]}


def preview_payload(session_id, session, rejected=None):
    records = session.get("records") or []
    rejected = rejected if rejected is not None else session.get("rejected") or []
    positions = defaultdict(set)
    for item in records:
        positions[item["position"]].add(item["serial"])
    return {
        "sessionId": session_id,
        "projects": sorted({project_name(r) for r in records}),
        "files": [public_file(item) for item in session.get("files") or []],
        "rows": len(records),
        "frontProducts": len(positions["front"]),
        "rearProducts": len(positions["rear"]),
        "devices": sorted({canonical_device_name(item["sourceDevice"]) or item["sourceDevice"] for item in records}),
        "duplicates": duplicate_preview(records) if records else [],
        "duplicateSummary": build_duplicate_summary(records),
        "rejected": rejected[:50],
        "validity": attach_line_policy_note(session.get("validity") or build_validity_report(session.get("paths") or [], records, rejected), records),
        "batches": build_batch_options(records) if records else [],
        "filterMeta": build_filter_meta(records) if records else [],
    }


def rebuild_session_records(session):
    paths = []
    for item in session.get("files") or []:
        stored = Path(item["stored"]) if item.get("stored") else None
        if not stored or not stored.is_file():
            continue
        device = item.get("device") or device_from_source(item.get("relativePath"), item.get("name"))
        item["device"] = canonical_device_name(device) if device else device
        paths.append((stored, device, item["name"]))
    session["paths"] = paths
    if not paths:
        session["records"] = []
        session["rejected"] = []
        session["validity"] = attach_line_policy_note(build_validity_report([], [], []), [])
        return [], []
    records, rejected = read_inputs(paths)
    session["records"] = records
    session["rejected"] = rejected
    session["validity"] = attach_line_policy_note(build_validity_report(paths, records, rejected), records)
    return records, rejected


def write_session_payload(upload_dir: Path, index: int, name: str, payload: bytes) -> Path:
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe = Path(name).name
    target = upload_dir / f"{index:03d}_{safe}"
    while target.exists():
        index += 1
        target = upload_dir / f"{index:03d}_{safe}"
    target.write_bytes(payload)
    return target


def incoming_from_upload(fields, files):
    metadata = json.loads(fields.get("fileMeta", "[]") or "[]")
    incoming = []
    for index, (name, payload) in enumerate(files):
        if not allowed_name(name):
            continue
        relative = str(metadata[index].get("relativePath", name)) if index < len(metadata) else name
        incoming.append({
            "name": Path(name).name,
            "relativePath": normalize_relpath(relative, name),
            "size": len(payload),
            "payload": payload,
            "device": device_from_source(relative, name),
        })
    return incoming


def ingest_session_uploads(fields, files):
    """Create or append to a preview session. Existing files are kept unless replaced by dedupe."""
    incoming = incoming_from_upload(fields, files)
    session_id = str(fields.get("sessionId") or "").strip()
    session = SESSIONS.get(session_id) if session_id else None
    if session is None:
        session_id = uuid.uuid4().hex
        upload_dir = RUNS / "uploads" / session_id
        upload_dir.mkdir(parents=True, exist_ok=True)
        session = {"records": [], "paths": [], "files": [], "uploadDir": str(upload_dir), "rejected": []}
        SESSIONS[session_id] = session
    else:
        upload_dir = Path(session.get("uploadDir") or (RUNS / "uploads" / session_id))
        upload_dir.mkdir(parents=True, exist_ok=True)
        session["uploadDir"] = str(upload_dir)

    if not incoming and not (session.get("files") or []):
        return session_id, session, "empty"

    existing = [dict(item) for item in session.get("files") or []]
    merged, mutations = merge_file_entries(existing, incoming)
    store_index = next_store_index(existing)
    for mutation in mutations:
        action = mutation["action"]
        entry = merged[mutation["index"]] if action != "skip" else mutation["entry"]
        if action == "skip":
            continue
        payload = mutation["entry"].get("payload")
        if payload is None:
            continue
        if action == "replace":
            previous = mutation.get("previous") or {}
            old_path = Path(previous["stored"]) if previous.get("stored") else None
            if old_path and old_path.is_file():
                try:
                    old_path.unlink()
                except OSError:
                    pass
        stored = write_session_payload(upload_dir, store_index, entry["name"], payload)
        store_index += 1
        entry["stored"] = str(stored)
        entry.pop("payload", None)
        merged[mutation["index"]] = entry
    # drop any leftover payload keys from skipped incoming copies
    for item in merged:
        item.pop("payload", None)
    session["files"] = merged
    rebuild_session_records(session)
    return session_id, session, "ok"


def ingest_session_from_paths(payload):
    """Ingest files by filesystem path so Python reads bytes directly from disk."""
    session_id = str((payload or {}).get("sessionId") or "").strip()
    incoming = []
    for item in (payload or {}).get("files") or []:
        raw_path = str(item.get("path") or "").strip()
        path = Path(raw_path)
        if not raw_path or not path.is_file() or not allowed_name(path.name):
            continue
        name = Path(item.get("name") or path.name).name
        relative = normalize_relpath(item.get("relativePath") or name, name)
        data = path.read_bytes()
        incoming.append({
            "name": name,
            "relativePath": relative,
            "size": len(data),
            "payload": data,
            "device": device_from_source(relative, name),
        })
    session = SESSIONS.get(session_id) if session_id else None
    if session is None:
        session_id = uuid.uuid4().hex
        upload_dir = RUNS / "uploads" / session_id
        upload_dir.mkdir(parents=True, exist_ok=True)
        session = {"records": [], "paths": [], "files": [], "uploadDir": str(upload_dir), "rejected": []}
        SESSIONS[session_id] = session
    else:
        upload_dir = Path(session.get("uploadDir") or (RUNS / "uploads" / session_id))
        upload_dir.mkdir(parents=True, exist_ok=True)
        session["uploadDir"] = str(upload_dir)
    if not incoming and not (session.get("files") or []):
        return session_id, session, "empty"
    existing = [dict(item) for item in session.get("files") or []]
    merged, mutations = merge_file_entries(existing, incoming)
    store_index = next_store_index(existing)
    for mutation in mutations:
        action = mutation["action"]
        entry = merged[mutation["index"]] if action != "skip" else mutation["entry"]
        if action == "skip":
            continue
        file_payload = mutation["entry"].get("payload")
        if file_payload is None:
            continue
        if action == "replace":
            previous = mutation.get("previous") or {}
            old_path = Path(previous["stored"]) if previous.get("stored") else None
            if old_path and old_path.is_file():
                try:
                    old_path.unlink()
                except OSError:
                    pass
        stored = write_session_payload(upload_dir, store_index, entry["name"], file_payload)
        store_index += 1
        entry["stored"] = str(stored)
        entry.pop("payload", None)
        merged[mutation["index"]] = entry
    for item in merged:
        item.pop("payload", None)
    session["files"] = merged
    rebuild_session_records(session)
    return session_id, session, "ok"


def clear_session(session_id: str) -> bool:
    session = SESSIONS.pop(session_id, None)
    if not session:
        return False
    upload_dir = Path(session.get("uploadDir") or (RUNS / "uploads" / session_id))
    if upload_dir.is_dir() and RUNS.resolve() in upload_dir.resolve().parents:
        for child in upload_dir.glob("*"):
            try:
                child.unlink()
            except OSError:
                pass
        try:
            upload_dir.rmdir()
        except OSError:
            pass
    return True


def remove_session_file(session_id: str, payload: dict):
    session = SESSIONS.get(session_id)
    if not session:
        return None, None
    remaining, removed = remove_file_entry(
        session.get("files") or [],
        key=payload.get("key"),
        relative_path=payload.get("relativePath"),
        name=payload.get("name"),
        size=payload.get("size"),
    )
    if removed is None:
        return session, None
    stored = Path(removed["stored"]) if removed.get("stored") else None
    if stored and stored.is_file():
        try:
            stored.unlink()
        except OSError:
            pass
    session["files"] = remaining
    rebuild_session_records(session)
    return session, removed


class Handler(BaseHTTPRequestHandler):
    server_version = "DamperBatchLocal/1.0"

    def do_GET(self):
        parsed = urlparse(self.path)
        if self.path.startswith("/api/organized-download?") or self.path.startswith("/api/organized-location?"):
            path = parse_qs(urlparse(self.path).query).get("path", [""])[0]
            target = Path(path)
            if any(path in session.get("organizedPaths", ()) for session in SESSIONS.values()) and target.is_file():
                self.send_file(target, "application/octet-stream", target.name)
            else:
                self.send_error(404)
            return

        if parsed.path == "/api/png-download":
            export_id = parse_qs(parsed.query).get("id", [""])[0]
            exported = PNG_EXPORTS.pop(str(export_id), None)
            if exported is None:
                return self.send_error(404)
            data, name = exported
            return self.send_bytes(data, "image/png", name)

        if parsed.path in ("/", "/index.html"):
            path = WEB / "index.html"
            catalog = public_catalog()
            specs_script = (
                "<script>window.DAMPER_SPECS="
                + json.dumps(catalog["legacySpecs"], ensure_ascii=False).replace("</", "<\\/")
                + ";window.DAMPER_CATALOG="
                + json.dumps(catalog, ensure_ascii=False).replace("</", "<\\/")
                + ";</script>"
            )
            html = path.read_text(encoding="utf-8")
            html = inject_home_version(html)
            if "</head>" in html:
                html = html.replace("</head>", specs_script + "</head>", 1)
            else:
                html = html.replace("<body>", "<body>" + specs_script, 1)
            data = html.replace("</body>", APP_TIME_UI + "</body>", 1).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            return
        if parsed.path in ("/config", "/config.html"):
            path = WEB / "config.html"
            if not path.is_file():
                return self.send_error(404)
            html = inject_home_version(path.read_text(encoding="utf-8"))
            data = html.encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            return
        if parsed.path == "/api/organize-default":
            query = parse_qs(urlparse(self.path).query)
            session_id = (query.get("sessionId") or [""])[0]
            session = SESSIONS.get(str(session_id or "").strip())
            return json_response(self, {"path": str(default_organize_path(session=session))})
        if parsed.path == "/api/products":
            return json_response(self, public_catalog())
        if parsed.path.startswith("/api/spec-template"):
            query = parse_qs(urlparse(self.path).query)
            pid = (query.get("productId") or [None])[0]
            product = get_product(pid) if pid else None
            data = build_spec_template_bytes(product)
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", "attachment; filename=product-specs-template.xlsx")
            self.end_headers()
            self.wfile.write(data)
            return
        if parsed.path.startswith("/assets/"):
            target = (ROOT / unquote(parsed.path.lstrip("/"))).resolve()
            if ROOT.resolve() not in target.parents or not target.is_file():
                return self.send_error(404)
            ctype = {".png": "image/png", ".ico": "image/x-icon", ".svg": "image/svg+xml"}.get(target.suffix.lower(), "application/octet-stream")
            return self.send_file(target, ctype)
        if parsed.path.startswith("/runs/"):
            target = (RUNS / unquote(parsed.path.removeprefix("/runs/"))).resolve()
            if RUNS.resolve() not in target.parents or not target.is_file():
                return self.send_error(404)
            return self.send_file(
                target,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                if target.suffix.lower() == ".xlsx"
                else "text/html; charset=utf-8",
                target.name if target.suffix.lower() == ".xlsx" else None,
            )
        self.send_error(404)

    def send_file(self, path, content_type, download_name=None):
        if not path.is_file():
            return self.send_error(404)
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if download_name:
            safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(download_name)).strip("._") or "download"
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{safe_name}"; filename*=UTF-8\'\'{quote(str(download_name), safe="")}',
            )
        self.end_headers()
        self.wfile.write(data)

    def send_bytes(self, data, content_type, download_name):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(download_name)).strip("._") or "image.png"
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{safe_name}"; filename*=UTF-8\'\'{quote(str(download_name), safe="")}',
        )
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        try:
            if self.path == "/api/preview":
                fields, files = parse_multipart(self)
                session_id, session, status = ingest_session_uploads(fields, files)
                if status == "empty":
                    return json_response(self, {"error": "请至少选择一个 Excel 或 TXT 文件。"}, 400)
                if not session.get("records"):
                    payload = preview_payload(session_id, session)
                    payload["error"] = "未在文件中识别到 SettingNo 原始数据或产线示工机导出表。"
                    return json_response(self, payload, 400)
                return json_response(self, preview_payload(session_id, session))
            if self.path == "/api/png-export":
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 8 or length > 12 * 1024 * 1024:
                    return json_response(self, {"error": "PNG 数据大小无效。"}, 400)
                data = self.rfile.read(length)
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    return json_response(self, {"error": "仅支持有效 PNG 图片。"}, 400)
                name = "阻尼力曲线.png"
                try:
                    raw_name = self.headers.get("X-File-Name-B64", "")
                    if raw_name:
                        decoded = base64.b64decode(raw_name, validate=True).decode("utf-8")
                        if decoded:
                            name = safe_filename(Path(decoded).name)
                except (ValueError, UnicodeError):
                    pass
                export_id = uuid.uuid4().hex
                PNG_EXPORTS[export_id] = (data, name)
                return json_response(self, {
                    "url": "/batch_portable/api/png-download?id=" + quote(export_id),
                })
            if self.path == "/api/preview-paths":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                session_id, session, status = ingest_session_from_paths(payload)
                if status == "empty":
                    return json_response(self, {"error": "请选择 Excel 或 TXT 文件。"}, 400)
                if not session.get("records"):
                    return json_response(self, {"error": "未在文件中识别到 SettingNo 原始数据或产线示工机导出表。", **preview_payload(session_id, session)}, 400)
                return json_response(self, preview_payload(session_id, session))
            if self.path == "/api/session/clear":

                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                session_id = str(payload.get("sessionId") or "").strip()
                clear_session(session_id)
                return json_response(self, {"ok": True, "sessionId": "", "files": []})
            if self.path == "/api/session/remove":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                session_id = str(payload.get("sessionId") or "").strip()
                session, removed = remove_session_file(session_id, payload)
                if session is None:
                    return json_response(self, {"error": "数据会话已失效，请重新添加文件后读取。", "files": []}, 400)
                if removed is None:
                    return json_response(self, {"error": "未找到要删除的文件。", **preview_payload(session_id, session)}, 400)
                if not session.get("files"):
                    clear_session(session_id)
                    return json_response(self, {"ok": True, "sessionId": "", "files": [], "rows": 0, "frontProducts": 0, "rearProducts": 0, "devices": [], "duplicates": [], "duplicateSummary": build_duplicate_summary([]), "rejected": [], "batches": [], "filterMeta": []})
                if not session.get("records"):
                    return json_response(self, {"error": "未在剩余文件中识别到 SettingNo 原始数据或产线示工机导出表。", **preview_payload(session_id, session)}, 400)
                return json_response(self, preview_payload(session_id, session))
            if self.path == "/api/generate":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                session = SESSIONS.get(payload.get("sessionId"))
                if not session:
                    return json_response(self, {"error": "数据会话已失效，请重新读取 Excel。"}, 400)
                result = generate(confirmed_scope(session, payload), payload.get("rule", "closest"), payload.get("manual", {}), payload.get("startAt", ""), payload.get("endAt", ""), payload.get("batches") or [])
                return json_response(self, result)
            if self.path == "/api/organize-default":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}") if length else {}
                session = SESSIONS.get(str((payload or {}).get("sessionId") or "").strip())
                return json_response(self, {"path": str(default_organize_path(session=session))})
            if self.path == "/api/organize":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                session = SESSIONS.get(payload.get("sessionId"))
                if not session:
                    return json_response(self, {"error": "数据会话已失效，请重新读取并检查数据。"}, 400)
                try:
                    result = organize_label_workbook(confirmed_scope(session, payload), payload.get("outputPath") or "", False)
                except Exception as exc:
                    return json_response(self, {"error": humanize_exception(exc)}, 400)
                session.setdefault("organizedPaths", set()).update(result["paths"])
                return json_response(self, result)
            if self.path == "/api/products":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                saved = upsert_product(payload)
                reload_specs()
                return json_response(self, {"product": saved, "catalog": public_catalog()})
            if self.path.startswith("/api/products/"):
                product_id = unquote(self.path.removeprefix("/api/products/").strip("/"))
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}") if length else {}
                action = payload.get("action")
                if action == "delete":
                    catalog = delete_product(product_id)
                    reload_specs()
                    return json_response(self, {"catalog": public_catalog()})
                if action == "activate":
                    set_active_product(product_id)
                    reload_specs()
                    return json_response(self, {"catalog": public_catalog()})
                if action == "reset" and product_id == "xiaomi":
                    reset_xiaomi()
                    reload_specs()
                    return json_response(self, {"catalog": public_catalog()})
                payload["id"] = product_id
                saved = upsert_product(payload)
                reload_specs()
                return json_response(self, {"product": saved, "catalog": public_catalog()})
            if self.path == "/api/import-specs":
                fields, files = parse_multipart(self)
                if not files:
                    return json_response(self, {"error": "请选择规格 Excel 文件。"}, 400)
                name, payload = files[0]
                imported = import_specs_from_workbook(payload, product_name=fields.get("name") or None)
                if fields.get("save") == "1":
                    saved = upsert_product(imported)
                    reload_specs()
                    return json_response(self, {"product": saved, "catalog": public_catalog(), "saved": True})
                return json_response(self, {"product": imported, "saved": False})
            if self.path == "/api/parse-serials":
                fields, files = parse_multipart(self)
                serials = parse_serial_list(fields.get("text") or "")
                if files:
                    name, payload = files[0]
                    suffix = Path(name).suffix.lower()
                    if suffix in (".xlsx", ".xlsm"):
                        workbook = openpyxl.load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
                        try:
                            sheet = workbook[workbook.sheetnames[0]]
                            rows = list(sheet.iter_rows(values_only=True))
                        finally:
                            workbook.close()
                        serials.extend(first_column_values(rows))
                    else:
                        raw = payload
                        text_value = None
                        for encoding in ("utf-8-sig", "gb18030"):
                            try:
                                text_value = raw.decode(encoding)
                                break
                            except UnicodeDecodeError:
                                pass
                        if text_value is None:
                            text_value = raw.decode("gb18030", errors="replace")
                        serials.extend(parse_serial_list(text_value))
                # de-dupe preserving order
                seen, out = set(), []
                for item in serials:
                    key = item.upper()
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append(item)
                if not out:
                    return json_response(self, {"error": "没有识别到序列号。", "serials": []}, 400)
                return json_response(self, {"serials": out})
            if self.path == "/api/export-filtered":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                output = build_filtered_export(payload)
                data = output.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Download-Name", quote(output.name))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path == "/api/export-new-pass":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                output = build_new_pass_export(payload)
                data = output.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Download-Name", quote(output.name))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_error(404)
        except Exception as exc:
            json_response(self, {"error": humanize_exception(exc)}, 500)

    def log_message(self, fmt, *args):
        try:
            safe_print("[本地应用]", fmt % args)
        except Exception:
            pass


def runtime_dir() -> Path:
    path = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "damper-batch-app"
    path.mkdir(parents=True, exist_ok=True)
    return path


def desktop_log_path() -> Path:
    return runtime_dir() / "desktop.log"


def runtime_info_path() -> Path:
    return runtime_dir() / "runtime.json"


def write_desktop_log(message: str) -> None:
    line = datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " " + message + "\n"
    try:
        path = desktop_log_path()
        path.write_text(line, encoding="utf-8")
    except Exception:
        pass
    safe_print(message)


def show_startup_error(message: str) -> None:
    write_desktop_log(message)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, APP_NAME, 0x10)
            return
        except Exception:
            pass
    try:
        sys.stderr.write(message + "\n")
        sys.stderr.flush()
    except Exception:
        pass


def is_blocked_python(path) -> bool:
    """Do not use Workbuddy / Codex interpreters as the app runtime."""
    text = str(path or "").replace("/", "\\").lower()
    return "workbuddy" in text or "\\codex\\" in text or text.endswith("\\codex") or "\\.codex" in text


def _port_has_listener(host: str, port: int) -> bool:
    """True when something already accepts connections on host:port.

    Needed on Windows: SO_REUSEADDR can let a second bind succeed on a
    port that is already in listen state.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(0.4)
    try:
        return probe.connect_ex((host, int(port))) == 0
    except OSError:
        return False
    finally:
        probe.close()


class _LocalHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False


def start_local_server(preferred_port=None):
    """Bind 127.0.0.1 on a free port. Never require 8768.

    If a preferred port is busy, fall back to an ephemeral port instead of
    exiting or reusing the occupied socket.
    """
    host = "127.0.0.1"
    candidates = []
    if preferred_port not in (None, "", 0, "0"):
        try:
            candidates.append(int(preferred_port))
        except (TypeError, ValueError):
            pass
    env = os.environ.get("DAMPER_APP_PORT", "").strip()
    if env and env not in {"0"}:
        try:
            port = int(env)
            if port not in candidates:
                candidates.append(port)
        except ValueError:
            pass
    last_error = None
    server = None
    for port in candidates:
        if _port_has_listener(host, port):
            last_error = OSError("port %s already in use" % port)
            continue
        try:
            server = _LocalHTTPServer((host, port), Handler)
            break
        except OSError as exc:
            last_error = exc
            server = None
    if server is None:
        try:
            server = _LocalHTTPServer((host, 0), Handler)
        except OSError as exc:
            raise RuntimeError("无法在 127.0.0.1 上绑定本地端口（%s）" % (last_error or exc)) from exc
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def local_app_url(server, path="/") -> str:
    port = server.server_address[1]
    suffix = path if str(path).startswith("/") else "/" + str(path)
    return f"http://127.0.0.1:{port}{suffix}"


def write_runtime_info(server) -> None:
    payload = {
        "pid": os.getpid(),
        "host": "127.0.0.1",
        "port": server.server_address[1],
        "url": local_app_url(server),
    }
    try:
        runtime_info_path().write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def window_title() -> str:
    label = app_version_label()
    return f"{APP_NAME}  {label}" if label else APP_NAME


def open_desktop_window(url: str) -> None:
    try:
        import webview
    except Exception as exc:
        raise RuntimeError(
            "无法打开程序窗口：还没有安装 pywebview（%s）。请在本目录 .venv 中安装 requirements.txt。" % exc
        ) from exc
    webview.create_window(window_title(), url, width=1280, height=860, min_size=(960, 640), js_api=DesktopApi())
    smoke = str(os.environ.get("DAMPER_APP_SMOKE") or "").strip() in {"1", "true", "yes"}
    if smoke:
        def _smoke_close():
            time.sleep(2.5)
            try:
                for window in webview.windows:
                    window.destroy()
            except Exception:
                os._exit(0)
        threading.Thread(target=_smoke_close, daemon=True).start()
    webview.start()


def shutdown_server(server) -> None:
    if not server:
        return
    try:
        server.shutdown()
    except Exception:
        pass
    try:
        server.server_close()
    except Exception:
        pass


def run_desktop() -> int:
    """Open a native window wrapping the existing UI. Closing the window exits."""
    configure_windows_console()
    try:
        os.chdir(ROOT)
    except Exception:
        pass
    RUNS.mkdir(parents=True, exist_ok=True)
    reload_specs()
    try:
        server = start_local_server()
    except Exception as exc:
        show_startup_error(str(exc))
        return 1
    write_runtime_info(server)
    write_desktop_log("本地服务已在 %s 启动（仅本机，不必在浏览器打开）" % local_app_url(server))
    start_url = local_app_url(server)
    smoke = str(os.environ.get("DAMPER_APP_SMOKE") or "").strip().lower() in {"1", "true", "yes"}
    skip_startup = smoke or str(os.environ.get("DAMPER_SKIP_STARTUP") or "").strip().lower() in {"1", "true", "yes"}
    if sys.platform == "win32" and not skip_startup:
        try:
            from product_config_dialog import run_startup_dialog
            if run_startup_dialog() == "config":
                start_url = start_url.rstrip("/") + "/config"
        except Exception:
            pass
    try:
        open_desktop_window(start_url)
    except Exception as exc:
        shutdown_server(server)
        show_startup_error(str(exc))
        return 1
    shutdown_server(server)
    write_desktop_log("程序窗口已关闭，应用退出。")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        safe_print(APP_NAME + "：默认打开程序窗口。可选 --server 仅启动本机服务（不打开系统浏览器）。")
        return 0
    if "--server" in argv or "--no-window" in argv:
        configure_windows_console()
        RUNS.mkdir(parents=True, exist_ok=True)
        reload_specs()
        try:
            server = start_local_server()
        except Exception as exc:
            show_startup_error(str(exc))
            return 1
        write_runtime_info(server)
        safe_print("本机服务已启动：%s（不会自动打开浏览器）" % local_app_url(server))
        safe_print("关闭本窗口或按 Ctrl+C 退出。")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            safe_print("正在退出。")
            shutdown_server(server)
            return 0
    return run_desktop()


if __name__ == "__main__":
    sys.exit(main())
