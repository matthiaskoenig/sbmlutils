"""Tests for flattening a comp model from its file."""

import logging
import shutil
from pathlib import Path

import libsbml
import pytest
from paths import NON_ASCII_DIR, NON_ASCII_DIR_WITH_EXTERNALS, SPACE_DIR

from sbmlutils.factory.comp import flatten_sbml, flatten_sbml_doc
from sbmlutils.io import read_sbml
from sbmlutils.resources import COMP_DEX_BODY, COMP_ICG_BODY, COMP_ICG_LIVER
from sbmlutils.validation import SBMLValidationError, ValidationOptions


def write_icg_body(model_dir: Path, liver_dir: str = "") -> Path:
    """Write the icg body model with its external liver model into a directory.

    Args:
        model_dir: directory the body model is written to
        liver_dir: directory of the liver model relative to `model_dir`, empty
            for the same directory

    Returns:
        path of the body model
    """
    liver_path = model_dir / liver_dir / "icg_liver.xml"
    liver_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(COMP_ICG_LIVER, liver_path)

    source = f"{liver_dir}/icg_liver.xml" if liver_dir else "icg_liver.xml"
    body = COMP_ICG_BODY.read_text()
    assert 'comp:source="icg_liver.xml"' in body
    body_path = model_dir / "icg_body.xml"
    body_path.write_text(
        body.replace('comp:source="icg_liver.xml"', f'comp:source="{source}"')
    )
    return body_path


MODEL_DIRS = ["models", SPACE_DIR, NON_ASCII_DIR_WITH_EXTERNALS]


@pytest.mark.parametrize("model_dir", MODEL_DIRS)
@pytest.mark.parametrize("liver_dir", ["", "liver"])
def test_flatten_sbml_relative_paths(
    forbid_chdir: Path, model_dir: str, liver_dir: str
) -> None:
    """A relative input and output path are relative to the working directory."""
    write_icg_body(forbid_chdir / model_dir, liver_dir=liver_dir)

    doc = flatten_sbml(Path(model_dir, "icg_body.xml"), Path("flat/icg_body_flat.xml"))

    assert Path.cwd() == forbid_chdir
    flat_path = forbid_chdir / "flat" / "icg_body_flat.xml"
    assert flat_path.exists()
    assert not (forbid_chdir / model_dir / "flat").exists()
    doc_flat = read_sbml(flat_path)
    assert doc_flat.getModel().getNumSpecies() == doc.getModel().getNumSpecies() > 0


@pytest.mark.parametrize("model_dir", MODEL_DIRS)
def test_flatten_sbml_absolute_paths(tmp_path: Path, model_dir: str) -> None:
    """An absolute path is flattened wherever the working directory is."""
    body_path = write_icg_body(tmp_path / model_dir, liver_dir="liver")

    flatten_sbml(body_path, tmp_path / model_dir / "icg_body_flat.xml")

    assert (tmp_path / model_dir / "icg_body_flat.xml").exists()


def test_flatten_sbml_prints_the_flat_file(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The flat file is output: it is printed, and a success logs nothing."""
    body_path = write_icg_body(tmp_path / "models", liver_dir="liver")
    with caplog.at_level(logging.INFO, logger="sbmlutils"):
        flatten_sbml(body_path, tmp_path / "flat.xml")
    out = capsys.readouterr().out
    assert "Flat SBML written to" in out
    assert "flat.xml" in out
    assert not [r for r in caplog.records if r.levelno == logging.INFO]


#: a comp model whose submodel instantiates a model definition of the same
#: document, so flattening it opens no other file
_SBML_COMP_INTERNAL = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" '
    'xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" '
    'level="3" version="2" comp:required="true">'
    '<model id="top"><comp:listOfSubmodels>'
    '<comp:submodel comp:id="sub" comp:modelRef="md"/>'
    "</comp:listOfSubmodels></model>"
    "<comp:listOfModelDefinitions>"
    '<comp:modelDefinition id="md"><listOfParameters>'
    '<parameter id="k" value="1" constant="true"/>'
    "</listOfParameters></comp:modelDefinition>"
    "</comp:listOfModelDefinitions></sbml>"
)


@pytest.mark.parametrize("model_dir", [SPACE_DIR, NON_ASCII_DIR])
def test_flatten_sbml_without_external_definitions(
    tmp_path: Path, model_dir: str
) -> None:
    """A model which names no other file is flattened in any directory.

    A non-ASCII path is read and written by python, so such a directory works
    on every platform as long as libsbml has no external file to open.
    """
    sbml_path = tmp_path / model_dir / "top.xml"
    sbml_path.parent.mkdir(parents=True)
    sbml_path.write_text(_SBML_COMP_INTERNAL, encoding="utf-8")
    flat_path = tmp_path / model_dir / "top_flat.xml"

    flatten_sbml(sbml_path, flat_path)

    model: libsbml.Model = read_sbml(flat_path).getModel()
    assert model.getNumParameters() == 1
    assert model.getParameter(0).getId() == "sub__k"


def test_flatten_sbml_str_paths(forbid_chdir: Path) -> None:
    """Paths given as `str` are accepted like `Path`."""
    write_icg_body(forbid_chdir / "models")

    flatten_sbml("models/icg_body.xml", "icg_body_flat.xml")

    assert (forbid_chdir / "icg_body_flat.xml").exists()


def test_flatten_sbml_error_keeps_working_directory(forbid_chdir: Path) -> None:
    """A model which cannot be flattened raises and leaves the working directory."""
    body_path = write_icg_body(forbid_chdir / "models")
    (body_path.parent / "icg_liver.xml").unlink()

    with pytest.raises(ValueError, match="could not be flattened"):
        flatten_sbml(Path("models/icg_body.xml"), Path("icg_body_flat.xml"))

    assert Path.cwd() == forbid_chdir
    assert not (forbid_chdir / "icg_body_flat.xml").exists()


@pytest.mark.parametrize("model_dir", MODEL_DIRS)
def test_read_sbml_resolves_external_definitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, model_dir: str
) -> None:
    """A document read from a relative path resolves its external definitions."""
    write_icg_body(tmp_path / model_dir, liver_dir="liver")
    monkeypatch.chdir(tmp_path)

    doc = read_sbml(Path(model_dir, "icg_body.xml"))

    emd: libsbml.ExternalModelDefinition = (
        doc.getPlugin("comp").getListOfExternalModelDefinitions().get(0)
    )
    assert emd.getReferencedModel() is not None


def test_flatten_sbml_raises_for_a_comp_library(tmp_path: Path) -> None:
    """A document with only model definitions has no model to flatten into."""
    sbml_path = tmp_path / "library.xml"
    sbml_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" '
        'xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" '
        'level="3" version="2" comp:required="true">'
        "<comp:listOfModelDefinitions>"
        '<comp:modelDefinition id="md"/>'
        "</comp:listOfModelDefinitions>"
        "</sbml>"
    )
    with pytest.raises(ValueError, match="without a model cannot be flattened"):
        flatten_sbml(sbml_path, sbml_flat_path=tmp_path / "flat.xml")


def test_flatten_sbml_doc_reports_errors_of_the_document(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A document with read errors is not flattened and its errors are reported."""
    doc: libsbml.SBMLDocument = libsbml.readSBMLFromString(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" '
        'xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" '
        'level="3" version="2" comp:required="true">'
        '<model id="m"><listOfParameters>'
        '<parameter id="p" value="1" constant="true" unknown="1"/>'
        "</listOfParameters></model>"
        "</sbml>"
    )
    assert doc.getNumErrors() > 0

    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(ValueError, match="could not be flattened"),
    ):
        flatten_sbml_doc(doc)

    assert "SBML errors in doc, see SBMLDocument error log." in caplog.messages
    assert any("unknown" in message for message in caplog.messages)
    assert doc.isPackageEnabled("comp")


#: the opening `<sbml>` of a comp document, L3V2
_SBML_COMP_HEADER = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" '
    'xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" '
    'level="3" version="2" comp:required="true">'
)

#: a comp model whose flattening is well defined, but whose math names an id
#: which is not defined, so the model is invalid
_SBML_COMP_UNDEFINED_ID = (
    _SBML_COMP_HEADER + '<model id="top"><listOfParameters>'
    '<parameter id="p" constant="false"/>'
    "</listOfParameters><listOfRules>"
    '<assignmentRule variable="p">'
    '<math xmlns="http://www.w3.org/1998/Math/MathML"><ci>undefined</ci></math>'
    "</assignmentRule></listOfRules>"
    '<comp:listOfSubmodels><comp:submodel comp:id="sub" comp:modelRef="md"/>'
    "</comp:listOfSubmodels></model>"
    "<comp:listOfModelDefinitions>"
    '<comp:modelDefinition id="md"><listOfParameters>'
    '<parameter id="k" value="1" constant="true"/>'
    "</listOfParameters></comp:modelDefinition>"
    "</comp:listOfModelDefinitions></sbml>"
)


@pytest.mark.parametrize("model", [COMP_ICG_BODY, COMP_DEX_BODY])
def test_flatten_sbml_validate_does_not_change_the_flat_model(
    tmp_path: Path, model: Path
) -> None:
    """The validation of the comp model only checks, the flat model is the same."""
    flat_paths = {}
    for validate in (False, True):
        flat_paths[validate] = tmp_path / f"flat_{validate}.xml"
        flatten_sbml(model, flat_paths[validate], validate=validate)

    assert flat_paths[False].read_bytes() == flat_paths[True].read_bytes()


def test_flatten_sbml_doc_does_not_validate_by_default() -> None:
    """An invalid model which can be flattened is flattened without validation."""
    doc: libsbml.SBMLDocument = libsbml.readSBMLFromString(_SBML_COMP_UNDEFINED_ID)

    model: libsbml.Model = flatten_sbml_doc(doc).getModel()

    assert model.getParameter("sub__k") is not None


@pytest.mark.parametrize("backend", ["rust", "libsbml"])
def test_flatten_sbml_doc_validate(
    caplog: pytest.LogCaptureFixture, backend: str
) -> None:
    """Check before mutating, with the same backend as other validation calls."""
    doc = libsbml.readSBMLFromString(_SBML_COMP_UNDEFINED_ID)
    options = ValidationOptions.reference() if backend == "libsbml" else None
    with caplog.at_level(logging.ERROR), pytest.raises(SBMLValidationError) as exc:
        flatten_sbml_doc(doc, validate=True, validation_options=options)
    assert exc.value.result.backend == backend
    assert any("undefined" in message for message in caplog.messages)
    assert doc.getPlugin("comp").getNumModelDefinitions() == 1


def test_flatten_sbml_doc_raises_for_an_unresolved_replacement(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A replacement of an element which does not exist fails the flattening.

    libsbml's converter logs the error and reports success, and without the
    check of its error log the replacement would be dropped in silence.
    """
    doc: libsbml.SBMLDocument = libsbml.readSBMLFromString(
        _SBML_COMP_HEADER + '<model id="top"><listOfParameters>'
        '<parameter id="p" value="1" constant="true">'
        "<comp:listOfReplacedElements>"
        '<comp:replacedElement comp:submodelRef="sub" comp:idRef="missing"/>'
        "</comp:listOfReplacedElements></parameter></listOfParameters>"
        '<comp:listOfSubmodels><comp:submodel comp:id="sub" comp:modelRef="md"/>'
        "</comp:listOfSubmodels></model>"
        "<comp:listOfModelDefinitions>"
        '<comp:modelDefinition id="md"><listOfParameters>'
        '<parameter id="k" value="1" constant="true"/>'
        "</listOfParameters></comp:modelDefinition>"
        "</comp:listOfModelDefinitions></sbml>"
    )

    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(ValueError, match="could not be flattened"),
    ):
        flatten_sbml_doc(doc)

    assert any("comp:idRef" in message for message in caplog.messages)
