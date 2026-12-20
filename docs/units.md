# Units

A rate of `5` is hard to interpret without knowing whether it means five millimoles per second or per minute. Give your units short IDs and reuse them across the model. The factory translates expressions such as `mmole/min/l` into SBML unit definitions using Rust or [Pint](https://pint.readthedocs.io).

## Defining units

Create a subclass of `Units` and give each definition an SBML identifier. If the ID already describes the unit, you can omit the expression.

```python
from sbmlutils.factory import UnitDefinition, Units


class U(Units):
    """Units of the model."""

    min = UnitDefinition("min")
    s = UnitDefinition("s", "second")
    mmole = UnitDefinition("mmole")
    l = UnitDefinition("l", "liter")
    mM = UnitDefinition("mM", "mmole/liter")
    per_min = UnitDefinition("per_min", "1/min")
    mmole_per_min = UnitDefinition("mmole_per_min", "mmole/min")
    mmole_per_min_l = UnitDefinition("mmole_per_min_l", "mmole/min/l")
    m2 = UnitDefinition("m2", "meter^2")
    m3 = UnitDefinition("m3", "meter^3")
```

Pass `units=U` to `Model` to include these definitions. SBML reserves the names of its base unit kinds, so `UnitDefinition("litre")` would use a reserved ID. Choose another ID, as in `UnitDefinition("l", "liter")`.

## Explicit units

When the exact XML representation matters, specify each factor yourself. For example, a parser can write millimoles as moles with `multiplier="0.001"` and `scale="0"`. To keep `scale="-3"` instead, use an explicit `Unit`. You can also use this form for SBML kinds such as `katal`, `becquerel` and `lux`.

```python
from sbmlutils.factory import Unit, UnitDefinition, Units


class U(Units):
    """Units of the model."""

    mM = UnitDefinition(
        "mM",
        units=[
            Unit("mole", exponent=1, scale=-3),
            Unit("litre", exponent=-1),
        ],
    )
    substance = UnitDefinition("substance", units=[Unit("mole", scale=-3)])
```

The defaults are `exponent=1`, `scale=0` and `multiplier=1`. Set `name` explicitly if you want a display name. You can also pass a list of definitions to `Model(..., units=[U.mM, U.substance])` and refer to a unit by ID, as in `Parameter("c", value=1.0, unit="mM")`.

For a new model, start with a short unit expression. When you [read an existing file](io.md#round-tripping), `sbml_to_model` keeps each factor's exponent, scale and multiplier, including fractional and negative exponents. A factor can carry its own metadata. For example, if a `unit` element has a `metaid`, you can read it from `factor.metadata.metaId`. For a factor with no metadata, `factor.metadata` is `None`.

## The units of the model

Use `ModelUnits` to set the model’s defaults for time, substance, extent and compartment size.

```python
from sbmlutils.factory import Model, ModelUnits

model = Model(
    sid="example",
    units=U,
    model_units=ModelUnits(
        time=U.min,
        extent=U.mmole,
        substance=U.mmole,
        length=U.meter,
        area=U.m2,
        volume=U.l,
    ),
)
```

## Units on elements

Every element carries the unit of its value:

```python
from sbmlutils.factory import Compartment, Parameter, Reaction, Species

Compartment("cell", value=1.0, unit=U.l)
Parameter("Vmax", value=1.0, unit=U.mmole_per_min)
Species("glc", initialConcentration=5.0, compartment="cell", substanceUnit=U.mmole)
Reaction(
    "R1", equation="glc -> g6p", formula=("Vmax * glc / (Km + glc)", U.mmole_per_min)
)
```

For a reaction, pass `(formula, unit)`. The second item gives the expected unit of the rate. Validation checks that the formula produces a rate with those dimensions.

## Unit consistency

`create_model` validates the model and, by default, checks unit consistency:

```python
from sbmlutils.factory import ValidationOptions, create_model

create_model(
    model=model,
    filepath="model.xml",
    validation_options=ValidationOptions(units_consistency=True),
)
```

By default, you can still inspect the saved file if units disagree. To stop your script when the check finds errors, pass [`raise_on_error=True`](validation.md#while-the-model-is-created).

## Rendering a unit

`sbmlutils.factory.udef_to_string` renders a libSBML `UnitDefinition` as plain text or LaTeX.

```python
import libsbml

from sbmlutils.factory import UnitDefinition, udef_to_string

doc = libsbml.SBMLDocument(3, 2)
udef = UnitDefinition("rate", "mmole/min/l").create_sbml(doc.createModel())
udef_to_string(udef, format="str")  # 'mmol/min/l'
udef_to_string(udef, format="latex")  # '\\frac{mmol}{min \\cdot l}'
```
