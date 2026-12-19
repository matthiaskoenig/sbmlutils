# What still needs Python

The [0.2.0 release](https://github.com/matthiaskoenig/sbmlsim-core/releases/tag/sbmlutils-core-v0.2.0) extends the portable `sbmlutils/1` interface with a package-aware decoder and expression parsers. See [installation](performance.md#installation) for the shared bindings included with sbmlsim-core and the standalone wheel.

## Choosing an API

For a browser or native application, use the same Rust engine through WebAssembly or the Rust library. For Python callers, the following operations have different preservation guarantees.

| Goal | API | Behavior |
| --- | --- | --- |
| Display fields or counts | `native.inspect_sbml` | Returns a view of the document. Always keep the XML for subsequent edits. |
| Change selected values or names | `native.edit_sbml` | Retains the XML outside the edited spans and checks supported Core edits with Rust by default. |
| Edit definitions including packages | `native.decode_document` and `native.build_document` | Returns editable dictionaries with nested package content, metadata and MathML. The build validates by default. Unsupported structures raise errors. |
| Work with mutable factory classes | `parser.sbml_to_model` and `factory.create_model` | Eligible Core reads, new model writes, reaction equations and unit expressions use [Rust by default](performance.md#python-api). Package objects and strict construction still use Python and libSBML. |
| Screen a model during editing | `io.validate_sbml` | Returns a partial result for supported Core inputs. With configurable wheels, `ValidationOptions.full()` also runs native checks on supported packages. Use `ValidationOptions.specification()` for additional Level 3 rules on a capable wheel. Select `backend="libsbml"` for [reference validation](validation.md). |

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
| Package models | Structured comp definitions, ports, replacements and deletions, FBC bounds, objectives and gene associations, distrib uncertainties and groups | [Factory objects](api/factory.md), conversion between FBC versions, file-based [hierarchy merging](api/manipulation.merge.md), layout glyphs and curves |
| Metadata | Names, meta IDs, SBO terms, CV term generation, preservation of notes and annotations on elements, lists and unit factors | [Annotation tables](annotations.md), identifiers.org normalization and registry checks, creator and history helpers, Markdown conversion |
| Expressions | `parse_equation`, `parse_unit` and `formula_mathml`, with model and reaction scope in the builder | Full Pint registry, custom conversions, reaction string formatting, implicit parameters and rules, libSBML syntax trees for parsed formulas |
| Validation | Partial structural, mathematical, unit, SBO and package checks, including hierarchical documents with supplied dependencies | [Construction diagnostics](validation.md#while-the-model-is-created), [preservation checks](io.md#checking-round-trip-preservation) and full libSBML consistency checks |
| I/O and exports | In-memory documents, typed Rust operations, CLI and WebAssembly. The simulator also supplies composition flattening and the ODE system. | [Compressed files](io.md), mutable libSBML documents, local parameter promotion, [BioModels and OMEX](api/biomodels.md), [Antimony](io.md#antimony), output paths and SBML4Humans reports |

## Reproducing the package checks

With the 0.2 wheel installed, run `pytest -q -x --tb=short tests/test_native_documents.py`. The structural sweep compares libSBML's view of each source and rebuilt document as well as both portable definitions. All 157 Level 3 Version 2 package cases and 101 project fixtures passed. This checks the [package attributes covered by the structural comparison](io.md#the-packages). It does not certify complete schema support or byte-for-byte reconstruction.
