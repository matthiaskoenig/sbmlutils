# factory

Use [the creation guide](../creation.md) for a complete model or [reaction equations](reaction_equation.md) for the syntax of reactants, products and modifiers.

Use [`model.add(...)`](../creation.md#add-elements-programmatically) for mixed elements and [`unit()`](../units.md#defining-units) for unit IDs inferred from attribute names. See [lookup by SId](../creation.md#look-up-elements-by-sid) for `model["HK"]`, typed collections and object references. Use [`model.validate()`](../comp.md#validate-before-writing) to check a model in memory.

Use [`model.watch()`](../reports.md#watch-a-model-while-editing) to follow edits in a local SBML4Humans report.

The factory re-exports libSBML’s `DISTRIB_UNCERTTYPE_*` constants. For example, use `UncertParameter(type=DISTRIB_UNCERTTYPE_MEAN, value=2.0)` to specify a mean.

::: sbmlutils.factory
    options:
      members:
        - ReactionEquation
        - SpeciesReference
        - ValidationOptions
        - create_objects
        - ast_node_from_formula
        - collect_attribute_losses
        - collect_content_losses
        - set_notes
        - Sbase
        - SIdList
        - KeyValuePair
        - Value
        - ModelUnits
        - Unit
        - UnitDefinition
        - unit
        - Units
        - ValueWithUnit
        - udef_to_string
        - Function
        - Parameter
        - LocalParameter
        - Compartment
        - Species
        - InitialAssignment
        - RuleWithVariable
        - AssignmentRule
        - RateRule
        - AlgebraicRule
        - KineticLaw
        - Reaction
        - EventAssignment
        - Trigger
        - Priority
        - Delay
        - Event
        - Constraint
        - UncertParameter
        - UncertSpan
        - Uncertainty
        - ExchangeReaction
        - GeneProduct
        - UserDefinedConstraintComponent
        - UserDefinedConstraint
        - FluxObjective
        - Objective
        - ExternalModelDefinition
        - Submodel
        - SbaseRef
        - ReplacedElement
        - ReplacedBy
        - Deletion
        - PortType
        - Port
        - create_external_model_definition
        - add_submodel_from_emd
        - create_ports
        - flatten_sbml
        - flatten_sbml_doc
        - SpeciesGlyph
        - CompartmentGlyph
        - ReactionGlyph
        - Layout
        - set_model_history
        - date_now
        - Package
        - packages_in_canonical_order
        - ModelDict
        - Model
        - ModelDefinition
        - Document
        - FactoryResult
        - create_model
