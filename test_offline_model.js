"use strict";
const assert = require("node:assert/strict");
const {limits, partIdentity, build} = require("./offline_model.js");

assert.deepEqual(partIdentity("0026-3", "pq"), {part: "0026", measurement: 3});
assert.deepEqual(partIdentity("0026", "pq"), {part: "0026", measurement: null});
assert.deepEqual(partIdentity("barcode00026", "summary"), {part: "0026", measurement: null});
assert.deepEqual(partIdentity("26-1", "pq"), {part: "", measurement: null});
assert.deepEqual(limits(" 9.340 ～ 11.420 "), [9.34, 11.42]);
assert.equal(limits("20~1"), null);
assert.equal(limits(null), null);
const metrics = Array.from({length: 4}, (_, i) => ({name: `Q${i}`, value: i * 2 + 1, limit: i * 2 + 2}));
const headers = ["二维码", ...metrics.flatMap(m => [`${m.name}_测量值`, `${m.name}_上下限`])];
const row = (part, range) => [part, ...metrics.flatMap(() => [10, range])];
const books = [
  {name: "a.xlsx", sheets: [{name: "summary", kind: "summary", metrics, rows: [headers, row("barcode0026", "9~11"), row("barcode0040", "9~11"), row("barcode0099", null)]}]},
  {name: "b.xlsx", sheets: [{name: "summary", kind: "summary", metrics, rows: [headers, row("barcode0026", "9.00~11.0"), row("barcode0040", "8~12")]}]},
  {name: "pq.xlsx", sheets: ["0026-1", "0026-2", "0040-1", "0099", "7777-1", "invalid"].map(name => ({name, kind: "pq", rows: [["x", "y"], [1, 2]]}))}
];
const get = (b, s, r, c) => books[b].sheets[s].rows[r][c];
let model = build(books, get);
assert.equal(model.records.length, 11);
assert.equal([...model.products.keys()].filter(k => k.startsWith("[")).length, 2);
const find = (b, s, r) => model.records.find(rec => rec.id === `${b}:${s}:${r}`);
assert.equal(find(0, 0, 1).product, find(1, 0, 1).product);
assert.deepEqual(find(0, 0, 1).related, ["2:0:-1", "2:1:-1"]);
assert.deepEqual(find(2, 0, -1).related, ["0:0:1", "1:0:1"]);
assert.equal(find(2, 0, -1).product, find(0, 0, 1).product);
assert.equal(find(2, 2, -1).product, "ambiguous");
assert.equal(find(2, 2, -1).candidates.length, 2);
assert.equal(find(0, 0, 3).product, "invalid");
assert.equal(find(2, 3, -1).product, "unmatched");
assert.equal(find(2, 4, -1).product, "unmatched");
assert.equal(find(2, 5, -1).part, "");
model = build(books, (b, s, r, c) => b === 1 && s === 0 && r === 2 && c > 0 && c % 2 === 0 ? "9~11" : get(b, s, r, c));
assert.notEqual(model.records.find(r => r.id === "2:2:-1").product, "ambiguous");
assert.equal([...model.products.keys()].filter(k => k.startsWith("[")).length, 1);
model = build(books, (b, s, r, c) => b === 0 && r === 1 && c === 0 ? "barcode1234" : get(b, s, r, c));
assert.deepEqual(model.records.find(r => r.id === "2:0:-1").related, ["1:0:1"]);
console.log("PASS: identifiers, measurement suffixes, normalized limits, cross-file merging, bidirectional many-to-many links, ambiguous/missing products, edit-driven regrouping.");

const uidHeaders = [...headers, "唯一码", "工位号"];
const uidRow = (barcode, testId, range = "9~11") => [...row(barcode, range), testId, "ST1"];
const station = (testId, station = "ST1") => ({
  name: `${testId}/${station}.xlsx`, format: "station-pq", testId, station,
  sheets: ["1900", "1100", "0"].map(current => ({
    name: `${current}mA`, kind: "pq", layout: "current-sheet",
    pairs: [{current, x: 0, y: 1}], rows: [["F1", "P1_1"], [1, 2]],
  })),
});
const uidBooks = [
  station("261027143242333"), station("261027143242820"), station("999999999999999"),
  {name: "summary.xlsx", sheets: [{name: "data", kind: "summary", metrics, rows: [
    uidHeaders,
    uidRow("barcodeA0026", 261027143242333),
    uidRow("barcodeA0026", "261027143242820", "8~12"),
    uidRow("barcodeB0026", "000026"),
  ]}]},
  station("261027143242333", "ST2"), station("000026"),
];
const uidGet = (b, s, r, c) => uidBooks[b].sheets[s].rows[r][c];
let uidModel = build(uidBooks, uidGet);
const uidFind = id => uidModel.records.find(rec => rec.id === id);
assert.equal(uidModel.records.length, 8);
assert.deepEqual(uidFind("0:0:-1").sheets, [0, 1, 2]);
assert.deepEqual(uidFind("0:0:-1").related, ["3:0:1"]);
assert.deepEqual(uidFind("1:0:-1").related, ["3:0:2"]);
assert.deepEqual(uidFind("3:0:1").related, ["0:0:-1", "4:0:-1"]);
assert.deepEqual(uidFind("2:0:-1").related, []);
assert.equal(uidFind("2:0:-1").product, "unmatched");
assert.equal(uidFind("0:0:-1").barcode, "barcodeA0026");
assert.equal(uidFind("5:0:-1").barcode, "barcodeB0026");
assert.notEqual(uidFind("0:0:-1").partKey, uidFind("5:0:-1").partKey);
assert.notEqual(uidFind("0:0:-1").product, uidFind("1:0:-1").product);
uidModel = build(uidBooks, (b, s, r, c) => b === 3 && r === 1 && c === 9 ? "changed" : uidGet(b, s, r, c));
assert.deepEqual(uidFind("0:0:-1").related, []);
uidModel = build(uidBooks, (b, s, r, c) => b === 3 && r === 3 && c === 9 ? "261027143242333" : uidGet(b, s, r, c));
assert.equal(uidFind("0:0:-1").identityConflict, true);
assert.equal(uidFind("0:0:-1").product, "ambiguous");
assert.equal(uidFind("0:0:-1").barcode, "");
const reversedBooks = [...uidBooks].reverse();
const reversedModel = build(reversedBooks, (b, s, r, c) => reversedBooks[b].sheets[s].rows[r][c]);
for (const rec of reversedModel.records.filter(r => r.kind === "pq")) {
  const expectedLinks = rec.testId === "999999999999999" ? 0 : 1;
  assert.equal(rec.related.length, expectedLinks);
}
console.log("PASS: exact UID links in either import order, multiple station files, multiple currents per test, leading zeros, full-barcode identity, same-part retests, unmatched tests, edit-driven relinking and conflicting UID identities.");
const combinedBooks = uidBooks.map((book, b) => b === 0 ? {...book, sheets: [{
  name: "Sheet1", kind: "pq", layout: "combined-currents",
  pairs: [1, 2, 3].map((n, i) => ({current: `电流${n}`, x: 3 + i * 2, y: 4 + i * 2})),
  rows: [["P1_1", "F1", "CA1", "F1", "P1_1", "F1", "P1_1", "F1", "P1_1"], [99, 88, 77, 1, 2, 3, 4, 5, 6]],
}]} : book);
const combinedModel = build(combinedBooks, (b, s, r, c) => combinedBooks[b].sheets[s].rows[r][c]);
const combinedRecord = combinedModel.records.find(r => r.id === "0:0:-1");
assert.deepEqual(combinedRecord.sheets, [0]);
assert.deepEqual(combinedRecord.related, ["3:0:1"]);
assert.equal(combinedRecord.barcode, "barcodeA0026");
assert.equal(combinedRecord.testId, "261027143242333");
assert.equal(combinedModel.records.length, 8);

{
  const {searchTerms, matchesSearch} = require("./offline_model.js");
  const terms = searchTerms(" ST4，261123232217252,\r\nPart A\t0001,st4 ,, ");
  assert.deepEqual(terms, ["st4", "261123232217252", "part a", "0001"]);
  assert.equal(matchesSearch(terms, "", "Station ST4"), true);
  assert.equal(matchesSearch(terms, "", "Test 261123232217252"), true);
  assert.equal(matchesSearch(terms, "", "A PART A barcode"), true);
  assert.equal(matchesSearch(terms, "0001", ""), true);
  assert.equal(matchesSearch(terms, "1000", "Other test 0001"), false);
  assert.equal(matchesSearch(searchTerms(" ,，\n\t "), "", "Anything"), true);
  assert.equal(matchesSearch(searchTerms("Part A"), "", "Part B"), false);
  assert.equal(matchesSearch(searchTerms("0001,0002"), "0002", ""), true);
  console.log("PASS: OR batch search with comma, Chinese comma, newline and tab; deduplication, whitespace, case-insensitivity and exact four-digit matching.");
}

{
  const {curveRowEnd} = require("./offline_model.js");
  const pair = {x: 0, y: 1};
  const rows = [["flow", "pressure"], [0, 0], [1, 2], [0, 0], [3, 4], [0, 0], [0, 0], [null, null]];
  const sheet = {layout: "combined-currents", rows};
  const snapshot = JSON.stringify(rows);
  assert.equal(curveRowEnd(sheet, pair), 5);
  assert.deepEqual(rows.slice(1, curveRowEnd(sheet, pair)), [[0, 0], [1, 2], [0, 0], [3, 4]]);
  assert.equal(JSON.stringify(rows), snapshot);
  assert.equal(curveRowEnd({rows}, pair), rows.length, "Legacy origins must not be trimmed");
  assert.equal(curveRowEnd({...sheet, rows: [["x", "y"], [0, 3]]}, pair), 2);
  assert.equal(curveRowEnd({...sheet, rows: [["x", "y"], [3, 0]]}, pair), 2);
  assert.equal(curveRowEnd({...sheet, rows: [["x", "y"], [0, 0], [0, 0]]}, pair), 1);
  assert.equal(curveRowEnd(sheet, pair, (r, c) => r === 6 && c === 0 ? 9 : rows[r][c]), 7,
    "Editing a padded row must extend the plotted range");
  assert.equal(curveRowEnd({...sheet, rows: [["x", "y"], [null, 0]]}, pair), 2,
    "A partial invalid pair is not padding");
  console.log("PASS: combined-current trailing zero padding omitted without changing raw data, initial/interior origins, zero-axis points, legacy curves or edited rows.");
}

(async () => {
  const {createHash, webcrypto} = require("node:crypto");
  const {fingerprint} = require("./offline_model.js");
  const cases = [
    [], [{name: "中文😀", sheets: []}],
    ...[53, 54, 55, 56, 61, 62, 63, 64, 65, 119, 120, 127, 128, 1000000].map(n => "a".repeat(n)),
    books,
  ];
  for (const data of cases) {
    const expected = createHash("sha256").update(JSON.stringify(data)).digest("hex").slice(0, 20);
    assert.equal(await fingerprint(data, null), expected, "HTTP SHA-256 must match previous fingerprints");
    assert.equal(await fingerprint(data, webcrypto.subtle), expected);
  }
  await assert.rejects(() => fingerprint(books, {digest: async () => { throw new Error("hash failed"); }}), /hash failed/);
  console.log("PASS: HTTP fingerprint fallback matches native SHA-256, UTF-8, block boundaries and large datasets; hashing failures remain explicit.");
})().catch(error => { console.error(error); process.exitCode = 1; });
