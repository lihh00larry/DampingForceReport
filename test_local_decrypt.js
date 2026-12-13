"use strict";
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

class MockFile extends Blob {
  constructor(parts, name, options = {}) {
    super(parts, {type: options.type || ""});
    this.name = name;
    this.lastModified = options.lastModified || Date.now();
    this.webkitRelativePath = options.webkitRelativePath || "";
  }
}

function load(fetchImpl) {
  const window = {};
  const sandbox = {
    window,
    File: MockFile,
    Blob,
    TextEncoder,
    Uint8Array,
    btoa,
    setTimeout,
    clearTimeout,
    AbortController,
    fetch: fetchImpl,
    DataTransfer: class {},
  };
  vm.runInNewContext(
    fs.readFileSync("static/local-decrypt.js", "utf8"),
    sandbox,
    {filename: "local-decrypt.js"}
  );
  return window.LocalFileDecrypt;
}

(async () => {
  let calls = 0;
  const plain = load(async () => {
    calls++;
    throw new Error("plain files must not contact the agent");
  });
  const ordinary = new MockFile([new Uint8Array([0x50, 0x4b, 0x03, 0x04, 1])], "plain.xlsx");
  assert.strictEqual(await plain.ensurePlain(ordinary), ordinary);
  assert.strictEqual(calls, 0);
  assert.strictEqual(await plain.isEncrypted(ordinary), false);

  const encryptedBytes = new Uint8Array([0x87, 0x7d, 0x1c, 4, 5]);
  const converted = new Uint8Array([0x50, 0x4b, 0x03, 0x04, 1, 2, 3, 4]);
  const decrypting = load(async (url, options = {}) => {
    if (String(url).endsWith("/ping"))
      return new Response(JSON.stringify({ok: true, version: "0.2.0", engine: "excel"}), {status: 200});
    assert.ok(String(url).endsWith("/convert"));
    assert.strictEqual(options.method, "POST");
    assert.ok(options.headers["X-File-Name-B64"]);
    return new Response(converted, {status: 200});
  });
  const encrypted = new MockFile([encryptedBytes], "加密表.xlsx", {
    webkitRelativePath: "目录/加密表.xlsx",
  });
  assert.strictEqual(await decrypting.isEncrypted(encrypted), true);
  const result = await decrypting.ensurePlain(encrypted);
  assert.strictEqual(result.name, encrypted.name);
  assert.strictEqual(result.webkitRelativePath, encrypted.webkitRelativePath);
  assert.deepStrictEqual(new Uint8Array(await result.arrayBuffer()), converted);

  const unavailable = load(async url => {
    if (String(url).endsWith("/ping")) throw new Error("connection refused");
    throw new Error("convert must not be called");
  });
  await assert.rejects(
    unavailable.ensurePlain(new MockFile([encryptedBytes], "encrypted.xlsx")),
    /start-agent\.cmd/
  );
  console.log("local decrypt tests: OK");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
