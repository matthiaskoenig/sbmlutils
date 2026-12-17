"""Public exports and compatibility imports."""

from pathlib import Path

import pytest

from sbmlutils.factory import Model, create_model
from sbmlutils.io import create_report, export_ode
from sbmlutils.resources import EXAMPLES_DIR


def test_export_ode(tmp_path: Path) -> None:
    """The backend accepts original SBML bytes and an explicit format."""
    source = (EXAMPLES_DIR / "minimal_model.xml").read_bytes()
    target = tmp_path / "equations.txt"
    assert export_ode(source, target, fmt="python") == target
    compile(target.read_text(encoding="utf-8"), str(target), "exec")


def test_report_with_companions(tmp_path: Path) -> None:
    """A model and its companion can be bundled without opening a browser."""
    target = tmp_path / "diagram.html"
    assert (
        create_report(
            EXAMPLES_DIR / "minimal_model_comp.xml",
            target,
            companions=[EXAMPLES_DIR / "minimal_model.xml"],
        )
        == target
    )
    assert target.stat().st_size > 0


def test_compatibility_imports() -> None:
    """Established import paths delegate to the same implementations."""
    from sbmlutils import comp, factory, layout, report
    from sbmlutils.comp import flatten
    from sbmlutils.layout.layout import Layout
    from sbmlutils.report.units import udef_to_string

    assert (
        comp.create_ExternalModelDefinition is factory.create_external_model_definition
    )
    assert comp.create_ports is factory.comp.create_ports
    assert comp.flatten_sbml is factory.comp.flatten_sbml
    assert flatten.flatten_sbml_doc is factory.comp.flatten_sbml_doc
    assert Layout is layout.Layout is factory.Layout
    assert udef_to_string is factory.units.udef_to_string
    assert report.create_report is create_report


def test_exports_preserve_inputs(tmp_path: Path) -> None:
    """Neither a model nor a companion may be overwritten by an export."""
    source = tmp_path / "model.xml"
    data = (EXAMPLES_DIR / "minimal_model.xml").read_bytes()
    source.write_bytes(data)
    other = tmp_path / "other.xml"
    other.write_bytes(data)
    alias = tmp_path / "alias.py"
    alias.hardlink_to(source)
    with pytest.raises(ValueError, match="must differ"):
        export_ode(str(source), source, fmt="python")
    with pytest.raises(ValueError, match="must differ"):
        export_ode(source, alias)
    with pytest.raises(ValueError, match="must differ"):
        create_report(source, other, companions=iter([other]))
    assert source.read_bytes() == other.read_bytes() == data


@pytest.mark.parametrize("suffix", [".ant", ".md", ".html"])
def test_factory_checks_paths_before_writing(tmp_path: Path, suffix: str) -> None:
    """Reject colliding destinations before replacing an existing file."""
    path = tmp_path / f"model{suffix}"
    path.write_bytes(b"existing")
    with pytest.raises(ValueError, match="must differ"):
        create_model(
            Model(sid="test"),
            filepath=path,
            create_antimony=True,
            create_markdown=True,
            create_report=True,
        )
    assert path.read_bytes() == b"existing"
