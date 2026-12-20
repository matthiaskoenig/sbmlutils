"""Bundle the tested sbmlutils wheel and a pinned Pyodide runtime with the site."""

import argparse
import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from sbmlutils.console import console

ROOT = Path(__file__).resolve().parents[1]
PYODIDE = "314.0.8"
# npm integrity of the pyodide distribution. The Python ABI goes with this pin.
INTEGRITY = "74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ=="
ABI = "cp314-cp314-pyemscripten_2026_0_wasm32.whl"
# The authoring, parsing and validation imports. Desktop-only backends stay lazy.
PACKAGES = (
    "python-libsbml",
    "pymetadata",
    "httpx2",
    "httpx2-jsfetch",
    "idna",
    "pint",
    "flexcache",
    "flexparser",
    "platformdirs",
    "typing-extensions",
    "rich",
    "markdown-it-py",
    "mdurl",
    "pygments",
    "defusedxml",
)
EXAMPLES = {
    "Decay": "tutorial/decay",
    "Minimal model": "tutorial/minimal_model",
    "Linear chain": "tutorial/linear_chain",
    "Reaction with units": "reaction_with_units",
    "Assignments": "assignment",
    "Algebraic rule": "algebraic_rule",
}


RUNTIME_FILES = (
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "pyodide-lock.json",
    "python_stdlib.zip",
)


def runtime(directory: Path) -> None:
    """Extract the browser files of the verified npm distribution."""
    url = f"https://registry.npmjs.org/pyodide/-/pyodide-{PYODIDE}.tgz"
    with urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha512(data).digest() != base64.b64decode(INTEGRITY):
        raise ValueError(f"Unexpected digest for {url}")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for name in RUNTIME_FILES:
            member = archive.extractfile(f"package/{name}")
            if member is None:
                raise ValueError(f"Missing runtime file: {name}")
            (directory / name).write_bytes(member.read())


def wheels(directory: Path) -> list[str]:
    """Build the current checkout and verify each browser dependency against uv.lock."""
    packages = {
        p["name"]: p for p in tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    }
    names = []
    for package in PACKAGES:
        suffix = ABI if package == "python-libsbml" else "-none-any.whl"
        (wheel,) = [w for w in packages[package]["wheels"] if w["url"].endswith(suffix)]
        if not wheel["url"].startswith("https://files.pythonhosted.org/"):
            raise ValueError(f"Unexpected wheel source for {package}")
        name = wheel["url"].rsplit("/", 1)[1]
        path = directory / name
        if not path.exists() or path.stat().st_size != wheel["size"]:
            with urlopen(wheel["url"], timeout=60) as response:  # noqa: S310
                path.write_bytes(response.read())
        if f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}" != wheel["hash"]:
            raise ValueError(f"Unexpected digest for {name}")
        names.append(name)
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("Building the browser wheel requires uv.")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([uv, "build", "--wheel", "--out-dir", tmp], cwd=ROOT, check=True)
        (local,) = Path(tmp).glob("sbmlutils-*-py3-none-any.whl")
        shutil.copyfile(local, directory / local.name)
        names.append(local.name)
    return names


def examples() -> dict[str, str]:
    """Load editable example definitions without their command-line entry points."""
    return {
        label: (ROOT / f"examples/{path}.py")
        .read_text(encoding="utf-8")
        .partition('if __name__ == "__main__":')[0]
        .strip()
        for label, path in EXAMPLES.items()
    }


def build(directory: Path) -> None:
    """Create the standalone runtime next to the scratchpad scripts."""
    directory.mkdir(exist_ok=True, parents=True)
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Building the Python editor requires Node.js.")
    subprocess.run(
        [node, ROOT / "scripts/playground/build.mjs", directory], cwd=ROOT, check=True
    )
    runtime(directory)
    names = wheels(directory)
    manifest = {"pyodide": PYODIDE, "wheels": names, "commit": os.getenv("GITHUB_SHA")}
    (directory / "runtime.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "examples.json").write_text(json.dumps(examples()), encoding="utf-8")
    shutil.copyfile(ROOT / "examples/templates.py", directory / "templates.py")
    shutil.copyfile(ROOT / "scripts/playground_runner.py", directory / "runner.py")
    # Distribute exactly the same files as the online scratchpad. Never include
    # an old wheel left behind by a previous build in the output directory.
    with ZipFile(directory / "sbmlutils-pyodide.zip", "w", ZIP_DEFLATED) as bundle:
        bundle.write(ROOT / "scripts/playground.html", "index.html")
        bundle.write(ROOT / "LICENSE", "LICENSE")
        for path in (ROOT / "docs/stylesheets").rglob("*"):
            if path.is_file():
                bundle.write(path, path.relative_to(ROOT / "docs"))
        for image in ("logo.svg", "logo-dark.svg", "favicon.svg"):
            bundle.write(ROOT / "docs/images/brand" / image, image)
        for name in (
            "runtime.mjs",
            "worker.mjs",
            "execution.mjs",
            "scratchpad.mjs",
            "scratchpad.css",
        ):
            bundle.write(ROOT / "docs/playground" / name, name)
        for name in (
            *RUNTIME_FILES,
            *names,
            "runtime.json",
            "editor.mjs",
            "editor-licenses.txt",
            "examples.json",
            "templates.py",
            "runner.py",
        ):
            bundle.write(directory / name, name)
    console.print(f"Built Pyodide {PYODIDE} scratchpad in {directory}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "site/playground")
    build(parser.parse_args().output)
