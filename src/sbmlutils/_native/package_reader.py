"""Decode package extension nodes. Decline any unconsumed content."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sbmlutils import factory as f
from sbmlutils.factory._constants import UNCERTAINTY_NAMES

from .packages import Convert, Row


def _items(node: Row, tag: str) -> list[Row]:
    children = node.get("children", [])
    if not children or any(item["tag"] != tag for item in children):
        raise ValueError(f"invalid package list for {tag}")
    return children


def _fields(node: Row, keys: str) -> Row:
    prefix = node["tag"].split(":")[0]
    attrs = dict(node.get("attributes", {}))
    result = {
        key: attrs.pop(f"{prefix}:{key}")
        for key in keys.split()
        if f"{prefix}:{key}" in attrs
    }
    if attrs or node.keys() - {"attributes", "children", "tag"}:
        raise ValueError(f"unsupported metadata on {node['tag']}")
    return result


def _leaf(node: Row) -> None:
    if node.get("children"):
        raise ValueError(f"unexpected children of {node['tag']}")


def _association(node: Row) -> str:
    if node["tag"] == "fbc:geneProductRef":
        _leaf(node)
        return _fields(node, "geneProduct")["geneProduct"]
    _fields(node, "")
    op = {"fbc:and": " and ", "fbc:or": " or "}[node["tag"]]
    if len(node["children"]) < 2:
        raise ValueError("invalid association")
    return "(" + op.join(_association(child) for child in node["children"]) + ")"


class Reader:
    """Map one document scope, resolving nested references relative to its model."""

    def __init__(
        self,
        model: f.Model,
        metadata: Convert,
        math: Callable[[str], str],
        version: int,
    ) -> None:
        self.model = model
        self.metadata = metadata
        self.math = math
        self.version = version
        self.meta_targets: set[str] = set()

    def _named(self, node: Row, keys: str) -> Row:
        item = dict(node)
        ext = {k: item.pop(k) for k in ("notes", "annotation") if k in item}
        attrs = dict(item.pop("attributes", {}))
        row: Row = {"extensions": ext, "meta_id": attrs.pop("metaid", None)}
        if sbo := attrs.pop("sboTerm", None):
            if not sbo.startswith("SBO:") or len(sbo) != 11:
                raise ValueError("invalid SBO identifier")
            row["sbo_term"] = int(sbo[4:])
        # Core L3V2 introduces id and name on every SBase. libSBML
        # serializes those without the package prefix.
        if self.version >= 2:
            for name in ("id", "name"):
                if name in attrs:
                    qualified = node["tag"].split(":")[0] + ":" + name
                    if qualified in attrs and attrs[qualified] != attrs[name]:
                        raise ValueError("ambiguous package identifier")
                    attrs[qualified] = attrs.pop(name)
        fields = _fields({**item, "attributes": attrs}, keys + " id name")
        row.update(id=fields.pop("id", None), name=fields.pop("name", None))
        return {**self.metadata(row, uncertainties=False), **fields}

    def _reference(self, node: Row, keys: str = "") -> Row:
        kw = self._named(node, keys + " portRef idRef metaIdRef unitRef")
        if node.get("children"):
            (ref,) = _items(node, "comp:sBaseRef")
            kw["sBaseRef"] = f.SbaseRef(**self._reference(ref))
        return kw

    def _uncertainty(self, node: Row) -> Any:
        if node["tag"] == "distrib:uncertainty":
            kw = self._named(node, "")
            cls = f.Uncertainty
        else:
            cls = {
                "distrib:uncertParameter": f.UncertParameter,
                "distrib:uncertSpan": f.UncertSpan,
            }[node["tag"]]
            keys = (
                "value var"
                if cls is f.UncertParameter
                else "valueLower varLower valueUpper varUpper"
            )
            raw = dict(node)
            math = raw.pop("math", None)
            kw = self._named(raw, keys + " type units definitionURL")
            if math is not None:
                kw["math"] = self.math(math)
            kw["unit"] = kw.pop("units", None)
            if kw["type"] not in UNCERTAINTY_NAMES:
                raise ValueError("unknown uncertainty type")
            kw["type"] = UNCERTAINTY_NAMES.index(kw["type"])
            for key in ("value", "valueLower", "valueUpper"):
                if key in kw:
                    kw[key] = float(kw[key])
        children = node.get("children", [])
        group = None
        if children and children[0]["tag"] == "distrib:listOfUncertParameters":
            (group,) = children
            children = group["children"]
        if any(
            c["tag"] not in ("distrib:uncertSpan", "distrib:uncertParameter")
            for c in children
        ):
            raise ValueError("unsupported uncertainty children")
        obj = cls(**kw, uncertParameters=[self._uncertainty(c) for c in children])
        if group is not None:
            if isinstance(obj, f.Uncertainty):
                raise ValueError("unexpected list wrapper on an uncertainty")
            self._list_fields(obj, group)
            _fields(group, "")
        return obj

    def _list_fields(self, owner: f.Sbase, node: Row) -> None:
        """Keep list-specific attributes on the node and move SBase fields to the owner."""
        attrs = node.get("attributes", {})
        if not (
            node.get("notes")
            or node.get("annotation")
            or any(key in attrs for key in ("metaid", "sboTerm", "id", "name"))
        ):
            return
        meta = {
            k: attrs.pop(k) for k in ("metaid", "sboTerm", "id", "name") if k in attrs
        }
        item = {"tag": node["tag"], "attributes": meta}
        for name in ("notes", "annotation"):
            if name in node:
                item[name] = node.pop(name)
        owner.list_metadata[node["tag"]] = f.Sbase(**self._named(item, ""))

    def _model_list(self, node: Row) -> None:
        model = self.model
        tag = node["tag"]
        self._list_fields(model, node)
        attrs = _fields(
            node, "activeObjective" if tag == "fbc:listOfObjectives" else ""
        )
        if tag == "layout:listOfLayouts":
            from .layout import read_layout

            model.layouts = [
                read_layout(item, self.version, self._named)
                for item in _items(node, "layout:layout")
            ]
        elif tag == "comp:listOfPorts":
            for port in _items(node, "comp:port"):
                model.ports.append(f.Port(portType=None, **self._reference(port)))
        elif tag == "comp:listOfSubmodels":
            for sub in _items(node, "comp:submodel"):
                kw = self._named(
                    sub, "modelRef timeConversionFactor extentConversionFactor"
                )
                model.submodels.append(f.Submodel(**kw))
                if sub.get("children"):
                    (group,) = _items(sub, "comp:listOfDeletions")
                    self._list_fields(model.submodels[-1], group)
                    _fields(group, "")
                    for d in _items(group, "comp:deletion"):
                        model.deletions.append(
                            f.Deletion(submodelRef=kw["sid"], **self._reference(d))
                        )
        elif tag == "fbc:listOfGeneProducts":
            for gene in _items(node, "fbc:geneProduct"):
                _leaf(gene)
                model.gene_products.append(
                    f.GeneProduct(**self._named(gene, "label associatedSpecies"))
                )
        elif tag == "fbc:listOfObjectives":
            active = attrs.get("activeObjective")
            for objective in _items(node, "fbc:objective"):
                kw = self._named(objective, "type")
                kw["objectiveType"] = kw.pop("type")
                (group,) = _items(objective, "fbc:listOfFluxObjectives")
                fluxes = []
                for flux in _items(group, "fbc:fluxObjective"):
                    _leaf(flux)
                    fields = self._named(flux, "coefficient reaction variableType")
                    fields["coefficient"] = float(fields["coefficient"])
                    fluxes.append(f.FluxObjective(**fields))
                model.objectives.append(
                    f.Objective(
                        **kw,
                        active=active == kw["sid"],
                        fluxObjectives=fluxes,
                        variableType=None,
                    )
                )
                self._list_fields(model.objectives[-1], group)
                _fields(group, "")
            if active and not any(o.active for o in model.objectives):
                raise ValueError("unresolved active objective")
        elif tag == "fbc:listOfUserDefinedConstraints":
            for constraint in _items(node, "fbc:userDefinedConstraint"):
                kw = self._named(constraint, "lowerBound upperBound")
                (group,) = _items(
                    constraint, "fbc:listOfUserDefinedConstraintComponents"
                )
                components = []
                for c in _items(group, "fbc:userDefinedConstraintComponent"):
                    _leaf(c)
                    components.append(
                        f.UserDefinedConstraintComponent(
                            **self._named(c, "coefficient variable variableType")
                        )
                    )
                model.user_defined_constraints.append(
                    f.UserDefinedConstraint(
                        **kw, components=components, variableType=None
                    )
                )
                self._list_fields(model.user_defined_constraints[-1], group)
                _fields(group, "")
        else:
            raise ValueError(f"unsupported model extension {tag}")

    def owner(self, obj: Any, ext: Row) -> None:
        for tag, fields in ext.get("lists", {}).items():
            if nested := fields.get("extensions"):
                self.owner(obj.list_metadata[tag], nested)
        attrs = dict(ext.get("attributes", {}))
        if obj is self.model and "fbc:strict" in attrs:
            obj.strict = {"true": True, "false": False, "0": False, "1": True}[
                attrs.pop("fbc:strict")
            ]
        if isinstance(obj, f.Species):
            if "fbc:charge" in attrs:
                obj.charge = float(attrs.pop("fbc:charge"))
            obj.chemicalFormula = attrs.pop("fbc:chemicalFormula", None)
        if isinstance(obj, f.Reaction):
            obj.lowerFluxBound = attrs.pop("fbc:lowerFluxBound", None)
            obj.upperFluxBound = attrs.pop("fbc:upperFluxBound", None)
        if attrs:
            raise ValueError("unsupported package attributes")
        seen = set()
        for child in ext.get("children", []):
            tag = child["tag"]
            if tag in seen:
                raise ValueError(f"duplicate {tag}")
            seen.add(tag)
            if obj is self.model:
                self._model_list(child)
            elif (
                tag == "distrib:listOfUncertainties"
                and isinstance(obj, f.Sbase)
                and not isinstance(obj, f.UnitDefinition)
            ):
                self._list_fields(obj, child)
                _fields(child, "")
                obj.uncertainties = [
                    self._uncertainty(u) for u in _items(child, "distrib:uncertainty")
                ]
            elif (
                tag == "comp:replacedBy"
                and isinstance(obj, f.Sbase)
                and not isinstance(obj, (f.Priority, f.LocalParameter))
            ):
                obj.replacedBy = f.ReplacedBy(
                    elementRef=obj.sid or obj.metaId or "",
                    **self._reference(child, "submodelRef"),
                )
            elif tag == "comp:listOfReplacedElements":
                if isinstance(obj, f.Sbase):
                    self._list_fields(obj, child)
                _fields(child, "")
                ref = obj.sid or obj.metaId
                if not obj.sid and obj.metaId:
                    self.meta_targets.add(obj.metaId)
                if not ref:
                    raise ValueError("anonymous replaced element")
                for replacement in _items(child, "comp:replacedElement"):
                    self.model.replaced_elements.append(
                        f.ReplacedElement(
                            elementRef=ref,
                            unit_owner=isinstance(obj, f.UnitDefinition),
                            **self._reference(
                                replacement, "submodelRef deletion conversionFactor"
                            ),
                        )
                    )
            elif tag == "fbc:geneProductAssociation" and isinstance(obj, f.Reaction):
                _fields(child, "")
                (tree,) = child["children"]
                obj.geneProductAssociation = _association(tree)
            else:
                raise ValueError(f"unsupported extension {tag}")

    def document(self, ext: Row) -> list[Row]:
        definitions = []
        if ext.get("attributes"):
            raise ValueError("unsupported document attributes")
        for group in ext.get("children", []):
            self._list_fields(self.model, group)
            _fields(group, "")
            if (
                group["tag"] == "comp:listOfExternalModelDefinitions"
                and not self.model.external_model_definitions
            ):
                for external in _items(group, "comp:externalModelDefinition"):
                    _leaf(external)
                    kw = self._named(external, "source modelRef md5")
                    kw.setdefault("modelRef", "")
                    self.model.external_model_definitions.append(
                        f.ExternalModelDefinition(**kw)
                    )
            elif group["tag"] == "comp:listOfModelDefinitions" and not definitions:
                definitions = _items(group, "comp:modelDefinition")
            else:
                raise ValueError("unsupported document extension")
        return definitions
