# Validation

`sbmlutils` uses Rust by default for SBML Level 3 Core Versions 1 and 2. The Rust validator covers a subset of the specification. Use libSBML for a full reference check.

## Validating a file

```python
from sbmlutils.io import validate_sbml
from sbmlutils.validation import ValidationOptions

result = validate_sbml("model.xml")
print(result.backend, result.complete)
print(result.error_count, result.warning_count, result.all_count)
if result.rust_report is not None:
    print(result.rust_report["skipped"])

full = validate_sbml("model.xml", ValidationOptions.full())
spec = validate_sbml("model.xml", ValidationOptions.specification())
fast = validate_sbml("model.xml", ValidationOptions.fast())
reference = validate_sbml("model.xml", ValidationOptions(backend="libsbml"))
```

`validate_sbml` accepts a path or an SBML string. Malformed input produces a result with read errors. A missing path raises `FileNotFoundError`. The `max_bytes` limit applies to UTF-8 input or decompressed file bytes. Set `allow_external_models=False` to reject external comp references.

## Rust validation

On supported XML, `ValidationOptions(backend="rust")` is the default. The older `"auto"` setting follows the same policy. The returned errors and warnings come from Rust. `result.backend == "rust"` and `result.complete == False` identify a partial check. A true `is_valid()` means that the requested checks found no errors. The test suite compares the Rust findings with libSBML independently.

`validate_doc` checks a serialized snapshot of a mutable Level 3 Core document. Source coordinates refer to that snapshot. Reader diagnostics, unsupported packages, external model references, failed flattening, inputs beyond native limits, truncated reports and unavailable bindings trigger libSBML fallback. In those cases `result.backend` is `"libsbml"`. The same reference path is available explicitly through `ValidationOptions(backend="libsbml")` or the `use_python()` context.

For direct access to the partial Rust profile without the libSBML reader use `validate_sbml_rust`. It accepts a path or XML string and checks a subset of Level 3 Core Versions 1 and 2. See [installation](performance.md#installation) for the available bindings.

```python
from sbmlutils.native import validate_sbml_rust

report = validate_sbml_rust("model.xml")
for finding in report["findings"]:
    print(finding["line"], finding["code"], finding["message"])
```

The report includes a `complete` flag that is always false, a list of skipped checks and a `truncated` flag for results exceeding 1,024 findings. Errors take precedence when the result reaches the limit. Each finding includes the severity, libSBML rule ID, element, optional ID, message and one-based source coordinates. Malformed XML and unsupported inputs raise `ValueError`.

Rust checks Core element placement, list cardinality, required and unexpected attributes, numeric values and identifiers. It checks SBO terms against a snapshot of the libSBML 5.22.0 ontology, including obsolete and unrecognized terms and element-specific placement. The MathML pass checks operator arity, attributes, scopes, function calls and selected Version 1 number and Boolean types. It detects dependency cycles and distinguishes ordinary rate-rule feedback from circular derivative references through `rateOf`.

Unit analysis covers Core unit kinds, scales and multipliers, fractional powers, piecewise values, delays and common built-in functions. It binds arguments in user-defined functions to infer return dimensions. The analysis bounds expansion of nested calls. It checks operations within constraints, triggers, algebraic rules and event assignments, and infers the units of `rateOf`. Version 1 function results participate in Boolean and numeric type checks. It also checks selected FBC v1 through v3 flux bounds, objectives, strict stoichiometries and gene associations, comp v1 references and distrib v1 uncertainty types and numeric attributes.

The 0.2.0 checks include constant conversion factors, species participation in kinetic laws, blank initial values and restrictions on Level 3 Version 2 `rateOf`. Internal model definitions receive independent FBC and distrib checks. A separate CLI comparison exercises the new checks against libSBML on 20 targeted cases.

For algebraic rules the validator builds a bipartite graph of equations and variables. Rule 10601 indicates that the equations cannot be matched to distinct variables. This checks structure, without solving the equations. For example, three algebraic equations involving only x and y remain structurally overdetermined when the model also declares an unrelated z. Rust flags this case even when libSBML accepts it.

An empty list cannot certify validity. Complete XML and package schemas, general MathML type inference, external model digests and unrestricted unit conversion remain outside the profile. Extreme unit scales and secondary diagnostics on malformed input can differ from libSBML. See the [differential checks](performance.md#rust-validation-against-libsbml).

The specification profile is tested against 4,358 Level 3 validator fixtures from libSBML 5.22.0. The comparison checks the rule targeted by each fixture. One positive fixture omits required species feature values, which the Rust profile flags under [Multi rule 21407](https://sbml.org/specifications/sbml-level-3/version-1/multi/sbml-multi-version-1-release-2.pdf#page=69). These checks do not establish full specification coverage.

### Hierarchical models

The Rust checker indexes each internal model definition independently. It checks submodel cycles, nested references, ports, replacements and deletions, then validates the flattened model. The `sources` argument maps source names to XML strings or trusted paths. Only paths you pass directly are read. An XML reference never triggers a network request or a file read. Supply nested names relative to the main document after resolving each reference against the directory containing it.

```python
from pathlib import Path

from sbmlutils.native import validate_sbml_rust
from sbmlutils.validation import ValidationOptions

report = validate_sbml_rust(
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

`create_model`, `build_document` and `edit_sbml` use the same Rust default. Pass `validation_options=ValidationOptions(backend="libsbml")` for reference validation. The two XML helpers raise on errors from the selected checks and return only XML. For strict factory output, `create_model(..., raise_on_error=True)` always uses libSBML. See the [validation benchmark](performance.md#rust-validation-against-libsbml) for measured coverage.

## Consistency checks

The default uses Rust for supported Core documents and sends package models to libSBML. `ValidationOptions.full()` selects all reference consistency categories and opts into native package checks. On a wheel exposing `VALIDATION_SPECIFICATION`, `ValidationOptions.specification()` also enables additional Level 3 rules. The latter reports `sbml-specification/1` in `result.rust_report["profile"]`. The two profiles can disagree when libSBML omits a check or stops after an earlier error.

The new engine recognizes comp, distrib, FBC, Groups, Layout, Multi, Qual, Render, Spatial and Extended Math. FBC supports versions 1 to 3 and the other packages support version 1. Supported namespaces depend on the installed wheel. The checks include qualitative transition references, membership cycles, species features, glyph and style references, spatial geometry, sampled array lengths and triangle connectivity. Coverage varies by package.

Older wheels without the specification profile trigger the libSBML fallback in `validate_sbml`. Inspect `result.backend` before relying on native checks. Use `validate_sbml_rust` to require Rust and receive a `ValueError` when the selected profile is unavailable. Levels 1 and 2 still require the reference backend.

`ValidationOptions.fast()` skips dimensional analysis. Unit identifiers and MathML references remain checked. Customize either preset with `dataclasses.replace` or construct the options directly.

```python
from sbmlutils.validation import ValidationOptions

options = ValidationOptions(
    backend="rust",
    rust_packages=True,  # opt into supported package checks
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

The standard installation includes the configurable validator through sbmlsim-core 0.98.0. For a standalone wheel, use sbmlutils-core 0.3.0 or later. With an older standalone wheel, customized categories and package inputs use libSBML in the high-level API. The direct Rust API rejects unsupported category overrides.

Pass `validation_options=ValidationOptions(comp_flat_model=False)` to `validate_sbml_rust` to check the source and internal definitions without instantiating the hierarchy. When enabled, flattened models inherit the same category settings. XML reader diagnostics remain active when consistency checks are disabled. The internal pass can report a persisted invalid field a second time.

`modeling_practice` controls recommendations such as a missing initial parameter value. Missing units belong to unit consistency.

libsbml validates a comp document by checking every model definition and then flattening a copy of the document and checking the flat model, which it reports as `CompFlatModelNotValid` followed by the errors of the flat model. A workflow which flattens the model with `flatten_sbml` and validates the flat model anyway skips the second check of it with `ValidationOptions(comp_flat_model=False)`, which takes about a sixth off the validation of a comp model with many model definitions.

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

The final file is validated after any spreadsheet annotations are applied.
Validation reports, it does not block by default: the file is written either way,
and `result.validation` contains the errors and warnings. `validate=False` skips
the check and leaves `result.validation` as `None`.

Pass `raise_on_error=True` to `create_model` to raise `SBMLValidationError` (a
`ValueError` subclass from `sbmlutils.validation`) when the final file has errors.
The exception's `result` contains the findings without another validation.
This also enables validation if `validate=False` was
passed. The written file remains available for diagnosis; optional Antimony and
Markdown exports are not created on validation failure.

## The report

The package prints the report on its [Rich console](installation.md#output-and-logging). The first line tells you when only the Rust profile ran.

```
Partial Rust screening /home/user/models/model.xml  0 error(s), 0 warning(s), 0.004 s
```

A libSBML result with findings includes a rule, the file, the status with the counts and the checks which were disabled, then every finding with its index, severity, error id, category, package and position, the short message in the color of its severity and the explanation of the specification below it. Where the findings repeat an error id, the table of the findings grouped by error id closes the report, so that the one fix for two thousand identical warnings is visible at a glance:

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

A large model easily repeats one finding on every element, so at most `ValidationOptions.max_findings_per_error` findings with the same error id are printed one by one (10 by default, `None` prints all of them), and the rest of each id is summarized in one line. `log_errors=False` prints only the status and the table. The `ValidationResult` always holds every finding, and prints them again on demand:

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

Validation judges the document which was written. Writing it reports what libsbml would not take, which no validation of the result can show, because what is not in the file cannot be found in it. These are problems, so they are logged as warnings and errors on the `sbmlutils` loggers rather than printed, see [Installation](installation.md#output-and-logging):

- **A value libsbml refuses** is an error naming the element, the attribute and the value, e.g. a charge which is not a whole number in an fbc version 2 document.
- **A formula which does not parse** is an error naming the formula, the element it belongs to (e.g. `<kineticLaw> of 'R1'`) and the reason of the libsbml parser. The element is written without math and the finding is recorded as the diagnostic `math_parse_failed`, so `strict=True` rejects the model before anything is written.
- **An attribute the document has no place for** - one which the SBML level and version, or the version of the package, does not have at all - is one warning per kind of element and attribute, with the count, an example and what to write instead, see [Reading and writing](io.md#round-tripping). One decision fixes all of them, so it is reported once rather than per element; the detail of each element is logged at debug. An attribute libsbml writes into no document, the core `id` and `name` of a comp reference, is reported the same way and without advice, see [Model composition](comp.md#what-round-trips).
- **Content the document cannot carry** - the key value pairs and the user defined constraints of fbc version 3 in an fbc version 2 document, or in one which declares no fbc - is one error per kind of content, with how many pieces on how many elements, an example and the version to declare. Declaring fbc version 3 keeps all of them at once, so this too is reported once rather than per element.
- **A port that cannot be written** produces an `unsupported_content` error. For example, a rule with `port=True` needs a `metaId`. The diagnostic names the rule's target variable. With `strict=True`, construction stops before writing the file.
- **An annotation resource which is written as given** is one warning per collection, see [Annotations](annotations.md#resources-which-are-written-as-given).

Writing a model definition also gives advice on the definition itself, which is not repeated for a model which was parsed from a file:

- **An element without a `name` or an `sboTerm`** is hinted at once per element class, with the count and the first ids, e.g. `'name' should be set on 2000 Species elements: 'S0', 'S1', 'S2', 'S3', 'S4' and 1995 more`. A single element is named in full. An element which is identified by what it sets or references is not hinted, e.g. an initial assignment, an assignment rule, a rate rule, an event assignment, a kinetic law, a species reference, a replaced element or replaced by, a deletion and a port. An uncertainty is not hinted to carry an `sboTerm` either, because SBO has no term for one.
- **A parameter or compartment which is `constant=False` and never changed** is one warning per kind of element, with every id. Changing a value takes an assignment rule, a rate rule, an algebraic rule, an event assignment or, for a parameter, a user defined constraint of fbc which names it as a variable; an initial assignment does not count. An element of the comp interface - one with a port, or one which replaces an element of a submodel or is replaced by one - is left out, because what changes it can live in another model. The usual cause is a rule which was forgotten or a target which was misspelled.

## Checking a libsbml call

`check` is the helper the package itself uses around libsbml calls, which return a status code instead of raising:

```python
from sbmlutils.validation import check

check(species.setId("glc"), "set id on species")
```

It returns `True` when the call succeeded and logs what failed otherwise.

## Structured construction diagnostics

`create_model` returns construction findings in `FactoryResult.diagnostics`,
including when `validate=False`. These immutable, grouped findings have `code`,
`severity`, `message`, `count`, and one `example`. They describe reported input
losses and implicit parameter creation separately from final SBML validation.

```python
result = create_model(model, filepath, validate=False)
for finding in result.diagnostics:
    print(finding.code, finding.count, finding.message, finding.example)
```

Use `strict=True` to reject reported construction losses, failed checked libSBML
operations, and unknown initial-assignment or assignment/rate-rule targets before
writing. Declare the target parameter explicitly in strict mode. The default
still creates it automatically. `ConstructionError`, imported from
`sbmlutils.validation`, carries a `diagnostics` tuple. A construction rejection
preserves any existing destination and skips optional exports.

`strict=True` and `raise_on_error=True` serve independent purposes: combine them
to reject construction findings and validate the serialized final model.
Validation failures can still leave the written file for diagnosis. Informational
annotation canonicalization fallback retains the original resource and does not
cause strict rejection. Diagnostics cover existing instrumented writers, rather
than all possible parser round-trip losses or arbitrary native calls.

The stable codes are `unsupported_attribute`, `unsupported_content`,
`libsbml_operation_failed`, `implicit_parameter`, and
`annotation_resource_fallback`. Missing optional authoring metadata and existing
constant-parameter advice remain log messages, without rejecting strict creation.
