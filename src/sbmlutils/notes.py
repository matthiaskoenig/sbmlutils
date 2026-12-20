"""Module for notes.

Notes can be either written in markdown or HTML.
Markdown -> HTML conversion is performed using `markdown-it-py` for the conversion.
No styles for the display are inserted here.
"""

from __future__ import annotations

import logging
import textwrap
from enum import StrEnum
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from markdown_it import MarkdownIt

from sbmlutils._libsbml import available, libsbml

logger = logging.getLogger(__name__)


class NotesFormat(StrEnum):
    """Supported formats for Notes."""

    MARKDOWN = "markdown"
    HTML = "html"


def _well_formed(text: str) -> bool:
    """Check XML syntax without loading the optional reference bindings."""
    try:
        fromstring(text, forbid_dtd=True)
    except (ParseError, DefusedXmlException):
        return False
    return True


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

    wrapped = f'<body xmlns="http://www.w3.org/1999/xhtml">{stripped}</body>'
    if available():
        valid = libsbml.XMLNode.convertStringToXMLNode(wrapped) is not None
    else:
        valid = _well_formed(wrapped)
    return NotesFormat.HTML if valid else NotesFormat.MARKDOWN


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

        self._text = notes_str
        self._xml: libsbml.XMLNode | None = None
        if not available():
            if not _well_formed(notes_str):
                raise ValueError(f"Invalid XHTML notes:\n{notes_str}")
            return

        self._xml = libsbml.XMLNode.convertStringToXMLNode(notes_str)
        if self._xml is None:
            logger.error(
                "XMLNode could not be generated. Most likely syntax error in \n'%s'.",
                notes_str,
            )
            raise ValueError(f"XMLNode could not be generated for:\n{notes_str}")

    @property
    def xml(self) -> libsbml.XMLNode:
        """Return the reference XML node, requiring the libSBML extra."""
        if self._xml is None:
            raise ImportError(
                "Notes.xml requires sbmlutils[libsbml]. Use str(notes) for XHTML."
            )
        return self._xml

    def __str__(self) -> str:
        """Get the XHTML representation."""
        return self._text if self._xml is None else str(self._xml.toXMLString())


def _merge_xhtml(fragments: list[Notes]) -> str:
    """Combine the bodies in order, preserving an HTML head even for <body/>."""
    from contextlib import ExitStack

    from defusedxml.minidom import parseString

    with ExitStack() as stack:
        roots = [
            stack.enter_context(parseString(str(part), forbid_dtd=True)).documentElement
            for part in fragments
        ]
        root = next((r for r in roots if r.tagName == "html"), roots[0])
        bodies = []
        for element in roots:
            if element.tagName == "body":
                body = element
            else:
                matches = element.getElementsByTagName("body")
                if len(matches) != 1:
                    raise ValueError("HTML notes must have one body.")
                body = matches[0]
            bodies.append(body)
        target = bodies[roots.index(root)]
        children = [child for body in bodies for child in body.childNodes]
        for child in children:
            target.appendChild(child)
        return root.toxml()


def merge_notes(*parts: str | Notes | None) -> str | None:
    """Combine Markdown, XHTML and explicit Notes in order into one XHTML body.

    Blank strings and missing notes are skipped. When any input is a full
    HTML document, the result keeps the first such document's head.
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

    if not available():
        return _merge_xhtml(fragments)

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
