# Notes

Use notes to explain a modeling choice or tell readers where a value came from. Write the text in Markdown and sbmlutils will convert it to the XHTML that SBML expects. For links that software can interpret, add [annotations](annotations.md) as well.

```python
from sbmlutils.factory import Model, Species

model = Model(
    sid="example",
    notes="""
    # Example model
    A model which demonstrates **notes**.

    ## Units
    - time: min
    - substance: mmole

    See [the SBML specification](https://sbml.org/documents/specifications/) for details.
    """,
    species=[
        Species(
            "glc",
            compartment="cell",
            initialConcentration=5.0,
            notes="D-glucose, the substrate of the model.",
        ),
    ],
)
```

The conversion uses [markdown-it-py](https://markdown-it-py.readthedocs.io) and supports the usual markdown: headings, lists, tables, links, emphasis and code. The result is wrapped in the `<body xmlns="http://www.w3.org/1999/xhtml">` element SBML expects.

## Notes directly

`Notes` converts a string on its own, which is useful when notes are set on an existing libsbml object:

```python
from sbmlutils.notes import Notes, NotesFormat

notes = Notes("# Heading\n\nSome *text*.")
sbase.setNotes(notes.xml)
```

If you already have XHTML, choose `NotesFormat.HTML`. A `<body>` or a complete `<html>` document stays intact. The writer wraps fragments such as `<p>` in a `<body>`.

```python
Notes("<p>already xhtml</p>", format=NotesFormat.HTML)
```

## Reusable text blocks

Notes are plain strings, so shared text is a variable. The examples keep the terms of use in `examples/templates.py` and append it to the notes of every model:

```python
from examples import templates

model = Model(sid="example", notes="# Example model\n" + templates.terms_of_use)
```

## Combining notes

`Model.merge_definitions` combines the notes of all models in input order. To add Markdown to an imported model without merging other fields, use `merge_notes` directly.

```python
from sbmlutils.notes import merge_notes

model.notes = merge_notes(
    model.notes, "## Revision\n\nUpdated the **glucose** uptake rate."
)
```

Each Markdown fragment is rendered separately. Existing XHTML stays markup, including literal asterisks in formulas. The result has one body and keeps the head of the first complete XHTML document, if present. Blank strings and `None` are skipped. If all inputs are empty, the result is `None`.
