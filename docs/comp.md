# Model composition

Use the SBML [comp package](https://sbml.org/documents/specifications/level-3/version-1/comp/) to assemble a model from reusable parts. For example, define one cell, add five copies as *submodels*, and connect neighboring cells with transport reactions.

Import composition helpers from `sbmlutils.factory.comp`. This replaces `sbmlutils.comp.comp` and `sbmlutils.comp.flatten`. Existing imports such as `from sbmlutils.comp import flatten_sbml` still work.

## Ports

A port gives the parent model a named connection to an element in a submodel. Set `port=True` to expose the compartment and species in this cell.

```python
from sbmlutils.factory import Compartment, Model, Package, Species

model = Model(
    sid="cell",
    packages=[Package.COMP_V1],
    compartments=[Compartment("cell", value=1.0, port=True)],
    species=[Species("S1", initialConcentration=10.0, compartment="cell", port=True)],
)
```

The factory declares comp automatically for ports, submodels, replacements, deletions and model definitions. It also checks for `port` and `replacedBy` on parameters and rules inside reactions. Specify `Package.COMP_V1` explicitly if you plan to add ports later with `sbmlutils.factory.comp.create_ports`.

The factory appends `PORT_SUFFIX` (`_port`) to the element identifier, giving `cell_port` and `S1_port` here. Unit ports use `PORT_UNIT_SUFFIX` (`_unit_port`). Create a `Port` explicitly to choose another ID or reference.

### How ports identify their targets

| Target | Reference |
| --- | --- |
| Most elements | `comp:idRef` |
| Unit definition | `comp:unitRef` |
| Initial assignment, rule, event assignment or local parameter | `comp:metaIdRef` |
| Kinetic law, trigger, priority, delay, constraint or key-value pair | `comp:metaIdRef` in Level 3 Version 1, `comp:idRef` from Level 3 Version 2 onward |

`create_model` defaults to Level 3 Version 1. When a port needs `comp:metaIdRef`, set `metaId` on its target. The factory uses that value to name the port. If you omit it, the factory reports the missing `metaId` and skips the port. Initial assignments, rules, event assignments and local parameters always need this form because libSBML's `Model.getElementBySId` cannot resolve them.

## Submodels

A submodel can refer to a definition in another file (`ExternalModelDefinition`) or in the same document (`ModelDefinition`). Here the parent model uses `cell` from `cell.xml`.

```python
from sbmlutils.factory import ExternalModelDefinition, Submodel

model.external_model_definitions = [
    ExternalModelDefinition(sid="emd0", source="cell.xml", modelRef="cell"),
]
model.submodels = [
    Submodel(sid="submodel0", modelRef=model.external_model_definitions.emd0)
]
```

To keep the cell in the same file, use `ModelDefinition`. It accepts the same elements as `Model`, including units, reactions, rules, events, submodels, ports, fbc and distrib content. The factory writes them inside `<comp:modelDefinition>`.

```python
from sbmlutils.factory import (
    Compartment,
    Model,
    ModelDefinition,
    Package,
    Parameter,
    Reaction,
    Species,
    Submodel,
)

cell = ModelDefinition(
    sid="cell",
    compartments=[Compartment("c", value=1.0, port=True)],
    species=[Species("S1", compartment="c", initialConcentration=10.0, port=True)],
    parameters=[Parameter("k1", value=0.1)],
    reactions=[Reaction(sid="J0", equation="S1 ->", formula="k1 * S1")],
)

tissue = Model(
    sid="tissue",
    packages=[Package.COMP_V1],
    model_definitions=[cell],
    submodels=[Submodel(sid="cell1", modelRef=cell)],
)
```

The factory declares any required packages on the document. Set `packages`, `model_definitions` and `external_model_definitions` on the top-level model. A `ModelDefinition` rejects these fields.

## Validate before writing

Call `model.validate()` after editing a definition. This builds a fresh Level 3 document and returns a [validation result](validation.md#hierarchical-models). For a model with external definitions, supply the intended parent file path so that the validator can find child files. The parent file need not exist and is never written by this call.

```python
from pathlib import Path

from sbmlutils.validation import ValidationOptions

result = model.validate(filepath=Path("tissue.xml"), sbml_version=1)
if not result.is_valid():
    for error in result.errors:
        print(error.getErrorId(), error.getMessage())

reference = model.validate(
    ValidationOptions.reference(), filepath=Path("tissue.xml"), sbml_version=1
)
```

In this example, place `cell.xml` next to the planned `tissue.xml`. For untrusted inputs, pass `allow_external_models=False` to reject external sources. Use the same Level 3 version for all files. [Convert legacy inputs](io.md#convert-legacy-models-to-level-3) first. Use `create_model(..., atomic=True, raise_on_error=True)` to check the final serialized file before replacing an existing model.

## Replacements

Use `ReplacedElement` to make the parent's `cell0` compartment take the place of the submodel's `cell` compartment. After flattening, both refer to the same compartment.

```python
from sbmlutils.factory import PORT_SUFFIX, ReplacedElement

model.replaced_elements = [
    ReplacedElement(
        metaId="cell0_RE",
        elementRef="cell0",  # the element of this model
        submodelRef="submodel0",  # the submodel it replaces in
        portRef=f"cell{PORT_SUFFIX}",  # the port of the submodel
    ),
]
```

If a parameter and a unit definition share an ID, pass `unit_owner=True` to `ReplacedElement` to attach the replacement to the unit definition. For example, `ReplacedElement(elementRef="x", unit_owner=True, submodelRef="s", unitRef="y")` attaches to unit `x` in the parent and points to unit `y` in submodel `s`. The parser sets this flag when it reads a replacement on a unit definition.

Use `metaId` to annotate a replacement. If you also need a core `id` or `name`, write [Level 3 Version 2](#what-round-trips).

Use `ReplacedBy` when the submodel supplies the element that should survive flattening. Use `Deletion` to remove an element from the submodel.

To reach inside a nested submodel, add an `SbaseRef` for each additional level. `Port`, `ReplacedElement`, `ReplacedBy` and `Deletion` all accept `sBaseRef`. This example reaches `S1` inside `submodel1`, which is itself inside `submodel0`.

```python
from sbmlutils.factory import ReplacedElement, SbaseRef

ReplacedElement(
    metaId="S1_RE",
    elementRef="S1",
    submodelRef="submodel0",  # the submodel of this model
    idRef="submodel1",  # the submodel inside it
    sBaseRef=SbaseRef(idRef="S1"),  # the element in there
)
```

The factory writes each nested reference as `<comp:sBaseRef>`. If you reuse a `Port` or `ReplacedElement` there, only its four possible reference attributes carry over.

## A grid of coupled cells

Build a row of five cells from `cell.xml`. For each cell, a species in the parent model replaces the internal `S1` through `S1_port`. Only `S0` starts with a nonzero concentration. Four reversible transport reactions connect neighboring species, starting with `J0` between `S0` and `S1`.

Change `n_cells` to adjust the length of the row.

```python
from sbmlutils.factory import Parameter, Reaction

n_cells = 5

model = Model(sid="coupled_cells", packages=[Package.COMP_V1])
model.add(Parameter("D", 0.01))
for k in range(n_cells):
    cell = model.add(Compartment(f"cell{k}", 1.0))
    species = model.add(
        Species(f"S{k}", cell, initialConcentration=10.0 if k == 0 else 0.0)
    )
    source = model.add(ExternalModelDefinition(f"emd{k}", "cell.xml", "cell"))
    instance = model.add(Submodel(f"submodel{k}", source))
    model.add(
        ReplacedElement(
            metaId=f"S{k}_RE",
            elementRef=species,
            submodelRef=instance,
            portRef=f"S1{PORT_SUFFIX}",
        )
    )

for k in range(n_cells - 1):
    model.add(Reaction(f"J{k}", f"S{k} <-> S{k + 1}", formula=f"D * (S{k} - S{k + 1})"))
```

See `examples/tutorial/minimal_model_comp.py` for the complete example. The whole-body model in `examples/icg/` uses the same approach.

## Flattening

For simulators that cannot read comp, use `flatten_sbml` to resolve the submodels, apply replacements and write a single model.

```python
from sbmlutils.factory.comp import flatten_sbml

flatten_sbml(sbml_path="model_comp.xml", sbml_flat_path="model_flat.xml")
```

Set `leave_ports=False` to remove ports from the flat model. If you already have an `SBMLDocument`, use `flatten_sbml_doc`.

Species and compartments can inherit a conversion factor and units from their model. Flattening sets the inherited values on the species and compartments of each submodel. Values set on an element are kept. This also holds for the flat model written by `merge_sbml_files`.

The flat model keeps the attributes of the top-level model. A species or compartment of a submodel without a value from its own model would take such an attribute, although it belongs to another model. In that case flattening sets the attribute on the species and compartments of the top-level model and removes it from the model. A model keeps all its attributes when the elements of its submodels have their own values, for example when every submodel declares the same units.

This differs from libSBML alone. Tools which flatten with libSBML, such as RoadRunner reading the hierarchical file, let the species of the submodel take the conversion factor of the top-level model. Simulate the flat model written by `flatten_sbml` to get the same values everywhere. `timeUnits` and `extentUnits` always stay on the top-level model. No element can carry them, so reactions and math of a submodel are read in these units after flattening. Use `timeConversionFactor` and `extentConversionFactor` on the submodel when its scales differ.

**Pass `validate=True` for a model you haven't validated yet.** The default skips this step because `create_model` already validates its output. An invalid replacement can produce a valid but incorrect flat model. For example, replacing a species with a parameter can silently remove the species.

With `validate=True`, Rust checks supported models before conversion. To compare with libSBML, pass `validation_options=ValidationOptions.reference()` as well. If the check fails, `SBMLValidationError.result` holds the findings and the document stays unchanged. Unresolved submodels or replacement targets raise `ValueError` even when validation is off.

### External files

Keep each referenced file in the same position relative to the file that references it.

On Windows, use ASCII-only paths for models with external definitions and for the output directory of `merge_sbml_files`. libSBML opens external files through the Windows ANSI file API. Models with only embedded definitions can be flattened in any directory.

## What round trips

You can edit a hierarchical model in Python with `sbml_to_model` and write it back with `create_model`. The [package tests](io.md#the-packages) check the following content.

| Construct | After a round trip |
| --- | --- |
| submodels | preserved, with their time and extent conversion factors |
| deletions | preserved |
| ports | preserved |
| replaced elements and `replacedBy` | preserved, with the whole nested `sBaseRef` chain |
| model definitions | preserved, with everything inside them, core as well as fbc and distrib, and their `fbc:strict` |
| external model definitions | preserved as the reference they are, `source`, `modelRef` and `md5` |

### Keeping external references valid

`sbml_to_model` keeps the external reference without opening the file. Use `flatten_sbml` to resolve it. For simulation or full validation, preserve the relative paths and match the SBML level and version across files. If `cell.xml` uses Level 3 Version 1, write the parent at that version too, or convert both files together.

```python
from pathlib import Path

from sbmlutils.factory import create_model

create_model(model=model, filepath=Path("model_comp.xml"), sbml_level=3, sbml_version=1)
```

When you call `validate_sbml(path)`, the Rust validator checks the assembled model. Each relative source is resolved from the directory of the file that declares it, including nested references. Local file URIs, percent-encoded spaces and compressed files are supported. `validate_doc(doc)` uses the document's local file URI, so you can edit a model after reading it and validate those edits against its dependencies.

For untrusted models, pass `allow_external_models=False` to reject external references before reading dependencies. By default, local sources can point outside the model directory. The Rust validator never downloads remote models. A missing or unsupported source prevents successful validation of the assembled model.

The `max_bytes` limit applies separately to the input file and to the combined decompressed size of its dependencies. The Rust engine also limits the composition to 4,096 dependencies and 64 MiB in total, including the parent XML and source names. For a `comp:md5` check, the input is the decompressed XML as stored, including any UTF-8 byte order mark and original line endings. Older Rust wheels such as `sbmlsim-core` 0.98.0 only check the checksum syntax.

An XML string has no implicit base directory. To supply the dependencies yourself, use `validate_document(xml, sources={"cell.xml": cell_xml})` from `sbmlutils.native`. This lower-level API only uses the files or XML strings you supply, even if you pass a path for the parent.

### Version-specific attributes

`ReplacedElement`, `ReplacedBy` and nested `sBaseRef` can carry core `id` and `name` attributes from Level 3 Version 2 onward. At Version 1 the factory omits these attributes and reports each omission once per element kind and attribute per document. `Port` and `Deletion` have their own `comp:id` and `comp:name` at both versions.

The tests cover all 123 comp cases in the [SBML test suite](https://github.com/sbmlteam/sbml-test-suite), including three with nested `sBaseRef` chains up to three levels deep. Repository fixtures include `icg_body.xml` and its external model definition.

## Merging models

Use `merge_sbml_files` to put independent models into a single comp document as submodels without defining ports or replacements.

```python
from pathlib import Path

from sbmlutils.manipulation import merge_sbml_files

model_paths = {
    "BIOMD0000000001": Path("BIOMD0000000001.xml"),
    "BIOMD0000000002": Path("BIOMD0000000002.xml"),
}
output = Path("merged")
output.mkdir(exist_ok=True)
doc = merge_sbml_files(model_paths, output_dir=output)
```

Each input key determines a filename. For example, the key `liver` produces `liver_L3.xml` in the output directory. The merge checks every generated path before writing and rejects collisions with source files or other outputs, including links to the same file. It finishes converting all inputs before replacing earlier conversions.

`merge_sbml_files` writes a hierarchical model and, by default, a flattened copy. Its original name, `sbmlutils.manipulation.merge_models`, remains available. To combine Python definitions in memory, use [`Model.merge_definitions`](creation.md#several-models-at-once).
