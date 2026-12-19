"""Translate flat biological and model qualifiers to the portable RDF schema."""

from typing import Any

from sbmlutils._native import current_core
from sbmlutils.factory import Sbase
from sbmlutils.metadata import BQB, BQM
from sbmlutils.metadata.annotator import _resource_for_cvterm


def _name(q: BQB | BQM) -> str:
    prefix = "bqbiol" if isinstance(q, BQB) else "bqmodel"
    first, *rest = q.name.lower().split("_")
    return f"{prefix}:{first}{''.join(word.title() for word in rest)}"


_QUALIFIERS = {_name(q): q for q in (*BQB, *BQM) if q.name != "UNKNOWN"}


def read_terms(row: dict[str, Any]) -> list[tuple[BQB | BQM, str]]:
    """Only accept RDF that can be represented by factory annotations."""
    xml = row.get("extensions", {}).get("annotation")
    if not xml:
        return []
    core = current_core()
    if not row.get("meta_id") or not hasattr(core, "annotation_terms"):
        raise ValueError("unrecognized annotation")
    annotations = []
    for term in core.annotation_terms(xml, row["meta_id"]):
        qualifier = _QUALIFIERS.get(term["qualifier"])
        if qualifier is None:
            raise ValueError("unknown RDF qualifier")
        annotations.extend((qualifier, uri) for uri in term["resources"])
    return annotations


def write_terms(obj: Any, row: dict[str, Any]) -> None:
    """Group resources by qualifier, preserving factory identifier conventions."""
    if not obj.annotations:
        return
    if "meta_id" not in row:
        if not row.get("id"):
            raise ValueError("anonymous annotation requires a generated metaid")
        row["meta_id"] = f"meta_{row['id']}"
    groups: dict[str, list[str]] = {}
    for annotation in Sbase._process_annotations(obj.annotations):
        qualifier = annotation.qualifier
        if not isinstance(qualifier, BQB | BQM) or qualifier.name == "UNKNOWN":
            raise ValueError("unsupported RDF qualifier")
        groups.setdefault(_name(qualifier), []).append(_resource_for_cvterm(annotation))
    row.setdefault("extensions", {})["cv_terms"] = [
        {"qualifier": key, "resources": resources} for key, resources in groups.items()
    ]
