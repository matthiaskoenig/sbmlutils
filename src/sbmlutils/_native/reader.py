"""Adapt a checked Rust Core projection to mutable Python factory objects."""

from pathlib import Path
from typing import Any

import libsbml

from sbmlutils import factory as f
from sbmlutils._native import Session
from sbmlutils.factory._core import _ParsedFormula
from sbmlutils.native import _xml
from sbmlutils.reaction_equation import EquationPart, ReactionEquation


def _metadata(row: dict[str, Any], *, uncertainties: bool = True) -> dict[str, Any]:
    sbo = row.get("sbo_term")
    return {
        "sid": row.get("id"),
        "name": row.get("name"),
        "metaId": row.get("meta_id"),
        "sboTerm": f"SBO:{sbo:07d}" if sbo is not None else None,
        "annotations": [],
        "keyValuePairs": [],
        **({"uncertainties": []} if uncertainties else {}),
    }


def _math(xml: str) -> str:
    ast = libsbml.readMathMLFromString(xml)
    if ast is None or not ast.isWellFormedASTNode():
        raise ValueError("unrecognized MathML")
    return _ParsedFormula(ast)


def _reaction(row: dict[str, Any]) -> f.Reaction:
    def refs(key: str) -> list[EquationPart]:
        return [
            EquationPart(
                species=ref["species"],
                stoichiometry=ref.get("stoichiometry"),
                constant=ref.get("constant", True),
                **_metadata(ref, uncertainties=False),
            )
            for ref in row[key]
        ]

    law = None
    if "math" in row:
        law = f.KineticLaw(
            **_metadata(row.get("kinetic_law_metadata", {})),
            math=_math(row["math"]),
            local_parameters=[
                f.LocalParameter(
                    value=p.get("value"), unit=p.get("units"), **_metadata(p)
                )
                for p in row["local_parameters"]
            ],
        )
    return f.Reaction(
        equation=ReactionEquation(
            refs("reactants"), refs("products"), [*refs("modifiers")], row["reversible"]
        ),
        formula=law,
        reversible=row["reversible"],
        compartment=row.get("compartment"),
        **_metadata(row),
    )


def _event(row: dict[str, Any]) -> f.Event:
    return f.Event(
        trigger=f.Trigger(
            **_metadata(row.get("trigger_metadata", {})),
            math=_math(row["trigger"]),
            persistent=row["persistent"],
            initialValue=row["initial_value"],
        ),
        delay=f.Delay(_math(row["delay"]), **_metadata(row.get("delay_metadata", {})))
        if "delay" in row
        else None,
        priority=f.Priority(
            _math(row["priority"]), **_metadata(row.get("priority_metadata", {}))
        )
        if "priority" in row
        else None,
        useValuesFromTriggerTime=row["use_values_from_trigger_time"],
        assignments=[
            f.EventAssignment(
                variable=a["variable"], value=_math(a["math"]), **_metadata(a)
            )
            for a in row["assignments"]
        ],
        **_metadata(row),
    )


def _model(data: dict[str, Any]) -> f.Model:
    model = f.Model(
        **_metadata(data, uncertainties=False),
        conversionFactor=data.get("conversion_factor"),
        model_units=f.ModelUnits(
            **{
                key: data.get(f"{key}_units")
                for key in ("time", "length", "area", "volume", "substance", "extent")
            }
        ),
    )
    model.parsed = True
    for u in data["units"]:
        model.units.append(
            f.UnitDefinition(
                units=[f.Unit(**factor) for factor in u["factors"]],
                **_metadata(u, uncertainties=False),
            )
        )
    for p in data["parameters"]:
        model.parameters.append(
            f.Parameter(
                value=p.get("value"),
                constant=p["constant"],
                unit=p.get("units"),
                **_metadata(p),
            )
        )
    for c in data["compartments"]:
        model.compartments.append(
            f.Compartment(
                value=c.get("size"),
                constant=c["constant"],
                unit=c.get("units"),
                spatialDimensions=c.get("spatial_dimensions"),
                **_metadata(c),
            )
        )
    for s in data["species"]:
        model.species.append(
            f.Species(
                compartment=s["compartment"],
                initialAmount=s.get("initial_amount"),
                initialConcentration=s.get("initial_concentration"),
                constant=s["constant"],
                boundaryCondition=s["boundary_condition"],
                substanceUnit=s.get("substance_units"),
                conversionFactor=s.get("conversion_factor"),
                hasOnlySubstanceUnits=s["has_only_substance_units"],
                **_metadata(s),
            )
        )
    for fn in data["functions"]:
        model.functions.append(f.Function(value=_math(fn["math"]), **_metadata(fn)))
    for a in data["assignments"]:
        model.assignments.append(
            f.InitialAssignment(
                symbol=a["symbol"], value=_math(a["math"]), **_metadata(a)
            )
        )
    for r in data["rules"]:
        value = _math(r["math"])
        if r["kind"] == "assignment":
            model.rules.append(
                f.AssignmentRule(variable=r["variable"], value=value, **_metadata(r))
            )
        elif r["kind"] == "rate":
            model.rate_rules.append(
                f.RateRule(variable=r["variable"], value=value, **_metadata(r))
            )
        else:
            model.algebraic_rules.append(f.AlgebraicRule(value=value, **_metadata(r)))
    for constraint in data["constraints"]:
        model.constraints.append(
            f.Constraint(
                math=_math(constraint["math"]), message=None, **_metadata(constraint)
            )
        )
    model.reactions.extend(_reaction(r) for r in data["reactions"])
    model.events.extend(_event(e) for e in data["events"])
    return model


def try_read(session: Session, source: Path | str) -> f.Model | None:
    """Delegate incompatible inputs to the full parser before returning a model."""
    try:
        xml = _xml(source)
        with f.Sbase.no_authoring_hints():
            model = _model(session.core.decode(xml))
    except (OSError, ValueError) as error:
        session.fallbacks.append(f"read: {error}")
        return None
    session.reads += 1
    return model
