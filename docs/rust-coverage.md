# What still needs Python

The [sbmlutils-core 0.1.0 release](https://github.com/matthiaskoenig/sbmlsim-core/releases/tag/sbmlutils-core-v0.1.0) provides the same SBML operations through Rust, Python, the command line and JavaScript with WebAssembly. This comparison covers the portable `sbmlutils/1` interface and the high-level `sbmlutils` API on the [issue 529](https://github.com/matthiaskoenig/sbmlutils/issues/529) branch. Some workflows use native libraries such as libSBML and libAntimony through Python.

## Choosing an API

Use the portable core for model summaries, inspection, building and decoding supported Level 3 Core Version 1 or 2 definitions, merging definitions of the same version, targeted edits and preliminary validation. For example, a viewer can change a parameter while retaining the surrounding XML. Pass the original XML to `edit`. An inspection result does not contain everything needed to reconstruct a document.

Use Python for the workflows below. For final validation use libSBML, either through Python or directly in the host application.

## Workflows available through sbmlutils

| Workflow | Python entry point and remaining work | What the portable core can do |
| --- | --- | --- |
| Author or reconstruct packages | [Factory](api/factory.md) and [parser](io.md#the-packages) handle comp definitions, replacements, deletions and ports, FBC bounds, objectives and gene associations, and distrib uncertainties. Python also converts FBC v1. | Inspect package data, check selected rules and retain untouched XML during edits. Package-aware decoding and generation are missing. |
| Draw a layout | `factory.layout` creates layouts, glyphs, bounding boxes and curves. The Python parser also has [round-trip limits](io.md#what-is-not-preserved) for layout and render. | Preserve existing layout XML outside edited spans. |
| Annotate a model | [Annotation tools](annotations.md) import tables, apply CVTerms, normalize identifiers.org resources and check registry entries. The factory manages model history, creators and key-value pairs. | Read raw annotation XML and set basic identifiers, names, meta IDs and SBO terms when building. |
| Write human-readable definitions | [ReactionEquation](api/reaction_equation.md) parses and formats equations. The factory expands unit strings with Pint, handles nested definitions and creates implicit targets. [Notes](api/notes.md) converts Markdown and XHTML. | Accept structured participants, explicit unit factors and targets, document XHTML and plain-text constraint messages. |
| Work with files and documents | [I/O](io.md) handles compressed input and output, paths, mutable libSBML objects and promotion of local parameters. [BioModels](api/biomodels.md) handles downloads and OMEX extraction. [Antimony conversion](io.md#antimony) uses libAntimony. | Operate on XML and structured data supplied by the caller. |
| Combine files into a hierarchy | [merge_sbml_files](api/manipulation.merge.md) converts levels and versions, writes component files, creates a comp model and optionally flattens it. | Merge Core definitions in memory. Hierarchical validation can flatten existing models with caller-supplied dependencies. |
| Diagnose loss and validate output | [Validation](validation.md) separates parser preservation findings, construction diagnostics and libSBML consistency checks. Strict workflows can stop before overwriting an output file. | Reject unsupported definitions and report selected structural, mathematical, unit, SBO and package findings. The [Rust report](validation.md#experimental-rust-checks) always has `complete: false`, even with no findings. |

## Where Rust already does part of the work

The [optional adapter](performance.md#python-api) routes eligible `sbml_to_model` and `create_model` calls through Rust inside `use_rust()`. Inspect the session's `reads`, `writes` and `fallbacks` for each workload. Installing the standalone wheel alone does not change dispatch. Direct calls to `Document.create_sbml` and `Model.create_sbml` continue to use libSBML.

- **Math and model construction.** Rust writes functions, rules, constraints, reactions with local parameters, events and assignments. It accepts standalone MathML and a limited infix grammar. Python handles libSBML syntax trees and model-scoped formula resolution. `Model.merge_definitions` also runs in Python before dispatch.
- **Reading and editing.** The Rust decoder declines documents with extension namespaces, annotations, notes or comments. The high-level reader falls back to Python for unsupported input. Requests for validation or parameter promotion on read, strict construction and external annotations on write use the original paths. Direct Rust calls have no implicit Python fallback.
- **Simulation and reporting.** The separate simulation package already provides Rust composition flattening and the ODE system used by `io.export_ode`. Python coordinates export destinations and calls SBML4Humans for `io.create_report`.

## Suggested migration order

1. Extend decoding and writing to preserve metadata and package content. Compare reconstructed documents with the [structural package tests](io.md#the-packages). Simulation alone misses lost annotations, bounds and uncertainty data.
2. Move reaction strings, unit conversion and model-scoped formulas behind the shared interface. Test ambiguous identifiers and units against the existing Python round trips.
3. Expand validation using [differential tests against libSBML](performance.md#rust-validation-against-libsbml). Track disagreements on equation matching, malformed MathML and repeated SBO warnings separately. Keep libSBML as the reference.

File downloads, output paths and application-specific reports can stay in the host. This keeps the same in-memory operations usable in a browser and in a native tool.
