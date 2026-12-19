# What still needs Python

The [0.2.0 release](https://github.com/matthiaskoenig/sbmlsim-core/releases/tag/sbmlutils-core-v0.2.0) extends the portable `sbmlutils/1` interface with a package-aware decoder and expression parsers. See [installation](performance.md#installation) for the shared bindings included with sbmlsim-core and the standalone wheel.

The sections below describe the development build. Install a matching local wheel following the [build instructions](performance.md#building-locally) to try the new operations. Existing released providers retain compatible fallbacks for automatic factory operations.

## Choosing an API

For a browser or native application, use the same Rust engine through WebAssembly or the Rust library. For Python callers, the following operations have different preservation guarantees.

| Goal | API | Behavior |
| --- | --- | --- |
| Display fields or counts | `native.inspect_sbml` | Returns a view of the document. Always keep the XML for subsequent edits. |
| Change selected values or names | `native.edit_sbml` | Retains the XML outside the edited spans and checks supported Core edits with Rust by default. |
| Edit definitions including packages | `native.decode_document` and `native.build_document` | Returns editable dictionaries with nested package content, metadata and MathML. The build validates by default. Unsupported structures raise errors. |
| Work with mutable factory classes | `parser.sbml_to_model` and `factory.create_model` | Eligible Core reads, new model writes, reaction equations and unit expressions use [Rust by default](performance.md#python-api). Python adapts comp, FBC v2/v3 and distrib objects to the same Rust document format. Strict construction and unsupported objects still use libSBML. |
| Combine plain Core definitions or XML | `native.merge_documents` | Combines definitions in order and validates the result by default. Keep `Model.merge_definitions` for mutable factory inputs. |
| Flatten an in-memory hierarchy | `native.flatten_sbml_rust` | Resolves only supplied XML sources and removes ports. Formula and RDF rewrites can differ from libSBML. For conversion of files and mutable documents use the [comp helpers](api/factory.md). |
| Promote local parameters | `parser.sbml_to_model(source, promote=True)` | Rust rewrites kinetic laws within their reaction scope. Packages, collisions and unsupported scopes use the reference converter. |
| Screen a model during editing | `io.validate_sbml` | Returns a partial result for supported Core inputs. With configurable wheels, `ValidationOptions.full()` also runs native checks on supported packages. Use `ValidationOptions.specification()` for additional Level 3 rules on a capable wheel. Select `backend="libsbml"` for [reference validation](validation.md). |

## Working without libSBML

The standalone wheel exposes `sbmlutils_core` directly. The `sbmlutils.native` module also supports inspecting, decoding, merging, building, editing, flattening and screening XML without importing libSBML. Pass `validate=False` on operations that normally run high-level validation and call `native.validate_sbml_rust(xml)` for the raw Rust report. Inspect findings and truncation before accepting a document. The high-level distribution still depends on python-libsbml for factory objects, reference checks and formatted validation results.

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
| Package models | Structured comp definitions, ports, replacements and deletions, FBC bounds, objectives and gene associations, distrib uncertainties and Groups. The portable tree can also carry Qual, Multi, Spatial, Layout, Render and Extended Math content. | [Factory objects](api/factory.md), conversion between FBC versions, file-based [hierarchy merging](api/manipulation.merge.md), layout glyphs and curves |
| Metadata | Names, meta IDs, SBO terms, flat biological and model CV term extraction and generation, preservation of notes and annotations on elements, lists and unit factors | [Annotation tables](annotations.md), identifiers.org normalization and registry checks, creator and history helpers, Markdown conversion |
| Expressions | `parse_equation`, `parse_unit`, `format_unit`, `mathml_formula` and `formula_mathml`, with model and reaction scope in the builder | Full Pint registry, custom conversions, reaction string formatting, implicit parameters and rules, libSBML syntax trees on demand for compatibility writes |
| Validation | Partial structural, mathematical, unit, SBO and package checks, including hierarchical documents with supplied dependencies | [Construction diagnostics](validation.md#while-the-model-is-created), [preservation checks](io.md#checking-round-trip-preservation) and full libSBML consistency checks |
| I/O and exports | In-memory documents, parameter promotion, bounded composition flattening, CLI and WebAssembly. The simulator supplies the ODE system. | [Compressed files](io.md), mutable libSBML documents, [BioModels and OMEX](api/biomodels.md), [Antimony](io.md#antimony), output paths and SBML4Humans reports |

## Reproducing the package checks

With the 0.2 wheel installed, run `pytest -q -x --tb=short tests/test_native_documents.py`. The structural sweep compares libSBML's view of each source and rebuilt document as well as both portable definitions. All 157 Level 3 Version 2 package cases and 101 project fixtures passed. This checks the [package attributes covered by the structural comparison](io.md#the-packages). It does not certify complete schema support or byte-for-byte reconstruction.

The development wheel also runs `test_level_three_definitions`. All 3,303 Level 3 semantic documents decoded, rebuilt and decoded to the same structured definition. The separate mutable factory path read and rebuilt 3,238 of those through Rust. The other 65 contained mixed annotations or history and used the compatibility path. The portable tree retains raw annotation fragments. Use it when the factory cannot express the source metadata.
