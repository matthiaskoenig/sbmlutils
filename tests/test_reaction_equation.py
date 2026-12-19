"""Test equations."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from sbmlutils import reaction_equation
from sbmlutils.native import use_python
from sbmlutils.reaction_equation import (
    IRREVERSIBILITY_SEPARATOR,
    REVERSIBILITY_SEPARATOR,
    EquationPart,
    ReactionEquation,
)

equations = [
    # constant stoichiometry
    "1.0 S1 + 2 S2 => 2.0 P1 + 2 P2 [M1, M2]",
    "c__gal1p => c__gal + c__phos",
    "e__h2oM <-> c__h2oM",
    "3 atp + 2.0 phos + ki <-> 16.98 tet",
    "c__gal1p => c__gal + c__phos [c__udp, c__utp]",
    "A_ext => A []",
    "=> cit",
    "acoa =>",
    # variable stoichiometry
    "fS1 S1 + 2 S2 => 2.0 P1 + 2 P2 [M1, M2]",
    "f1 c__gal1p => f1 c__gal + f1 c__phos",
    "f1 * e__h2oM <-> f1 * c__h2oM",
    "3 atp + 2.0 phos + ki <-> stet tet",
    "f * c__gal1p => f * c__gal + f * c__phos [c__udp, c__utp]",
    "A_ext => f * A []",
    "=> f * cit",
    "f * acoa =>",
]


@pytest.mark.parametrize("equation", equations)
def test_equation_examples(equation: str) -> None:
    """Test equation examples."""
    eq = ReactionEquation.from_str(equation)
    assert eq
    assert isinstance(eq, ReactionEquation)


def test_equation_1() -> None:
    """Test Equation."""
    eq_string = "c__gal1p => c__gal + c__phos"
    eq = ReactionEquation.from_str(eq_string)
    assert eq.to_string() == eq_string


def test_equation_2() -> None:
    """Test Equation."""
    eq_string = "e__h2oM <-> c__h2oM"
    eq = ReactionEquation.from_str(eq_string)
    assert eq.reversible

    test_res = eq_string.replace("<->", REVERSIBILITY_SEPARATOR)
    assert eq.to_string() == test_res


def test_equation_double_stoichiometry() -> None:
    """Test Equation."""
    eq_string = "3.0 atp + 2.0 phos + ki <-> 16.98 tet"
    eq = ReactionEquation.from_str(eq_string)
    assert eq.reversible

    test_res = eq_string.replace("<->", REVERSIBILITY_SEPARATOR)
    assert eq.to_string() == test_res


def test_equation_modifier() -> None:
    """Test Equation."""
    eq_string = "c__gal1p => c__gal + c__phos [c__udp, c__utp]"
    eq = ReactionEquation.from_str(eq_string)
    assert eq.to_string(modifiers=True) == eq_string


def test_equation_empty_modifier() -> None:
    """Test Equation."""
    eq_string = "A_ext => A []"
    eq = ReactionEquation.from_str(eq_string)
    assert len(eq.modifiers) == 0


def test_equation_no_reactants() -> None:
    """Test Equation."""
    eq_string = " => A"
    eq = ReactionEquation.from_str(eq_string)
    test_res = eq_string.replace("=>", IRREVERSIBILITY_SEPARATOR)
    assert eq.to_string() == test_res


def test_equation_no_products() -> None:
    """Test Equation."""
    eq_string = "B => "
    eq = ReactionEquation.from_str(eq_string)
    test_res = eq_string.replace("=>", IRREVERSIBILITY_SEPARATOR)
    assert eq.to_string() == test_res


def test_modifiers_accept_strings() -> None:
    """Test that the `modifiers=["M1"]` authoring style still works."""
    equation = ReactionEquation.from_str("S1 -> S2 [M1]")
    assert len(equation.modifiers) == 1
    assert equation.modifiers[0].species == "M1"


def test_modifiers_keep_sbase_fields() -> None:
    """Test that a modifier carries its own metaId and sboTerm."""
    equation = ReactionEquation(
        reactants=[EquationPart(species="S1")],
        products=[EquationPart(species="S2")],
        modifiers=[EquationPart(species="M1", metaId="mod1", sboTerm="SBO:0000019")],
    )
    assert equation.modifiers[0].metaId == "mod1"
    assert equation.to_string(modifiers=True) == "S1 <=> S2 [M1]"


def test_scientific_stoichiometry() -> None:
    """A stoichiometry in scientific notation is one number, not two sides."""
    equation = ReactionEquation.from_str("1e-3 A + 2.5E+2 B => C")
    assert [(r.stoichiometry, r.species) for r in equation.reactants] == [
        (1e-3, "A"),
        (250.0, "B"),
    ]
    assert [p.species for p in equation.products] == ["C"]


def test_plus_without_spaces() -> None:
    """Species joined by a '+' without whitespace are still separate species."""
    equation = ReactionEquation.from_str("A+2 B => C")
    assert [(r.stoichiometry, r.species) for r in equation.reactants] == [
        (1.0, "A"),
        (2.0, "B"),
    ]


@pytest.mark.parametrize(
    "equation",
    [
        "A => B => C",
        "A <=> B => C",
        "A => B <=> C",
        "A <=> B <=> C",
        "A -> B -> C",
    ],
)
def test_more_than_two_sides(equation: str) -> None:
    """An equation with more than one separator is rejected, never truncated."""
    with pytest.raises(ValueError, match="left and right side"):
        ReactionEquation.from_str(equation)


def test_modifiers_in_one_list() -> None:
    """The modifiers of a single list at the end are all read."""
    equation = ReactionEquation.from_str("A => B [M1, M2]")
    assert [m.species for m in equation.modifiers] == ["M1", "M2"]
    assert [p.species for p in equation.products] == ["B"]


@pytest.mark.parametrize(
    "equation",
    [
        "A => B [M1] [M2]",
        "A => B [M1] C",
        "A [M1] => B",
        "A => B [M1",
        "A => B M1]",
    ],
)
def test_invalid_modifier_list(equation: str) -> None:
    """Anything but a single modifier list at the end is rejected."""
    with pytest.raises(ValueError, match="Modifier list"):
        ReactionEquation.from_str(equation)


@pytest.mark.parametrize("equation", ["A + => B", "A => + B", "A + + B => C"])
def test_empty_part(equation: str) -> None:
    """A '+' without a species on both sides is rejected."""
    with pytest.raises(ValueError, match="must separate two species"):
        ReactionEquation.from_str(equation)


@pytest.mark.parametrize("equation", ["A - B => C", "-1 A => B", "A => 2 B - C"])
def test_minus_rejected(equation: str) -> None:
    """A '-' is no separator of parts and no sign of a stoichiometry."""
    with pytest.raises(ValueError, match="'-' and negative"):
        ReactionEquation.from_str(equation)


def test_info_prints_instead_of_logging(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """`info` prints the overview of the equation, it is output."""
    with caplog.at_level("DEBUG", logger="sbmlutils.reaction_equation"):
        ReactionEquation.from_str("A => B [C]").info()
    out = capsys.readouterr().out
    assert "reactants" in out
    assert "A => B [C]" in out
    assert caplog.text == ""


def test_permissive_factory_labels_and_compact_coefficients() -> None:
    """Defer SBML identifier checks until the model is constructed."""
    text = "2*A + 1e-3 2B + nu? * a  label <=> 3C [M 1; M?]"
    eq = ReactionEquation.from_str(text)
    with use_python():
        fallback = ReactionEquation.from_str(text)
    for result in (eq, fallback):
        assert result.reversible
        assert result.reactants == [
            EquationPart("A", 2.0),
            EquationPart("2B", 0.001),
            EquationPart("a label", sid="nu?", constant=False),
        ]
        assert result.products == [EquationPart("3C", 1.0)]
        assert result.modifiers == [EquationPart("M 1"), EquationPart("M?")]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("A => B [X] [Y]", "Modifier list"),
        ("A -> B => C", "left and right side"),
        ("A => B +", "must separate two species"),
        ("A => -1 B", "negative stoichiometries"),
        ("NaN A => B", "finite nonnegative"),
        ("INF*A => B", "finite nonnegative"),
        ("1e999 A => B", "finite nonnegative"),
        ("A" * 65_537, "64 KiB"),
    ],
    ids=[
        "modifiers",
        "arrows",
        "empty-term",
        "negative",
        "nan",
        "inf",
        "overflow",
        "size",
    ],
)
def test_factory_diagnostics(text: str, message: str) -> None:
    """Authoring errors retain their Python exception type and help text."""
    with pytest.raises(ReactionEquation.EquationException, match=message) as error:
        ReactionEquation.from_str(text)
    with use_python(), pytest.raises(ReactionEquation.EquationException) as legacy:
        ReactionEquation.from_str(text)
    assert str(error.value) == str(legacy.value)
    assert str(error.value).endswith(ReactionEquation.help())


def test_native_rejection_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """No strict parser retry or Python reparse after native factory rejection."""
    parser = Mock(side_effect=ValueError("invalid request: rejected by native parser"))
    core = SimpleNamespace(parse_factory_equation=parser)
    monkeypatch.setattr(reaction_equation, "current_core", lambda: core)
    with pytest.raises(
        ReactionEquation.EquationException, match=r"^rejected by native"
    ):
        ReactionEquation.from_str("A => B")
    parser.assert_called_once_with("A => B")


def test_old_provider_uses_compatibility_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wheels without a factory parser may reject otherwise valid authoring labels."""
    parser = Mock(side_effect=ValueError("invalid equation identifier"))
    core = SimpleNamespace(parse_equation=parser)
    monkeypatch.setattr(reaction_equation, "current_core", lambda: core)
    assert ReactionEquation.from_str("A => 2B").products == [EquationPart("2B", 1.0)]
    parser.assert_called_once_with("A => 2B")


def test_species_reference_alias_and_parsers() -> None:
    """Both parsers and the factory share the original equation part type."""
    from sbmlutils.factory import SpeciesReference
    from sbmlutils.native import use_rust

    assert SpeciesReference is EquationPart
    for backend in (use_rust, use_python):
        with backend():
            reaction = ReactionEquation.from_str("nu * A => 2 B [E]")
            assert reaction.reactants == [
                SpeciesReference("A", sid="nu", constant=False)
            ]
            assert reaction.products == [SpeciesReference("B", 2)]
            assert reaction.modifiers == [SpeciesReference("E")]
