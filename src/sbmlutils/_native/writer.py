"""Translate factory definitions into the typed Level 3 Core writer contract."""

from collections.abc import Callable
from math import isfinite, isnan
from pathlib import Path
from typing import Any

import libsbml

from sbmlutils import factory as f
from sbmlutils._native import Session, packages
from sbmlutils._native.metadata import apply_external, write_metadata
from sbmlutils.factory._core import _ParsedFormula, _sbo_term
from sbmlutils.factory.model import _report_never_changed
from sbmlutils.io import files
from sbmlutils.metadata.annotator import ExternalAnnotation
from sbmlutils.reaction_equation import SpeciesReference

_unit = f.UnitDefinition.get_uid_for_unit


def _number(value: float | str | None) -> float | str | None:
    """Represent IEEE special values explicitly at the JSON boundary."""
    if isinstance(value, str):
        raise ValueError("symbolic numeric attribute")
    if value is None or isfinite(value):
        return value
    return "NaN" if isnan(value) else "INF" if value > 0 else "-INF"


def _encode(document: f.Document, *, hints: list[f.Sbase] | None) -> dict[str, Any]:
    def _named(obj: Any) -> dict[str, Any]:
        """Decline any metadata that the portable writer cannot carry yet."""
        if getattr(obj, "port", None):
            raise ValueError("unsupported metadata or automatic port")
        if hints is not None and isinstance(obj, f.Sbase):
            hints.append(obj)
        row: dict[str, Any] = {}
        if obj.notes is not None:
            if not obj.notes.startswith(("<body", "<html")):
                raise ValueError("unsupported notes")
            row["extensions"] = {"notes": f"<notes>{obj.notes}</notes>"}
        if obj.sid is not None:
            row["id"] = obj.sid
        if obj.name is not None:
            row["name"] = obj.name
        if obj.metaId is not None:
            if not libsbml.SyntaxChecker.isValidXMLID(obj.metaId):
                raise ValueError("invalid XML metaid")
            row["meta_id"] = obj.metaId
        if obj.sboTerm is not None:
            term = _sbo_term(obj.sboTerm)
            if (
                not isinstance(term, str)
                or not term.startswith("SBO:")
                or not term[4:].isdecimal()
            ):
                raise ValueError("nonstandard SBO term")
            row["sbo_term"] = int(term[4:])
        write_metadata(obj, row, document.sbml_version)
        return row

    def _ref(part: SpeciesReference, *, modifier: bool = False) -> dict[str, Any]:
        row = _named(part)
        row["species"] = part.species
        if not modifier:
            row.update(stoichiometry=part.stoichiometry, constant=part.constant)
        return row

    m = document.model
    if type(m) is not f.Model or document.sbml_level != 3:
        raise ValueError("requires a Level 3 Core model")
    if hints is not None and m.algebraic_rules:
        # The full factory resolves the symbols targeted by algebraic rules.
        raise ValueError("model-scoped algebraic authoring hints")
    m._check_fields()
    version = document.sbml_version
    data = _named(m)
    data.update(
        version=version,
        level3_formulas=True,
        document_notes=document.notes,
        conversion_factor=m.conversionFactor,
    )
    if m.model_units:
        for key in ("time", "extent", "substance", "volume", "length", "area"):
            data[f"{key}_units"] = _unit(getattr(m.model_units, key))

    units = []
    for u in m.units:
        if u.units is None and isinstance(u.definition, int):
            continue
        if u.units is None and isinstance(u.definition, str):
            units.append(dict(**_named(u), expression=u.definition))
            continue
        factors = u.units if u.units is not None else u._units_from_definition()
        units.append(dict(**_named(u), factors=[vars(factor) for factor in factors]))
    data["units"] = units

    params: dict[str, bool] = {}
    parameters = []
    for p in m.parameters:
        if type(p) is not f.Parameter or isinstance(p.value, str):
            raise ValueError("custom parameter or implicit assignment")
        params[p.sid] = p.constant
        parameters.append(
            dict(
                **_named(p),
                value=_number(p.value),
                units=_unit(p.unit),
                constant=p.constant,
            )
        )
    data["parameters"] = parameters

    compartments = []
    for c in m.compartments:
        if type(c) is not f.Compartment or isinstance(c.value, str):
            raise ValueError("custom compartment or implicit assignment")
        compartments.append(
            dict(
                **_named(c),
                size=_number(c.value),
                units=_unit(c.unit),
                spatial_dimensions=c.spatialDimensions,
                constant=c.constant,
            )
        )
    data["compartments"] = compartments
    species = []
    for s in m.species:
        if type(s) is not f.Species:
            raise ValueError("custom species")
        species.append(
            dict(
                **_named(s),
                compartment=s.compartment,
                initial_amount=_number(s.initialAmount),
                initial_concentration=_number(s.initialConcentration),
                substance_units=_unit(s.substanceUnits)
                if s.substanceUnits is not None
                else data.get("substance_units"),
                has_only_substance_units=s.hasOnlySubstanceUnits,
                boundary_condition=s.boundaryCondition,
                constant=s.constant,
                conversion_factor=s.conversionFactor,
            )
        )
    data["species"] = species

    symbols = set(params)
    symbols.update(c.sid for c in m.compartments if c.sid)
    symbols.update(s.sid for s in m.species if s.sid)
    for r in m.reactions:
        for part in (*r.equation.reactants, *r.equation.products):
            if part.sid:
                symbols.add(part.sid)

    def math(value: str | float | None) -> str:
        if value is None:
            raise ValueError("unset math")
        if not isinstance(value, _ParsedFormula):
            return str(value)
        # Parsed expressions retain their original MathML tree.
        if value._xml is not None:
            return value._xml
        ns = libsbml.SBMLNamespaces(3, version)
        node = value._ast
        return (
            libsbml.writeMathMLWithNamespaceToString(node, ns)
            .partition("?>")[2]
            .strip()
        )

    def optional_math(value: str | float | None) -> str | None:
        return None if value is None else math(value)

    data["functions"] = [
        dict(**_named(fn), math=optional_math(fn.formula)) for fn in m.functions
    ]
    assignments = []
    assigned = set()
    for a in m.assignments:
        if a.symbol not in symbols or a.symbol in assigned:
            raise ValueError("implicit target or duplicate assignment")
        assigned.add(a.symbol)
        assignments.append(
            {**_named(a), "symbol": a.symbol, "math": optional_math(a.value)}
        )
    data["assignments"] = assignments
    rules = []
    ruled = set()
    for rule in (*m.rules, *m.rate_rules):
        target = rule.variable
        if target not in symbols or params.get(target) or target in ruled:
            raise ValueError("implicit target, constant parameter or duplicate rule")
        ruled.add(target)
        rules.append(
            {
                **_named(rule),
                "kind": "rate" if isinstance(rule, f.RateRule) else "assignment",
                "variable": target,
                "math": optional_math(rule.value),
            }
        )
    rules.extend(
        {
            **_named(algebraic),
            "kind": "algebraic",
            "math": optional_math(algebraic.value),
        }
        for algebraic in m.algebraic_rules
    )
    data["rules"] = rules

    reactions = []
    for r in m.reactions:
        if type(r) is not f.Reaction or r.pars or r.rules:
            raise ValueError("non-core reaction or nested definitions")
        eq = r.equation
        row = dict(
            **_named(r),
            compartment=r.compartment,
            reversible=eq.reversible if r.reversible is None else r.reversible,
            reactants=[_ref(part) for part in eq.reactants],
            products=[_ref(part) for part in eq.products],
            modifiers=[_ref(part, modifier=True) for part in eq.modifiers],
        )
        if r.fast:
            row["fast"] = True
        law = r.formula
        if law is not None:
            if metadata := _named(law):
                row["kinetic_law_metadata"] = metadata
            if law.math is None:
                row["empty_kinetic_law"] = True
            else:
                row["math"] = math(law.math)
            row["local_parameters"] = [
                dict(
                    **_named(local), units=_unit(local.unit), value=_number(local.value)
                )
                for local in law.local_parameters
            ]
        reactions.append(row)
    data["reactions"] = reactions
    events = []
    for e in m.events:
        empty: list[str] = []
        row = dict(**_named(e), use_values_from_trigger_time=e.useValuesFromTriggerTime)
        if e.trigger is not None:
            row.update(
                persistent=e.trigger.persistent, initial_value=e.trigger.initialValue
            )
        for key, part_math in (
            ("trigger", e.trigger),
            ("delay", e.delay),
            ("priority", e.priority),
        ):
            if part_math is not None:
                if metadata := _named(part_math):
                    row[f"{key}_metadata"] = metadata
                if part_math.math is None:
                    empty.append(key)
                else:
                    row[key] = math(part_math.math)
        if empty:
            row["empty_math"] = empty
        row["assignments"] = [
            {
                **_named(action),
                "variable": action.variable,
                "math": optional_math(action.value),
            }
            for action in e.assignments
        ]
        events.append(row)
    data["events"] = events
    constraints = []
    for constraint in m.constraints:
        if constraint.message is not None:
            raise ValueError("XHTML constraint message")
        constraints.append(
            {**_named(constraint), "math": optional_math(constraint.math)}
        )
    data["constraints"] = constraints

    def model_writer(child: f.Model) -> dict[str, Any]:
        return _encode(
            f.Document(model=child, sbml_level=3, sbml_version=version), hints=hints
        )

    packages.encode(m, data, named=_named, math=math, model_writer=model_writer)
    if document.metaId or document.sboTerm or document._annotation_extra:
        root = data.setdefault("document", {})
        if document.metaId:
            root["meta_id"] = document.metaId
        if document.sboTerm:
            term = _sbo_term(document.sboTerm)
            if not isinstance(term, str) or not term.startswith("SBO:"):
                raise ValueError("unsupported document SBO term")
            root["sbo_term"] = int(term[4:])
        if document._annotation_extra:
            ext = root.setdefault("extensions", {})
            ext["annotation"] = document._annotation_extra
            if notes := data.pop("document_notes", None):
                ext["notes"] = f"<notes>{notes}</notes>"
    return data


def _report_hints(model: f.Model, elements: list[f.Sbase]) -> None:
    """Report only after a successful build, so fallback never doubles a hint."""
    for element in elements:
        element._report_missing_fields()
    if model.model_units:
        for key in ("time", "extent", "substance", "length", "area", "volume"):
            if getattr(model.model_units, key) is None:
                f.ModelUnits._report_missing_unit(key)
    changed = {rule.variable for rule in (*model.rules, *model.rate_rules)}
    changed.update(
        action.variable for event in model.events for action in event.assignments
    )
    changed.update(packages.changed_ids(model))
    for kind, objects in (
        ("Parameter", model.parameters),
        ("Compartment", model.compartments),
    ):
        unused = [
            obj.sid for obj in objects if not obj.constant and obj.sid not in changed
        ]
        _report_never_changed(model.sid, kind, unused)


def try_xml(
    session: Session,
    document: f.Document,
    *,
    external: list[ExternalAnnotation] | None = None,
) -> str | None:
    """Encode the same native snapshot for file and string output."""
    hints: list[f.Sbase] | None = (
        [] if not document.model.parsed and f.Sbase._authoring_hints.get() else None
    )
    try:
        data = _encode(document, hints=hints)
        if external is not None:
            apply_external(data, external)
        xml = session.core.build(data)
    except (TypeError, ValueError) as error:
        session.fallbacks.append(f"write: {error}")
        return None
    if hints is not None:
        _report_hints(document.model, hints)
    return xml


def try_write(
    session: Session,
    document: f.Document,
    path: Path,
    *,
    before_write: Callable[[], None] | None = None,
    external: list[ExternalAnnotation] | None = None,
) -> bool:
    """Finish translation before touching the destination, or defer to libSBML."""
    xml = try_xml(session, document, external=external)
    if xml is None:
        return False
    if before_write is not None:
        before_write()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        files.write_text(path, xml)
    except OSError as err:
        raise OSError(f"SBML could not be written to '{path}': {err}") from err
    session.writes += 1
    return True
