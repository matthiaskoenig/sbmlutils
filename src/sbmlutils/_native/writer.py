"""Translate factory definitions into the typed Level 3 Core writer contract."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from copy import copy
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sbmlutils import factory as f
from sbmlutils._libsbml import available as has_libsbml
from sbmlutils._libsbml import libsbml
from sbmlutils._native import Session, packages
from sbmlutils._native.metadata import apply_external, write_metadata
from sbmlutils.factory._core import _XML_ID, _ParsedFormula, _sbo_term
from sbmlutils.factory.model import _collect_element_packages, _report_never_changed
from sbmlutils.io import files
from sbmlutils.metadata.annotator import ExternalAnnotation
from sbmlutils.reaction_equation import SpeciesReference
from sbmlutils.utils import (
    allocate_metaid,
    document_content,
    metaid_scope,
    register_metaid,
)
from sbmlutils.validation import allow_implicit_parameter

if TYPE_CHECKING:
    from sbmlutils.native import RustDocument

_unit = f.UnitDefinition.get_uid_for_unit


def _number(value: float | str | None) -> float | str | None:
    """Represent IEEE special values explicitly at the JSON boundary."""
    if isinstance(value, str):
        raise ValueError("symbolic numeric attribute")
    if value is None or isfinite(value):
        return value
    return packages.nonfinite(value)


def _expand_reactions(model: f.Model) -> f.Model:
    """Expose reaction-scoped factory definitions as document-wide symbols."""
    if not any(r.pars or r.rules for r in model.reactions):
        return model
    expanded = copy(model)
    expanded.parameters = [*model.parameters]
    expanded.rules = [*model.rules]
    expanded.rate_rules = [*model.rate_rules]
    expanded.algebraic_rules = [*model.algebraic_rules]
    for reaction in model.reactions:
        expanded.add(*reaction.pars, *reaction.rules)
    return expanded


type _Row = dict[str, Any]
type _Records = Iterator[tuple[str, _Row]]


class _NeedsRows(Exception):
    """Package owners and diagnostics need the materialized definition."""


def _encode(
    document: f.Document,
    *,
    hints: list[f.Sbase] | None,
    document_packages: set[f.Package] | None = None,
) -> _Row:
    """Collect records for package editing, external annotation or older providers.

    Args:
        document: the document, or the document a model definition is
            encoded as
        hints: the elements whose authoring hints are reported after a
            successful build, `None` to collect none
        document_packages: for a model definition the packages of the
            document it is written in, which that document has read off its
            one walk; `None` for the document itself
    """
    records = _records(
        document, hints=hints, stream=False, document_packages=document_packages
    )
    _, data = next(records)
    for key in (
        "units",
        "parameters",
        "compartments",
        "species",
        "functions",
        "assignments",
        "rules",
        "reactions",
        "events",
        "constraints",
    ):
        data[key] = []
    for key, row in records:
        data[key].append(row)
    return data


def _records(
    document: f.Document,
    *,
    hints: list[f.Sbase] | None,
    stream: bool,
    document_packages: set[f.Package] | None = None,
) -> _Records:
    """Yield the header and each finished element in order of construction."""
    ports: dict[int, f.Port] = {}
    derived: set[int] = set()

    def _named(obj: Any, *, core_value: bool = False) -> dict[str, Any]:
        """Decline any metadata that the portable writer cannot carry yet."""
        fields = vars(obj)
        if port := getattr(obj, "port", None):
            if stream:
                raise _NeedsRows
            # Mirror `Sbase.create_port`: the shorthand derives a port, and a
            # `Port` object which names no target is made to name its element.
            if obj._port_loss(True, 3, version):
                raise ValueError("unsupported port")
            reference = obj._port_reference_for(3, version)
            target = obj._port_target(reference)
            if port is True:
                sid = obj._port_id(reference)
                port = f.Port(
                    sid,
                    name=f"Port of {obj.sid or target}",
                    metaId=allocate_metaid(sid),
                )
                setattr(port, reference, target)
                derived.add(id(port))
            elif id(port) in ports:
                raise ValueError("port shared by two elements")
            elif obj._port_references_self():
                setattr(port, reference, target)
            ports[id(port)] = port
            required.add(f.Package.COMP_V1)
        if isinstance(obj, f.Sbase):
            if hints is not None:
                hints.append(obj)
            # Exact Core parameter and compartment types can only use packages
            # through SBase extensions. Other owners may carry package fields.
            if not required and (
                not core_value
                or obj.replacedBy
                or fields.get("uncertainties")
                or fields.get("keyValuePairs")
            ):
                _collect_element_packages(required, obj, True, 3, version)
            if stream and required:
                raise _NeedsRows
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
            if not _XML_ID.fullmatch(obj.metaId):
                raise ValueError("invalid XML metaid")
            row["meta_id"] = obj.metaId
            # the metaid of a derived port is allocated, hence registered
            if id(obj) not in derived:
                register_metaid(obj.metaId)
        if obj.sboTerm is not None:
            term = _sbo_term(obj.sboTerm)
            if (
                not isinstance(term, str)
                or not term.startswith("SBO:")
                or not term[4:].isdecimal()
            ):
                raise ValueError("nonstandard SBO term")
            row["sbo_term"] = int(term[4:])
        # Models still check history dates even without any creators.
        has_metadata = (
            fields.get("annotations")
            or fields.get("keyValuePairs")
            or obj._annotation_extra
        )
        # Resource normalization can report losses. Never repeat it if a
        # later owner requires package processing.
        if stream and has_metadata:
            raise _NeedsRows
        if has_metadata or isinstance(obj, f.Model):
            write_metadata(obj, row, version)
        if owned := getattr(obj, "_list_metadata", None):
            lists = {k: _named(v) for k, v in owned.items() if ":" not in k}
            if lists:
                row.setdefault("extensions", {})["lists"] = lists
        return row

    def _ref(part: SpeciesReference, *, modifier: bool = False) -> dict[str, Any]:
        row = _named(part)
        row["species"] = part.species
        if not modifier:
            row["stoichiometry"] = part.stoichiometry
            row["constant"] = part.constant
        return row

    m = document.model
    if type(m) is not f.Model or document.sbml_level != 3:
        raise ValueError("requires a Level 3 Core model")
    m._check_fields()
    m = _expand_reactions(m)
    version = document.sbml_version
    # Core owners already pass through _named. Only walk the whole graph
    # when there is package content, which can itself own more extensions.
    required = m._model_packages()
    required.update(m.packages)
    if stream and (required or m.layouts):
        raise _NeedsRows
    data = _named(m)
    data["version"] = version
    data["level3_formulas"] = True
    if document.notes is not None:
        data["document_notes"] = document.notes
    if m.conversionFactor is not None:
        data["conversion_factor"] = m.conversionFactor
    if m.model_units:
        for key in ("time", "extent", "substance", "volume", "length", "area"):
            if (unit := _unit(getattr(m.model_units, key))) is not None:
                data[f"{key}_units"] = unit

    if document.metaId or document.sboTerm or document._annotation_extra:
        root = data.setdefault("document", {})
        if document.metaId:
            register_metaid(document.metaId)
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

    yield "model", data

    for u in m.units:
        if u.units is None and isinstance(u.definition, int):
            continue
        if u.units is None and isinstance(u.definition, str):
            row = _named(u)
            row["expression"] = u.definition
            yield "units", row
            continue
        factors = u.units if u.units is not None else u._units_from_definition()
        encoded = []
        for factor in factors:
            row = vars(factor).copy()
            metadata = row.pop("metadata")
            if metadata is not None:
                if (
                    vars(metadata).get("uncertainties")
                    or metadata.replacedBy
                    or (version == 1 and (metadata.sid or metadata.name))
                ):
                    raise ValueError("unit factor extensions require libSBML")
                row["metadata"] = _named(metadata)
            encoded.append(row)
        row = _named(u)
        row["factors"] = encoded
        yield "units", row

    # Index known targets only when needed. Initial assignments can name
    # constant parameters, but rules on them require the reference writer.
    check_targets = bool(m.assignments or m.rules or m.rate_rules)
    target_is_constant_parameter: dict[str, bool] = {}
    for p in m.parameters:
        if type(p) is not f.Parameter or isinstance(p.value, str):
            raise ValueError("custom parameter or implicit assignment")
        if check_targets:
            target_is_constant_parameter[p.sid] = p.constant
        row = _named(p, core_value=True)
        if p.value is not None:
            row["value"] = _number(p.value)
        if p.unit is not None:
            row["units"] = _unit(p.unit)
        if p.constant is not True:
            row["constant"] = p.constant
        yield "parameters", row

    for c in m.compartments:
        if type(c) is not f.Compartment or isinstance(c.value, str):
            raise ValueError("custom compartment or implicit assignment")
        if check_targets and c.sid:
            target_is_constant_parameter.setdefault(c.sid, False)
        row = _named(c, core_value=True)
        if c.value is not None:
            row["size"] = _number(c.value)
        if c.unit is not None:
            row["units"] = _unit(c.unit)
        if c.spatialDimensions is not None:
            row["spatial_dimensions"] = c.spatialDimensions
        if c.constant is not True:
            row["constant"] = c.constant
        yield "compartments", row
    for s in m.species:
        if type(s) is not f.Species:
            raise ValueError("custom species")
        if check_targets and s.sid:
            target_is_constant_parameter.setdefault(s.sid, False)
        row = _named(s)
        row["compartment"] = s.compartment
        if s.initialAmount is not None:
            row["initial_amount"] = _number(s.initialAmount)
        if s.initialConcentration is not None:
            row["initial_concentration"] = _number(s.initialConcentration)
        substance = (
            _unit(s.substanceUnits)
            if s.substanceUnits is not None
            else data.get("substance_units")
        )
        if substance is not None:
            row["substance_units"] = substance
        if s.hasOnlySubstanceUnits is not False:
            row["has_only_substance_units"] = s.hasOnlySubstanceUnits
        if s.boundaryCondition is not False:
            row["boundary_condition"] = s.boundaryCondition
        if s.constant is not False:
            row["constant"] = s.constant
        if s.conversionFactor is not None:
            row["conversion_factor"] = s.conversionFactor
        yield "species", row

    if check_targets:
        for r in m.reactions:
            for part in (*r.equation.reactants, *r.equation.products):
                if part.sid:
                    target_is_constant_parameter.setdefault(part.sid, False)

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

    def _math_row(obj: f.Sbase, value: str | float | None) -> dict[str, Any]:
        row = _named(obj)
        if value is not None:
            row["math"] = math(value)
        return row

    for fn in m.functions:
        yield "functions", _math_row(fn, fn.formula)
    implicit: list[dict[str, Any]] = []

    def declare(
        target: str, element: f.InitialAssignment | f.AssignmentRule | f.RateRule
    ) -> None:
        if target in target_is_constant_parameter:
            return
        if stream:
            raise _NeedsRows
        if not allow_implicit_parameter(target, type(element).__name__):
            raise ValueError("implicit parameter in strict construction")
        constant = isinstance(element, f.InitialAssignment)
        parameter = f.Parameter(
            target, None, element.unit, name=element.name, constant=constant
        )
        fields = _named(parameter)
        if parameter.unit is not None:
            fields["units"] = _unit(parameter.unit)
        fields["constant"] = constant
        implicit.append(fields)
        target_is_constant_parameter[target] = constant

    assigned = set()
    for a in m.assignments:
        declare(a.symbol, a)
        if a.symbol in assigned:
            raise ValueError("duplicate assignment")
        assigned.add(a.symbol)
        row = _math_row(a, a.value)
        row["symbol"] = a.symbol
        yield "assignments", row
    ruled = set()
    for rule in (*m.rules, *m.rate_rules):
        target = rule.variable
        declare(target, rule)
        if target_is_constant_parameter.get(target, True) or target in ruled:
            raise ValueError("implicit target, constant parameter or duplicate rule")
        ruled.add(target)
        row = _math_row(rule, rule.value)
        row["kind"] = "rate" if isinstance(rule, f.RateRule) else "assignment"
        row["variable"] = target
        yield "rules", row
    for algebraic in m.algebraic_rules:
        row = _math_row(algebraic, algebraic.value)
        row["kind"] = "algebraic"
        yield "rules", row

    for r in m.reactions:
        if type(r) is not f.Reaction:
            raise ValueError("non-core reaction")
        eq = r.equation
        row = _named(r)
        if r.compartment is not None:
            row["compartment"] = r.compartment
        row["reversible"] = eq.reversible if r.reversible is None else r.reversible
        row["reactants"] = [_ref(part) for part in eq.reactants]
        row["products"] = [_ref(part) for part in eq.products]
        row["modifiers"] = [_ref(part, modifier=True) for part in eq.modifiers]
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
            local_parameters = []
            for local in law.local_parameters:
                fields = _named(local)
                if local.unit is not None:
                    fields["units"] = _unit(local.unit)
                if local.value is not None:
                    fields["value"] = _number(local.value)
                local_parameters.append(fields)
            row["local_parameters"] = local_parameters
        yield "reactions", row
    for e in m.events:
        empty: list[str] = []
        row = _named(e)
        row["use_values_from_trigger_time"] = e.useValuesFromTriggerTime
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
        actions = []
        for action in e.assignments:
            fields = _math_row(action, action.value)
            fields["variable"] = action.variable
            actions.append(fields)
        row["assignments"] = actions
        yield "events", row
    for constraint in m.constraints:
        if constraint.message is not None:
            raise ValueError("XHTML constraint message")
        yield "constraints", _math_row(constraint, constraint.math)

    def model_writer(child: f.Model, content: set[f.Package]) -> dict[str, Any]:
        return _encode(
            f.Document(model=child, sbml_level=3, sbml_version=version),
            hints=hints,
            document_packages=content,
        )

    if required or m.layouts:
        if ports:
            m = copy(m)
            m.ports = [*m.ports, *ports.values()]
        if document_packages is None:
            document_packages = document_content(document).packages
        packages.encode(
            m,
            data,
            content=document_packages,
            named=_named,
            math=math,
            model_writer=model_writer,
        )
    # Implicit targets have no corresponding owner in the model's package lists.
    for row in implicit:
        yield "parameters", row


def _report_hints(model: f.Model, elements: list[f.Sbase]) -> None:
    """Report only after a successful build, so fallback never doubles a hint."""
    for element in elements:
        element._report_missing_fields()
    for child in model.model_definitions:
        _report_hints(child, [])
    if model.model_units:
        for key in ("time", "extent", "substance", "length", "area", "volume"):
            if getattr(model.model_units, key) is None:
                f.ModelUnits._report_missing_unit(key)
    changed = {rule.variable for rule in (*model.rules, *model.rate_rules)}
    changed.update(
        action.variable for event in model.events for action in event.assignments
    )
    changed.update(packages.changed_ids(model))
    if model.algebraic_rules:
        # A symbol may be determined implicitly by the algebraic system.
        return
    for kind, objects in (
        ("Parameter", model.parameters),
        ("Compartment", model.compartments),
    ):
        unused = [
            obj.sid
            for obj in objects
            if not obj.constant and not obj.port and obj.sid not in changed
        ]
        _report_never_changed(model.sid, kind, unused)


def try_xml(
    session: Session,
    document: f.Document,
    *,
    external: list[ExternalAnnotation] | None = None,
) -> str | None:
    """Encode the same native snapshot for file and string output."""
    xml, _ = _build(session, document, external, prepare=False)
    return xml


def _build(
    session: Session,
    document: f.Document,
    external: list[ExternalAnnotation] | None,
    *,
    prepare: bool,
) -> tuple[str | None, RustDocument | None]:
    hints: list[f.Sbase] | None = (
        [] if not document.model.parsed and f.Sbase._authoring_hints.get() else None
    )

    def build(stream: bool) -> tuple[str, RustDocument | None]:
        with metaid_scope(document):
            definition: _Row | _Records
            if stream:
                definition = _records(document, hints=hints, stream=True)
            else:
                definition = _encode(document, hints=hints)
                if external is not None:
                    apply_external(definition, external)
            if prepare and hasattr(session.core, "Document"):
                snapshot = session.core.Document.from_model(definition)
                return snapshot.xml, snapshot
            return session.core.build(definition), None

    stream = external is None and getattr(session.core, "FACTORY_TRANSFER", False)
    try:
        try:
            xml, prepared = build(stream)
        except (_NeedsRows, OverflowError):
            if not stream:
                raise
            # Late package fields and exact size checks require all rows.
            # Discard partial hints and start with a fresh metaid scope.
            if hints is not None:
                hints.clear()
            xml, prepared = build(False)
    except (TypeError, ValueError) as error:
        session.fallback(f"write: {error}")
        if not has_libsbml():
            raise ValueError(
                f"Rust could not write this definition: {error}. "
                "Check the definition or install 'sbmlutils[libsbml]' for the reference writer."
            ) from error
        return None, None
    if hints is not None:
        _report_hints(document.model, hints)
    return xml, prepared


def try_write(
    session: Session,
    document: f.Document,
    path: Path,
    *,
    prepare: bool,
    before_write: Callable[[], None] | None = None,
    external: list[ExternalAnnotation] | None = None,
) -> tuple[bool, RustDocument | None]:
    """Finish translation before touching the destination, or defer to libSBML."""
    xml, prepared = _build(session, document, external, prepare=prepare)
    if xml is None:
        return False, None
    if before_write is not None:
        before_write()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        files.write_text(path, xml)
    except OSError as err:
        raise OSError(f"SBML could not be written to '{path}': {err}") from err
    session.writes += 1
    return True, prepared
