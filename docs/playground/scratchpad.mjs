import {labFooter} from "./footer.mjs";
import {Execution} from "./execution.mjs";
import {resource} from "./runtime.mjs";

const uploadCode = `# A fresh, immutable Level 3 snapshot is available on each run.
model = uploaded
print(len(model.xml), "characters of SBML")

# Edit an existing parameter by its SId.
# model = uploaded.edit([{"op": "set_name", "id": "k", "name": "Rate"}])`;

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
    this.events.abort();
    this.execution?.stop();
    this.editor?.destroy();
    this.classList.remove("sp-expanded");
  }

  async connectedCallback() {
    this.events = new AbortController();
    const {signal} = this.events;
    this.innerHTML = `
      <div class="sp-tools">
        <select aria-label="Example model" disabled></select>
        <input type="file" accept=".xml,.sbml,application/xml,text/xml" hidden>
        <button data-upload disabled>Open SBML</button>
        <button data-reset disabled>Reset</button>
        <button data-validation aria-haspopup="dialog">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <path d="M1 4h3m4 0h7M1 12h7m4 0h3M8 4a2 2 0 1 1-4 0 2 2 0 1 1 4 0m4 8a2 2 0 1 1-4 0 2 2 0 1 1 4 0" fill="none" stroke="currentColor" stroke-width="1.5"/>
          </svg>Validation
        </button>
        <button data-screen aria-pressed="false">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <path d="M1 6V1h5m4 0h5v5m0 4v5h-5m-4 0H1v-5" fill="none" stroke="currentColor" stroke-width="1.6"/>
          </svg><span>Full screen</span>
        </button>
      </div>
      <dialog aria-label="Validation options">
        <strong>Validation options</strong>
        <div class="sp-presets">
          <button data-preset="full">Full · All checks</button>
          <button data-preset="fast">Fast · Skip units</button>
        </div>
        <div class="sp-checks">
          <label><input type="checkbox" name="units_consistency">Units</label>
          <label><input type="checkbox" name="identifier_consistency">Identifiers</label>
          <label><input type="checkbox" name="internal_consistency">Internal consistency</label>
          <label><input type="checkbox" name="general_consistency">General consistency</label>
          <label><input type="checkbox" name="mathml_consistency">MathML</label>
          <label><input type="checkbox" name="sbo_consistency">SBO terms</label>
          <label><input type="checkbox" name="overdetermined_model">Overdetermined model</label>
          <label><input type="checkbox" name="modeling_practice">Modeling practice</label>
          <label><input type="checkbox" name="specification_checks">Specification rules</label>
          <label><input type="checkbox" name="comp_flat_model">Flattened comp model</label>
        </div>
        <div class="sp-actions">
          <span></span>
          <button data-cancel>Cancel</button>
          <button data-apply>Apply</button>
        </div>
      </dialog>
      <div class="sp-workspace">
        <div class="sp-source">
          <div class="sp-tools">
            <strong>Python</strong>
            <label><input data-live type="checkbox" checked disabled> Live</label>
            <button data-run title="Ctrl / ⌘ + Enter" disabled>▶ Run</button>
          </div>
          <div class="sp-editor"></div>
        </div>
        <section aria-label="Model output">
          <div class="sp-tools">
            <button data-tab="report" aria-pressed="true">Model</button>
            <button data-tab="sbml">SBML</button>
            <button data-tab="messages">Console</button>
            <button data-download disabled>Save SBML</button>
          </div>
          <div class="sp-results">
            <pre class="sp-error" role="alert" hidden></pre>
            <button data-convert hidden>Load libSBML and convert to Level 3</button>
            <div data-panel="report">
              <div data-skipped hidden></div>
              <pre tabindex="0" aria-label="Model diagram"></pre>
              <details hidden><summary></summary><pre tabindex="0"></pre></details>
            </div>
            <pre data-panel="sbml" tabindex="0" aria-label="Generated SBML" hidden></pre>
            <pre data-panel="messages" tabindex="0" aria-label="Python output" hidden></pre>
          </div>
        </section>
      </div>
      <div class="sp-status">
        <span role="status">Loading editor…</span><kbd>Ctrl / ⌘ + Enter</kbd>
      </div>`;
    this.append(labFooter());
    const el = selector => this.querySelector(selector);
    const select = el("select"), live = el("[data-live]"), file = el("[type=file]");
    const run = el("[data-run]"), save = el("[data-download]"), screen = el("[data-screen]");
    const status = el("[role=status]"), error = el("[role=alert]");
    const xml = el("[data-panel=sbml]"), results = el(".sp-results");
    const drafts = new Map();
    const convert = el("[data-convert]");
    let examples, uploaded, tab = "report", tools, outputXML, convertLegacy = false;
    let runId = 0, disabled = [];

    const show = name => {
      tab = name;
      if (tab === "sbml" && error.hidden && outputXML && !xml.childNodes.length) {
        tools.showXML(xml, outputXML);
      }
      for (const button of this.querySelectorAll("[data-tab]")) {
        button.setAttribute("aria-pressed", String(button.dataset.tab === tab));
      }
      for (const panel of this.querySelectorAll("[data-panel]")) {
        panel.hidden = panel.dataset.panel !== tab || !error.hidden;
      }
    };
    const message = (text, outcome = "") => {
      status.dataset.outcome = outcome;
      status.textContent = text;
    };
    const diagram = el("[data-panel=report] > pre");
    const update = data => {
      if (data.report) {
        if (!save.disabled) diagram.replaceChildren(...reportNodes(data.report));
        return;
      }
      run.textContent = data.status ? "■ Stop" : "▶ Run";
      run.toggleAttribute("data-running", Boolean(data.status));
      if (data.superseded) return;
      if (data.status) {
        message(data.status, "running");
        return;
      }
      results.removeAttribute("aria-busy");
      convert.hidden = !data.legacy;
      if (data.error) {
        save.disabled = true;
        if (data.legacy) {
          error.textContent = "This is a Level 1 or 2 file. Download the optional converter to upgrade a copy locally.";
        } else if (tools) tools.showTraceback(error, data.error);
        else error.textContent = data.error;
        error.hidden = false;
        show(tab);
        message(data.legacy ? "Legacy SBML" : "Could not run model", "issues");
        return;
      }
      const result = data.result;
      const issues = result.errors + result.warnings;
      const count = (n, kind) => `${n} ${kind}${n === 1 ? "" : "s"}`;
      const partial = result.skipped.length > 0;
      const coverage = (result.backend === "rust" ? "Rust" : "libSBML") + (partial ? " (partial)" : "");
      message(`${count(result.errors, "error")} · ${count(result.warnings, "warning")} · ${coverage}`,
        issues ? "issues" : partial ? "partial" : "ok");
      el("[data-skipped]").hidden = !partial;
      el("[data-skipped]").textContent = "Skipped checks: " + result.skipped.join(", ");
      diagram.replaceChildren(...reportNodes(result.report));
      el("details").hidden = !issues;
      el("summary").textContent = `All validation findings (${issues})`;
      el("details pre").textContent = result.findings.join("\n\n");
      el("[data-panel=messages]").textContent = result.messages || "No console output.";
      this.editor.complete(result.symbols);
      if (outputXML !== result.sbml) {
        outputXML = result.sbml;
        xml.replaceChildren();
      }
      save.disabled = false;
      reflow();
      error.hidden = true;
      show(tab);
    };

    const size = () => ({
      width: Math.min(110, Math.max(32, Math.floor((results.clientWidth - 36) / 8.5))),
      dark: document.body.dataset.mdColorScheme === "slate",
    });
    let lastSize;
    const execution = this.execution = new Execution(() => {
      lastSize = size();
      return {
        runId, disabled, convert: convertLegacy && select.value === "upload",
        code: this.editor.text(),
        xml: select.value === "upload" ? uploaded : null,
        ...lastSize,
      };
    }, update);

    // Repaint the existing snapshot when the theme or available width changes.
    // A height change from rendering a longer report must not cause another run.
    function reflow() {
      if (save.disabled) return;
      const next = size();
      if (next.width === lastSize.width && next.dark === lastSize.dark) return;
      lastSize = next;
      execution.reflow(next);
    }
    const observer = new ResizeObserver(reflow);
    observer.observe(results);
    const theme = new MutationObserver(reflow);
    theme.observe(document.body, {attributes: true, attributeFilter: ["data-md-color-scheme"]});
    signal.addEventListener("abort", () => { observer.disconnect(); theme.disconnect(); });

    const schedule = delay => {
      save.disabled = true;
      results.setAttribute("aria-busy", "true");
      message("Updating…", "running");
      execution.schedule(delay);
    };
    const change = (immediate = false) => {
      runId++;
      if (live.checked || immediate) return schedule(immediate ? 0 : 450);
      save.disabled = true;
      execution.invalidate();
      results.removeAttribute("aria-busy");
      message("Live paused · Run to update");
    };
    const load = () => {
      const key = select.value;
      outputXML = undefined;
      convert.hidden = true;
      this.editor.load(drafts.get(key) ?? (key === "upload" ? uploadCode : examples[key]));
      error.hidden = true;
      for (const pre of results.querySelectorAll("pre")) pre.textContent = "";
      el("[data-skipped]").hidden = true;
      el("details").hidden = true;
      el("details").open = false;
      show("report");
      change(key === "upload");
    };
    run.onclick = () => {
      if (execution.active === null) return change(true);
      execution.stop();
      results.removeAttribute("aria-busy");
      update({superseded: true});
      message("Stopped · Run to restart");
    };
    live.onchange = () => {
      if (save.disabled) change();
    };
    const dialog = el("dialog");
    const checks = [...dialog.querySelectorAll("input")];
    const omitted = () => checks.filter(c => !c.checked).map(c => c.name);
    const preset = keys => !keys.length ? "full" :
      keys.length === 1 && keys[0] === "units_consistency" ? "fast" : "custom";
    const refresh = () => {
      const keys = omitted();
      for (const button of dialog.querySelectorAll("[data-preset]")) {
        button.setAttribute("aria-pressed", String(button.dataset.preset === preset(keys)));
      }
      el(".sp-actions span").textContent = `${checks.length - keys.length} of ${checks.length} selected`;
    };
    const choose = keys => {
      for (const check of checks) check.checked = !keys.includes(check.name);
      refresh();
    };
    el("[data-validation]").onclick = () => {
      choose(disabled);
      dialog.showModal();
    };
    dialog.onchange = refresh;
    el("[data-preset=full]").onclick = () => choose([]);
    el("[data-preset=fast]").onclick = () => choose(["units_consistency"]);
    el("[data-cancel]").onclick = () => dialog.close();
    el("[data-apply]").onclick = () => {
      dialog.close();
      const next = omitted();
      if (next.join() === disabled.join()) return;
      disabled = next;
      el("[data-validation]").dataset.mode = preset(disabled);
      // Recheck the latest run, but never execute unreviewed edits while paused.
      if (!save.disabled || results.hasAttribute("aria-busy")) schedule(0);
    };
    select.onchange = load;
    el("[data-reset]").onclick = () => {
      drafts.delete(select.value);
      load();
    };
    convert.onclick = () => {
      convertLegacy = true;
      convert.hidden = true;
      change(true);
    };
    el("[data-upload]").onclick = () => file.click();
    file.onchange = async () => {
      const selected = file.files[0];
      if (!selected) return;
      file.value = "";
      try {
        if (selected.size > 5 * 1024 ** 2) throw new Error("Choose an SBML file up to 5 MiB.");
        convertLegacy = false;
        uploaded = new TextDecoder("utf-8", {fatal: true}).decode(await selected.arrayBuffer());
        el('option[value="upload"]')?.remove();
        select.add(new Option(selected.name, "upload", true, true));
        drafts.delete("upload");
        load();
      } catch (e) {
        execution.stop();
        update({error: e.message});
      }
    };
    save.onclick = () => {
      const link = document.createElement("a");
      link.download = "model.xml";
      link.href = URL.createObjectURL(new Blob([outputXML], {type: "application/xml"}));
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
    for (const button of this.querySelectorAll("[data-tab]")) {
      button.onclick = () => show(button.dataset.tab);
    }

    const layout = () => {
      const expanded = document.fullscreenElement === this || this.classList.contains("sp-expanded");
      screen.setAttribute("aria-pressed", String(expanded));
      el("[data-screen] span").textContent = expanded ? "Exit full screen" : "Full screen";
    };
    document.addEventListener("fullscreenchange", layout, {signal});
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && !dialog.open && this.classList.contains("sp-expanded")) {
        this.classList.remove("sp-expanded");
        layout();
      }
    }, {signal});
    screen.onclick = async () => {
      if (document.fullscreenElement === this) return document.exitFullscreen();
      if (!this.classList.contains("sp-expanded") && document.fullscreenEnabled) {
        try {
          await this.requestFullscreen();
          return;
        } catch {
          // Some embedded browsers deny native fullscreen. Fill the page instead.
        }
      }
      this.classList.toggle("sp-expanded");
      layout();
    };

    try {
      const [source, editorTools] = await Promise.all([
        resource("examples.json"), import("./editor.mjs"),
      ]);
      if (signal.aborted) return;
      tools = editorTools;
      examples = JSON.parse(source);
      for (const label of Object.keys(examples)) select.add(new Option(label, label));
      this.editor = tools.pythonEditor(el(".sp-editor"), code => {
        drafts.set(select.value, code);
        change();
      }, () => change(true));
      for (const control of [run, select, live, el("[data-upload]"), el("[data-reset]")]) {
        control.disabled = false;
      }
      load();
    } catch (e) {
      update({error: e.message});
    }
  }
}

customElements.define("sbml-scratchpad", Scratchpad);
