/** Test the published assets with a real web worker, libSBML and Python. */
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {chromium} from "playwright-core";

const browser = await chromium.launch({channel: "chrome"});
try {
  const page = await browser.newPage();
  const url = process.argv[2] || "http://127.0.0.1:8792/";
  const pad = page.locator("sbml-scratchpad");
  const select = pad.locator("select");
  const code = pad.locator(".cm-content");
  const xml = pad.locator("[data-panel=sbml]");
  const report = pad.locator("[data-panel=report]");
  const run = pad.locator("[data-run]");
  const live = pad.locator("[type=checkbox]");
  const save = pad.locator("[data-download]");
  const error = pad.locator("[role=alert]");
  const pageErrors = [];
  page.on("pageerror", e => pageErrors.push(e.message));

  async function result() {
    await pad.locator("[data-download]:enabled,.sp-results:not([aria-busy]) [role=alert]:visible").waitFor({timeout: 60000});
    if (await error.isVisible()) throw new Error(await error.innerText());
    assert.match(await xml.textContent(), /<sbml /);
  }
  async function replace(text) {
    await code.press("Control+a");
    await page.keyboard.insertText(text);
  }
  async function upload(name, buffer) {
    await pad.locator("[type=file]").setInputFiles({name, mimeType: "application/xml", buffer});
    await page.waitForFunction(() => document.querySelector("sbml-scratchpad select").value === "upload");
  }

  await page.goto(url, {waitUntil: "domcontentloaded"});
  await pad.locator("select:enabled").waitFor();
  await result();
  const original = await code.innerText();
  assert.ok(await live.isChecked());
  assert.ok(await code.locator(".tok-keyword").count());
  assert.ok(await code.locator(".tok-string").count());
  const examples = await select.locator("option").allTextContents();
  assert.ok(examples.length >= 6);
  for (const name of examples) {
    await select.selectOption({label: name});
    await result();
    if (name === "Minimal model") {
      // This example deliberately omits units.
      await pad.locator("summary").click();
      assert.match(await pad.locator("details pre").innerText(), /units/);
    } else {
      assert.match(await pad.locator("[role=status]").innerText(), /^0 errors/);
    }
    console.log("Ran", name);
  }

  await select.selectOption("Decay");
  await result();
  const screen = pad.locator("[data-screen]");
  await screen.click();
  await pad.locator('[data-screen][aria-pressed=true]').waitFor();
  const left = await code.boundingBox(), right = await report.boundingBox();
  assert.ok(right.x >= left.x + left.width - 1);
  await pad.locator("[data-tab=sbml]").click();
  const changed = original.replace("0.1,", "0.25,") + '\nprint(model["k"].value)';
  await replace(changed);
  await result();
  assert.ok(await xml.isVisible());
  assert.match(await xml.innerText(), /value="0.25"/);
  assert.match(await report.textContent(), /k=0.25/);
  await pad.locator("[data-tab=messages]").click();
  assert.match(await pad.locator("[data-panel=messages]").innerText(), /0.25/);
  await screen.click();
  await pad.locator('[data-screen][aria-pressed=false]').waitFor();
  const downloading = page.waitForEvent("download");
  await save.click();
  const buffer = await readFile(await (await downloading).path());
  assert.equal(buffer.toString(), await xml.textContent());

  // A slow previous execution must not overwrite edits made while it ran.
  await replace(changed + "\nimport time\nstart = time.monotonic()\nwhile time.monotonic() - start < 1: pass");
  await run.filter({hasText: "Stop"}).waitFor();
  await replace(changed.replace("0.25,", "0.42,"));
  await result();
  assert.match(await xml.textContent(), /value="0.42"/);
  assert.match(await pad.locator("[data-panel=messages]").innerText(), /0.42/);
  await replace("model = (");
  await error.waitFor();
  assert.ok(await save.isDisabled());
  await replace(changed);
  await result();

  await upload("test.xml", buffer);
  await result();
  assert.match(await xml.textContent(), /value="0.25"/);
  await replace((await code.innerText()).replace("# sbml.setName", "sbml.setName"));
  await result();
  assert.match(await xml.textContent(), /name="My model"/);

  await select.selectOption("Decay");
  const legacy = `<?xml version="1.0" encoding="UTF-8"?>
    <sbml xmlns="http://www.sbml.org/sbml/level2/version4" level="2" version="4">
      <model id="legacy"/>
    </sbml>`;
  await upload("legacy.xml", Buffer.from(legacy));
  await result();
  assert.match(await xml.textContent(), /level="3" version="2"/);
  await select.selectOption("Decay");
  await upload("bad.xml", Buffer.from("<other/>"));
  await error.waitFor();
  assert.match(await error.innerText(), /SBML root/);
  await select.selectOption("Decay");
  await result();
  assert.match(await code.innerText(), /0.25/);
  await live.uncheck();
  await replace("while True: pass");
  await code.press("Control+Enter");
  await run.filter({hasText: "Stop"}).click();
  await pad.locator("[data-reset]").click();
  await run.click();
  await result();
  assert.match(await xml.textContent(), /value="0.1"/);
  // Only the docs site has a brand gallery. Also check the editor in the
  // standalone ZIP, which serves its own logo from the archive root.
  if (await page.locator(".md-header").count()) {
    await page.goto(new URL("brand/", url).href);
    const images = page.locator(".brand-board img");
    assert.ok(await images.count() >= 7);
    for (const image of await images.all()) {
      const src = await image.evaluate(img => img.src);
      assert.ok(src.startsWith(new URL("images/brand/", url).href), src);
      await image.evaluate(img => img.decode());
    }
    console.log("Verified brand gallery images under the project URL.");
  }
  assert.deepEqual(pageErrors, []);
  console.log("Verified live edits, highlighting, full screen, file handling and worker restart.");
} finally {
  await browser.close();
}
