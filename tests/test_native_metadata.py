"""Cross-check mixed metadata using the public factory and libSBML getters."""

from copy import deepcopy
from pathlib import Path

import pytest

from sbmlutils import factory as f
from sbmlutils.io import read_sbml
from sbmlutils.metadata import BQB, BQM
from sbmlutils.native import _core, use_python, use_rust
from sbmlutils.parser import sbml_to_model

pytestmark = pytest.mark.skipif(
    not hasattr(_core(), "decode_annotation"),
    reason="requires structured annotation support",
)

CORE = "http://www.sbml.org/sbml/level3/version2/core"
CUSTOM = '<app:entry xmlns:app="urn:test" id="z">a &amp; b</app:entry>'


@pytest.mark.parametrize("version", [1, 2])
def test_mixed_history_and_annotations(tmp_path: Path, version: int) -> None:
    """Compare creator details, dates, subject and CV terms after editing."""
    path = tmp_path / "source.xml"
    model = f.Model(
        "m",
        metaId="original",
        creators=[f.Creator("Müller", "A", "a@example.org", "A & B")],
        created="2021-08-03T01:02:03+01:00",
        modified=["2023-02-01T04:05:06Z", "2024-01-02T03:04:05-03:00"],
        annotations=[(BQM.IS_DESCRIBED_BY, "https://identifiers.org/pubmed:123")],
        packages=[f.Package.FBC_V3],
        parameters=[
            f.Parameter(
                "p",
                1,
                annotations=[(BQB.IS, "https://identifiers.org/chebi:CHEBI:15377")],
                keyValuePairs=[
                    f.KeyValuePair(key="foo", value="a & b", uri="urn:test")
                ],
            )
        ],
    )
    with use_python():
        f.create_model(model, path, validate=False, sbml_version=version)
    source = path.read_text(encoding="utf-8").replace(
        "</annotation>", CUSTOM + "</annotation>"
    )
    with use_rust() as backend:
        parsed = deepcopy(sbml_to_model(source))
        assert parsed.creators == model.creators
        assert parsed.created == model.created
        assert parsed.modified == model.modified
        assert parsed.annotations == model.annotations
        assert parsed.parameters[0].keyValuePairs
        assert parsed.parameters[0].keyValuePairs[0].value == "a & b"
        parsed.parameters[0].keyValuePairs[0].value = "edited"
        parsed.creators.append(f.Creator("Jones", "J", "", ""))
        assert parsed.modified
        parsed.modified.append("2025-03-01T01:02:03Z")
        assert isinstance(parsed.annotations, list)
        parsed.annotations.append(
            (BQM.IS, "https://identifiers.org/biomodels.db:BIOMD0000000001")
        )
        parsed.metaId = "renamed"
        f.create_model(parsed, path, validate=False, sbml_version=version)
    assert (backend.reads, backend.writes, backend.fallbacks) == (1, 1, [])
    xml = path.read_text(encoding="utf-8")
    assert xml.count(CUSTOM) == 2
    assert 'rdf:about="#renamed"' in xml
    assert "#original" not in xml
    doc = read_sbml(path)
    assert doc.getNumErrors() == 0, doc.getErrorLog().toString()
    native = doc.getModel()
    assert native.getNumCVTerms() == 2
    h = native.getModelHistory()
    assert h.getNumCreators() == 2
    assert h.getCreator(0).getFamilyName() == "Müller"
    assert h.getCreator(0).getOrganization() == "A & B"
    assert h.getCreatedDate().getDateAsString() == parsed.created
    assert [
        h.getModifiedDate(i).getDateAsString() for i in range(h.getNumModifiedDates())
    ] == parsed.modified
    param = native.getParameter("p")
    assert param.getNumCVTerms() == 1
    assert param.getPlugin("fbc").getKeyValuePair(0).getValue() == "edited"


def test_document_and_element_annotations(tmp_path: Path) -> None:
    """Keep distinct metadata on the root, model and individual objects."""
    source = f"""<sbml xmlns="{CORE}" level="3" version="2" metaid="root" sboTerm="SBO:0000624">
    <annotation>{CUSTOM}</annotation>
    <model id="m"><annotation>{CUSTOM}</annotation><listOfParameters>
    <parameter id="p" constant="true"><annotation>{CUSTOM}</annotation></parameter>
    </listOfParameters></model></sbml>"""
    with use_rust() as backend:
        model = sbml_to_model(source, strict_preservation=True)
        assert not model.preservation_diagnostics
        path = tmp_path / "doc.xml"
        f.create_model(
            model, path, validate=False, strict_preservation=True, sbml_version=2
        )
    assert (backend.reads, backend.writes, backend.fallbacks) == (1, 1, [])
    assert path.read_text(encoding="utf-8").count(CUSTOM) == 3
    for doc in (read_sbml(path), f.Document(model, sbml_version=2).create_sbml()):
        assert doc.getMetaId() == "root"
        assert doc.getSBOTerm() == 624
        for item in (doc, doc.getModel(), doc.getModel().getParameter("p")):
            assert "urn:test" in item.getAnnotationString()


def test_annotation_table_uses_same_writers(tmp_path: Path) -> None:
    """Table patches compose with history without mutating caller objects."""
    source = f.Model(
        "m",
        creators=[f.Creator("Doe", "A", "", "")],
        packages=[f.Package.FBC_V2],
        compartments=[f.Compartment("c", 1)],
        species=[f.Species("S", compartment="c", initialAmount=0)],
        parameters=[f.Parameter("k1", 1), f.Parameter("k2", 2)],
    )
    table = tmp_path / "metadata.csv"
    table.write_text(
        "pattern,sbml_type,annotation_type,qualifier,resource\n"
        "^m$,model,rdf,BQM_IS_DESCRIBED_BY,pubmed/123\n"
        "^k,parameter,rdf,BQB_IS,chebi/CHEBI:15377\n"
        "^S$,species,formula,,H2O\n^S$,species,charge,,0\n"
        "^c$,compartment,rdf,BQB_IS,sbo/SBO:0000290\n"
    )
    for mode in (use_python, use_rust):
        path = tmp_path / f"{mode.__name__}.xml"
        with mode() as backend:
            f.create_model(source, path, annotations=table, validate=False)
        if backend is not None:
            assert backend.writes == 1, backend.fallbacks
        doc = read_sbml(path)
        model = doc.getModel()
        assert model.getModelHistory().getNumCreators() == 1
        assert model.getNumCVTerms() == 1
        assert [p.getNumCVTerms() for p in model.getListOfParameters()] == [1, 1]
        assert model.getCompartment(0).getSBOTerm() == 290
        fbc = model.getSpecies(0).getPlugin("fbc")
        assert fbc.getChemicalFormula() == "H2O"
        assert fbc.isSetCharge()
        assert fbc.getCharge() == 0
    assert not source.annotations
    assert not source.parameters[0].annotations
    assert source.species[0].chemicalFormula is None


def test_creator_only_strict_native(tmp_path: Path) -> None:
    """An explicitly undated history must stay undated in strict mode."""
    path = tmp_path / "strict.xml"
    model = f.Model("m", creators=[f.Creator("Example", "Ann", "", "")], modified=[])
    with use_rust() as backend:
        f.create_model(model, path, validate=False, strict=True, sbml_version=2)
        parsed = sbml_to_model(path)
    assert (backend.writes, backend.reads, backend.fallbacks) == (1, 1, [])
    assert parsed.creators == model.creators
    assert parsed.created is None
    assert parsed.modified == []
    doc = read_sbml(path)
    history = doc.getModel().getModelHistory()
    assert history.getNumCreators() == 1
    assert not history.isSetCreatedDate()
    assert not history.isSetModifiedDate()


def test_model_xml_without_building_mutable_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Author history directly to a string with no mutable libSBML intermediate."""

    def unexpected(_document: f.Document) -> None:
        pytest.fail("unexpected compatibility writer")

    monkeypatch.setattr(f.Document, "create_sbml", unexpected)
    model = f.Model("m", creators=[f.Creator("Example", "Ann", "", "")])
    with use_rust() as backend:
        xml = model.get_sbml()
        parsed = sbml_to_model(xml)
    assert (backend.writes, backend.reads, backend.fallbacks) == (1, 1, [])
    assert parsed.creators == model.creators
    assert parsed.created
    assert parsed.modified == [parsed.created]


def test_generated_metaids_reserve_later_ids_across_model_definitions(
    tmp_path: Path,
) -> None:
    """History and annotations share the same document-wide ID namespace."""
    source = f.Model(
        "m",
        creators=[f.Creator("Example", "Ann", "", "")],
        parameters=[
            f.Parameter(
                "k", 1, unit="dimensionless", annotations=[(BQB.IS, "pubmed/123")]
            ),
            f.Parameter("n", 1, unit="dimensionless", metaId="meta_m"),
        ],
        model_definitions=[
            f.ModelDefinition(
                "child",
                parameters=[
                    f.Parameter("a", 1, unit="dimensionless", metaId="meta_k"),
                    f.Parameter("b", 1, unit="dimensionless", metaId="meta_k_1"),
                ],
            )
        ],
    )
    for mode in (use_python, use_rust):
        path = tmp_path / f"{mode.__name__}.xml"
        with mode() as backend:
            f.create_model(source, path, sbml_version=2, raise_on_error=True)
        if backend is not None:
            assert backend.writes == 1, backend.fallbacks
        doc = read_sbml(path)
        model = doc.getModel()
        assert model.getMetaId() == "meta_m_1"
        assert model.getModelHistory().getNumCreators() == 1
        assert model.getParameter("k").getMetaId() == "meta_k_2"
        assert model.getParameter("k").getNumCVTerms() == 1
        assert 'rdf:about="#meta_k_2"' in path.read_text()


def test_explicit_metaid_collision_keeps_destination(tmp_path: Path) -> None:
    """A second explicit metaid cannot be renamed without changing references."""
    model = f.Model(
        "m", metaId="shared", parameters=[f.Parameter("k", 1, metaId="shared")]
    )
    path = tmp_path / "m.xml"
    path.write_text("original")
    for mode in (use_python, use_rust):
        with mode(), pytest.raises(ValueError, match="Duplicate SBML metaid 'shared'"):
            f.create_model(model, path, validate=False)
        assert path.read_text() == "original"


def test_metaids_reserved_across_document_and_unit(tmp_path: Path) -> None:
    """Reserve both root and unit metadata before allocating a model's RDF subject."""
    source = sbml_to_model(
        f'<sbml xmlns="{CORE}" level="3" version="2" metaid="meta_m">'
        '<model id="m"><listOfUnitDefinitions><unitDefinition id="tick"><listOfUnits>'
        '<unit metaid="meta_m_1" kind="second" exponent="1" multiplier="1" scale="0"/>'
        "</listOfUnits></unitDefinition></listOfUnitDefinitions></model></sbml>"
    )
    source.creators = [f.Creator("Example", "Ann", "", "")]
    for mode in (use_python, use_rust):
        path = tmp_path / f"{mode.__name__}.xml"
        with mode() as backend:
            f.create_model(source, path, sbml_version=2, raise_on_error=True)
        if backend is not None:
            assert backend.writes == 1, backend.fallbacks
        doc = read_sbml(path)
        assert doc.getMetaId() == "meta_m"
        assert doc.getModel().getMetaId() == "meta_m_2"
        assert doc.getModel().getUnitDefinition(0).getUnit(0).getMetaId() == "meta_m_1"


def test_sparse_native_rows_preserve_defaults_and_explicit_zero() -> None:
    """The native contract fills omitted defaults and retains explicit values."""
    from sbmlutils._native.writer import _encode

    source = f.Model(
        "sparse",
        compartments=[f.Compartment("c", 1, constant=False, spatialDimensions=0)],
        parameters=[
            f.Parameter("unset"),
            f.Parameter("zero", 0, constant=False, unit="dimensionless"),
        ],
        species=[
            f.Species("S", "c", initialAmount=0),
            f.Species("B", "c", initialConcentration=0, boundaryCondition=True),
        ],
    )
    with use_rust(allow_fallback=False):
        data = _encode(f.Document(source), hints=None)
        assert data["parameters"][0] == {"id": "unset"}
        assert data["species"][0] == {
            "id": "S",
            "compartment": "c",
            "initial_amount": 0,
        }
        document = read_sbml(source.get_sbml())
    model = document.getModel()
    assert model.getParameter("unset").getConstant()
    assert not model.getParameter("unset").isSetValue()
    assert not model.getParameter("zero").getConstant()
    assert model.getParameter("zero").getValue() == 0
    assert model.getParameter("zero").getUnits() == "dimensionless"
    assert not model.getCompartment("c").getConstant()
    assert model.getCompartment("c").getSpatialDimensions() == 0
    assert model.getSpecies("S").getInitialAmount() == 0
    assert not model.getSpecies("S").getBoundaryCondition()
    assert model.getSpecies("B").getInitialConcentration() == 0
    assert model.getSpecies("B").getBoundaryCondition()


def test_plain_table_annotations_stay_structured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Rust document writer can emit CV terms without per-row XML builds."""

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Simple CV terms should use the document writer")

    monkeypatch.setattr(_core(), "build_annotation", unexpected)
    source = f.Model("m", parameters=[f.Parameter("k", 1)])
    table = tmp_path / "table.csv"
    table.write_text(
        "pattern,sbml_type,annotation_type,qualifier,resource\n"
        "^k$,parameter,rdf,BQB_IS,chebi/CHEBI:15377\n"
        "^k$,parameter,rdf,BQB_IS,chebi/CHEBI:15377\n",
        encoding="utf-8",
    )
    path = tmp_path / "model.xml"
    with use_rust(allow_fallback=False):
        f.create_model(source, path, annotations=table, validate=False)
    doc = read_sbml(path)
    param = doc.getModel().getParameter("k")
    assert param.getNumCVTerms() == 1
    assert param.getCVTerm(0).getNumResources() == 1
    assert param.getCVTerm(0).getResourceURI(0) == "https://identifiers.org/CHEBI:15377"
