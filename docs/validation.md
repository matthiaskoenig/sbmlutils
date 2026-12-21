# Validation

Start with `validate_sbml` to check a file or an XML string. For a mutable libSBML document, use `validate_doc`. The [libSBML extra](installation.md#extras) is required for direct document APIs, reference checks and comparison with Rust. If you’re building a model, [`create_model` checks the saved file](#while-the-model-is-created) for you.

## Validating a file

```python
from sbmlutils.io import validate_sbml
from sbmlutils.validation import ValidationOptions

result = validate_sbml("model.xml")
print(result.backend, result.complete)
print(result.error_count, result.warning_count)
print(result.enabled_checks, result.skipped_checks)
```

Check `result.backend` and `result.complete` together. A clean result means the selected checks found no errors. Rust checks a subset of SBML rules, so it always reports `complete=False`. A libSBML run also reports `False` if you disabled applicable categories or requested additional specification checks that only Rust provides. Use `enabled_checks` to see the selected categories and `skipped_checks` to see the limits of this run.

### Choose a validation profile

| When to use it | Options to pass to `validate_sbml` |
| --- | --- |
| Check Level 3 Core and supported packages | Omit the options. The default enables all categories, including the additional specification rules. |
| Skip dimensional analysis while iterating | `ValidationOptions.fast()` |
| Request the default checks explicitly | `ValidationOptions.full()` or `ValidationOptions.specification()` |
| Compare the common rule set with libSBML | `ValidationOptions(specification_checks=False)` |
| Run the libSBML reference validator | `ValidationOptions.reference()` |

For example, to check a file with libSBML before sending it to a collaborator, run the following.

```python
reference = validate_sbml("model.xml", ValidationOptions.reference())
if not reference.complete or not reference.is_valid():
    raise ValueError("Check the validation report before sharing the model")
```

`validate_sbml` accepts a path or an SBML string. Malformed input produces a result with read errors. A missing path raises `FileNotFoundError`. The `max_bytes` limit applies to UTF-8 input or decompressed file bytes. Set `allow_external_models=False` to reject external comp references.

### Choose how to handle errors

| Function in `sbmlutils.io` | What you get |
| --- | --- |
| `validate_sbml`, `validate_doc` | A `ValidationResult` for a file, XML string or libSBML document. |
| `read_sbml`, `write_sbml` | The document, XML string or `None` for file output. Set `validate=True` to print findings or `raise_on_error=True` to validate and stop on errors. |
| `read_sbml_checked`, `write_sbml_checked` | A pair containing the usual return value and the `ValidationResult`. |

For example, to inspect the input and then check the exact XML that you will send to another tool, use the checked functions. The document can still contain errors when reading succeeds. An unreadable input raises `ValueError`.

```python
from sbmlutils.io import read_sbml_checked, write_sbml_checked
from sbmlutils.validation import ValidationOptions

doc, initial = read_sbml_checked("model.xml")
if initial.is_valid():
    xml, final = write_sbml_checked(
        doc, validation_options=ValidationOptions.reference()
    )
    print(final.backend, final.error_count)
```

All six functions accept `validation_options=`. The original `validate_doc(doc, options=...)` spelling and positional arguments still work. Supply only one spelling. The read and write functions use the selected checks when raising. A failed `write_sbml` validation leaves the file in place. To protect an existing destination while building a factory model, use [atomic output](#while-the-model-is-created).

To summarize a batch, call `ValidationResult.from_results(results)`. Its `components` preserve each result and its native report. The aggregate backend is `mixed` if both engines contributed. A check can appear in both lists if it ran on one input and was skipped on another.

## Rust validation

The default `backend="rust"` and the older `"auto"` setting use Rust for supported Level 3 Version 1 and Version 2 inputs. Unsupported formats or packages, existing reader diagnostics, truncated reports and unavailable bindings can trigger a libSBML fallback. The `use_python()` context selects the reference path directly. To catch an unexpected fallback in tests, use `with use_rust(allow_fallback=False):`.

When you pass a mutable document to `validate_doc`, the reported line numbers refer to a serialized snapshot. To locate a problem in the original file, pass its path to `validate_sbml`.

### Inspect individual Rust findings

Use `validate_document` when you need the native report without automatic fallback. It raises `ValueError` on malformed XML or unsupported inputs.

```python
from sbmlutils.native import validate_document

report = validate_document("model.xml")
for finding in report["findings"]:
    print(finding["line"], finding["code"], finding["message"])
```

Each finding includes a severity, libSBML rule ID, element, optional element ID, message and one-based source coordinates. Check `skipped` for omitted checks. The report sets `complete` to `False`. The direct API returns up to 1,024 findings, prioritizing errors. The high-level API requests up to 16,384 findings on engines exposing `VALIDATION_EXTENDED_REPORT`. If a report is still truncated, the high-level API falls back to libSBML.

### What Rust checks

The [standard installation](performance.md#installation) includes the expanded package and unit checks.

- **Structure and identifiers.** The validator checks where elements appear, how many items a list contains, attributes, numbers, references and initial values. It checks SBO terms and their placement against the libSBML 5.22.0 ontology snapshot.
- **Math.** Checks include function arguments, scope, operator arity, dependency cycles, species in kinetic laws and Version 1 Boolean and numeric types. The validator follows arguments through nested function calls, including functions that return one of their arguments. It checks MathML inside distrib parameters, Qual function terms and Spatial analytic volumes. The validator distinguishes ordinary feedback in a rate rule from circular derivative references through `rateOf`.
- **Units.** The unit pass tracks scales, multipliers and fractional powers through expressions such as piecewise functions, delays and `rateOf`. It also checks conversion factors, triggers, constraints, event assignments and algebraic rules. It follows user-defined functions and constant expressions in exponents. When the validator cannot resolve dimensions or reaches its work limit, it lists the reason in `skipped_checks`.
- **Packages.** Rust checks FBC bounds, objectives, strict stoichiometries and gene associations. It resolves distrib references within each model and checks duplicate statistics, conflicting values and interval bounds. Multi reactions inherit Core reaction checks. Spatial checks include compressed sample grids, triangle indices and mesh topology. See [consistency checks](#consistency-checks) for package versions.

For algebraic rules the validator builds a bipartite graph of equations and variables. Rule 10601 indicates that the equations cannot be matched to distinct variables. This checks structure, without solving the equations. For example, three algebraic equations involving only x and y remain structurally overdetermined when the model also declares an unrelated z. Rust flags this case even when libSBML accepts it.

An empty findings list cannot certify validity. Rust does not check every XML schema constraint, package interaction or ontology term. Recursive functions can leave MathML types unresolved. Extreme unit scales and secondary diagnostics on malformed input can differ from libSBML. See the [differential checks](performance.md#rust-validation-against-libsbml).

The specification profile is tested against 4,358 Level 3 validator fixtures from libSBML 5.22.0. The comparison checks the rule targeted by each fixture. One positive fixture omits required species feature values, which the Rust profile flags under [Multi rule 21407](https://sbml.org/specifications/sbml-level-3/version-1/multi/sbml-multi-version-1-release-2.pdf#page=69). The test also restores the two missing lists in memory, then removes each in turn. It expects no violations on the repaired model and one for each individual omission.

### Hierarchical models

Use `validate_sbml` on the top-level file to validate a comp hierarchy. To check changes made in memory, load the file with `read_sbml` and pass the resulting document to `validate_doc`. Both calls retain the base directory for relative references. For example, if `main.xml` includes `parts/child.xml` and the child refers to `leaf.xml`, place the leaf in `parts/`.

```python
from pathlib import Path

from sbmlutils.io import read_sbml, validate_doc, validate_sbml
from sbmlutils.validation import ValidationOptions

path = Path("main.xml")
result = validate_sbml(path)
for error in result.errors:
    print(error.getErrorId(), error.getMessage())

doc = read_sbml(path)
reference = validate_doc(doc, ValidationOptions.reference())
```

Both validators report broken submodel references in nested files. The reference validator uses libSBML's own file resolver. In libSBML 5.22, a source such as `leaf%20data.xml` can fail to resolve even when `leaf data.xml` exists. Use simple filenames such as `leaf_data.xml` for compatibility with both validators.

Rust checks each internal model definition, follows submodel references and checks the flattened model. The specification profile checks supplied external documents and verifies any declared `comp:md5` against the original UTF-8 bytes. A checksum mismatch is an error. Strict dimensional findings in a dependency appear as warnings on the parent because replacements can supply units. Invalid unit references remain errors. When you give `validate_sbml` a file, it resolves local sources relative to each referring file. For untrusted files, pass `allow_external_models=False`. XML strings have no implicit base directory. A missing source or failed flattening makes the result invalid.

The lower-level `validate_document` reads only the inputs you supply. Its `sources` argument maps source names to XML strings, open documents or trusted paths. Resolve each nested reference relative to its referring document and use the resulting name relative to the main document.

```python
from pathlib import Path

from sbmlutils.native import validate_document
from sbmlutils.validation import ValidationOptions

report = validate_document(
    Path("main.xml"),
    sources={"parts/liver.xml": Path("parts/liver.xml")},
    validation_options=ValidationOptions.specification(),
)
hierarchy = report.get("hierarchy")
if hierarchy:
    if hierarchy["status"] == "flattened":
        for finding in hierarchy["report"]["findings"]:
            print(finding["line"], finding["code"], finding["message"])
    elif hierarchy["status"] == "unresolved":
        print("Missing model", hierarchy["source"])
    else:
        print("Flattening failed", hierarchy["message"])
```

Source findings include definition diagnostics and structural problems introduced by composition. For example, deleting a parameter referenced by a rule produces 1090105 and 10215. Generated model diagnostics use line numbers in the flattened XML. This view also includes a separate strict unit check. Some findings appear in both views, so keep the two lists separate. Always inspect the hierarchy status. A failed or unresolved composition has no flattened report.

`create_model`, `build_document` and `edit_document` use the same Rust default. The two XML helpers raise on errors from the selected checks and return only XML. Pass `validation_options=ValidationOptions.reference()` for libSBML. See the [validation benchmark](performance.md#rust-validation-against-libsbml) for measured coverage.

## Consistency checks

The default profile, `sbml-specification/1`, enables all implemented Rust checks. It can report additional findings when libSBML omits a check or stops after an earlier error. For a direct comparison, use `ValidationOptions(specification_checks=False)` to select `sbml-core/1`, then run `ValidationOptions.reference()` on the same input. Both Rust profiles report their limits in `result.skipped_checks`.

The new engine recognizes comp, distrib, FBC, Groups, Layout, Multi, Qual, Render, Spatial and Extended Math. FBC supports versions 1 to 3 and the other packages support version 1. Supported namespaces depend on the installed wheel. The checks include qualitative transition references, membership cycles, species features, glyph and style references, spatial geometry, sampled array lengths and triangle connectivity. Coverage varies by package.

Older wheels without the specification profile trigger the libSBML fallback in `validate_sbml`. Inspect `result.backend` before relying on native checks. Use `validate_document` to require Rust and receive a `ValueError` when the selected profile is unavailable. Levels 1 and 2 still require the reference backend.

`ValidationOptions.fast()` skips dimensional analysis. Unit identifiers and MathML references remain checked. Customize either preset with `dataclasses.replace` or construct the options directly.

```python
from sbmlutils.validation import ValidationOptions

options = ValidationOptions(
    backend="rust",
    rust_packages=True,  # check supported packages with Rust
    specification_checks=True,  # include additional Level 3 rules
    general_consistency=True,  # the SBML language constructs
    identifier_consistency=True,  # the identifiers used in the model
    units_consistency=True,  # the units of every quantity and formula
    mathml_consistency=True,  # the syntax of the MathML
    sbo_consistency=True,  # the SBO terms
    overdetermined_model=True,  # whether the model is overdetermined
    modeling_practice=True,  # style recommendations
    internal_consistency=True,  # the model as consistent XML
    comp_flat_model=True,  # the flat model of a comp document
    log_errors=True,  # print every finding, not only the table
    max_findings_per_error=10,  # findings printed per error id, None for all
)
```

The standard installation includes the configurable validator through sbmlsim-core 0.100.0. For a standalone wheel, use sbmlutils-core 0.4.0 or later. With an older standalone wheel, customized categories and package inputs use libSBML in the high-level API. The direct Rust API rejects unsupported category overrides.

Pass `validation_options=ValidationOptions(comp_flat_model=False)` to `validate_document` to check the source and internal definitions without instantiating the hierarchy. When enabled, flattened models inherit the same category settings. XML reader diagnostics remain active when consistency checks are disabled. The internal pass can report a persisted invalid field a second time.

`modeling_practice` controls recommendations such as a missing initial parameter value. Missing units belong to unit consistency.

For comp models, libSBML checks each definition, then flattens a copy and checks that model. If the second check fails, look for `CompFlatModelNotValid` and the errors that follow it. If you already call `flatten_sbml` and validate its output, you can skip the duplicate check with `ValidationOptions(comp_flat_model=False)`.

## While the model is created

`create_model` validates what it writes:

```python
from sbmlutils.factory import ValidationOptions, create_model

result = create_model(
    model=model,
    filepath="model.xml",
    validate=True,
    validation_options=ValidationOptions(units_consistency=False),
)
```

The check runs after spreadsheet annotations have been applied. By default, you can inspect errors and warnings in `result.validation` and keep working. Pass `validate=False` to skip this step and leave `result.validation` as `None`.

Set `raise_on_error=True` to stop on validation errors. It enables validation even with `validate=False`. Catch `SBMLValidationError` (a subclass of `ValueError`) and inspect its `result` for details. The saved SBML file remains available for diagnosis and optional exports are skipped.

If you already have a good file at the destination, use `atomic=True`. The factory writes a temporary file in the same directory so relative comp references still resolve. It validates that file and replaces the destination only on success. A validation error raises `SBMLValidationError` and leaves the previous file intact.

```python
result = create_model(model=model, filepath="model.xml", atomic=True)
print(result.validation.backend, result.validation.complete)
```

Neither `atomic=True` nor `raise_on_error=True` changes the validation backend. Pass `reference_validation=True` to require libSBML with your chosen categories, or `validation_options=ValidationOptions.reference()` for all reference checks.

## Plot and inspect a model

Call `model.plot()` to see the current species and compartments, reaction directions, rates, rules and validation findings together. This example deliberately uses an undefined rate constant. Add the parameter and plot again to check the fix.

```python
from sbmlutils.factory import Compartment, Model, Parameter, Reaction, Species
from sbmlutils.validation import ValidationOptions

model = Model("turnover")
cell = model.add(Compartment("cell", 1.0))
model.add(
    Species("A", cell, initialAmount=2.0),
    Reaction("loss", "A ->", formula="k * A"),
)
checks = ValidationOptions.fast()
result = model.plot(checks)
model.add(Parameter("k", 0.1))
result = model.plot(checks)
```

The first diagram shows `A → ∅` with rate `k * A`. The table identifies the unknown symbol `k`. The fast profile skips unit checks. Before publication, specify units and run the [reference validator](#choose-a-validation-profile).

In a terminal, call `model.plot(interactive=True)`. Enter a number from the **#** column for the full finding, including the rule ID and source location. Use `n` or `p` to change pages and `q` or Enter to exit. Errors come first, followed by warnings. The default `limit=8` sets the number of findings per page and bounds each list of species, reactions and rules. The returned `ValidationResult` contains every finding. Use `result.show()` for all details without prompts.

For a file, keep the document returned by `read_sbml` so the plot can show the original reader diagnostics. Reject external references when inspecting an untrusted file.

```python
from sbmlutils.io import read_sbml
from sbmlutils.plot import plot_model

doc = read_sbml("model.xml", allow_external_models=False)
result = plot_model(doc, allow_external_models=False)
```

The plot shows the top-level model. For a trusted comp definition, use `model.plot(filepath=parent_path)` so validation can resolve relative references before you write the parent. Both plot functions accept a Rich `console` for recording or redirecting output. By default they print once and never prompt.

## The report

The package prints the report on its [Rich console](installation.md#output-and-logging). The first line tells you when only the Rust profile ran.

```
Partial Rust screening /home/user/models/model.xml  0 error(s), 0 warning(s), 0.004 s
```

For a libSBML report, start with the counts and the list of disabled checks. Each finding gives the rule ID, severity, package and location. The final table groups repeated findings so you can see which problems affect several elements.

```
────────────────────────────────── Validate SBML ──────────────────────────────────
/home/user/models/model.xml
invalid: 62 error(s), 0 warning(s), checked in 0.001 s
E0 Error 99508 SBML unit consistency (core, line 5, column 6)
    Unable to verify consistency of units: encountered a model entity with no declared units
    In situations where a mathematical expression refers to a compartment, species or
    parameter, it is necessary to know the units of the object to establish unit consistency.
    ...
E3 Error 20702 SBML unit consistency (core, line 8, column 6)
    No units defined for the parameter
    If the attribute 'units' on a given Parameter object has not been set, then the unit of
    measurement associated with that parameter's value is undefined.
    Reference: L3V2 Section 4.7.3
    The <parameter> with id 'p0' does not have a 'units' attribute.
30 further finding(s) 99508 (Unable to verify consistency of units: ...) are not shown, they are in the ValidationResult.
29 further finding(s) 20702 (No units defined for the parameter) are not shown, they are in the ValidationResult.
┏━━━━━━━━━━┳━━━━━━━┳━━━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ severity ┃    id ┃ package ┃ count ┃ message                             ┃ lines                 ┃
┡━━━━━━━━━━╇━━━━━━━╇━━━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│ Error    │ 99508 │ core    │    31 │ Unable to verify consistency of     │ 5, 8, 9, 10, 11, ...  │
│          │       │         │       │ units: encountered a model entity   │                       │
│          │       │         │       │ with no declared units              │                       │
│ Error    │ 20702 │ core    │    30 │ No units defined for the parameter  │ 8, 9, 10, 11, 12, ... │
│ Error    │ 20518 │ core    │     1 │ No units defined for Compartment    │ 5                     │
│          │       │         │       │ object                              │                       │
└──────────┴───────┴─────────┴───────┴─────────────────────────────────────┴───────────────────────┘
```

By default, the console shows ten examples per rule ID. Set `max_findings_per_error=None` to see every finding or `log_errors=False` for just the summary and table. You can also save the result and print it later.

```python
from sbmlutils.console import console, quiet

with quiet():  # validate without printing
    result = validate_sbml("model.xml")

console.print(result)  # the table of the findings grouped by error id
result.show(max_per_error=3)  # the findings, colored by their severity
for group in result.groups():
    console.print(group.error_id, group.count, group.short_message)
```

`finding_text` renders a single finding the same way, e.g. one of the error log of a document read with libsbml.

## What writing a model reports

A validator can only see what made it into the file. If the writer drops a field, check the [construction diagnostics](#structured-construction-diagnostics) and the [log](installation.md#output-and-logging) to find out why.

| Problem | What to check |
| --- | --- |
| libSBML rejects a value | Check the element, attribute and value in the error. For example, an FBC v2 charge must be a whole number. |
| A kinetic law is missing its math | Look for `math_parse_failed`. The diagnostic identifies the formula, its owner and the parse error. Use `strict=True` to stop before writing. |
| An attribute disappears | Check the [target level and version](io.md#round-tripping). The log groups warnings by element and attribute. Some [comp references](comp.md#what-round-trips) cannot carry a Core ID or name. |
| Key-value pairs or user-defined constraints disappear | Declare FBC v3. The writer groups errors by the kind of content it cannot store. |
| A rule’s port is missing | Give the rule a `metaId`. An `unsupported_content` diagnostic identifies the target variable. |
| A resource keeps its original spelling | Check the collection and term in the [annotation warning](annotations.md#resources-which-are-written-as-given). |

### Advice for new definitions

The factory groups missing names and SBO terms by element class. It skips elements identified by their target or reference, such as rules and species references. It also skips the SBO suggestion for uncertainties. You won’t get these authoring hints when you read an existing file.

If a parameter or compartment has `constant=False` but never changes, look for a missing rule or a misspelled target. An initial assignment only sets the starting value. Rules, event assignments and FBC user-defined constraints can explain a variable value. An element exposed through a comp port or replacement can also change in another model.

## Checking a libsbml call

`check` is the helper the package itself uses around libsbml calls, which return a status code instead of raising:

```python
from sbmlutils.validation import check

check(species.setId("glc"), "set id on species")
```

It returns `True` when the call succeeded and logs what failed otherwise.

## Structured construction diagnostics

Even if you skip validation, `result.diagnostics` still tells you about problems during construction. Each finding has a `code`, `severity`, `message`, `count` and an `example`.

```python
result = create_model(model, filepath, validate=False)
for finding in result.diagnostics:
    print(finding.code, finding.count, finding.message, finding.example)
```

Set `strict=True` to stop before writing if the factory reports data loss, a failed libSBML operation or an unknown initial assignment or rule target. Declare the target parameter explicitly in strict mode. Otherwise, the factory can create it for you.

Catch `sbmlutils.validation.ConstructionError` and inspect its `diagnostics` tuple. When construction fails, any existing destination stays intact and the factory skips optional exports. Combine `strict=True` and `raise_on_error=True` to check both construction and the saved file. An annotation kept verbatim does not trigger a strict failure.

These diagnostics cover checks in the factory writers. To check for losses during parsing, inspect [preservation diagnostics](io.md#round-tripping) separately.

The stable codes are `unsupported_attribute`, `unsupported_content`, `libsbml_operation_failed`, `implicit_parameter`, `annotation_resource_fallback` and `annotation_no_match`. Hints about missing optional metadata or constant parameters remain log messages and never block strict creation.
