"use strict";
const assert = require("node:assert/strict");
const M = require("./production_model.js");
const headers = ["产品条码", "Group1激励电流", "Group1第一速(0.131)压缩力",
  "Group1第一速压缩力上限", "Group1第一速压缩力下限", "Group1第一速(0.524)复原力",
  "Group1第一速复原力上限", "Group1第一速复原力下限"];
const row = ["001", "1.900", 450, 501, 369, 500, 630, 465];
const schema = M.describe([headers, row]);
const normalized = row.map((_, c) => M.base(row, schema, c));
assert.deepEqual(normalized, ["001", "1.900", -450, -369, -501, 500, 630, 465]);
assert.equal(M.evaluate(schema, c => normalized[c]).status, "OK");
assert.equal(schema.points[0].speed, .131);
assert.equal(schema.points[1].speed, .524);
assert.ok(schema.warnings.some(w => w.includes("不同")));
for (const value of [-501, -369]) {
  normalized[2] = value;
  assert.equal(M.evaluate(schema, c => normalized[c]).status, "OK");
}
normalized[2] = -502;
assert.equal(M.evaluate(schema, c => normalized[c]).status, "NG");
normalized[5] = null;
assert.equal(M.evaluate(schema, c => normalized[c]).status, "NG", "NG takes precedence over incomplete");
normalized[2] = -450;
assert.equal(M.evaluate(schema, c => normalized[c]).status, "INVALID");
normalized[5] = 500;
normalized[3] = -600;
assert.equal(M.evaluate(schema, c => normalized[c]).status, "INVALID", "reversed limits must not be silently sorted");
assert.equal(M.evaluate(schema, () => null).points.length, 0);
assert.equal(M.evaluate(schema, () => null).status, "INVALID");
assert.equal(M.evaluate(schema, c => c === 1 ? 0 : null).points.length, 2, "zero current activates group");
assert.equal(M.number(""), null);
assert.equal(M.number(false), null);
assert.equal(M.number("NaN"), null);
assert.equal(M.number("Infinity"), null);
assert.equal(M.number("0"), 0);
assert.equal(M.base(["x", 0, -450, -369, -501], schema, 2), -450);
assert.throws(() => M.describe([headers.filter(h => !h.endsWith("压缩力上限"))]), /缺少/);
assert.equal(M.combine(["OK", "NG", "INVALID"]), "NG");
const point = M.evaluate(schema, c => M.base(row, schema, c)).points[0];
assert.equal(point.valueColumn, 2);
assert.equal(point.lowerColumn, 4);
assert.equal(point.upperColumn, 3);
assert.equal(point.currentColumn, 1);
assert.deepEqual(M.classifyBarcode("EQ70211E-5:DZN01261024A0042"), {family: "EQ", partNumber: "EQ70211E-5"});
assert.deepEqual(M.classifyBarcode("AQ70941E-5:DZN01261025A0011"), {family: "AQ", partNumber: "AQ70941E-5"});
assert.deepEqual(M.classifyBarcode(" AQ70942E-5：001 "), {family: "AQ", partNumber: "AQ70942E-5"});
assert.equal(M.classifyBarcode(null).family, "条码缺失");
assert.equal(M.classifyBarcode("OTHER:001").family, "其他");
const unordered = [
  {direction: "压缩力", speed: .524, step: "五"}, {direction: "复原力", speed: .524, step: "五"},
  {direction: "复原力", speed: .524, step: "二"}, {direction: "压缩力", speed: .131, step: "一"},
  {direction: "复原力", speed: .131, step: "一"}, {direction: "压缩力", speed: .1524, step: "二"},
];
const ordered = M.forceColumns([...unordered, unordered[0]]);
assert.equal(ordered.length, 6, "direction and step align across records");
assert.deepEqual(ordered.map(p => [p.direction, p.step]), [
  ["复原力", "1"], ["复原力", "2"], ["复原力", "5"],
  ["压缩力", "1"], ["压缩力", "2"], ["压缩力", "5"],
]);
assert.notEqual(M.pointKey(ordered[1]), M.pointKey(ordered[2]), "duplicate speeds preserve separate measurement steps");
assert.equal(M.forceColumns([...unordered, {...unordered[0], speed: 99}]).length, 6, "ignore incorrect speed in column identity");
assert.equal(M.pointKey({direction: "复原力", step: "一", speed: .131}), M.pointKey({direction: "复原力", step: "1", speed: 999}));
const settings = {[M.speedKey("AQ1", "Group1", "一")]: .052};
assert.deepEqual(M.matchedSpeed(settings, "AQ1", {group: "Group1", step: "一", speed: .524}), {value: .052, configured: true});
assert.deepEqual(M.matchedSpeed(settings, "AQ1", {group: "Group2", step: "一", speed: .524}), {value: .524, configured: false});
assert.deepEqual(M.matchedSpeed(settings, "EQ1", {group: "Group1", step: "一", speed: .524}), {value: .524, configured: false});
assert.equal(M.matchedSpeed(settings, "AQ1", {group: "Group1", step: "1", direction: "压缩力", speed: .1524}).value, .052);
assert.throws(() => M.matchedSpeed({[M.speedKey("AQ1", "Group1", "一")]: -1}, "AQ1", {group: "Group1", step: "一"}), /设置无效/);
assert.throws(() => M.describe([[...headers, "Group1第一速(999)压缩力"]]), /多个测量列/);
assert.deepEqual([{step: "六", speed: .1}, {step: "二", speed: 9}, {step: "一", speed: 5}].sort(M.compareSteps).map(p => p.step), ["一", "二", "六"]);
const csvHeader = M.configHeaders.join(",");
const config = M.parseSpeedConfig("\uFEFF" + csvHeader + ',原表参考\r\n"AQ1","Group1","第1速","0.052","复原,压缩"\r\nAQ1,Group2,二,,"两行\n参考"\r\nEQ1,Group1,3,0,\r\n');
assert.equal(config.length, 3);
assert.deepEqual(config.map(p => p.speed), [.052, null, 0]);
assert.equal(config[1].step, "2");
assert.equal(config[0].key, M.speedKey("AQ1", "Group1", "1"));
for (const value of ["-1", "NaN", "Infinity", "abc"]) {
  assert.throws(() => M.parseSpeedConfig(csvHeader + `\nAQ1,Group1,1,${value}`), /非负有限/);
}
assert.throws(() => M.parseSpeedConfig(csvHeader + "\nAQ1,Group1,1,.1\nAQ1,Group1,一,.2"), /重复配置/);
assert.throws(() => M.parseSpeedConfig(csvHeader + "\nAQ1,Group1,1,.1\nAQ1,Group1,2,-1"), /非负有限/);
assert.throws(() => M.parseSpeedConfig(csvHeader + "\nAQ1,Group1,0,.1"), /电流组或档位/);
assert.throws(() => M.parseSpeedConfig(csvHeader + "\nAQ1,Group0,1,.1"), /电流组或档位/);
assert.throws(() => M.parseSpeedConfig(csvHeader + "\nAQ1:001,Group1,1,.1"), /零件号无效/);
assert.throws(() => M.parseSpeedConfig(csvHeader + "\nAQ1,Group1,1"), /列数/);
assert.throws(() => M.parseSpeedConfig(csvHeader), /没有有效/);
assert.throws(() => M.parseSpeedConfig("错误表头\n1"), /唯一列/);
assert.throws(() => M.parseSpeedConfig(csvHeader + '\n"AQ1,Group1,1,.1'), /未闭合/);
assert.throws(() => M.parseSpeedConfig(csvHeader + '\n"AQ1"x,Group1,1,.1'), /格式无效/);
if (process.argv[2]) {
  const fs = require("node:fs"), books = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
  let records = 0, missing = 0, compression = 0, unused = 0, currentRows = 0;
  const families = {}, partNumbers = new Set(), allPoints = [];
  const counts = {OK: 0, NG: 0, INVALID: 0};
  const speeds = new Set();
  for (const book of books) for (const sheet of book.sheets) {
    const s = M.describe(sheet.rows);
    assert.equal(s.points.length, 36);
    assert.equal(s.groups.size, 3);
    for (const row of sheet.rows.slice(1)) {
      if (row.every(M.blank)) continue;
      records++;
      const product = M.classifyBarcode(row[s.barcode]);
      families[product.family] = (families[product.family] || 0) + 1;
      partNumbers.add(product.partNumber);
      if (M.blank(row[s.barcode])) missing++;
      const result = M.evaluate(s, c => M.base(row, s, c));
      counts[result.status]++;
      currentRows += new Set(result.points.map(p => p.group)).size;
      allPoints.push(...result.points);
      unused += 36 - result.points.length;
      for (const p of result.points) {
        speeds.add(p.speed);
        if (p.direction === "压缩力") {
          compression++;
          assert.ok(p.value <= 0 && p.lower <= p.upper && p.upper <= 0);
          assert.equal(p.lower, -Math.abs(Number(row[p.upperColumn])));
          assert.equal(p.upper, -Math.abs(Number(row[p.lowerColumn])));
        }
      }
    }
  }
  assert.equal(records, 41); assert.equal(missing, 1); assert.ok(speeds.has(.1524)); assert.ok(speeds.has(.052));
  assert.ok(compression > 400); assert.ok(unused > 0);
  const columns = M.forceColumns(allPoints);
  const rebound = columns.filter(p => p.direction === "复原力"), compress = columns.filter(p => p.direction === "压缩力");
  assert.equal(columns.length, 12);
  assert.deepEqual(rebound.map(p => p.step), ["1", "2", "3", "4", "5", "6"]);
  assert.deepEqual(compress.map(p => p.step), ["1", "2", "3", "4", "5", "6"]);
  assert.ok(families.EQ > 0 && families.AQ > 0);
  assert.equal(families["条码缺失"], 1);
  assert.equal(currentRows, 83);
  console.log(JSON.stringify({records, missing, compression, unused, counts, families, partNumbers: [...partNumbers],
    currentRows, columns: columns.map(p => [p.direction, p.step])}));
}
console.log("Production model tests passed");
