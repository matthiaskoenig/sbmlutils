# API reference

Start with [factory](factory.md) to build a model, [io](io.md) to open a file, or [validation](validation.md) to understand a report. For a complete working script, see the [examples](../examples.md).

## sbmlutils

| module | description |
| --- | --- |
| [factory](factory.md) | model definitions, `create_model`, [composition](../comp.md) and [layout](../packages/layout.md) |
| [io](io.md) | SBML and Antimony files, [ODE export](../ode.md) and [HTML reports](../reports.md) |
| [native](native.md) | inspect, edit, merge, validate and flatten SBML with Rust |
| [validation](validation.md) | validation of a document against the SBML specification |
| [parser](parser.md) | SBML and Antimony into a model definition |
| [notes](notes.md) | element documentation written as markdown |
| [reaction_equation](reaction_equation.md) | parse equations and set stoichiometry on species references |
| [biomodels](biomodels.md) | download SBML and COMBINE archives by BioModels ID |
| [console](console.md) | shared rich console |
| [log](log.md) | logging of the package |
| [utils](utils.md) | meta ids and the frozen base class |

## sbmlutils.manipulation

| module | description |
| --- | --- |
| [manipulation.merge](manipulation.merge.md) | merging models into one comp model |

## sbmlutils.metadata

See [annotations](../annotations.md) for a worked example. The qualifiers `BQB`, `BQM` and the ontology terms `SBO` are re-exported from [pymetadata](https://matthiaskoenig.github.io/pymetadata).

| module | description |
| --- | --- |
| [metadata.annotator](metadata.annotator.md) | annotations from a file applied to a model |
| [metadata.validator](metadata.validator.md) | validation of the annotations of a model |
| [metadata.miriam](metadata.miriam.md) | the MIRIAM qualifiers of libsbml |
