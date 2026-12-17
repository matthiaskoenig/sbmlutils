# Model composition

Import composition helpers from `sbmlutils.factory.comp`. This replaces the old `sbmlutils.comp.comp` and `sbmlutils.comp.flatten` modules. Existing imports such as `from sbmlutils.comp import flatten_sbml` still work.

Large models are built from smaller ones. The SBML [comp](https://sbml.org/documents/specifications/level-3/version-1/comp/) package makes this explicit: a model includes other models as *submodels*, exposes elements through *ports*, and connects them by *replacing* an element of a submodel with one of the parent model.

## Ports

A port is the interface of a model - the elements another model is allowed to connect to. Any element is exported by setting `port=True`:

```python
from sbmlutils.factory import Compartment, Model, Package, Species

model = Model(
    sid="cell",
    packages=[Package.COMP_V1],
    compartments=[Compartment("cell", value=1.0, port=True)],
    species=[Species("S1", initialConcentration=10.0, compartment="cell", port=True)],
)
```

A model declares the comp package when it has comp content: a `port` or a `replacedBy` on any of its elements, also on a parameter or a rule of a reaction, a submodel, a port, a replaced element, a deletion or a model definition. `Package.COMP_V1` in `packages` declares it explicitly, for a model which gets its comp content later, e.g. from `sbmlutils.factory.comp.create_ports` on the written document.

The port of an element gets the id of the element plus `PORT_SUFFIX` (`_port`), so the port of `cell` is `cell_port`. A unit port uses `PORT_UNIT_SUFFIX` (`_unit_port`). A `Port` object is created explicitly when the id or the reference has to be different.

A port names most elements by their id (`comp:idRef`), a unit definition by `comp:unitRef`, and an initial assignment, a rule, an event assignment and a local parameter by their metaid (`comp:metaIdRef`): libsbml resolves a `comp:idRef` with `Model.getElementBySId`, which answers with none of those four. Such an element needs a `metaId` for its port, which its port is then named after; an element without one is reported and gets no port.

A kinetic law, a trigger, a priority, a delay, a constraint and a key-value pair are named by their id from SBML Level 3 Version 2 on and by their metaid below it, where an SBML document carries no id for them. `create_model` writes Level 3 Version 1 by default, so a port on one of those needs a `metaId` unless the document is written as Level 3 Version 2.

## Submodels

A submodel refers to a model definition, which is either inside the same file (`ModelDefinition`) or in another file (`ExternalModelDefinition`):

```python
from sbmlutils.factory import ExternalModelDefinition, Submodel

model.external_model_definitions = [
    ExternalModelDefinition(sid="emd0", source="cell.xml", modelRef="cell"),
]
model.submodels = [Submodel(sid="submodel0", modelRef="emd0")]
```

A `ModelDefinition` is a `Model`, so it takes everything a model takes - unit definitions, compartments, species, parameters, reactions, rules, events, its own submodels and ports, and the fbc and distrib content of the model - and all of it is written into the `<comp:modelDefinition>`:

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
    submodels=[Submodel(sid="cell1", modelRef="cell")],
)
```

The document declares the packages the content of a model definition needs, so a model definition with gene products or uncertainties does not have to repeat them. `packages`, `model_definitions` and `external_model_definitions` belong to the document and are refused on a model definition.

## Replacements

A replacement says that an element of the parent model *is* an element of a submodel, so the two are one element after flattening:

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

A replacement takes no id: libsbml writes the core `id` and the core `name` of a `<comp:replacedElement>` into no document, see below, so `ReplacedElement`, `ReplacedBy` and `SbaseRef` are written without either, and a value given for one of the two is reported. The `metaId` is written and is what an annotation of the replacement refers to.

`ReplacedBy` is the other direction - an element of this model is replaced *by* one of a submodel - and `Deletion` removes an element of a submodel.

A reference reaches one level deep by itself. To continue it into a submodel of the submodel it names, a `Port`, a `ReplacedElement`, a `ReplacedBy` and a `Deletion` take a nested `sBaseRef`, which is an `SbaseRef` of its own and can be nested again to any depth:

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

A nested level is written as a plain `<comp:sBaseRef>`, which has only the four reference attributes, so a `Port` or a `ReplacedElement` reused as one drops what a `<comp:sBaseRef>` does not have.

## A grid of coupled cells

The diagram shows two neighboring cells in the five-cell example. Each top-level species replaces the internal `S1` exposed by its submodel. A transport reaction connects the top-level species. Dotted lines identify the replacement targets.

```mermaid
flowchart TB
    J["Transport rate<br/>J0 = D(S0 − S1)"]
    J -->|"−J0"| A(["S0 in cell0"])
    J -->|"+J0"| B(["S1 in cell1"])
    A -.-> P["submodel0<br/>S1_port"]
    B -.-> Q["submodel1<br/>S1_port"]
    P --> X["Local species S1"]
    Q --> Y["Local species S1"]
    classDef model fill:#ccfbf1,stroke:#0f766e,stroke-width:2px,color:#134e4a
    classDef file fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e
    class A,B model
    class P,Q file
```

Because the model definition is python, a composite model is built in a loop. This couples `n_cells` copies of the same model through a transport reaction:

```python
n_cells = 5

model = Model(sid="coupled_cells", packages=[Package.COMP_V1])
model.compartments = [Compartment(sid=f"cell{k}", value=1.0) for k in range(n_cells)]
model.species = [
    Species(
        sid=f"S{k}",
        initialConcentration=10.0 if k == 0 else 0.0,
        compartment=f"cell{k}",
    )
    for k in range(n_cells)
]
model.parameters = [Parameter("D", 0.01)]
model.reactions = [
    Reaction(
        sid=f"J{k}", equation=f"S{k} <-> S{k + 1}", formula=f"D * (S{k} - S{k + 1})"
    )
    for k in range(n_cells - 1)
]

model.external_model_definitions = [
    ExternalModelDefinition(sid=f"emd{k}", source="cell.xml", modelRef="cell")
    for k in range(n_cells)
]
model.submodels = [
    Submodel(sid=f"submodel{k}", modelRef=f"emd{k}") for k in range(n_cells)
]
model.replaced_elements = [
    ReplacedElement(
        sid=f"S{k}_RE",
        metaId=f"S{k}_RE",
        elementRef=f"S{k}",
        submodelRef=f"submodel{k}",
        portRef=f"S1{PORT_SUFFIX}",
    )
    for k in range(n_cells)
]
```

The complete example is `examples/tutorial/minimal_model_comp.py`, the whole body physiological model in `examples/icg/` shows the same pattern at scale.

## Flattening

Most simulators do not read comp models. `flatten_sbml` resolves the submodels, applies the replacements and writes a single flat model:

```python
from sbmlutils.factory.comp import flatten_sbml

flatten_sbml(sbml_path="model_comp.xml", sbml_flat_path="model_flat.xml")
```

`leave_ports=False` removes the ports from the flat model as well. `flatten_sbml_doc` does the same for a document which is already read.

The comp model is not validated before the flattening, since the full consistency check takes most of the time of it and a model is validated when `create_model` writes it. `validate=True` validates it first and refuses an invalid model. Validate a comp model which was not validated, otherwise an invalid one can be flattened into a wrong flat model which is itself valid, e.g. a replacement of a species by a parameter drops the species. A model which cannot be flattened, e.g. with a submodel or a replaced element which cannot be resolved, raises a `ValueError` either way.

External model definitions are resolved relative to the file they are referenced from, so the comp model and the models it includes stay together.

libsbml opens the file of an external model definition itself, and on Windows it does so with the narrow (ANSI) file API, which cannot open a path with a non-ASCII character. On Windows a comp model with external model definitions, and the output directory of `merge_sbml_files`, must therefore be in a directory without non-ASCII characters; a comp model whose definitions are all in the document is flattened in any directory.

## What round trips

`sbml_to_model` reads the comp content of a document, so a hierarchical model can be read, changed in python and written back, see [Reading and writing](io.md#the-packages):

| Construct | After a round trip |
| --- | --- |
| submodels | preserved, with their time and extent conversion factors |
| deletions | preserved |
| ports | preserved |
| replaced elements and `replacedBy` | preserved, with the whole nested `sBaseRef` chain |
| model definitions | preserved, with everything inside them, core as well as fbc and distrib, and their `fbc:strict` |
| external model definitions | preserved as the reference they are, `source`, `modelRef` and `md5` |

What the round trip does not keep:

- **An external model definition is never resolved.** The file it names is not opened and its content is not pulled into the document, which is what makes the round trip faithful; resolving is what `flatten_sbml` is for. A hierarchical model therefore has to be written next to the files it references to be simulated or fully validated. libsbml resolves a `comp:source` only against a document of the same SBML level and version, so a model whose external files are Level 3 Version 1 has to be written as Level 3 Version 1 as well, or those files have to be converted with it. `create_model` writes the level and version it is given:

```python
from pathlib import Path

from sbmlutils.factory import create_model

create_model(model=model, filepath=Path("model_comp.xml"), sbml_level=3, sbml_version=1)
```
- **The core `id` and `name` of a `ReplacedElement`, a `ReplacedBy` and a nested `sBaseRef` below Level 3 Version 2.** Both attributes are generic `SBase` attributes of SBML Level 3 Version 2 and have no place in an earlier document, so they are written and read back at Level 3 Version 2 only, and a value given for either in a Level 3 Version 1 document is reported once per document and per kind of element, as every other attribute of a later version. A `Port` and a `Deletion` are not affected: comp gives both an id and a name of their own, written as `comp:id` and `comp:name` at both versions.

The verification uses the 123 comp cases of the [SBML test suite](https://github.com/sbmlteam/sbml-test-suite) - three of which nest an `sBaseRef`, to a depth of three - and the comp files of the repository, among them the whole-body model `icg_body.xml` with its external model definition.

## Merging models

Merging is the other way to combine models: several independent models become the submodels of one comp model, without ports or replacements.

```python
from pathlib import Path

from sbmlutils.manipulation import merge_sbml_files

model_paths = {
    "BIOMD0000000001": Path("BIOMD0000000001.xml"),
    "BIOMD0000000002": Path("BIOMD0000000002.xml"),
}
doc = merge_sbml_files(model_paths, output_dir=Path("merged"))
```

`merge_sbml_files` writes a hierarchical model and, by default, a flattened copy. Its original name, `sbmlutils.manipulation.merge_models`, remains available. To combine Python definitions in memory, use [`Model.merge_definitions`](creation.md#several-models-at-once).
