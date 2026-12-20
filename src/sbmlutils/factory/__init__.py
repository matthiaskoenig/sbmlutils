# ruff: noqa: I001
"""Create SBML models from a python definition.

A model definition is a `Model` which holds the elements of this package,
`create_model` writes it as an SBML file and validates it. A model definition
imports the names of `__all__` with a star import:

```python
from sbmlutils.factory import *
```

The package re-exports the classes and functions of its modules, which are
split along the SBML packages:

- `sbmlutils.factory._core`: `Sbase`, the base of every element, and the
  helpers the elements share
- `sbmlutils.factory.units`: units and unit definitions
- `sbmlutils.factory.core_elements`: the elements of SBML core
- `sbmlutils.factory.distrib`: the uncertainties of the distrib package
- `sbmlutils.factory.fbc`: the elements of the fbc package
- `sbmlutils.factory.comp`: comp elements and model flattening
- `sbmlutils.factory.layout`: diagrams and glyphs
- `sbmlutils.factory.model`: `Model`, `ModelDefinition`, `Document` and
  `create_model`
"""

# Every name is re-exported explicitly (`X as X`), most of them are not in
# `__all__`. The imports follow the order of the modules and of the definitions
# in them, which is the order of the API reference, and are therefore not
# sorted. The API reference renders a re-exported class or function only when
# `docs/api/factory.md` lists it in `members`, which a test keeps complete.
from sbmlutils.factory._constants import (
    DISTRIB_UNCERTTYPE_COEFFICIENTOFVARIATION as DISTRIB_UNCERTTYPE_COEFFICIENTOFVARIATION,
    DISTRIB_UNCERTTYPE_COEFFIENTOFVARIATION as DISTRIB_UNCERTTYPE_COEFFIENTOFVARIATION,
    DISTRIB_UNCERTTYPE_CONFIDENCEINTERVAL as DISTRIB_UNCERTTYPE_CONFIDENCEINTERVAL,
    DISTRIB_UNCERTTYPE_CREDIBLEINTERVAL as DISTRIB_UNCERTTYPE_CREDIBLEINTERVAL,
    DISTRIB_UNCERTTYPE_DISTRIBUTION as DISTRIB_UNCERTTYPE_DISTRIBUTION,
    DISTRIB_UNCERTTYPE_EXTERNALPARAMETER as DISTRIB_UNCERTTYPE_EXTERNALPARAMETER,
    DISTRIB_UNCERTTYPE_INTERQUARTILERANGE as DISTRIB_UNCERTTYPE_INTERQUARTILERANGE,
    DISTRIB_UNCERTTYPE_INVALID as DISTRIB_UNCERTTYPE_INVALID,
    DISTRIB_UNCERTTYPE_KURTOSIS as DISTRIB_UNCERTTYPE_KURTOSIS,
    DISTRIB_UNCERTTYPE_MEAN as DISTRIB_UNCERTTYPE_MEAN,
    DISTRIB_UNCERTTYPE_MEDIAN as DISTRIB_UNCERTTYPE_MEDIAN,
    DISTRIB_UNCERTTYPE_MODE as DISTRIB_UNCERTTYPE_MODE,
    DISTRIB_UNCERTTYPE_RANGE as DISTRIB_UNCERTTYPE_RANGE,
    DISTRIB_UNCERTTYPE_SAMPLESIZE as DISTRIB_UNCERTTYPE_SAMPLESIZE,
    DISTRIB_UNCERTTYPE_SKEWNESS as DISTRIB_UNCERTTYPE_SKEWNESS,
    DISTRIB_UNCERTTYPE_STANDARDDEVIATION as DISTRIB_UNCERTTYPE_STANDARDDEVIATION,
    DISTRIB_UNCERTTYPE_STANDARDERROR as DISTRIB_UNCERTTYPE_STANDARDERROR,
    DISTRIB_UNCERTTYPE_VARIANCE as DISTRIB_UNCERTTYPE_VARIANCE,
)
from pymetadata.core.creator import Creator as Creator
from math import nan as NaN
from typing import TYPE_CHECKING as _TYPE_CHECKING
from sbmlutils.reaction_equation import (
    EquationPart as EquationPart,
    ReactionEquation as ReactionEquation,
    SpeciesReference as SpeciesReference,
)
from sbmlutils.validation import ValidationOptions as ValidationOptions
from sbmlutils.factory._core import (
    SBML_LEVEL as SBML_LEVEL,
    SBML_VERSION as SBML_VERSION,
    PORT_SUFFIX as PORT_SUFFIX,
    PORT_UNIT_SUFFIX as PORT_UNIT_SUFFIX,
    create_objects as create_objects,
    ast_node_from_formula as ast_node_from_formula,
    collect_attribute_losses as collect_attribute_losses,
    collect_content_losses as collect_content_losses,
    AnnotationType as AnnotationType,
    AnnotationsType as AnnotationsType,
    OptionalAnnotationsType as OptionalAnnotationsType,
    set_notes as set_notes,
    Sbase as Sbase,
    KeyValuePair as KeyValuePair,
    Value as Value,
)
from sbmlutils.factory._lookup import SIdList as SIdList
from sbmlutils.factory.units import (
    UnitType as UnitType,
    ModelUnits as ModelUnits,
    Unit as Unit,
    UnitDefinition as UnitDefinition,
    Units as Units,
    unit as unit,
    ValueWithUnit as ValueWithUnit,
    udef_to_string as udef_to_string,
)
from sbmlutils.factory.core_elements import (
    Function as Function,
    Parameter as Parameter,
    LocalParameter as LocalParameter,
    Compartment as Compartment,
    Species as Species,
    InitialAssignment as InitialAssignment,
    RuleWithVariable as RuleWithVariable,
    AssignmentRule as AssignmentRule,
    RateRule as RateRule,
    AlgebraicRule as AlgebraicRule,
    KineticLaw as KineticLaw,
    Reaction as Reaction,
    EventAssignment as EventAssignment,
    Trigger as Trigger,
    Priority as Priority,
    Delay as Delay,
    Event as Event,
    Constraint as Constraint,
)
from sbmlutils.factory.distrib import (
    UncertParameter as UncertParameter,
    UncertSpan as UncertSpan,
    Uncertainty as Uncertainty,
)
from sbmlutils.factory.fbc import (
    PREFIX_EXCHANGE_REACTION as PREFIX_EXCHANGE_REACTION,
    ExchangeReaction as ExchangeReaction,
    GeneProduct as GeneProduct,
    UserDefinedConstraintComponent as UserDefinedConstraintComponent,
    UserDefinedConstraint as UserDefinedConstraint,
    FluxObjective as FluxObjective,
    Objective as Objective,
)
from sbmlutils.factory.comp import (
    ExternalModelDefinition as ExternalModelDefinition,
    Submodel as Submodel,
    SbaseRef as SbaseRef,
    ReplacedElement as ReplacedElement,
    ReplacedBy as ReplacedBy,
    Deletion as Deletion,
    PortType as PortType,
    Port as Port,
    create_external_model_definition as create_external_model_definition,
    add_submodel_from_emd as add_submodel_from_emd,
    create_ports as create_ports,
    flatten_sbml as flatten_sbml,
    flatten_sbml_doc as flatten_sbml_doc,
)
from sbmlutils.factory.layout import (
    SpeciesGlyph as SpeciesGlyph,
    CompartmentGlyph as CompartmentGlyph,
    ReactionGlyph as ReactionGlyph,
    Layout as Layout,
)
from sbmlutils.factory import _core, units
from sbmlutils.factory.model import (
    set_model_history as set_model_history,
    date_now as date_now,
    Package as Package,
    packages_in_canonical_order as packages_in_canonical_order,
    ModelDict as ModelDict,
    Model as Model,
    ModelDefinition as ModelDefinition,
    Document as Document,
    FactoryResult as FactoryResult,
    create_model as create_model,
)

__all__ = [
    "DISTRIB_UNCERTTYPE_COEFFICIENTOFVARIATION",
    "DISTRIB_UNCERTTYPE_COEFFIENTOFVARIATION",
    "DISTRIB_UNCERTTYPE_CONFIDENCEINTERVAL",
    "DISTRIB_UNCERTTYPE_CREDIBLEINTERVAL",
    "DISTRIB_UNCERTTYPE_DISTRIBUTION",
    "DISTRIB_UNCERTTYPE_EXTERNALPARAMETER",
    "DISTRIB_UNCERTTYPE_INTERQUARTILERANGE",
    "DISTRIB_UNCERTTYPE_INVALID",
    "DISTRIB_UNCERTTYPE_KURTOSIS",
    "DISTRIB_UNCERTTYPE_MEAN",
    "DISTRIB_UNCERTTYPE_MEDIAN",
    "DISTRIB_UNCERTTYPE_MODE",
    "DISTRIB_UNCERTTYPE_RANGE",
    "DISTRIB_UNCERTTYPE_SAMPLESIZE",
    "DISTRIB_UNCERTTYPE_SKEWNESS",
    "DISTRIB_UNCERTTYPE_STANDARDDEVIATION",
    "DISTRIB_UNCERTTYPE_STANDARDERROR",
    "DISTRIB_UNCERTTYPE_VARIANCE",
    "PORT_SUFFIX",
    "PORT_UNIT_SUFFIX",
    "SBML_LEVEL",
    "SBML_VERSION",
    "AlgebraicRule",
    "AssignmentRule",
    "Compartment",
    "CompartmentGlyph",
    "Constraint",
    "Creator",
    "Delay",
    "Deletion",
    "Document",
    "Event",
    "EventAssignment",
    "ExchangeReaction",
    "ExternalModelDefinition",
    "FactoryResult",
    "FluxObjective",
    "Function",
    "GeneProduct",
    "InitialAssignment",
    "KeyValuePair",
    "KineticLaw",
    "Layout",
    "LocalParameter",
    "Model",
    "ModelDefinition",
    "ModelDict",
    "ModelUnits",
    "NaN",
    "Objective",
    "Package",
    "Parameter",
    "Port",
    "PortType",
    "Priority",
    "RateRule",
    "Reaction",
    "ReactionEquation",
    "ReactionGlyph",
    "ReplacedBy",
    "ReplacedElement",
    "SIdList",
    "SbaseRef",
    "Species",
    "SpeciesGlyph",
    "SpeciesReference",
    "Submodel",
    "Trigger",
    "UncertParameter",
    "UncertSpan",
    "Uncertainty",
    "Unit",
    "UnitDefinition",
    "UnitType",
    "Units",
    "UserDefinedConstraint",
    "UserDefinedConstraintComponent",
    "ValidationOptions",
    "create_model",
    "unit",
]

# `_core` and `units` import `Uncertainty` for the type checker only, since
# `distrib` builds on them; it is bound into them here, after `distrib` was
# imported, so that `typing.get_type_hints` resolves their annotations.
_core.Uncertainty = Uncertainty
units.Uncertainty = Uncertainty

if _TYPE_CHECKING:
    from sbmlutils.factory.units import ureg as ureg, Q_ as Q_


def __getattr__(name: str) -> object:
    """Resolve the Pint exports only when requested."""
    if name in {"ureg", "Q_"}:
        return getattr(units, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Include the lazy Pint exports in introspection."""
    return sorted(set(globals()) | {"ureg", "Q_"})
