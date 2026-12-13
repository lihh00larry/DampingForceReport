"use strict";
const assert = require("node:assert/strict");
const {describe, stationMetadata, notices} = require("./offline_excel.js");

for (const [flow, pressure] of [["F1", "P1_1"], ["F2", "P2_1"], ["F3", "P3-1"], ["F4", "P4-1"]]) {
  const parsed = describe([[pressure, flow], [9, 3]], "1600mA");
  assert.equal(parsed.layout, "current-sheet");
  assert.deepEqual(parsed.pairs, [{current: "1600", x: 1, y: 0}]);
}
assert.equal(describe([[null]], "1900mA").kind, "empty");
assert.throws(() => describe([["a", "b"], [1, 2]], "1900mA"), /缺少流量/);
assert.deepEqual(stationMetadata("261027/000261027143242333/nested/ST3.xlsx"), {
  format: "station-pq", testId: "000261027143242333", station: "ST3",
});
assert.deepEqual(stationMetadata("261027\\261027143242333\\ST1.xlsx"), {
  format: "station-pq", testId: "261027143242333", station: "ST1",
});
assert.throws(() => stationMetadata("ST1.xlsx"), /缺少唯一码目录信息/);
const legacy = describe([["流量 - 1900mA", "压力 - 1900mA", "流量 - 1100mA", "压力 - 1100mA", "流量 - 0mA", "压力 - 0mA"]]);
assert.equal(legacy.kind, "pq");
assert.equal(legacy.pairs.length, 3);
console.log("PASS: named current sheets, all station headers, reversed axes, empty sheets, malformed headers, recursive UID paths, leading zeros, missing path errors and legacy layout.");

for (const [channel, separator] of [["1", "_"], ["2", "_"], ["3", "-"], ["4", "-"]]) {
  const pressure = `P${channel}${separator}1`, flow = `F${channel}`;
  const headers = [pressure, flow, `CA${channel}`, flow, pressure, flow, pressure, flow, pressure];
  const parsed = describe([headers, [99, 88, 77, 1, 2, 3, 4, 5, 6]], "Sheet1");
  assert.equal(parsed.layout, "combined-currents");
  assert.deepEqual(parsed.pairs, [
    {current: "电流1", x: 3, y: 4}, {current: "电流2", x: 5, y: 6}, {current: "电流3", x: 7, y: 8},
  ]);
  assert.equal(parsed.warnings, undefined);
  assert.equal(parsed.notes.length, 1);
  const malformed = [...headers];
  malformed[8] = "P9_1";
  assert.throws(() => describe([malformed, [1]], "Sheet1"), /不完整或工位通道不一致/);
}
const {currentLabel} = require("./offline_model.js");
assert.equal(currentLabel("电流1"), "电流1");
assert.equal(currentLabel("1900"), "1900 mA");
console.log("PASS: merged anonymous currents, skipped prefix channels, inconsistent station rejection and unit-safe current labels.");
const note = describe([["P1_1", "F1", "CA1", "F1", "P1_1", "F1", "P1_1", "F1", "P1_1"], [1]], "Sheet1").notes[0];
const imported = Array.from({length: 235}, (_, i) => ({
  name: `${i}/ST1.xlsx`, sheets: [{name: "Sheet1", notes: [note]}],
}));
const groups = notices(imported);
assert.equal(groups.length, 1);
assert.equal(groups[0].type, "note");
assert.equal(groups[0].sources.length, 235);
const restored = notices([{name: "legacy.xlsx", sheets: [{name: "Sheet1", warnings: [note, "缺少缓存值"], notes: [note]}]}]);
assert.equal(restored.length, 2);
assert.equal(restored[0].sources.length, 1);
assert.equal(restored[0].type, "note");
assert.equal(restored[1].type, "warning");
console.log("PASS: 235 identical format notes grouped once, old workspace warnings migrated, real warnings retained.");
