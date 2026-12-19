"""Translate factory definitions into the typed Level 3 Core writer contract."""

from pathlib import Path
from typing import Any

import libsbml

from sbmlutils import factory as f
from sbmlutils._native import Session
from sbmlutils.factory._core import _ParsedFormula, _sbo_term
from sbmlutils.factory.model import _report_never_changed
from sbmlutils.io import files
from sbmlutils.reaction_equation import EquationPart

_unit = f.UnitDefinition.get_uid_for_unit


def _encode(
    document: f.Document, *, expressions: bool, hints: list[f.Sbase] | None
) -> dict[str, Any]:
    def _named(obj: Any) -> dict[str, Any]:
        """Decline any metadata that the portable writer cannot carry yet."""
        if (
            obj.annotations
            or obj.keyValuePairs
            or getattr(obj, "port", None)
            or getattr(obj, "uncertainties", None)
            or getattr(obj, "replacedBy", None)
        ):
            raise ValueError("metadata or package content")
        if hints is not None and isinstance(obj, f.Sbase):
            hints.append(obj)
        row: dict[str, Any] = {}
        if obj.notes is not None:
            if not expressions or not obj.notes.startswith(("<body", "<html")):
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
        return row

    def _ref(part: EquationPart, *, modifier: bool = False) -> dict[str, Any]:
        row = _named(part)
        row["species"] = part.species
        if not modifier:
            row.update(stoichiometry=part.stoichiometry, constant=part.constant)
        return row

    m = document.model
    if type(m) is not f.Model or document.sbml_level != 3:
        raise ValueError("requires a Level 3 Core model")
    if (
        m.packages
        or m.strict is not None
        or m.creators
        or m.external_model_definitions
        or m.model_definitions
        or m.submodels
        or m.ports
        or m.replaced_elements
        or m.deletions
        or m.user_defined_constraints
        or m.objectives
        or m.gene_products
        or m.layouts
    ):
        raise ValueError("package content or history")
    if hints is not None and m.algebraic_rules:
        # The full factory resolves the symbols targeted by algebraic rules.
        raise ValueError("model-scoped algebraic authoring hints")
    m._check_fields()
    version = document.sbml_version
    ns = libsbml.SBMLNamespaces(3, version)
    data = _named(m)
    data.update(
        version=version,
        document_notes=document.notes,
        conversion_factor=m.conversionFactor,
    )
    if expressions:
        data["level3_formulas"] = True
    if m.model_units:
        for key in ("time", "extent", "substance", "volume", "length", "area"):
            data[f"{key}_units"] = _unit(getattr(m.model_units, key))

    units = []
    for u in m.units:
        if u.units is None and isinstance(u.definition, int):
            continue
        if expressions and u.units is None and isinstance(u.definition, str):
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
            dict(**_named(p), value=p.value, units=_unit(p.unit), constant=p.constant)
        )
    data["parameters"] = parameters

    compartments = []
    for c in m.compartments:
        if type(c) is not f.Compartment or isinstance(c.value, str):
            raise ValueError("custom compartment or implicit assignment")
        compartments.append(
            dict(
                **_named(c),
                size=c.value,
                units=_unit(c.unit),
                spatial_dimensions=c.spatialDimensions,
                constant=c.constant,
            )
        )
    data["compartments"] = compartments
    species = []
    for s in m.species:
        if (
            type(s) is not f.Species
            or s.charge is not None
            or s.chemicalFormula is not None
        ):
            raise ValueError("custom species or FBC attributes")
        species.append(
            dict(
                **_named(s),
                compartment=s.compartment,
                initial_amount=s.initialAmount,
                initial_concentration=s.initialConcentration,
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
    # The libSBML model-aware parser can resolve builtin names as user-defined
    # symbols. Only use the context-free parser if the two interpretations agree.
    shadowed = bool(m.functions) or any(
        name
        and name.lower()
        in {
            "pi",
            "true",
            "false",
            "inf",
            "infinity",
            "nan",
            "time",
            "avogadro",
            "exponentiale",
        }
        for name in symbols
    )

    def math(value: str | float | None) -> str:
        if value is None:
            raise ValueError("unset math")
        if isinstance(value, _ParsedFormula):
            node = value._ast
        elif expressions:
            return str(value)
        elif shadowed:
            raise ValueError("formula needs model-scoped resolution")
        else:
            node = libsbml.parseL3Formula(str(value))
            if node is None:
                raise ValueError("invalid formula")
        return (
            libsbml.writeMathMLWithNamespaceToString(node, ns)
            .partition("?>")[2]
            .strip()
        )

    data["functions"] = [
        dict(**_named(fn), math=math(fn.formula)) for fn in m.functions
    ]
    assignments = []
    assigned = set()
    for a in m.assignments:
        if a.symbol not in symbols or a.symbol in assigned:
            raise ValueError("implicit target or duplicate assignment")
        assigned.add(a.symbol)
        assignments.append({**_named(a), "symbol": a.symbol, "math": math(a.value)})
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
                "math": math(rule.value),
            }
        )
    rules.extend(
        {**_named(algebraic), "kind": "algebraic", "math": math(algebraic.value)}
        for algebraic in m.algebraic_rules
    )
    data["rules"] = rules

    reactions = []
    for r in m.reactions:
        if (
            type(r) is not f.Reaction
            or r.pars
            or r.rules
            or r.fast
            or r.lowerFluxBound
            or r.upperFluxBound
            or r.geneProductAssociation
        ):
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
        law = r.formula
        if law is not None:
            if metadata := _named(law):
                row["kinetic_law_metadata"] = metadata
            row["math"] = math(law.math)
            row["local_parameters"] = [
                dict(**_named(local), units=_unit(local.unit), value=local.value)
                for local in law.local_parameters
            ]
        reactions.append(row)
    data["reactions"] = reactions
    events = []
    for e in m.events:
        trigger = e.trigger
        if trigger is None:
            raise ValueError("event without trigger")
        row = dict(
            **_named(e),
            trigger=math(trigger.math),
            persistent=trigger.persistent,
            initial_value=trigger.initialValue,
            use_values_from_trigger_time=e.useValuesFromTriggerTime,
        )
        if metadata := _named(trigger):
            row["trigger_metadata"] = metadata
        for key, part_math in (("delay", e.delay), ("priority", e.priority)):
            if part_math is not None:
                if metadata := _named(part_math):
                    row[f"{key}_metadata"] = metadata
                row[key] = math(part_math.math)
        row["assignments"] = [
            {**_named(action), "variable": action.variable, "math": math(action.value)}
            for action in e.assignments
        ]
        events.append(row)
    data["events"] = events
    constraints = []
    for constraint in m.constraints:
        if constraint.message is not None:
            raise ValueError("XHTML constraint message")
        constraints.append({**_named(constraint), "math": math(constraint.math)})
    data["constraints"] = constraints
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
    for kind, objects in (
        ("Parameter", model.parameters),
        ("Compartment", model.compartments),
    ):
        unused = [
            obj.sid for obj in objects if not obj.constant and obj.sid not in changed
        ]
        _report_never_changed(model.sid, kind, unused)


def try_write(session: Session, document: f.Document, path: Path) -> bool:
    """Finish translation before touching the destination, or defer to libSBML."""
    hints: list[f.Sbase] | None = (
        [] if not document.model.parsed and f.Sbase._authoring_hints.get() else None
    )
    try:
        xml = session.core.build(
            _encode(
                document,
                expressions=hasattr(session.core, "formula_mathml"),
                hints=hints,
            )
        )
    except (TypeError, ValueError) as error:
        session.fallbacks.append(f"write: {error}")
        return False
    if hints is not None:
        _report_hints(document.model, hints)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        files.write_text(path, xml)
    except OSError as err:
        raise OSError(f"SBML could not be written to '{path}': {err}") from err
    session.writes += 1
    return True
