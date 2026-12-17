"""Compatibility imports for `sbmlutils.factory.comp`."""

from sbmlutils.factory.comp import (
    add_submodel_from_emd,
    create_ports,
)
from sbmlutils.factory.comp import (
    create_external_model_definition as create_ExternalModelDefinition,
)

__all__ = ["add_submodel_from_emd", "create_ExternalModelDefinition", "create_ports"]
