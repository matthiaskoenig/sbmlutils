import {loadLegacyConverter, loadSBMLUtils, resource} from "./runtime.mjs";

async function start() {
  const [py, templates, repressilator, runner] = await Promise.all([
    loadSBMLUtils(status => postMessage({status})),
    resource("templates.py"),
    resource("repressilator.py"),
    resource("runner.py"),
  ]);
  py.FS.mkdirTree("examples");
  py.FS.writeFile("examples/__init__.py", "");
  py.FS.writeFile("examples/templates.py", templates);
  py.FS.writeFile("examples/repressilator.py", repressilator);
  py.runPython(runner);
  return {py, run: py.globals.get("run_cell")};
}

let ready, snapshot, runId;
self.onmessage = async ({data}) => {
  try {
    if (data.reflow) {
      if (snapshot) postMessage({report: snapshot.report(data.dark, data.width)});
      return;
    }
    const {py, run} = await (ready ??= start().catch(error => {
      ready = null;
      throw error;
    }));
    if (data.convert) {
      postMessage({status: "Loading legacy converter…"});
      await loadLegacyConverter(py);
    }
    if (snapshot && runId === data.runId) {
      postMessage({status: "Validating SBML…"});
      snapshot.revalidate(data.disabled);
    } else {
      postMessage({status: "Running Python and validating SBML…"});
      snapshot?.destroy();
      snapshot = undefined;
      snapshot = run(data.code, data.xml ?? undefined, data.disabled);
      runId = data.runId;
    }
    const result = snapshot.output(data.dark, data.width);
    try {
      postMessage({result: result.toJs({dict_converter: Object.fromEntries})});
    } finally {
      result.destroy();
    }
  } catch (error) {
    postMessage({
      error: error.message || String(error), reflow: data.reflow,
      legacy: error.type === "LegacyConversionRequired",
    });
  }
};
