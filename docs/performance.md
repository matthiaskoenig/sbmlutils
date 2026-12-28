# Profiling and the Rust core

## Reproducing the measurements

Run these commands from an installed checkout on the same host and with the same dependencies. The first uses synthetic documents in fresh processes. The second isolates native calls on fresh copies of the Galactose tissue model, excluding file I/O. Use a trusted local file for the optional model argument.

```bash
python scripts/performance_report.py --size 10000
python scripts/profile_validation.py --repeat 3
python scripts/profile_validation.py --case full
```

The native probes overlap. In particular, `populateListFormulaUnitsData` measures derived-unit work separately. Do not add its time to the consistency checks. The `without-units` probe changes coverage. Use full validation on the final serialized file, including its original location for relative comp references.

## SId lookup

Run `python scripts/performance_report.py --case sid_lookup --size 10000` to measure the first lookup and the average time per subsequent lookup across all parameter IDs. The report separates `model[sid]` from `parameters[sid]` on a collection already held in a local variable.

[Model collections](creation.md#look-up-elements-by-sid) build hash indexes lazily. Indexing takes time and memory proportional to the number of elements. Each subsequent model lookup checks a fixed number of collections for ambiguity. When the type is known, looking up the SId in one collection avoids those extra checks.

## Matching annotation rows

For a single target, use an anchored ID such as `^S42$`. The annotator looks it up in the index for the requested element type. A prefix such as `^S` still checks every ID. If many species need the same charge, a single broad pattern works well.

Run `python scripts/performance_report.py --case annotate_exact --size 4000` to time one exact charge row per species. The script checks the assigned charges after timing. With Python 3.14.10 and libSBML 5.22.0, the median for 4,000 rows fell from 1,224 ms to 14.9 ms over three warm runs. This measures applying parsed rows to a document. Spreadsheet loading is separate.

## Python round trip

The benchmark reads the bundled Galactose tissue model, sets the first parameter value to `2.0`, and calls `create_model` with Level 3 Version 1 and full validation. Each column gives medians from five fresh processes, alternating revisions on Linux x86-64 with Python 3.14.10 and libSBML 5.22.0. Both `OPENBLAS_NUM_THREADS` and `OMP_NUM_THREADS` were 1. Timings start after loading the console. Different hosts and workloads can give different results.

| Measurement | Before (`e1525bce`) | With the five changes |
| --- | ---: | ---: |
| Factory and parser imports | 365 ms | 191 ms |
| Read and convert to factory objects | 372 ms | 299 ms |
| Build the native document | 156 ms | 94 ms |
| Full consistency checks | 3,583 ms | 3,608 ms |
| Total wall time including serialization and reloading | 4,823 ms | 4,513 ms |
| Peak resident memory | 320 MiB | 274 MiB |

Startup defers Pint until an expression, formatting operation or explicit registry import needs it. Parsing skips disabled packages and retains owned math trees, which cost memory while the model is live. Writing skips the rule index when there are no rules or initial assignments and releases the constructed tree before validating the file. The tissue model has rules, so it still uses the index. Full validation remains the largest cost.

## An upstream libSBML optimization

The tissue model (`Galactose_v128_Nc20_dilution.xml`) has 1,804 parameters, 1,500 rules and 1,212 reactions. In a native CPU profile of strict consistency checking, 600 of 1,142 samples passed through `SBMLTransforms::getComponentValuesForModel` under `UnitFormulaFormatter::getUnitDefinitionFromPower`. Of those, 505 passed through `ListOfRules::get` via `SBMLTransforms::shouldUseInitialValue`.

An isolated C++ experiment intercepted calls to `SBMLTransforms::shouldUseInitialValue` and reused initial-value decisions for a single immutable model during one check. The key was the model, identifier and L3V2 flag. Of 839,400 calls, 836,801 repeated a previous lookup. Both arms used the same instrumentation, with three alternating fresh processes per arm. Both reported zero diagnostics.

| Median CPU time | Original lookups | Reused decisions |
| --- | ---: | ---: |
| Strict consistency | 2.958 s | 1.457 s |
| Internal and strict consistency | 3.154 s | 1.651 s |

This experiment measures the opportunity on one valid model. The shipped code uses stock libSBML. The profiler measures a local build and does not install or activate the experimental change.

For an upstream implementation, build the rule-variable index once when a validation pass first needs it. In `SBMLTransforms.cpp`, resolve initial values against that index while preserving the original first-match behavior on invalid duplicate rules. Check whether the formatter can also share the component values for repeated powers when the evaluation context is identical. Own the data in the validation pass. Keep model definitions, flattened comp documents and concurrent calls separate, and discard the data when validation ends.

Compare ordered error IDs, severity, package, location and messages across builds. Include missing and inconsistent units, doubles and symbolic exponents, rules and initial assignments, model edits between calls, invalid duplicates and comp flattening. Check memory on small models where an index may cost more than a scan.

## Using the Rust backend

See [What still needs Python](rust-coverage.md) for the capabilities and limits of [sbmlutils-core 0.5.0](https://github.com/matthiaskoenig/sbmlsim-core/releases/tag/sbmlutils-core-v0.5.0).

The implementation for [issue 529](https://github.com/matthiaskoenig/sbmlutils/issues/529) has three layers. The `sbmlsim-utils` crate in sbmlsim-core owns Core authoring, decoding, definition merging, document inspection, batch editing and partial validation. The sbmlutils-core workspace provides the Rust facade, Python wheel, CLI and JavaScript/WebAssembly module. The sbmlutils package keeps the mutable Python definitions, formula handling, preservation diagnostics, package support, file I/O and libSBML validation.

### Installation

Install the high-level Python API and the Rust engine together.

```bash
python -m pip install sbmlutils
```

For sbmlutils 0.31.0, pip installs the authoring engine through sbmlsim-core 0.102.0 or later. Its wheels include `sbmlsim_core.sbml` on Linux, macOS and Windows. No Rust compiler or separate GitHub download is needed. To install a local checkout use `python -m pip install .`.

### Building locally

For development use `uv sync --locked --extra dev`. If you install a standalone sbmlutils-core 0.5.0 wheel as well, the high-level API prefers it. Use `use_python()` to exercise the Python fallback.

To build the small wheel, run the following from the sbmlutils checkout with the matching sbmlsim-core sources alongside it. The portable workspace uses the shared Rust crates from that same checkout. No solver submodules are required.

```bash
uv sync --locked --extra dev
(cd ../sbmlsim-core/sbmlutils-core && uvx maturin build --locked --release -o dist)
uv pip install --no-deps ../sbmlsim-core/sbmlutils-core/dist/*.whl
```

For the combined wheel, build from the sbmlsim-core repository root following its instructions for SUNDIALS, the WASI SDK and Rust targets. Both builds expose the same functions. In standalone scripts use either `import sbmlutils_core as core` or `from sbmlsim_core import sbml as core`.

```python
from sbmlsim_core import sbml as core

xml = core.build(
    {"id": "m", "parameters": [{"id": "k", "units": "second", "value": 2}]}
)
changed = core.edit(xml, [{"op": "set_parameter", "id": "k", "value": 3}])
assert core.inspect(changed)["parameters"][0]["value"] == 3
```

### Python API

```python
from pathlib import Path

from sbmlutils.factory import create_model
from sbmlutils.native import edit_document, inspect_document, use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import GALACTOSE_TISSUE_SBML

with use_rust() as backend:
    model = sbml_to_model(GALACTOSE_TISSUE_SBML)
    model.parameters[0].value = 2.0
    result = create_model(
        model, Path("modified.xml"), sbml_version=1, raise_on_error=True
    )

print(backend.reads, backend.writes, backend.fallbacks)
print(inspect_document(GALACTOSE_TISSUE_SBML, summary=True))
xml = edit_document(
    GALACTOSE_TISSUE_SBML,
    [
        {"op": "set_parameter", "id": "r_h2oM", "value": 2e-10},
        {"op": "set_parameter", "id": "nu_f", "value": 11},
    ],
)
```

With a compatible provider, `sbml_to_model` and `create_model` use Rust by default for supported Level 3 Core models, including new definitions. The factory still provides mutable Python objects, grouped authoring hints, model unit recommendations and warnings for variables that never change. The Rust writer resolves new Level 3 formulas in model and reaction scope. Parsed formulas retain their original MathML and Rust provides the editable text. A libSBML syntax tree is constructed on demand for a compatibility write.

Reaction equations and common unit expressions use Rust, with Python and Pint handling unsupported inputs. Use `with use_rust() as backend:` to require a provider and inspect per-context counts and fallback reasons. Use `with sbmlutils.native.use_python():` to disable automatic dispatch in the current context. Explicit native operations such as `edit_document` always require Rust.

The Rust engine supports editable [model history and annotations](annotations.md#editing-model-history), comp, FBC, distrib, factory-authored layouts and scoped local parameter promotion. Supported strict Core writes check construction diagnostics before opening the destination. Unsupported package geometry and complex strict construction use the [optional reference path](installation.md#extras). Document-level notes still produce a preservation warning. [Validation](validation.md#rust-validation) uses Rust for eligible inputs. Pass `ValidationOptions(backend="libsbml")` for reference checks.

For a small change, `edit_document` applies all edits together and returns XML without overwriting the source. It can change parameter values, add global parameters, change compartment sizes, set species initial quantities, and change names or units. Setting units does not convert values. Unrelated XML, including package content, remains in place. The function checks supported Core edits with Rust and disables external model resolution. Use the regular file workflow for relative references. `inspect_document` returns a projection for querying. Do not rebuild a document from it.

### Factory transfer

Providers with `FACTORY_TRANSFER` let the Python factory construct each Core element as Rust finishes decoding it. The reader retains the original MathML with the editable formula. The writer streams the model header and each top-level element into Rust's typed model. Temporary fields for the current element and its children are released as construction proceeds. The XML tree is still checked and reused during validation.

The package adapters need editable rows to attach extensions to their owners. External annotations, implicit declarations and annotation loss reporting can also require the full definition. If the writer discovers such a requirement partway through a stream, it discards the partial model and restarts with a fresh metadata scope before writing any file. This stays within the Rust backend. Older providers use the dictionary interface throughout. The public `decode_document` and `build_document` APIs continue to accept edits through dictionaries.

### Verification

```bash
python -m pytest -q -x --tb=short tests/test_native*.py
SBMLUTILS_TEST_RUST=1 pytest -q -x -n 4 --tb=short -m sbml_testsuite
python scripts/profile_rust.py
python scripts/profile_rust.py --validate
python scripts/profile_rust.py --rust-validation
```

The semantic workers record native reads, writes and fallback reasons in each case directory's `backend.json`. The benchmark warms both paths, then alternates their order for five repetitions. It starts with the same in-memory Galactose XML and changes two parameter values. Factory totals include writing a file. The separate batch edit returns a string without constructing a mutable Python model. Use `--validate` to include full libSBML checks. Use `--rust-validation` to time just the Rust workflow. The latter fails if the factory falls back to another validator.

### Validated Galactose round trip

On Linux x86-64 with Python 3.14.10, the development bindings reduced the median time to read, change two parameters, write and validate Galactose from 140.93 ms to 88.37 ms. Both builds used the Rust specification profile and produced identical XML. These measurements compare local release builds before and after the shared document changes. They include 21 timed round trips per build in three alternating pairs of processes, with a warm-up in each process. Each row has its own median.

| Operation | Before | With document reuse | Speedup |
| --- | ---: | ---: | ---: |
| Read into mutable factory objects | 75.35 ms | 45.79 ms | 1.65x |
| Write to disk and validate | 65.33 ms | 42.30 ms | 1.54x |
| Entire round trip | 140.93 ms | 88.37 ms | 1.59x |

Rust formats editable formulas from the parsed MathML nodes and keeps their original markup for writing. The factory omits unused metadata and default fields. The Python bindings pass ordinary dictionaries to Rust without serializing them to JSON text. The writer checks MathML fragments against the final tree. Validation reuses that tree only when the file reads back as the same XML, including for compressed output.

If an application already has a [parsed document](rust-coverage.md#reusing-a-parsed-document), validating the resulting Galactose XML took 12.12 ms on its own. Parsing the same XML and validating it took 22.24 ms. Both figures are medians of 11 warm calls. They measure a separate operation and should not be added to the round-trip times.

### Annotated models

On Linux x86-64 with Python 3.14.10 and libSBML 5.22.0, a model with 1,000 parameters, one biological qualifier per parameter and one creator with a fixed creation date took 32.71 ms to read with `sbml_to_model` and serialize with `Model.get_sbml()` using the development wheel. The reference path took 81.82 ms (2.50x speedup). These are warm medians over five alternating runs in memory without validation. Use `Document.create_sbml()` when you need a mutable libSBML document.

### Galactose factory performance

On Linux with Python 3.14.10 and sbmlsim-core 0.98.0, `python scripts/profile_rust.py --repeat 5` measured these warm medians. The reader skips work for empty metadata. For plain Core models, the writer checks for package use while encoding each element. Models with package content still get a full traversal to find nested extensions.

| Operation | Baseline at `19c4ea56` | Updated Rust-backed factory |
| --- | ---: | ---: |
| Read | 73.98 ms | 67.30 ms |
| Write | 55.53 ms | 40.43 ms |
| Read, edit two parameters and write | 129.58 ms | 107.80 ms |

These times exclude validation. For an interactive editor, batch related changes with `edit_document` and check the returned XML once. For a final file, use `create_model(..., atomic=True)` and inspect its validation result. Running a separate reference check on the unchanged file repeats the most expensive step.

### Galactose measurements with the development wheel

Running `python scripts/profile_rust.py --repeat 5` with the optimized development build on Linux x86-64, Python 3.14.10 and libSBML 5.22.0 gave the following warm medians without validation. Each factory run reads the same model, changes two parameters and writes a file. The in-memory batch edit took 17.79 ms and returns XML.

| Operation | Python | Rust backend | Speedup |
| --- | ---: | ---: | ---: |
| Read into mutable factory objects | 242.14 ms | 81.20 ms | 2.98x |
| Write to a file | 154.60 ms | 56.06 ms | 2.76x |
| Factory round trip | 397.29 ms | 137.36 ms | 2.89x |

### Galactose measurements with sbmlutils-core 0.2.0

The table shows warm medians from before the addition of the Rust report to full validation, over five repetitions on Linux x86-64 with Python 3.14.10, libSBML 5.22.0 and the released standalone wheel. OpenMP and OpenBLAS each used one thread. The Python baseline uses `use_python()` to disable automatic dispatch. Each row has its own median.

| Operation | Python | Rust backend | Speedup |
| --- | ---: | ---: | ---: |
| Read into mutable factory objects | 239.02 ms | 173.76 ms | 1.38x |
| Write to a file without validation | 149.58 ms | 50.86 ms | 2.94x |
| Factory round trip without validation | 389.29 ms | 223.80 ms | 1.74x |
| Factory round trip with full libSBML validation | 3,506.10 ms | 3,323.27 ms | 1.06x |

The separate in-memory batch took 17.86 ms without validation and 3,132.42 ms with validation. Full libSBML validation accounts for most of the elapsed time in the validated workflows. When editing interactively, batch changes and validate the final artifact.

### Earlier prototype coverage

The 0.1.0a1 sweep covered 1,586 comparable semantic test cases. Of these, 1,102 used Rust for both reading and writing, 286 used Rust only for writing and 198 used the original paths for both. All matched the original simulation. This count excludes models that could not be simulated before conversion. For the Galactose document, the wheel and WebAssembly module produced identical UTF-8 bytes for the same batch and also for a separate decode and rebuild. Both outputs passed libSBML validation without warnings.

### Rust validation against libSBML

The validation work for [issue 529](https://github.com/matthiaskoenig/sbmlutils/issues/529) follows this implementation plan. Each stage uses libSBML as the reference and retains a separate [partial Rust report](validation.md#rust-validation).

| Stage | Implementation | Verification |
| --- | --- | --- |
| Formula units | Index declared dimensions and local scopes. Propagate dimensions through arithmetic, powers, roots, piecewise expressions and built-ins. Summarize untyped function arguments without expanding the call tree. | Compare all unit diagnostics, including repeated findings for a single rule. |
| Dependencies | Map identifiers to integer indexes and use an iterative graph walk for assignment, reaction, function and derivative cycles. | Check forward references, legal ODE feedback, local shadowing, recursion and a chain of 10,000 definitions. |
| Packages | Check FBC bounds, objectives and gene references, comp submodel and port targets and distrib uncertainty types in the supplied XML. | Mutate bundled E. coli, liver and uncertainty models and compare the primary error codes. |
| Composition | Check the scope of each definition, resolve explicitly supplied dependencies and validate the instantiated model separately. | Compare source and generated XML including nested references, replacements, deletions and empty Version 1 lists. |
| XML and values | Check version-specific attributes, list membership, cardinality, MathML literals, numeric range, SBO term and metaid syntax. | Mutate isolated fields and compare primary diagnostics. Test interactions between schema, identifiers and units. |
| Integration | Share the same Rust engine across the simulation and utilities wheels, CLI and WebAssembly. Use Rust for ordinary and atomic factory writes. | Check backend selection, source locations and messages. Verify that final validation rejects malformed numeric attributes. |

Run these commands with an installed Rust provider. The benchmark alternates execution order, warms each implementation once and measures the time to parse the same in-memory XML, check it and return diagnostics. File I/O is excluded.

```bash
pytest -q -x --tb=short tests/test_native_validation.py
python scripts/profile_rust_validation.py --repeat 5
python scripts/profile_rust_validation.py --semantic --check
```

On the Galactose tissue model, the default high-level API took 30.99 ms and libSBML took 3,225.03 ms. All runs returned zero findings. These are medians of three warm runs on Linux x86-64 with Python 3.14.10, a local release build of the shared Rust validator and libSBML 5.22.0. They exclude file I/O.

| API | Checks performed | Time |
| --- | --- | ---: |
| `validate_document` | Native specification report | 29.25 ms |
| `validate_sbml` | Default specification checks and Python result | 30.99 ms |
| `ValidationOptions(specification_checks=False)` | Checks shared with libSBML | 28.63 ms |
| `ValidationOptions.fast()` | Skip dimensional analysis | 27.30 ms |
| `ValidationOptions.reference()` | libSBML reference | 3,225.03 ms |

The default was about 104 times faster on this input. The profiles have different coverage. Across 3,303 semantic documents the default and reference agreed on whether a document had errors. The updated specification profile reported different findings on 1,008 documents. The table below counts the shared checks.

The Linux Python 3.14 CI job compares all vendored Level 3 Version 1 and Version 2 semantic documents. It checks the default specification verdict against libSBML and compares diagnostic counts by rule ID and severity with `specification_checks=False`. The latter comparison includes repeated findings. The `--check` option fails on a verdict difference, a difference in the shared checks, an unexpected fallback, an unresolved composition or a truncated report.

For the flattened comparisons, install sbmlsim-core 0.97.0 or later. This version removes empty lists after deletions in six Level 3 Version 1 cases. The script compares both validators on identical XML and separately flags differences between the embedded and installed flatteners. For the original measurements use the [0.1.0 tag](https://github.com/matthiaskoenig/sbmlsim-core/tree/sbmlutils-core-v0.1.0).

| Source documents | Version 1 | Version 2 | Total |
| --- | ---: | ---: | ---: |
| Documents compared | 1,613 | 1,690 | 3,303 |
| With external references | 10 | 10 | 20 |
| Matched findings | 18,827 | 19,217 | 38,044 |
| Documents with differing counts | 0 | 0 | 0 |
| Truncated or unresolved reports | 0 | 0 | 0 |
| Hierarchies compared with both flatteners | 123 | 123 | 246 |

All 37,656 errors and 388 warnings matched on the source documents. The earlier comparison covered 1,680 Version 2 inputs and missed 26 warnings in nine hierarchical models. Checking each definition and instantiated model separately recovered those warnings. Version 1 coverage also exposed local parameters shadowing reaction participants and empty lists left after deleting their last member.

For each external case the script supplies an explicit source map to Rust and stages the same files in a private directory for libSBML. In Version 1 cases 01167 and 01168 a nested source names `enzyme_model.xml`. The script makes the bundled `enzyme_model-l3v1.xml` available under that name for both validators. The checkout remains unchanged.

For 246 hierarchies, the comparison runs both validators on XML flattened by Rust and again on XML flattened by libSBML. Counts agreed on all 492 generated documents. This tests validation independently of the choice of flattener. In cases 01147 and 01148 in both versions, libSBML creates auxiliary parameters and initial assignments for products of conversion factors. Rust applies the factors directly in the formulas. The resulting XML and object counts differ. The two Python wheels, CLI and WebAssembly returned identical Rust reports on all 3,303 semantic inputs, Galactose, three package fixtures and eight additional ontology and equation cases.

Matching counts cannot establish agreement on the affected elements or coverage beyond this corpus. Additional probes of 0.1.0 found three limitations. In 793 generated systems of equations, 103 had different results. Rust can identify an insufficient set of variables for a subset of equations even when enough variables exist across the whole model. In 440 ontology checks, 21 root element cases differed only in the number of copies of warning 10719. Of 823 malformed MathML probes, six differed in the set of targeted codes for invalid Version 1 reactions and duplicate otherwise branches. The 0.2.0 parser now checks duplicate otherwise branches. Keep libSBML for final validation.

The 0.2.0 release candidate matched the same 38,044 source findings by rule, severity and count, and all 492 flattened comparisons. Both Python wheels returned identical validation reports. On the 258 package cases, the Python wheels and WebAssembly produced identical reconstructed XML, and the CLI returned the same structured definitions as the standalone wheel. See the [package check instructions](rust-coverage.md#reproducing-the-package-checks).

### Downstream integrations

| Consumer | Existing integration | Proposed boundary |
| --- | --- | --- |
| [SBML4Humans](https://github.com/matthiaskoenig/sbml4humans-core/tree/6afd348db5e13fdb0234a7bf4f9a408ea29c2e8f/crates) | Reexports the shared `sbmlsim-reader` and `sbmlsim-document` types. Native and browser validation already have separate libSBML hosts. | Share the owned document for structural edits. Preserve source ranges, annotations and package extensions. |
| [VoxStrata](https://github.com/matthiaskoenig/voxstrata/blob/8db7f98d6dce78c69f305cbc29bcda8fe730bfd4/crates/voxel/src/cells/model.rs#L526-L528) | `sbmlsim_sbml::read` feeds the simulation IR. | Apply edits before compilation. Keep per-cell parameter variation in the existing simulation layer. |
| Python | The factory supports mutable objects, diagnostics, optional packages and serialized validation. | Expose coarse operations through PyO3, taking buffers and batches of edits. Keep the existing API for interactive authoring. |

### Earlier feasibility experiment

A standalone Rust 1.100.1 release build used the [sbmlsim-core checkout](https://github.com/matthiaskoenig/sbmlsim-core/tree/a318d228b084a638b0a92ddb44d16161c14e4555/crates) and `roxmltree` 0.21. Both Rust readers agreed on the three element counts above. An import-free `wasm32-unknown-unknown` module ran in Node, added a parameter to a small model, updated its value and read it back. The full tissue-model benchmark ran natively. These are exploratory medians of nine calls on an in-memory source, without disk I/O or validation.

| Operation | Wall time |
| --- | ---: |
| Read an owned document with `sbmlsim-reader` | 107.0 ms |
| Read for simulation with `sbmlsim-sbml` | 31.1 ms |
| Update two existing global parameter values in source order | 15.7 ms |

The readers have different outputs. Only the edit operation returns XML. It located the direct core `model/listOfParameters/parameter` children by namespace, matched requested IDs, then copied unchanged byte ranges between the two `value` attributes. Changing `r_h2oM` to `2e-10` and `nu_f` to `11` left every other byte unchanged. Full libSBML validation reported zero errors and warnings.

A separate insertion test used [with_parameters](https://github.com/matthiaskoenig/sbmlsim-core/blob/a318d228b084a638b0a92ddb44d16161c14e4555/crates/sbml/src/parameters.rs#L38). Its input accepts only an ID and a value. The new parameter lacked units, resulting in libSBML errors 99508 and 20702. Supplying `dimensionless` for this particular test parameter cleared both errors. Require callers to specify the intended units when creating a parameter. Preserve existing units on value-only edits.
