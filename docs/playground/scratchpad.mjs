import {resource} from "./runtime.mjs";

const uploadCode = `# A fresh copy of the uploaded document is available on each run.
model = uploaded
sbml = model.getModel()
print(sbml.getId())

# Try changing the model name, then run again.
# sbml.setName("My model")`;

// Preserve Rich's text and colours. Never insert links, attributes or markup
// from model content or a Python worker into the documentation page.
function reportNodes(html) {
  const template = document.createElement("template");
  template.innerHTML = html;
  return Array.from(template.content.childNodes, node => {
    const span = document.createElement("span");
    span.textContent = node.textContent;
    if (node.nodeName === "SPAN") {
      for (const prop of ["color", "backgroundColor", "fontWeight", "fontStyle"]) {
        span.style[prop] = node.style[prop];
      }
    }
    return span;
  });
}

class Scratchpad extends HTMLElement {
  disconnectedCallback() {
    this.stop();
  }

  async connectedCallback() {
    if (this.querySelector("textarea")) {
      if (this.getAttribute("aria-busy") === "true") this.querySelector("[data-run]").click();
      return;
    }
    this.innerHTML = `
      <div class="sp-tools">
        <select aria-label="Example model" disabled></select>
        <input type="file" accept=".xml,.sbml,application/xml,text/xml" hidden>
        <button data-upload>Open SBML</button>
        <button data-reset>Reset</button>
        <button data-run disabled>▶ Run</button>
      </div>
      <textarea aria-label="Python model definition" rows="19" spellcheck="false"
        autocapitalize="off" autocomplete="off" autocorrect="off" readonly></textarea>
      <div class="sp-status">
        <span role="status">Loading examples…</span><kbd>Ctrl / ⌘ + Enter</kbd>
      </div>
      <pre class="sp-error" role="alert" hidden></pre>
      <section hidden aria-label="Model output">
        <div class="sp-tools">
          <button data-tab="report">Model</button>
          <button data-tab="sbml">SBML</button>
          <button data-tab="messages">Console</button>
          <button data-download>Save SBML</button>
        </div>
        <div data-panel="report">
          <pre tabindex="0" aria-label="Model diagram"></pre>
          <details hidden><summary></summary><pre tabindex="0"></pre></details>
        </div>
        <pre data-panel="sbml" tabindex="0" aria-label="Generated SBML"></pre>
        <pre data-panel="messages" tabindex="0" aria-label="Python output"></pre>
      </section>`;
    const el = selector => this.querySelector(selector);
    const select = el("select"), editor = el("textarea");
    const file = el("input"), run = el("[data-run]");
    const status = el("[role=status]"), error = el("[role=alert]");
    const output = el("section"), reset = el("[data-reset]"), upload = el("[data-upload]");
    const xml = el('[data-panel="sbml"]');
    const drafts = new Map();
    let examples, uploaded, active, busy = false;

    const clear = message => {
      error.hidden = output.hidden = true;
      delete status.dataset.outcome;
      status.textContent = message;
    };
    const setBusy = value => {
      busy = value;
      run.textContent = value ? "■ Stop" : "▶ Run";
      editor.readOnly = select.disabled = upload.disabled = reset.disabled = value;
      this.setAttribute("aria-busy", String(value));
    };
    const fail = message => {
      this.stop();
      setBusy(false);
      clear("Could not run model");
      error.textContent = message;
      error.hidden = false;
    };
    const show = name => {
      this.querySelectorAll("[data-tab]").forEach(button => {
        button.setAttribute("aria-pressed", String(button.dataset.tab === name));
      });
      this.querySelectorAll("[data-panel]").forEach(panel => {
        panel.hidden = panel.dataset.panel !== name;
      });
    };
    const load = () => {
      active = select.value;
      editor.value = drafts.get(active) ?? (active === "upload" ? uploadCode : examples[active]);
      editor.scrollTop = editor.scrollLeft = 0;
      clear("Ready to run");
    };
    const render = result => {
      setBusy(false);
      const issues = result.errors + result.warnings;
      const count = (n, kind) => `${n} ${kind}${n === 1 ? "" : "s"}`;
      status.textContent = `${count(result.errors, "error")} · ${count(result.warnings, "warning")} · libSBML`;
      status.dataset.outcome = issues ? "issues" : "ok";
      el("[data-panel=report] > pre").replaceChildren(...reportNodes(result.report));
      el("details").hidden = !issues;
      el("details").open = false;
      el("summary").textContent = `All validation findings (${issues})`;
      el("details pre").textContent = result.findings.join("\n\n");
      el("[data-panel=messages]").textContent = result.messages || "No console output.";
      xml.textContent = result.sbml;
      output.hidden = false;
      show("report");
      for (const pre of output.querySelectorAll("pre")) pre.scrollTop = pre.scrollLeft = 0;
    };

    run.onclick = () => {
      if (busy) {
        this.stop();
        setBusy(false);
        clear("Stopped");
        return;
      }
      clear("Starting…");
      setBusy(true);
      try {
        this.worker ??= new Worker(new URL("./worker.mjs", import.meta.url), {type: "module"});
        this.worker.onmessage = ({data}) => {
          if (data.status) status.textContent = data.status;
          else if (data.error) fail(data.error);
          else render(data.result);
        };
        this.worker.onerror = e => fail(e.message || "Worker failed. Reload the page and try again.");
        this.worker.postMessage({
          code: editor.value,
          width: Math.min(92, Math.max(32, Math.floor((this.clientWidth - 36) /
            (parseFloat(getComputedStyle(editor).fontSize) * 0.61)))),
          xml: active === "upload" ? uploaded : null,
          dark: document.body.dataset.mdColorScheme === "slate",
        });
      } catch (e) {
        fail(e.message);
      }
    };
    editor.oninput = () => {
      drafts.set(active, editor.value);
      clear("Edited · Run to update");
    };
    editor.onkeydown = event => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        if (!busy) run.click();
      }
    };
    select.onchange = load;
    reset.onclick = () => {
      drafts.delete(active);
      load();
    };
    upload.onclick = () => file.click();
    file.onchange = async () => {
      const selected = file.files[0];
      if (!selected) return;
      file.value = "";
      try {
        if (selected.size > 5 * 1024 ** 2) throw new Error("Choose an SBML file up to 5 MiB.");
        uploaded = new TextDecoder("utf-8", {fatal: true}).decode(await selected.arrayBuffer());
        el('option[value="upload"]')?.remove();
        select.add(new Option(selected.name, "upload", true, true));
        drafts.delete("upload");
        load();
        run.click();
      } catch (e) {
        fail(e.message);
      }
    };
    el("[data-download]").onclick = () => {
      const link = document.createElement("a");
      link.download = "model.xml";
      link.href = URL.createObjectURL(new Blob([xml.textContent], {type: "application/xml"}));
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
    this.querySelectorAll("[data-tab]").forEach(button => {
      button.onclick = () => show(button.dataset.tab);
    });
    try {
      reset.disabled = upload.disabled = true;
      examples = JSON.parse(await resource("examples.json"));
      for (const label of Object.keys(examples)) select.add(new Option(label, label));
      load();
      setBusy(false);
      run.disabled = false;
    } catch (e) {
      fail(e.message);
      run.disabled = upload.disabled = reset.disabled = select.disabled = editor.readOnly = true;
    }
  }

  stop() {
    this.worker?.terminate();
    this.worker = null;
  }
}

customElements.define("sbml-scratchpad", Scratchpad);
