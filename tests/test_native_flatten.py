"""Rust comp flattening with explicitly supplied XML dependencies."""

from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import libsbml
import pytest

from sbmlutils import native
from sbmlutils._native import _core
from sbmlutils.factory.comp import flatten_sbml_doc
from sbmlutils.native import flatten_sbml_rust
from sbmlutils.resources import COMP_ICG_BODY, COMP_ICG_LIVER

requires_flatten = pytest.mark.skipif(
    not hasattr(_core(), "flatten"),
    reason="requires a Rust wheel with bounded flattening",
)
START = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" '
    'xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" '
    'level="3" version="2" comp:required="true">'
)
INTERNAL = (
    START
    + """<model id="top">
<listOfParameters><parameter id="q" value="2" units="dimensionless" constant="true"/></listOfParameters>
<comp:listOfSubmodels><comp:submodel comp:id="sub" comp:modelRef="def"/></comp:listOfSubmodels>
<comp:listOfPorts><comp:port comp:id="out" comp:idRef="q"/></comp:listOfPorts></model>
<comp:listOfModelDefinitions><comp:modelDefinition id="def">
<listOfParameters><parameter id="k" value="3" units="dimensionless" constant="true"/></listOfParameters>
</comp:modelDefinition></comp:listOfModelDefinitions></sbml>"""
)


def _external(source: str) -> str:
    return (
        START
        + f"""<model id="top"><comp:listOfSubmodels>
    <comp:submodel comp:id="sub" comp:modelRef="external"/>
    </comp:listOfSubmodels></model>
    <comp:listOfExternalModelDefinitions>
    <comp:externalModelDefinition comp:id="external" comp:source="{source}"/>
    </comp:listOfExternalModelDefinitions></sbml>"""
    )


def _parameters(doc: libsbml.SBMLDocument) -> dict[str, float]:
    assert doc.getNumErrors() == 0
    assert not doc.isPackageEnabled("comp")
    return {p.getId(): p.getValue() for p in doc.getModel().getListOfParameters()}


@requires_flatten
def test_internal_matches_libsbml_without_ports() -> None:
    """Resolve the same definitions and prefixed identifiers as libSBML."""
    reference = flatten_sbml_doc(
        libsbml.readSBMLFromString(INTERNAL), leave_ports=False
    )
    expected = _parameters(reference)
    assert expected == {"q": 2, "sub__k": 3}
    for xml in (
        INTERNAL,
        INTERNAL.replace("xmlns:comp=", "xmlns:c=").replace("comp:", "c:"),
    ):
        result = libsbml.readSBMLFromString(flatten_sbml_rust(xml))
        assert _parameters(result) == expected


@requires_flatten
def test_nested_external_sources() -> None:
    """Resolve a parent path against the document that names it."""
    sources = MappingProxyType({"dir/a.xml": _external("../b.xml"), "b.xml": INTERNAL})
    xml = flatten_sbml_rust(_external("dir/a.xml"), sources=sources)
    assert _parameters(libsbml.readSBMLFromString(xml)) == {
        "sub__sub__q": 2,
        "sub__sub__sub__k": 3,
    }


@requires_flatten
def test_external_documents_are_never_opened(tmp_path: Path) -> None:
    """Even a readable local file must be supplied in the source map."""
    path = tmp_path / "existing.xml"
    path.write_text(INTERNAL, encoding="utf-8")
    with pytest.raises(ValueError, match="source not supplied"):
        flatten_sbml_rust(_external(path.as_uri()))
    with pytest.raises(ValueError, match="invalid SBML"):
        flatten_sbml_rust(str(path))
    with pytest.raises(ValueError, match="invalid SBML"):
        flatten_sbml_rust(_external("a.xml"), sources={"a.xml": str(path)})


@requires_flatten
def test_circular_external_sources() -> None:
    """Reject recursive instantiation without using a different converter."""
    xml = _external("cycle.xml")
    with pytest.raises(ValueError, match="contains itself"):
        flatten_sbml_rust(xml, sources={"cycle.xml": xml})


def test_legacy_provider_is_not_used_for_unbounded_flattening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An old provider cannot silently change XML-only resolution semantics."""
    monkeypatch.setattr(native, "_core", lambda: SimpleNamespace())
    with pytest.raises(ImportError, match="bounded flattening"):
        flatten_sbml_rust(INTERNAL)


@requires_flatten
def test_icg_external_replacements_against_libsbml() -> None:
    """Compare compartment references, parameter units, participants and math."""
    xml = flatten_sbml_rust(
        COMP_ICG_BODY.read_text(encoding="utf-8"),
        sources={"icg_liver.xml": COMP_ICG_LIVER.read_text(encoding="utf-8")},
    )
    doc = libsbml.readSBMLFromString(xml)
    assert doc.getNumErrors(libsbml.LIBSBML_SEV_ERROR) == 0
    reference = flatten_sbml_doc(
        libsbml.readSBMLFromFile(str(COMP_ICG_BODY)), leave_ports=False
    )
    actual = doc.getModel()
    expected = reference.getModel()
    assert actual.getNumSpecies() == expected.getNumSpecies() > 0
    assert actual.getNumParameters() == expected.getNumParameters() > 0
    assert actual.getNumReactions() == expected.getNumReactions() > 0
    for species in expected.getListOfSpecies():
        assert (
            actual.getSpecies(species.getId()).getCompartment()
            == species.getCompartment()
        )
    for parameter in expected.getListOfParameters():
        assert actual.getParameter(parameter.getId()).getUnits() == parameter.getUnits()
    for reaction in expected.getListOfReactions():
        result = actual.getReaction(reaction.getId())
        assert [r.getSpecies() for r in result.getListOfReactants()] == [
            r.getSpecies() for r in reaction.getListOfReactants()
        ]
        assert [r.getSpecies() for r in result.getListOfProducts()] == [
            r.getSpecies() for r in reaction.getListOfProducts()
        ]
        assert libsbml.formulaToL3String(
            result.getKineticLaw().getMath()
        ) == libsbml.formulaToL3String(reaction.getKineticLaw().getMath())
