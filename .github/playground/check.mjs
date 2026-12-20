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
  const code = pad.locator("textarea");
  const xml = pad.locator("[data-panel=sbml]");
  const run = pad.locator("[data-run]");
  const error = pad.locator("[role=alert]");
  async function result() {
    await pad.locator("section:visible,[role=alert]:visible").waitFor({timeout: 60000});
    if (await error.isVisible()) throw new Error(await error.innerText());
    assert.match(await xml.textContent(), /<sbml /);
  }

  await page.goto(url, {waitUntil: "domcontentloaded"});
  await pad.locator("select:enabled").waitFor();
  const examples = await select.locator("option").allTextContents();
  assert.ok(examples.length >= 6);
  for (const name of examples) {
    await select.selectOption({label: name});
    await run.click();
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
  await code.fill((await code.inputValue()).replace("0.1,", "0.25,") + '\nprint("Edited")');
  await code.press("Control+Enter");
  await result();
  assert.match(await pad.locator("[data-panel=report]").textContent(), /k=0.25/);
  await pad.locator("[data-tab=messages]").click();
  assert.match(await pad.locator("[data-panel=messages]").innerText(), /Edited/);
  await pad.locator("[data-tab=sbml]").click();
  assert.match(await xml.innerText(), /value="0.25"/);
  const downloading = page.waitForEvent("download");
  await pad.locator("[data-download]").click();
  const buffer = await readFile(await (await downloading).path());
  assert.equal(buffer.toString(), await xml.textContent());

  await select.selectOption("Linear chain");
  await pad.locator("input").setInputFiles({name: "test.xml", mimeType: "application/xml", buffer});
  await result();
  assert.match(await xml.textContent(), /value="0.25"/);
  await code.fill((await code.inputValue()).replace("# sbml.setName", "sbml.setName"));
  await run.click();
  await result();
  assert.match(await xml.textContent(), /name="My model"/);

  await select.selectOption("Decay");
  const legacy = `<?xml version="1.0" encoding="UTF-8"?>
    <sbml xmlns="http://www.sbml.org/sbml/level2/version4" level="2" version="4">
      <model id="legacy"/>
    </sbml>`;
  await pad.locator("input").setInputFiles({
    name: "legacy.xml", mimeType: "application/xml", buffer: Buffer.from(legacy),
  });
  await result();
  assert.match(await xml.textContent(), /level="3" version="2"/);
  await select.selectOption("Decay");
  await pad.locator("input").setInputFiles({
    name: "bad.xml", mimeType: "application/xml", buffer: Buffer.from("<other/>"),
  });
  await error.waitFor();
  assert.match(await error.innerText(), /SBML root/);
  await select.selectOption("Decay");
  assert.match(await code.inputValue(), /0.25/);
  await code.fill("while True: pass");
  await run.click();
  await run.filter({hasText: "Stop"}).click();
  await pad.locator("[data-reset]").click();
  await run.click();
  await result();
  assert.match(await xml.textContent(), /value="0.1"/);
  console.log("Verified editing, downloads, uploads and worker restart.");
} finally {
  await browser.close();
}
