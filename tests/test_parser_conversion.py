"""Preserve scope, stoichiometry, units and extension owners through the factory."""

from pathlib import Path

import libsbml
import pytest

from sbmlutils.factory import create_model
from sbmlutils.io import read_sbml
from sbmlutils.native import use_python, use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.validation import PreservationError

_CORE = "http://www.sbml.org/sbml/level3/version2/core"
_MATH = "http://www.w3.org/1998/Math/MathML"
_L2 = "http://www.sbml.org/sbml/level2/version4"


def _roundtrip(source: str, path: Path, *, strict: bool = True) -> libsbml.SBMLDocument:
    model = sbml_to_model(source, strict_preservation=strict)
    create_model(
        model,
        path,
        sbml_version=2,
        strict=strict,
        strict_preservation=strict,
        raise_on_error=True,
    )
    return read_sbml(path)


@pytest.mark.parametrize("shadow", [True, False])
def test_level2_local_parameter_and_implicit_one(tmp_path: Path, shadow: bool) -> None:
    """The same law must keep referring to the local value in both scopes."""
    global_k = (
        '<listOfParameters><parameter id="k" units="rate" value="10"/></listOfParameters>'
        if shadow
        else ""
    )
    xml = f"""<sbml xmlns="{_L2}" level="2" version="4"><model id="m">
      <listOfUnitDefinitions><unitDefinition id="rate"><listOfUnits>
        <unit kind="mole"/><unit kind="second" exponent="-1"/>
      </listOfUnits></unitDefinition></listOfUnitDefinitions>
      <listOfCompartments><compartment id="c" units="litre" size="1"/></listOfCompartments>
      <listOfSpecies><species id="S" compartment="c" initialAmount="0" substanceUnits="mole"/></listOfSpecies>
      {global_k}
      <listOfReactions><reaction id="r" reversible="false">
        <listOfProducts><speciesReference species="S"/></listOfProducts>
        <kineticLaw><math xmlns="{_MATH}"><ci>k</ci></math>
          <listOfParameters><parameter id="k" units="rate" value="4" metaid="localK">
            <notes><body xmlns="http://www.w3.org/1999/xhtml"><p>Reaction-specific</p></body></notes>
          </parameter></listOfParameters>
        </kineticLaw>
      </reaction></listOfReactions>
    </model></sbml>"""
    doc = _roundtrip(xml, tmp_path / "out.xml")
    model = doc.getModel()
    reaction = model.getReaction("r")
    law = reaction.getKineticLaw()
    assert law.getMath().getName() == "k"
    assert law.getLocalParameter("k").getValue() == 4
    assert law.getLocalParameter("k").getUnits() == "rate"
    assert law.getLocalParameter("k").getMetaId() == "localK"
    assert "Reaction-specific" in law.getLocalParameter("k").getNotesString()
    if shadow:
        assert model.getParameter("k").getValue() == 10
    else:
        assert model.getParameter("k") is None
    product = reaction.getProduct(0)
    assert product.isSetStoichiometry()
    assert product.getStoichiometry() == 1
    assert product.getConstant()

    # libSBML replaces this list during conversion. Its fields follow the new list.
    converted = _roundtrip(
        xml.replace(
            '<listOfParameters><parameter id="k" units="rate" value="4"',
            '<listOfParameters metaid="parameters"><parameter id="k" units="rate" value="4"',
        ),
        tmp_path / "local.xml",
    )
    law = converted.getModel().getReaction("r").getKineticLaw()
    assert law.getListOfLocalParameters().getMetaId() == "parameters"


def test_level2_stoichiometry_math(tmp_path: Path) -> None:
    """An event can still change a coefficient through its parameter in Level 3."""
    xml = f"""<sbml xmlns="{_L2}" level="2" version="4"><model id="m">
      <listOfCompartments><compartment id="c" units="litre" size="1"/></listOfCompartments>
      <listOfSpecies><species id="S" compartment="c" initialAmount="0" substanceUnits="mole"/></listOfSpecies>
      <listOfParameters>
        <parameter id="generatedId_0" value="1" units="dimensionless"/>
        <parameter id="stoichiometry_0" value="1" units="dimensionless"/>
        <parameter id="p" value="2" units="dimensionless" constant="false"/>
      </listOfParameters>
      <listOfReactions><reaction id="r" reversible="false">
        <listOfProducts><speciesReference species="S">
          <stoichiometryMath metaid="coefficient">
            <annotation><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
              xmlns:bqbiol="http://biomodels.net/biology-qualifiers/">
              <rdf:Description rdf:about="#coefficient">
                <bqbiol:is><rdf:Bag><rdf:li rdf:resource="https://identifiers.org/pubmed:123"/></rdf:Bag></bqbiol:is>
              </rdf:Description>
            </rdf:RDF></annotation>
            <math xmlns="{_MATH}"><ci>p</ci></math>
          </stoichiometryMath>
        </speciesReference></listOfProducts>
      </reaction></listOfReactions>
      <listOfEvents><event>
        <trigger><math xmlns="{_MATH}"><true/></math></trigger>
        <listOfEventAssignments><eventAssignment variable="p">
          <math xmlns="{_MATH}"><ci>generatedId_0</ci></math>
        </eventAssignment></listOfEventAssignments>
      </event></listOfEvents>
    </model></sbml>"""
    doc = _roundtrip(xml, tmp_path / "out.xml")
    model = doc.getModel()
    product = model.getReaction("r").getProduct(0)
    assert product.getId()
    assert product.getId() not in {"generatedId_0", "stoichiometry_0"}
    assert not product.getConstant()
    rule = model.getAssignmentRuleByVariable(product.getId())
    assert rule.getMath().getName() == "p"
    assert rule.getMetaId() == "coefficient"
    assert rule.getNumCVTerms() == 1
    assert rule.getCVTerm(0).getResourceURI(0) == "https://identifiers.org/pubmed:123"
    assert model.getEvent(0).getEventAssignment(0).getVariable() == "p"


@pytest.mark.parametrize("rust", [True, False])
@pytest.mark.parametrize("exponent", [2.5, -0.5])
def test_unit_metadata_and_exponent(
    tmp_path: Path, rust: bool, exponent: float
) -> None:
    """Both readers preserve the marker and the real exponent on the same factor."""
    xml = f"""<sbml xmlns="{_CORE}" level="3" version="2"><model id="m">
      <listOfUnitDefinitions><unitDefinition id="u"><listOfUnits>
        <unit kind="metre" exponent="{exponent}" scale="0" multiplier="1" metaid="factor"/>
      </listOfUnits></unitDefinition></listOfUnitDefinitions>
    </model></sbml>"""
    with use_rust() if rust else use_python() as session:
        doc = _roundtrip(xml, tmp_path / "out.xml", strict=not rust)
        if session:
            assert (session.reads, session.writes) == (1, 1), session.fallbacks
    factor = doc.getModel().getUnitDefinition("u").getUnit(0)
    assert factor.getExponentAsDouble() == exponent
    assert factor.getMetaId() == "factor"


@pytest.mark.parametrize("strict", [True, False])
def test_unit_replacement_owner_and_child_exponent(
    tmp_path: Path, strict: bool
) -> None:
    """Unit and parameter IDs can coincide in the same model."""
    unit = '<listOfUnits><unit kind="metre" exponent="0.5" scale="0" multiplier="1"/></listOfUnits>'
    xml = f"""<sbml xmlns="{_CORE}" level="3" version="2"
      xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" comp:required="true">
      <model id="m">
        <listOfUnitDefinitions><unitDefinition id="x">{unit}
          <comp:listOfReplacedElements metaid="unit_replacements">
            <comp:replacedElement comp:submodelRef="s" comp:unitRef="y"/>
          </comp:listOfReplacedElements>
        </unitDefinition></listOfUnitDefinitions>
        <listOfParameters><parameter id="x" value="1" constant="true" units="dimensionless"/></listOfParameters>
        <comp:listOfSubmodels><comp:submodel comp:id="s" comp:modelRef="child"/></comp:listOfSubmodels>
      </model>
      <comp:listOfModelDefinitions><comp:modelDefinition id="child">
        <listOfUnitDefinitions><unitDefinition id="y">{unit}</unitDefinition></listOfUnitDefinitions>
      </comp:modelDefinition></comp:listOfModelDefinitions>
    </sbml>"""
    with use_python() if strict else use_rust(allow_fallback=False):
        doc = _roundtrip(xml, tmp_path / "out.xml", strict=strict)
    model = doc.getModel()
    group = model.getUnitDefinition("x").getPlugin("comp").getListOfReplacedElements()
    assert group.getMetaId() == "unit_replacements"
    assert group.size() == 1
    assert model.getParameter("x").getPlugin("comp").getNumReplacedElements() == 0
    child = doc.getPlugin("comp").getModelDefinition(0)
    assert child.getUnitDefinition("y").getUnit(0).getExponentAsDouble() == 0.5


@pytest.mark.parametrize("distrib", [True, False])
@pytest.mark.parametrize("rust", [True, False])
def test_list_owned_fields_are_preserved(
    tmp_path: Path, distrib: bool, rust: bool
) -> None:
    """Keep package content on the actual container in both writers."""
    if distrib:
        package = 'xmlns:distrib="http://www.sbml.org/sbml/level3/version1/distrib/version1" distrib:required="true"'
        body = """<model id="m"><listOfParameters>
          <distrib:listOfUncertainties><distrib:uncertainty>
            <distrib:uncertParameter distrib:type="mean" distrib:value="4"/>
          </distrib:uncertainty></distrib:listOfUncertainties>
          <parameter id="p" constant="true" value="2" units="dimensionless"/>
        </listOfParameters></model>"""
    else:
        package = 'xmlns:fbc="http://www.sbml.org/sbml/level3/version1/fbc/version2" fbc:required="false"'
        body = """<model id="m" fbc:strict="false"><fbc:listOfGeneProducts metaid="genes">
          <notes><body xmlns="http://www.w3.org/1999/xhtml"><p>Gene collection</p></body></notes>
          <fbc:geneProduct fbc:id="g" fbc:label="g"/>
        </fbc:listOfGeneProducts></model>"""
    xml = f'<sbml xmlns="{_CORE}" level="3" version="2" {package}>{body}</sbml>'
    with use_rust(allow_fallback=False) if rust else use_python():
        doc = _roundtrip(xml, tmp_path / "package.xml", strict=not rust)
    parsed = doc.getModel()
    if distrib:
        plugin = parsed.getListOfParameters().getPlugin("distrib")
        assert plugin.getNumUncertainties() == 1
        assert plugin.getUncertainty(0).getUncertParameter(0).getValue() == 4
        assert parsed.getParameter("p").getPlugin("distrib").getNumUncertainties() == 0
    else:
        genes = parsed.getPlugin("fbc").getListOfGeneProducts()
        assert genes.getMetaId() == "genes"
        assert "Gene collection" in genes.getNotesString()


@pytest.mark.parametrize("rust", [True, False])
def test_list_metadata_moves_with_its_owner(tmp_path: Path, rust: bool) -> None:
    """Nested lists retain metadata when the user reorders their owners."""
    xml = f"""<sbml xmlns="{_CORE}" level="3" version="2">
      <model id="m">
        <listOfReactions metaid="steps"><annotation>
          <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:bqbiol="http://biomodels.net/biology-qualifiers/">
            <rdf:Description rdf:about="#steps"><bqbiol:is><rdf:Bag>
              <rdf:li rdf:resource="https://identifiers.org/pubmed:123"/>
            </rdf:Bag></bqbiol:is></rdf:Description>
          </rdf:RDF>
        </annotation>
          <reaction id="r1" reversible="false">
            <kineticLaw><math xmlns="{_MATH}"><ci>k</ci></math>
              <listOfLocalParameters metaid="rates">
                <localParameter id="k" value="1" units="dimensionless"/>
              </listOfLocalParameters>
            </kineticLaw>
          </reaction>
          <reaction id="r2" reversible="false"/>
        </listOfReactions>
      </model>
    </sbml>"""
    path = tmp_path / "model.xml"
    with use_rust(allow_fallback=False) if rust else use_python():
        m = sbml_to_model(xml, strict_preservation=True)
        assert not m.preservation_diagnostics
        m.reactions.reverse()
        m.list_metadata["listOfReactions"].name = "Steps"
        create_model(m, path, strict_preservation=True, sbml_version=2)
    doc = read_sbml(path)
    reactions = doc.getModel().getListOfReactions()
    assert reactions.getId() == ""
    assert reactions.getMetaId() == "steps"
    assert reactions.getName() == "Steps"
    assert (
        reactions.getCVTerm(0).getResourceURI(0) == "https://identifiers.org/pubmed:123"
    )
    assert reactions.get(0).getId() == "r2"
    assert (
        reactions.get(1).getKineticLaw().getListOfLocalParameters().getMetaId()
        == "rates"
    )


@pytest.mark.parametrize("rust", [False, True])
def test_list_metadata_on_anonymous_events(tmp_path: Path, rust: bool) -> None:
    """Events without IDs can be reordered without losing their list fields."""
    events = "".join(
        f"""<event useValuesFromTriggerTime="true">
          <listOfEventAssignments metaid="event_{i}">
            <eventAssignment variable="p"><math xmlns="{_MATH}"><cn>{i}</cn></math></eventAssignment>
          </listOfEventAssignments>
        </event>"""
        for i in range(2)
    )
    xml = f"""<sbml xmlns="{_CORE}" level="3" version="2"><model id="m">
      <listOfParameters><parameter id="p" constant="false" value="0" units="dimensionless"/></listOfParameters>
      <listOfEvents>{events}</listOfEvents>
    </model></sbml>"""
    path = tmp_path / "events.xml"
    with use_rust(allow_fallback=False) if rust else use_python():
        m = sbml_to_model(xml, strict_preservation=True)
        m.events.reverse()
        create_model(m, path, strict_preservation=True, sbml_version=2)
    doc = read_sbml(path)
    assert [
        e.getListOfEventAssignments().getMetaId()
        for e in doc.getModel().getListOfEvents()
    ] == ["event_1", "event_0"]


@pytest.mark.parametrize("rust", [False, True])
def test_list_metadata_model_scopes(tmp_path: Path, rust: bool) -> None:
    """Lists on the document, root and a child model have separate identities."""
    xml = f"""<sbml xmlns="{_CORE}" level="3" version="2"
        xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" comp:required="true">
      <model id="m"><listOfParameters metaid="root">
        <parameter id="p" constant="true" value="1" units="dimensionless"/>
      </listOfParameters></model>
      <comp:listOfModelDefinitions metaid="definitions">
        <comp:modelDefinition id="child"><listOfParameters metaid="nested">
          <parameter id="p" constant="true" value="2" units="dimensionless"/>
        </listOfParameters></comp:modelDefinition>
      </comp:listOfModelDefinitions>
    </sbml>"""
    with use_rust(allow_fallback=False) if rust else use_python():
        doc = _roundtrip(xml, tmp_path / "comp.xml", strict=not rust)
    assert doc.getModel().getListOfParameters().getMetaId() == "root"
    children = doc.getPlugin("comp").getListOfModelDefinitions()
    assert children.getMetaId() == "definitions"
    assert children.get(0).getListOfParameters().getMetaId() == "nested"


def test_empty_list_metadata(tmp_path: Path) -> None:
    """Keep the container even when there are no members."""
    xml = f'<sbml xmlns="{_CORE}" level="3" version="2"><model id="m"><listOfParameters metaid="empty"/></model></sbml>'
    doc = _roundtrip(xml, tmp_path / "empty.xml")
    assert doc.getModel().getListOfParameters().getMetaId() == "empty"


@pytest.mark.parametrize("rust", [True, False])
def test_nested_distrib_list_metadata(tmp_path: Path, rust: bool) -> None:
    """Keep the groups on both a parameter and its nested distribution."""
    xml = f"""<sbml xmlns="{_CORE}" level="3" version="2"
        xmlns:distrib="http://www.sbml.org/sbml/level3/version1/distrib/version1" distrib:required="true">
      <model id="m"><listOfParameters><parameter id="p" constant="true" value="2" units="dimensionless">
        <distrib:listOfUncertainties metaid="distribution"><distrib:uncertainty>
          <distrib:uncertParameter distrib:type="externalParameter" distrib:definitionURL="https://example.org/distribution">
            <distrib:listOfUncertParameters metaid="nested">
              <distrib:uncertParameter distrib:type="mean" distrib:value="4"/>
            </distrib:listOfUncertParameters>
          </distrib:uncertParameter>
        </distrib:uncertainty></distrib:listOfUncertainties>
      </parameter></listOfParameters></model>
    </sbml>"""
    with use_rust(allow_fallback=False) if rust else use_python():
        doc = _roundtrip(xml, tmp_path / "distrib.xml", strict=not rust)
    plugin = doc.getModel().getParameter("p").getPlugin("distrib")
    assert plugin.getListOfUncertainties().getMetaId() == "distribution"
    outer = plugin.getUncertainty(0).getUncertParameter(0)
    assert outer.getListOfUncertParameters().getMetaId() == "nested"
    assert outer.getUncertParameter(0).getValue() == 4


def test_unsupported_list_metadata_is_reported(tmp_path: Path) -> None:
    """Core Level 3 has no list of species types to receive these fields."""
    xml = f"""<sbml xmlns="{_L2}" level="2" version="4"><model id="m">
      <listOfSpeciesTypes metaid="types"><speciesType id="s"/></listOfSpeciesTypes>
    </model></sbml>"""
    model = sbml_to_model(xml)
    assert [d.code for d in model.preservation_diagnostics] == ["list_metadata"]
    with pytest.raises(PreservationError, match="listOf"):
        sbml_to_model(xml, strict_preservation=True)
    path = tmp_path / "out.xml"
    path.write_text("original", encoding="utf-8")
    with pytest.raises(PreservationError, match="listOf"):
        create_model(model, path, strict_preservation=True)
    assert path.read_text(encoding="utf-8") == "original"


def _locals(model: libsbml.Model) -> list[tuple[str, str, float, str]]:
    """Compare local values in their reaction scopes."""
    return [
        (r.getId(), p.getId(), p.getValue(), p.getUnits())
        for r in model.getListOfReactions()
        if r.isSetKineticLaw()
        for p in r.getKineticLaw().getListOfParameters()
    ]


@pytest.mark.sbml_testsuite
@pytest.mark.parametrize("version", range(1, 6))
def test_level_two_scope_sweep(tmp_path: Path, version: int) -> None:
    """Check all Level 2 versions for changes of scope and lost coefficients."""
    from test_roundtrip import SEMANTIC_DIR

    from sbmlutils.console import quiet

    if not SEMANTIC_DIR.is_dir():
        pytest.skip("requires the vendored semantic cases")
    cases = sorted(SEMANTIC_DIR.glob(f"*/*-sbml-l2v{version}.xml"))
    assert cases
    target = tmp_path / "converted.xml"
    with quiet():
        for path in cases:
            original = read_sbml(path)
            before = original.getModel()
            model = sbml_to_model(path, strict_preservation=True)
            create_model(
                model,
                target,
                sbml_version=2,
                strict=True,
                strict_preservation=True,
                validate=False,
            )
            converted = read_sbml(target)
            after = converted.getModel()
            assert _locals(before) == _locals(after), path
            for reaction in before.getListOfReactions():
                output = after.getReaction(reaction.getId())
                for refs, written in (
                    (reaction.getListOfReactants(), output.getListOfReactants()),
                    (reaction.getListOfProducts(), output.getListOfProducts()),
                ):
                    for old, new in zip(refs, written, strict=True):
                        if old.isSetStoichiometryMath():
                            rule = after.getAssignmentRuleByVariable(new.getId())
                            assert rule is not None, path
                            assert not new.getConstant(), path
                            expected = old.getStoichiometryMath().getMath()
                            assert libsbml.formulaToL3String(
                                rule.getMath()
                            ) == libsbml.formulaToL3String(expected), path
