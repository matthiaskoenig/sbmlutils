"""Adapt a checked Rust Core projection to mutable Python factory objects."""

from pathlib import Path
from typing import Any

import libsbml

from sbmlutils import factory as f
from sbmlutils._native import Session
from sbmlutils.factory._core import _ParsedFormula
from sbmlutils.native import _xml
from sbmlutils.parser import _record_document_metadata
from sbmlutils.reaction_equation import EquationPart, ReactionEquation
from sbmlutils.validation import ValidationOptions, collect_construction_diagnostics


def _notes(row: dict[str, Any]) -> str | None:
    """Accept only XHTML that the factory can carry on this object."""
    ext = row.get("extensions")
    if not ext:
        return None
    if ext.keys() != {"notes"} or not ext["notes"].startswith("<notes>"):
        raise ValueError("unsupported metadata or package content")
    return ext["notes"]


def _metadata(row: dict[str, Any], *, uncertainties: bool = True) -> dict[str, Any]:
    sbo = row.get("sbo_term")
    return {
        "sid": row.get("id"),
        "name": row.get("name"),
        "metaId": row.get("meta_id"),
        "sboTerm": f"SBO:{sbo:07d}" if sbo is not None else None,
        "notes": _notes(row),
        "annotations": [],
        "keyValuePairs": [],
        **({"uncertainties": []} if uncertainties else {}),
    }


def _math(xml: str | None) -> str:
    if xml is None:
        raise ValueError("unset math")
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
                    value=_number(p.get("value")), unit=p.get("units"), **_metadata(p)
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
                variable=a["variable"], value=_math(a.get("math")), **_metadata(a)
            )
            for a in row["assignments"]
        ],
        **_metadata(row),
    )


def _number(value: float | str | None) -> float | None:
    # The extended JSON schema encodes non-finite numbers as strings.
    if isinstance(value, str):
        raise ValueError("non-finite numeric attribute")
    return value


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
        if any("metadata" in factor for factor in u["factors"]):
            raise ValueError("unit factor metadata")
        model.units.append(
            f.UnitDefinition(
                units=[f.Unit(**factor) for factor in u["factors"]],
                **_metadata(u, uncertainties=False),
            )
        )
    for p in data["parameters"]:
        model.parameters.append(
            f.Parameter(
                value=_number(p.get("value")),
                constant=p["constant"],
                unit=p.get("units"),
                **_metadata(p),
            )
        )
    for c in data["compartments"]:
        model.compartments.append(
            f.Compartment(
                value=_number(c.get("size")),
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
                initialAmount=_number(s.get("initial_amount")),
                initialConcentration=_number(s.get("initial_concentration")),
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
                symbol=a["symbol"], value=_math(a.get("math")), **_metadata(a)
            )
        )
    for r in data["rules"]:
        value = _math(r.get("math"))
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


def try_read(
    session: Session,
    source: Path | str,
    *,
    strict_preservation: bool,
    validation_options: ValidationOptions | None,
) -> f.Model | None:
    """Delegate incompatible inputs to the full parser before returning a model."""
    try:
        xml = _xml(source)
        # The strict projection rejects all notes. For a factory file, use
        # the extended decoder and check metadata before returning any objects.
        if not strict_preservation and "<notes" in xml:
            data = session.core.decode_document(xml)
            if "packages" in data or "id" not in data:
                raise ValueError("package document or anonymous model")
        else:
            data = session.core.decode(xml)
        with f.Sbase.no_authoring_hints():
            model = _model(data)
        if document := data.get("document"):
            if document.keys() != {"extensions"} or not _notes(document):
                raise ValueError("document metadata")
            with collect_construction_diagnostics() as preservation:
                _record_document_metadata()
            model._preservation_diagnostics = preservation.diagnostics
    except (OSError, ValueError) as error:
        session.fallbacks.append(f"read: {error}")
        return None
    if validation_options is not None:
        from sbmlutils.io import files, validate_sbml

        # Validate the same decoded snapshot. Package inputs have already
        # fallen back to the file reader for relative model resolution.
        title = (
            "SBML string"
            if files.is_xml_source(source)
            else str(Path(source).resolve())
        )
        validate_sbml(xml, validation_options, title, allow_external_models=False)
    session.reads += 1
    return model
