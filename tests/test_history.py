"""Test history on SBML models."""

from pathlib import Path

import libsbml
import pytest

from sbmlutils.factory import (
    Creator,
    Document,
    Model,
    ModelDefinition,
    create_model,
    date_now,
    set_model_history,
)
from sbmlutils.native import use_python
from sbmlutils.parser import sbml_to_model
from sbmlutils.validation import PreservationError


def test_date_now() -> None:
    """Test date now."""
    now = date_now()
    assert now


def test_set_model_history() -> None:
    """Test setting model history."""
    creators = [
        Creator(
            familyName="Koenig",
            givenName="Matthias",
            email="konigmatt@googlemail.com",
            organization="Test organisation",
        )
    ]
    sbmlns = libsbml.SBMLNamespaces(3, 1)
    doc = libsbml.SBMLDocument(sbmlns)
    model = doc.createModel()
    set_model_history(model, creators)

    # check if history was written correctly
    h = model.getModelHistory()
    assert h is not None
    assert h.getNumCreators() == 1
    c = h.getCreator(0)
    assert c.getFamilyName() == "Koenig"
    assert c.getGivenName() == "Matthias"
    assert c.getEmail() == "konigmatt@googlemail.com"
    assert c.getOrganization() == "Test organisation"


def _creator() -> Creator:
    return Creator(
        familyName="König",
        givenName="M.",
        email="m@example.org",
        organization="Lab & Co",
    )


def test_history_edit_and_write(tmp_path: Path) -> None:
    """Read, edit and reload structured creators and ordered timestamps."""
    created = "2024-01-02T03:04:05+02:00"
    modified = ["2025-01-01T04:05:06Z", "2025-02-01T04:05:06-03:00"]
    model = Model("m", creators=[_creator()], created=created, modified=modified)
    modified.clear()
    doc = Document(model).create_sbml()
    doc.unsetNotes()
    xml = libsbml.writeSBMLToString(doc)
    with use_python():
        reference = sbml_to_model(xml, strict_preservation=True)
    parsed = sbml_to_model(xml, strict_preservation=True)
    assert parsed.creators == reference.creators == [_creator()]
    assert parsed.created == reference.created == created
    assert (
        parsed.modified
        == reference.modified
        == [
            "2025-01-01T04:05:06Z",
            "2025-02-01T04:05:06-03:00",
        ]
    )
    parsed.creators.append(Creator("Example", "Sam", "", ""))
    assert parsed.modified is not None
    parsed.modified.append("2026-03-01T00:00:00Z")
    parsed.created = "2023-02-03T00:00:00Z"
    path = tmp_path / "edited.xml"
    create_model(parsed, path, validate=False, strict_preservation=True)
    saved = libsbml.readSBMLFromFile(str(path))
    history = saved.getModel().getModelHistory()
    assert history.getNumCreators() == 2
    assert history.getCreator(0).getOrganization() == "Lab & Co"
    assert history.getCreator(1).getFamilyName() == "Example"
    assert not history.getCreator(1).isSetEmail()
    assert history.getCreatedDate().getDateAsString() == parsed.created
    assert [
        history.getModifiedDate(i).getDateAsString()
        for i in range(history.getNumModifiedDates())
    ] == parsed.modified


@pytest.mark.parametrize("created", [None, "2024-01-01T00:00:00Z"])
def test_optional_history_dates(created: str | None) -> None:
    """A missing timestamp remains absent through a read and a write."""
    model = Model("m", creators=[_creator()], created=created, modified=[])
    doc = Document(model).create_sbml()
    with use_python():
        parsed = sbml_to_model(libsbml.writeSBMLToString(doc))
    assert parsed.created == created
    assert parsed.modified == []
    rebuilt = Document(parsed).create_sbml()
    history = rebuilt.getModel().getModelHistory()
    assert history.isSetCreatedDate() == bool(created)
    assert history.getNumModifiedDates() == 0


def test_history_defaults_and_merge() -> None:
    """Defaults remain automatic on merge, explicit dates stay independent."""
    m = Model("m", creators=[_creator()])
    merged = Model.merge_definitions([m, Model("last")])
    assert merged.modified is None
    d = Document(merged).create_sbml()
    h = d.getModel().getModelHistory()
    assert h.isSetCreatedDate()
    assert h.getNumModifiedDates() == 1
    set_model_history(d.getModel(), m.creators, set_timestamps=False)
    assert (
        d.getModel().getModelHistory().getCreatedDate().getDateAsString()
        == "1900-01-01T00:00:00Z"
    )
    m.modified = ["2024-01-01T00:00:00Z"]
    merged = Model.merge_definitions([m, Model("last")])
    m.modified.clear()
    assert merged.modified == ["2024-01-01T00:00:00Z"]


def test_history_inside_model_definition() -> None:
    """A comp definition has its own creator list and dates."""
    part = ModelDefinition("inner", creators=[_creator()], modified=[])
    doc = Document(Model("outer", model_definitions=[part])).create_sbml()
    doc.unsetNotes()
    with use_python():
        parsed = sbml_to_model(libsbml.writeSBMLToString(doc), strict_preservation=True)
    assert not parsed.creators
    assert parsed.model_definitions[0].creators == [_creator()]
    assert parsed.model_definitions[0].modified == []


def test_unsupported_element_history_is_reported() -> None:
    """Strict preservation still catches losses outside a model."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    model.setId("m")
    parameter = model.createParameter()
    parameter.setId("p")
    parameter.setConstant(True)
    set_model_history(parameter, [_creator()])
    with use_python(), pytest.raises(PreservationError, match="non-model"):
        sbml_to_model(libsbml.writeSBMLToString(doc), strict_preservation=True)


def test_invalid_history_dates() -> None:
    """Reject dates which cannot be written faithfully by both backends."""
    with pytest.raises(ValueError, match="creator"):
        Document(Model("m", created="2025-01-01T00:00:00Z")).create_sbml()
    for value in ("invalid", "2025-02-29", "2024-04-01T11:00:00.123Z"):
        with pytest.raises(ValueError, match="history date"):
            Document(Model("m", creators=[_creator()], modified=[value])).create_sbml()


def test_unstructured_creator_preservation() -> None:
    """A vCard formatted name cannot be split into family and given names."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    model.setId("m")
    model.setMetaId("meta_m")
    history = libsbml.ModelHistory()
    creator = libsbml.ModelCreator()
    creator.setName("A single display name")
    history.addCreator(creator)
    assert model.setModelHistory(history) == libsbml.LIBSBML_OPERATION_SUCCESS
    with use_python(), pytest.raises(PreservationError, match="unstructured creator"):
        sbml_to_model(libsbml.writeSBMLToString(doc), strict_preservation=True)
