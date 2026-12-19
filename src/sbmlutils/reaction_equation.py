"""In `2 A + B -> C [E]`, two units of A and one of B form C. E is a modifier.

Use `+` between species, `=>` or `->` for an irreversible reaction, and
`<=>` or `<->` for a reversible one. Put modifiers in brackets at the end.
Leave one side empty for a source or sink reaction.

```python
from sbmlutils import factory as f

eq = f.ReactionEquation.from_str(
    "2 A + B -> C [E]"
)
assert eq.reactants[0].stoichiometry == 2
assert eq.modifiers[0].species == "E"
print(eq.to_string(modifiers=True))
# 2.0 A + B => C [E]
```

A missing coefficient means one. Numbers can use scientific notation
(`1e-3 A`). To let a rule change a coefficient, give the species reference
an identifier, as in `nu * A => B`, then target `nu` in the rule.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Final

from rich.table import Table
from rich.text import Text

from sbmlutils._native import current_core
from sbmlutils.console import console


@dataclass
class SpeciesReference:
    """One occurrence of a species as a reactant, product or modifier.

    `species` identifies the species in the model. The optional `sid` identifies
    this particular reference, so a rule can change its stoichiometry without
    changing the species itself.

    Use `SpeciesReference("A", 2.0)` for a fixed coefficient or
    `SpeciesReference("A", sid="nu", constant=False)` for a variable one.
    Modifiers carry metadata, but SBML gives them no stoichiometry.
    """

    species: str
    stoichiometry: float | None = None
    sid: str | None = None
    constant: bool = True
    metaId: str | None = field(default=None, repr=False)
    sboTerm: str | None = field(default=None, repr=False)
    name: str | None = field(default=None, repr=False)
    annotations: list | None = field(default=None, repr=False)
    notes: str | None = field(default=None, repr=False)
    keyValuePairs: list[Any] | None = field(default=None, repr=False)

    @property
    def _annotation_extra(self) -> str | None:
        """Pass opaque XML through the species-reference adapter."""
        return getattr(self.annotations, "extra", None)


# Keep old imports, type checks and pickled equations working.
EquationPart = SpeciesReference


REVERSIBILITY_PATTERN: Final = r"<[-=]>"
IRREVERSIBILITY_PATTERN: Final = r"[-=]>"
#: any separator of the two sides, reversible or irreversible
SEPARATOR_PATTERN: Final = r"<?[-=]>"
#: the single modifier list, which closes the equation
MODIFIER_PATTERN: Final = r"\[([^\[\]]*)\]\s*$"
#: the '+' between the parts of a side, but not the sign of an exponent
#: of a stoichiometry in scientific notation like '2.5e+2'
PART_SEPARATOR_PATTERN: Final = r"(?<![0-9.][eE])\+|\+(?!\d)"
REVERSIBILITY_SEPARATOR: Final = r"<=>"
IRREVERSIBILITY_SEPARATOR: Final = r"=>"


class ReactionEquation:
    """Representation of stoichiometric equations with modifiers."""

    class EquationException(ValueError):
        """Exception in Equation, an invalid equation string."""

    def __init__(
        self,
        reactants: list[SpeciesReference] | None = None,
        products: list[SpeciesReference] | None = None,
        modifiers: list[SpeciesReference | str] | None = None,
        reversible: bool = True,
    ):
        """Build an equation from species references.

        For modifiers you can also pass species IDs, such as `["E"]`.
        Pass a `SpeciesReference` when you need to attach notes or annotations.
        """
        self.reversible: bool = reversible
        self.reactants: list[SpeciesReference] = reactants if reactants else []
        self.products: list[SpeciesReference] = products if products else []
        self.modifiers: list[SpeciesReference] = [
            SpeciesReference(species=modifier)
            if isinstance(modifier, str)
            else modifier
            for modifier in (modifiers if modifiers else [])
        ]

    @staticmethod
    def from_str(equation_str: str) -> ReactionEquation:
        """Parse a factory equation, deferring identifier checks to the model."""
        core = current_core()
        factory_parser = getattr(core, "parse_factory_equation", None)
        if not equation_str:
            return ReactionEquation()
        if core is None:
            return _legacy_equation(equation_str)
        try:
            if factory_parser is not None:
                parsed = factory_parser(equation_str)
            else:
                # The older bindings only accept strict SBML identifiers.
                parsed = core.parse_equation(equation_str)
        except ValueError as exc:
            if factory_parser is None:
                return _legacy_equation(equation_str)
            detail = str(exc).removeprefix("invalid request: ")
            raise ReactionEquation.EquationException(
                f"{detail} {ReactionEquation.help()}"
            ) from exc

        def parts(key: str) -> list[SpeciesReference]:
            return [
                SpeciesReference(
                    species=part["species"],
                    stoichiometry=part["stoichiometry"],
                    constant=part["constant"],
                    sid=part["id"],
                )
                for part in parsed[key]
            ]

        return ReactionEquation(
            parts("reactants"),
            parts("products"),
            [m["species"] for m in parsed["modifiers"]],
            parsed["reversible"],
        )

    @staticmethod
    def _to_string_side(items: Iterable[SpeciesReference]) -> str:
        tokens = []
        for item in items:
            stoichiometry = item.stoichiometry
            species = item.species
            sid = item.sid

            if stoichiometry is None:
                tokens.append(f"{sid} * {species}" if sid else species)
            elif abs(1.0 - stoichiometry) < 1e-10:
                tokens.append(species)
            else:
                tokens.append(f"{stoichiometry} {species}")

        return " + ".join(tokens)

    def _to_string_modifiers(self) -> str:
        return f"[{', '.join(modifier.species for modifier in self.modifiers)}]"

    def to_string(self, modifiers: bool = False) -> str:
        """Format the equation, including the modifier list if requested."""
        left = self._to_string_side(self.reactants)
        right = self._to_string_side(self.products)
        sep = REVERSIBILITY_SEPARATOR if self.reversible else IRREVERSIBILITY_SEPARATOR

        if modifiers:
            mod = self._to_string_modifiers()
            return " ".join([left, sep, right, mod])
        return " ".join([left, sep, right])

    def info(self) -> None:
        """Print an overview of the parsed equation.

        The overview is printed on the console of the package, see
        `sbmlutils.console`.
        """
        grid = Table.grid(padding=(0, 2))
        grid.add_column(style="bold")
        grid.add_column()
        for key, value in (
            ("equation", self.to_string(modifiers=True)),
            ("reversible", self.reversible),
            ("reactants", self.reactants),
            ("products", self.products),
            ("modifiers", self.modifiers),
        ):
            grid.add_row(key, Text(str(value)))
        console.print(grid)

    @staticmethod
    def help() -> str:
        """Get help information string."""
        return """
        For information on the supported equation format use
            from sbmlutils import reaction_equation
            help(reaction_equation)
        """


def _legacy_equation(text: str) -> ReactionEquation:
    """Compatibility parser for use_python(), missing and pre-factory bindings."""

    def invalid(message: str) -> ReactionEquation.EquationException:
        return ReactionEquation.EquationException(
            f"{message} {ReactionEquation.help()}"
        )

    if len(text.encode("utf-8")) > 65_536:
        raise invalid("input limit exceeded: reaction equation exceeds 64 KiB")
    match = re.search(MODIFIER_PATTERN, text)
    body = text[: match.start()] if match else text
    if "[" in body or "]" in body:
        raise invalid(
            f"Invalid equation: {text}. Modifier list could not be parsed, "
            "use a single list '[M1, M2]' at the end of the equation."
        )
    sides = re.split(f"({SEPARATOR_PATTERN})", body)
    if len(sides) != 3:
        raise invalid(
            f"Invalid equation: {text}. Equation could not be split into left and "
            "right side, use a single '<=>' or '=>' as separator."
        )

    def side(value: str) -> list[SpeciesReference]:
        value = value.strip()
        if not value:
            return []
        parts = []
        start = 0
        for sign in re.finditer(r"[+-]|$", value):
            item = value[start : sign.start()].strip()
            if (
                sign.end() < len(value)
                and value[sign.end()].isdigit()
                and re.fullmatch(r"[0-9._]+[eE]", item)
            ):
                continue
            if sign.group() == "-":
                raise invalid(
                    f"Invalid equation side: '{value}'. Parts are separated by '+', "
                    "a '-' and negative stoichiometries are not supported."
                )
            start = sign.end()
            if not item:
                raise invalid(
                    f"Invalid equation side: '{value}'. A '+' must separate two species."
                )
            tokens = re.split(r"\s*\*\s*|\s+", item, maxsplit=1)
            if len(tokens) == 1:
                parts.append(SpeciesReference(item, 1.0))
                continue
            coefficient, label = tokens
            species = " ".join(label.split())
            try:
                number = float(coefficient)
            except ValueError:
                parts.append(SpeciesReference(species, sid=coefficient, constant=False))
            else:
                if not math.isfinite(number):
                    raise invalid("Expected finite nonnegative stoichiometry.")
                parts.append(SpeciesReference(species, number))
        return parts

    left, arrow, right = sides
    return ReactionEquation(
        side(left),
        side(right),
        [
            token.strip()
            for token in re.split("[,;]", match.group(1) if match else "")
            if token.strip()
        ],
        arrow.startswith("<"),
    )


# -----------------------------------------------------------------------------
if __name__ == "__main__":
    examples = [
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

    for equation_str in examples:
        console.rule(Text(equation_str), style="white")
        eq = ReactionEquation.from_str(equation_str)
        eq.info()
