# native

Use `sbmlutils.native` to work directly with SBML in Rust. Each function that reads a document accepts a path, an XML string or an open Rust document. The file stays unchanged. For example, to update a parameter and check the new model, use the XML returned by `edit_document`.

```python
from sbmlutils.native import build_document, edit_document, inspect_document

xml = build_document(
    {
        "id": "decay",
        "parameters": [{"id": "k", "value": 2, "units": "dimensionless"}],
    }
)
updated = edit_document(xml, [{"op": "set_parameter", "id": "k", "value": 3}])
assert inspect_document(updated)["parameters"][0]["value"] == 3
```

| Operation | Return value |
| --- | --- |
| `open_document` | Immutable Rust snapshot, reusable across calls |
| `inspect_document` | Dictionary of fields or counts |
| `decode_document` | Editable dictionary for `build_document` |
| `build_document`, `edit_document`, `merge_documents` | XML string, validated by default |
| `flatten_document` | Flattened XML string, without validation |
| `validate_document` | Raw Rust report with findings, skipped checks and completion status |

Choose [`io.validate_sbml`](io.md) for a `ValidationResult` with `is_valid()`, backend selection and automatic fallback. Use `validate_document` for the raw Rust report. Both take `validation_options`. To [reuse a parsed document](../rust-coverage.md#reusing-a-parsed-document), pass the snapshot directly to either function. Level 3 snapshots are available with sbmlsim-core 0.99.0 or sbmlutils-core 0.4.0 and later. The standard installation includes sbmlsim-core 0.100.0 or later and also opens Level 2 snapshots for inspection.

For external comp models, pass `sources` to `validate_document` or `flatten_document`. Each key is a source name relative to the main model. Each value can be XML, a trusted path or a snapshot. Only pass trusted file names as inputs. References inside a document cannot open files on their own.

Earlier names still work. `inspect_sbml`, `edit_sbml` and `validate_sbml_rust` are aliases for the corresponding document functions. `flatten_sbml_rust` continues to treat all strings as XML, including the values in `sources`.

::: sbmlutils.native
    options:
      members:
        - open_document
        - inspect_document
        - decode_document
        - build_document
        - edit_document
        - merge_documents
        - validate_document
        - flatten_document
        - use_rust
        - use_python
        - RustDocument
        - RustValidationReport
        - RustFinding
