"""Compare the partial Rust validator with libSBML on isolated defects."""

import re
from collections import Counter
from dataclasses import replace
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

import libsbml
import pytest

from sbmlutils.console import quiet
from sbmlutils.io import files, validate_sbml
from sbmlutils.native import (
    _core,
    build_document,
    edit_sbml,
    use_python,
    use_rust,
    validate_sbml_rust,
)
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import (
    COMP_ICG_LIVER,
    DISTRIB_UNCERTAINTIES_SBML,
    FBC_ECOLI_CORE_SBML,
)
from sbmlutils.validation import SBMLValidationError, ValidationOptions, validate_doc

simulation = import_module("sbmlsim_core")
core = _core()


def _model(body: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2">
<model id="m" timeUnits="second" extentUnits="mole">{body}</model></sbml>"""


P = '<parameter id="k" value="2" units="second" constant="true"/>'
Y = '<parameter id="y" units="second" constant="false"/>'
PARAMS = f"<listOfParameters>{P}{Y}</listOfParameters>"
RULE = """<assignmentRule variable="y"><math xmlns="http://www.w3.org/1998/Math/MathML"><ci>k</ci></math></assignmentRule>"""
RULES = f"<listOfRules>{RULE}</listOfRules>"
BASE = PARAMS + RULES
CELL = '<listOfCompartments><compartment id="cell" units="litre" size="1" spatialDimensions="3" constant="true"/></listOfCompartments>'
SPECIES = """<listOfSpecies><species id="s" compartment="cell" initialAmount="1" substanceUnits="mole" constant="false" boundaryCondition="false" hasOnlySubstanceUnits="true"/></listOfSpecies>"""


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (BASE.replace(P, P + P), 10301),
        (BASE.replace(RULE, RULE + RULE), 10304),
        (BASE.replace('id="k"', 'id="1bad"'), 10310),
        (BASE.replace('id="', 'metaid="x" id="'), 10307),
        (BASE.replace('units="second"', 'units="missing"', 1), 10313),
        (BASE.replace('units="second"', 'units="litre"', 1), 10513),
        (BASE.replace("assignmentRule", "rateRule"), 10533),
        (BASE.replace('constant="false"', 'constant="true"'), 20903),
        (BASE.replace('variable="y"', 'variable="unknown"'), 20901),
        (
            BASE.replace('variable="y"', 'variable="unknown"').replace(
                "assignmentRule", "rateRule"
            ),
            20902,
        ),
        (BASE.replace("<ci>k</ci>", "<ci>unknown</ci>"), 10215),
        (BASE.replace("<ci>k</ci>", "<ci>y</ci>"), 20906),
        (BASE.replace("<ci>k</ci>", "<cn>3</cn>"), 99505),
        (BASE.replace(' constant="true"', ""), 20706),
        (BASE.replace('value="2"', 'value="two"'), 1016),
        (BASE.replace('value="2"', 'value="1e309"'), 1016),
        (BASE.replace('value="2"', 'value="2" unexpected="1"'), 20706),
        (BASE.replace('value="2"', 'sboTerm="SBO:123" value="2"'), 10308),
        (BASE.replace('value="2"', 'metaid="12" value="2"'), 10309),
        (BASE.replace("<ci>k</ci>", "<cn>xyz</cn>"), 99220),
        (BASE.replace("<ci>k</ci>", '<cn type="integer">2147483648</cn>'), 99221),
        (BASE.replace("<ci>k</ci>", '<cn type="e-notation">2<sep/>x</cn>'), 99222),
        (BASE.replace("<ci>k</ci>", '<cn type="rational">1<sep/>x</cn>'), 99223),
        (BASE.replace("http://www.w3.org/1998/Math/MathML", "urn:wrong"), 10201),
        (PARAMS + PARAMS, 20205),
        (CELL.replace('size="1"', 'size="oops"'), 1016),
        (BASE.replace(' value="2"', ""), 80702),
        (CELL + SPECIES.replace('compartment="cell"', 'compartment="missing"'), 20601),
        (
            CELL
            + SPECIES.replace(
                "initialAmount=", 'initialConcentration="2" initialAmount='
            ),
            20609,
        ),
        (
            CELL + SPECIES.replace('substanceUnits="mole"', 'substanceUnits="second"'),
            20608,
        ),
        (
            CELL
            + SPECIES
            + '<listOfReactions><reaction id="R" reversible="true"><listOfReactants><speciesReference species="absent" constant="true"/></listOfReactants></reaction></listOfReactions>',
            21111,
        ),
        (
            CELL
            + '<listOfReactions><reaction id="R" compartment="missing" reversible="true"/></listOfReactions>',
            21107,
        ),
    ],
)
def test_matches_reference(body: str, code: int) -> None:
    """The selected diagnostic must agree in both ID and severity."""
    xml = _model(body)
    with quiet():
        reference = validate_sbml(
            xml, ValidationOptions(backend="libsbml"), allow_external_models=False
        )
    expected = {
        (e.error_id, e.severity_string.lower())
        for e in reference.errors + reference.warnings
    }
    pair = (code, "warning" if code == 80702 else "error")
    assert pair in expected
    report = validate_sbml_rust(xml)
    with quiet():
        default = validate_sbml(xml)
    assert default.backend == "rust"
    assert default.rust_report == report
    assert pair in {
        (e.error_id, e.severity_string.lower())
        for e in default.errors + default.warnings
    }
    assert pair in {(e["code"], e["severity"]) for e in report["findings"]}
    assert report["complete"] is False
    assert not report["truncated"]
    if getattr(core, "VALIDATION_OPTIONS", False):
        _compare_options(xml)


def _compare_options(xml: str) -> None:
    """Compare every check individually, including counts and their severity."""
    full = ValidationOptions(log_errors=False, specification_checks=False)
    for options in (
        full,
        replace(full, internal_consistency=False),
        replace(full, identifier_consistency=False),
        replace(full, general_consistency=False),
        replace(full, mathml_consistency=False),
        replace(full, sbo_consistency=False),
        replace(full, modeling_practice=False),
        replace(full, overdetermined_model=False),
        replace(full, comp_flat_model=False),
        replace(full, units_consistency=False),
    ):
        with quiet():
            actual = validate_sbml(xml, options, allow_external_models=False)
            reference = validate_sbml(
                xml, replace(options, backend="libsbml"), allow_external_models=False
            )
        assert actual.backend == "rust"
        assert reference.backend == "libsbml"
        assert Counter(
            (e.error_id, e.severity) for e in actual.errors + actual.warnings
        ) == Counter(
            (e.error_id, e.severity) for e in reference.errors + reference.warnings
        ), options


configurable = pytest.mark.skipif(
    not getattr(core, "VALIDATION_OPTIONS", False),
    reason="Requires configurable Rust validation",
)


@configurable
@pytest.mark.parametrize(
    "body",
    [
        BASE.replace('value="2"', 'sboTerm="SBO:0000001" value="2"'),
        PARAMS
        + RULES.replace('assignmentRule variable="y"', "algebraicRule").replace(
            "</assignmentRule>", "</algebraicRule>"
        ),
        BASE.replace('variable="y"', 'variable="1bad"'),
        BASE.replace('constant="true"', 'constant="oops"'),
        BASE.replace('id="k"', 'id=""'),
        BASE.replace('variable="y"', ""),
        PARAMS.replace('id="k"', ""),
        CELL + SPECIES.replace('compartment="cell"', ""),
        *(
            f'<listOfUnitDefinitions><unitDefinition id="abc"><listOfUnits><unit {attributes}/></listOfUnits></unitDefinition></listOfUnitDefinitions>'
            for attributes in (
                'kind="second"',
                'kind="strange" multiplier="1" scale="0" exponent="1"',
                'kind="second" multiplier="1" scale="1.5" exponent="1"',
            )
        ),
        PARAMS.replace("second", "litre", 1)
        + """<listOfEvents><event useValuesFromTriggerTime="true">
        <trigger persistent="true" initialValue="false"><math xmlns="http://www.w3.org/1998/Math/MathML"><apply><gt/><ci>k</ci><ci>y</ci></apply></math></trigger>
        <listOfEventAssignments><eventAssignment variable="y"><math xmlns="http://www.w3.org/1998/Math/MathML"><apply><plus/><ci>k</ci><ci>y</ci></apply></math></eventAssignment></listOfEventAssignments>
        </event></listOfEvents>""",
        BASE.replace(
            "<ci>k</ci>",
            '<apply><csymbol encoding="text" definitionURL="http://www.sbml.org/sbml/symbols/rateOf">rateOf</csymbol><ci>k</ci></apply>',
        ),
    ],
)
def test_configurable_checks(body: str) -> None:
    """Compare category-dependent errors with the reference validator."""
    _compare_options(_model(body))


@configurable
def test_function_result_type_v1() -> None:
    """A Boolean function cannot supply a numeric Version 1 rule."""
    functions = """<listOfFunctionDefinitions><functionDefinition id="f">
        <math xmlns="http://www.w3.org/1998/Math/MathML"><lambda><bvar><ci>x</ci></bvar>
        <apply><gt/><ci>x</ci><cn>0</cn></apply></lambda></math>
        </functionDefinition></listOfFunctionDefinitions>"""
    xml = _model(
        functions + BASE.replace("<ci>k</ci>", "<apply><ci>f</ci><ci>k</ci></apply>")
    )
    _compare_options(
        xml.replace("version2/core", "version1/core").replace(
            'version="2"', 'version="1"'
        )
    )


@configurable
def test_pure_rust_fast_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turning off units must leave all validation in Rust."""

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("unexpected libSBML validation")

    xml = _model(BASE.replace('units="second"', 'units="litre"', 1))
    doc = libsbml.readSBMLFromString(xml)
    monkeypatch.setattr("sbmlutils.validation._check_consistency", unexpected)
    options = ValidationOptions.fast()
    with quiet():
        assert validate_doc(doc, options).backend == "rust"
        assert validate_sbml(xml, options).is_perfect()
        assert not validate_sbml(xml, ValidationOptions.full()).is_valid()
    assert not validate_sbml_rust(xml, validation_options=options)["findings"]
    with pytest.raises(ValueError, match="requires the Rust backend"):
        validate_sbml_rust(xml, validation_options=ValidationOptions(backend="libsbml"))


@configurable
def test_full_packages() -> None:
    """Compare flat and unflattened checks without opening external documents."""
    xml = _composition(BASE.replace(' value="2"', ""))
    for options in (
        ValidationOptions.full(),
        ValidationOptions(rust_packages=True, comp_flat_model=False),
    ):
        with quiet():
            result = validate_sbml(xml, options)
            reference = validate_sbml(xml, replace(options, backend="libsbml"))
        assert result.backend == "rust"
        assert result.rust_report is not None
        assert ("hierarchy" in result.rust_report) == options.comp_flat_model
        assert Counter(e.error_id for e in result.warnings) == Counter(
            e.error_id for e in reference.warnings
        )
        assert any(e.package == "comp" for e in result.warnings)
    with quiet():
        assert (
            validate_sbml(
                _model(BASE).replace(
                    "<sbml ", '<sbml xmlns:u="urn:unsupported" u:required="false" '
                ),
                ValidationOptions.full(),
            ).backend
            == "libsbml"
        )
        with pytest.raises(ValueError, match="External comp"):
            validate_sbml(
                _composition(""), ValidationOptions.full(), allow_external_models=False
            )


@pytest.mark.parametrize("suffix", [".xml", ".xml.gz", ".xml.bz2", ".xml.zip"])
def test_default_matches_reference(tmp_path: Path, suffix: str) -> None:
    """Compare diagnostics independently, keeping repeated rules and severities."""
    xml = _model(BASE.replace('units="second"', 'units="litre"', 1))
    path = tmp_path / f"model{suffix}"
    files.write_text(path, xml)
    with quiet():
        default = validate_sbml(path)
        reference = validate_sbml(path, ValidationOptions(backend="libsbml"))
        with use_python():
            fallback = validate_sbml(path)
    assert default.backend == "rust"
    assert not default.complete
    assert default.rust_report == validate_sbml_rust(xml)
    assert reference.backend == fallback.backend == "libsbml"
    assert reference.complete
    assert reference.rust_report is None
    assert reference.errors == fallback.errors
    assert reference.warnings == fallback.warnings
    assert Counter(
        (e.error_id, e.severity) for e in default.errors + default.warnings
    ) == Counter(
        (e.error_id, e.severity) for e in reference.errors + reference.warnings
    )
    assert not default.is_valid()
    assert 10513 in {err.getErrorId() for err in default.errors}
    assert "Partial Rust screening" in str(default.table().title)
    with pytest.raises(files.InputSizeLimitError):
        validate_sbml(path, max_bytes=10)


def test_native_default_skips_reference_reader_and_checks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The ordinary workflow never calls the reference validator on supported XML."""
    xml = _model(BASE)
    doc = libsbml.readSBMLFromString(xml)
    path = tmp_path / "model.xml"
    files.write_text(path, xml)

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("unexpected libSBML read or consistency check")

    monkeypatch.setattr(libsbml, "readSBMLFromString", unexpected)
    monkeypatch.setattr(libsbml, "readSBMLFromFile", unexpected)
    monkeypatch.setattr("sbmlutils.validation._check_consistency", unexpected)
    with quiet():
        assert validate_sbml(path).backend == "rust"
        with use_rust() as session:
            assert sbml_to_model(path, validate=True).sid == "m"
            assert session.reads == 1
        assert validate_sbml(xml, ValidationOptions(backend="auto")).backend == "rust"
        assert validate_doc(doc).backend == "rust"
        doc.getModel().getParameter("k").setUnits("litre")
        assert not validate_doc(doc).is_valid()
        assert build_document({"id": "m"})
        assert edit_sbml(xml, [{"op": "set_name", "id": "k", "name": "rate"}])


def test_factory_defaults_to_rust(tmp_path: Path) -> None:
    """The result of an ordinary factory write exposes the partial report."""
    from sbmlutils.factory import Model, create_model

    with quiet():
        checked = create_model(Model("m"), tmp_path / "model.xml")
    assert checked.validation is not None
    assert checked.validation.backend == "rust"
    assert checked.validation.rust_report == validate_sbml_rust(checked.sbml_path)


def test_reference_multiplicity() -> None:
    """Each parameter without a value or units contributes its own diagnostics."""
    params = "".join(f'<parameter id="p{i}" constant="true"/>' for i in range(3))
    xml = _model(f"<listOfParameters>{params}</listOfParameters>")
    with quiet():
        result = validate_sbml(xml)
        reference = validate_sbml(xml, ValidationOptions(backend="libsbml"))
    assert result.backend == "rust"
    assert reference.backend == "libsbml"
    assert Counter(
        (e.error_id, e.severity) for e in result.errors + result.warnings
    ) == Counter(
        (e.error_id, e.severity) for e in reference.errors + reference.warnings
    )
    assert result.warning_count == 3
    assert result.error_count == 6


def test_truncated_report_falls_back_to_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never use truncated findings as a verdict, even when they are empty."""
    xml = _model(BASE.replace('units="second"', 'units="litre"', 1))
    clean = validate_sbml_rust(_model(BASE))
    monkeypatch.setattr(
        core, "validate", lambda _source, **_kwargs: {**clean, "truncated": True}
    )
    with quiet():
        result = validate_sbml(xml)
    assert result.backend == "libsbml"
    assert "specification" in result.skipped_checks
    assert not result.is_valid()


def test_explicit_reference_does_not_run_rust(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Reference validation and strict writes stay independent of the Rust engine."""
    from sbmlutils.factory import Model, create_model

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("unexpected Rust validation")

    monkeypatch.setattr(core, "validate", unexpected)
    xml = _model(BASE.replace('units="second"', 'units="litre"', 1))
    with quiet():
        with pytest.raises(SBMLValidationError):
            edit_sbml(
                xml,
                [{"op": "set_name", "id": "k", "name": "rate"}],
                validation_options=ValidationOptions(backend="libsbml"),
            )
        checked = create_model(
            Model("m"),
            tmp_path / "strict.xml",
            raise_on_error=True,
            reference_validation=True,
        )
        assert checked.validation is not None
        assert checked.validation.backend == "libsbml"


def test_reference_fallbacks() -> None:
    """Malformed inputs, packages, disabled checks and external access retain safeguards."""
    with quiet():
        malformed = validate_sbml("<sbml>")
        assert malformed.backend == "libsbml"
        assert not malformed.is_valid()
        level2 = (
            _model(BASE)
            .replace('level="3"', 'level="2"')
            .replace("level3/version2/core", "level2/version2")
        )
        assert validate_sbml(level2).backend == "libsbml"
        expected = "rust" if getattr(core, "VALIDATION_OPTIONS", False) else "libsbml"
        assert validate_sbml(_model(BASE), ValidationOptions.fast()).backend == expected
        assert validate_sbml(FBC_ECOLI_CORE_SBML).backend == "rust"
        assert (
            validate_sbml(
                FBC_ECOLI_CORE_SBML, ValidationOptions(rust_packages=False)
            ).backend
            == "libsbml"
        )
        with pytest.raises(ValueError, match="External comp"):
            validate_sbml(_composition(""), allow_external_models=False)


def test_compressed_input_and_fresh_checks(tmp_path: Path) -> None:
    """Check the current bytes each time, using the public file API."""
    path = tmp_path / "model.xml.gz"
    files.write_text(path, _model(BASE))
    assert not validate_sbml_rust(path)["findings"]
    files.write_text(path, _model(BASE.replace(P, P + P)))
    first = validate_sbml_rust(path)["findings"][0]
    assert first["code"] == 10301
    assert first["line"] == 3
    assert first["element"] == "parameter"
    assert first["id"] == "k"


def test_invalid_or_unsupported_input() -> None:
    """A rejected input cannot be treated as a successful validation."""
    with pytest.raises(ValueError, match="invalid SBML"):
        validate_sbml_rust("<sbml>")
    inconsistent = _model(BASE).replace('level="3"', 'level="2"')
    assert 20102 in {
        item["code"] for item in validate_sbml_rust(inconsistent)["findings"]
    }
    with pytest.raises(ValueError, match="unsupported SBML"):
        validate_sbml_rust(
            inconsistent.replace("level3/version2/core", "level2/version2")
        )


def test_power_dimension_and_final_validation() -> None:
    """Both engines catch a squared time assigned to a time variable."""
    body = BASE.replace("<ci>k</ci>", "<apply><power/><ci>k</ci><cn>2</cn></apply>")
    xml = _model(body)
    report = validate_sbml_rust(xml)
    assert report["complete"] is False
    assert 10513 in {item["code"] for item in report["findings"]}
    with quiet():
        reference = validate_sbml(xml, ValidationOptions(backend="libsbml"))
    assert not reference.is_valid()
    assert 10513 in {e.error_id for e in reference.errors}
    with quiet(), use_rust(), pytest.raises(SBMLValidationError) as error:
        edit_sbml(xml, [{"op": "set_parameter", "id": "k", "value": 4}])
    assert 10513 in {e.error_id for e in error.value.result.errors}


def test_utility_wheel_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """The utilities wheel also works with a released simulation wheel."""
    if not find_spec("sbmlutils_core"):
        pytest.skip("Requires the utilities wheel")
    monkeypatch.delattr(simulation, "sbml", raising=False)
    monkeypatch.delattr(simulation, "validate_sbml", raising=False)
    assert validate_sbml_rust(_model(BASE)) == core.validate(
        _model(BASE), options={"specification": True}
    )


@pytest.mark.parametrize(
    ("path", "attribute", "code"),
    [
        (FBC_ECOLI_CORE_SBML, "fbc:lowerFluxBound", 2020705),
        (FBC_ECOLI_CORE_SBML, "fbc:upperFluxBound", 2020706),
        (COMP_ICG_LIVER, "comp:idRef", 1020702),
        (DISTRIB_UNCERTAINTIES_SBML, "distrib:type", 1520308),
    ],
)
def test_package_reference(path: Path, attribute: str, code: int) -> None:
    """Check primary rule IDs on an in-memory mutation of a package fixture."""
    original = files.read_text(path)
    xml, count = re.subn(
        rf'{attribute}="[^"]+"', f'{attribute}="invalid_test_target"', original, count=1
    )
    assert count == 1
    assert code not in {f["code"] for f in validate_sbml_rust(original)["findings"]}
    with quiet():
        reference = validate_sbml(
            xml, ValidationOptions(backend="libsbml"), allow_external_models=False
        )
    assert code in {e.error_id for e in reference.errors}
    actual = validate_sbml_rust(xml)
    assert code in {e["code"] for e in actual["findings"] if e["severity"] == "error"}
    assert actual == core.validate(xml, options={"specification": True})


@pytest.mark.parametrize(
    ("functions", "rules", "code"),
    [
        (
            [],
            [
                {"kind": "assignment", "variable": "x", "math": "y"},
                {"kind": "assignment", "variable": "y", "math": "x"},
            ],
            20906,
        ),
        (
            [
                {"id": "f", "arguments": ["a"], "math": "g(a)"},
                {"id": "g", "arguments": ["a"], "math": "f(a)"},
            ],
            [],
            20303,
        ),
        ([{"id": "f", "arguments": ["a"], "math": "a+y"}], [], 20304),
        (
            [{"id": "f", "arguments": ["a"], "math": "a"}],
            [{"kind": "assignment", "variable": "x", "math": "f(y,y)"}],
            10219,
        ),
    ],
)
def test_dependency_reference(
    functions: list[dict[str, object]],
    rules: list[dict[str, str]],
    code: int,
) -> None:
    """Check graph diagnostics independently against libSBML."""
    xml = core.build(
        {
            "id": "m",
            "time_units": "second",
            "parameters": [
                {"id": k, "units": "dimensionless", "value": 1, "constant": False}
                for k in ("x", "y")
            ],
            "functions": functions,
            "rules": rules,
        }
    )
    with quiet():
        reference = validate_sbml(
            xml, ValidationOptions(backend="libsbml"), allow_external_models=False
        )
    assert code in {e.error_id for e in reference.errors}
    result = validate_sbml_rust(xml)
    assert code in {e["code"] for e in result["findings"] if e["severity"] == "error"}
    assert core.validate(xml, options={"specification": True}) == result


def test_rust_checks_numeric_syntax() -> None:
    """Numeric syntax errors in edited XML are reported by Rust."""
    source = _model(BASE.replace('value="2"', 'value="two"'))
    with quiet(), use_rust(), pytest.raises(SBMLValidationError) as error:
        edit_sbml(source, [{"op": "set_name", "id": "k", "name": "rate"}])
    assert error.value.result.backend == "rust"
    assert 1016 in {e.error_id for e in error.value.result.errors}


def _composition(body: str, *, deletion: str = "", parent: str = "") -> str:
    """Instantiate a definition or an explicit external model."""
    definitions = f'<comp:listOfModelDefinitions><comp:modelDefinition id="child">{body}</comp:modelDefinition></comp:listOfModelDefinitions>'
    if not body:
        definitions = '<comp:listOfExternalModelDefinitions><comp:externalModelDefinition comp:id="child" comp:source="nested/child.xml"/></comp:listOfExternalModelDefinitions>'
    changes = ""
    if deletion:
        changes = f'<comp:listOfDeletions><comp:deletion comp:idRef="{deletion}"/></comp:listOfDeletions>'
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" level="3" version="2" comp:required="true">
<model id="m" timeUnits="second" extentUnits="mole">{parent}
<comp:listOfSubmodels><comp:submodel comp:id="i" comp:modelRef="child">{changes}</comp:submodel></comp:listOfSubmodels>
</model>
{definitions}
</sbml>"""


@pytest.mark.parametrize(
    ("xml", "code"),
    [
        (_composition(BASE, deletion="k"), 10215),
        (_composition(BASE, deletion="y"), 20901),
        (_composition(BASE, deletion="unknown"), 1020702),
        (_composition(BASE.replace('constant="false"', 'constant="true"')), 20903),
        (_composition(BASE.replace('units="second"', 'units="bogus"', 1)), 10313),
        (_composition(BASE.replace(P, P + P)), 1010301),
        (_composition(BASE.replace('value="2"', 'value="abc"')), 1016),
        (_composition(BASE.replace(' value="2"', "")), 80702),
        (
            _composition(
                BASE,
                parent=PARAMS.replace(Y, "").replace(
                    "/>",
                    '><comp:listOfReplacedElements><comp:replacedElement comp:submodelRef="i" comp:idRef="y"/></comp:listOfReplacedElements></parameter>',
                ),
            ),
            20903,
        ),
    ],
)
def test_invalid_composition_matches_reference(xml: str, code: int) -> None:
    """Include repeated warnings, comp wrappers and structural failures."""
    with quiet():
        reference = validate_sbml(
            xml, ValidationOptions(backend="libsbml"), allow_external_models=False
        )
    expected = Counter(
        (e.error_id, e.severity_string.lower())
        for e in reference.errors + reference.warnings
    )
    assert code in {f["code"] for f in validate_sbml_rust(xml)["findings"]}
    report = validate_sbml_rust(
        xml, validation_options=ValidationOptions(specification_checks=False)
    )
    assert Counter((f["code"], f["severity"]) for f in report["findings"]) == expected
    assert all(1 <= f["line"] <= len(xml.splitlines()) for f in report["findings"])
    if (1090105, "error") in expected:
        hierarchy = report["hierarchy"]
        assert hierarchy["status"] == "flattened"
        assert code in {f["code"] for f in hierarchy["report"]["findings"]}


def test_external_validation_is_explicit(tmp_path: Path) -> None:
    """Files next to the input do not count as authorization to read them."""
    path = tmp_path / "main.xml"
    path.write_text(_composition(""))
    child = tmp_path / "nested" / "child.xml"
    child.parent.mkdir()
    child.write_text(_composition("").replace("nested/child.xml", "../leaf.xml"))
    leaf = tmp_path / "leaf.xml"
    leaf.write_text(_model(BASE))
    assert validate_sbml_rust(path)["hierarchy"] == {
        "status": "unresolved",
        "source": "nested/child.xml",
    }
    sources: dict[str, str | Path] = {"nested/child.xml": child}
    assert validate_sbml_rust(path, sources=sources)["hierarchy"] == {
        "status": "unresolved",
        "source": "leaf.xml",
    }
    sources["leaf.xml"] = leaf
    report = validate_sbml_rust(path, sources=sources)
    hierarchy = report["hierarchy"]
    assert hierarchy["status"] == "flattened"
    assert not report["findings"]
    assert not hierarchy["report"]["findings"]
    if core:
        assert report == core.validate(
            path.read_bytes(),
            options={"specification": True},
            sources={
                "nested/child.xml": child.read_text(),
                "leaf.xml": leaf.read_text(),
            },
        )
    sources["leaf.xml"] = "<sbml>"
    assert validate_sbml_rust(path, sources=sources)["hierarchy"]["status"] == "failed"


@pytest.mark.parametrize(("version", "severity"), [(1, "warning"), (2, "error")])
def test_local_parameter_conflicts_with_reactant(version: int, severity: str) -> None:
    """Version 1 permits a collision that Version 2 rejects."""
    fast = ' fast="false"' if version == 1 else ""
    xml = (
        _model(
            CELL
            + SPECIES
            + f"""<listOfReactions><reaction id="r" reversible="true"{fast}>
<listOfReactants><speciesReference species="s" constant="true" stoichiometry="1"/></listOfReactants>
<kineticLaw><math xmlns="http://www.w3.org/1998/Math/MathML"><ci>s</ci></math>
<listOfLocalParameters><localParameter id="s" value="2"/></listOfLocalParameters>
</kineticLaw></reaction></listOfReactions>"""
        )
        .replace("version2/core", f"version{version}/core")
        .replace('version="2"', f'version="{version}"')
    )
    with quiet():
        reference = validate_sbml(xml, ValidationOptions(backend="libsbml"))
    assert (21173, severity) in {
        (e.error_id, e.severity_string.lower())
        for e in reference.errors + reference.warnings
    }
    assert (21173, severity) in {
        (f["code"], f["severity"]) for f in validate_sbml_rust(xml)["findings"]
    }


@pytest.mark.parametrize(
    ("terms", "overdetermined"),
    [
        (("k", "k"), True),
        (("k", "y"), False),
        (("ky", "k"), False),
        (("ky", "k", "y"), True),
    ],
)
def test_algebraic_matching(terms: tuple[str, ...], overdetermined: bool) -> None:
    """A distinct mutable variable must be available to each algebraic equation."""
    parameters = PARAMS.replace('constant="true"', 'constant="false"')
    rules = []
    for names in terms:
        expr = "".join(f"<ci>{name}</ci>" for name in names)
        if len(names) > 1:
            expr = f"<apply><plus/>{expr}</apply>"
        rules.append(
            f'<algebraicRule><math xmlns="http://www.w3.org/1998/Math/MathML">{expr}</math></algebraicRule>'
        )
    xml = _model(parameters + "<listOfRules>" + "".join(rules) + "</listOfRules>")
    with quiet():
        reference = validate_sbml(xml, ValidationOptions(backend="libsbml"))
    assert (10601 in {e.error_id for e in reference.errors}) is overdetermined
    assert (
        10601 in {f["code"] for f in validate_sbml_rust(xml)["findings"]}
    ) is overdetermined


@pytest.mark.parametrize(
    ("term", "codes"),
    [(2, set()), (185, {10703}), (5, {10703, 99702}), (9999999, {99701})],
)
def test_sbo_parameter_placement(term: int, codes: set[int]) -> None:
    """Distinguish known misplaced, obsolete and unknown ontology terms."""
    xml = _model(BASE.replace('id="k"', f'id="k" sboTerm="SBO:{term:07d}"'))
    with quiet():
        reference = validate_sbml(xml, ValidationOptions(backend="libsbml"))
    assert {e.error_id for e in reference.warnings} == codes
    actual = validate_sbml_rust(xml)
    assert {
        f["code"] for f in actual["findings"] if f["severity"] == "warning"
    } == codes


@configurable
@pytest.mark.parametrize(
    "path", [FBC_ECOLI_CORE_SBML, DISTRIB_UNCERTAINTIES_SBML, COMP_ICG_LIVER]
)
def test_full_package_fixture_matches_reference(path: Path) -> None:
    """Check all diagnostics, including repeated findings in the FBC model."""
    with quiet():
        native = validate_sbml(
            path, ValidationOptions.full(), allow_external_models=False
        )
        reference = validate_sbml(
            path, ValidationOptions(backend="libsbml"), allow_external_models=False
        )
    assert native.backend == "rust"
    assert Counter(
        (e.error_id, e.severity) for e in native.errors + native.warnings
    ) == Counter(
        (e.error_id, e.severity) for e in reference.errors + reference.warnings
    )


def test_old_provider_preserves_custom_options(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never silently ignore disabled categories with an older native engine."""
    monkeypatch.delattr(core, "VALIDATION_OPTIONS", raising=False)
    options = ValidationOptions.fast()
    xml = _model(BASE.replace('units="second"', 'units="litre"', 1))
    with quiet():
        result = validate_sbml(xml, options)
    assert result.backend == "libsbml"
    assert result.is_perfect()
    with pytest.raises(ValueError, match="does not support validation options"):
        validate_sbml_rust(xml, validation_options=options)


@pytest.mark.skipif(
    not getattr(core, "VALIDATION_SPECIFICATION", False),
    reason="requires a wheel with Level 3 specification checks",
)
def test_specification_profile() -> None:
    """Check default coverage, package dispatch and a required Groups attribute."""
    options = ValidationOptions.specification(log_errors=False)
    xml = _model('<g:listOfGroups><g:group g:id="g1"/></g:listOfGroups>').replace(
        "<sbml ",
        '<sbml xmlns:g="http://www.sbml.org/sbml/level3/version1/groups/version1" '
        'g:required="false" ',
    )
    with quiet():
        result = validate_sbml(xml, options)
        reference = validate_sbml(xml, replace(options, backend="libsbml"))
    assert result.backend == "rust"
    assert result.rust_report is not None
    assert result.rust_report["profile"] == "sbml-specification/1"
    assert not result.complete
    assert (
        {e.error_id for e in result.errors}
        == {e.error_id for e in reference.errors}
        == {4020303}
    )
    assert validate_sbml_rust(xml)["profile"] == "sbml-specification/1"
    assert (
        validate_sbml_rust(
            xml, validation_options=ValidationOptions(specification_checks=False)
        )["profile"]
        == "sbml-core/1"
    )


def test_specification_requires_capable_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The direct API must never silently drop the additional checks."""
    monkeypatch.setattr(core, "VALIDATION_SPECIFICATION", False, raising=False)
    options = ValidationOptions.specification()
    with pytest.raises(ValueError, match="specification profile"):
        validate_sbml_rust(_model(""), validation_options=options)
    with quiet():
        assert validate_sbml(_model(""), options).backend == "libsbml"


def test_checked_workflows_use_native_validation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Raising, staging and checked I/O must not change the selected engine."""
    from sbmlutils.factory import Model, create_model
    from sbmlutils.io import read_sbml_checked, write_sbml_checked

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("unexpected libSBML consistency check")

    monkeypatch.setattr("sbmlutils.validation._check_consistency", unexpected)
    with quiet(), use_rust(allow_fallback=False) as session:
        for path in (FBC_ECOLI_CORE_SBML, DISTRIB_UNCERTAINTIES_SBML, COMP_ICG_LIVER):
            assert validate_sbml(path).backend == "rust"
            doc, checked = read_sbml_checked(path)
            assert checked.backend == "rust"
            _, written = write_sbml_checked(doc)
            assert written.backend == "rust"
        for atomic in (False, True):
            created = create_model(
                Model("checked"),
                tmp_path / "model.xml",
                strict=True,
                raise_on_error=True,
                atomic=atomic,
            )
            assert created.validation is not None
            assert created.validation.backend == "rust"
        assert not session.fallbacks


def test_strict_rust_context_disallows_implicit_validation_fallback() -> None:
    """An explicit reference check is independent of implicit fallback policy."""
    level2 = (
        _model("")
        .replace('level="3"', 'level="2"')
        .replace("level3/version2/core", "level2/version2")
    )
    with quiet(), use_rust(allow_fallback=False):
        with pytest.raises(ValueError, match="Rust fallback disabled: validate"):
            validate_sbml(level2)
        assert validate_sbml(level2, ValidationOptions.reference()).backend == "libsbml"


def test_large_reports_keep_diagnostic_multiplicity() -> None:
    """The direct limit stays bounded while high-level callers receive every finding."""
    params = "".join(f'<parameter id="p{i}" constant="true"/>' for i in range(1100))
    xml = _model(f"<listOfParameters>{params}</listOfParameters>")
    assert validate_sbml_rust(xml)["truncated"]
    with quiet():
        actual = validate_sbml(xml, ValidationOptions(log_errors=False))
        reference = validate_sbml(xml, ValidationOptions.reference(log_errors=False))
    if getattr(core, "VALIDATION_EXTENDED_REPORT", False):
        assert actual.backend == "rust"
        assert actual.rust_report is not None
        assert not actual.rust_report["truncated"]
    else:
        assert actual.backend == "libsbml"
    assert Counter(
        (e.error_id, e.severity) for e in actual.errors + actual.warnings
    ) == Counter(
        (e.error_id, e.severity) for e in reference.errors + reference.warnings
    )


@pytest.mark.skipif(
    not getattr(core, "VALIDATION_PACKAGE_CORE_IDS", False),
    reason="requires the updated package validator",
)
def test_rust_uncertainty_scope_and_conflicting_fields() -> None:
    """Check the default backend on package XML that libSBML can silently accept."""
    xml = _model(
        """<listOfParameters>
        <parameter id="p" constant="true" units="second" value="2">
          <d:listOfUncertainties><d:uncertainty>
            <d:uncertParameter d:type="mean" d:var="q"/>
            <d:uncertParameter d:type="distribution">
              <math xmlns="http://www.w3.org/1998/Math/MathML"><ci>q</ci></math>
            </d:uncertParameter>
          </d:uncertainty></d:listOfUncertainties>
        </parameter>
        <parameter id="q" constant="true" units="second" value="3"/>
        </listOfParameters>"""
    ).replace(
        "<sbml ",
        '<sbml xmlns:d="http://www.sbml.org/sbml/level3/version1/distrib/version1" '
        'd:required="true" ',
    )
    invalid = xml.replace('d:var="q"', 'd:var="missing" d:value="2"').replace(
        "<ci>q</ci>", "<ci>absent</ci>"
    )
    with quiet(), use_rust(allow_fallback=False):
        valid = validate_sbml(xml)
        result = validate_sbml(invalid)
    assert valid.backend == result.backend == "rust"
    assert valid.is_valid(), valid.errors
    assert "required package semantics" not in valid.skipped_checks
    assert {e.error_id for e in result.errors} == {10215, 1520307, 1520350}
