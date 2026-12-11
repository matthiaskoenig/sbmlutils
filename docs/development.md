# Development

Contributions are welcome. The repository is [matthiaskoenig/sbmlutils](https://github.com/matthiaskoenig/sbmlutils); development happens against the `develop` branch via pull requests.

## Branch model

Two branches are permanent:

- **`develop`** is the default branch and the branch everything is integrated into. The documentation on [matthiaskoenig.github.io/sbmlutils](https://matthiaskoenig.github.io/sbmlutils) is published from it.
- **`main`** tracks the latest published release. It is fast-forwarded to the released commit by the `sync-main` job of the `CI-CD` workflow after the package went to pypi, so `main` and the newest version on pypi always agree. Nothing is developed on `main` and nothing is merged into it by hand.

Work happens on short lived branches off `develop`, which GitHub deletes after the merge. Releases are tagged on `develop`, see [Release](#release).

## Pull requests

Neither branch accepts a direct push, every change goes through a pull request against `develop`. This includes the maintainer, there is no bypass.

A pull request can only be merged once the four required checks are green:

| check   | workflow      | content                                                              |
| ------- | ------------- | -------------------------------------------------------------------- |
| `tests` | `ci-cd.yml`   | Python 3.14 on Linux, macOS and Windows; Python 3.14 with minimum dependencies |
| `ruff`  | `ruff.yml`    | `ruff check` and `ruff format --check`                                |
| `ty`    | `ty.yml`      | `tox r -e ty`                                                         |
| `docs`  | `docs.yml`    | the zensical build including the api reference and the agent files    |

`tests` aggregates the test matrix into a single job, so the name of the required check stays the same when the matrix changes.

Continuous integration is kept small: a newer commit of a pull request cancels its running build, while a push to `develop` is never cancelled, so that every commit of `develop` has a complete run a release can rely on. uv caches the packages and the interpreters; only the runs of `develop` save the cache, a pull request restores the one of `develop`. Dependabot proposes its updates once a month. The matrix tests the newest stable Python on every platform and the minimum Python with the lowest direct dependencies on Linux. The remaining Python versions are tested locally, see [Testing](#testing), before a pull request is opened.

Further rules of a pull request:

- conversations have to be resolved before the merge
- an approval is dismissed when new commits are pushed
- the history stays linear, i.e., a pull request is merged with squash or rebase; merge commits are disabled
- the maintainer is the code owner of the repository (`.github/CODEOWNERS`) and is requested for review on every pull request. A pull request of a contributor is therefore reviewed and merged by the maintainer, who has the only write access. The rulesets themselves do not require an approval: on a personal repository a ruleset cannot ask for an approval only from somebody else, and requiring one would block the pull requests of the maintainer, who cannot approve their own. Once a second person has write access, a ruleset requiring an approving review of a code owner can be added

[Auto-merge](https://docs.github.com/pull-requests/collaborating-with-pull-requests/incorporating-changes-from-a-pull-request/automatically-merging-a-pull-request) is enabled for the repository, so a pull request can be queued and is merged as soon as the checks pass and the required approval is there.

### Repository policies { #repository-policies }

The protection is implemented with [repository rulesets](https://docs.github.com/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets). They are part of the repository in `.github/rulesets/` instead of only living in the web interface, so a change to a policy is reviewed like any other change:

| ruleset                 | applies to | rules                                                                                                                                       |
| ----------------------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `develop.json`          | `develop`  | pull request required, the four checks above, resolved conversations, linear history, no force push, no deletion. **No bypass, for anybody.** |
| `main.json`             | `main`     | linear history, no force push, no deletion, no bypass. The fast-forward of the release workflow needs none, only a force push or a merge commit would be rejected |
| `tags.json`             | all tags   | a tag cannot be deleted or moved, so a release tag keeps pointing at what was released                                                       |
| `tag-creation.json`     | all tags   | only a repository admin can create a tag. Every tag starts the release, so a tag is a release to PyPI. A ruleset of its own, since the bypass of the admins must not extend to `tags.json` |

Changing a policy means changing the json and applying it:

```bash
.github/rulesets/apply.sh
```

The script is idempotent: it updates the rulesets which exist and creates the missing ones. It also sets the merge settings of the repository, i.e., auto-merge, delete branch on merge, and squash and rebase as the only merge methods. It needs the [github cli](https://cli.github.com) authenticated as a user with admin permission on the repository.

## Setup development environment

The CI test matrix covers Python 3.14 on Linux, Windows and macOS, plus Python
3.14 with the minimum direct dependency versions through the `lowest` tox
environment. The remaining Python versions and optional workflows can also be
tested locally with tox.

From an installed checkout, `python scripts/performance_report.py --size 10000`
reports import time, full and fast validation, full and lightweight reports,
and reporting unnamed elements. Each workflow runs in a fresh process. On Unix,
peak RSS includes libsbml and other native allocations. Compare results on the
same machine and dependency versions; normal regression tests also verify
linear list indexing and that lightweight reports skip expensive calculations.

Development needs [uv](https://docs.astral.sh/uv/) and a checkout of the repository:

```bash
git clone https://github.com/matthiaskoenig/sbmlutils.git
cd sbmlutils
```

A single sync creates the virtual environment in `.venv`, installs `sbmlutils` into it in editable mode and adds the complete tooling:

```bash
uv sync --extra dev
```

The environment is resolved from `uv.lock`, which is committed, so local development, including `uv run ty check`, and the documentation build use the same versions. The tox environments, i.e. the test matrix and the `ty` check of continuous integration, resolve from `pyproject.toml` and do not use the lock; the lower bounds in `pyproject.toml` are what a user of the library installs against. After changing a dependency in `pyproject.toml` run `uv lock`: the `documentation` workflow syncs with `uv sync --locked`, which fails when `pyproject.toml` and the lock disagree. `uv lock --upgrade` moves the lock to the newest releases.

The `dev` extra contains everything used below, i.e., pytest, ruff, ty, tox, pre-commit, zensical and bump-my-version, so nothing has to be installed separately. The python version is taken from `.python-version` (currently 3.14), which is also the oldest supported version.

The tools are then run either with `uv run <command>`, which uses the environment without activating it, or from the activated environment:

```bash
source .venv/bin/activate        # Linux and macOS
.venv\Scripts\activate           # Windows
```

The commands in this document are written without the `uv run` prefix; prepend it if the environment is not activated.

The last step installs the git hook:

```bash
uv run pre-commit install          # install the hook, once per checkout
uv run pre-commit run --all-files  # check the current state of the repository
```

From now on every commit is checked with ruff (lint and format) and ty, i.e., the same checks that run in continuous integration. On a commit only the changed files are looked at, `--all-files` checks the whole repository and is what a newly added hook should be tried with.

## Testing

The tests are written with pytest, tox runs them against every supported python version.

The tox environments are named after the interpreter (`py3.14` and `py3.15`, see `envlist` in `tox.ini`), a single one is run with

```bash
tox r -e py3.14
```

and the complete matrix, including the `ty` environment, in parallel with

```bash
tox run-parallel
```

This needs the interpreters to be available, which uv installs with `uv python install 3.14 3.15`. It is the complete test, a couple of minutes, and is run before a pull request is opened: continuous integration runs only `py3.14`, on linux, macos and windows, as `uvx --with tox-uv tox -e py3.14`, and `lowest` on linux, without the `slow` tests.

What follows `--` is passed on to pytest, so a single module or test can be run in the environment of a tox run rather than against the development environment, which is what continuous integration runs:

```bash
tox r -e py3.14 -- tests/test_factory.py
tox r -e py3.14 -- tests/test_factory.py::test_model_units -x
```

Without it the whole suite runs, with the `sbml_testsuite` sweep deselected, which is what the environments do in continuous integration.

Two more markers run by default but can be deselected for a quick local run: `slow` marks the tests which take many seconds (the fbc round trip of `Recon3D`) and runs locally only, continuous integration deselects it; `network` marks the tests which query the live BioModels service and skip when it does not answer.

The suite is safe to run in parallel with pytest-xdist, and every tox environment runs it so (`pytest -n auto` in `tox.ini`), spread over all cores; `tox r -e py3.14 -- -n 0` runs it in one process, e.g. for `--pdb`. Continuous integration runs it the same way, with `--durations=15`, so that a new slow test shows up in the log; a test which takes seconds gets the `slow` marker or is made faster.

```bash
pytest -m "not sbml_testsuite and not slow and not network"
```

Every environment installs the `examples` extra and runs the whole suite, python 3.15 included: libroadrunner 2.12.0 publishes abi3 wheels, which are built for CPython 3.10 and work on every newer interpreter.

The `lowest` environment installs the oldest version of every dependency which the lower bounds in `pyproject.toml` allow (`uv_resolution = lowest-direct`, their own dependencies stay at the newest) on python 3.14 and runs the suite against it, so a lower bound is only ever raised or lowered together with a run of it. `pymetadata` requires a newer release of `rich` than sbmlutils does, which would lift it above the bound; `lowest-overrides.txt` therefore overrides `rich` and `markdown-it-py` to exactly their bounds (through `UV_OVERRIDE`), and has to be kept equal to them. It runs in continuous integration on linux and locally as part of `tox run-parallel`.

```bash
tox r -e lowest
```

On Linux the tests run with the standalone interpreters of uv (`UV_PYTHON_PREFERENCE=only-managed`). The extension of libroadrunner links against `libpython3.X.so.1.0`, which these interpreters ship in their `lib` directory but, being linked statically, never load; the workflow puts that directory on `LD_LIBRARY_PATH`, which tox passes on to the tests. Locally the same import error (`libpython3.X.so.1.0: cannot open shared object file`) is solved by that variable or by the `libpython3.X` package of the distribution.

The workflows pin every action to the full commit SHA of a release, with the version in a comment; dependabot updates both. The tools run with `uvx` (tox, tox-uv, twine) are pinned in the `env` of `ci-cd.yml` and `ty.yml`, which dependabot does not update, so they are raised by hand. The same holds for uv itself, pinned with the `version` input of every `astral-sh/setup-uv` step in `ci-cd.yml`, `ty.yml` and `docs.yml`. `hatchling` in `[build-system]` stays a lower bound on purpose: the package is built in an isolated environment which resolves it anew, and the lower bound is the oldest release the build is known to work with.

Dependabot also bumps the locked python dependencies (`uv.lock`, `versioning-strategy: lockfile-only` so the lower bounds in `pyproject.toml` are never raised by it) and the hook revisions in `.pre-commit-config.yaml`, each as one grouped weekly pull request. The `ruff` workflow installs the ruff version locked in `uv.lock`, so CI and `uv run ruff` agree, and the ruff and ty hook revisions are expected to match the lock; after merging one of these pull requests, raise the other to the same version if it lags.

To run the tests directly against the development environment use

```bash
pytest                                          # the full suite
pytest tests/test_factory.py                    # a single module
pytest tests/test_factory.py::test_model_units  # a single test
```

The `conftest.py` at the root of the repository selects the non-interactive matplotlib backend for the session and puts the repository on `sys.path`, so that `tests/examples/` can import the examples.

Some tests are skipped unless what they need is there: the models of the [SBML test suite](https://github.com/sbmlteam/sbml-test-suite) and the biomodels archives are only present in a checkout, simulation tests need the `examples` extra, and the network tests in `tests/test_biomodels.py` query the live BioModels service.

The downloads of `sbmlutils.biomodels` go through the retrying session of pymetadata, which retries the transient error responses (429, 500, 502, 503, 504) with an exponential backoff and times out after 30 seconds; `test_download_file_retries_transient_error` covers this against a local server and needs no network. What retrying cannot fix is a service which is unreachable or which refuses the request - BioModels answers the GitHub runners with `403 Forbidden` - so those tests probe the service first and are skipped rather than failed.

### BioModels fixtures

The repository script lists curated BioModels IDs or refreshes the SBML-only archives used as test fixtures.

```bash
uv run python scripts/biomodels.py search
uv run python scripts/biomodels.py refresh
```

Search prints sorted IDs, one per line. Refresh writes to the repository fixture directory by default and reuses existing archives. Pass `--output-dir PATH` to write elsewhere or `--no-cache` to rebuild existing archives. Refresh exits with a nonzero status if any model fails. For downloading a known model by ID in Python, see [Reading and writing](io.md#downloading-from-biomodels).

### The ODE export

The [ODE export](ode.md) is the package [sbmlsim-core](https://github.com/matthiaskoenig/sbmlsim-core), a dependency used directly by the factory. The deprecated `sbmlutils.converters.ode` import path remains as a compatibility re-export. The export tests, with the julia, R and LaTeX toolchains and the verification against libroadrunner over the SBML test suite, live in that repository; sbmlutils only tests the re-export and `create_model(create_markdown=True)` (`tests/converters/test_ode_reexport.py`).

## Linting and formatting

Linting and formatting use [ruff](https://docs.astral.sh/ruff/):

```bash
ruff check     # lint
ruff format    # format
```

The model definitions of the examples are written against the names of `sbmlutils.factory`, which they import with a star import. This is the documented style, so `F403`/`F405` are ignored for `examples/` and `tests/` in `.ruff.toml` instead of globally.

## Type checking

Type checking is performed with [ty](https://docs.astral.sh/ty/):

```bash
tox r -e ty
```

Or directly in the working tree:

```bash
uvx ty check
```

The configuration lives in `[tool.ty]` in `pyproject.toml`. Warnings are treated as errors, so the codebase is kept free of diagnostics. Suppress an unavoidable diagnostic with a rule specific `# ty: ignore[rule-name]` rather than a blanket comment.

libsbml has no type stubs and creates its objects through a SWIG layer, so ty sees an untyped API. Annotate the libsbml objects (`doc: libsbml.SBMLDocument = ...`) and use the explicit getters (`getVariable()`) rather than the attributes the SWIG layer synthesizes (`variable`), which the type checker cannot see.

## Examples

The examples are runnable scripts in `examples/`, they are not part of the package. They are run as modules from the root of the repository:

```bash
python -m examples.species
python -m examples.tutorial.minimal_model
```

An example writes what it creates into the current working directory and never opens a window: a plotting example saves its figure to a file. `tests/examples/` builds every model definition and runs the example scripts in a temporary directory, so a broken example fails the test suite. See `examples/README.md`.

## Documentation

The documentation is built with [Zensical](https://zensical.org/), the static site generator of the Material for MkDocs authors. The sources are markdown files in `docs/`, the site is configured in `zensical.toml` in the repository root. Nothing rendered is committed: the site is built by the `documentation` workflow on every push and published to [matthiaskoenig.github.io/sbmlutils](https://matthiaskoenig.github.io/sbmlutils) from the `develop` branch.

Build the site into `site/`:

```bash
uv run zensical build --clean
```

For writing, the preview rebuilds on save:

```bash
uv run zensical serve
```

The API reference is rendered from the docstrings by [mkdocstrings](https://mkdocstrings.github.io/); a page in `docs/api/` only contains the module directive:

```markdown
# io

::: sbmlutils.io
```

mkdocstrings renders a name which a package re-exports from one of its modules only if the name is in `__all__` or the page lists it in `members`. `sbmlutils.factory` re-exports far more than the names of its `__all__`, which are what a model definition imports with its star import, so `docs/api/factory.md` lists its classes and functions in `members`, and `tests/test_factory_facade.py` checks that the list is complete.

Docstrings are therefore the place to document functions and classes, the markdown files provide the narrative around them. Adding a module to the reference means adding such a page and an entry to `nav` in `zensical.toml`.

### Included files

`pymdownx.snippets` includes a file of `docs/` into a page, `--8<-- "path/in/docs.md"`, and fails the build for a file which does not exist. The `exclude` plugin in `zensical.toml` keeps `docs/superpowers/`, where coding agents write their design documents and plans, from becoming pages of a local build; the directory is gitignored, such documents are not part of the repository.

### Files for agents { #files-for-agents }

Agents and language models read markdown, not rendered html. `scripts/llms_txt.py` writes the files of the [llms.txt convention](https://llmstxt.org/) into the built site, i.e., [llms.txt](https://matthiaskoenig.github.io/sbmlutils/llms.txt) as an annotated index of all pages, [llms-full.txt](https://matthiaskoenig.github.io/sbmlutils/llms-full.txt) with the complete documentation in a single file, and the markdown of every page next to its html (`/creation.md` for `/creation/`). The markdown of the API reference is generated from the docstrings with `inspect`, since the pages themselves only contain the mkdocstrings directive.

```bash
uv run zensical build --clean
uv run python scripts/llms_txt.py
```

The `documentation` workflow runs both steps, so the files are regenerated with every push. `docs/robots.txt` points crawlers at the sitemap and at these files. Zensical will provide agent context files itself at some point, then this script can go.

## Release

A release is made from `develop`. Since `develop` only accepts pull requests, the release is prepared on a branch and tagged once that pull request is merged:

1. branch off `develop`: `git switch -c release/x.y.z develop`
2. write the release notes for the version in `release-notes/x.y.z.md`
3. make sure everything passes: `tox run-parallel` (every python, `lowest` and `ty`, with the `slow` tests, a couple of minutes) and `ruff check`
4. check the version bump: `uvx bump-my-version bump [major|minor|patch] --dry-run -vv`
5. bump the version: `uvx bump-my-version bump [major|minor|patch]`, which updates `src/sbmlutils/__init__.py` and `CITATION.cff` and commits. It does not create the tag; a squash or rebase merge would rewrite the commit and leave the tag behind on a commit which is not part of `develop`
6. push the branch, open the pull request against `develop` and merge it once the checks are green
7. tag the merged commit on `develop` and push the tag:

    ```bash
    git switch develop
    git pull
    git tag x.y.z
    git push origin x.y.z
    ```

    Only a repository admin can push a tag, see `tag-creation.json`. This starts the `CI-CD` workflow. A release does not run the test matrix again: the push of the merged commit to `develop` ran it on exactly this tree, and the job `tested on develop` waits for that run and fails unless it succeeded (or if there is none, or the tag is not on `develop`), so the tag can be pushed right after the merge. Next to it the workflow builds the distributions in a job without write permissions (`build`); once both passed it publishes them to [pypi](https://pypi.org/project/sbmlutils/) with attestations by trusted publishing from the `pypi` environment (`publish`), creates the GitHub release from `release-notes/x.y.z.md` (`github-release`) and fast-forwards `main` to the tagged commit (`sync-main`). Check the version before pushing, a tag cannot be moved or deleted afterwards. If the run on `develop` failed, re-run its failed jobs and then those of the release.

    The path of a release up to the upload can be tried without a tag: run the `CI-CD` workflow on `develop` by hand with `dry_run` (`gh workflow run ci-cd.yml --ref develop -f dry_run=true`), which runs `tested on develop` and `build` for the newest commit of `develop`, checks the release notes of the version of the package and publishes nothing.

8. test the installation from pypi in a fresh environment:

    ```bash
    uv venv --python 3.14
    uv pip install sbmlutils
    ```

9. once Zenodo has archived the release, update the citation information, i.e., `date-released` in `CITATION.cff` and the version, date and version DOI of the release in the citation of `README.md` and `docs/index.md`. `bump-my-version` only updates the version, not the date and the DOI, which are only known after the release. These changes go in through a pull request like everything else

The [construction diagnostics specification](specifications/construction-diagnostics.md)
and [implementation plan](specifications/construction-diagnostics-plan.md)
describe the opt-in strict authoring contract and its validation.

The [round-trip preservation specification and plan](specifications/roundtrip-preservation.md)
describe known-loss detection and strict parsing/writing.
