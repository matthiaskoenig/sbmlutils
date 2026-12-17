# Working on sbmlutils

Python library for constructing, reading, annotating and validating SBML with libSBML. The source lives in `src/sbmlutils/`. Python 3.12 through 3.15 are supported. Use Python 3.14 for local development.

## Setup and checks

Run commands from the repository root. Sync the locked development environment, which includes the examples, then activate it.

```bash
uv sync --locked --extra dev
source .venv/bin/activate
pre-commit install
pytest -q -x --tb=short tests/io/test_exports.py
ruff check --quiet
ruff format --check --quiet
ty check --output-format concise
```

- Reproduce a bug through the public API first. Add a regression test that checks the written or reloaded SBML when relevant.
- Run the smallest relevant test set first. For the offline suite run `pytest -q -x -n 4 --tb=short -m "not sbml_testsuite and not network"`. Plain `pytest` includes the full semantic sweep.
- Run `tox run-parallel` before a release. It tests wheels on supported Python versions, lowest direct dependencies on Python 3.12 and the ty environment. Limit concurrency on shared machines, for example `tox run-parallel --parallel 2 -- -n 3 -x -q`. Run one environment with `tox r -e py3.14 -- -x -q tests/test_comp.py`.
- CI runs Linux on every supported version, Windows and macOS on 3.14, and lowest dependencies on 3.12. CI skips `slow` and `sbml_testsuite`. Tox excludes `sbml_testsuite` by default. Run `pytest -q -x -n 4 -m sbml_testsuite` separately after parser or writer changes.
- Use `uv lock` after dependency changes and commit `uv.lock`. The docs build uses the lock. Tox resolves from `pyproject.toml`. Keep tool versions in the workflows, hooks and development dependencies aligned. Check `uv audit --locked` after upgrades.

## Code map

- `factory/` contains the authoring API. Shared behavior lives in `_core.py`, units in `units.py`, core elements in `core_elements.py` and document construction in `model.py`. Package implementations live in `factory/comp.py`, `factory/distrib.py`, `factory/fbc.py` and `factory/layout.py`. Keep the top-level `comp.py` and `layout.py` compatibility imports thin.
- Re-export public factory names explicitly in `factory/__init__.py`. Its `__all__` controls the documented star import for model definitions. Update `tests/test_factory_facade.py` and `docs/api/factory.md` together when the public API changes.
- Use `Model.merge_definitions` for Python definitions and `sbmlutils.manipulation.merge_sbml_files` for files. Flatten hierarchical models with `sbmlutils.factory.comp.flatten_sbml`. Preserve relative external references when parsing.
- `parser.py` converts SBML into factory definitions. Keep parser preservation findings, construction diagnostics and serialized SBML validation separate. Test both permissive and strict behavior, including protection of existing output files.
- `io/` owns SBML and Antimony I/O. Use `sbmlutils.io.export_ode` for sbmlsim-core and `sbmlutils.io.create_report` for SBML4Humans. Keep backend imports lazy. Unit formatting lives in `sbmlutils.factory.udef_to_string`.
- `metadata/` handles annotations. `biomodels.py` downloads models through the shared pymetadata HTTP client. Keep network-dependent tests marked `network`.

## SBML and testing conventions

- Use explicit types, Google-style docstrings and libSBML getters. Check setter return codes where the native library can reject input. Keep ty free of warnings. Limit suppressions to the specific rule and line.
- Traverse documents with `sbmlutils.utils.all_elements`. Indexed iteration over libSBML's linked element list scales quadratically.
- Print requested output through `sbmlutils.console.console`. Use module loggers for problems and `quiet()` to suppress console output. Avoid installing global log handlers on import.
- Package tests need structural comparison. RoadRunner flattens comp, ignores distrib and cannot simulate FBC. Check `tests/structural.py` and `tests/test_package_roundtrip.py` for structural coverage and `tests/test_package_semantics.py` for flattened comp behavior. Keep the subprocess isolation of native simulations.
- Reproduce individual cases with `python scripts/roundtrip_report.py --case 01165` or `python scripts/package_report.py --corpus fixtures`. Use `python scripts/performance_report.py --size 10000` for fresh-process measurements.
- Check named resources, example scripts and the dynamic fixture scan in `scripts/package_report.py` before pruning files in `src/sbmlutils/resources/`. The vendored SBML test suite and BioModels archives are checkout-only fixtures excluded from distributions. See `docs/development.md` for fixture refresh instructions.

## Documentation and releases

- Run examples as modules, e.g. `python -m examples.tutorial.minimal_model`. They live in `examples/` and write output to the working directory. Simulation and plotting need the `examples` extra.
- Edit Markdown under `docs/` and navigation in `zensical.toml`. Keep Markdown paragraphs on one line. Run `zensical build --clean --strict` followed by `python scripts/llms_txt.py`. Never hand-edit generated files, the rendered site or changelogs.
- Target protected `develop` via pull requests. Required checks are `tests`, `ruff`, `ty` and `docs`. Use `gh-axi` for GitHub operations. Do not add agent attribution.
- Follow the release section of `docs/development.md`. Write `release-notes/x.y.z.md`, commit pending changes, then use `bump-my-version` for the version commit. Tag the merged develop commit only for an explicitly requested release. Pushing a tag starts PyPI publication, GitHub release creation and automatic synchronization of `main`. Verify the published wheel and only record a Zenodo version DOI after it exists.
