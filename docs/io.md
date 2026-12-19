# Reading and writing

`sbmlutils.io` wraps the libsbml reader and writer, so a model is read from a path or a string and written with the metadata SBML expects.

## Reading

```python
from sbmlutils.io import read_sbml

doc = read_sbml("model.xml")  # a path
doc = read_sbml(sbml_str)  # an SBML string
```

`read_sbml` returns a libsbml `SBMLDocument`. A source which cannot be read, a file which cannot be opened or content which is not well-formed XML, raises a `ValueError` with the errors libsbml reported. A document without a model is returned as it is, and the errors of a document which was read are logged, as the problems of a read. It validates on request, and then the read errors are part of the printed validation report instead, see [Validation](validation.md#the-report):

```python
from sbmlutils.validation import ValidationOptions

doc = read_sbml(
    "model.xml",
    validate=True,
    validation_options=ValidationOptions(units_consistency=False),
)
```

Compressed files are read as they are: a `.gz`, `.bz2` or `.zip` path is decompressed transparently, as libsbml does it.

Strings containing XML are recognized by their first non-whitespace character,
including namespace-prefixed SBML. Existing string filenames take precedence;
a `Path` always names a file.

For uploaded or otherwise untrusted documents, reading and validation accept
optional input restrictions:

```python
doc = read_sbml(
    "uploaded.xml.gz",
    max_bytes=50 * 1024 * 1024,
    allow_external_models=False,
)
```

`max_bytes` limits decompressed bytes before parsing, including for compressed
files and UTF-8 strings. With a limit, files are read through Python's bounded
stream reader. `allow_external_models=False` rejects comp external model
definitions before validation can resolve their sources. Exceeding either
restriction raises `ValueError`. Both options are also accepted by
`validate_sbml`; defaults retain unrestricted reading and composition support.

Files are read and written by libsbml. libsbml cannot open a path with a non-ASCII character on Windows, so such a path is read and written by python and libsbml only parses and serializes the SBML; any path works on every platform. The python fallback reads UTF-8, the encoding SBML requires. The one file libsbml still opens itself is the file of a comp external model definition, see [comp](comp.md#flattening).

## Writing

```python
from sbmlutils.io import write_sbml

write_sbml(doc, filepath="model.xml")
sbml_str = write_sbml(doc, filepath=None)  # returns the SBML as a string
```

`write_sbml` records how the file was created in the notes of the document, and validates the result when asked to. A `.gz`, `.bz2` or `.zip` path is compressed, as libsbml does it.

The parent directory of `filepath` is created if it does not exist, and a write which fails all the same raises an `OSError` naming the path: a caller who asks for a file and gets none must not be told that the model is valid. This is about the file, not about the validation results, which are reported and never block.

## Reading a model definition back

Use `read_sbml` to inspect native elements. Use `sbml_to_model` to edit a Python definition and write it again. The parser reads metadata and CVTerms directly from the SBML elements.

```mermaid
flowchart TD
    F[("SBML input")] -->|read_sbml| D["SBMLDocument"]
    D --> I["Inspect elements"]
    D --> P["Parse supported fields"]
    P --> M["Editable Model"]
    P -.-> L["Preservation diagnostics"]
    M -->|create_model| O[("SBML output")]
    classDef model fill:#ccfbf1,stroke:#0f766e,stroke-width:2px,color:#134e4a
    classDef file fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e
    classDef issue fill:#fef3c7,stroke:#b45309,color:#78350f
    class F,O file
    class M model
    class L issue
```

`sbml_to_model` parses an SBML file into the `Model` object of the [model creation](creation.md), which is the inverse of `create_model`:

```python
from sbmlutils.parser import sbml_to_model

model = sbml_to_model("model.xml")
print(model.species[0].sid)
```

This is how an existing model is brought into a python definition which can be edited, composed or generated from.

## Rust backend

With the [standard installation](performance.md#installation), `sbml_to_model` and `create_model` use Rust automatically for supported Core models, including newly authored definitions. The factory keeps its authoring hints. See [backend selection](performance.md#python-api) for `use_rust()` and `use_python()`. For a small set of changes, `sbmlutils.native.edit_sbml` applies a batch directly to XML and uses [Rust validation](validation.md#rust-validation) on supported Core documents.

With the 0.2.0 build, [decode_document and build_document](rust-coverage.md#editing-a-package-document) expose native package definitions without converting through factory classes.

## Round tripping

`sbml_to_model` and `create_model` compose: a round trip `SBML -> sbml_to_model -> create_model -> SBML` preserves SBML core. A model read from a file can be changed in python and written back without losing what the file had:

```python
from pathlib import Path

from sbmlutils.factory import create_model
from sbmlutils.parser import sbml_to_model

model = sbml_to_model(Path("model.xml"))
model.parameters[0].value = 2.0
create_model(
    model=model, filepath=Path("model_changed.xml"), sbml_level=3, sbml_version=2
)
```

The round trip preserves the unit definitions and every unit reference, the function definitions, compartments, species and parameters, the reactions with their species references, modifiers and kinetic laws with local parameters, the initial assignments, rules, events with their trigger, priority, delay and event assignments, and constraints, and the id, name, metaid, sboTerm, notes and annotations of each of them. An element without math, which SBML allows from L3V2 on, such as a rule, an event assignment, a kinetic law, the trigger, priority or delay of an event, or an event without a trigger, round trips without math. Neither reading a file nor writing the model read from it logs the authoring hints of `create_model`, such as `'name' should be set` or the report that an uncert parameter states nothing about its value: the model has what its file had, and a document which libsbml reads without an error is read here without a word. What the source does not state is what validating it says, see [Validation](validation.md).

The content of the fbc, distrib and comp packages comes along, see [The packages](#the-packages) below. A genome scale model keeps its bounds, its objective and its gene products:

```python
from pathlib import Path

from sbmlutils.factory import create_model
from sbmlutils.parser import sbml_to_model

model = sbml_to_model(Path("e_coli_core.xml"))
print(len(model.gene_products), len(model.objectives), model.strict)  # 137 1 True
create_model(
    model=model, filepath=Path("e_coli_core_out.xml"), sbml_level=3, sbml_version=2
)
```

### Measured coverage

The round trip is tested on the semantic cases of the [SBML test suite](https://github.com/sbmlteam/sbml-test-suite): each case is simulated with roadrunner, round tripped and simulated again, and the two trajectories are compared. The 1690 cases of SBML L3V2 come out as follows:

| Outcome | Cases |
| --- | --- |
| the round trip simulates like the original | 1586 |
| roadrunner does not simulate the original: delay equations (52), fbc (34), solver failures (3) | 89 |
| the original is not deterministic: events with the same or no priority fire at once, in random order | 15 |

All 1,586 comparable cases produce matching trajectories. These include the seven cases with identifiers that shadow MathML constants or symbols, and 118 comp cases for which the test copies referenced models alongside the round trip. Run `scripts/roundtrip_report.py` to reproduce the sweep. The individual cases and reasons are listed in `tests/test_roundtrip.py`.

### The packages

`sbml_to_model` reads the content of the fbc, distrib and comp packages, so it round trips with the rest of the model: flux bounds, objectives, gene products and their associations, charges and chemical formulas, key value pairs and user defined constraints; uncertainties with their parameters and spans, in the order of the document; submodels, ports, replaced elements, deletions, the whole nested `sBaseRef` chain of a reference, model definitions with everything inside them and external model definitions. What each package keeps and what it does not is on its own page: [Flux balance constraints](fbc.md#what-round-trips), [Distributions and uncertainties](distrib.md#what-round-trips) and [Model composition](comp.md#what-round-trips).

Simulation and validation cannot check this: roadrunner refuses to simulate fbc, ignores distrib and flattens comp away, and a document stripped of all three packages validates without an error. The round trip of the packages is therefore checked structurally, with additional simulation checks for comp.

**Attribute by attribute.** The package content of the document read is compared with the package content of the document written, element by element and attribute by attribute, across 157 SBML L3V2 test-suite cases and 101 package fixtures from `sbmlutils.resources`, among them `e_coli_core`, `Recon3D` and the whole-body model `icg_body`. Every construct of every package is preserved in every document which has it, with a single exception: the SBO terms of the `and` and `or` nodes of a gene product association, in two of the files, which the association string has no place for. The comparison reads both documents through libsbml, so what libsbml itself does not read back cannot show up in it, i.e. the key value pairs of a reactant or a product, see [Flux balance constraints](fbc.md#what-round-trips). The only differences accepted as equal are three normalizations which preserve the meaning: a nested group of the same operator in an association written back without the inner parentheses, a `<cn>` of integral value gaining `type="integer"`, and an annotation resource canonicalized to its compact identifiers.org URL.

**By simulating the flattened model.** For comp, the original and the round trip are flattened with `flatten_sbml` and simulated. All 118 of the 123 comp test-suite cases which roadrunner can simulate at all agree, as does `icg_body` with its external model definition; the other five have a delay or a system the solver does not integrate, before the round trip as well as after.

**FBC analysis is separate.** The structural comparison checks that flux bounds, objectives, gene product associations and the other fbc constructs survive the round trip. The tests do not run a flux optimization solver. Applications that need to compare optimization results can read both documents directly with [COBRApy](https://cobrapy.readthedocs.io/).

The SBML test suite has no distrib case at all, so distrib is verified only on the files of this repository, which were written to show what `sbmlutils` can express and therefore test what their authors already believed. The fbc test-suite cases are uniform and carry no gene products, associations, user defined constraints or key value pairs; those come from `e_coli_core`, `Recon3D` and two example files. A nested `sBaseRef` occurs in three cases.

### What is not preserved

- **Edited math is parsed as text.** Parsed formulas behave like strings and retain the original MathML or an owned libSBML syntax tree. Writing an unchanged formula preserves the distinction between an identifier named `pi` and the constant `<pi/>`. Replacing a formula with plain text, including the result of `str(formula)`, parses it again in the target model. Infix text alone can be ambiguous for `pi`, `INF`, `NaN`, `time` and `avogadro`.
- **Package coverage.** The mutable factory omits Groups, Render, Qual, Multi, Spatial and Arrays. The development wheel reads factory-authored Layout geometry, generated labels and reaction curves. Unsupported diagrams use the reference parser and can produce a preservation finding. The [portable document API](rust-coverage.md) supports additional package trees.
- **An external model definition is a reference and stays one.** Its `source`, `modelRef` and `md5` come back unchanged and the file is never opened, so a hierarchical model has to be written next to the files it references, see [Model composition](comp.md#what-round-trips).
- **Annotation URIs are canonicalized.** The annotations are written through pymetadata, which writes a resource in its canonical form: `urn:miriam:pubmed:10659856` becomes `https://identifiers.org/pubmed:10659856`. This is intentional, and idempotent: round tripping the result again writes the same document. A collection which is not in the identifiers.org registry keeps the classic form, `http://identifiers.org/sabiork/1406` becomes `https://identifiers.org/sabiork/1406`. A malformed resource, which has no canonical form, is written exactly as it was read instead, and reported once for its collection, see [Annotations](annotations.md#resources-which-are-written-as-given).
- **Rules are grouped by kind.** A model keeps its assignment rules, rate rules and algebraic rules in a list each, so the round trip writes them in that order rather than in the order of the file. The order of the rules has no meaning in SBML.
- **Notes are wrapped into a body.** Notes which are a sequence of elements such as `<p>` are written inside a `<body>`, an equivalent form. Notes which are a `<body>` or a complete XHTML document rooted at `<html>` are kept as they are.
- **Inherited species units are made explicit.** A species without `substanceUnits` is written with the `substanceUnits` of the model, which it inherits anyway.
- **Model history.** Structured creators and dates survive on models and model definitions. Unstructured creator names and histories on other elements can produce a `model_history` finding. See [editing model history](annotations.md#editing-model-history).
- **FBC associations** use infix strings. The parser reports metadata on individual association nodes that cannot be expressed in the string. If a source objective lacks its required `fbc:type`, the parser reports `defaulted_objective_type` and uses `maximize`.
- **Composition references** can be ambiguous when a metaid matches another element's id. The parser reports replacements it cannot identify unambiguously. It also reports a `substanceConversionFactor` on a submodel, which comp version 1 does not define.

A round trip writes the SBML level and version `create_model` is given, which is L3V1 by default. The coverage above is measured writing L3V2, so only the L3V2 flavour of each test case is a true round trip. Reading an L1 or L2 file and writing L3 is a conversion: the model keeps its meaning, but not the file attribute for attribute.

The level and version decide what the document has a place for at all: a rule, a kinetic law, a trigger, a priority, a delay and a constraint have an `id` and a `name` only from L3V2 on, so writing such a model as L3V1 drops them. What a document cannot hold is reported once per kind of element and attribute, with how many elements it affected, an example and what to do about it:

```
The 'name' of 2 <assignmentRule> element(s) is not written: SBML L3V1 has no such attribute, e.g. 'AssignmentRule(the first rule)'. Write SBML Level 3 Version 2 to keep it.
```

The same is done for the version of a package, which decides whether a key value pair or a user defined constraint can be written at all. An attribute whose *value* libsbml refuses is a different matter and is reported for the element it is on.

## Antimony

[Antimony](io/antimony.md) is a compact text notation which can be read as SBML or a Python model definition, and written from SBML.

## Promoting local parameters

Local parameters of a kinetic law are invisible to most tools. `promote_local_variables` lifts them to the model, with the reaction id as a prefix:

```python
from sbmlutils.io.sbml import promote_local_variables

doc = promote_local_variables(doc, suffix="_promoted")
```

## Downloading from BioModels

`sbmlutils.biomodels` fetches models from [BioModels](https://www.ebi.ac.uk/biomodels/), as SBML or as a COMBINE archive:

```python
from pathlib import Path

from sbmlutils.biomodels import (
    download_biomodel_omex,
    download_biomodel_sbml,
)

# the OMEX archive of a model
download_biomodel_omex("BIOMD0000000012", Path("BIOMD0000000012.omex"))

# the SBML files inside it, written into a directory
paths = download_biomodel_sbml("BIOMD0000000012", Path("models"))
```

## Checking round-trip preservation

A valid written SBML file can omit content from its source. `sbml_to_model`
reports known parser losses in the read-only `Model.preservation_diagnostics`
tuple. `create_model` carries these into
`FactoryResult.preservation_diagnostics`, separately from construction findings
and serialized validation. Merging model definitions retains source findings.

```python
from sbmlutils.parser import sbml_to_model
from sbmlutils.factory import create_model
from sbmlutils.validation import PreservationError

model = sbml_to_model(source, strict_preservation=True)
result = create_model(model, destination, strict_preservation=True)
```

The parser's strict flag rejects a parse with reported losses. The factory's
strict flag rejects a model carrying these findings before constructing or
writing output, preserving an existing destination. In permissive mode, inspect
`preservation_diagnostics` for grouped codes, messages, counts, and examples.
`PreservationError.diagnostics` contains the same immutable findings.

Known losses include unsupported package content, document notes, dropped uncertainties and replacements, FBC association metadata and secondary variables. The native path retains document metaids, SBO terms and application annotations. The reference parser can report additional document and custom XML losses. An empty unsupported package declaration alone does not report a content loss. This check covers known parser omissions and cannot establish structural equivalence. Strict construction (`strict=True`) and final SBML validation (`raise_on_error=True`) remain separate options.
