import {resource} from "./runtime.mjs";

const docs = "https://matthiaskoenig.github.io/";
const github = "https://github.com/matthiaskoenig/";
const repository = github + "sbmlutils";

function link(label, href) {
  const anchor = document.createElement("a");
  anchor.href = href;
  anchor.textContent = label;
  anchor.target = "_blank";
  anchor.rel = "noopener";
  return anchor;
}

function library(label, href, version, releases) {
  const part = document.createElement("span");
  part.append(link(label, href));
  if (version) part.append(" ", link(version, releases + encodeURIComponent(version)));
  return part;
}

// Keep the lab's disclaimer and links even if the browser runtime fails to load.
export function labFooter() {
  const footer = document.createElement("footer");
  footer.className = "sp-lab";
  footer.innerHTML = `
    <p>A research tool, provided as is.</p>
    <p class="sp-lab-line">
      <span>built with <span data-libraries></span> · <span data-repository></span></span>
      <span>© 2017-2026 Matthias König · <span data-lab></span></span>
    </p>`;
  footer.querySelector("[data-repository]").append(link("GitHub", repository), " (MIT)");
  footer.querySelector("[data-lab]").append(link("livermetabolism.com", "https://livermetabolism.com"));

  const built = footer.querySelector("[data-libraries]");
  built.append(link("sbmlutils", docs + "sbmlutils/"));
  resource("runtime.json").then(JSON.parse).then(({wheels, commit, core, pyodideVersion}) => {
    const version = name => wheels.find(file => file.startsWith(name + "-"))?.split("-")[1];
    const app = library("sbmlutils", docs + "sbmlutils/", version("sbmlutils"), repository + "/releases/tag/");
    if (commit) app.append(" (", link(commit.slice(0, 7), repository + "/commit/" + encodeURIComponent(commit)), ")");
    built.replaceChildren(
      app, ", ",
      library("sbmlutils-core", docs + "sbmlutils/rust-coverage/", core,
        github + "sbmlsim-core/releases/tag/sbmlutils-core-v"), ", ",
      library("pymetadata", docs + "pymetadata/", version("pymetadata"),
        github + "pymetadata/releases/tag/"), ", ",
      library("Pyodide", "https://pyodide.org/", pyodideVersion, "https://github.com/pyodide/pyodide/releases/tag/"),
    );
  }).catch(() => {
    // The scratchpad reports a missing runtime in its status area.
  });
  return footer;
}
