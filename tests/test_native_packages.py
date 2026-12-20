"""Factory package adapters, compared against libSBML's plugin accessors."""

from pathlib import Path

import libsbml
import pytest
from structural import structural_diff

from sbmlutils import factory as f
from sbmlutils.io import files
from sbmlutils.native import use_python, use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import RESOURCES_DIR

_COMP = """<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core" level="3" version="1"
 xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" comp:required="true">
 <model id="m">
  <listOfParameters>
   <parameter id="p" constant="true" value="2">
    <comp:listOfReplacedElements><comp:replacedElement comp:submodelRef="sub" comp:portRef="source"/></comp:listOfReplacedElements>
   </parameter>
   <parameter id="q" constant="true"><comp:replacedBy comp:submodelRef="sub" comp:idRef="a"/></parameter>
  </listOfParameters>
  <comp:listOfSubmodels><comp:submodel comp:id="sub" comp:modelRef="child">
   <comp:listOfDeletions><comp:deletion comp:idRef="b"/></comp:listOfDeletions>
  </comp:submodel></comp:listOfSubmodels>
 </model>
 <comp:listOfModelDefinitions>
  <comp:modelDefinition id="child">
   <listOfParameters>
    <parameter id="a" constant="true" value="4"/>
    <parameter id="b" constant="true" value="1"/>
    <parameter id="x" constant="true" value="3"/>
   </listOfParameters>
   <comp:listOfPorts><comp:port comp:id="source" comp:idRef="x"/></comp:listOfPorts>
  </comp:modelDefinition>
 </comp:listOfModelDefinitions>
 <comp:listOfExternalModelDefinitions><comp:externalModelDefinition comp:id="unused" comp:source="example.xml"/></comp:listOfExternalModelDefinitions>
</sbml>"""

_FBC = """<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core" level="3" version="1"
 xmlns:f="http://www.sbml.org/sbml/level3/version1/fbc/version3" f:required="false">
 <model id="m" f:strict="false">
 <listOfCompartments><compartment id="c" constant="true"/></listOfCompartments>
 <listOfSpecies>
  <species id="s" compartment="c" constant="false" hasOnlySubstanceUnits="true" boundaryCondition="false" f:charge="-0.5" f:chemicalFormula="H"/>
 </listOfSpecies>
 <listOfParameters><parameter id="lb" constant="true" value="0"/><parameter id="ub" constant="true" value="1"/></listOfParameters>
 <listOfReactions><reaction id="r" reversible="false" fast="false" f:upperFluxBound="ub" f:lowerFluxBound="lb">
  <listOfReactants><speciesReference species="s" constant="true" stoichiometry="1"/></listOfReactants>
  <f:geneProductAssociation><f:and><f:geneProductRef f:geneProduct="g1"/><f:geneProductRef f:geneProduct="g2"/></f:and></f:geneProductAssociation>
 </reaction></listOfReactions>
 <f:listOfGeneProducts>
  <f:geneProduct f:id="g1" f:label="A"/>
  <f:geneProduct f:id="g2" f:label="B"/>
 </f:listOfGeneProducts>
 <f:listOfObjectives f:activeObjective="obj">
  <f:objective f:id="obj" f:type="maximize">
   <f:listOfFluxObjectives><f:fluxObjective f:reaction="r" f:coefficient="1" f:variableType="linear"/></f:listOfFluxObjectives>
  </f:objective>
 </f:listOfObjectives>
 <f:listOfUserDefinedConstraints>
  <f:userDefinedConstraint f:id="cons" f:lowerBound="lb" f:upperBound="ub">
   <f:listOfUserDefinedConstraintComponents><f:userDefinedConstraintComponent f:variable="r" f:coefficient="ub" f:variableType="linear"/></f:listOfUserDefinedConstraintComponents>
  </f:userDefinedConstraint>
 </f:listOfUserDefinedConstraints>
 </model></sbml>"""

_DISTRIB = """<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2"
 xmlns:d="http://www.sbml.org/sbml/level3/version1/distrib/version1" d:required="true">
 <model id="m"><listOfParameters><parameter id="p" value="3" constant="true">
  <d:listOfUncertainties><d:uncertainty d:id="u" metaid="uid">
   <d:uncertParameter d:type="mean" d:value="3"/>
   <d:uncertSpan d:type="range" d:valueLower="2" d:valueUpper="5"/>
   <d:uncertParameter d:type="distribution" d:definitionURL="http://www.sbml.org/sbml/symbols/distrib/normal">
    <math xmlns="http://www.w3.org/1998/Math/MathML"><apply>
     <csymbol encoding="text" definitionURL="http://www.sbml.org/sbml/symbols/distrib/normal">normal</csymbol><cn>3</cn><cn>1</cn>
    </apply></math>
   </d:uncertParameter>
  </d:uncertainty></d:listOfUncertainties>
 </parameter></listOfParameters></model></sbml>"""


@pytest.mark.parametrize("xml", [_COMP, _FBC, _DISTRIB], ids=["comp", "fbc", "distrib"])
def test_factory_package_roundtrip(tmp_path: Path, xml: str) -> None:
    """Check both factory translation directions without a fallback hiding failures."""
    with use_python():
        reference = sbml_to_model(xml)
    before = libsbml.readSBMLFromString(xml)
    output = tmp_path / "result.xml"
    with use_rust() as session:
        model = sbml_to_model(xml)
        assert session.reads == 1, session.fallbacks
        assert model.packages == reference.packages
        for item in (model, reference):
            f.create_model(
                item, output, validate=False, sbml_version=before.getVersion()
            )
            assert not session.fallbacks
            after = libsbml.readSBMLFromString(files.read_text(output))
            assert not structural_diff(before, after)
        assert session.writes == 2


def test_key_values(tmp_path: Path) -> None:
    """Keep the key-value vocabulary under its own annotation namespace."""
    source = RESOURCES_DIR / "examples/fbc/fbc_key_value_pair.xml"
    output = tmp_path / "kv.xml"
    with use_rust() as session:
        model = sbml_to_model(source)
        assert len(model.parameters[0].keyValuePairs or []) == 3
        f.create_model(model, output, validate=False)
        assert session.reads == session.writes == 1, session.fallbacks
    before = libsbml.readSBMLFromString(files.read_text(source))
    after = libsbml.readSBMLFromString(files.read_text(output))
    assert not structural_diff(before, after)


def test_unsupported_objective_metadata_falls_back() -> None:
    """An unsupported second reaction must reach the complete parser."""
    with use_rust() as session:
        sbml_to_model(_FBC.replace('f:reaction="r"', 'f:reaction="r" f:reaction2="r"'))
    assert session.reads == 0
    assert session.fallbacks


def test_package_cv_terms(tmp_path: Path) -> None:
    """A qualifier on a package element must target its own metaid."""
    from sbmlutils.metadata import BQB

    path = tmp_path / "uncertainty.xml"
    with use_rust() as session:
        if not hasattr(session.core, "annotation_terms"):
            pytest.skip("requires native CV terms on package elements")
        model = sbml_to_model(_DISTRIB)
        term = (BQB.IS, "https://identifiers.org/chebi:15377")
        assert model.parameters[0].uncertainties
        model.parameters[0].uncertainties[0].annotations = [term]
        f.create_model(model, path, sbml_version=2, validate=False)
        parsed = sbml_to_model(path)
    assert (session.reads, session.writes, session.fallbacks) == (2, 1, [])
    assert parsed.parameters[0].uncertainties
    assert parsed.parameters[0].uncertainties[0].annotations == [term]
    assert 'rdf:about="#uid"' in path.read_text()


def test_provider_without_annotation_support(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An incomplete provider delegates the whole document without losing FBC data."""
    source = RESOURCES_DIR / "examples/fbc/fbc_key_value_pair.xml"
    output = tmp_path / "kv.xml"
    with use_rust() as session:
        monkeypatch.delattr(session.core, "decode_annotation")
        monkeypatch.delattr(session.core, "build_annotation")
        parsed = sbml_to_model(source)
        result = f.create_model(parsed, output, validate=False)
        assert parsed.reader_backend == result.writer_backend == "libsbml"
        assert len(session.fallbacks) == 2
    before = libsbml.readSBMLFromString(files.read_text(source))
    after = libsbml.readSBMLFromString(files.read_text(output))
    assert not structural_diff(before, after)
