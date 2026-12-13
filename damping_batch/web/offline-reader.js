/* Browser-only reader for device TXT exports and ordinary XLSX workbooks.
   Requires the locally bundled JSZip library; source files are never modified. */
window.DamperOfflineReader = (() => {
  const xml = text => new DOMParser().parseFromString(text, 'application/xml');
  const nodes = (root, name) => Array.from(root.getElementsByTagNameNS('*', name));
  const colIndex = ref => {
    const name = (ref.match(/^[A-Z]+/i) || [''])[0].toUpperCase();
    return [...name].reduce((n, c) => n * 26 + c.charCodeAt(0) - 64, 0) - 1;
  };
  async function workbook(file) {
    const zip = await JSZip.loadAsync(await file.arrayBuffer());
    const read = async path => {
      const entry = zip.file(path);
      if (!entry) throw new Error(`工作簿缺少 ${path}，可能已加密或格式不支持`);
      return xml(await entry.async('string'));
    };
    const book = await read('xl/workbook.xml');
    const rels = await read('xl/_rels/workbook.xml.rels');
    const links = new Map(nodes(rels, 'Relationship').map(r => [r.getAttribute('Id'), r.getAttribute('Target')]));
    const sharedEntry = zip.file('xl/sharedStrings.xml');
    const shared = sharedEntry ? nodes(xml(await sharedEntry.async('string')), 'si').map(si => nodes(si, 't').map(t => t.textContent).join('')) : [];
    const sheets = [];
    for (const sheet of nodes(book, 'sheet')) {
      const id = sheet.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'id');
      let target = links.get(id);
      if (!target) throw new Error('工作表关系缺失');
      target = target.replace(/^\//, '');
      if (!target.startsWith('xl/')) target = 'xl/' + target.replace(/^\.\//, '');
      const doc = await read(target);
      const rows = nodes(doc, 'row').map(row => {
        const values = [];
        for (const cell of nodes(row, 'c')) {
          const index = colIndex(cell.getAttribute('r') || '');
          const type = cell.getAttribute('t');
          const value = nodes(cell, 'v')[0]?.textContent ?? '';
          let resolved = type === 's' ? (shared[Number(value)] ?? '') : type === 'inlineStr' ? nodes(cell, 't').map(t => t.textContent).join('') : value;
          // Device exports use column B for measurement time. Excel may store it
          // as a serial day number rather than a text date.
          if (index === 1 && type !== 's' && type !== 'inlineStr' && Number(resolved) > 20000 && Number(resolved) < 100000) {
            const date = new Date(Math.round((Number(resolved) - 25569) * 86400000));
            resolved = date.toISOString().slice(0, 19).replace('T', ' ');
          }
          values[index] = resolved;
        }
        return { row: Number(row.getAttribute('r')), values };
      });
      sheets.push({ name: sheet.getAttribute('name'), rows });
    }
    return sheets;
  }
  async function read(file) {
    if (/\.txt$/i.test(file.name)) {
      const bytes = await file.arrayBuffer();
      let text = new TextDecoder('utf-8', { fatal: false }).decode(bytes);
      if (text.includes('\ufffd')) text = new TextDecoder('gb18030').decode(bytes);
      return [{ name: 'TXT', rows: text.replace(/^\ufeff/, '').split(/\r?\n/).filter(Boolean).map((line, i) => ({ row: i + 1, values: line.split('\t') })) }];
    }
    return workbook(file);
  }
  const currents = ['0.03A', '1.1A', '1.9A'];
  const speeds = [.052, .131, .262, .393, .524, 1.048];
  const number = value => value == null || String(value).trim() === '' || !Number.isFinite(Number(value)) ? null : Number(value);
  const DRAWING_STEMS = ['SQE724962E','SQE724951E','SQA700582E','SQA700571E','EQ70212E','EQ70211E','AQ70802E','AQ70801E'];
  const LEFT_STEMS = ['SQE724962E','EQ70212E','SQA700582E','AQ70802E'];
  const RIGHT_STEMS = ['SQE724951E','EQ70211E','SQA700571E','AQ70801E'];
  const serial = value => {
    const text = String(value || '').replace(/:/g, '');
    const dzn = text.match(/((?:SQE|SQA|EQ|AQ)[A-Z0-9-]*?DZN01\d{6}A\d{4,})(?:-\d+)?/i);
    if (dzn) return dzn[1].toUpperCase();
    const matched = text.match(/((?:SQE|SQA|EQ|AQ)[A-Z0-9-]*?A\d{4,})/i);
    if (matched) return matched[1].toUpperCase();
    const upper = text.toUpperCase();
    for (const stem of DRAWING_STEMS) {
      const idx = upper.indexOf(stem);
      if (idx >= 0) {
        const token = upper.slice(idx).match(/[A-Z0-9-]+/);
        if (token) return token[0];
      }
    }
    return undefined;
  };
  const serialPosition = id => {
    const s = String(id || '').toUpperCase();
    if (s.startsWith('SQE') || s.startsWith('EQ')) return 'front';
    if (s.startsWith('SQA') || s.startsWith('AQ')) return 'rear';
    return 'unknown';
  };
  const serialSide = id => {
    const s = String(id || '').toUpperCase();
    if (LEFT_STEMS.some(stem => s.startsWith(stem))) return 'left';
    if (RIGHT_STEMS.some(stem => s.startsWith(stem))) return 'right';
    return 'unknown';
  };
  const deviceFromSource = file => {
    const path = file.webkitRelativePath || file.name || '';
    if (/左侧|左工位|产线左/.test(path)) return '产线左';
    if (/右侧|右工位|产线右/.test(path)) return '产线右';
    if (/产线示工机/.test(path) || (/产线/.test(path) && /示工/.test(path)) || /产线设备/.test(path)) return '产线';
    const machine = String(path).match(/([123])\s*号机/);
    if (machine) return machine[1] + '号机';
    const pathParts = path.split(/[\\/]/);
    const stem = String(file.name || '').replace(/\.[^.]+$/, '');
    const loose = String(stem).match(/([123])\s*号机/);
    if (loose) return loose[1] + '号机';
    return pathParts.length > 1 ? pathParts[pathParts.length - 2] : stem;
  };
  const isLineHeader = values => {
    const texts = (values || []).map(v => String(v || '').trim()).filter(Boolean);
    const hasCurrent = texts.some(t => /Group\s*[123]激励电流/.test(t));
    const hasForce = texts.some(t => /Group\s*[123].*第[一二三四五六]速/.test(t) && /复原力|压缩力/.test(t) && !/上限|下限|判断/.test(t));
    return hasCurrent && hasForce;
  };
  const current = value => {
    const m = String(value || '').match(/(?:^|[^\d.])(0\.03|1\.10?|1\.90?)(?:A)?(?=[_\-\s]|$)/i);
    return m ? currents.find(c => Number(c.slice(0, -1)) === Number(m[1])) : null;
  };
  function normalize(sheets, file, fixedSpecs, startSequence = 0) {
    const records = [], rejected = []; let sequence = startSequence;
    const add = (id, cur, values, specs, sheet, row, measured = '') => {
      const position = serialPosition(id);
      const device = deviceFromSource(file);
      records.push({ key: String(++sequence), serial: id, position,
        side: serialSide(id),
        current: cur, values, specs: specs || fixedSpecs?.[position]?.[cur], measured,
        sourceFile: file.name, sourceSheet: sheet, sourceRow: row,
        sourceDevice: device, sequence });
    };
    const templates = sheets.filter(s => current(s.name));
    for (const sheet of templates.length ? templates : sheets) {
      if (isLineHeader(sheet.rows[0]?.values)) {
        rejected.push({ file: file.name, sheet: sheet.name, reason: '产线示工机导出表请使用本地应用（启动应用.bat）读取，离线阅读器暂不支持该格式' });
        continue;
      }
      const cur = current(sheet.name);
      if (cur) {
        const limits = label => sheet.rows.find(r => String(r.values[4] || '').trim().toLowerCase() === label)?.values;
        const lower = limits('lower'), upper = limits('upper'), cols = [5,6,7,8,9,10,12,13,14,15,16,17];
        if (!lower || !upper || cols.some(i => number(lower[i]) == null || number(upper[i]) == null)) {
          rejected.push({ file: file.name, sheet: sheet.name, reason: '缺少 Upper / Lower 规格行' }); continue;
        }
        const specs = cols.map((c, i) => ({ direction: i < 6 ? 'R' : 'C', speed: speeds[i % 6], lsl: number(lower[c]), usl: number(upper[c]) }));
        for (const row of sheet.rows) {
          const id = serial(row.values[3]); if (!id) continue;
          const values = cols.map(i => number(row.values[i]));
          if (values.some(v => v == null)) { rejected.push({ file: file.name, sheet: sheet.name, row: row.row, reason: '测量值缺失' }); continue; }
          add(id, cur, values, specs, sheet.name, row.row);
        }
      } else if (String(sheet.rows[0]?.values[0] || '').trim() === 'SettingNo') {
        for (const row of sheet.rows.slice(1)) {
          const setting = row.values[0], id = serial(setting), c = current(setting);
          if (!id || !c) { rejected.push({ file: file.name, sheet: sheet.name, row: row.row, reason: '未识别序列号或电流' }); continue; }
          add(id, c, Array.from({length:12}, (_, i) => number(row.values[i+7])), null, sheet.name, row.row, String(row.values[1] || ''));
        }
      }
    }
    return { records, rejected, sequence };
  }
  return { read, normalize };
})();
