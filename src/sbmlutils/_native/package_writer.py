"""Write native package nodes without allocating a second libSBML model."""

from __future__ import annotations

import math as numbers
import re
from collections.abc import Callable
from typing import Any

from sbmlutils import factory as f
from sbmlutils.factory import _constants as codes
from sbmlutils.factory._core import _SID, _XML_ID, _sbo_term

from .packages import Convert, Row, nonfinite


def _node(tag: str, children: list[Row] | None = None, **attrs: Any) -> Row:
    for key, value in attrs.items():
        if (
            value is not None
            and key
            in {
                "id",
                "modelRef",
                "submodelRef",
                "portRef",
                "idRef",
                "unitRef",
                "conversionFactor",
                "extentConversionFactor",
                "timeConversionFactor",
                "deletion",
                "var",
                "varUpper",
                "varLower",
                "units",
                "associatedSpecies",
                "reaction",
                "activeObjective",
                "variable",
                "lowerBound",
                "upperBound",
                "geneProduct",
            }
            and not _SID.fullmatch(value)
        ):
            raise ValueError(f"invalid package identifier {key}")
    prefix = tag.split(":")[0]
    node: Row = {"tag": tag}
    if children:
        node["children"] = children
    attributes = {
        f"{prefix}:{key}": str(value)
        for key, value in attrs.items()
        if value is not None
    }
    if attributes:
        node["attributes"] = attributes
    return node


def _list(children: list[Row], tag: str, items: list[Row], **attrs: Any) -> None:
    if items:
        children.append(_node(tag, items, **attrs))


def _number(value: Any) -> str | None:
    """Spell a package double, with the special values as libSBML writes them.

    A package attribute crosses the JSON boundary as its XML text. The open
    bound of a domain such as `[0, inf)` is an ordinary SBML double, so it is
    written rather than delegated to the reference writer.
    """
    if value is None:
        return None
    return str(value) if numbers.isfinite(float(value)) else nonfinite(float(value))


def _association(text: str, genes: set[str]) -> Row:
    """Parse explicit infix associations. Delegate ambiguous expressions."""
    if re.search(r"\b(?:and|or)\(", text):
        raise ValueError("gene association requires whitespace after operator")
    tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*|[()]|\S", text)
    offset = 0

    def expression() -> Row:
        nonlocal offset
        children = []
        op = None
        while True:
            symbol = tokens[offset]
            offset += 1
            if symbol == "(":
                child = expression()
                if tokens[offset] != ")":
                    raise ValueError("unbalanced association")
                offset += 1
            elif symbol in genes:
                child = _node("fbc:geneProductRef", geneProduct=symbol)
            else:
                raise ValueError("unknown gene product")
            children.append(child)
            if offset == len(tokens) or tokens[offset] == ")":
                break
            if tokens[offset] not in ("and", "or") or (op and op != tokens[offset]):
                raise ValueError("ambiguous gene association")
            op = tokens[offset]
            offset += 1
        if op is None:
            return children[0]
        # Match the factory's libSBML infix parser. It flattens nested
        # instances of the same operator, retaining gene order.
        tag = "fbc:" + op
        operands = []
        for child in children:
            if child["tag"] == tag:
                operands.extend(child["children"])
            else:
                operands.append(child)
        return _node(tag, operands)

    tree = expression()
    if offset != len(tokens):
        raise ValueError("unbalanced association")
    return _node("fbc:geneProductAssociation", [tree])


class Writer:
    """Per-model indexes for comp replacement targets and FBC association IDs."""

    def __init__(
        self,
        model: f.Model,
        named: Convert,
        math: Callable[..., str],
        packages: dict[str, int],
        version: int,
    ) -> None:
        self.model = model
        self.named = named
        self.math = math
        self.version = version
        self.fbc = packages.get("fbc", 0)
        self.genes = {g.sid for g in model.gene_products if g.sid}
        self.targets: dict[str, Row] = {}
        self.unit_targets: dict[str, Row] = {}
        self.duplicates: set[str] = set()
        self.replacement_lists: dict[int, f.Sbase] = {}

    def _list_fields(self, obj: f.Sbase, children: list[Row]) -> None:
        """Reapply package list fields without replacing activeObjective or members."""
        if not obj._list_metadata:
            return
        for group in children:
            tag = group["tag"]
            if fields := obj._list_metadata.get(tag):
                meta = self._named(fields, tag, "")
                if attrs := meta.pop("attributes", None):
                    group.setdefault("attributes", {}).update(attrs)
                group.update(meta)

    def _named(
        self,
        obj: Any,
        tag: str,
        keys: str = "",
        children: list[Row] | None = None,
        **extra: Any,
    ) -> Row:
        if self.fbc != 3 and vars(obj).get("keyValuePairs"):
            raise ValueError("key-value pairs require FBC v3")
        meta = self.named(obj)
        if children:
            self._list_fields(obj, children)
        if obj.replacedBy or vars(obj).get("uncertainties"):
            raise ValueError("unsupported nested package content")
        fields = {key: getattr(obj, key) for key in keys.split()}
        node = _node(
            tag,
            children,
            id=meta.pop("id", None),
            name=meta.pop("name", None),
            **fields,
            **extra,
        )
        if self.version >= 2:
            attrs = node.get("attributes", {})
            for name in ("id", "name"):
                qualified = tag.split(":")[0] + ":" + name
                if qualified in attrs:
                    attrs[name] = attrs.pop(qualified)
        if meta_id := meta.pop("meta_id", None):
            node.setdefault("attributes", {})["metaid"] = meta_id
        sbo = meta.pop("sbo_term", None)
        if sbo is not None:
            node.setdefault("attributes", {})["sboTerm"] = f"SBO:{sbo:07d}"
        elif tag == "comp:port" and obj.portType is not None:
            node.setdefault("attributes", {})["sboTerm"] = _sbo_term(
                f.Port._SBO_FOR_PORT_TYPE[obj.portType]
            )
        ext = meta.pop("extensions", {})
        if meta or ext.keys() - {"notes", "annotation", "cv_terms"}:
            raise ValueError("unsupported package metadata")
        node.update(ext)
        return node

    def _reference(self, obj: Any, tag: str, keys: str = "") -> Row:
        children = []
        if (
            tag in {"comp:replacedBy", "comp:replacedElement", "comp:sBaseRef"}
            and self.version < 2
            and (obj.sid or obj.name)
        ):
            raise ValueError("reference metadata requires L3V2")
        if tag == "comp:port" and obj.portRef is not None:
            raise ValueError("a port cannot reference another port")
        if obj.metaIdRef is not None and not _XML_ID.fullmatch(obj.metaIdRef):
            raise ValueError("invalid comp metaIdRef")
        if (
            sum(
                v is not None
                for v in (
                    obj.portRef,
                    obj.idRef,
                    obj.unitRef,
                    obj.metaIdRef,
                    getattr(obj, "deletion", None),
                )
            )
            > 1
        ):
            raise ValueError("ambiguous comp reference")
        if obj.sBaseRef is not None:
            children.append(self._reference(obj.sBaseRef, "comp:sBaseRef"))
        return self._named(
            obj,
            tag,
            keys + " portRef idRef metaIdRef",
            children,
            unitRef=f.UnitDefinition.get_uid_for_unit(obj.unitRef),
        )

    def _uncertainty(self, obj: Any) -> Row:
        children = [self._uncertainty(child) for child in obj.uncertParameters]
        if isinstance(obj, f.Uncertainty):
            return self._named(obj, "distrib:uncertainty", children=children)
        if isinstance(obj, f.UncertParameter):
            tag = "distrib:uncertParameter"
            values = {"value": _number(obj.value), "var": obj.var}
        elif isinstance(obj, f.UncertSpan):
            tag = "distrib:uncertSpan"
            values = {
                "valueLower": _number(obj.valueLower),
                "valueUpper": _number(obj.valueUpper),
                "varUpper": obj.varUpper,
                "varLower": obj.varLower,
            }
        else:
            raise ValueError("unknown uncertainty child")
        if obj.type not in obj._types:
            raise ValueError("unset uncertainty type")
        if children:
            children = [_node("distrib:listOfUncertParameters", children)]
        node = self._named(
            obj,
            tag,
            "definitionURL",
            children,
            type=codes.UNCERTAINTY_NAMES[obj.type],
            units=f.UnitDefinition.get_uid_for_unit(obj.unit),
            **values,
        )
        if obj.math is not None:
            xml = self.math(obj.math)
            if not xml.startswith("<math"):
                raise ValueError("uncertainty requires parsed MathML")
            node["math"] = xml
        return node

    def _component(self, obj: Any) -> Row:
        variable = None
        if obj.variableType is not None:
            if self.fbc != 3:
                raise ValueError("variableType requires FBC v3")
            if obj.variableType not in (
                codes.FBC_VARIABLE_TYPE_LINEAR,
                codes.FBC_VARIABLE_TYPE_QUADRATIC,
            ):
                raise ValueError("invalid FBC variable type")
            variable = ("linear", "quadratic")[obj.variableType]
        if isinstance(obj, f.FluxObjective):
            return self._named(
                obj,
                "fbc:fluxObjective",
                "reaction",
                variableType=variable,
                coefficient=_number(obj.coefficient),
            )
        return self._named(
            obj,
            "fbc:userDefinedConstraintComponent",
            "coefficient variable",
            variableType=variable,
        )

    def _model_lists(self, children: list[Row]) -> None:
        model = self.model
        if model.layouts:
            from .layout import write_layout

            _list(
                children,
                "layout:listOfLayouts",
                [
                    write_layout(layout, self.version, self._named)
                    for layout in model.layouts
                ],
            )
        _list(
            children,
            "comp:listOfPorts",
            [self._reference(p, "comp:port") for p in model.ports],
        )
        subs = []
        deletions: dict[str, list[Row]] = {}
        for deletion in model.deletions:
            deletions.setdefault(deletion.submodelRef, []).append(
                self._reference(deletion, "comp:deletion")
            )
        for sub in model.submodels:
            if not sub.modelRef:
                raise ValueError("missing comp submodel modelRef")
            nested: list[Row] = []
            _list(nested, "comp:listOfDeletions", deletions.pop(sub.sid, []))
            subs.append(
                self._named(
                    sub,
                    "comp:submodel",
                    "modelRef extentConversionFactor timeConversionFactor",
                    nested,
                )
            )
        if deletions:
            raise ValueError("unresolved deletion target")
        _list(children, "comp:listOfSubmodels", subs)
        _list(
            children,
            "fbc:listOfGeneProducts",
            [
                self._named(g, "fbc:geneProduct", "label associatedSpecies")
                for g in model.gene_products
            ],
        )
        active = None
        objectives = []
        for objective in model.objectives:
            if objective.active:
                active = objective.sid
            direction = {
                codes.OBJECTIVE_TYPE_MINIMIZE: "minimize",
                codes.OBJECTIVE_TYPE_MAXIMIZE: "maximize",
            }[objective.objectiveType]
            fluxes: list[Row] = []
            _list(
                fluxes,
                "fbc:listOfFluxObjectives",
                [self._component(x) for x in objective.fluxObjectives],
            )
            objectives.append(
                self._named(objective, "fbc:objective", children=fluxes, type=direction)
            )
        _list(children, "fbc:listOfObjectives", objectives, activeObjective=active)
        constraints = []
        for constraint in model.user_defined_constraints:
            if self.fbc != 3:
                raise ValueError("user-defined constraints require FBC v3")
            components: list[Row] = []
            _list(
                components,
                "fbc:listOfUserDefinedConstraintComponents",
                [self._component(x) for x in constraint.components],
            )
            constraints.append(
                self._named(
                    constraint,
                    "fbc:userDefinedConstraint",
                    "lowerBound upperBound",
                    components,
                )
            )
        _list(children, "fbc:listOfUserDefinedConstraints", constraints)

    def owner(self, obj: Any, row: Row) -> None:
        for tag, fields in row.get("extensions", {}).get("lists", {}).items():
            self.owner(obj.list_metadata[tag], fields)
        if self.fbc != 3 and vars(obj).get("keyValuePairs"):
            raise ValueError("key-value pairs require FBC v3")
        attrs = {}
        children: list[Row] = []
        if self.model.replaced_elements and obj is not self.model:
            if (
                isinstance(obj, f.Sbase)
                and obj._list_metadata
                and "comp:listOfReplacedElements" in obj._list_metadata
            ):
                self.replacement_lists[id(row)] = obj
            if isinstance(obj, f.UnitDefinition) and obj.sid:
                self.unit_targets[obj.sid] = row
            for name in (obj.sid, obj.metaId):
                if name:
                    if name in self.targets and self.targets[name] is not row:
                        self.duplicates.add(name)
                    self.targets[name] = row
        if obj is self.model:
            self._model_lists(children)
            if self.fbc:
                attrs["fbc:strict"] = "true" if obj.strict else "false"
        elif isinstance(obj, f.Reaction):
            if obj.geneProductAssociation:
                children.append(_association(obj.geneProductAssociation, self.genes))
            for bound in ("upperFluxBound", "lowerFluxBound"):
                if value := getattr(obj, bound):
                    if not _SID.fullmatch(value):
                        raise ValueError("invalid FBC bound")
                    attrs["fbc:" + bound] = value
        elif isinstance(obj, f.Species):
            if obj.charge is not None:
                if self.fbc == 2 and not float(obj.charge).is_integer():
                    raise ValueError("fractional charge in FBC v2")
                attrs["fbc:charge"] = (
                    str(int(obj.charge)) if self.fbc == 2 else _number(obj.charge)
                )
            if obj.chemicalFormula is not None:
                if not re.fullmatch(r"(?:[A-Z][a-z]*[0-9]*)+", obj.chemicalFormula):
                    raise ValueError("invalid FBC chemical formula")
                attrs["fbc:chemicalFormula"] = obj.chemicalFormula
        if replaced_by := getattr(obj, "replacedBy", None):
            children.append(
                self._reference(replaced_by, "comp:replacedBy", "submodelRef")
            )
        if uncertainties := vars(obj).get("uncertainties"):
            _list(
                children,
                "distrib:listOfUncertainties",
                [self._uncertainty(u) for u in uncertainties],
            )
        if attrs:
            row.setdefault("extensions", {})["attributes"] = attrs
        if children:
            if isinstance(obj, f.Sbase):
                self._list_fields(obj, children)
            row.setdefault("extensions", {})["children"] = children

    def document(self, data: Row, definitions: list[Row]) -> None:
        replacements: dict[tuple[bool, str], list[Row]] = {}
        for item in self.model.replaced_elements:
            if not item.unit_owner and item.elementRef in self.duplicates:
                raise ValueError("ambiguous replacement target")
            replacements.setdefault((item.unit_owner, item.elementRef), []).append(
                self._reference(
                    item,
                    "comp:replacedElement",
                    "submodelRef conversionFactor deletion",
                )
            )
        for (unit_owner, key), items in replacements.items():
            row = (self.unit_targets if unit_owner else self.targets)[key]
            group = _node("comp:listOfReplacedElements", items)
            if owner := self.replacement_lists.pop(id(row), None):
                self._list_fields(owner, [group])
            row.setdefault("extensions", {}).setdefault("children", []).append(group)
        if self.replacement_lists:
            raise ValueError("unresolved replacement list metadata")
        children: list[Row] = []
        _list(children, "comp:listOfModelDefinitions", definitions)
        _list(
            children,
            "comp:listOfExternalModelDefinitions",
            [
                self._named(
                    obj,
                    "comp:externalModelDefinition",
                    "source md5",
                    modelRef=obj.modelRef or None,
                )
                for obj in self.model.external_model_definitions
            ],
        )
        if children:
            self._list_fields(self.model, children)
            data.setdefault("document", {}).setdefault("extensions", {})["children"] = (
                children
            )
