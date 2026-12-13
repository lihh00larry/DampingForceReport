"use strict";
const ProductionModel = (() => {
  const blank = v => v === null || v === undefined || String(v).trim() === "";
  const number = v => !blank(v) && typeof v !== "boolean" && Number.isFinite(Number(v)) ? Number(v) : null;
  const negative = v => number(v) === null ? v : -Math.abs(Number(v));
  function describe(rows) {
    const headers = (rows[0] || []).map(v => String(v ?? "").trim());
    const barcode = headers.indexOf("产品条码");
    if (barcode < 0) return {kind: "other"};
    const points = [], groups = new Map(), transforms = new Map(), numeric = new Set();
    headers.forEach((header, value) => {
      const m = header.match(/^(Group\d+)第(.+?)速[（(](\d+(?:\.\d+)?)[）)](压缩力|复原力)$/);
      if (!m) return;
      const [, group, step, velocity, direction] = m;
      const prefix = `${group}第${step}速${direction}`;
      const upper = headers.indexOf(`${prefix}上限`), lower = headers.indexOf(`${prefix}下限`);
      const current = headers.indexOf(`${group}激励电流`);
      if (upper < 0 || lower < 0 || current < 0) throw new Error(`${header} 缺少配套电流或上下限列`);
      if ([header, `${prefix}上限`, `${prefix}下限`, `${group}激励电流`].some(h => headers.indexOf(h) !== headers.lastIndexOf(h))) {
        throw new Error(`${header} 存在重名字段，无法唯一匹配`);
      }
      const point = {group, step, speed: Number(velocity), direction, value, upper, lower, current};
      if (points.some(p => p.group === group && p.direction === direction && stepId(p.step) === stepId(step))) {
        throw new Error(`${group}第${step}速${direction} 有多个测量列，无法按档位唯一匹配`);
      }
      points.push(point);
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(point);
      [value, upper, lower, current].forEach(c => numeric.add(c));
      if (direction === "压缩力") {
        transforms.set(value, value);
        transforms.set(upper, lower);
        transforms.set(lower, upper);
      }
    });
    if (!points.length) throw new Error("有产品条码但未找到 GroupN第X速(速度)压缩力/复原力表头");
    const warnings = [];
    for (const [group, items] of groups) {
      for (const direction of ["复原力", "压缩力"]) {
        const speeds = items.filter(p => p.direction === direction).map(p => p.speed);
        if (new Set(speeds).size !== speeds.length) warnings.push(`${group}${direction} 含重复速度，按独立档位保留，不合并`);
      }
      for (const p of items.filter(p => p.direction === "复原力")) {
        const other = items.find(q => q.step === p.step && q.direction === "压缩力");
        if (other && other.speed !== p.speed) warnings.push(`${group}第${p.step}速复原/压缩原速度不同：${p.speed} / ${other.speed}，未设置时暂用原值，可在速度匹配中覆盖`);
      }
    }
    return {kind: "production", headers, barcode, points, groups, transforms, numeric, warnings};
  }
  function base(row, schema, c) {
    return schema.transforms.has(c) ? negative(row[schema.transforms.get(c)] ?? null) : row[c] ?? null;
  }
  function evaluate(schema, get) {
    const points = [];
    for (const [group, items] of schema.groups) {
      const columns = [...new Set(items.flatMap(p => [p.current, p.value, p.lower, p.upper]))];
      if (columns.every(c => blank(get(c)))) continue;
      for (const p of items) {
        const value = number(get(p.value)), lower = number(get(p.lower)), upper = number(get(p.upper)), current = number(get(p.current));
        const validRange = lower !== null && upper !== null && lower <= upper;
        const out = value !== null && validRange && (value < lower || value > upper);
        const status = out ? "NG" : value === null || !validRange || current === null ? "INVALID" : "OK";
        const reason = out ? "阻尼力超出上下限" : !validRange ? "上下限缺失、无效或下限大于上限" :
          value === null ? "测量值缺失或无效" : current === null ? "电流缺失或无效" : "";
        points.push({...p, valueColumn: p.value, lowerColumn: p.lower, upperColumn: p.upper,
          currentColumn: p.current, group, value, lower, upper, current, status, reason});
      }
    }
    return {points, status: combine(points.map(p => p.status))};
  }
  function combine(statuses) {
    return statuses.includes("NG") ? "NG" : !statuses.length || statuses.includes("INVALID") ? "INVALID" : "OK";
  }
  function classifyBarcode(barcode) {
    const text = String(barcode ?? "").trim();
    const partNumber = text.split(/[:：]/, 1)[0].trim();
    const family = !partNumber ? "条码缺失" : /^EQ/i.test(partNumber) ? "EQ" : /^AQ/i.test(partNumber) ? "AQ" : "其他";
    return {partNumber: partNumber || "条码缺失", family};
  }
  const stepRank = step => number(step) ?? ({一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9, 十: 10}[step] ?? 100);
  const stepId = step => stepRank(step) === 100 ? String(step) : String(stepRank(step));
  const compareSteps = (a, b) => stepRank(a.step) - stepRank(b.step) || String(a.step).localeCompare(String(b.step));
  const pointKey = p => `${p.direction}:${stepId(p.step)}`;
  const speedKey = (partNumber, group, step) => JSON.stringify([partNumber, group, stepId(step)]);
  function matchedSpeed(settings, partNumber, point) {
    const key = speedKey(partNumber, point.group, point.step);
    if (!Object.hasOwn(settings, key)) return {value: point.speed, configured: false};
    const value = number(settings[key]);
    if (value === null || value < 0) throw new Error(`${partNumber} ${point.group} 第${point.step}速设置无效`);
    return {value, configured: true};
  }
  function forceColumns(points) {
    const unique = new Map(points.map(p => [pointKey(p), {key: pointKey(p), direction: p.direction, step: stepId(p.step)}]));
    return [...unique.values()].sort((a, b) =>
      (a.direction === b.direction ? 0 : a.direction === "复原力" ? -1 : 1) ||
      compareSteps(a, b));
  }
  const configHeaders = ["零件号", "电流组", "档位", "匹配速度 (m/s)"];
  function parseSpeedConfig(source) {
    const text = source.replace(/^\uFEFF/, ""), rows = [];
    let row = [], field = "", quoted = false, closed = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (quoted) {
        if (ch === '"' && text[i + 1] === '"') { field += '"'; i++; }
        else if (ch === '"') { quoted = false; closed = true; }
        else field += ch;
      } else if (ch === "," || ch === "\r" || ch === "\n") {
        row.push(field); field = ""; closed = false;
        if (ch !== ",") {
          rows.push(row); row = [];
          if (ch === "\r" && text[i + 1] === "\n") i++;
        }
      } else if (ch === '"' && field === "" && !closed) quoted = true;
      else {
        if (closed || ch === '"') throw new Error("CSV 引号格式无效，请以 CSV UTF-8 格式保存");
        field += ch;
      }
    }
    if (quoted) throw new Error("CSV 引号未闭合");
    if (field !== "" || row.length || closed) { row.push(field); rows.push(row); }
    const headers = rows.shift()?.map(v => v.trim()) || [];
    const indexes = configHeaders.map(h => headers.indexOf(h));
    if (indexes.some((c, i) => c < 0 || headers.lastIndexOf(configHeaders[i]) !== c)) {
      throw new Error(`配置必须包含唯一列：${configHeaders.join("、")}`);
    }
    const seen = new Set(), entries = [];
    rows.forEach((cells, i) => {
      if (cells.every(blank)) return;
      if (cells.length !== headers.length) throw new Error(`CSV 第 ${i + 2} 行列数与表头不一致`);
      const [part, group, stepText, value] = indexes.map(c => cells[c].trim());
      const step = stepId(stepText.replace(/^第/, "").replace(/速$/, ""));
      if (!part || /[:：\r\n]/.test(part)) throw new Error(`第 ${i + 2} 行零件号无效，请填写冒号前的完整零件号`);
      if (!/^Group[1-9]\d*$/.test(group) || !/^[1-9]\d*$/.test(step) || !Number.isSafeInteger(Number(step))) {
        throw new Error(`第 ${i + 2} 行电流组或档位无效（例如 Group1、1）`);
      }
      const speed = blank(value) ? null : number(value);
      if (!blank(value) && (speed === null || speed < 0)) throw new Error(`第 ${i + 2} 行匹配速度必须为非负有限数值，或留空`);
      const key = speedKey(part, group, step);
      if (seen.has(key)) throw new Error(`第 ${i + 2} 行重复配置：${part} / ${group} / 第${step}速`);
      seen.add(key);
      entries.push({part, group, step, key, speed});
    });
    if (!entries.length) throw new Error("配置没有有效数据行");
    return entries;
  }
  return {blank, number, describe, base, evaluate, combine, classifyBarcode, pointKey, forceColumns,
    stepId, compareSteps, speedKey, matchedSpeed, configHeaders, parseSpeedConfig};
})();
if (typeof module !== "undefined") module.exports = ProductionModel;
