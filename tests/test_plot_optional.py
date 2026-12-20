"""Rich plots from raw XML, including Pyodide's no-libSBML profile."""

import subprocess
import sys
from pathlib import Path


def test_plot_without_libsbml(tmp_path: Path) -> None:
    """The factory, Rust snapshots and anonymous uploads use one renderer."""
    code = """
import sys
sys.modules["libsbml"] = None

from io import StringIO
from defusedxml.ElementTree import fromstring
from pathlib import Path
from rich.console import Console
from sbmlutils.factory import (
    Compartment, ExternalModelDefinition, Model, Parameter, RateRule,
    Reaction, Species, Submodel,
)
from sbmlutils.native import open_document
from sbmlutils.plot import _render_plot, plot_model

model = Model("demo")
cell = model.add(Compartment("cell", 1))
model.add(
    Species("A", cell, initialAmount=2),
    Reaction("loss", "2 A ->", formula="k*A"),
    Parameter("k", 1, constant=False),
    RateRule("k", "A"),
)
out = StringIO()
console = Console(width=110, record=True, file=out)
result = model.plot(console=console)
assert result.backend == "rust" and not result.complete
text = out.getvalue()
for label in ("demo", "1 reaction", "A [cell] amount=2", "k=1", "2 A → ∅",
              "k * A", "d(k)/dt = A", "Partial Rust screening"):
    assert label in text, text
html = console.export_html(inline_styles=True, code_format="<plot>{code}</plot>")
assert "k * A" in "".join(fromstring(html).itertext())

xml = model.get_sbml().replace(' id="demo"', '')
for source in (xml, open_document(xml)):
    with console.capture() as capture:
        plot_model(source, console=console, allow_external_models=False)
    assert "Unnamed model" in capture.get()
    assert "2 A → ∅" in capture.get()

# A package may define its own reaction elements. Never count them as Core.
extension = xml.replace("<sbml ", '<sbml xmlns:x="urn:other" x:required="false" ')
extension = extension.replace("<listOfReactions>", '<listOfReactions><x:reaction id="foreign"/>')
with console.capture() as capture:
    _render_plot(extension, result, console)
text = capture.get()
assert "1 reaction" in text and "foreign" not in text and "Package contents omitted" in text

path = Path(sys.argv[1]) / "parent.xml"
path.with_name("child.xml").write_text(Model("child").get_sbml(), encoding="utf-8")
parent = Model("parent", objects=[
    ExternalModelDefinition("part", "child.xml", "child"),
    Submodel("instance", "part"),
])
with console.capture():
    assert parent.plot(filepath=path, console=console).is_valid()
assert not path.exists()
try:
    parent.plot(filepath=path, console=console, allow_external_models=False)
except ValueError as exc:
    assert "External comp" in str(exc)
else:
    raise AssertionError("External comp source was accepted")
"""
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=True)
