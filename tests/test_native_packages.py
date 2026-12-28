"""Factory package adapters, compared against libSBML's plugin accessors."""

import math
from pathlib import Path

import libsbml
import pytest
from structural import structural_diff

from sbmlutils import factory as f
from sbmlutils.io import files
from sbmlutils.metadata import SBO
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


def _nonfinite_model() -> f.Model:
    """Package doubles with the open bounds of a domain and an unknown value."""
    return f.Model(
        "m",
        packages=[f.Package.FBC_V3],
        compartments=[f.Compartment("c", 1.0)],
        species=[
            f.Species(
                "s",
                compartment="c",
                initialAmount=1.0,
                hasOnlySubstanceUnits=True,
                charge=math.inf,
            )
        ],
        parameters=[
            f.Parameter(
                "p",
                1.0,
                uncertainties=[
                    f.Uncertainty(
                        "u",
                        uncertParameters=[
                            f.UncertSpan(
                                type=f.DISTRIB_UNCERTTYPE_RANGE,
                                valueLower=0.0,
                                valueUpper=math.inf,
                            ),
                            f.UncertSpan(
                                type=f.DISTRIB_UNCERTTYPE_CONFIDENCEINTERVAL,
                                valueLower=-math.inf,
                                valueUpper=math.inf,
                            ),
                            f.UncertSpan(
                                type=f.DISTRIB_UNCERTTYPE_INTERQUARTILERANGE,
                                valueLower=math.nan,
                                valueUpper=math.nan,
                            ),
                            f.UncertParameter(
                                type=f.DISTRIB_UNCERTTYPE_MEAN, value=math.nan
                            ),
                            f.UncertParameter(
                                type=f.DISTRIB_UNCERTTYPE_MEDIAN, value=-math.inf
                            ),
                        ],
                    )
                ],
            )
        ],
        reactions=[f.Reaction("r", equation="s ->")],
        objectives=[
            f.Objective("obj", fluxObjectives={"r": math.inf}),
            f.Objective("low", active=False, fluxObjectives={"r": -math.inf}),
            f.Objective("unknown", active=False, fluxObjectives={"r": math.nan}),
        ],
    )


def test_nonfinite_package_doubles(tmp_path: Path) -> None:
    """Infinite and NaN package doubles are written as libSBML writes them.

    The domains `[0, inf)` and `(-inf, inf)` of a distribution are spans with
    an infinite bound. The Rust writer wrote none of them, so every model with
    such a span was encoded twice, once to fail and once by libSBML.
    """
    reference = tmp_path / "python.xml"
    native = tmp_path / "rust.xml"
    with use_python():
        f.create_model(_nonfinite_model(), reference, validate=False)
    with use_rust() as session:
        result = f.create_model(_nonfinite_model(), native, validate=False)
        assert result.writer_backend == "rust", session.fallbacks
        assert (session.writes, session.fallbacks) == (1, [])
        parsed = sbml_to_model(native)
        assert (session.reads, session.fallbacks) == (1, [])

    xml = files.read_text(native)
    for attribute in (
        'distrib:valueUpper="INF"',
        'distrib:valueLower="-INF" distrib:valueUpper="INF"',
        'distrib:valueLower="NaN" distrib:valueUpper="NaN"',
        'distrib:value="NaN"',
        'distrib:value="-INF"',
        'fbc:charge="INF"',
        'fbc:coefficient="INF"',
        'fbc:coefficient="-INF"',
        'fbc:coefficient="NaN"',
    ):
        assert attribute in xml, attribute
    assert not structural_diff(
        libsbml.readSBMLFromString(files.read_text(reference)),
        libsbml.readSBMLFromString(xml),
    )

    assert parsed.species[0].charge == math.inf
    assert parsed.parameters[0].uncertainties
    values: list[float | None] = []
    for item in parsed.parameters[0].uncertainties[0].uncertParameters:
        if isinstance(item, f.UncertSpan):
            values += [item.valueLower, item.valueUpper]
        else:
            values.append(item.value)
    assert values[:4] == [0.0, math.inf, -math.inf, math.inf]
    assert all(value is not None and math.isnan(value) for value in values[4:7])
    assert values[7] == -math.inf
    coefficients = [
        next(iter(objective.fluxObjectives)).coefficient
        for objective in parsed.objectives
    ]
    assert coefficients[:2] == [math.inf, -math.inf]
    assert math.isnan(coefficients[2])


def _element_ports_model() -> f.Model:
    """Elements which carry a `Port` object, typed, named or with a target."""
    return f.Model(
        "m",
        compartments=[
            f.Compartment(
                "c",
                1.0,
                port=f.Port("c_port", portType=f.PortType.INPUT_PORT),
            )
        ],
        species=[
            f.Species(
                "s",
                compartment="c",
                initialAmount=1.0,
                hasOnlySubstanceUnits=True,
                port=f.Port(
                    "s_port",
                    name="Port of s",
                    metaId="meta_s_port",
                    sboTerm=SBO.PORT,
                ),
            )
        ],
        parameters=[
            f.Parameter(
                "p", 1.0, port=f.Port("p_port", portType=f.PortType.OUTPUT_PORT)
            ),
            f.Parameter("q", 2.0, port=f.Port("q_port", portType=None)),
            f.Parameter("r", 3.0, port=f.Port("elsewhere", idRef="p")),
            f.Parameter("auto", 4.0, port=True),
        ],
        ports=[f.Port("listed", idRef="q")],
    )


def test_port_objects_on_elements(tmp_path: Path) -> None:
    """A `Port` object on an element is written like the `port=True` shorthand.

    The port references its element unless it names a target of its own. The
    Rust writer wrote only the shorthand, so a model whose elements state the
    type of their port was encoded twice, once to fail and once by libSBML.
    """
    reference = tmp_path / "python.xml"
    native = tmp_path / "rust.xml"
    with use_python():
        f.create_model(_element_ports_model(), reference, validate=False)
    with use_rust() as session:
        model = _element_ports_model()
        for _ in range(2):
            # the first write resolves the reference of a port, the second
            # one finds it resolved
            result = f.create_model(model, native, validate=False)
            assert result.writer_backend == "rust", session.fallbacks
        assert (session.writes, session.fallbacks) == (2, [])

    after = libsbml.readSBMLFromString(files.read_text(native))
    assert not structural_diff(
        libsbml.readSBMLFromString(files.read_text(reference)), after
    )
    ports = {
        port.getId(): (
            port.getIdRef(),
            port.getSBOTermID(),
            port.getName(),
            port.getMetaId(),
        )
        for port in after.getModel().getPlugin("comp").getListOfPorts()
    }
    assert ports == {
        "listed": ("q", "SBO:0000599", "", ""),
        "c_port": ("c", "SBO:0000600", "", ""),
        "s_port": ("s", "SBO:0000599", "Port of s", "meta_s_port"),
        "p_port": ("p", "SBO:0000601", "", ""),
        "q_port": ("q", "", "", ""),
        "elsewhere": ("p", "SBO:0000599", "", ""),
        "auto_port": ("auto", "SBO:0000599", "Port of auto", "auto_port"),
    }


def test_shared_port_object_delegates(tmp_path: Path) -> None:
    """One `Port` object on two elements is left to the reference writer."""
    port = f.Port("shared")
    model = f.Model(
        "m",
        parameters=[f.Parameter("p", 1.0, port=port), f.Parameter("q", 2.0, port=port)],
    )
    with use_rust() as session:
        result = f.create_model(model, tmp_path / "shared.xml", validate=False)
    assert result.writer_backend == "libsbml"
    assert session.fallbacks == ["write: port shared by two elements"]


def test_model_definition_is_nested_without_a_dom(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A model definition is moved into its wrapper as the text it was built as.

    Every model definition was parsed into a DOM and serialized again to
    rename its `<model>`, which cost more than building the document and
    rewrote the text of the definition on the way.
    """
    from sbmlutils._native import packages

    def no_dom(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A model definition was parsed into a DOM to be written")

    monkeypatch.setattr(packages.minidom, "parseString", no_dom)
    name = 'a > b, "c" & </model><model id="x">'
    notes = (
        '<body xmlns="http://www.w3.org/1999/xhtml">'
        "<p>&lt;/model&gt; <![CDATA[</model><model>]]></p><!-- </model> --></body>"
    )
    model = f.Model(
        "main",
        model_definitions=[
            f.ModelDefinition("empty"),
            f.ModelDefinition(
                "full",
                name=name,
                notes=notes,
                parameters=[f.Parameter("p", 1.0, name=name, notes=notes)],
                rules=[f.AssignmentRule("q", "2 * p")],
            ),
        ],
        submodels=[f.Submodel("a", modelRef="empty"), f.Submodel("b", modelRef="full")],
    )
    reference = tmp_path / "python.xml"
    native = tmp_path / "rust.xml"
    with use_python():
        f.create_model(model, reference, validate=False)
    with use_rust() as session:
        result = f.create_model(model, native, validate=False)
        assert result.writer_backend == "rust", session.fallbacks
    after = libsbml.readSBMLFromString(files.read_text(native))
    assert after.getNumErrors() == 0
    assert not structural_diff(
        libsbml.readSBMLFromString(files.read_text(reference)), after
    )
    definitions = after.getPlugin("comp").getListOfModelDefinitions()
    assert [d.getId() for d in definitions] == ["empty", "full"]
    full = definitions.get("full")
    assert full.getName() == name
    assert full.getParameter("p").getName() == name
    assert "&lt;/model&gt;&lt;model&gt;" in full.getNotesString()


_CORE_NS = "http://www.sbml.org/sbml/level3/version1/core"
_COMP_NS = "http://www.sbml.org/sbml/level3/version1/comp/version1"
_SBML = f'<sbml xmlns="{_CORE_NS}" xmlns:comp="{_COMP_NS}" level="3" version="1">'


@pytest.mark.parametrize(
    ("model", "definition"),
    [
        ('<model id="a"/>', '<comp:modelDefinition id="a"/>'),
        ("<model/>", "<comp:modelDefinition/>"),
        (
            '<model id="a" name="1 &gt; 0 />"></model >',
            '<comp:modelDefinition id="a" name="1 &gt; 0 />"></comp:modelDefinition>',
        ),
        (
            '<model\n id="é"><notes><p xmlns="http://www.w3.org/1999/xhtml">'
            "<![CDATA[</model>]]><!-- </model> --></p></notes></model>",
            '<comp:modelDefinition\n id="é"><notes><p xmlns="http://www.w3.org/1999/xhtml">'
            "<![CDATA[</model>]]><!-- </model> --></p></notes></comp:modelDefinition>",
        ),
        (
            '<model id="a">x /></model>',
            '<comp:modelDefinition id="a">x /></comp:modelDefinition>',
        ),
        (
            '<model id="a"><listOfRules/></model>',
            '<comp:modelDefinition id="a"><listOfRules/></comp:modelDefinition>',
        ),
    ],
    ids=[
        "empty",
        "no attribute",
        "markup in attribute",
        "markup in content",
        "text which ends like an empty tag",
        "empty child",
    ],
)
def test_nest_renames_the_tags_of_the_model(model: str, definition: str) -> None:
    """Only the tags of the model change, wherever its text looks like one."""
    from sbmlutils._native.packages import _nest

    head = f'<?xml version="1.0" encoding="UTF-8"?>\n{_SBML}\n<!-- é -->'
    assert _nest(f"{head}{model}\n</sbml>\n") == (
        f'{head}<model id="main"/><comp:listOfModelDefinitions>{definition}'
        "</comp:listOfModelDefinitions>\n</sbml>\n"
    )


@pytest.mark.parametrize(
    "xml",
    [
        f"{_SBML}</sbml>",
        f'{_SBML}<listOfModels><model id="nested"/></listOfModels></sbml>',
        f'<c:sbml xmlns:c="{_CORE_NS}" level="3" version="1"><c:model/></c:sbml>',
        f'<!DOCTYPE sbml>{_SBML}<model id="a"/></sbml>',
        f'{_SBML}<model id="a"></sbml>',
    ],
    ids=["no model", "nested model", "prefixed model", "doctype", "malformed"],
)
def test_nest_rejects_what_is_no_built_document(xml: str) -> None:
    """A text the splice cannot take is refused, which delegates the write."""
    from sbmlutils._native.packages import _nest

    with pytest.raises(ValueError, match="unsupported model definition"):
        _nest(xml)
