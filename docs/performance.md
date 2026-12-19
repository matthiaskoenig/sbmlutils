# Profiling and the Rust core

## Reproducing the measurements

Run these commands from an installed checkout on the same host and with the same dependencies. The first uses synthetic documents in fresh processes. The second isolates native calls on fresh copies of the Galactose tissue model, excluding file I/O. Use a trusted local file for the optional model argument.

```bash
python scripts/performance_report.py --size 10000
python scripts/profile_validation.py --repeat 3
python scripts/profile_validation.py --case full
```

The native probes overlap. In particular, `populateListFormulaUnitsData` measures derived-unit work separately. Do not add its time to the consistency checks. The `without-units` probe changes coverage. Use full validation on the final serialized file, including its original location for relative comp references.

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

## What to move to Rust

[Issue 529](https://github.com/matthiaskoenig/sbmlutils/issues/529) calls for faster model creation and manipulation with WebAssembly support. Start with a library for **batched, unit-aware parameter edits**. It can operate directly on UTF-8 SBML, preserve unrelated XML and serve both existing Rust consumers.

| Consumer | Existing integration | Proposed boundary |
| --- | --- | --- |
| [SBML4Humans](https://github.com/matthiaskoenig/sbml4humans-core/tree/6afd348db5e13fdb0234a7bf4f9a408ea29c2e8f/crates) | Reexports the shared `sbmlsim-reader` and `sbmlsim-document` types. Native and browser validation already have separate libSBML hosts. | Share the owned document for structural edits. Preserve source ranges, annotations and package extensions. |
| [VoxStrata](https://github.com/matthiaskoenig/voxstrata/blob/8db7f98d6dce78c69f305cbc29bcda8fe730bfd4/crates/voxel/src/cells/model.rs#L526-L528) | `sbmlsim_sbml::read` feeds the simulation IR. | Apply edits before compilation. Keep per-cell parameter variation in the existing simulation layer. |
| Python | The factory supports mutable objects, diagnostics, optional packages and serialized validation. | Expose coarse operations through PyO3, taking buffers and batches of edits. Keep the existing API for interactive authoring. |

### Feasibility experiment

A standalone Rust 1.100.1 release build used the [sbmlsim-core checkout](https://github.com/matthiaskoenig/sbmlsim-core/tree/a318d228b084a638b0a92ddb44d16161c14e4555/crates) and `roxmltree` 0.21. Both Rust readers agreed on the three element counts above. An import-free `wasm32-unknown-unknown` module ran in Node, added a parameter to a small model, updated its value and read it back. The full tissue-model benchmark ran natively. These are exploratory medians of nine calls on an in-memory source, without disk I/O or validation.

| Operation | Wall time |
| --- | ---: |
| Read an owned document with `sbmlsim-reader` | 107.0 ms |
| Read for simulation with `sbmlsim-sbml` | 31.1 ms |
| Update two existing global parameter values in source order | 15.7 ms |

The readers have different outputs. Only the edit operation returns XML. It located the direct core `model/listOfParameters/parameter` children by namespace, matched requested IDs, then copied unchanged byte ranges between the two `value` attributes. Changing `r_h2oM` to `2e-10` and `nu_f` to `11` left every other byte unchanged. Full libSBML validation reported zero errors and warnings.

A separate insertion test used [with_parameters](https://github.com/matthiaskoenig/sbmlsim-core/blob/a318d228b084a638b0a92ddb44d16161c14e4555/crates/sbml/src/parameters.rs#L38). Its input accepts only an ID and a value. The new parameter lacked units, resulting in libSBML errors 99508 and 20702. Supplying `dimensionless` for this particular test parameter cleared both errors. Require callers to specify the intended units when creating a parameter. Preserve existing units on value-only edits.

### Implementation sequence

1. Use one namespace-aware traversal for a batch. Validate IDs, duplicate requests and targets, numeric values and missing attributes before returning any result. Distinguish global parameters from kinetic-law locals, model definitions and extension elements. Bound input size, nesting and output growth at each host boundary.
2. Share a pure Rust crate between native callers, a Python extension and a WebAssembly worker. Keep the byte-preserving edit path separate from general construction. Reuse the owned document and typed math trees for a writer, with explicit handling of unsupported package content. Align the consumers on the same crate revision before exchanging Rust types directly.
3. Keep libSBML as the validation authority. Run it on the emitted artifact through the native host or the existing browser validation worker. Reuse the closed external-model resolver for archives. Return diagnostics separately from edit errors and preservation losses.
4. Gate adoption on exact byte comparisons for targeted edits, structural package comparisons, semantic simulation tests, invalid-input diagnostics and native versus WebAssembly agreement. Measure both editing and end-to-end validation. Start with an opt-in Python entry point before replacing any existing path.
