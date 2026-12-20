"""Adapt a checked Rust Core projection to mutable Python factory objects."""

from pathlib import Path
from typing import Any

from sbmlutils import factory as f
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
        fields["uncertainties"] = []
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
        fields["annotations"] = []
        fields["keyValuePairs"] = []
    return fields


def _list_fields(owner: f.Sbase, row: dict[str, Any]) -> None:
    """Preserve list fields on the owner even when it has no other metadata."""
    if ext := row.get("extensions"):
        for tag, fields in ext.get("lists", {}).items():
            if tag not in LIST_OWNERS:
                raise ValueError(f"unsupported list {tag}")
            owner.list_metadata[tag] = f.Sbase(**_metadata(fields))


def _math(xml: str | dict[str, str] | None) -> str:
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


def _reaction(row: dict[str, Any]) -> f.Reaction:
    def refs(key: str) -> list[SpeciesReference]:
        return [
            SpeciesReference(
                species=ref["species"],
                stoichiometry=ref.get("stoichiometry"),
                constant=ref.get("constant", True),
                **_metadata(ref, uncertainties=False),
            )
            for ref in row[key]
        ]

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
    for u in data["units"]:
        factors = []
        for factor in u["factors"]:
            fields = factor.get("metadata")
            if fields is not None:
                if fields.get("extensions", {}).keys() - {"annotation", "notes"}:
                    raise ValueError("unsupported unit factor extensions")
                factor = factor.copy()
                factor["metadata"] = f.Sbase(**_metadata(fields))
            factors.append(f.Unit(**factor))
        model.units.append(
            f.UnitDefinition(
                units=factors,
                **_metadata(u, uncertainties=False, lists=True),
            )
        )
        _list_fields(model.units[-1], u)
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
        model.functions.append(
            f.Function(value=_optional_math(fn.get("math")), **_metadata(fn))
        )
    for a in data["assignments"]:
        model.assignments.append(
            f.InitialAssignment(
                symbol=a["symbol"], value=_optional_math(a.get("math")), **_metadata(a)
            )
        )
    for r in data["rules"]:
        value = _optional_math(r.get("math"))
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
                math=_optional_math(constraint.get("math")),
                message=None,
                **_metadata(constraint),
            )
        )
    model.reactions.extend(_reaction(r) for r in data["reactions"])
    model.events.extend(_event(e) for e in data["events"])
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
        if prepared is not None:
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
