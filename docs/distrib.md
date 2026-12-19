# Distributions and uncertainties

If a paper reports a parameter as a mean and a standard deviation, you can store both with the value. The SBML [distrib package](https://sbml.org/documents/specifications/level-3/version-1/distrib/) also supports ranges and probability distributions ([Smith *et al.* 2020](references.md#sbml-packages)).

## Uncertainty on an element

Here the mean is 5.0, the standard deviation is 0.3 and the range is 2.0 to 8.0. Use `UncertParameter` for a single value and `UncertSpan` for an interval.

```python
from sbmlutils.factory import (
    DISTRIB_UNCERTTYPE_DISTRIBUTION,
    DISTRIB_UNCERTTYPE_EXTERNALPARAMETER,
    DISTRIB_UNCERTTYPE_MEAN,
    DISTRIB_UNCERTTYPE_RANGE,
    DISTRIB_UNCERTTYPE_STANDARDDEVIATION,
    Model,
    Package,
    Parameter,
    UncertParameter,
    UncertSpan,
    Uncertainty,
)

model = Model(
    sid="uncertainty_example",
    packages=[Package.DISTRIB_V1],
    parameters=[
        Parameter(
            "p1",
            value=5.0,
            uncertainties=[
                Uncertainty(
                    sid="p1_uncertainty",
                    uncertParameters=[
                        UncertParameter(type=DISTRIB_UNCERTTYPE_MEAN, value=5.0),
                        UncertParameter(
                            type=DISTRIB_UNCERTTYPE_STANDARDDEVIATION, value=0.3
                        ),
                    ],
                    uncertSpans=[
                        UncertSpan(
                            type=DISTRIB_UNCERTTYPE_RANGE,
                            valueLower=2.0,
                            valueUpper=8.0,
                        ),
                    ],
                )
            ],
        ),
    ],
)
```

The factory re-exports libSBML’s `DISTRIB_UNCERTTYPE_*` constants. Choose a suffix based on the information you have.

| Class | Suffixes |
| --- | --- |
| `UncertParameter` | `MEAN`, `MEDIAN`, `MODE`, `STANDARDDEVIATION`, `STANDARDERROR`, `VARIANCE`, `COEFFICIENTOFVARIATION`, `SKEWNESS`, `KURTOSIS`, `SAMPLESIZE`, `DISTRIBUTION`, `EXTERNALPARAMETER` |
| `UncertSpan` | `RANGE`, `INTERQUARTILERANGE`, `CONFIDENCEINTERVAL`, `CREDIBLEINTERVAL` |

For new models, use `COEFFICIENTOFVARIATION`. Versions of libSBML before 5.22.0 used the spelling `COEFFIENTOFVARIATION`. The reader preserves that spelling when you open and save an older model.

Use `uncertParameters` to keep values and intervals in the order you supply. If you pass intervals separately in `uncertSpans`, the writer puts them first.

### Link to a distribution

Set `definitionURL` to identify a distribution or one of its parameters in [ProbOnto](https://probonto.org).

```python
UncertParameter(
    type=DISTRIB_UNCERTTYPE_EXTERNALPARAMETER,
    value=0.4,
    definitionURL="http://www.probonto.org/ontology#PROB_k0000789",
)
```

An external distribution states its own parameters as `uncertParameters` of the uncert parameter which names it, and a distribution of distrib states itself as `math`:

```python
UncertParameter(
    type=DISTRIB_UNCERTTYPE_DISTRIBUTION,
    definitionURL="http://www.sbml.org/sbml/symbols/distrib/normal",
    math="normal(1 mole, 3 mole)",
)
```

An `Uncertainty`, an `UncertParameter` and an `UncertSpan` are elements of the model like any other, so each carries its own `sid`, `name`, `metaId`, `sboTerm`, notes and annotations:

```python
UncertParameter(
    type=DISTRIB_UNCERTTYPE_MEAN,
    value=5.0,
    sid="p1_mean",
    name="mean of p1",
    metaId="meta_p1_mean",
)
```

All of them are optional, and writing a model hints at none of them on an uncert parameter or span, which is identified by its `type`. An uncertainty is hinted to carry a `name`, but not an `sboTerm`: SBO has no term for an uncertainty, a confidence interval, a standard error or a distribution, and what an uncertainty states is said by the `type` of its children.

## Distributions in formulas

distrib also adds distribution functions to MathML, which are written in a formula like any other function:

```python
from sbmlutils.factory import InitialAssignment, Model, Package, Parameter

model = Model(
    sid="distrib_assignment",
    packages=[Package.DISTRIB_V1],
    parameters=[Parameter("p1", value=0.0)],
    assignments=[InitialAssignment("p1", "normal(0, 1)")],
)
```

The supported functions are `normal`, `uniform`, `bernoulli`, `binomial`, `cauchy`, `chisquare`, `exponential`, `gamma`, `laplace`, `lognormal`, `poisson` and `rayleigh`, with the truncated forms taking the bounds as additional arguments, e.g. `normal(0, 1, -2, 2)`.

The unit of the arguments matters as much as anywhere else, so a value with a unit is written as `normal(0 mM, 1 mM)`.

## What round trips

`sbml_to_model` reads the distrib content of a document, so a model with uncertainties can be read, changed in python and written back, see [Reading and writing](io.md#the-packages):

| Construct | After a round trip |
| --- | --- |
| the uncertainties of an element | preserved, in the order of the document |
| uncert parameters and spans | preserved, in the order of the document, with type, value, variable, bounds and unit |
| `definitionURL`, `math` and the nested parameters of a distribution | preserved |
| the metadata of an uncertainty, a parameter and a span | preserved |
| a distribution in a formula, e.g. `normal(0, 1)` | preserved |

The Python definition cannot store uncertainties on the model itself, a unit definition, a species reference, a key-value pair or an uncertainty and its children. The parser reports these cases when it reads the file.

The SBML test suite has no distrib cases. Our round-trip tests use the models in `resources/distrib/` and `resources/examples/`. They cover only the constructs those files contain.

## Examples

- `examples/distrib/distrib_distributions.py` - every distribution function in an assignment
- `examples/distrib/distrib_uncertainties.py` - uncertainties on the elements of a model
- `examples/distrib/distrib_comp.py` - uncertainties in a hierarchical model
- `examples/distrib/distrib_packages_examples.py` - the raw libsbml distrib elements
