"""Test model merging functionality."""

import shutil
from pathlib import Path

import libsbml
import pytest
from paths import NON_ASCII_DIR_WITH_EXTERNALS, SPACE_DIR

from examples.merge_models.merge_models import merge_models_example
from sbmlutils import validation
from sbmlutils.factory import comp
from sbmlutils.io import read_sbml, validate_sbml, write_sbml
from sbmlutils.manipulation import merge, merge_models, merge_sbml_files
from sbmlutils.resources import TESTDATA_DIR
from sbmlutils.validation import ValidationOptions

#: output directories relative to the working directory, the merged model
#: resolves its submodels as external model definitions in them
OUT_DIRS = ["out", SPACE_DIR, NON_ASCII_DIR_WITH_EXTERNALS]


@pytest.mark.parametrize("identifier", ["../escaped", "/absolute", "bad/id", "bad id"])
@pytest.mark.parametrize("field", ["model_id", "merged_id"])
def test_merge_rejects_invalid_ids_before_writing(
    tmp_path: Path, identifier: str, field: str
) -> None:
    """Identifiers cannot escape the directory or leave partially written inputs."""
    out = tmp_path / "out"
    out.mkdir()
    path = MERGE_DIR / "BIOMD0000000001.xml"
    models = {identifier if field == "model_id" else "m": path}
    with pytest.raises(ValueError, match="Invalid SBML model identifier"):
        merge_sbml_files(
            models, out, merged_id=identifier if field == "merged_id" else "merged"
        )
    assert list(out.iterdir()) == []
    assert not (tmp_path / "escaped_L3.xml").exists()


def test_merge_rejects_output_symlink_escape(tmp_path: Path) -> None:
    """A preexisting output symlink cannot redirect a merge write elsewhere."""
    out = tmp_path / "out"
    out.mkdir()
    target = tmp_path / "protected.xml"
    target.write_text("keep me", encoding="utf-8")
    try:
        (out / "m_L3.xml").symlink_to(target)
    except OSError:
        pytest.skip("This platform cannot create symlinks")
    with pytest.raises(ValueError, match="outside of the output directory"):
        merge_sbml_files({"m": MERGE_DIR / "BIOMD0000000001.xml"}, out)
    assert target.read_text(encoding="utf-8") == "keep me"


def test_merge_files_compatibility() -> None:
    """Both original import paths still resolve to the file-based merge."""
    assert merge_models is merge_sbml_files
    assert merge.merge_models is merge_sbml_files


def test_merge_models_example(tmp_path: Path) -> None:
    """Test that the example writes a valid merged and a valid flattened model."""
    merge_models_example(output_dir=tmp_path)

    model_ids = [f"BIOMD000000000{k}" for k in range(1, 5)]
    expected = {f"{mid}_L3.xml" for mid in model_ids} | {
        "merged.xml",
        "merged_flat.xml",
    }
    assert {p.name for p in tmp_path.glob("*.xml")} == expected
    for name in ("merged.xml", "merged_flat.xml"):
        vresults = validate_sbml(
            source=tmp_path / name,
            validation_options=ValidationOptions(units_consistency=False),
        )
        assert vresults.error_count == 0, name


def test_biomodel_merge(tmp_path: Path) -> None:
    """Test model merging."""
    merge_dir = TESTDATA_DIR / "manipulation" / "merge"

    # dictionary of ids & paths of models which should be combined
    # here we just bring together the first Biomodels
    model_ids = [f"BIOMD000000000{k}" for k in range(1, 5)]
    model_paths = dict(
        zip(model_ids, [merge_dir / f"{mid}.xml" for mid in model_ids], strict=False)
    )

    # merge model
    out_dir = tmp_path / "output"
    out_dir.mkdir()

    doc = merge_sbml_files(model_paths, output_dir=out_dir)
    assert doc is not None

    # The additional specification checks flag the local parameters with
    # missing units and report the change of locations after flattening.
    result = validation.validate_doc(doc, options=ValidationOptions.fast())
    assert result.backend == "rust"
    assert result.error_count == 0
    assert sorted(e.error_id for e in result.warnings) == [80701] * 20 + [1090106]

    # The checks shared with libSBML should still produce no findings.
    vresults = validation.validate_doc(
        doc,
        options=ValidationOptions(units_consistency=False, specification_checks=False),
    )
    assert vresults.error_count == 0
    assert vresults.warning_count == 0
    assert vresults.all_count == 0

    # flatten the model
    doc_flat = comp.flatten_sbml_doc(doc)
    assert doc_flat is not None

    vresults = validation.validate_doc(
        doc_flat,
        options=ValidationOptions(units_consistency=False, specification_checks=False),
    )
    assert vresults.error_count == 0
    assert vresults.warning_count in [0, 74]
    assert vresults.all_count in [0, 74]

    merged_sbml_path = out_dir / "merged_flat.xml"
    write_sbml(doc_flat, filepath=merged_sbml_path)
    assert merged_sbml_path.exists()


MERGE_DIR = TESTDATA_DIR / "manipulation" / "merge"


def two_models(model_dir: Path) -> dict[str, Path]:
    """Copy two biomodels into a directory.

    Args:
        model_dir: directory the models are copied to

    Returns:
        the ids of the models and their paths
    """
    model_dir.mkdir(parents=True, exist_ok=True)
    model_paths: dict[str, Path] = {}
    for model_id in ["BIOMD0000000001", "BIOMD0000000002"]:
        model_paths[model_id] = model_dir / f"{model_id}.xml"
        shutil.copy(MERGE_DIR / f"{model_id}.xml", model_paths[model_id])
    return model_paths


def emd_sources(doc: libsbml.SBMLDocument) -> list[str]:
    """Get the sources of the external model definitions of a document.

    Args:
        doc: comp document

    Returns:
        the `comp:source` of every external model definition
    """
    emds = doc.getPlugin("comp").getListOfExternalModelDefinitions()
    return [emds.get(k).getSource() for k in range(emds.size())]


@pytest.mark.parametrize("out_dir", OUT_DIRS)
def test_merge_models_relative_paths(forbid_chdir: Path, out_dir: str) -> None:
    """Relative paths are relative to the working directory, which is kept."""
    two_models(forbid_chdir / "models")
    (forbid_chdir / out_dir).mkdir(parents=True)
    model_paths = {
        "BIOMD0000000001": Path("models/BIOMD0000000001.xml"),
        "BIOMD0000000002": Path("models/BIOMD0000000002.xml"),
    }

    doc = merge_sbml_files(model_paths, output_dir=Path(out_dir))

    assert Path.cwd() == forbid_chdir
    out_path = forbid_chdir / out_dir
    assert (out_path / "merged.xml").exists()
    assert (out_path / "merged_flat.xml").exists()
    assert emd_sources(doc) == ["BIOMD0000000001_L3.xml", "BIOMD0000000002_L3.xml"]
    assert emd_sources(read_sbml(out_path / "merged.xml")) == emd_sources(doc)
    assert not (out_path / out_dir).exists()


def test_merge_models_str_paths(tmp_path: Path) -> None:
    """Paths given as `str` are accepted like `Path`."""
    model_paths = {mid: str(p) for mid, p in two_models(tmp_path / "models").items()}
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    doc = merge_sbml_files(model_paths, output_dir=str(out_dir), flatten=False)

    assert doc is not None
    assert (out_dir / "merged.xml").exists()


def test_merge_models_keeps_model_paths(tmp_path: Path) -> None:
    """The dictionary of the caller is not changed."""
    model_paths = two_models(tmp_path / "models")
    expected = dict(model_paths)

    merge_sbml_files(model_paths, output_dir=tmp_path, flatten=False)

    assert model_paths == expected


@pytest.mark.parametrize("sbml_version", [1, 2])
def test_merge_models_level_and_version(tmp_path: Path, sbml_version: int) -> None:
    """The merged model and its external models have the requested version."""
    model_paths = two_models(tmp_path / "models")

    doc = merge_sbml_files(
        model_paths, output_dir=tmp_path, flatten=False, sbml_version=sbml_version
    )

    assert (doc.getLevel(), doc.getVersion()) == (3, sbml_version)
    for path in [tmp_path / "merged.xml", tmp_path / "BIOMD0000000001_L3.xml"]:
        doc_written = read_sbml(path)
        assert (doc_written.getLevel(), doc_written.getVersion()) == (3, sbml_version)


def test_merge_models_unconvertible_model(tmp_path: Path) -> None:
    """A model which cannot be converted to the requested version raises."""
    doc = libsbml.SBMLDocument(3, 2)
    model: libsbml.Model = doc.createModel()
    model.setId("rate_of")
    k: libsbml.Parameter = model.createParameter()
    k.setId("k")
    k.setValue(1.0)
    k.setConstant(True)
    x: libsbml.Parameter = model.createParameter()
    x.setId("x")
    x.setValue(1.0)
    x.setConstant(False)
    rule: libsbml.RateRule = model.createRateRule()
    rule.setVariable("x")
    rule.setMath(libsbml.parseL3Formula("rateOf(k)"))
    path = tmp_path / "rate_of.xml"
    write_sbml(doc, filepath=path)

    with pytest.raises(ValueError, match="cannot be converted to SBML L3V1"):
        merge_sbml_files({"rate_of": path}, output_dir=tmp_path, flatten=False)


@pytest.mark.parametrize(("sbml_level", "sbml_version"), [(2, 4), (3, 3)])
def test_merge_models_unsupported_level_and_version(
    tmp_path: Path, sbml_level: int, sbml_version: int
) -> None:
    """Only SBML L3V1 and L3V2 can hold a comp model."""
    with pytest.raises(ValueError, match="SBML L3V1 or L3V2"):
        merge_sbml_files(
            two_models(tmp_path / "models"),
            output_dir=tmp_path,
            sbml_level=sbml_level,
            sbml_version=sbml_version,
        )


def test_merge_models_ids_differ_from_model_ids(tmp_path: Path) -> None:
    """The ids of the external models need not be the ids of their models."""
    model_paths = two_models(tmp_path / "models")
    renamed = {"first": model_paths["BIOMD0000000001"]}
    renamed["second"] = model_paths["BIOMD0000000002"]

    doc = merge_sbml_files(renamed, output_dir=tmp_path)

    vresults = validation.validate_doc(
        doc, options=ValidationOptions(units_consistency=False)
    )
    assert vresults.error_count == 0
    assert (tmp_path / "merged_flat.xml").exists()


@pytest.mark.parametrize("out_dir", OUT_DIRS)
def test_merge_models_submodel_sbo_term(tmp_path: Path, out_dir: str) -> None:
    """A submodel has the SBO term of the model it instantiates."""
    model_paths = two_models(tmp_path / "models")
    doc = read_sbml(model_paths["BIOMD0000000001"])
    doc.getModel().setSBOTerm("SBO:0000062")
    write_sbml(doc, filepath=model_paths["BIOMD0000000001"])
    (tmp_path / out_dir).mkdir(parents=True)

    merged_doc = merge_sbml_files(
        model_paths, output_dir=tmp_path / out_dir, flatten=False
    )

    comp_model: libsbml.CompModelPlugin = merged_doc.getModel().getPlugin("comp")
    assert comp_model.getSubmodel("BIOMD0000000001").getSBOTermID() == "SBO:0000062"
    assert not comp_model.getSubmodel("BIOMD0000000002").isSetSBOTerm()


INHERITED_VALUES_SBML = """<?xml version="1.0" encoding="UTF-8"?>
<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core" level="3" version="1">
  <model id="{sid}" conversionFactor="cf_model" substanceUnits="mole"
         volumeUnits="litre" areaUnits="area" lengthUnits="metre">
    <listOfUnitDefinitions>
      <unitDefinition id="area">
        <listOfUnits>
          <unit kind="metre" exponent="2" scale="0" multiplier="1"/>
        </listOfUnits>
      </unitDefinition>
    </listOfUnitDefinitions>
    <listOfCompartments>
      <compartment id="c3" spatialDimensions="3" size="1" constant="true"/>
      <compartment id="c2" spatialDimensions="2" size="1" constant="true"/>
      <compartment id="c1" spatialDimensions="1" size="1" constant="true"/>
      <compartment id="c0" spatialDimensions="0" constant="true"/>
      <compartment id="own" spatialDimensions="3" size="1" units="item" constant="true"/>
    </listOfCompartments>
    <listOfSpecies>
      <species id="S1" compartment="c3" initialAmount="0"
               hasOnlySubstanceUnits="false" boundaryCondition="false" constant="false"/>
      <species id="S2" compartment="c3" initialAmount="1" substanceUnits="item"
               conversionFactor="cf_species"
               hasOnlySubstanceUnits="false" boundaryCondition="false" constant="false"/>
    </listOfSpecies>
    <listOfParameters>
      <parameter id="cf_model" value="4" constant="true"/>
      <parameter id="cf_species" value="3" constant="true"/>
    </listOfParameters>
  </model>
</sbml>
"""


def test_merge_models_keeps_inherited_values(tmp_path: Path) -> None:
    """The flat model keeps the values inherited from the attributes of a model."""
    model_paths = {}
    for sid in ["m1", "m2"]:
        model_paths[sid] = tmp_path / f"{sid}.xml"
        model_paths[sid].write_text(INHERITED_VALUES_SBML.format(sid=sid))

    merge_sbml_files(
        model_paths, output_dir=tmp_path, validate=False, validate_input=False
    )

    model: libsbml.Model = read_sbml(tmp_path / "merged_flat.xml").getModel()
    for sid in model_paths:
        species = {s: model.getSpecies(f"{sid}__{s}") for s in ["S1", "S2"]}
        assert species["S1"].getConversionFactor() == f"{sid}__cf_model"
        assert species["S1"].getSubstanceUnits() == "mole"
        # a value on the element itself is not replaced
        assert species["S2"].getConversionFactor() == f"{sid}__cf_species"
        assert species["S2"].getSubstanceUnits() == "item"
        units = {
            c: model.getCompartment(f"{sid}__{c}").getUnits()
            for c in ["c3", "c2", "c1", "c0", "own"]
        }
        assert units == {
            "c3": "litre",
            "c2": f"{sid}__area",
            "c1": "metre",
            "c0": "",
            "own": "item",
        }


def test_merge_models_raises_for_a_file_without_a_model(tmp_path: Path) -> None:
    """A document without a model has nothing to merge."""
    sbml_path = tmp_path / "empty.xml"
    write_sbml(libsbml.SBMLDocument(3, 2), filepath=sbml_path)
    with pytest.raises(ValueError, match="has no model to merge"):
        merge_sbml_files({"empty": sbml_path}, output_dir=tmp_path)


@pytest.mark.parametrize(
    "collision", ["later_input", "hardlink", "merged", "flat", "self"]
)
def test_merge_protects_inputs_and_output_paths(tmp_path: Path, collision: str) -> None:
    """A converted model must never overwrite a source or the merged document."""
    src = MERGE_DIR / "BIOMD0000000001.xml"
    first = tmp_path / "source.xml"
    shutil.copy(src, first)
    paths = {"a": first}
    if collision == "later_input":
        paths["b"] = tmp_path / "a_L3.xml"
        shutil.copy(MERGE_DIR / "BIOMD0000000002.xml", paths["b"])
    elif collision == "hardlink":
        (tmp_path / "a_L3.xml").hardlink_to(first)
    elif collision in {"merged", "flat"}:
        paths["b"] = tmp_path / (
            "merged.xml" if collision == "merged" else "merged_flat.xml"
        )
        shutil.copy(src, paths["b"])
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError, match="Merge path collision"):
        merge_sbml_files(
            paths, tmp_path, merged_id="a_L3" if collision == "self" else "merged"
        )
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}


def test_merge_failed_conversion_preserves_outputs(tmp_path: Path) -> None:
    """Conversion failures leave previously generated files alone."""
    original = tmp_path / "a_L3.xml"
    original.write_bytes(b"keep")
    broken = tmp_path / "bad.xml"
    broken.write_bytes(b"<broken")
    with pytest.raises(ValueError, match="could not be read"):
        merge_sbml_files(
            {"a": MERGE_DIR / "BIOMD0000000001.xml", "b": broken}, tmp_path
        )
    assert original.read_bytes() == b"keep"
    assert set(tmp_path.iterdir()) == {original, broken}
