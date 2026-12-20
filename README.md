<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/matthiaskoenig/sbmlutils/develop/docs/images/brand/logo-dark.svg">
  <img src="https://raw.githubusercontent.com/matthiaskoenig/sbmlutils/develop/docs/images/brand/logo.svg" width="358" height="96" alt="sbmlutils">
</picture>

# sbmlutils: python utilities for SBML
[![GitHub Actions CI/CD Status](https://github.com/matthiaskoenig/sbmlutils/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/matthiaskoenig/sbmlutils/actions/workflows/ci-cd.yml)
[![Documentation](https://img.shields.io/badge/docs-sbmlutils-1d2024.svg)](https://matthiaskoenig.github.io/sbmlutils)
[![Version](https://img.shields.io/pypi/v/sbmlutils.svg)](https://pypi.org/project/sbmlutils/)
[![Python Versions](https://img.shields.io/pypi/pyversions/sbmlutils.svg)](https://pypi.org/project/sbmlutils/)
[![MIT License](https://img.shields.io/pypi/l/sbmlutils.svg)](https://opensource.org/licenses/MIT)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.597149.svg)](https://doi.org/10.5281/zenodo.597149)

`sbmlutils` is a collection of python utilities for working with models in the [Systems Biology Markup Language](https://sbml.org) (SBML), with a Rust engine for SBML Level 3.

Features include

- **model creation** - a model is a python object, `create_model` writes it as validated SBML, with support for the `comp`, `fbc`, `distrib` and `layout` packages; the [package guides](https://matthiaskoenig.github.io/sbmlutils/packages/core/) also show how to use `groups` with libSBML
- **units** written as strings (`mmole/min/l`) and checked for consistency
- **annotations** - MIRIAM annotations and SBO terms, in the model definition or from an annotation spreadsheet
- **notes** written as markdown
- **model composition** - hierarchical models, merging and flattening
- **reading and writing** - read and write SBML files and strings, convert between SBML and Antimony
- **exports** - equations and executable code with [sbmlsim-core](https://matthiaskoenig.github.io/sbmlsim-core/odes/) and standalone HTML reports with [SBML4Humans](https://github.com/matthiaskoenig/sbml4humans)

Install a release with `python -m pip install sbmlutils` or the current checkout with `python -m pip install .`. Both install the [Rust backend](https://matthiaskoenig.github.io/sbmlutils/performance/#installation) through sbmlsim-core. Version 0.30.0 uses Rust by default for supported Level 3 Core validation. The Rust profile is partial. libSBML is optional. Install `python -m pip install "sbmlutils[libsbml]"` for legacy conversion, direct libSBML APIs and reference checks with `ValidationOptions.reference()`. Install `"sbmlutils[antimony]"` for Antimony conversion and `"sbmlutils[tables]"` for spreadsheet annotations.

**Start with SBML Level 3.** For legacy Level 1 or Level 2 models, [convert and validate a Level 3 copy](https://matthiaskoenig.github.io/sbmlutils/io/#convert-legacy-models-to-level-3) before working with it in sbmlutils.

Use [`model.add(...)`](https://matthiaskoenig.github.io/sbmlutils/creation/#add-elements-programmatically) to add elements by type. Access them by SId with `model["HK"]` or `model.reaction.HK`. [Unit declarations](https://matthiaskoenig.github.io/sbmlutils/units/#defining-units) use the attribute name as the unit ID.

[Try sbmlutils in your browser](https://matthiaskoenig.github.io/sbmlutils/#try-sbmlutils) with [Pyodide](https://matthiaskoenig.github.io/sbmlutils/pyodide/). Edit Python in full screen, inspect live validation results and download the SBML. The current checkout also supports [interactive validation in the terminal](https://matthiaskoenig.github.io/sbmlutils/validation/#plot-and-inspect-a-model) with `model.plot(interactive=True)`.

Browse the [example models](https://matthiaskoenig.github.io/sbmlutils/examples/). The documentation is available at [https://matthiaskoenig.github.io/sbmlutils](https://matthiaskoenig.github.io/sbmlutils).

If you have any questions or issues please [open an issue](https://github.com/matthiaskoenig/sbmlutils/issues).


## How to cite
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.597149.svg)](https://doi.org/10.5281/zenodo.597149)

If you use `sbmlutils` please cite the archived software on [Zenodo](https://doi.org/10.5281/zenodo.597149):

> König, M. (2026). *sbmlutils: Python utilities for SBML* (Version 0.29.0) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25447121

```bibtex
@software{konig_sbmlutils,
  author    = {König, Matthias},
  title     = {sbmlutils: Python utilities for SBML},
  year      = {2026},
  month     = dec,
  version   = {0.29.0},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25447121},
  url       = {https://doi.org/10.5281/zenodo.25447121},
}
```

## License
- Source Code: [MIT](https://opensource.org/license/MIT)
- Documentation: [CC BY-SA 4.0](http://creativecommons.org/licenses/by-sa/4.0/)

## Funding
Matthias König is supported by the German Research Foundation (DFG) within the Research Unit Programme FOR 5151 "QuaLiPerF (Quantifying Liver Perfusion-Function Relationship in Complex Resection - A Systems Medicine Approach)" by grant number 436883643 and by grant number 465194077 (Priority Programme SPP 2311, Subproject SimLivA).

Matthias König was supported by the Federal Ministry of Education and Research (BMBF, Germany) within the research network Systems Medicine of the Liver (**LiSyM**, grant number 031L0054). Matthias König has received funding from the EOSCsecretariat.eu which has received funding from the European Union's Horizon Programme call H2020-INFRAEOSC-05-2018-2019, grant Agreement number 831644.

© 2017-2026 Matthias König, [https://livermetabolism.com](https://livermetabolism.com)
