# Annotations

A name like `glc` may be clear to you. To tell other tools exactly which molecule you mean, link it to a database entry. A MIRIAM annotation pairs a **qualifier** such as `BQB.IS` with a **resource** such as `chebi/CHEBI:17234` for glucose.

Add a few annotations directly in Python, or use a [spreadsheet](#from-a-spreadsheet) to annotate many elements at once. Both approaches use [pymetadata](https://matthiaskoenig.github.io/pymetadata). To record who created or edited the model, see [model history](#editing-model-history).

## In the model definition

Every element accepts `annotations` as a list of `(qualifier, resource)` tuples and an `sboTerm`:

```python
from sbmlutils.factory import Compartment, Species
from sbmlutils.metadata import BQB, SBO

Compartment(
    sid="cyto",
    value=1.0,
    name="cytosol",
    sboTerm=SBO.PHYSICAL_COMPARTMENT,
    annotations=[
        (BQB.IS, "go/GO:0005829"),  # cytosol
        (BQB.IS, "https://en.wikipedia.org/wiki/Cytosol"),
    ],
)

Species(
    sid="glc",
    compartment="cyto",
    initialConcentration=5.0,
    sboTerm=SBO.SIMPLE_CHEMICAL,
    annotations=[
        (BQB.IS, "chebi/CHEBI:17234"),  # glucose
        (BQB.IS, "vmhmetabolite/glc_D"),
    ],
)
```

You can use a collection and term, an identifiers.org URL, a MIRIAM URN or another URL. For recognized collections, pymetadata checks the term against the [identifiers.org registry](https://identifiers.org).

### How resource links are stored { #resources-which-are-written-as-given }

The writer normalizes equivalent spellings. For example, `urn:miriam:chebi:CHEBI%3A17234` and `http://identifiers.org/chebi/CHEBI:17234` both become `https://identifiers.org/CHEBI:17234`. An unknown collection keeps the longer form, such as `https://identifiers.org/sabiork/1406`.

If the collection or term is missing, the writer keeps the original text. You’ll get one warning per collection with a count and an example.

```
2 annotation resource(s) of the collection 'chebi' are written as given, e.g. 'urn:miriam:chebi': pymetadata parses no term from the resource.
```

## Qualifiers

`BQB` (biological) and `BQM` (model) are the MIRIAM qualifiers, re-exported from pymetadata:

```python
from sbmlutils.metadata import BQB, BQM

BQB.IS, BQB.IS_VERSION_OF, BQB.HAS_PART, BQB.IS_PART_OF, BQB.OCCURS_IN
BQM.IS, BQM.IS_DESCRIBED_BY, BQM.IS_DERIVED_FROM
```

Use `BQB` for what a thing *is* in biology and `BQM` for what the *model* is, e.g. `(BQM.IS_DESCRIBED_BY, "pubmed/12345678")` on the model itself.

## SBO terms

The systems biology ontology says what role an element plays. The terms come from pymetadata and carry their label and definition, so an editor shows what a term means while it is completed:

```python
from sbmlutils.metadata import SBO

SBO.SIMPLE_CHEMICAL  # 'SBO_0000247'
SBO.SIMPLE_CHEMICAL.label  # 'simple chemical'
SBO.SIMPLE_CHEMICAL.curie  # 'SBO:0000247'
```

An `sboTerm` is written both as the `sboTerm` attribute and as an RDF annotation of the element.

## Creators

Pass a list of `Creator` objects to `Model`. Each entry represents one contributor.

```python
from sbmlutils.factory import Creator, Model

model = Model(
    sid="example",
    creators=[
        Creator(
            familyName="König",
            givenName="Matthias",
            email="koenigmx@hu-berlin.de",
            organization="Humboldt-University Berlin",
            site="https://livermetabolism.com",
            orcid="0000-0003-1725-179X",
        )
    ],
)
```

### Editing model history

`sbml_to_model` reads creators, creation time and modification times from the model and its comp model definitions. Names, organization and email are editable through `Model.creators`. Use whole-second W3CDTF timestamps with a time zone. The order of `Model.modified` is significant.

```python
from pathlib import Path
from sbmlutils.factory import create_model
from sbmlutils.parser import sbml_to_model

model = sbml_to_model(Path("original.xml"))
if model.creators:
    model.modified = [*(model.modified or []), "2026-12-19T10:15:00Z"]
create_model(model, Path("edited.xml"), sbml_version=2)
```

For a new model with creators, leaving both `created` and `modified` at `None` supplies the current UTC time for both fields at write time. Pass `modified=[]` to omit modification dates. Dates require at least one creator. The reference writer and the Rust writer share these defaults.

The Rust engine writes vCard 3 for Level 3 Version 1 and vCard 4 for Version 2. A single annotation can contain model history, model and biological qualifiers, FBC key-value pairs and custom XML. The native reader retains unrecognized XML, including nested qualifiers and descriptions of other subjects. Edit flat qualifiers through `annotations`. Keep the original XML when you need to change a nested graph or references to a renamed metaid. Unsupported creator forms and histories on other elements can trigger preservation findings.

## From a spreadsheet

Install `python -m pip install "sbmlutils[tables]"` for annotation tables. Inline annotations work in the standard installation.

Use one row per annotation in an Excel workbook, CSV or TSV file. You can apply the same table to several models.

| pattern | sbml_type | annotation_type | qualifier | resource | name |
| --- | --- | --- | --- | --- | --- |
| | document | rdf | BQM_IS | sbo/SBO:0000293 | non-spatial continuous framework |
| `^demo_\d+$` | model | rdf | BQM_IS | go/GO:0008152 | metabolic process |
| `^glc$` | species | rdf | BQB_IS | chebi/CHEBI:17234 | glucose |
| `^glc$` | species | formula | | C6H12O6 | |
| `^atp$` | species | charge | | -4 | |

- `pattern` selects IDs with a regular expression. Use `^glc$` for an exact match or `^glc` for all IDs starting with `glc`. Leave it empty only for the document. Use `.*` for all IDs of one type. Exact patterns such as `^glc$` use the ID index, so they work well in large tables.
- `sbml_type` narrows the search to a `document`, `model`, `unit`, `reaction`, `species`, `compartment`, `parameter`, `event`, `rule` or `fbc:geneproduct`. Use `reaction` for a transport reaction. For a rule, match the variable it sets.
- `annotation_type` selects the operation. Use `rdf` for a MIRIAM annotation. Use `formula` or `charge` to set the corresponding FBC species attribute.
- `name` helps people read the table. The writer leaves it out of the model.

A hash at the start of the first cell marks a comment row. A hash within a URL stays part of that URL. The reader keeps identifiers such as `NA` as text. In Excel, format cells as text before entering values with leading zeros.

If a pattern matches nothing, the warning identifies the row, target type and pattern. Use `create_model(..., strict=True)` to catch those misses before writing. Each annotated element needs a unique `metaId`. The writer reserves the IDs you supply and adds a numeric suffix to a generated ID if needed. Two explicit copies of the same ID cause an error.

To annotate an existing file, call `annotate_sbml`.

```python
from pathlib import Path

from sbmlutils.metadata.annotator import annotate_sbml

annotate_sbml(
    source=Path("model.xml"),
    annotations_path=Path("annotations.xlsx"),
    filepath=Path("model_annotated.xml"),
)
```

To apply the same table as you build a new model, pass the file to `create_model`.

```python
from sbmlutils.factory import create_model

create_model(
    model=model, filepath=Path("model.xml"), annotations=Path("annotations.xlsx")
)
```

With Rust, `create_model` applies supported table entries to the native definition before validation. Patterns can select models, units, compartments, species, reactions and parameters. Formula and charge entries require FBC species. The input model stays unchanged. Document, event, rule and gene product targets use the reference annotator, as do calls returning a mutable libSBML document.

## Validating annotations

`validate_sbml_annotations` checks CV terms on the document and its elements against the identifiers.org registry. The result has the columns `id`, `object`, `name` and `resource`, even when every resource passes. Install `sbmlutils[tables]` for the pandas report. The Rust reader extracts resources from the document, core elements and package elements, including SBML-qual. It matches RDF subjects by meta ID and ignores inline labels between resources. `pymetadata` checks identifier formats without contacting the databases. Use `use_python()` with the optional libSBML bindings to compare the reference implementation.

```python
from sbmlutils.metadata.validator import validate_sbml_annotations

df = validate_sbml_annotations("model.xml")
print(df)
```

The first registry lookup needs network access. pymetadata caches the responses.
