"""Module for notes.

Notes can be either written in markdown or HTML.
Markdown -> HTML conversion is performed using `markdown-it-py` for the conversion.
No styles for the display are inserted here.
"""

import logging
import textwrap
from enum import StrEnum

import libsbml
from markdown_it import MarkdownIt

logger = logging.getLogger(__name__)


class NotesFormat(StrEnum):
    """Supported formats for Notes."""

    MARKDOWN = "markdown"
    HTML = "html"


def detect_format(notes: str) -> NotesFormat:
    """Detect whether notes are markdown or XHTML.

    The rule is deliberately structural rather than a heuristic on the
    content: notes whose first non-whitespace character is `<` and which
    parse as XML are html, everything else is markdown. A markdown
    paragraph which merely contains an inline tag therefore stays markdown.

    Args:
        notes: the notes string

    Returns:
        `NotesFormat.HTML` for notes which are already markup, else
        `NotesFormat.MARKDOWN`
    """
    stripped = notes.strip()
    if not stripped.startswith("<"):
        return NotesFormat.MARKDOWN

    xml: libsbml.XMLNode | None = libsbml.XMLNode.convertStringToXMLNode(
        f'<body xmlns="http://www.w3.org/1999/xhtml">{stripped}</body>'
    )
    return NotesFormat.HTML if xml is not None else NotesFormat.MARKDOWN


class Notes:
    """SBML notes."""

    def __init__(self, notes: str, format: NotesFormat = NotesFormat.MARKDOWN):
        """Initialize notes object."""
        # an SBML `<notes>` element wraps the xhtml body, parsing it back in
        # must not nest a second body inside it
        stripped = notes.strip()
        if stripped.startswith("<notes"):
            start = stripped.find(">") + 1
            end = stripped.rfind("</notes>")
            notes = stripped[start:end] if end > start else stripped

        # remove indentation
        md = textwrap.dedent(notes)

        # markdown to html
        if format == NotesFormat.MARKDOWN:
            mdit = MarkdownIt()
            html = mdit.render(md)
        elif format == NotesFormat.HTML:
            html = notes
        else:
            raise ValueError(f"Invalid Notes format: '{format}'")

        # insert body text with namespace
        if html.strip().startswith(("<body", "<html")):
            notes_str = html.strip()
        else:
            notes_str = f'<body xmlns="http://www.w3.org/1999/xhtml">\n{html}\n</body>'

        self.xml: libsbml.XMLNode = libsbml.XMLNode.convertStringToXMLNode(notes_str)
        if self.xml is None:
            logger.error(
                "XMLNode could not be generated. Most likely syntax error in \n'%s'.",
                notes_str,
            )
            raise ValueError(f"XMLNode could not be generated for:\n{notes_str}")

    def __str__(self) -> str:
        """Get string representation."""
        return str(self.xml.toXMLString())


def merge_notes(*parts: str | Notes | None) -> str | None:
    """Combine Markdown, XHTML and explicit Notes in order into one XHTML body.

    Blank strings and missing notes are skipped. When any input is a full
    HTML document, libSBML keeps the first such document's head.
    """
    fragments: list[Notes] = []
    for part in parts:
        if isinstance(part, Notes):
            fragments.append(part)
        elif part is not None and part.strip():
            fragments.append(Notes(part, format=detect_format(part)))

    if not fragments:
        return None
    if len(fragments) == 1:
        return str(fragments[0])

    # Let libSBML combine body and html roots, including a full document
    # appearing after a fragment. Return the XHTML without the SBML wrapper.
    holder = libsbml.Model(3, 2)
    for fragment in fragments:
        status = holder.appendNotes(fragment.xml)
        if status != libsbml.LIBSBML_OPERATION_SUCCESS:
            raise ValueError(
                f"Could not append notes: {libsbml.OperationReturnValue_toString(status)}"
            )
    return str(holder.getNotes().getChild(0).toXMLString())
