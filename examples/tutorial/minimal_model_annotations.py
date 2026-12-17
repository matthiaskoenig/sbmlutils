"""Annotate an existing model."""

from pathlib import Path

from sbmlutils.metadata.annotator import annotate_sbml
from sbmlutils.resources import EXAMPLES_DIR

if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    doc = annotate_sbml(
        source=EXAMPLES_DIR / "minimal_model.xml",
        filepath=Path.cwd() / "minimal_model_annotations.xml",
        annotations_path=Path(__file__).parent / "minimal_model_annotations.xlsx",
    )
