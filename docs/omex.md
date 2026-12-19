# COMBINE archives

When you share a simulation, include the models, experiment descriptions and data in one [COMBINE archive](https://combinearchive.org/) (`.omex`). A `manifest.xml` file lists the contents and their formats.

The examples use [pymetadata](https://matthiaskoenig.github.io/pymetadata/omex/), which comes with sbmlutils.

## Creating an archive

```python
from pathlib import Path

from pymetadata.omex import EntryFormat, ManifestEntry, Omex

from sbmlutils.factory import create_model

# create the models
sbml_path = Path("model.xml")
create_model(model=model, filepath=sbml_path)

# package them
omex = Omex()
omex.add_entry(
    entry_path=sbml_path,
    entry=ManifestEntry(
        location="./models/model.xml",
        format=EntryFormat.SBML_L3V1,
        master=True,
    ),
)
omex.to_omex(Path("study.omex"))
```

`location` is the path of the entry inside the archive, `format` is the identifiers.org URI of the format, and `master` marks the entry a tool should start with.

## Reading an archive

```python
from pymetadata.omex import Omex

with Omex.from_omex(Path("study.omex")) as omex:
    print(omex.manifest["./models/model.xml"].format)

    for entry in omex.entries_by_format("sbml"):
        print(entry.location, omex.get_path(entry.location))
```

The context manager removes the temporary directory the archive was extracted into.

`Omex.from_url` reads an archive directly from a URL, which is how the models of [BioModels](https://www.ebi.ac.uk/biomodels/) are fetched, see [Reading and writing](io.md#downloading-from-biomodels).

## Reports for an archive

Pass the whole archive to [`create_report`](reports.md) to explore its models together.

```python
from sbmlutils.io import create_report

report_path = create_report("study.omex", "study.html")
```

## Example

`examples/combine_archive/omex_models.py` creates two models, flattens the hierarchical one and packages all three into an archive:

```bash
python -m examples.combine_archive.omex_models
```
