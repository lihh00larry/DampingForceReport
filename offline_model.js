"use strict";
const OfflineModel = (() => {
  function limits(value) {
    const number = "([+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[eE][+-]?\\d+)?)";
    const match = String(value ?? "").trim().match(new RegExp(`^${number}\\s*[~～至]\\s*${number}$`));
    if (!match) return null;
    const low = Number(match[1]), high = Number(match[2]);
    return Number.isFinite(low) && Number.isFinite(high) && low <= high ? [low, high] : null;
  }
  function partIdentity(name, kind) {
    const match = String(name ?? "").trim().match(kind === "pq" ? /^(\d{4})(?:-(\d+))?$/ : /(\d{4})$/);
    return match ? {part: match[1], measurement: kind === "pq" && match[2] ? Number(match[2]) : null} : {part: "", measurement: null};
  }
  const identity = value => String(value ?? "").trim();
  const currentLabel = current => /^电流\d+$/.test(current) ? current : `${current} mA`;
  function searchTerms(query) {
    return [...new Set(String(query ?? "").split(/[,，\r\n\t]+/).map(term => term.trim().toLowerCase()).filter(Boolean))];
  }
  function matchesSearch(terms, part, searchable) {
    const text = searchable.toLowerCase();
    return !terms.length || terms.some(term => /^\d{4}$/.test(term) ? part === term : text.includes(term));
  }
  function curveRowEnd(sheet, pair, getValue = (r, c) => sheet.rows[r][c] ?? null) {
    let end = sheet.rows.length;
    if (sheet.layout !== "combined-currents") return end;
    while (end > 1) {
      const x = getValue(end - 1, pair.x), y = getValue(end - 1, pair.y);
      if (!((x === 0 && y === 0) || ([null, ""].includes(x) && [null, ""].includes(y)))) break;
      end--;
    }
    return end;
  }
  async function fingerprint(books, subtle = globalThis.crypto?.subtle) {
    const bytes = new TextEncoder().encode(JSON.stringify(books));
    if (subtle) {
      const hash = new Uint8Array(await subtle.digest("SHA-256", bytes));
      return [...hash].map(byte => byte.toString(16).padStart(2, "0")).join("").slice(0, 20);
    }
    // HTTP origins lack SubtleCrypto; keep the same SHA-256 data identity offline.
    const constants = [
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    const state = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    const padded = new Uint8Array(Math.ceil((bytes.length + 9) / 64) * 64);
    padded.set(bytes); padded[bytes.length] = 0x80;
    const view = new DataView(padded.buffer), words = new Uint32Array(64);
    view.setUint32(padded.length - 8, Math.floor(bytes.length / 0x20000000));
    view.setUint32(padded.length - 4, (bytes.length * 8) >>> 0);
    const rotate = (n, bits) => (n >>> bits) | (n << (32 - bits));
    for (let offset = 0; offset < padded.length; offset += 64) {
      for (let i = 0; i < 16; i++) words[i] = view.getUint32(offset + i * 4);
      for (let i = 16; i < 64; i++) {
        const x = words[i - 15], y = words[i - 2];
        words[i] = (words[i - 16] + (rotate(x, 7) ^ rotate(x, 18) ^ (x >>> 3)) +
          words[i - 7] + (rotate(y, 17) ^ rotate(y, 19) ^ (y >>> 10))) >>> 0;
      }
      let [a, b, c, d, e, f, g, h] = state;
      for (let i = 0; i < 64; i++) {
        const first = (h + (rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25)) +
          ((e & f) ^ (~e & g)) + constants[i] + words[i]) >>> 0;
        const second = ((rotate(a, 2) ^ rotate(a, 13) ^ rotate(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
        h = g; g = f; f = e; e = (d + first) >>> 0;
        d = c; c = b; b = a; a = (first + second) >>> 0;
      }
      [a, b, c, d, e, f, g, h].forEach((value, i) => { state[i] = (state[i] + value) >>> 0; });
    }
    return [...state].map(word => word.toString(16).padStart(8, "0")).join("").slice(0, 20);
  }
  const headerIndex = (sheet, name) => sheet.rows[0].findIndex(h => identity(h) === name);
  function build(books, getValue) {
    const records = [], products = new Map(), byPart = new Map(), byTest = new Map();
    const index = (map, key, rec) => {
      if (!key) return;
      if (!map.has(key)) map.set(key, {summary: [], pq: []});
      map.get(key)[rec.kind].push(rec);
    };
    const special = [
      ["invalid", "上下限缺失 / 无效"],
      ["ambiguous", "产品待确认（关联冲突）"],
      ["unmatched", "未关联四点产品"]
    ];
    books.forEach((book, b) => book.sheets.forEach((sheet, s) => {
      if (book.format === "station-pq" && sheet.kind === "pq" && s !== book.sheets.findIndex(s => s.kind === "pq")) return;
      const add = r => {
        const rec = {b, s, r, kind: sheet.kind, id: `${b}:${s}:${r}`, sheets: [s]};
        const readField = name => {
          const c = headerIndex(sheet, name);
          return c < 0 ? "" : identity(getValue(b, s, r, c));
        };
        rec.barcode = sheet.kind === "summary" ? readField("二维码") : "";
        rec.testId = sheet.kind === "summary" ? readField("唯一码") : book.format === "station-pq" ? identity(book.testId) : "";
        rec.station = sheet.kind === "summary" ? readField("工位号") : book.station || "";
        rec.exactTest = sheet.kind === "pq" && book.format === "station-pq";
        Object.assign(rec, partIdentity(sheet.kind === "pq" ? sheet.name : rec.barcode, sheet.kind));
        if (rec.exactTest) {
          rec.sheets = book.sheets.flatMap((s, i) => s.kind === "pq" ? [i] : []);
          rec.part = ""; rec.measurement = null;
        }
        if (sheet.kind === "summary") {
          const ranges = sheet.metrics.map(m => limits(getValue(b, s, r, m.limit)));
          rec.product = ranges.every(Boolean) ? JSON.stringify(sheet.metrics.map((m, i) => [m.name, ...ranges[i]]).sort((a, b) => a[0].localeCompare(b[0]))) : "invalid";
          if (rec.product !== "invalid" && !products.has(rec.product)) products.set(rec.product, {key: rec.product, ranges, metrics: sheet.metrics.map(m => m.name)});
        }
        index(byTest, rec.testId, rec);
        if (!rec.exactTest) index(byPart, rec.part, rec);
        records.push(rec);
      };
      if (sheet.kind === "summary") {
        sheet.rows.slice(1).forEach((row, i) => { if (row.some(v => v !== null && v !== "")) add(i + 1); });
      } else if (sheet.kind === "pq") add(-1);
    }));
    [...products.values()].forEach((product, i) => { product.name = `产品 ${i + 1}`; });
    for (const rec of records) {
      const linked = rec.kind === "summary"
        ? [...(byTest.get(rec.testId)?.pq || []), ...(byPart.get(rec.part)?.pq || [])]
        : (rec.exactTest ? byTest.get(rec.testId)?.summary : byPart.get(rec.part)?.summary) || [];
      rec.related = linked.map(r => r.id);
      if (rec.kind === "pq") {
        const barcodes = [...new Set(linked.map(r => r.barcode).filter(Boolean))];
        if (barcodes.length === 1) rec.barcode = barcodes[0];
        if (rec.exactTest) rec.part = partIdentity(rec.barcode, "summary").part;
        rec.identityConflict = rec.exactTest && barcodes.length > 1;
        const candidates = [...new Set(linked.map(r => r.product).filter(key => key !== "invalid"))];
        rec.candidates = candidates;
        rec.product = rec.identityConflict || candidates.length > 1 ? "ambiguous" : candidates.length === 1 ? candidates[0] : "unmatched";
      }
      rec.partKey = rec.barcode || (rec.exactTest ? "" : rec.part);
    }
    for (const [key, name] of special) if (records.some(rec => rec.product === key)) products.set(key, {key, name, ranges: [], metrics: []});
    return {records, products};
  }
  return {limits, partIdentity, headerIndex, currentLabel, searchTerms, matchesSearch, curveRowEnd, fingerprint, build};
})();
if (typeof module !== "undefined" && module.exports) module.exports = OfflineModel;
