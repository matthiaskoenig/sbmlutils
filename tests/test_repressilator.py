"""Repressilator example and the scratchpad's reusable example import."""

import libsbml

from examples.repressilator import repressilator
from scripts.build_playground import examples
from scripts.playground_runner import run_cell


def test_repressilator_cycle() -> None:
    """Check all three repressor edges and units on the serialized model."""
    doc = libsbml.readSBMLFromString(repressilator().get_sbml())
    assert doc.getLevel() == 3
    assert doc.getNumErrors() == 0
    assert doc.checkConsistency() == 0
    model = doc.getModel()
    assert model.getNumSpecies() == 6
    assert model.getNumReactions() == 12
    assert model.getSpecies("Y").getInitialAmount() == 20
    for target, repressor in (("X", "PZ"), ("Y", "PX"), ("Z", "PY")):
        reaction = model.getReaction(f"transcribe_{target}")
        assert reaction.getProduct(0).getSpecies() == target
        assert reaction.getModifier(0).getSpecies() == repressor
        assert repressor in libsbml.formulaToL3String(
            reaction.getKineticLaw().getMath()
        )


def test_repressilator_scratchpad_isolation() -> None:
    """Repeated imports must not reuse edits from earlier runs in the worker."""
    code = examples()["Repressilator"]
    assert "from examples.repressilator import repressilator" in code
    changed = run_cell(code + "\nmodel.parameter.n.value = 3")
    original = run_cell(code)
    for result, value in ((changed, 3), (original, 2)):
        doc = libsbml.readSBMLFromString(result.document.xml)
        assert doc.getModel().getParameter("n").getValue() == value
        assert not result.output()["findings"]
