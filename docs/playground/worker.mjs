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

let ready;
self.onmessage = async ({data}) => {
  try {
    const run = await (ready ??= start());
    postMessage({status: "Running Python and validating SBML…"});
    const result = run(data.code, data.xml ?? undefined, data.dark, data.width);
    try {
      postMessage({result: result.toJs({dict_converter: Object.fromEntries})});
    } finally {
      result.destroy();
    }
  } catch (error) {
    postMessage({error: error.message || String(error)});
  }
};
