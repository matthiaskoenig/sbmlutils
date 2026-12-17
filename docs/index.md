# sbmlutils

Build, validate and exchange [SBML](https://sbml.org) models in Python. Define a model with `sbmlutils.factory` or read an existing file with `sbmlutils.io`. Both workflows use [libSBML](https://sbml.org/software/libsbml/) to represent the document.

[Install sbmlutils](installation.md){ .md-button .md-button--primary }
[Explore examples](examples.md){ .md-button }

## From a model to a result

```mermaid
flowchart TB
    A["Python model"] -->|create_model| S[("SBML file")]
    E["Existing SBML"] -->|read_sbml| D["libSBML document"]
    D -->|write_sbml| S
    B["Antimony"] -->|antimony_to_model| A
    S -->|validate_sbml| V["Validation findings"]
    S -->|export_ode| O["Code or equations"]
    S -->|create_report| R["Interactive HTML"]
    classDef model fill:#ccfbf1,stroke:#0f766e,stroke-width:2px,color:#134e4a
    classDef output fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e
    class S model
    class V,O,R output
```

| Start with | Follow this guide |
| --- | --- |
| A reaction network | [Create a model](creation.md), set [units](units.md) and [validate](validation.md) |
| An existing file | [Read SBML](io.md), convert [Antimony](io/antimony.md) or open a [COMBINE archive](omex.md) |
| Model metadata | Add [annotations](annotations.md) and [notes](notes.md) |
| A specialized model | [Composition](packages/comp.md), [uncertainty](packages/distrib.md), [flux bounds](packages/fbc.md), [groups](packages/groups.md) or [layout](packages/layout.md) |
| A model to share | Write an [HTML report](reports.md) or [export equations and code](ode.md) |

## Quickstart

This example converts glucose to glucose 6-phosphate. The rate depends on glucose concentration, a maximum rate and a half-saturation constant.

```python
from pathlib import Path

from sbmlutils.factory import (
    Compartment,
    Model,
    ModelUnits,
    Parameter,
    Reaction,
    Species,
    UnitDefinition,
    Units,
    create_model,
)


class U(Units):
    """Units of the model."""

    min = UnitDefinition("min")
    mmole = UnitDefinition("mmole")
    litre = UnitDefinition("l", "liter")
    mM = UnitDefinition("mM", "mmole/liter")
    mmole_per_min = UnitDefinition("mmole_per_min", "mmole/min")


model = Model(
    sid="glucose_uptake",
    name="glucose uptake",
    units=U,
    model_units=ModelUnits(
        time=U.min, substance=U.mmole, extent=U.mmole, volume=U.litre
    ),
    compartments=[Compartment("cell", value=1.0, unit=U.litre, name="cell")],
    species=[
        Species(
            "glc", initialConcentration=5.0, compartment="cell", substanceUnit=U.mmole
        ),
        Species(
            "g6p", initialConcentration=0.0, compartment="cell", substanceUnit=U.mmole
        ),
    ],
    parameters=[Parameter("Vmax", 1.0, U.mmole_per_min), Parameter("Km", 0.1, U.mM)],
    reactions=[
        Reaction(
            "GLUT",
            equation="glc -> g6p",
            formula=("Vmax * glc / (Km + glc)", U.mmole_per_min),
            name="glucose transport",
        )
    ],
)

result = create_model(model=model, filepath=Path("glucose_uptake.xml"))
```

Use the written file to generate a report and a Markdown document with the equations.

```python
from sbmlutils.io import create_report, export_ode

create_report(result.sbml_path, "glucose_uptake.html")
export_ode(result.sbml_path, "glucose_uptake.md")
```

See [How it works](architecture.md) for the model lifecycle and [References](references.md) for the specifications.

## How to cite

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.597149.svg)](https://doi.org/10.5281/zenodo.597149)

If you use `sbmlutils` please cite the archived software on [Zenodo](https://doi.org/10.5281/zenodo.597149):

> König, M. (2026). *sbmlutils: Python utilities for SBML* (Version 0.25.0) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25338571

```bibtex
@software{konig_sbmlutils,
  author    = {König, Matthias},
  title     = {sbmlutils: Python utilities for SBML},
  year      = {2026},
  month     = dec,
  version   = {0.25.0},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25338571},
  url       = {https://doi.org/10.5281/zenodo.25338571},
}
```

## License

- Source Code: [MIT](https://opensource.org/license/MIT)
- Documentation: [CC BY-SA 4.0](http://creativecommons.org/licenses/by-sa/4.0/)

## Funding

Matthias König is supported by the German Research Foundation (DFG) within the Research Unit Programme FOR 5151 "QuaLiPerF (Quantifying Liver Perfusion-Function Relationship in Complex Resection - A Systems Medicine Approach)" by grant number 436883643 and by grant number 465194077 (Priority Programme SPP 2311, Subproject SimLivA).

Matthias König was supported by the Federal Ministry of Education and Research (BMBF, Germany) within the research network Systems Medicine of the Liver (**LiSyM**, grant number 031L0054). SBML4Humans was funded as part of [Google Summer of Code 2021](https://summerofcode.withgoogle.com/). Matthias König has received funding from the EOSCsecretariat.eu which has received funding from the European Union's Horizon Programme call H2020-INFRAEOSC-05-2018-2019, grant Agreement number 831644.
