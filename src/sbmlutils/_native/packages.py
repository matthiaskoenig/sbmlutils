"""Checked mappings between factory packages and the native extension tree."""

from collections.abc import Callable, Iterator
from math import isnan
from typing import Any

from defusedxml import minidom

from sbmlutils import factory as f
from sbmlutils._native import current_core

type Row = dict[str, Any]
type Convert = Callable[..., Row]
_PACKAGES = {
    ("comp", 1): f.Package.COMP_V1,
    ("distrib", 1): f.Package.DISTRIB_V1,
    ("fbc", 2): f.Package.FBC_V2,
    ("fbc", 3): f.Package.FBC_V3,
}


def nonfinite(value: float) -> str:
    """Spell an IEEE special value as an SBML double, as libSBML writes it."""
    return "NaN" if isnan(value) else "INF" if value > 0 else "-INF"


def _rows(model: f.Model, data: Row) -> Iterator[tuple[Any, Row]]:
    """Pair every Core owner with its extensions, including nested math owners."""
    yield model, data
    for key in (
        "functions",
        "compartments",
        "parameters",
        "species",
        "assignments",
        "events",
        "reactions",
        "constraints",
    ):
        yield from zip(getattr(model, key), data[key], strict=True)
    units = (
        u
        for u in model.units
        if u.units is not None or not isinstance(u.definition, int)
    )
    yield from zip(units, data["units"], strict=True)
    rules = {
        "rate": iter(model.rate_rules),
        "assignment": iter(model.rules),
        "algebraic": iter(model.algebraic_rules),
    }
    for row in data["rules"]:
        yield next(rules[row["kind"]]), row
    for reaction, row in zip(model.reactions, data["reactions"], strict=True):
        for key in ("reactants", "products", "modifiers"):
            yield from zip(getattr(reaction.equation, key), row[key], strict=True)
        if law := reaction.formula:
            yield from _owner(law, row, "kinetic_law_metadata")
            yield from zip(law.local_parameters, row["local_parameters"], strict=True)
    for event, row in zip(model.events, data["events"], strict=True):
        yield from zip(event.assignments, row["assignments"], strict=True)
        for key in ("trigger", "delay", "priority"):
            if part := getattr(event, key):
                yield from _owner(part, row, key + "_metadata")


def _owner(obj: Any, row: Row, key: str) -> Iterator[tuple[Any, Row]]:
    meta = row.get(key, {})
    yield obj, meta
    if meta:
        row[key] = meta


def _definition(xml: str, *, nested: bool) -> str:
    """Move a complete model between Core and comp wrappers without rewriting MathML."""
    doc = minidom.parseString(xml)
    root = doc.documentElement
    core = root.namespaceURI
    comp = "http://www.sbml.org/sbml/level3/version1/comp/version1"
    if nested:
        old = root.getElementsByTagNameNS(core, "model")[0]
        container = doc.createElementNS(comp, "comp:listOfModelDefinitions")
        root.replaceChild(container, old)
        root.insertBefore(doc.createElementNS(core, "model"), container).setAttribute(
            "id", "main"
        )
        container.appendChild(doc.renameNode(old, comp, "comp:modelDefinition"))
    else:
        old = root.getElementsByTagNameNS(comp, "modelDefinition")[0]
        for child in list(root.childNodes):
            root.removeChild(child)
        root.appendChild(doc.renameNode(old, core, "model"))
    return doc.toxml()


def _as_model[T: f.Model](model: f.Model, cls: type[T], packages: list[f.Package]) -> T:
    """Transfer public Model fields, leaving document-only declarations on the root."""
    fields = {
        key: value
        for key, value in vars(model).items()
        if not key.startswith("_")
        and key not in {"packages", "parsed", "port", "uncertainties", "replacedBy"}
    }
    copy = cls(**fields, packages=packages)
    copy._annotation_extra = model._annotation_extra
    copy._list_metadata = model._list_metadata
    copy.parsed = model.parsed
    return copy


def decode(
    model: f.Model,
    data: Row,
    *,
    metadata: Convert,
    math: Callable[[str], str],
    model_reader: Callable[[Row], f.Model],
) -> None:
    """Populate package rows, rejecting extensions not represented by the factory."""
    from .package_reader import Reader

    packages = data.get("packages", {})
    try:
        # Layout is enabled from model.layouts, not a factory Package enum.
        model.packages = [
            _PACKAGES[item] for item in packages.items() if item != ("layout", 1)
        ]
        reader = Reader(model, metadata, math, data["version"])
        for obj, row in _rows(model, data):
            if ext := row.get("extensions"):
                reader.owner(obj, ext)
        # ReplacedElement resolves SIds before metaids. Let the reference
        # parser report the loss if a fallback name would attach elsewhere.
        if reader.meta_targets and any(
            owner.sid in reader.meta_targets
            for owner in (
                *model.ports,
                *model.submodels,
                *model.gene_products,
                *model.objectives,
                *model.user_defined_constraints,
            )
        ):
            raise ValueError("ambiguous comp replacement owner")
        if reader.meta_targets and any(
            row.get("id") in reader.meta_targets for _, row in _rows(model, data)
        ):
            raise ValueError("ambiguous comp replacement owner")
        document = data.get("document", {}).get("extensions", {})
        for definition in reader.document(document):
            core = current_core()
            if core is None:
                raise ValueError("native provider unavailable")
            wrapper = {
                "version": data["version"],
                "packages": packages,
                "id": "main",
                "document": {
                    "extensions": {
                        "children": [
                            {
                                "tag": "comp:listOfModelDefinitions",
                                "children": [definition],
                            }
                        ]
                    }
                },
            }
            decoded = core.decode_document(
                _definition(core.build(wrapper), nested=False)
            )
            child = model_reader(decoded)
            model.model_definitions.append(_as_model(child, f.ModelDefinition, []))
    except (KeyError, TypeError, IndexError, RecursionError, OverflowError) as error:
        raise ValueError(f"unsupported package content: {error}") from error


def encode(
    model: f.Model,
    data: Row,
    *,
    content: set[f.Package],
    named: Convert,
    math: Callable[..., str],
    model_writer: Callable[[f.Model, set[f.Package]], Row],
) -> None:
    """Determine document package versions and attach each extension to its owner.

    Args:
        model: the model, or a model definition as a model of its own
        data: the row of the model
        content: the packages the content of the document requires, read off
            the one walk of the document; a model definition is written with
            the packages of its document and is not walked again
        named: the translation of the fields every element has
        math: the translation of an expression
        model_writer: the translation of a model definition, which is handed
            the packages of the document
    """
    from .package_writer import Writer

    required = set(model.packages) | content
    if f.Package.FBC_V2 in model.packages:
        required.discard(f.Package.FBC_V3)
    has_layout = any(item.layouts for item in (model, *model.model_definitions))
    if not required and not has_layout:
        return
    packages = {key: v for (key, v), p in _PACKAGES.items() if p in required}
    if len(packages) != len(required):
        raise ValueError("unsupported SBML package")
    if has_layout:
        packages["layout"] = 1
    data["packages"] = packages
    try:
        writer = Writer(model, named, math, packages, data["version"])
        for obj, row in _rows(model, data):
            writer.owner(obj, row)
        definitions = []
        for definition in model.model_definitions:
            core = current_core()
            if core is None or type(definition) is not f.ModelDefinition:
                raise ValueError("unsupported model definition")
            definition._check_fields()
            child = model_writer(
                _as_model(definition, f.Model, list(required)), required
            )
            child.pop("document_notes", None)
            document = core.decode_document(_definition(core.build(child), nested=True))
            definitions.append(
                document["document"]["extensions"]["children"][0]["children"][0]
            )
        writer.document(data, definitions)
    except (KeyError, TypeError, IndexError, RecursionError, OverflowError) as error:
        raise ValueError(f"unsupported package content: {error}") from error


def changed_ids(model: f.Model) -> set[str]:
    """Apply the factory's comp and FBC exceptions to the never-changed hint."""
    changed = {
        component.variable
        for constraint in model.user_defined_constraints
        for component in constraint.components
    }
    changed.update(port.idRef for port in model.ports if port.idRef)
    targets = {element.elementRef for element in model.replaced_elements}
    for elements in (model.parameters, model.compartments):
        for obj in elements:
            if obj.sid and (
                obj.replacedBy or obj.sid in targets or obj.metaId in targets
            ):
                changed.add(obj.sid)
    return changed
