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


INHERITING = (
    START
    + """<model id="top">
<comp:listOfSubmodels><comp:submodel comp:id="A" comp:modelRef="outer"/></comp:listOfSubmodels></model>
<comp:listOfModelDefinitions>
<comp:modelDefinition id="plain">
<listOfCompartments><compartment id="c" spatialDimensions="3" size="1" constant="true"/></listOfCompartments>
<listOfSpecies><species id="S" compartment="c" initialAmount="0" hasOnlySubstanceUnits="false" boundaryCondition="false" constant="false"/></listOfSpecies>
</comp:modelDefinition>
<comp:modelDefinition id="outer" conversionFactor="cf" substanceUnits="amount" volumeUnits="litre">
<listOfUnitDefinitions><unitDefinition id="amount"><listOfUnits><unit kind="mole" exponent="1" scale="-3" multiplier="1"/></listOfUnits></unitDefinition></listOfUnitDefinitions>
<listOfCompartments><compartment id="c" spatialDimensions="3" size="1" constant="true"/></listOfCompartments>
<listOfSpecies>
<species id="S" compartment="c" initialAmount="0" hasOnlySubstanceUnits="false" boundaryCondition="false" constant="false"/>
<species id="own" compartment="c" initialAmount="0" substanceUnits="item" conversionFactor="own_cf" hasOnlySubstanceUnits="false" boundaryCondition="false" constant="false"/>
</listOfSpecies>
<listOfParameters><parameter id="cf" value="4" constant="true"/><parameter id="own_cf" value="3" constant="true"/></listOfParameters>
<comp:listOfSubmodels><comp:submodel comp:id="inner" comp:modelRef="plain"/></comp:listOfSubmodels>
</comp:modelDefinition>
</comp:listOfModelDefinitions></sbml>"""
)


def _inherited(model: libsbml.Model) -> dict[str, tuple[str, ...]]:
    """Conversion factor and units of every species and compartment."""
    values: dict[str, tuple[str, ...]] = {
        species.getId(): (species.getConversionFactor(), species.getSubstanceUnits())
        for species in model.getListOfSpecies()
    }
    for compartment in model.getListOfCompartments():
        values[compartment.getId()] = (compartment.getUnits(),)
    return values


@requires_flatten
def test_both_flatteners_keep_the_values_inherited_from_a_submodel_model() -> None:
    """The inherited references name the renamed elements in both flat models."""
    expected = {
        "A__S": ("A__cf", "A__amount"),
        # a value on the element itself is not replaced
        "A__own": ("A__own_cf", "item"),
        "A__c": ("litre",),
        # the model of the nested submodel has no conversion factor and no units
        "A__inner__S": ("", ""),
        "A__inner__c": ("",),
    }

    rust = libsbml.readSBMLFromString(native.flatten_document(INHERITING))
    # the default validation flattens with Rust before the conversion
    reference = flatten_sbml_doc(libsbml.readSBMLFromString(INHERITING), validate=True)

    assert _inherited(rust.getModel()) == expected
    assert _inherited(reference.getModel()) == expected


TOP_DEFAULTS = (
    START
    + """<model id="top" conversionFactor="cf" substanceUnits="mole" volumeUnits="litre" lengthUnits="metre" timeUnits="second">
<listOfCompartments><compartment id="c" spatialDimensions="3" size="1" constant="true"/></listOfCompartments>
<listOfSpecies><species id="T" compartment="c" initialAmount="0" hasOnlySubstanceUnits="false" boundaryCondition="false" constant="false"/></listOfSpecies>
<listOfParameters><parameter id="cf" value="4" units="dimensionless" constant="true"/></listOfParameters>
<comp:listOfSubmodels><comp:submodel comp:id="A" comp:modelRef="plain"/></comp:listOfSubmodels></model>
<comp:listOfModelDefinitions>
<comp:modelDefinition id="plain">
<listOfCompartments><compartment id="c" spatialDimensions="3" size="1" constant="true"/></listOfCompartments>
<listOfSpecies><species id="S" compartment="c" initialAmount="0" hasOnlySubstanceUnits="false" boundaryCondition="false" constant="false"/></listOfSpecies>
</comp:modelDefinition>
</comp:listOfModelDefinitions></sbml>"""
)


def _model_defaults(model: libsbml.Model) -> dict[str, str]:
    """Attributes of the model which its species and compartments inherit."""
    return {
        "conversionFactor": model.getConversionFactor(),
        "substanceUnits": model.getSubstanceUnits(),
        "volumeUnits": model.getVolumeUnits(),
        "areaUnits": model.getAreaUnits(),
        "lengthUnits": model.getLengthUnits(),
        "timeUnits": model.getTimeUnits(),
        "extentUnits": model.getExtentUnits(),
    }


@requires_flatten
def test_both_flatteners_keep_the_top_level_values_off_a_submodel_element() -> None:
    """A submodel element takes no attribute of the top-level model in both."""
    expected = {
        # the elements of the top-level model carry its values themselves
        "T": ("cf", "mole"),
        "c": ("litre",),
        # the model of the submodel has no conversion factor and no units
        "A__S": ("", ""),
        "A__c": ("",),
    }
    expected_model = {
        # a submodel element would take these, so they are removed
        "conversionFactor": "",
        "substanceUnits": "",
        "volumeUnits": "",
        "areaUnits": "",
        # no submodel has a compartment with one dimension
        "lengthUnits": "metre",
        # no element can carry the units of time
        "timeUnits": "second",
        "extentUnits": "",
    }

    rust = libsbml.readSBMLFromString(native.flatten_document(TOP_DEFAULTS))
    reference = flatten_sbml_doc(
        libsbml.readSBMLFromString(TOP_DEFAULTS), validate=True
    )

    for flat in (rust, reference):
        assert _inherited(flat.getModel()) == expected
        assert _model_defaults(flat.getModel()) == expected_model
