// The generated manifest and every dependency come from the same site build.
export async function resource(name) {
  const response = await fetch(new URL(name, import.meta.url));
  if (!response.ok) throw new Error(`Could not load ${name} (HTTP ${response.status}).`);
  return response.text();
}

const converters = new WeakMap();

export async function loadSBMLUtils(progress = () => {}) {
  progress("Loading Python and Rust…");
  const [{loadPyodide}, manifest, bridge, core] = await Promise.all([
    import("./pyodide.mjs"), resource("runtime.json").then(JSON.parse),
    resource("sbmlutils_core.py"),
    import("./core/index.mjs").then(({createSbmlUtils}) => createSbmlUtils()),
  ]);
  const py = await loadPyodide({indexURL: new URL(".", import.meta.url).href});
  if (py.version !== manifest.pyodideVersion) throw new Error("Runtime changed. Refresh this page.");
  progress("Loading sbmlutils…");
  await py.loadPackage(manifest.wheels.map(w => new URL(w, import.meta.url).href));
  // JSON keeps Python definitions independent of JS proxy lifetimes.
  py.registerJsModule("_sbmlutils_wasm", {
    version: manifest.core,
    request(text) {
      try {
        return JSON.stringify({ok: true, result: core.run(JSON.parse(text))});
      } catch (error) {
        return JSON.stringify({ok: false, error: {
          kind: error.kind ?? "request", message: error.message,
        }});
      }
    },
  });
  const site = py.runPython("__import__('sysconfig').get_path('purelib')");
  py.FS.writeFile(`${site}/sbmlutils_core.py`, bridge);
  converters.set(py, {legacy: manifest.legacy});
  return py;
}

// Fetch the optional wheel only after a user requests legacy conversion.
export async function loadLegacyConverter(py) {
  const converter = converters.get(py);
  converter.loading ??= installConverter(py, converter.legacy).catch(error => {
    converter.loading = null;
    throw error;
  });
  return converter.loading;
}

async function installConverter(py, legacy) {
  const response = await fetch(legacy.url);
  if (!response.ok) throw new Error(`Could not load converter (HTTP ${response.status}).`);
  const data = await response.arrayBuffer();
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  const digest = Array.from(hash, byte => byte.toString(16).padStart(2, "0")).join("");
  if (digest !== legacy.sha256) throw new Error("Unexpected converter digest.");
  // Pyodide identifies wheels by filename. The fragment lets it load and
  // asynchronously link the verified bytes without a second network request.
  const blob = URL.createObjectURL(new Blob([data]));
  try {
    await py.loadPackage(blob + "#/" + legacy.url.split("/").pop());
    py.runPython("__import__('libsbml'); None");
  } finally {
    URL.revokeObjectURL(blob);
  }
}
