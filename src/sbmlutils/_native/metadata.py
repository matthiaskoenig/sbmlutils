"""Map editable factory fields to the native annotation representation."""

from typing import Any

import libsbml

from sbmlutils._native import current_core, packages
from sbmlutils.factory import Creator, KeyValuePair, Model, Sbase
from sbmlutils.factory._core import AnnotationType, _ParsedAnnotations
from sbmlutils.metadata import BQB, BQM
from sbmlutils.metadata.annotator import (
    Annotation,
    ExternalAnnotation,
    ModelAnnotator,
    _resource_for_cvterm,
)


def _name(q: BQB | BQM) -> str:
    prefix = "bqbiol" if isinstance(q, BQB) else "bqmodel"
    first, *rest = q.name.lower().split("_")
    return f"{prefix}:{first}{''.join(word.title() for word in rest)}"


_QUALIFIERS = {_name(q): q for q in (*BQB, *BQM) if q.name != "UNKNOWN"}


def read_metadata(row: dict[str, Any], *, model: bool) -> dict[str, Any]:
    """Decode fields for this subject only. Preserve unmodeled XML separately."""
    xml = row.get("extensions", {}).get("annotation")
    if not xml:
        return {"annotations": [], "keyValuePairs": []}
    core = current_core()
    meta_id = row.get("meta_id") or ""
    result: dict[str, Any] = {}
    annotations: list[AnnotationType] = []
    if core is not None and hasattr(core, "decode_annotation"):
        data = core.decode_annotation(xml, meta_id)
        if extra := data.get("extra"):
            annotations = _ParsedAnnotations(extra)
        if history := data.get("history"):
            if not model:
                raise ValueError("history on a non-model element")
            result.update(
                creators=[
                    Creator(
                        familyName=c["family_name"],
                        givenName=c["given_name"],
                        email=c["email"],
                        organization=c["organization"],
                    )
                    for c in history["creators"]
                ],
                created=history["created"],
                modified=history["modified"],
            )
        pairs = [KeyValuePair(**item) for item in data["key_value_pairs"]]
        terms = data["cv_terms"]
    else:
        pairs = packages.read_pairs(row)
        if pairs:
            terms = []
        elif not meta_id or core is None or not hasattr(core, "annotation_terms"):
            raise ValueError("unrecognized annotation")
        else:
            terms = core.annotation_terms(xml, meta_id)
    for term in terms:
        qualifier = _QUALIFIERS.get(term["qualifier"])
        if qualifier is None:
            raise ValueError("unknown RDF qualifier")
        annotations.extend((qualifier, uri) for uri in term["resources"])
    result.update(annotations=annotations, keyValuePairs=pairs)
    return result


def _terms(obj: Any) -> list[dict[str, Any]]:
    """Use the same identifiers.org normalization as the reference writer."""
    groups: dict[str, list[str]] = {}
    for annotation in Sbase._process_annotations(obj.annotations):
        qualifier = annotation.qualifier
        if not isinstance(qualifier, BQB | BQM) or qualifier.name == "UNKNOWN":
            raise ValueError("unsupported RDF qualifier")
        groups.setdefault(_name(qualifier), []).append(_resource_for_cvterm(annotation))
    return [
        {"qualifier": key, "resources": resources} for key, resources in groups.items()
    ]


def write_metadata(obj: Any, row: dict[str, Any], version: int) -> None:
    """Combine history, flat CV terms, FBC entries and application XML."""
    extra = getattr(obj, "_annotation_extra", None)
    pairs = getattr(obj, "keyValuePairs", None)
    history = None
    if isinstance(obj, Model):
        created, modified = obj._history_dates()
        if obj.creators:
            history = {
                "created": created,
                "modified": modified,
                "creators": [
                    {
                        "family_name": c.familyName or "",
                        "given_name": c.givenName or "",
                        "email": c.email or "",
                        "organization": c.organization or "",
                    }
                    for c in obj.creators
                ],
            }
    if not (obj.annotations or history or extra or pairs):
        return
    if (history or obj.annotations) and "meta_id" not in row:
        if not row.get("id"):
            raise ValueError("anonymous annotation requires a generated metaid")
        row["meta_id"] = f"meta_{row['id']}"
    ext = row.setdefault("extensions", {})
    terms = _terms(obj) if obj.annotations else []
    if not (extra or history or pairs):
        ext["cv_terms"] = terms
        return
    core = current_core()
    if core is None or not hasattr(core, "build_annotation"):
        if history or extra:
            raise ValueError("requires native metadata support")
        if terms:
            ext["cv_terms"] = terms
        packages.write_pairs(obj, row)
        return
    definition = {
        "extra": extra,
        "history": history,
        "cv_terms": terms,
        "key_value_pairs": list(packages.pair_definitions(pairs or [])),
    }
    ext["annotation"] = core.build_annotation(
        definition, row.get("meta_id", ""), version=version
    )


def apply_external(data: dict[str, Any], entries: list[ExternalAnnotation]) -> None:
    """Apply a table to the encoded model without mutating factory objects."""
    core = current_core()
    if not entries or core is None or not hasattr(core, "build_annotation"):
        raise ValueError("external annotations require the reference writer")
    # Index once per targeted type. Rules and document nodes can need a
    # libSBML-generated XML hash for the metaid, so delegate those tables.
    kinds = {
        "model": [data],
        "unit": data["units"],
        "compartment": data["compartments"],
        "species": data["species"],
        "reaction": data["reactions"],
        "parameter": data["parameters"],
    }
    indices: dict[str, dict[str, dict[str, Any]]] = {}
    pending: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in entries:
        kind = entry.sbml_type
        if kind not in kinds:
            raise ValueError("external target requires the reference writer")
        if kind not in indices:
            index = {row["id"]: row for row in kinds[kind] if row.get("id")}
            if len(index) != len(kinds[kind]):
                raise ValueError("ambiguous external annotation target")
            indices[kind] = index
        index = indices[kind]
        if not index:
            continue
        matches = ModelAnnotator._get_matching_ids(index, entry.pattern)
        if entry.annotation_type != "rdf":
            if kind != "species" or "fbc" not in data.get("packages", {}):
                raise ValueError("FBC species required for formula and charge")
            if entry.annotation_type == "charge":
                key, value = "fbc:charge", str(int(entry.resource))
            elif (
                entry.annotation_type == "formula"
                and libsbml.FbcSpeciesPlugin.isWellFormedChemicalFormula(entry.resource)
            ):
                key, value = "fbc:chemicalFormula", entry.resource
            else:
                raise ValueError("unsupported species annotation")
            for sid in matches:
                index[sid].setdefault("extensions", {}).setdefault("attributes", {})[
                    key
                ] = value
            continue
        if not matches:
            continue
        if entry.qualifier is None:
            raise ValueError("missing RDF qualifier")
        annotation = Annotation(qualifier=entry.qualifier, resource=entry.resource)
        qualifier = _name(entry.qualifier)
        resource = _resource_for_cvterm(annotation)
        for sid in matches:
            row = index[sid]
            if annotation.collection == "sbo":
                row["sbo_term"] = int(str(annotation.term).removeprefix("SBO:"))
            meta = row.setdefault("meta_id", f"meta_{sid}")
            ext = row.setdefault("extensions", {})
            target = (kind, sid)
            if target not in pending:
                pending[target] = (
                    core.decode_annotation(ext.pop("annotation"), meta)
                    if "annotation" in ext
                    else {"cv_terms": ext.pop("cv_terms", [])}
                )
            terms = pending[target]["cv_terms"]
            term = next((t for t in terms if t["qualifier"] == qualifier), None)
            if term is None:
                terms.append({"qualifier": qualifier, "resources": [resource]})
            elif resource not in term["resources"]:
                term["resources"].append(resource)
    for (kind, sid), metadata in pending.items():
        row = indices[kind][sid]
        row["extensions"]["annotation"] = core.build_annotation(
            metadata, row["meta_id"], version=data["version"]
        )
