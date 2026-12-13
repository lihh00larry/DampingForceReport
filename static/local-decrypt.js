"use strict";
(() => {
  const AGENT_BASE = "http://127.0.0.1:5123";
  const DLP_MAGIC = [0x87, 0x7d, 0x1c];
  const EXCEL_EXTENSIONS = /\.(xlsx|xlsm|xls)$/i;
  const listeners = new Set();

  function notify(message) {
    listeners.forEach(listener => {
      try { listener(message); } catch (_) {}
    });
  }

  function onStatus(listener) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }

  function encodeName(name) {
    const bytes = new TextEncoder().encode(name);
    let binary = "";
    for (let index = 0; index < bytes.length; index += 0x8000)
      binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
    return btoa(binary);
  }

  async function isEncrypted(file) {
    if (!file || file.size < 3 || !EXCEL_EXTENSIONS.test(file.name || "")) return false;
    const head = new Uint8Array(await file.slice(0, 3).arrayBuffer());
    return head.every((value, index) => value === DLP_MAGIC[index]);
  }

  async function ping(timeoutMs = 1800) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(`${AGENT_BASE}/ping`, {cache: "no-store", signal: controller.signal});
      if (!response.ok) return {ok: false, error: `本地助手返回 HTTP ${response.status}`};
      const payload = await response.json();
      return payload && payload.ok === true
        ? {ok: true, version: payload.version || "", engine: payload.engine || ""}
        : {ok: false, error: "本地助手响应无效"};
    } catch (error) {
      return {ok: false, error: error && error.name === "AbortError" ? "连接超时" : (error.message || String(error))};
    } finally {
      clearTimeout(timer);
    }
  }

  function preserveMetadata(original, plain) {
    if (original.webkitRelativePath) {
      try {
        Object.defineProperty(plain, "webkitRelativePath", {
          configurable: true,
          value: original.webkitRelativePath,
        });
      } catch (_) {}
    }
    return plain;
  }

  async function ensurePlain(file, timeoutMs = 180000) {
    if (!(await isEncrypted(file))) return file;
    notify(`检测到加密 Excel：${file.webkitRelativePath || file.name}，正在连接本机解密助手…`);
    const online = await ping();
    if (!online.ok) {
      throw new Error(
        `文件“${file.webkitRelativePath || file.name}”已加密。请在使用者电脑启动 local-agent 的 start-agent.cmd ` +
        "（监听 127.0.0.1:5123）后重试。助手启动文件可从模块选择页下载。"
      );
    }
    notify(`正在本机解密：${file.webkitRelativePath || file.name}…`);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(`${AGENT_BASE}/convert`, {
        method: "POST",
        headers: {
          "Content-Type": "application/octet-stream",
          "X-File-Name-B64": encodeName(file.name),
        },
        body: file,
        signal: controller.signal,
      });
      if (!response.ok) {
        let detail = "";
        try {
          const payload = await response.json();
          detail = payload.error ? `：${payload.error}` : "";
        } catch (_) {}
        throw new Error(`文件“${file.name}”本机解密失败（HTTP ${response.status}）${detail}`);
      }
      const bytes = await response.arrayBuffer();
      const head = new Uint8Array(bytes, 0, Math.min(4, bytes.byteLength));
      const ole = head.length >= 4 && head[0] === 0xd0 && head[1] === 0xcf && head[2] === 0x11 && head[3] === 0xe0;
      const zip = head.length >= 4 && head[0] === 0x50 && head[1] === 0x4b && head[2] === 0x03 && head[3] === 0x04;
      if (!ole && !zip) throw new Error(`本机助手返回了无效 Excel 数据：${file.name}`);
      const plain = new File([bytes], file.name, {
        type: file.type || "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        lastModified: file.lastModified || Date.now(),
      });
      notify(`解密完成：${file.webkitRelativePath || file.name}`);
      return preserveMetadata(file, plain);
    } catch (error) {
      if (error && error.name === "AbortError")
        throw new Error(`文件“${file.name}”本机解密超时（超过 ${Math.round(timeoutMs / 1000)} 秒），请重试。`);
      throw error;
    } finally {
      clearTimeout(timer);
    }
  }

  async function ensurePlainFiles(files) {
    const result = [];
    for (const file of files) result.push(await ensurePlain(file));
    return result;
  }

  async function prepareForm(form) {
    const inputs = form.querySelectorAll('input[type="file"]');
    for (const input of inputs) {
      if (!input.files || !input.files.length) continue;
      const files = await ensurePlainFiles(input.files);
      if (typeof DataTransfer === "undefined")
        throw new Error("当前浏览器不支持替换加密文件，请使用新版 Chrome 或 Edge。");
      const transfer = new DataTransfer();
      files.forEach(file => transfer.items.add(file));
      input.files = transfer.files;
    }
  }

  window.LocalFileDecrypt = {AGENT_BASE, isEncrypted, ping, ensurePlain, ensurePlainFiles, prepareForm, onStatus};
})();
