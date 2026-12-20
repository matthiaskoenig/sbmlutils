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
  const live = pad.locator("[data-live]");
  const validation = pad.locator("[data-validation]");
  const dialog = pad.locator("dialog");
  const apply = dialog.locator("[data-apply]");
  const status = pad.locator("[role=status]");
  const save = pad.locator("[data-download]");
  const error = pad.locator("[role=alert]");
  const pageErrors = [];
  const legacyRequests = [];
  page.on("request", r => {
    if (r.url().includes("python_libsbml-")) legacyRequests.push(r.url());
  });
  page.on("pageerror", e => pageErrors.push(e.message));

  async function result() {
    await pad.locator("[data-download]:enabled,.sp-results:not([aria-busy]) [role=alert]:visible").waitFor({timeout: 60000});
    if (await error.isVisible()) throw new Error(await error.innerText());
    assert.match(await status.innerText(), /Rust \(partial\)/);
  }
  async function xmlText() {
    const current = await pad.locator("[data-tab][aria-pressed=true]").getAttribute("data-tab");
    await pad.locator("[data-tab=sbml]").click();
    const text = await xml.textContent();
    assert.match(text, /<sbml /);
    await pad.locator(`[data-tab=${current}]`).click();
    return text;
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
  assert.ok(examples.includes("Repressilator"));
  assert.ok(await pad.locator(".sp-lab a").count() >= 5);
  for (const name of examples) {
    await select.selectOption({label: name});
    await result();
    if (name === "Minimal model") {
      // This example deliberately omits units.
      await pad.locator("summary").click();
      assert.match(await pad.locator("details pre").innerText(), /units/);
      const full = await status.innerText();
      await validation.click();
      assert.equal(await dialog.locator("input:checked").count(), 10);
      await dialog.locator("[data-preset=fast]").click();
      assert.ok(!await dialog.getByLabel("Units").isChecked());
      await apply.click();
      await result();
      assert.match(await status.innerText(), /^0 errors.*partial/);
      assert.match(await report.locator("[data-skipped]").innerText(), /Skipped checks: units/);
      assert.ok(await pad.locator("details").isHidden());
      await validation.click();
      await dialog.locator("[data-preset=full]").click();
      await apply.click();
      await result();
      assert.equal(await status.innerText(), full);
    } else {
      assert.match(await pad.locator("[role=status]").innerText(), /^0 errors/);
    }
    if (name === "Repressilator") {
      assert.match(await code.innerText(), /from examples.repressilator import/);
      assert.match(await xmlText(), /<reaction /);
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
  assert.ok(await xml.locator(".tok-typeName").count());
  assert.ok(await xml.locator(".tok-propertyName").count());
  assert.match(await xml.textContent(), /\n    <listOfCompartments>/);
  assert.match(await report.textContent(), /k=0.25/);
  await pad.locator("[data-tab=messages]").click();
  assert.match(await pad.locator("[data-panel=messages]").innerText(), /0.25/);
  // Changing validation in full screen must reuse the exact Python run.
  await replace(changed + "\nimport time\nprint(time.monotonic())");
  await result();
  const messages = pad.locator("[data-panel=messages]");
  const before = await messages.innerText();
  await validation.click();
  await dialog.getByLabel("MathML").uncheck();
  await apply.click();
  await result();
  assert.equal(await messages.innerText(), before);
  assert.match(await status.innerText(), /partial/);
  await validation.click();
  await dialog.getByLabel("MathML").check();
  await dialog.locator("[data-cancel]").click();
  await validation.click();
  assert.ok(!await dialog.getByLabel("MathML").isChecked());
  await dialog.locator("[data-cancel]").click();
  await screen.click();
  await pad.locator('[data-screen][aria-pressed=false]').waitFor();
  const downloading = page.waitForEvent("download");
  await save.click();
  const buffer = await readFile(await (await downloading).path());
  assert.equal(buffer.toString().replace(/>\s+</g, "><").trim(), (await xmlText()).replace(/>\s+</g, "><").trim());

  // A slow previous execution must not overwrite edits made while it ran.
  await replace(changed + "\nimport time\nstart = time.monotonic()\nwhile time.monotonic() - start < 1: pass");
  await run.filter({hasText: "Stop"}).waitFor();
  await replace(changed.replace("0.25,", "0.42,"));
  await result();
  assert.match(await xmlText(), /value="0.42"/);
  assert.match(await pad.locator("[data-panel=messages]").innerText(), /0.42/);
  await replace('raise ValueError("Check <script>")');
  await error.waitFor();
  assert.ok(await error.locator(".tok-string").count());
  assert.ok(await error.locator(".tok-keyword").count());
  assert.ok(await error.locator(".sp-exception").count());
  assert.equal(await error.locator("script").count(), 0);
  await replace("model = (");
  await error.filter({hasText: "SyntaxError"}).waitFor();
  await error.waitFor();
  assert.ok(await save.isDisabled());
  await replace(changed);
  await result();

  await upload("test.xml", buffer);
  await result();
  assert.match(await report.locator("[data-skipped]").innerText(), /mathml/);
  assert.match(await xmlText(), /value="0.25"/);
  await replace((await code.innerText()).replace("# model = uploaded.edit", "model = uploaded.edit"));
  await result();
  assert.match(await xmlText(), /name="Rate"/);

  await select.selectOption("Decay");
  const legacy = `<?xml version="1.0" encoding="UTF-8"?>
    <sbml xmlns="http://www.sbml.org/sbml/level2/version4" level="2" version="4">
      <model id="legacy"/>
    </sbml>`;
  await upload("legacy.xml", Buffer.from(legacy));
  await pad.locator("[data-convert]").waitFor({timeout: 10000});
  assert.equal(legacyRequests.length, 0);
  await pad.locator("[data-convert]").click();
  await pad.locator("[data-download]:enabled").waitFor({timeout: 60000});
  assert.equal(legacyRequests.length, 1);
  await result();
  assert.match(await xmlText(), /level="3" version="2"/);
  await select.selectOption("Decay");
  await upload("bad.xml", Buffer.from("<other/>"));
  await error.waitFor();
  assert.match(await error.innerText(), /SBML root/);
  await select.selectOption("Decay");
  await result();
  assert.match(await code.innerText(), /0.25/);
  await live.uncheck();
  await replace("while True: pass");
  await validation.click();
  await dialog.locator("[data-preset=full]").click();
  await apply.click();
  assert.match(await status.innerText(), /Live paused/);
  await code.press("Control+Enter");
  await run.filter({hasText: "Stop"}).click();
  await pad.locator("[data-reset]").click();
  await run.click();
  await result();
  assert.match(await xmlText(), /value="0.1"/);
  assert.doesNotMatch(await report.locator("[data-skipped]").textContent(), /mathml/);
  await replace(original + "\nmodel.reaction.");
  await code.press("Control+Space");
  await pad.locator(".cm-completionLabel").filter({hasText: "loss"}).waitFor();
  await code.press("Escape");
  assert.equal(await page.locator('a[href$="brand/"]').count(), 0);
  const logos = page.locator("img.brand-lockup");
  const root = await page.locator(".md-header").count() ? "images/brand/" : "./";
  assert.equal(await logos.count(), 2);
  for (const logo of await logos.all()) {
    const src = await logo.evaluate(img => img.src);
    assert.ok(src.startsWith(new URL(root, url).href), src);
    await logo.evaluate(img => img.decode());
  }
  assert.deepEqual(pageErrors, []);
  console.log("Verified live edits, validation options, highlighting, full screen, uploads and worker restart.");
} finally {
  await browser.close();
}
