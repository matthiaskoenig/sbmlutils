// The generated manifest and every dependency come from the same site build.
export async function resource(name) {
  const response = await fetch(new URL(name, import.meta.url));
  if (!response.ok) throw new Error(`Could not load ${name} (HTTP ${response.status}).`);
  return response.text();
}

export async function loadSBMLUtils(progress = () => {}) {
  progress("Loading Python…");
  const [{loadPyodide}, manifest] = await Promise.all([
    import("./pyodide.mjs"), resource("runtime.json").then(JSON.parse),
  ]);
  const py = await loadPyodide({indexURL: new URL(".", import.meta.url).href});
  if (py.version !== manifest.pyodide) throw new Error("Runtime changed. Refresh this page.");
  progress("Loading sbmlutils and libSBML…");
  await py.loadPackage(manifest.wheels.map(w => new URL(w, import.meta.url).href));
  return py;
}
