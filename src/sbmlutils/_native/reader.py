"""Adapt a checked Rust Core projection to mutable Python factory objects."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from sbmlutils import factory as f
from sbmlutils._metadata_lists import PARSED_EMPTY
from sbmlutils._native import Session, current_core, packages
from sbmlutils._native.metadata import read_metadata
from sbmlutils.factory._core import _ParsedFormula
from sbmlutils.factory._lists import LIST_OWNERS
from sbmlutils.native import RustDocument, _xml
from sbmlutils.parser import _record_document_metadata
from sbmlutils.reaction_equation import ReactionEquation, SpeciesReference
from sbmlutils.validation import ValidationOptions, collect_construction_diagnostics


def _notes(row: dict[str, Any]) -> str | None:
    """Accept only XHTML that the factory can carry on this object."""
    ext = row.get("extensions")
    if not ext or "notes" not in ext:
        return None
    if not ext["notes"].startswith("<notes>"):
        raise ValueError("unsupported metadata or package content")
    return ext["notes"]


def _metadata(
    row: dict[str, Any],
    *,
    uncertainties: bool = True,
    model: bool = False,
    lists: bool = False,
) -> dict[str, Any]:
    ext = row.get("extensions")
    sbo = row.get("sbo_term")
    fields: dict[str, Any] = {
        "sid": row.get("id"),
        "name": row.get("name"),
        "metaId": row.get("meta_id"),
        "sboTerm": f"SBO:{sbo:07d}" if sbo is not None else None,
    }
    if uncertainties:
        fields["uncertainties"] = PARSED_EMPTY
    if ext:
        if (not lists and "lists" in ext) or ext.keys() - {
            "lists",
            "notes",
            "attributes",
            "children",
            "annotation",
        }:
            raise ValueError("unsupported metadata or package content")
        fields["notes"] = _notes(row)
        fields.update(read_metadata(row, model=model))
    else:
        fields["annotations"] = PARSED_EMPTY
        fields["keyValuePairs"] = PARSED_EMPTY
    return fields


def _list_fields(owner: f.Sbase, row: dict[str, Any]) -> None:
    """Preserve list fields on the owner even when it has no other metadata."""
    if ext := row.get("extensions"):
        for tag, fields in ext.get("lists", {}).items():
            if tag not in LIST_OWNERS:
                raise ValueError(f"unsupported list {tag}")
            owner.list_metadata[tag] = f.Sbase(**_metadata(fields))


def _math(xml: str | dict[str, str] | None) -> str:
    if isinstance(xml, _ParsedFormula):
        return xml
    if isinstance(xml, dict):
        return _ParsedFormula.from_mathml(xml["mathml"], xml["formula"])
    if xml is None:
        raise ValueError("unset math")
    core = current_core()
    if core is None or not hasattr(core, "mathml_formula"):
        raise ValueError("requires native MathML support")
    return _ParsedFormula.from_mathml(xml, core.mathml_formula(xml))


def _optional_math(xml: str | dict[str, str] | None) -> str | None:
    return None if xml is None else _math(xml)


def _reference(row: dict[str, Any]) -> SpeciesReference:
    return SpeciesReference(
        species=row["species"],
        stoichiometry=row.get("stoichiometry"),
        constant=row.get("constant", True),
        **_metadata(row, uncertainties=False),
    )


def _reaction(row: dict[str, Any]) -> f.Reaction:
    def refs(key: str) -> list[SpeciesReference]:
        items = row[key]
        if items and isinstance(items[0], dict):
            return [_reference(item) for item in items]
        return items

    law = None
    if "math" in row or row.get("empty_kinetic_law"):
        metadata = row.get("kinetic_law_metadata", {})
        law = f.KineticLaw(
            **_metadata(metadata, lists=True),
            math=_optional_math(row.get("math")),
            local_parameters=[
                f.LocalParameter(
                    value=_number(p.get("value")), unit=p.get("units"), **_metadata(p)
                )
                for p in row["local_parameters"]
            ],
        )
        _list_fields(law, metadata)
    reaction = f.Reaction(
        equation=ReactionEquation(
            refs("reactants"), refs("products"), [*refs("modifiers")], row["reversible"]
        ),
        formula=law,
        fast=row.get("fast", False),
        reversible=row["reversible"],
        compartment=row.get("compartment"),
        **_metadata(row, lists=True),
    )
    _list_fields(reaction, row)
    return reaction


def _event(row: dict[str, Any]) -> f.Event:
    empty = row.get("empty_math", ())
    event = f.Event(
        trigger=f.Trigger(
            **_metadata(row.get("trigger_metadata", {})),
            math=_optional_math(row.get("trigger")),
            persistent=row["persistent"],
            initialValue=row["initial_value"],
        )
        if "trigger" in row or "trigger" in empty
        else None,
        delay=f.Delay(
            _optional_math(row.get("delay")), **_metadata(row.get("delay_metadata", {}))
        )
        if "delay" in row or "delay" in empty
        else None,
        priority=f.Priority(
            _optional_math(row.get("priority")),
            **_metadata(row.get("priority_metadata", {})),
        )
        if "priority" in row or "priority" in empty
        else None,
        useValuesFromTriggerTime=row["use_values_from_trigger_time"],
        assignments=[
            f.EventAssignment(
                variable=a["variable"],
                value=_optional_math(a.get("math")),
                **_metadata(a),
            )
            for a in row["assignments"]
        ],
        **_metadata(row, lists=True),
    )
    _list_fields(event, row)
    return event


def _number(value: float | str | None) -> float | None:
    # The extended JSON schema encodes non-finite numbers as strings.
    if isinstance(value, str):
        if value not in {"INF", "-INF", "NaN"}:
            raise ValueError("unsupported numeric attribute")
        return float(value)
    return value


def _unit(row: dict[str, Any]) -> f.UnitDefinition:
    factors = []
    for factor in row["factors"]:
        fields = factor.get("metadata")
        if fields is not None:
            if fields.get("extensions", {}).keys() - {"annotation", "notes"}:
                raise ValueError("unsupported unit factor extensions")
            factor = factor.copy()
            factor["metadata"] = f.Sbase(**_metadata(fields))
        factors.append(f.Unit(**factor))
    unit = f.UnitDefinition(
        units=factors, **_metadata(row, uncertainties=False, lists=True)
    )
    _list_fields(unit, row)
    return unit


def _parameter(row: dict[str, Any]) -> f.Parameter:
    return f.Parameter(
        value=_number(row.get("value")),
        constant=row["constant"],
        unit=row.get("units"),
        **_metadata(row),
    )


def _compartment(row: dict[str, Any]) -> f.Compartment:
    return f.Compartment(
        value=_number(row.get("size")),
        constant=row["constant"],
        unit=row.get("units"),
        spatialDimensions=row.get("spatial_dimensions"),
        **_metadata(row),
    )


def _species(row: dict[str, Any]) -> f.Species:
    return f.Species(
        compartment=row["compartment"],
        initialAmount=_number(row.get("initial_amount")),
        initialConcentration=_number(row.get("initial_concentration")),
        constant=row["constant"],
        boundaryCondition=row["boundary_condition"],
        substanceUnit=row.get("substance_units"),
        conversionFactor=row.get("conversion_factor"),
        hasOnlySubstanceUnits=row["has_only_substance_units"],
        **_metadata(row),
    )


def _function(row: dict[str, Any]) -> f.Function:
    return f.Function(value=_optional_math(row.get("math")), **_metadata(row))


def _assignment(row: dict[str, Any]) -> f.InitialAssignment:
    return f.InitialAssignment(
        symbol=row["symbol"], value=_optional_math(row.get("math")), **_metadata(row)
    )


def _rule(row: dict[str, Any]) -> f.AssignmentRule | f.RateRule | f.AlgebraicRule:
    value = _optional_math(row.get("math"))
    if row["kind"] == "assignment":
        return f.AssignmentRule(variable=row["variable"], value=value, **_metadata(row))
    if row["kind"] == "rate":
        return f.RateRule(variable=row["variable"], value=value, **_metadata(row))
    return f.AlgebraicRule(value=value, **_metadata(row))


def _constraint(row: dict[str, Any]) -> f.Constraint:
    return f.Constraint(
        math=_optional_math(row.get("math")), message=None, **_metadata(row)
    )


# The native decoder finishes one element at a time. Package adapters still need
# the owner's original fields, so they use the same constructors after projection.
_CONSTRUCTORS: dict[str, Callable[..., Any]] = {
    "math": _ParsedFormula.from_mathml,
    "speciesReference": _reference,
    "modifierSpeciesReference": _reference,
    "unitDefinition": _unit,
    "parameter": _parameter,
    "compartment": _compartment,
    "species": _species,
    "functionDefinition": _function,
    "initialAssignment": _assignment,
    "assignmentRule": _rule,
    "rateRule": _rule,
    "algebraicRule": _rule,
    "constraint": _constraint,
    "reaction": _reaction,
    "event": _event,
}


def _model(data: dict[str, Any]) -> f.Model:
    model = f.Model(
        **_metadata(data, uncertainties=False, model=True, lists=True),
        conversionFactor=data.get("conversion_factor"),
        model_units=f.ModelUnits(
            **{
                key: data.get(f"{key}_units")
                for key in ("time", "length", "area", "volume", "substance", "extent")
            }
        ),
    )
    _list_fields(model, data)
    model.parsed = True

    def extend(key: str, make: Callable[..., Any]) -> None:
        items = data[key]
        if items:
            getattr(model, key).extend(
                map(make, items) if isinstance(items[0], dict) else items
            )

    extend("units", _unit)
    extend("parameters", _parameter)
    extend("compartments", _compartment)
    extend("species", _species)
    extend("functions", _function)
    extend("assignments", _assignment)
    for item in data["rules"]:
        rule = _rule(item) if isinstance(item, dict) else item
        if isinstance(rule, f.AssignmentRule):
            model.rules.append(rule)
        elif isinstance(rule, f.RateRule):
            model.rate_rules.append(rule)
        else:
            model.algebraic_rules.append(rule)
    extend("constraints", _constraint)
    extend("reactions", _reaction)
    extend("events", _event)
    if data.get("packages"):
        packages.decode(
            model, data, metadata=_metadata, math=_math, model_reader=_model
        )
    return model


def try_read(
    session: Session,
    source: Path | str,
    *,
    prepared: RustDocument | None = None,
    promote: bool = False,
    strict_preservation: bool,
    validation_options: ValidationOptions | None,
) -> f.Model | None:
    """Delegate incompatible inputs to the full parser before returning a model."""
    try:
        xml = (
            source if prepared is not None and isinstance(source, str) else _xml(source)
        )
        if promote:
            prepared = None
            if not hasattr(session.core, "promote_local_variables"):
                raise ValueError("local parameter promotion")
            xml = session.core.promote_local_variables(xml)
        # New providers format Core expressions while the XML tree is in memory.
        if (
            prepared is None
            and validation_options is not None
            and validation_options._rust_enabled()
            and hasattr(session.core, "Document")
        ):
            prepared = session.core.Document(xml)
        with f.Sbase.no_authoring_hints():
            if getattr(session.core, "FACTORY_TRANSFER", False) and (
                prepared is None or isinstance(prepared, session.core.Document)
            ):
                if prepared is not None:
                    data = prepared.decode_factory(constructors=_CONSTRUCTORS)
                else:
                    data = session.core.decode_factory(xml, constructors=_CONSTRUCTORS)
            elif prepared is not None:
                data = prepared.decode_factory()
            else:
                decode = getattr(
                    session.core, "decode_factory", session.core.decode_document
                )
                data = decode(xml)
        upgrade_fbc = data.get("packages", {}).get("fbc") == 1 and hasattr(
            session.core, "decode_fbc_v2"
        )
        if upgrade_fbc:
            data = session.core.decode_fbc_v2(xml)
        if "id" not in data or (
            strict_preservation and set(data.get("packages", {})) - {"layout"}
        ):
            raise ValueError("strict package preservation or anonymous model")
        with f.Sbase.no_authoring_hints():
            model = _model(data)
        if upgrade_fbc:
            # FBC v1 makes no strictness claim. Only the v2 writer needs a boolean.
            model.strict = None
        if document := data.get("document"):
            ext = document.get("extensions", {})
            if document.keys() - {"extensions", "meta_id", "sbo_term"} or ext.keys() - {
                "children",
                "notes",
                "annotation",
            }:
                raise ValueError("unsupported document metadata")
            model._document_meta_id = document.get("meta_id")
            model._document_annotation = ext.get("annotation")
            if "sbo_term" in document:
                model._document_sbo = f"SBO:{document['sbo_term']:07d}"
            if "notes" in ext and (strict_preservation or not _notes(document)):
                raise ValueError("document metadata")
            if "notes" in ext:
                with collect_construction_diagnostics() as preservation:
                    _record_document_metadata()
                model._preservation_diagnostics = preservation.diagnostics
    except (OSError, ValueError) as error:
        session.fallback(f"read: {error}")
        return None
    if validation_options is not None:
        from sbmlutils.io import files, validate_sbml

        # Retain the document location for relative comp sources.
        path = None if files.is_xml_source(source) else Path(source).resolve()
        title = str(path) if path else "SBML string"
        if path and model.external_model_definitions:
            from sbmlutils._native.validation import try_validate

            if not validation_options._rust_enabled():
                validate_sbml(path, validation_options)
            elif (
                try_validate(
                    session.core,
                    xml,
                    validation_options,
                    title,
                    source_path=path,
                    prepared=prepared,
                )
                is None
            ):
                # The reference reader needs the original file location.
                session.fallback("validate: unsupported hierarchy")
                validate_sbml(path, validation_options.for_final_output())
        else:
            validate_sbml(
                prepared if prepared is not None else xml, validation_options, title
            )
    session.reads += 1
    return model
