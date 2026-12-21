# What still needs Python

The [0.5.0 release](https://github.com/matthiaskoenig/sbmlsim-core/releases/tag/sbmlutils-core-v0.5.0) adds document-wide annotation extraction to the shared Rust reader. It supports the document root, core elements and package elements, including SBML-qual. See [installation](performance.md#installation) for the shared bindings included with sbmlsim-core and the standalone wheel.

The standard sbmlutils 0.31.0 installation includes these operations through sbmlsim-core 0.102.0. See the [build instructions](performance.md#building-locally) to test a local wheel.

## Choosing an API

See the [native API reference](api/native.md) for accepted inputs and return types.

For a browser or native application, use the same Rust engine through WebAssembly or the Rust library. For Python callers, the following operations have different preservation guarantees.

| Goal | API | Behavior |
| --- | --- | --- |
| Display fields or counts | `native.inspect_document` | Returns a view of the document. Always keep the XML for subsequent edits. |
| Reuse one parsed tree | [`native.open_document`](#reusing-a-parsed-document) | Use the same tree to validate, edit, decode and flatten an immutable snapshot. |
| Change selected values or names | `native.edit_document` | Retains the XML outside the edited spans and checks supported Core edits with Rust by default. |
| Edit definitions including packages | `native.decode_document` and `native.build_document` | Returns editable dictionaries with nested package content, metadata and MathML. The build validates by default. Unsupported structures raise errors. |
| Work with mutable factory classes | `parser.sbml_to_model` and `factory.create_model` | Eligible Core and package models use [Rust by default](performance.md#python-api). The factory adapts comp, FBC, distrib and supported Layout objects. Strict construction uses Rust where the same diagnostics can be guaranteed. |
| Combine plain Core definitions or XML | `native.merge_documents` | Combines definitions in order and validates the result by default. Keep `Model.merge_definitions` for mutable factory inputs. |
| Flatten an in-memory hierarchy | `native.flatten_document` | Resolves only supplied dependencies and removes ports. Formula and RDF rewrites can differ from libSBML. For conversion of files and mutable documents use the [comp helpers](api/factory.md). |
| Promote local parameters | `parser.sbml_to_model(source, promote=True)` | Rust rewrites kinetic laws within their reaction scope. Packages, collisions and unsupported scopes use the reference converter. |
| Validate a model | `io.validate_sbml` | Rust checks supported Level 3 Core and package models, including local comp dependencies. See [what Rust checks](validation.md#what-rust-checks) for the differences between the published wheel and a local build. Inspect `result.skipped_checks` for coverage limits. |

## Checking which engine ran

When you read a file with `sbml_to_model`, inspect `model.reader_backend` and `model.reader_fallbacks`. A new Python definition has no reader. A merge of definitions read by different engines reports `"mixed"`. The result of `create_model` records `writer_backend` and `writer_fallbacks` for that write. The validator reports its own [backend and coverage](validation.md#validating-a-file).

Use `with use_rust(allow_fallback=False):` to raise `ValueError` when reading, writing or validating would require an automatic fallback. An explicit `ValidationOptions.reference()` still runs libSBML.

```python
from pathlib import Path

from sbmlutils.factory import create_model
from sbmlutils.native import use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import GALACTOSE_TISSUE_SBML

with use_rust(allow_fallback=False):
    model = sbml_to_model(GALACTOSE_TISSUE_SBML)
    result = create_model(model, Path("copy.xml"), sbml_version=1)
print(model.reader_backend, result.writer_backend)
```

## Working without libSBML

The standalone wheel exposes `sbmlutils_core` directly. The `sbmlutils.native` module also supports inspecting, decoding, merging, building, editing, flattening and screening XML without importing libSBML. Pass `validate=False` on operations that normally run high-level validation and call `native.validate_document(xml)` for the raw Rust report. Inspect findings and truncation before accepting a document. Factory objects, Rich plots and formatted validation reports also work without libSBML. Install the [libSBML extra](installation.md#extras) for reference checks, legacy conversion or compatibility paths.

## Reusing a parsed document

For Level 2 Versions 1 through 5, use `doc = native.open_document(xml)` to retain the original XML in `doc.xml` and inspect model fields with `native.inspect_document(doc)`. This read-only support requires the shared sbmlsim-core bindings.

For Level 3, keep a snapshot if you validate several times or only need to change a few values. The standard installation includes this API. With older wheels, the existing string and file APIs still work and `open_document` raises `ImportError`.

```python
from sbmlutils.native import open_document
from sbmlutils.parser import sbml_to_model

source = open_document("network.xml")
edited = source.edit([{"op": "set_parameter", "id": "k", "value": 2.5}])
report = edited.validate()
model = sbml_to_model(edited)
```

This example assumes the model has a global parameter called `k`. An edit returns a new snapshot. The source file and the original snapshot stay unchanged. Use `edited.xml` for the resulting text or `edited.decode()` for a fresh dictionary. Mutating the dictionary or the Python factory model has no effect on the snapshot.

The snapshot keeps the XML and its parsed tree in memory until you release it. Validation uses the Rust specification profile by default. For external comp references, pass a mapping of relative source names to XML strings to `validate(sources=...)` or `flatten(sources=...)`. A snapshot does not retain the input directory. Use `validate_sbml(path)` for normal file resolution and the high-level validation result.

## Editing a package document

```python
from sbmlutils.native import build_document, decode_document

model = decode_document("network.xml")
reaction = next(r for r in model["reactions"] if r["id"] == "uptake")
reaction["extensions"]["attributes"]["fbc:upperFluxBound"] = "new_bound"
xml = build_document(model)
```

This example assumes an FBC model with an existing parameter called `new_bound`. The source stays untouched. For external comp references, build with `validate=False` and validate the files in their intended location. The in-memory API does not retrieve external files.

The `packages` map records versions. Package elements have a qualified `tag`, string `attributes` and ordered `children`. Model definitions are under `document.extensions.children`. Submodels belong to the main model's `extensions.children`. Keep raw `notes` and `annotation` fragments to preserve XHTML, creators, history, RDF and application XML. New CV terms take a `meta_id` and `extensions.cv_terms` with qualifier and resource lists. If you change a meta ID, update references to that ID as well. Rebuilding can change whitespace, prefixes and numeric spellings.

The portable wheel uses `decode_document` and `build` directly. Its original `decode` method still rejects package or annotation content, protecting older Core-only consumers from silent loss. JavaScript exposes the extended decoder as `decodeDocument`.

## Remaining differences

| Workflow | Available in Rust | Python and host responsibilities |
| --- | --- | --- |
| Package models | Structured comp definitions, replacements, FBC bounds and objectives, plain FBC v1 bound conversion, distrib uncertainties, Groups and Layout geometry. The portable tree also carries Qual, Multi, Spatial, Render and Extended Math. | [Factory objects](api/factory.md), unsupported FBC conversions, file-based [hierarchy merging](api/manipulation.merge.md) and custom layout curves |
| Metadata | Structured model history, CV terms, FBC key-value pairs, opaque annotation XML and notes on elements, lists and unit factors | [Annotation table](annotations.md) loading and pattern matching, identifiers.org normalization, registry checks, creator objects, automatic timestamps and Markdown conversion |
| Expressions | `parse_equation`, `parse_unit`, `format_unit`, `mathml_formula` and `formula_mathml`, with model and reaction scope in the builder | Full Pint registry, custom conversions, reaction string formatting, implicit parameters and rules, libSBML syntax trees on demand for compatibility writes |
| Validation | Partial structural, mathematical, unit, SBO and package checks, including hierarchical documents with supplied dependencies | [Construction diagnostics](validation.md#while-the-model-is-created), [preservation checks](io.md#checking-round-trip-preservation) and full libSBML consistency checks |
| I/O and exports | In-memory documents, parameter promotion, bounded composition flattening, CLI and WebAssembly. The simulator supplies the ODE system. | [Compressed files](io.md), mutable libSBML documents, [BioModels and OMEX](api/biomodels.md), [Antimony](io.md#antimony), output paths and SBML4Humans reports |

## Reproducing the package checks

With the current wheel installed, run `pytest -q -x --tb=short tests/test_native_documents.py`. The structural sweep compares libSBML's view of each source and rebuilt document as well as both portable definitions. All 157 Level 3 Version 2 package cases and 101 project fixtures passed. This checks the [package attributes covered by the structural comparison](io.md#the-packages). It does not certify complete schema support or byte-for-byte reconstruction.

With the Rust engine, `test_level_three_definitions` checks identical portable trees after decoding, rebuilding and decoding each of 3,303 Level 3 semantic documents. `test_level_three_factory_coverage` also exercises all 3,303 through the mutable factory adapters and checks for fallback. The factory can normalize the output, including FBC version conversion. The structural and simulation tests check the results independently.
