"""Compatibility imports for `sbmlutils.factory.comp`."""

from sbmlutils.factory.comp import (
    add_submodel_from_emd,
    create_external_model_definition,
    create_ports,
    flatten_sbml,
    flatten_sbml_doc,
)

create_ExternalModelDefinition = create_external_model_definition

__all__ = [
    "add_submodel_from_emd",
    "create_ExternalModelDefinition",
    "create_external_model_definition",
    "create_ports",
    "flatten_sbml",
    "flatten_sbml_doc",
]
