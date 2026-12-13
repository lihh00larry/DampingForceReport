"use strict";
const OfflineExcel = (() => {
  const decoder = new TextDecoder();
  const combinedCurrentNote = "此表未标注实际电流，按 D/E、F/G、H/I 列依次显示电流1、2、3，不推测 mA；A:C 的 P*/F*/CA* 前置数据仅保留在原始表中，不作为 PQ 曲线。";
  function notices(books) {
    const groups = new Map();
    for (const book of books) for (const sheet of book.sheets) {
      const entries = [
        ...(sheet.notes || []).map(message => ({type: "note", message})),
        ...(sheet.warnings || []).map(message => ({type: message === combinedCurrentNote ? "note" : "warning", message})),
      ];
      const seen = new Set();
      for (const {type, message} of entries) {
        const key = `${type}:${message}`;
        if (seen.has(key)) continue;
        seen.add(key);
        if (!groups.has(key)) groups.set(key, {type, message, sources: []});
        groups.get(key).sources.push(`${book.name} / ${sheet.name}`);
      }
    }
    return [...groups.values()];
  }
  function xml(source, name) {
    const doc = new DOMParser().parseFromString(source, "text/xml");
    if (doc.querySelector("parsererror")) throw new Error(`${name} XML 格式无效`);
    return doc;
  }
  const nodes = (parent, name) => [...parent.getElementsByTagNameNS("*", name)];
  function describe(rows, sheetName = "") {
    const headers = (rows[0] || []).map(v => String(v ?? "").trim());
    if (!rows.some(row => row.some(v => v !== null && v !== ""))) return {kind: "empty"};
    const metrics = headers.flatMap((header, value) => {
      if (!header.endsWith("_测量值")) return [];
      const name = header.slice(0, -4), limit = headers.indexOf(`${name}_上下限`);
      if (limit < 0) throw new Error(`${header} 缺少对应上下限列`);
      return [{name, value, limit}];
    });
    if (metrics.length) {
      if (metrics.length !== 4) throw new Error("四点测量表应包含 4 个测量值及对应上下限");
      return {kind: "summary", metrics};
    }
    const channel = headers[0]?.match(/^P(\d+)[_-]\d+$/i);
    const combined = headers.length === 9 && channel && headers[1] === `F${channel[1]}` && headers[2] === `CA${channel[1]}`;
    if (combined) {
      const pairs = [];
      for (let c = 3; c < 9; c += 2) {
        if (headers[c] !== `F${channel[1]}` || !new RegExp(`^P${channel[1]}[_-]\\d+$`, "i").test(headers[c + 1]))
          throw new Error("合并电流表的三组 F*/P* 列不完整或工位通道不一致");
        pairs.push({current: `电流${pairs.length + 1}`, x: c, y: c + 1});
      }
      return {kind: "pq", layout: "combined-currents", pairs,
        notes: [combinedCurrentNote]};
    }
    const current = sheetName.trim().match(/^(\d+(?:\.\d+)?)\s*mA$/i);
    if (current) {
      const x = headers.findIndex(h => /^F\d+$/i.test(h) || h.includes("流量"));
      const y = headers.findIndex(h => /^P\d+[_-]\d+$/i.test(h) || h.includes("压力"));
      if (x < 0 || y < 0 || x === y) throw new Error(`${sheetName} 缺少流量 F* 或压力 P* 列，不能按列顺序猜测`);
      return {kind: "pq", layout: "current-sheet", pairs: [{current: String(Number(current[1])), x, y}]};
    }
    const pairs = [], warnings = [];
    for (let c = 0; c + 1 < headers.length; c += 2) {
      let match = headers[c].match(/(\d+)\s*mA/);
      const pressure = headers[c + 1].match(/(\d+)\s*mA/);
      const inferred = !match && pressure && headers[c + 1].includes("压力") && headers.length === 6;
      if (inferred) {
        match = pressure;
        warnings.push(`第 ${c + 1} 列表头为 ${headers[c]}，按相邻压力列解释为 ${match[1]}mA 流量，原表头保留。`);
      }
      if (match && (headers[c].includes("流量") || inferred) && headers[c + 1].includes("压力")) {
        if (!pressure || pressure[1] !== match[1]) throw new Error("流量和压力列的电流不一致");
        pairs.push({current: match[1], x: c, y: c + 1});
      }
    }
    if (pairs.length) {
      if (pairs.length !== 3) throw new Error("流量—压力表应包含 3 组电流（6 列）");
      return {kind: "pq", pairs, warnings};
    }
    return {kind: rows.some(row => row.some(v => v !== null && v !== "")) ? "other" : "empty"};
  }
  async function unzip(buffer) {
    const view = new DataView(buffer);
    let end = buffer.byteLength - 22;
    for (; end >= Math.max(0, buffer.byteLength - 65557); end--) if (view.getUint32(end, true) === 0x06054b50) break;
    if (end < Math.max(0, buffer.byteLength - 65557)) throw new Error("不是有效的 .xlsx 文件（不支持 .xls 或加密工作簿）");
    const count = view.getUint16(end + 10, true), files = new Map();
    let at = view.getUint32(end + 16, true), total = 0;
    for (let i = 0; i < count; i++) {
      if (view.getUint32(at, true) !== 0x02014b50) throw new Error("Excel ZIP 目录损坏");
      const flags = view.getUint16(at + 8, true), method = view.getUint16(at + 10, true);
      const size = view.getUint32(at + 20, true), rawSize = view.getUint32(at + 24, true);
      const n = view.getUint16(at + 28, true), e = view.getUint16(at + 30, true), comment = view.getUint16(at + 32, true);
      const offset = view.getUint32(at + 42, true), name = decoder.decode(new Uint8Array(buffer, at + 46, n));
      total += rawSize;
      if (total > 512 * 1024 * 1024) throw new Error("工作簿解压数据超过 512MB，请拆分文件");
      if (flags & 1) throw new Error("不支持密码加密的 Excel");
      files.set(name, {method, size, rawSize, offset});
      at += 46 + n + e + comment;
    }
    return async name => {
      const file = files.get(name);
      if (!file) throw new Error(`工作簿缺少 ${name}`);
      const start = file.offset + 30 + view.getUint16(file.offset + 26, true) + view.getUint16(file.offset + 28, true);
      let data = new Uint8Array(buffer, start, file.size);
      if (file.method === 8) {
        if (typeof DecompressionStream === "undefined") throw new Error("当前浏览器不支持离线解压，请使用新版 Chrome / Edge");
        data = new Uint8Array(await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).arrayBuffer());
      } else if (file.method !== 0) throw new Error(`不支持的压缩方法：${file.method}`);
      if (data.length !== file.rawSize) throw new Error(`${name} 解压长度不匹配`);
      return decoder.decode(data);
    };
  }
  async function read(file, {describeSheet = describe, kinds = ["summary", "pq"],
    errorMessage = "未识别到四点测量或三电流流量—压力数据，请检查表头"} = {}) {
    if (window.LocalFileDecrypt) file = await window.LocalFileDecrypt.ensurePlain(file);
    const get = await unzip(await file.arrayBuffer());
    const workbook = xml(await get("xl/workbook.xml"), "workbook");
    const relationships = xml(await get("xl/_rels/workbook.xml.rels"), "relationships");
    const paths = new Map(nodes(relationships, "Relationship").map(rel => [rel.getAttribute("Id"), rel.getAttribute("Target")]));
    const resolve = path => {
      const parts = (path.startsWith("/") ? path.slice(1) : `xl/${path}`).split("/");
      const result = [];
      for (const part of parts) { if (part === "..") result.pop(); else if (part !== ".") result.push(part); }
      return result.join("/");
    };
    const sharedRel = nodes(relationships, "Relationship").find(r => r.getAttribute("Type").endsWith("/sharedStrings"));
    const shared = sharedRel ? nodes(xml(await get(resolve(sharedRel.getAttribute("Target"))), "sharedStrings"), "si").map(si => nodes(si, "t").map(t => t.textContent).join("")) : [];
    const styleRel = nodes(relationships, "Relationship").find(r => r.getAttribute("Type").endsWith("/styles"));
    const dateStyles = new Set();
    if (styleRel) {
      const styles = xml(await get(resolve(styleRel.getAttribute("Target"))), "styles");
      const formats = new Map(nodes(styles, "numFmt").map(f => [Number(f.getAttribute("numFmtId")), f.getAttribute("formatCode")]));
      const xfs = nodes(styles, "cellXfs")[0];
      if (xfs) nodes(xfs, "xf").forEach((xf, i) => {
        const id = Number(xf.getAttribute("numFmtId"));
        const format = (formats.get(id) || "").replace(/"[^"]*"|\[[^\]]*\]|\\./g, "");
        if ((id >= 14 && id <= 22) || (id >= 45 && id <= 47) || /[ydhs]/i.test(format)) dateStyles.add(i);
      });
    }
    const date1904 = nodes(workbook, "workbookPr")[0]?.getAttribute("date1904");
    const epoch = date1904 === "1" || date1904 === "true" ? Date.UTC(1904, 0, 1) : Date.UTC(1899, 11, 30);
    const sheets = [];
    for (const info of nodes(workbook, "sheet")) {
      const sheetName = info.getAttribute("name");
      if (describeSheet === describe && sheetName.trim() === "跑合") continue;
      const id = info.getAttributeNS("http://schemas.openxmlformats.org/officeDocument/2006/relationships", "id");
      if (!paths.has(id)) throw new Error(`工作表 ${info.getAttribute("name")} 链接无效`);
      const doc = xml(await get(resolve(paths.get(id))), info.getAttribute("name"));
      const cells = nodes(doc, "c"), rows = [];
      let uncached = 0, excelErrors = 0;
      let width = 1, height = 1;
      const dimension = nodes(doc, "dimension")[0]?.getAttribute("ref");
      const decodeRef = ref => {
        const match = ref.match(/^([A-Z]+)(\d+)$/);
        if (!match) throw new Error(`无效单元格引用 ${ref}`);
        const c = [...match[1]].reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0) - 1;
        return [Number(match[2]) - 1, c];
      };
      if (dimension) { const [r, c] = decodeRef(dimension.split(":").at(-1)); height = r + 1; width = c + 1; }
      const parsed = cells.map(cell => {
        const [r, c] = decodeRef(cell.getAttribute("r") || "");
        height = Math.max(height, r + 1); width = Math.max(width, c + 1);
        const type = cell.getAttribute("t"), v = nodes(cell, "v")[0]?.textContent;
        if (nodes(cell, "f").length && (v === undefined || v === "")) uncached++;
        if (type === "e") excelErrors++;
        let value = null;
        if (type === "inlineStr") value = nodes(cell, "t").map(t => t.textContent).join("");
        else if (type === "s") {
          if (v !== undefined && shared[Number(v)] === undefined) throw new Error("共享字符串索引无效");
          value = v === undefined ? null : shared[Number(v)];
        } else if (type === "b") value = v === undefined ? null : v === "1";
        else if (type === "str" || type === "d" || type === "e") value = v ?? null;
        else if (v !== undefined && v !== "") {
          value = Number(v);
          if (!Number.isFinite(value)) throw new Error(`单元格 ${cell.getAttribute("r")} 数值无效`);
          if (Number.isInteger(value) && !Number.isSafeInteger(value)) value = v;
          if (dateStyles.has(Number(cell.getAttribute("s") || 0))) value = new Date(epoch + Math.round(value * 86400000)).toISOString().replace("T", " ").slice(0, 19);
        }
        return {r, c, value};
      });
      if (height * width > 5000000) throw new Error(`工作表 ${info.getAttribute("name")} 超过 500 万个单元格，请拆分数据`);
      for (let r = 0; r < height; r++) rows.push(Array(width).fill(null));
      parsed.forEach(({r, c, value}) => { rows[r][c] = value; });
      const description = describeSheet(rows, sheetName), warnings = [...(description.warnings || [])];
      if (uncached) warnings.push(`${uncached} 个公式缺少 Excel 缓存值，保留为空；请用 Excel 重新计算并保存后导入。`);
      if (excelErrors) warnings.push(`${excelErrors} 个 Excel 错误单元格保留错误文本，不按零值处理。`);
      sheets.push({name: sheetName, rows, ...description, ...(warnings.length ? {warnings} : {})});
    }
    if (!sheets.some(s => kinds.includes(s.kind))) throw new Error(errorMessage);
    const name = file.webkitRelativePath || file.name;
    if (sheets.some(s => ["current-sheet", "combined-currents"].includes(s.layout))) {
      if (sheets.some(s => s.kind === "summary" || (s.kind === "pq" && !["current-sheet", "combined-currents"].includes(s.layout))))
        throw new Error("同一工位文件混合了不同数据布局，请拆分后导入");
      const metadata = stationMetadata(name);
      return {name, ...metadata, sheets: sheets.filter(s => s.kind !== "empty")};
    }
    return {name, sheets};
  }
  function stationMetadata(path) {
    const parts = path.replace(/\\/g, "/").split("/");
    const filename = parts.pop();
    const testId = parts.reverse().find(part => /^\d+$/.test(part));
    if (!testId) throw new Error("工位 PQ 文件缺少唯一码目录信息，请使用“追加 PQ 曲线文件夹”选择包含唯一码子文件夹的上级目录，不要单独选择工位文件");
    return {format: "station-pq", testId, station: filename.replace(/\.xlsx$/i, "")};
  }
  return {read, describe, stationMetadata, notices};
})();
if (typeof module !== "undefined" && module.exports) module.exports = OfflineExcel;
