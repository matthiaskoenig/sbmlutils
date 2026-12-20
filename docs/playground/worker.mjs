import {loadSBMLUtils, resource} from "./runtime.mjs";

async function start() {
  const [py, templates, runner] = await Promise.all([
    loadSBMLUtils(status => postMessage({status})),
    resource("templates.py"),
    resource("runner.py"),
  ]);
  py.FS.mkdirTree("examples");
  py.FS.writeFile("examples/__init__.py", "");
  py.FS.writeFile("examples/templates.py", templates);
  py.runPython(runner);
  return py.globals.get("run_cell");
}

let ready, snapshot;
self.onmessage = async ({data}) => {
  try {
    if (data.reflow) {
      if (snapshot) postMessage({report: snapshot.report(data.dark, data.width)});
      return;
    }
    const run = await (ready ??= start().catch(error => {
      ready = null;
      throw error;
    }));
    postMessage({status: "Running Python and validating SBML…"});
    snapshot?.destroy();
    snapshot = undefined;
    snapshot = run(data.code, data.xml ?? undefined);
    const result = snapshot.output(data.dark, data.width);
    try {
      postMessage({result: result.toJs({dict_converter: Object.fromEntries})});
    } finally {
      result.destroy();
    }
  } catch (error) {
    postMessage({error: error.message || String(error), reflow: data.reflow});
  }
};
