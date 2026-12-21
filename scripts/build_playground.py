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
from functools import cache
from pathlib import Path
from typing import Any
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from sbmlutils.console import console

ROOT = Path(__file__).resolve().parents[1]
PYODIDE = "315.0.0-alpha.3"
PYODIDE_TAG = "315.0.0a3"
INTEGRITY = "i6VkYJ6UWVFbo5VO2NHPIcCGrXyLjyl6180sSe1SbkgxrMxiuL3s4kk621PVIwvBuqaSQyi6pTC8CXTcOsc93Q=="
# The npm tarball names the licence but does not include licence texts.
LICENSES = {
    "pyodide-LICENSE.txt": (
        f"pyodide/pyodide/{PYODIDE_TAG}/LICENSE",
        "1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5",
    ),
    "cpython-LICENSE.txt": (
        "python/cpython/v3.15.2/LICENSE",
        "b0e25a78cffb43f4d92de8b61ccfa1f1f98ecbc22330b54b5251e7b6ba010231",
    ),
}
CORE = "0.5.0"
CORE_SHA256 = "3898d8021b910e471cff0043e473126432ab0eed544c3fe6993cf50cddd9dbf0"
LEGACY_ABI = "cp315-cp315-pyemscripten_2026_5_wasm32.whl"
# The authoring, parsing and validation imports. Desktop-only backends stay lazy.
PACKAGES = (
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
EXAMPLE_MODULES = ("templates.py", "repressilator.py")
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


CORE_FILES = ("index.mjs", "runtime/sbmlutils-core.wasm", "LICENSE")


def _extract(directory: Path, data: bytes, files: tuple[str, ...]) -> None:
    """Extract only the required regular files from an authenticated archive."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for name in files:
            member = archive.extractfile(f"package/{name}")
            if member is None:
                raise ValueError(f"Missing runtime file: {name}")
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(member.read())


def runtime(directory: Path) -> None:
    """Bundle the pinned browser runtime and the matching Rust SBML engine."""
    url = f"https://registry.npmjs.org/pyodide/-/pyodide-{PYODIDE}.tgz"
    with urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha512(data).digest() != base64.b64decode(INTEGRITY):
        raise ValueError(f"Unexpected digest for {url}")
    _extract(directory, data, RUNTIME_FILES)
    for name, (path, sha256) in LICENSES.items():
        license_url = f"https://raw.githubusercontent.com/{path}"
        with urlopen(license_url, timeout=60) as response:
            license_text = response.read()
        if hashlib.sha256(license_text).hexdigest() != sha256:
            raise ValueError(f"Unexpected digest for {license_url}")
        (directory / name).write_bytes(license_text)
    core_url = (
        "https://github.com/matthiaskoenig/sbmlsim-core/releases/download/"
        f"sbmlutils-core-v{CORE}/sbmlutils-core-{CORE}.tgz"
    )
    with urlopen(core_url, timeout=60) as response:  # noqa: S310
        data = response.read()
    if hashlib.sha256(data).hexdigest() != CORE_SHA256:
        raise ValueError(f"Unexpected digest for {core_url}")
    _extract(directory / "core", data, CORE_FILES)


@cache
def _locked_packages() -> list[dict[str, Any]]:
    return tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]


def _wheel(package: str, suffix: str) -> dict[str, Any]:
    """Select a PyPI wheel and hash from the lock file."""
    (entry,) = [p for p in _locked_packages() if p["name"] == package]
    (wheel,) = [w for w in entry["wheels"] if w["url"].endswith(suffix)]
    if not wheel["url"].startswith("https://files.pythonhosted.org/"):
        raise ValueError(f"Unexpected wheel source for {package}")
    return wheel


def wheels(directory: Path) -> list[str]:
    """Build the current checkout and verify each browser dependency against uv.lock."""
    names = []
    for package in PACKAGES:
        wheel = _wheel(package, "-none-any.whl")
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
    snippets = {
        label: (ROOT / f"examples/{path}.py")
        .read_text(encoding="utf-8")
        .partition('if __name__ == "__main__":')[0]
        .strip()
        for label, path in EXAMPLES.items()
    }
    snippets["Repressilator"] = (
        "from examples.repressilator import repressilator\n\nmodel = repressilator()"
    )
    return snippets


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
    legacy = _wheel("python-libsbml", LEGACY_ABI)
    manifest = {
        "pyodide": PYODIDE,
        "pyodideVersion": PYODIDE_TAG,
        "core": CORE,
        "wheels": names,
        "commit": os.getenv("GITHUB_SHA"),
        "legacy": {
            "url": legacy["url"],
            "sha256": legacy["hash"].removeprefix("sha256:"),
        },
    }
    shutil.copyfile(
        ROOT / "scripts/playground_bridge.py", directory / "sbmlutils_core.py"
    )
    (directory / "runtime.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "examples.json").write_text(json.dumps(examples()), encoding="utf-8")
    for name in EXAMPLE_MODULES:
        shutil.copyfile(ROOT / "examples" / name, directory / name)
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
            "footer.mjs",
            "footer.css",
        ):
            bundle.write(ROOT / "docs/playground" / name, name)
        for name in (
            *RUNTIME_FILES,
            *(f"core/{name}" for name in CORE_FILES),
            "sbmlutils_core.py",
            *LICENSES,
            *names,
            "runtime.json",
            "editor.mjs",
            "editor-licenses.txt",
            "examples.json",
            *EXAMPLE_MODULES,
            "runner.py",
        ):
            bundle.write(directory / name, name)
    console.print(f"Built Pyodide {PYODIDE} scratchpad in {directory}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "site/playground")
    build(parser.parse_args().output)
