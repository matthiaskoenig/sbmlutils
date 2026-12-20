# Antimony

[Antimony](https://tellurium.readthedocs.io/en/latest/antimony.html) is a compact text notation for models. `sbmlutils.io` converts between Antimony and SBML. Use `sbmlutils.parser` to build a Python model definition.

Install the [Antimony extra](../installation.md#extras) to enable these conversions.

## Reading

```python
from sbmlutils.io import antimony_to_sbml
from sbmlutils.parser import antimony_to_model

source = """
model example
    J0: S1 -> S2; k1*S1
    S1 = 10; S2 = 0; k1 = 0.1
end
"""
sbml_str = antimony_to_sbml(source)
model = antimony_to_model(source)
```

Both functions accept Antimony as a string or as a path to an `.ant` file. The original `sbmlutils.parser.antimony_to_sbml` import remains available.

## Writing

`sbml_to_antimony` in `sbmlutils.io` accepts an SBML string or the path to an SBML file:

```python
from sbmlutils.io import sbml_to_antimony

ant_str = sbml_to_antimony(sbml_str)
```

`create_model` writes Antimony next to the SBML file with `create_antimony=True`. See [Model creation](../creation.md) for the available output options and [Reading and writing](../io.md) for SBML files and strings.
