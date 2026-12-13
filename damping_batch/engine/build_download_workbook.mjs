import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";


function parseArgs(argv) {
  const args = {};
  for (let index = 2; index < argv.length; index += 2) {
    const key = argv[index];
    const value = argv[index + 1];
    if (!key?.startsWith("--") || value === undefined) {
      throw new Error(`Invalid argument near ${key ?? "end of command"}`);
    }
    args[key.slice(2)] = value;
  }
  for (const required of ["reviewed", "output", "node-modules"]) {
    if (!args[required]) throw new Error(`Missing --${required}`);
  }
  return args;
}


const args = parseArgs(process.argv);
const artifactEntry = path.join(
  path.resolve(args["node-modules"]),
  "@oai",
  "artifact-tool",
  "dist",
  "artifact_tool.mjs",
);
const { SpreadsheetFile, Workbook } = await import(pathToFileURL(artifactEntry).href);
const reviewed = JSON.parse(await fs.readFile(path.resolve(args.reviewed), "utf8"));
const manifest = args.manifest
  ? JSON.parse(await fs.readFile(path.resolve(args.manifest), "utf8"))
  : { specs: {} };
const outputPath = path.resolve(args.output);
const previewDir = args["preview-dir"] ? path.resolve(args["preview-dir"]) : null;
const currents = ["0.03A", "1.1A", "1.9A"];
const speeds = [0.052, 0.131, 0.262, 0.393, 0.524, 1.048];
const positionLabel = reviewed.scope.product === "前减振器" ? "前减" : "后减";
const workbook = Workbook.create();
const previews = [];

function passResults(results, indexes = null) {
  const selected = indexes ? indexes.map((index) => results[index]) : results;
  return selected.every((result) => result && (result.decisionResult ?? result.result) === "pass");
}

function statusText(value) {
  return value ? "✓ 合格" : "× 不合格";
}

for (const [currentIndex, current] of currents.entries()) {
  const sheet = workbook.worksheets.add(`${positionLabel}${current}`);
  const products = [...reviewed.products].sort((a, b) => a.damperId.localeCompare(b.damperId));
  const firstResults = products[0]?.currents[current]?.results ?? [];
  const specs = manifest.specs[current] ?? {
    Upper: firstResults.map((result) => result.usl),
    Nominal: firstResults.map((result) => (result.lsl + result.usl) / 2),
    Lower: firstResults.map((result) => result.lsl),
  };
  const lastRow = 7 + products.length;

  sheet.showGridLines = false;
  sheet.tabColor = ["#168C8C", "#245E8A", "#5F6FA8"][currentIndex];
  sheet.mergeCells("A1:A2");
  sheet.mergeCells("B1:B2");
  sheet.mergeCells("C1:C2");
  sheet.mergeCells("D1:I1");
  sheet.mergeCells("J1:J2");
  sheet.mergeCells("K1:P1");
  sheet.mergeCells("Q1:Y1");
  const otherCurrents = currents.filter((item) => item !== current);
  const statusHeaders = [
    `${current} 两速`, `${current} 全速`,
    `${otherCurrents[0]} 两速`, `${otherCurrents[0]} 全速`,
    `${otherCurrents[1]} 两速`, `${otherCurrents[1]} 全速`,
    "两电两速", "两电全速", "全电全速",
  ];
  sheet.getRange("A1:Y2").values = [[
    "序号", "产品编号", "电流", `${positionLabel}复原 Rebound [N]`, null, null, null, null, null, "", `${positionLabel}压缩 Compression [N]`, null, null, null, null, null, "判定结果", null, null, null, null, null, null, null, null,
  ], [
    null, null, null, ...speeds, null, ...speeds, ...statusHeaders,
  ]];
  sheet.getRange("A3:Y3").values = [[
    "规格", "规格范围", "单位", ...speeds.map(() => "N"), "", ...speeds.map(() => "N"), ...statusHeaders.map(() => ""),
  ]];
  const specRows = ["Upper", "Nominal", "Lower"].map((label) => [
    "规格", label, "N", ...specs[label].slice(0, 6), "", ...specs[label].slice(6), ...statusHeaders.map(() => ""),
  ]);
  sheet.getRange("A4:Y6").values = specRows;
  sheet.getRange("A7:Y7").values = [[
    "序号", "产品编号", "电流", ...speeds, "", ...speeds, ...statusHeaders,
  ]];

  const dataRows = products.map((product, index) => {
    const results = product.currents[current].results;
    const perCurrent = Object.fromEntries(currents.map((item) => {
      const itemResults = product.currents[item].results;
      return [item, {
        two: passResults(itemResults, [1, 4, 7, 10]),
        full: passResults(itemResults),
      }];
    }));
    return [
      index + 1,
      product.damperId,
      current,
      ...results.slice(0, 6).map((result) => result.value),
      "",
      ...results.slice(6).map((result) => result.value),
      statusText(perCurrent[current].two), statusText(perCurrent[current].full),
      statusText(perCurrent[otherCurrents[0]].two), statusText(perCurrent[otherCurrents[0]].full),
      statusText(perCurrent[otherCurrents[1]].two), statusText(perCurrent[otherCurrents[1]].full),
      statusText(product.twoCurrentTwoSpeedPass), statusText(product.twoCurrentFullSpeedPass),
      statusText(product.fullCurrentFullSpeedPass),
    ];
  });
  sheet.getRangeByIndexes(7, 0, dataRows.length, 25).values = dataRows;

  const fullRange = sheet.getRange(`A1:Y${lastRow}`);
  fullRange.format.font = { name: "Arial", size: 10, color: "#18324B" };
  fullRange.format.verticalAlignment = "center";
  sheet.getRange("A1:Y2").format = {
    fill: "#1E557D",
    font: { name: "Arial", size: 10, bold: true, color: "#FFFFFF" },
    horizontalAlignment: "center",
    verticalAlignment: "center",
    borders: { preset: "all", style: "thin", color: "#FFFFFF" },
  };
  sheet.getRange("A3:Y3").format = {
    fill: "#DCE8F0",
    font: { name: "Arial", size: 10, bold: true, color: "#31546D" },
    horizontalAlignment: "center",
    verticalAlignment: "center",
    borders: { preset: "all", style: "thin", color: "#C8D7E1" },
  };
  sheet.getRange("A4:Y6").format = {
    fill: "#F3F7FA",
    font: { name: "Arial", size: 10, color: "#31546D" },
    horizontalAlignment: "right",
    verticalAlignment: "center",
    borders: { preset: "all", style: "thin", color: "#DCE5EC" },
  };
  sheet.getRange("A7:Y7").format = {
    fill: "#EAF2F7",
    font: { name: "Arial", size: 10, bold: true, color: "#31546D" },
    horizontalAlignment: "center",
    verticalAlignment: "center",
    borders: { preset: "all", style: "thin", color: "#D0DEE7" },
  };
  sheet.getRange(`A8:Y${lastRow}`).format.borders = {
    insideHorizontal: { style: "thin", color: "#E7EEF3" },
    bottom: { style: "thin", color: "#D0DEE7" },
  };
  sheet.getRange(`A8:A${lastRow}`).format.horizontalAlignment = "right";
  sheet.getRange(`B8:B${lastRow}`).format.horizontalAlignment = "left";
  sheet.getRange(`C8:P${lastRow}`).format.horizontalAlignment = "right";
  sheet.getRange(`Q8:Y${lastRow}`).format.horizontalAlignment = "center";
  sheet.getRange(`A4:A6`).format.horizontalAlignment = "left";
  sheet.getRange(`B4:B6`).format.horizontalAlignment = "left";
  sheet.getRange("D4:I4").format.numberFormat = "#,##0";
  sheet.getRange("K4:P4").format.numberFormat = "#,##0";
  sheet.getRange("D5:I5").format.numberFormat = "#,##0.0";
  sheet.getRange("K5:P5").format.numberFormat = "#,##0.0";
  sheet.getRange("D6:I6").format.numberFormat = "#,##0";
  sheet.getRange("K6:P6").format.numberFormat = "#,##0";
  sheet.getRange(`A8:A${lastRow}`).format.numberFormat = "#,##0";
  sheet.getRange(`D8:I${lastRow}`).format.numberFormat = "#,##0";
  sheet.getRange(`K8:P${lastRow}`).format.numberFormat = "#,##0";

  sheet.getRange(`A8:P${lastRow}`).format.rowHeight = 20;
  sheet.getRange("A1:P2").format.rowHeight = 24;
  sheet.getRange("A:A").format.columnWidth = 8;
  sheet.getRange("B:B").format.columnWidth = 34;
  sheet.getRange("C:C").format.columnWidth = 10;
  sheet.getRange("D:I").format.columnWidth = 11;
  sheet.getRange("J:J").format.columnWidth = 3;
  sheet.getRange("K:P").format.columnWidth = 11;
  sheet.getRange("Q:V").format.columnWidth = 13;
  sheet.getRange("W:Y").format.columnWidth = 14;
  sheet.freezePanes.freezeRows(7);
  sheet.freezePanes.freezeColumns(2);

  const resultRange = sheet.getRange(`Q8:Y${lastRow}`);
  resultRange.conditionalFormats.add("containsText", { text: "✓ 合格", format: { fill: "#E5F4ED", font: { bold: true, color: "#26724F" } } });
  resultRange.conditionalFormats.add("containsText", { text: "× 不合格", format: { fill: "#FBEAEA", font: { bold: true, color: "#A94444" } } });
  const dataTable = sheet.tables.add(`A7:Y${lastRow}`, true, `DamperData${currentIndex + 1}`);
  dataTable.style = "TableStyleMedium2";
  dataTable.showFilterButton = true;

  for (let productIndex = 0; productIndex < products.length; productIndex += 1) {
    const results = products[productIndex].currents[current].results;
    for (let resultIndex = 0; resultIndex < results.length; resultIndex += 1) {
      const result = results[resultIndex];
      if (result.result === "pass") continue;
      const columnIndex = resultIndex < 6 ? 3 + resultIndex : 10 + resultIndex - 6;
      const cell = sheet.getCell(7 + productIndex, columnIndex);
      cell.format.font = {
        name: "Arial",
        size: 10,
        bold: true,
        color: result.result === "above" ? "#7543A5" : result.result === "below" ? "#C55252" : "#A86918",
      };
    }
  }

  if (previewDir) {
    await fs.mkdir(previewDir, { recursive: true });
    const preview = await workbook.render({
      sheetName: sheet.name,
      range: `A1:Y${Math.min(lastRow, 20)}`,
      scale: 1.2,
      format: "png",
    });
    const previewPath = path.join(previewDir, `${sheet.name}.png`);
    await fs.writeFile(previewPath, new Uint8Array(await preview.arrayBuffer()));
    previews.push(previewPath);
  }
}

workbook.recalculate();
await fs.mkdir(path.dirname(outputPath), { recursive: true });
const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
const dir = path.dirname(outputPath);
const base = path.basename(outputPath);
try {
  for (const name of await fs.readdir(dir)) {
    if (name.endsWith(".inspect.ndjson") && (name === `${base}.inspect.ndjson` || name.startsWith(base))) {
      await fs.unlink(path.join(dir, name)).catch(() => {});
    }
  }
} catch {
  // Sidecar cleanup is best-effort; the xlsx itself is the deliverable.
}
console.log(JSON.stringify({
  output: outputPath,
  bytes: (await fs.stat(outputPath)).size,
  sheets: currents.map((current) => `${positionLabel}${current}`),
  products: reviewed.scope.productCount,
  previews,
}, null, 2));
process.exit(0);
