"""A2A 0.3 JSON-RPC client. Endpoints are administrator-selected and allowlisted."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .query import WorkspaceError


def endpoint(url):
    if not isinstance(url, str) or len(url) > 2000:
        raise WorkspaceError("A2A URL 无效。")
    parsed = urllib.parse.urlsplit(url)
    if parsed.username or parsed.password or parsed.fragment or parsed.query or not parsed.hostname:
        raise WorkspaceError("A2A URL 不可包含凭据、查询串或片段。")
    schemes = ("https", "http") if os.environ.get("MES_A2A_ALLOW_HTTP") == "1" else ("https",)
    if parsed.scheme not in schemes:
        raise WorkspaceError("A2A 要求 HTTPS；受控内网 HTTP 需由部署管理员显式启用。")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    allowed = os.environ.get("MES_A2A_ALLOWED_ORIGINS", "").split(",")
    if origin not in [v.strip().rstrip("/") for v in allowed]:
        raise WorkspaceError("A2A 来源不在 MES_A2A_ALLOWED_ORIGINS 白名单中。")
    return url


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def transport(url, payload=None):
    endpoint(url)
    token = os.environ.get("MES_A2A_TOKEN")
    if not token:
        raise WorkspaceError("请在服务器配置 MES_A2A_TOKEN；不会从前端传入或显示令牌。")
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, headers=headers, data=(
        json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    ))
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=60) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise WorkspaceError("Agent 响应超过 2 MiB，已拒绝。")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise WorkspaceError(f"A2A HTTP {exc.code}：请核对 Agent 地址和鉴权；未自动重试。") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WorkspaceError("A2A 网络错误或超时；远端任务可能仍在运行，请核对后再重试。") from exc
    except (ValueError, UnicodeError) as exc:
        raise WorkspaceError("A2A 返回非 JSON；本客户端使用 message/send，不使用 SSE。") from exc


def rpc(url, method, params):
    ident = uuid.uuid4().hex
    response = transport(url, {"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
    if not isinstance(response, dict) or response.get("id") != ident or response.get("jsonrpc") != "2.0":
        raise WorkspaceError("A2A JSON-RPC 响应信封或请求 ID 不匹配。")
    if "error" in response:
        raise WorkspaceError("A2A 返回协议错误，请检查 Agent 的 A2A 版本、鉴权和任务状态。")
    result = response.get("result")
    if not isinstance(result, dict):
        raise WorkspaceError("A2A 缺少有效 result。")
    return result


def send(url, text, context_id=None, task_id=None, file_parts=None):
    message = {"kind": "message", "role": "user", "messageId": uuid.uuid4().hex,
               "parts": [{"kind": "text", "text": text}, *(file_parts or [])]}
    if context_id:
        message["contextId"] = context_id
    if task_id:
        message["taskId"] = task_id
    return rpc(url, "message/send", {"message": message,
                                    "configuration": {"blocking": True, "acceptedOutputModes": ["text/plain", "application/json"]}})


def normalize(result):
    kind = result.get("kind")
    texts, proposals = [], []

    def parts(items):
        if not isinstance(items, list):
            raise WorkspaceError("A2A parts 格式无效。")
        for part in items:
            if not isinstance(part, dict):
                raise WorkspaceError("A2A part 格式无效。")
            if part.get("kind") == "text":
                text = part.get("text")
                if not isinstance(text, str):
                    raise WorkspaceError("A2A 文本格式无效。")
                texts.append(text)
                for match in re.finditer(r"```json\s*([\s\S]*?)```", text):
                    try:
                        candidate = json.loads(match[1])
                    except ValueError as exc:
                        raise WorkspaceError("Agent JSON 建议格式错误，未应用。") from exc
                    proposals.append(candidate)
            elif part.get("kind") == "data":
                proposals.append(part.get("data"))

    state = "completed"
    task_id = None
    if kind == "message":
        parts(result.get("parts", []))
    elif kind == "task":
        task_id = result.get("id")
        if not isinstance(task_id, str) or not 1 <= len(task_id) <= 512:
            raise WorkspaceError("A2A Task 缺少有效 ID。")
        state = result.get("status", {}).get("state")
        if state not in ("submitted", "working", "input-required", "auth-required", "completed", "failed", "canceled", "rejected"):
            raise WorkspaceError("Agent 任务状态无法识别。")
        status_message = result.get("status", {}).get("message")
        if status_message:
            parts(status_message.get("parts", []))
        for artifact in result.get("artifacts", []):
            parts(artifact.get("parts", []))
        if not texts and not proposals:
            for message in result.get("history", [])[-1:]:
                if message.get("role") == "agent":
                    parts(message.get("parts", []))
    else:
        raise WorkspaceError("A2A 未返回 Message 或 Task。")
    context = result.get("contextId")
    if context is not None and (not isinstance(context, str) or not 1 <= len(context) <= 512):
        raise WorkspaceError("A2A contextId 无效。")
    if state in ("failed", "canceled", "rejected", "auth-required"):
        raise WorkspaceError(f"Agent 任务状态为 {state}，未应用任何修改。")
    if state == "completed" and not texts and not proposals:
        raise WorkspaceError("Agent 完成但未返回内容。")
    return {"text": "\n".join(texts), "proposals": proposals, "state": state,
            "task_id": task_id, "context_id": result.get("contextId")}
