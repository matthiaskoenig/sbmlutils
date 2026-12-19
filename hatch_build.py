"""Bundle the locked Rust wheel privately until the simulator ships its SBML API."""

import os
import tomllib
from importlib.metadata import distribution
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface
from packaging.tags import sys_tags
from packaging.utils import parse_wheel_filename


class RustWheelHook(BuildHookInterface):
    """Reuse an ABI-compatible release without adding a URL to Requires-Dist."""

    def _wheel(self) -> dict[str, str] | None:
        if os.environ.get("SBMLUTILS_PURE_PYTHON") == "1":
            return None
        with (Path(self.root) / "uv.lock").open("rb") as stream:
            packages = tomllib.load(stream)["package"]
        core = next(p for p in packages if p["name"] == "sbmlutils-core")
        supported = set(sys_tags())
        for wheel in core["wheels"]:
            name = wheel["url"].rsplit("/", 1)[1]
            _, version, _, tags = parse_wheel_filename(name)
            if tags <= supported:
                return {
                    "version": str(version),
                    "tag": name[:-4].split("-", 2)[2],
                    "requirement": f"sbmlutils-core @ {wheel['url']}#{wheel['hash'].replace(':', '=')}",
                }
        return None

    def dependencies(self) -> list[str]:
        """Ask the build frontend to install and verify the release artifact."""
        wheel = self._wheel()
        return [wheel["requirement"]] if wheel else []

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Only platform wheels get the engine. Editable installs use the uv group."""
        if version == "editable" or not (wheel := self._wheel()):
            return
        core = distribution("sbmlutils-core")
        if (
            core.version != wheel["version"]
            or f"Tag: {wheel['tag']}" not in core.read_text("WHEEL").splitlines()
        ):
            raise ValueError("The installed Rust wheel does not match uv.lock")
        build_data["pure_python"] = False
        build_data["tag"] = wheel["tag"]
        include = build_data["force_include"]
        for item in core.files or ():
            if item.parent.name == "sbmlutils_core" and item.suffix in {
                ".so",
                ".pyd",
                ".py",
                ".pyi",
            }:
                include[str(item.locate())] = f"sbmlutils/_rust/{item.name}"
            elif item.parent.name == "licenses" and item.name == "LICENSE":
                include[str(item.locate())] = "sbmlutils/_rust/LICENSE"
        if not any(path.endswith((".so", ".pyd")) for path in include.values()):
            raise ValueError("Missing sbmlutils-core extension")
