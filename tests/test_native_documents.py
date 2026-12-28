"""Rebuild package content with the optional native document API."""

from pathlib import Path
from unittest.mock import patch

import libsbml
import pytest
from structural import structural_diff
from test_roundtrip import SEMANTIC_DIR, requires_testsuite

from sbmlutils.factory import (
    AssignmentRule,
    Model,
    Parameter,
    UnitDefinition,
    create_model,
)
from sbmlutils.io import files, read_sbml
from sbmlutils.native import (
    _core,
    build_document,
    decode_document,
    use_python,
    use_rust,
)
from sbmlutils.parser import sbml_to_model
from sbmlutils.reaction_equation import ReactionEquation
from sbmlutils.validation import PreservationError, SBMLValidationError

core = _core()


def test_automatic_roundtrip_and_python_override(tmp_path: Path) -> None:
    """Normal imports use Rust for compatible files and keep authoring hints."""
    path = tmp_path / "model.xml.gz"
    output = tmp_path / "edited.xml"
    model = Model(
        "m",
        notes="**Model**",
        parameters=[Parameter("x", 1, unit="dimensionless", notes="A & B")],
    )
    decoder = "decode_factory" if hasattr(core, "decode_factory") else "decode_document"
    with (
        patch.object(core, "build", wraps=core.build) as build,
        patch.object(core, decoder, wraps=getattr(core, decoder)) as decode,
    ):
        create_model(model, path, validate=False)
        build.assert_called_once()
        build.reset_mock()
        with use_python():
            reference = sbml_to_model(path)
            decode.assert_not_called()
            with use_rust() as session:
                assert sbml_to_model(path).sid == "m"
            assert session.reads == 1
            create_model(reference, output, validate=False)
            build.assert_not_called()
        parsed = sbml_to_model(path)
        assert decode.call_count == 2
        assert parsed.notes == reference.notes
        assert parsed.parameters[0].notes == reference.parameters[0].notes
        assert parsed.preservation_diagnostics == reference.preservation_diagnostics
        assert parsed.preservation_diagnostics[0].code == "document_metadata"
        parsed.parameters[0].value = 42
        result = create_model(parsed, output, raise_on_error=True)
        assert result.writer_backend == "rust"
        if hasattr(core, "Document"):
            build.assert_not_called()
        else:
            build.assert_called_once()
        with pytest.raises(PreservationError):
            sbml_to_model(output, strict_preservation=True)

    doc = read_sbml(output)
    assert "<strong>Model</strong>" in doc.getModel().getNotesString()
    param = doc.getModel().getParameter("x")
    assert param.getValue() == 42
    assert "A &amp; B" in param.getNotesString()


def test_automatic_expressions_and_fallback() -> None:
    """The same factory API accepts both native expressions and Pint aliases."""
    parser = (
        "parse_factory_equation"
        if hasattr(core, "parse_factory_equation")
        else "parse_equation"
    )
    with (
        patch.object(core, parser, wraps=getattr(core, parser)) as equation,
        patch.object(core, "parse_unit", wraps=core.parse_unit) as unit,
    ):
        doc = libsbml.SBMLDocument(3, 2)
        model = doc.createModel()
        with use_python():
            ReactionEquation.from_str("2 A => B")
            UnitDefinition("t", "1/min").create_sbml(model)
        equation.assert_not_called()
        unit.assert_not_called()
        assert ReactionEquation.from_str("2 A => B").reactants[0].stoichiometry == 2
        UnitDefinition("rate", "1/min").create_sbml(model)
        equation.assert_called_once_with("2 A => B")
        unit.assert_called_once_with("1/min")
        assert model.getUnitDefinition("rate").getUnit(0).getMultiplier() == 60
        UnitDefinition("length", "inch").create_sbml(model)
        assert model.getUnitDefinition("length").getUnit(
            0
        ).getMultiplier() == pytest.approx(0.0254)


def test_notes_do_not_hide_annotations() -> None:
    """A portable annotation must still produce a Python CV term."""
    xml = build_document(
        {
            "id": "m",
            "meta_id": "meta_m",
            "extensions": {
                "notes": '<notes><body xmlns="http://www.w3.org/1999/xhtml"><p>Text</p></body></notes>',
                "cv_terms": [
                    {
                        "qualifier": "bqbiol:is",
                        "resources": ["https://identifiers.org/chebi:15377"],
                    }
                ],
            },
        }
    )
    with use_rust() as session:
        parsed = sbml_to_model(xml)
    assert session.reads == int(hasattr(core, "annotation_terms"))
    assert bool(session.fallbacks) == (session.reads == 0)
    assert parsed.annotations
    assert parsed.notes
    assert "Text" in parsed.notes


def test_build_and_modify_document(tmp_path: Path) -> None:
    """Check that the new API applies validation and retains RDF and XHTML."""
    term = "https://identifiers.org/chebi:15377"
    xml = build_document(
        {
            "id": "network",
            "parameters": [
                {
                    "id": "k",
                    "meta_id": "meta_k",
                    "units": "dimensionless",
                    "value": 1,
                    "extensions": {
                        "cv_terms": [{"qualifier": "bqbiol:is", "resources": [term]}],
                        "notes": '<notes><body xmlns="http://www.w3.org/1999/xhtml"><p>Water &amp; salt</p></body></notes>',
                    },
                }
            ],
        }
    )
    path = tmp_path / "source.xml.gz"
    files.write_text(path, xml)
    data = decode_document(path)
    data["parameters"][0]["value"] = 4
    updated = build_document(data)
    doc = libsbml.readSBMLFromString(updated)
    p = doc.getModel().getParameter("k")
    assert p.getValue() == 4
    assert p.getCVTerm(0).getResourceURI(0) == term
    assert "Water &amp; salt" in p.getNotesString()
    assert files.read_text(path) == xml
    data["parameters"].append({"id": "k"})
    with pytest.raises(SBMLValidationError):
        build_document(data)


def test_factory_expressions(tmp_path: Path) -> None:
    """Read the actual serialized formula, including a symbol shadowing pi."""
    with use_rust() as session:
        eq = ReactionEquation.from_str("2 A + nu B <=> C [E]")
        model = Model(
            sid="named",
            units=[UnitDefinition("per_min", "1/min")],
            parameters=[Parameter("pi", 2), Parameter("y", 0, constant=False)],
            rules=[AssignmentRule(variable="y", value="pi + 1")],
        )
        path = tmp_path / "named.xml"
        create_model(model, path, sbml_version=2, validate=False)
    assert session.writes == 1
    assert not session.fallbacks
    assert eq.reversible
    assert eq.modifiers[0].species == "E"
    assert eq.reactants[1].sid == "nu"
    assert eq.reactants[1].stoichiometry is None
    doc = read_sbml(path)
    assert doc.getModel().getRule(0).getMath().getChild(0).getType() == libsbml.AST_NAME
    unit = doc.getModel().getUnitDefinition("per_min").getUnit(0)
    assert unit.getKind() == libsbml.UNIT_KIND_SECOND
    assert unit.getExponent() == -1
    assert unit.getMultiplier() == 60


def check_package(path: Path) -> None:
    """Compare package attributes independently of the portable projection."""
    xml = files.read_text(path)
    definition = decode_document(xml)
    updated = build_document(definition, validate=False)
    assert decode_document(updated) == definition, path
    before = libsbml.readSBMLFromString(xml)
    after = libsbml.readSBMLFromString(updated)
    assert not structural_diff(before, after), path


@pytest.mark.sbml_testsuite
@requires_testsuite
def test_package_suite() -> None:
    """Exercise all semantic comp, distrib and FBC cases and local fixtures."""
    from scripts.package_report import fixtures, testsuite_cases

    cases = testsuite_cases(SEMANTIC_DIR)
    assert cases
    for _, path in cases + fixtures():
        check_package(path)


@pytest.mark.sbml_testsuite
@requires_testsuite
@pytest.mark.skipif(
    not hasattr(core, "mathml_formula"), reason="requires extended core"
)
def test_level_three_definitions() -> None:
    """Every available Level 3 semantic case must preserve its portable tree."""
    cases = sorted(SEMANTIC_DIR.glob("*/*-sbml-l3v[12].xml"))
    assert cases
    for path in cases:
        definition = decode_document(path)
        assert (
            decode_document(build_document(definition, validate=False)) == definition
        ), path


def test_standalone_xml_does_not_import_libsbml() -> None:
    """Raw native operations are usable without the reference library."""
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
sys.modules["libsbml"] = None
from sbmlutils.native import build_document, decode_document, merge_documents, validate_sbml_rust
xml = build_document({"id": "m"}, validate=False)
merged = merge_documents([xml], validate=False)
assert decode_document(merged)["id"] == "m"
assert validate_sbml_rust(merged)["profile"] == "sbml-specification/1"
""",
        ],
        check=True,
    )


@pytest.mark.skipif(
    not hasattr(core, "promote_local_variables"), reason="requires promotion"
)
@pytest.mark.parametrize("version", [1, 2])
def test_native_promotion_and_lazy_math(tmp_path: Path, version: int) -> None:
    """Match the reference converter and retain symbol identity without AST copies."""
    source = core.build(
        {
            "id": "m",
            "version": version,
            "parameters": [{"id": "k", "value": 1}],
            "reactions": [
                {"id": "R", "math": "k", "local_parameters": [{"id": "k", "value": 2}]}
            ],
        }
    )
    path = tmp_path / "promoted.xml"
    with use_python():
        reference = sbml_to_model(source, promote=True)
    with (
        use_rust() as session,
        patch.object(libsbml, "readMathMLFromString", side_effect=AssertionError),
        patch.object(
            libsbml, "writeMathMLWithNamespaceToString", side_effect=AssertionError
        ),
    ):
        parsed = sbml_to_model(source, promote=True)
        create_model(parsed, path, sbml_version=version, validate=False)
    assert (session.reads, session.writes, session.fallbacks) == (1, 1, [])
    assert parsed.sid == reference.sid == "m_promoted"
    assert (
        [(p.sid, p.value) for p in parsed.parameters]
        == [(p.sid, p.value) for p in reference.parameters]
        == [("k", 1), ("R_k", 2)]
    )
    doc = read_sbml(path)
    law = doc.getModel().getReaction(0).getKineticLaw()
    assert law.getNumLocalParameters() == 0
    assert law.getMath().getName() == "R_k"


@pytest.mark.skipif(
    not hasattr(core, "mathml_formula"), reason="requires extended core"
)
def test_empty_math_and_special_values(tmp_path: Path) -> None:
    """Round-trip absent vs empty elements and the three nonfinite scalar values."""
    source = core.build(
        {
            "id": "m",
            "version": 2,
            "parameters": [
                {"id": key, "value": value}
                for key, value in zip(
                    ("x", "y", "z"), ("INF", "-INF", "NaN"), strict=True
                )
            ],
            "functions": [{"id": "f"}],
            "constraints": [{}],
            "events": [
                {"id": "e1"},
                {"id": "e2", "empty_math": ["trigger", "delay", "priority"]},
            ],
            "reactions": [{"id": "R", "empty_kinetic_law": True}],
        }
    )
    path = tmp_path / "empty.xml"
    with use_rust() as session:
        parsed = sbml_to_model(source)
        create_model(parsed, path, sbml_version=2, validate=False)
    assert (session.reads, session.writes, session.fallbacks) == (1, 1, [])
    expected = decode_document(source)
    result = decode_document(path)
    for key in ("parameters", "functions", "constraints", "events", "reactions"):
        assert result[key] == expected[key]


@pytest.mark.skipif(
    not hasattr(core, "annotation_terms"), reason="requires RDF support"
)
def test_annotation_targets_and_mixed_rdf(tmp_path: Path) -> None:
    """Retain model and biological qualifiers alongside custom XML."""
    from sbmlutils.metadata import BQB, BQM

    path = tmp_path / "annotated.xml"
    model = Model(
        "m",
        annotations=[
            (BQB.IS, "https://identifiers.org/chebi:15377"),
            (BQM.IS_DESCRIBED_BY, "https://identifiers.org/pubmed:123"),
        ],
    )
    with use_rust() as session:
        create_model(model, path, validate=False)
        parsed = sbml_to_model(path)
    assert (session.reads, session.writes, session.fallbacks) == (1, 1, [])
    assert parsed.metaId == "meta_m"
    assert parsed.annotations == model.annotations
    xml = path.read_text().replace(
        "</annotation>", '<extra xmlns="urn:custom"/></annotation>'
    )
    with use_rust() as session:
        parsed = sbml_to_model(xml)
        if hasattr(core, "decode_annotation"):
            create_model(parsed, path, validate=False)
            assert (session.reads, session.writes, session.fallbacks) == (1, 1, [])
            assert '<extra xmlns="urn:custom"/>' in path.read_text()
            assert parsed.annotations == model.annotations
        else:
            assert not session.reads
            assert session.fallbacks


@pytest.mark.sbml_testsuite
@requires_testsuite
@pytest.mark.skipif(
    not hasattr(core, "decode_fbc_v2"), reason="requires native FBC conversion"
)
def test_level_three_factory_coverage() -> None:
    """Every Level 3 semantic fixture must reach both native factory adapters."""
    from sbmlutils._native.writer import _encode
    from sbmlutils.factory import Document

    paths = sorted(SEMANTIC_DIR.glob("*/*-sbml-l3v[12].xml"))
    assert paths
    with use_rust() as session:
        for path in paths:
            model = sbml_to_model(path)
            assert not session.fallbacks, (path, session.fallbacks)
            if "/fbc/version1" in path.read_text():
                assert model.strict is None, path
            definition = _encode(
                Document(model, sbml_version=int(path.stem[-1])), hints=None
            )
            xml = core.build(definition)
            assert core.decode_document(xml)["id"] == model.sid, path
        assert session.reads == len(paths)


def test_factory_projection_reuses_formula_text_and_original_mathml(
    tmp_path: Path,
) -> None:
    """Decode a rational expression once and preserve its numeric MathML type."""
    raw = '<math xmlns="http://www.w3.org/1998/Math/MathML"><cn type="rational">3<sep/>4</cn></math>'
    source = f"""<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2">
    <model id="m"><listOfParameters><parameter id="p" constant="false"/></listOfParameters>
    <listOfRules><assignmentRule variable="p">{raw}</assignmentRule></listOfRules></model></sbml>"""
    projected = core.decode_document(source)
    projected["rules"][0]["math"] = {"mathml": raw, "formula": "(3/4)"}
    with (
        use_rust(allow_fallback=False) as session,
        patch.object(
            core, "decode_factory", return_value=projected, create=True
        ) as decode,
        patch.object(
            core,
            "mathml_formula",
            side_effect=AssertionError("reparsed MathML"),
            create=True,
        ),
    ):
        model = sbml_to_model(source)
        if getattr(core, "FACTORY_TRANSFER", False):
            from sbmlutils._native.reader import _CONSTRUCTORS

            decode.assert_called_once_with(source, constructors=_CONSTRUCTORS)
        else:
            decode.assert_called_once_with(source)
        assert session.reads == 1
        assert model.rules[0].value == "(3/4)"
        target = tmp_path / "rational.xml"
        create_model(model, target, sbml_version=2, validate=False)
    assert core.decode_document(files.read_text(target))["rules"][0]["math"] == raw
