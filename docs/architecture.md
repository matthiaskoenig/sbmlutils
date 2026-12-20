# How sbmlutils handles a model

## Choose what to edit { #the-big-picture }

When you open an SBML file, the best starting point depends on what you want to change. For example, changing a rate constant takes a single edit. Reusing the reaction in several models is easier with a Python definition.

| What you need | Start with | What you get |
| --- | --- | --- |
| Change a few values in an existing file | [`edit_document`](performance.md#python-api) | XML with targeted edits. Unrelated XML stays in place. |
| Build, reuse or combine model definitions | [`Model`](creation.md) or [`sbml_to_model`](io.md) | Python objects you can inspect and change before writing. |
| Work directly with package elements or custom XML | [`read_sbml`](io.md) | A mutable libSBML `SBMLDocument`. Keep it alive while using its elements. |
| Check a file without editing it | [`validate_sbml`](validation.md) | A report with the checks that ran and the problems they found. |

The Python factory calls Rust for supported models and can fall back to the [libSBML extra](installation.md#extras) for features the Rust engine cannot handle. See [Rust and Python coverage](rust-coverage.md) before converting a file with package-specific content into a Python definition.

## Creating a model

You can pass one `Model` to `create_model` or combine several definitions before writing. Three options control what happens when something goes wrong.

| Stage | Option | If the check fails |
| --- | --- | --- |
| Read an existing model into Python | `strict_preservation=True` | Stop if the parser reports content it cannot preserve. You can also check those findings when writing a parsed definition. |
| Build the SBML document | `strict=True` | Raise `ConstructionError` before replacing the output file. |
| Validate the saved file | `raise_on_error=True` | Raise `SBMLValidationError` and leave the file in place for inspection. |

Why check the file after writing it? A hierarchical model can refer to a neighboring file by a relative path. Reading the saved model checks those references from the same directory another tool will use.

### Creating one element

When you ask for a mutable libSBML document, each factory element creates a child on its parent, then sets the child’s fields. The factory passes the model along so each child can resolve units and references without walking up the tree.

For example, `2 A => B [E]` creates a reactant for `A`, a product for `B` and a modifier for `E`. You can give each [species reference](api/reaction_equation.md) its own notes or annotations. The coefficient belongs to the reference, so another reaction can use a different amount of `A`.

## Output and reporting

If you want to know what happened to a model, check the result as well as the console.

- `model.preservation_diagnostics` records what the parser could not carry into the Python definition.
- `result.diagnostics` records construction problems, even when you skip validation.
- `result.validation` describes the saved file when validation ran. Check `backend` and `complete` before interpreting a clean report.

Imagine a model with 2,000 unnamed species. The logger groups the repeated warning and shows a few IDs. The validation report groups findings by rule ID and prints up to `ValidationOptions.max_findings_per_error` examples per rule, ten by default. Changing the display limit leaves the findings in the result intact.

For batch jobs, use [`quiet()`](installation.md#output-and-logging) to suppress console output. You can still collect [construction diagnostics](validation.md#structured-construction-diagnostics) and configure Python logging independently.

## Performance

If you generate many models, reuse the Python process and merge definitions before writing. Unit checks can account for a large share of validation time. `ValidationOptions.fast()` skips them, so run the unit checks again before sharing a model.

For context, a reference run with 2,000 species, 2,000 parameters and 2,000 reactions took 0.27 s to build and write, 0.95 s for full libSBML validation and 0.47 s for validation without unit checks. See [benchmarks](performance.md) for measurements of the current Rust path and instructions for timing your own workload.

## Security

When you accept an uploaded model, set `max_bytes` on [`read_sbml` or `validate_sbml`](io.md) to limit the decompressed input size. Set `allow_external_models=False` if you want to reject references to other model files.

The libSBML reader rejects unresolved external XML entities. The BioModels downloader checks model IDs, keeps extracted files inside the output directory and replaces a download only after it finishes.

[HTML reports](reports.md) embed the source models. Share a report only with people who may read those files.

## Verifying the round trip

If you edit a model and save it again, matching simulation results tell you only part of the story. RoadRunner flattens comp models, ignores distrib and cannot simulate FBC models. The tests also compare model structure and check the written SBML.

The structural checks allow a flattened gene product association, an integer type added to a MathML `<cn>` and an annotation resource normalized to an identifiers.org URL. To investigate a difference, run `scripts/package_report.py` or `scripts/roundtrip_report.py` as described in the [testing guide](development.md#testing).

## The factory modules

Import model components from [`sbmlutils.factory`](api/factory.md). If you’re working on the library itself, use this map to find their implementations.

| module | holds |
| --- | --- |
| `_core` | `Sbase`, `KeyValuePair`, the loss reports and the helpers the elements share |
| `units` | `Units`, `UnitDefinition`, `ModelUnits` |
| `core_elements` | the elements of SBML core, `Compartment` to `Event` |
| `distrib` | `Uncertainty`, `UncertParameter`, `UncertSpan` |
| `fbc` | `GeneProduct`, `Objective`, `FluxObjective`, `UserDefinedConstraint` |
| `comp` | `Submodel`, `Port`, `ReplacedElement`, `ReplacedBy`, `Deletion` |
| `layout` | `Layout`, `CompartmentGlyph`, `SpeciesGlyph`, `ReactionGlyph` |
| `model` | `Model`, `ModelDefinition`, `Document`, `create_model` |
