from __future__ import annotations

import http.client
import importlib.util
import sys
import threading
from pathlib import Path
from urllib.parse import quote

from flask import Response, request


ROOT = Path(__file__).resolve().parent / "damping_batch"
_server = None
_server_lock = threading.Lock()
_module_name = "_integrated_damping_batch_app"


def _load_analyzer_module():
    existing = sys.modules.get(_module_name)
    if existing is not None:
        return existing

    module_path = ROOT / "app.py"
    if not module_path.is_file():
        raise RuntimeError(f"阻尼力数据分析模块缺少入口文件：{module_path}")

    spec = importlib.util.spec_from_file_location(_module_name, module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载阻尼力数据分析模块。")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_module_name, None)
        raise
    return module


def ensure_analyzer_server():
    global _server
    if _server is not None:
        return _server
    with _server_lock:
        if _server is None:
            (ROOT / "生成结果").mkdir(parents=True, exist_ok=True)
            (ROOT / "标签数据库").mkdir(parents=True, exist_ok=True)
            module = _load_analyzer_module()
            module.reload_specs()
            _server = module.start_local_server()
    return _server


_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


def proxy_analyzer_request(subpath: str = "") -> Response:
    server = ensure_analyzer_server()
    port = int(server.server_address[1])
    backend_path = "/" + quote(str(subpath or "").lstrip("/"), safe="/")
    if request.query_string:
        backend_path += "?" + request.query_string.decode("ascii", errors="strict")

    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in _HOP_HEADERS | {"host", "content-length", "accept-encoding"}
    }
    body = request.get_data(cache=False)
    if body:
        headers["Content-Length"] = str(len(body))

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
    try:
        connection.request(request.method, backend_path, body=body or None, headers=headers)
        upstream = connection.getresponse()
        data = upstream.read()
        response = Response(data, status=upstream.status)
        for key, value in upstream.getheaders():
            if key.lower() not in _HOP_HEADERS | {"content-length"}:
                response.headers[key] = value
        return response
    finally:
        connection.close()
