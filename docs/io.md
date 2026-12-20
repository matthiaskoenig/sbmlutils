# Reading and writing

Use [`open_document`](rust-coverage.md#reusing-a-parsed-document) for an immutable Level 3 snapshot. The [optional libSBML extra](installation.md#extras) provides `read_sbml` and `write_sbml` for direct access to a mutable libSBML document. To edit the model as a Python definition, use [`sbml_to_model` and `create_model`](#reading-a-model-definition-back). Before overwriting a source file, [check what the parser can preserve](#checking-round-trip-preservation).

## Convert legacy models to Level 3

**Use SBML Level 3 as your working format.** Convert each Level 1 or Level 2 input before editing, merging or exporting models. Keep the original files unchanged. If a model is already Level 3, you can work with it directly.

Install the [libSBML extra](installation.md#extras) for this one-time conversion. `read_sbml` preserves the input level. Check `doc.getLevel()` and `doc.getVersion()` separately. For example, Level 2 Version 3 still needs conversion. The example below targets Level 3 Version 2 (L3V2). Use `(3, 1)` if a downstream tool requires L3V1.

```python
from pathlib import Path

from sbmlutils.io import read_sbml, write_sbml
from sbmlutils.validation import ValidationOptions

source = Path("legacy.xml")
doc = read_sbml(source)
if doc.getModel() is None:
    raise ValueError(f"No model in {source}")

if doc.getLevel() < 3:
    if not doc.setLevelAndVersion(3, 2, strict=True):
        raise ValueError(doc.getErrorLog().toString())

    xml = write_sbml(
        doc,
        validation_options=ValidationOptions(backend="libsbml"),
        raise_on_error=True,
    )
    with source.with_suffix(".l3.xml").open("x", encoding="utf-8") as output:
        output.write(xml)
```

libSBML converts the document in memory. The example [validates](validation.md) the serialized XML before creating `legacy.l3.xml` and refuses to overwrite an existing file. If conversion or validation fails, review the diagnostics and correct the model in a separate copy. For example, missing unit declarations can prevent validation even when conversion succeeds.

Before using the converted model, compare its initial values, units and reaction rates with the original. If you have reference simulation results, run the same experiment on the Level 3 copy and compare the trajectories. When writing a factory model, [choose the same target version](#choosing-the-target-version) to preserve version-specific attributes.

## Reading

```python
from sbmlutils.io import read_sbml

doc = read_sbml("model.xml")  # a path
doc = read_sbml(sbml_str)  # an SBML string
```

`read_sbml` returns a libSBML `SBMLDocument`. If the file cannot be opened or the XML is malformed, it raises `ValueError` with the libSBML errors. A readable document can still lack a model. Check `doc.getModel()` before accessing its elements.

By default, the reader logs any errors in the returned document. Pass `validate=True` to include them in the [validation report](validation.md#the-report) instead.

```python
from sbmlutils.validation import ValidationOptions

doc = read_sbml(
    "model.xml",
    validate=True,
    validation_options=ValidationOptions(units_consistency=False),
)
```

### Paths, strings and compressed files

`read_sbml` decompresses `.gz`, `.bz2` and `.zip` files automatically. A `Path` always names a file. For strings, existing filenames take precedence. Otherwise, a leading `<` after whitespace identifies XML, including namespace-prefixed SBML.

### Limiting uploaded files

For untrusted input, you can limit the decompressed size and reject references to external models.

```python
doc = read_sbml(
    "uploaded.xml.gz",
    max_bytes=50 * 1024 * 1024,
    allow_external_models=False,
)
```

`max_bytes` caps the decompressed input before parsing. It counts UTF-8 bytes for strings and uses a bounded Python stream for files. `allow_external_models=False` rejects comp external model definitions before validation can resolve them. Violating either restriction raises `ValueError`.

`validate_sbml` accepts the same options. By default, both functions allow external models and impose no size limit.

### Windows paths

For non-ASCII paths on Windows, Python handles file access using UTF-8 and libSBML parses or serializes the XML. libSBML still opens [external comp models](comp.md#flattening) itself.

## Writing

```python
from sbmlutils.io import write_sbml

write_sbml(doc, filepath="model.xml")
sbml_str = write_sbml(doc, filepath=None)  # returns the SBML as a string
```

`write_sbml` records how it created the file in the document notes. Choose a `.gz`, `.bz2` or `.zip` extension to compress the output.

The writer creates missing parent directories. If it cannot write the file, it raises `OSError` with the path. Pass `validate=True` to report validation problems. These findings do not block the write.

## Reading a model definition back

`sbml_to_model` reads an SBML file into a [factory `Model`](creation.md), including metadata and CVTerms from the SBML elements. You can then edit the definition, combine it with others or write it with `create_model`.

```python
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import EXAMPLES_DIR

model = sbml_to_model(EXAMPLES_DIR / "annotation.xml")
print(model.species.e__gal.sid)
assert model["e__gal"] is model.species.e__gal
```

## Rust backend

With the [standard installation](performance.md#installation), `sbml_to_model` and `create_model` use Rust automatically for supported Core models, including newly authored definitions. The factory keeps its authoring hints. See [backend selection](performance.md#python-api) for `use_rust()` and `use_python()`. For a small set of changes, `sbmlutils.native.edit_document` applies a batch directly to XML and uses [Rust validation](validation.md#rust-validation) on supported Core documents.

The [native API](api/native.md) accepts paths, XML strings and open Rust documents. The functions [decode_document and build_document](rust-coverage.md#editing-a-package-document) expose native package definitions without converting through factory classes.

## Round tripping

This example selects the `x_cell` parameter by SId and writes a new file. It explicitly requests SBML Level 3 Version 2 (L3V2) to keep attributes introduced in that version.

```python
from pathlib import Path

from sbmlutils.factory import create_model
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import EXAMPLES_DIR

model = sbml_to_model(EXAMPLES_DIR / "annotation.xml")
model.parameter.x_cell.value = 2.0
create_model(
    model=model, filepath=Path("model_changed.xml"), sbml_level=3, sbml_version=2
)
```

The factory preserves Core units and unit references, functions, compartments, species, parameters, initial assignments, rules and constraints. Reactions retain their species references, modifiers, kinetic laws and local parameters. Events retain their triggers, priorities, delays and assignments. The factory also keeps element metadata such as `id`, `name`, `metaid`, `sboTerm`, notes and annotations where the target version supports them.

Lists can have metadata of their own. For example, `model.list_metadata["listOfParameters"]` holds the fields of the parameter list, including any distrib uncertainties attached to it. Package lists use qualified names such as `model.list_metadata["fbc:listOfGeneProducts"]` or `parameter.list_metadata["distrib:listOfUncertainties"]`. In Level 3 Version 2, the Rust reader also records explicit empty lists so that the writer can distinguish them from missing lists.

Nested lists stay with their owners when you reorder them. Look for reactant list fields on `reaction.list_metadata["listOfReactants"]` and local parameter list fields on `reaction.formula.list_metadata["listOfLocalParameters"]`.

When you pass a Level 2 document to `sbml_to_model`, libSBML converts it to Level 3 before the factory reads it. Parameters declared inside a kinetic law stay local even when a global parameter has the same ID. A missing Level 2 coefficient becomes an explicit one. A `stoichiometryMath` expression becomes an assignment rule targeting the species reference. The converter keeps an existing reference ID or assigns an unused one. Use `read_sbml` if you need to edit a document at its original level.

L3V2 allows some elements to omit math. For example, an event can lack a trigger, and a rule or kinetic law can lack a formula. The factory leaves those fields empty. It suppresses authoring hints such as `'name' should be set` for parsed models. Use [validation](validation.md) to check the source.

The factory also preserves [package content](#the-packages). For example, this genome-scale model keeps its flux bounds, objective and gene products.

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

For each L3V2 semantic case in the [SBML test suite](https://github.com/sbmlteam/sbml-test-suite), the tests use RoadRunner to compare the original and rewritten trajectories.

| Outcome | Cases |
| --- | --- |
| Matching trajectories | 1,586 |
| RoadRunner cannot simulate the original due to delay equations (52), fbc (34) or solver failures (3) | 89 |
| Simultaneous events with equal or missing priorities fire in random order | 15 |

All 1,586 comparable cases produce matching trajectories. These include the seven cases with identifiers that shadow MathML constants or symbols, and 118 comp cases for which the test copies referenced models alongside the round trip. Run `scripts/roundtrip_report.py` to reproduce the sweep. The individual cases and reasons are listed in `tests/test_roundtrip.py`.

### The packages

| Package | Content checked |
| --- | --- |
| [Flux balance constraints](fbc.md#what-round-trips) | Flux bounds, objectives, gene products and associations, charges, chemical formulas, key-value pairs and user-defined constraints |
| [Distributions and uncertainties](distrib.md#what-round-trips) | Uncertainties, parameters and spans in document order |
| [Model composition](comp.md#what-round-trips) | Submodels, ports, replacements, deletions, nested `sBaseRef` chains, embedded model definitions and external references |

A file can still validate after losing an entire package. RoadRunner also ignores distrib, flattens comp and cannot simulate fbc. The tests therefore compare package elements and attributes directly.

**Structural checks** cover 157 L3V2 test-suite cases and 101 repository fixtures, including `e_coli_core`, `Recon3D` and `icg_body`. Two files lose SBO terms on `and` and `or` nodes because the gene association string cannot represent them. The comparison uses libSBML for both files, so it cannot detect content libSBML skips, such as [key-value pairs on reactants or products](fbc.md#what-round-trips).

The comparison accepts three equivalent forms. It ignores redundant parentheses around repeated association operators, accepts `type="integer"` on integral `<cn>` values and treats canonical identifiers.org URLs as equivalent to the original resources.

**Flattened comp simulations** agree in all 118 of the 123 cases that RoadRunner can simulate, plus `icg_body` with its external model. The other five cases have delays or solver failures in both versions.

**FBC analysis is separate.** The structural comparison checks that flux bounds, objectives, gene product associations and the other fbc constructs survive the round trip. The tests do not run a flux optimization solver. Applications that need to compare optimization results can read both documents directly with [COBRApy](https://cobrapy.readthedocs.io/).

**Coverage limits** depend on the fixtures. The SBML test suite has no distrib cases, so those checks rely on repository examples. Gene products, associations, user-defined constraints and key-value pairs come from `e_coli_core`, `Recon3D` and two example files. Only three cases exercise nested `sBaseRef` references.

### What is not preserved

- **Unsupported lists.** Fields on a list that has no counterpart in the output, such as the Level 2 `listOfSpeciesTypes`, produce a `list_metadata` finding. Use `strict_preservation=True` to stop before losing these fields.
- **Edited math is parsed as text.** Parsed formulas behave like strings and retain the original MathML or an owned libSBML syntax tree. Writing an unchanged formula preserves the distinction between an identifier named `pi` and the constant `<pi/>`. Replacing a formula with plain text, including the result of `str(formula)`, parses it again in the target model. Infix text alone can be ambiguous for `pi`, `INF`, `NaN`, `time` and `avogadro`.
- **Package coverage.** The mutable factory omits Groups, Render, Qual, Multi, Spatial and Arrays. The Rust engine reads factory-authored Layout geometry, generated labels and reaction curves. Unsupported diagrams use the reference parser and can produce a preservation finding. The [portable document API](rust-coverage.md) supports additional package trees.
- **External models stay external.** The factory keeps `source`, `modelRef` and `md5` without opening the referenced file. [Preserve relative paths](comp.md#what-round-trips) when moving the output.
- **Annotation URIs can change.** pymetadata converts `urn:miriam:pubmed:10659856` to `https://identifiers.org/pubmed:10659856`. Subsequent writes keep the same URI. Unregistered collections retain the older format, for example `https://identifiers.org/sabiork/1406`. The writer keeps [malformed resources](annotations.md#resources-which-are-written-as-given) unchanged and reports them once per collection.
- **Rule order can change.** The factory groups assignment, rate and algebraic rules in that order. SBML gives no meaning to the order.
- **Notes can gain a `<body>` wrapper.** The writer wraps fragments such as `<p>` and keeps existing `<body>` or `<html>` roots.
- **Inherited species units are made explicit.** A species without `substanceUnits` is written with the `substanceUnits` of the model, which it inherits anyway.
- **Model history.** Structured creators and dates survive on models and model definitions. Unstructured creator names and histories on other elements can produce a `model_history` finding. See [editing model history](annotations.md#editing-model-history).
- **FBC associations** use infix strings. The parser reports metadata on individual association nodes that cannot be expressed in the string. If a source objective lacks its required `fbc:type`, the parser reports `defaulted_objective_type` and uses `maximize`.
- **Composition references** can be ambiguous when a metaid matches another element's id. The parser reports replacements it cannot identify unambiguously. It also reports a `substanceConversionFactor` on a submodel, which comp version 1 does not define.

### Choosing the target version

`create_model` defaults to L3V1. The tests above write L3V2. Writing a Level 1 or 2 model as Level 3 converts it, so individual attributes can change.

Choose L3V2 to keep `id` and `name` on rules, kinetic laws, triggers, priorities, delays and constraints. When the target version cannot store an attribute, the factory reports the count, an example and a suggested fix once per element kind and attribute.

```
The 'name' of 2 <assignmentRule> element(s) is not written: SBML L3V1 has no such attribute, e.g. 'AssignmentRule(the first rule)'. Write SBML Level 3 Version 2 to keep it.
```

Package versions also determine whether the writer can include key-value pairs or user-defined constraints. If libSBML rejects a particular value, the writer identifies the affected element.

## Antimony

[Antimony](io/antimony.md) is a compact text notation available with the [Antimony extra](installation.md#extras). It can be read as SBML or a Python model definition, and written from SBML.

## Promoting local parameters

To expose local kinetic law parameters to tools that only see model parameters, use `promote_local_variables`. It prefixes each parameter with its reaction ID.

```python
from sbmlutils.io.sbml import promote_local_variables

doc = promote_local_variables(doc, suffix="_promoted")
```

## Downloading from BioModels

Use `sbmlutils.biomodels` to download a [BioModels](https://www.ebi.ac.uk/biomodels/) entry as a COMBINE archive or extract its SBML files.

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

A valid file can still lose information. Set `strict_preservation=True` to stop when the parser detects a known loss. The example checks both when reading the source and before writing the destination.

```python
from sbmlutils.parser import sbml_to_model
from sbmlutils.factory import create_model
from sbmlutils.validation import PreservationError

model = sbml_to_model(source, strict_preservation=True)
result = create_model(model, destination, strict_preservation=True)
```

`sbml_to_model` raises `PreservationError` if it detects losses in strict mode. `create_model` checks for existing findings before construction, so a failed preservation check leaves an existing destination untouched. The exception's `diagnostics` attribute contains the findings.

In permissive mode, inspect `model.preservation_diagnostics` or `result.preservation_diagnostics`. Each read-only tuple groups findings by code with messages, counts and examples. Merging definitions retains the original findings.

Known losses include unsupported package content, document notes, dropped uncertainties and replacements, FBC association metadata and secondary variables. An empty package declaration alone does not count as lost content. The native path keeps document metaids, SBO terms and application annotations. The reference parser can report additional document and custom XML losses.

An empty tuple cannot guarantee structural equivalence. Use `strict=True` for construction errors and `raise_on_error=True` for final SBML validation.
