# Units

A rate of `5` is hard to interpret without knowing whether it means five millimoles per second or per minute. Give your units short IDs and reuse them across the model. The factory translates expressions such as `mmole/min/l` into SBML unit definitions using Rust or [Pint](https://pint.readthedocs.io).

## Defining units

For reusable units, define a `Units` subclass. The attribute name supplies the SBML ID. Use `unit()` when the ID is also the expression. Otherwise give the expression once, as in `per_min = unit("1/min")`. Each declaration exposes a `UnitDefinition` with editor completion.

```python
from sbmlutils.factory import Units, unit


class U(Units):
    """Units of the model."""

    min = unit()
    s = unit("second")
    mmole = unit()
    l = unit("liter")
    mM = unit("mmole/liter")
    per_min = unit("1/min")
    mmole_per_min = unit("mmole/min")
    mmole_per_min_l = unit("mmole/min/l")
    m2 = unit("meter^2")
    m3 = unit("meter^3")
```

Pass `units=U` to `Model` and refer to `U.mM` anywhere a unit is expected. The saved SBML uses the ID `mM`. A plain string declaration like `mM = "mmole/liter"` also binds the ID at class creation. Prefer `unit(...)` for static type information. SBML reserves base unit names, so use `U.litre` directly or define a different ID such as `l = unit("liter")`.

For one model, a mapping avoids a separate class. For units created during a loop, add a `UnitDefinition` directly.

```python
from sbmlutils.factory import Model, Parameter, UnitDefinition

model = Model("rates", units={"per_min": "1/min", "mM": "mmole/litre"})
model.add(Parameter("k", 0.3, model.unit.per_min))
duration = model.add(UnitDefinition("minute", "min", notes="Time on the assay clock"))
model.add(Parameter("delay_time", 5, duration))
```

## Explicit units

When the exact XML representation matters, specify each factor yourself. For example, a parser can write millimoles as moles with `multiplier="0.001"` and `scale="0"`. To keep `scale="-3"` instead, use an explicit `Unit`. You can also use this form for SBML kinds such as `katal`, `becquerel` and `lux`.

```python
from sbmlutils.factory import Unit, UnitDefinition, Units, unit


class Explicit(Units):
    """Units with explicit factors."""

    mM = unit(
        name="millimolar",
        metaId="meta_mM",
        units=[
            Unit("mole", exponent=1, scale=-3),
            Unit("litre", exponent=-1),
        ],
    )
    amount = UnitDefinition(
        "substance", units=[Unit("mole", scale=-3)], metaId="meta_substance"
    )
```

Both forms accept metadata, annotations and package fields. Use `UnitDefinition` when the Python name and SBML ID differ. The defaults are `exponent=1`, `scale=0` and `multiplier=1`. Set `name` explicitly if you want a display name. You can also pass a list of definitions to `Model(..., units=[Explicit.mM, Explicit.amount])` and refer to a unit by ID, as in `Parameter("c", value=1.0, unit="mM")`.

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

cell = model.add(Compartment("cell", 1.0, U.l))
model.add(
    Parameter("Vmax", 1.0, U.mmole_per_min),
    Parameter("Km", 0.1, U.mM),
    Species("glc", cell, initialConcentration=5.0, substanceUnit=U.mmole),
    Species("g6p", cell, initialConcentration=0.0, substanceUnit=U.mmole),
    Reaction("R1", "glc -> g6p", formula=("Vmax * glc / (Km + glc)", U.mmole_per_min)),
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
